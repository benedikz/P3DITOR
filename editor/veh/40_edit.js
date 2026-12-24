// ============================================================================
// P3DITOR vehicle mode - editing with undo, gizmo, save.
//
// The LOD JSON (L.j) is the single source of truth; runtime arrays are
// rebuilt from it after every change. Undo keeps a deep copy of the touched
// LOD (structuredClone), LOD-level operations keep the whole LOD list.
// All positions here are FILE space; the UI converts.
// ============================================================================
(function(){
const E=VEH.edit={};

// ---------------------------------------------------------------- undo
E.snapshot=function(L,label){
 VEH.undo.push({kind:'lod',idx:L.idx,json:structuredClone(L.j),label:label||''});
 if(VEH.undo.length>25)VEH.undo.shift();VEH.redo.length=0;VEH.dirty=true;};
E.snapshotAll=function(label){VEH.undo.push({kind:'all',lods:VEH.lods.map(L=>L.j),label:label||''});if(VEH.undo.length>25)VEH.undo.shift();VEH.redo.length=0;VEH.dirty=true;};
function restore(entry,stack){
 if(entry.kind==='lod'){const L=VEH.lods[entry.idx];if(!L)return;
  stack.push({kind:'lod',idx:entry.idx,json:L.j,label:entry.label});
  L.j=entry.json;E.rebuildLod(L);}
 else{stack.push({kind:'all',lods:VEH.lods.map(L=>L.j),label:entry.label});
  VEH.model.lods=entry.lods;VEH.lods=entry.lods.map((j,i)=>{const old=VEH.lods.find(L=>L.res===j.res);const N=VEH.buildLod(j,i);N.visible=old?old.visible:true;return N;});
  if(VEH.activeLod>=VEH.lods.length)VEH.activeLod=0;
  VEH.anim.build&&VEH.anim.build();}
 VEH.dirty=true;VEH.sel.clear();VEH.picked.faces.clear();VEH.picked.pts.clear();
 VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();VEH.status();render();}
E.undo=function(){const e=VEH.undo.pop();if(!e){VEH.toast('Nic k vrácení');return false;}restore(e,VEH.redo);VEH.toast('Zpět: '+(e.label||''));return true;};
E.redo=function(){const e=VEH.redo.pop();if(!e){return false;}restore(e,VEH.undo);VEH.toast('Znovu: '+(e.label||''));return true;};

// rebuild runtime of a LOD after its JSON changed (keeps visibility/index)
E.rebuildLod=function(L){
 const N=VEH.buildLod(L.j,L.idx);
 if(L.gl){for(const k of ['tri','sel','edge','pts'])if(L.gl[k])try{gl.deleteBuffer(L.gl[k]);}catch(_e){}}
 for(const k of Object.keys(N))L[k]=N[k];
 L.visible=L.visible!==undefined?L.visible:true;L.ptNames=null;L.loosePts=null;L.bind=null;L.gl=null;L.compNames=null;
 E.recomputeProxies(L);
 if(VEH.anim.ready)VEH.anim.apply();};
E.touch=function(L,opts){
 // cheap refresh after in-place edits of L.j
 L.basePos=new Float32Array(L.j.pts);L.curPos=new Float32Array(L.j.pts);L.npts=L.basePos.length/3;
 L.nfaces=L.j.faceNV?L.j.faceNV.length:0;L.ntri=0;for(let f=0;f<L.nfaces;f++)L.ntri+=(L.j.faceNV[f]>=4)?2:(L.j.faceNV[f]===3?1:0);
 L.selNames=Object.keys(L.j.sels||{});L.ptNames=null;L.loosePts=null;L.bind=null;L.compNames=null;
 L.dirtyGeom=true;L.edgesDirty=true;L.dirtySel=true;
 if(!opts||!opts.keepProxies)E.recomputeProxies(L);
 VEH.updateBBox(L);
 if(VEH.anim.ready)VEH.anim.apply();
 VEH.dirty=true;};

// proxies from 'proxy:' selections (same rule as the Python side)
E.recomputeProxies=function(L){
 const out=[];const j=L.j;
 for(const name in j.sels||{}){if(!/^proxy:/i.test(name))continue;const s=j.sels[name];if(s.p.length!==3)continue;
  const body=name.slice(6);const m=body.match(/^(.*)\.(\d+)$/);const path=m?m[1]:body,index=m?parseInt(m[2],10):1;
  const tri=[...s.p].sort((a,b)=>a-b);
  out.push({sel:name,path:path,index:index,tri:tri,faces:[...s.f]});}
 j.proxies=out;L.proxies=out;return out;};

// ---------------------------------------------------------------- points / faces
E.setPoint=function(L,i,xyz){const j=L.j;j.pts[i*3]=xyz[0];j.pts[i*3+1]=xyz[1];j.pts[i*3+2]=xyz[2];};
E.addPoint=function(L,xyz,flags){const j=L.j;j.pts.push(xyz[0],xyz[1],xyz[2]);
 if(j.ptFlags&&j.ptFlags.length)j.ptFlags.push(flags||0);
 if(j.mass&&j.mass.length)j.mass.push(0);
 return j.pts.length/3-1;};
E.addFace=function(L,idx,tex,mat,uvs,flags){const j=L.j;
 const nv=idx.length;const ti=texIndex(L,tex||''),mi=matIndex(L,mat||'');
 j.faceNV.push(nv);for(let k=0;k<4;k++){j.faceV.push(k<nv?idx[k]:0);j.faceN.push(0);
  const uv=uvs&&uvs[k]?uvs[k]:[0,0];j.faceUV.push(k<nv?uv[0]:0,k<nv?uv[1]:0);}
 j.faceFlags.push(flags||0);j.faceTex.push(ti);j.faceMat.push(mi);
 if(!j.normals.length)j.normals.push(0,1,0);
 return j.faceNV.length-1;};
function texIndex(L,tex){let i=L.j.textures.indexOf(tex);if(i<0){L.j.textures.push(tex);i=L.j.textures.length-1;}return i;}
function matIndex(L,mat){let i=L.j.materials.indexOf(mat);if(i<0){L.j.materials.push(mat);i=L.j.materials.length-1;}return i;}

E.removeFaces=function(L,faceSet){
 const j=L.j;const nf=j.faceNV.length;if(!faceSet.size)return;
 const remap=new Int32Array(nf);let k=0;
 const keep=[];for(let f=0;f<nf;f++){if(faceSet.has(f)){remap[f]=-1;continue;}remap[f]=k++;keep.push(f);}
 const pick=(arr,per)=>{const out=new Array(keep.length*per);let o=0;for(const f of keep)for(let q=0;q<per;q++)out[o++]=arr[f*per+q];return out;};
 j.faceNV=pick(j.faceNV,1);j.faceV=pick(j.faceV,4);j.faceN=pick(j.faceN,4);j.faceUV=pick(j.faceUV,8);
 j.faceFlags=pick(j.faceFlags,1);j.faceTex=pick(j.faceTex,1);j.faceMat=pick(j.faceMat,1);
 for(const n in j.sels){const s=j.sels[n];s.f=s.f.map(f=>remap[f]).filter(f=>f>=0);}};
E.removePoints=function(L,ptSet){
 const j=L.j;if(!ptSet.size)return;
 // faces using those points go too
 const dead=new Set();const nf=j.faceNV.length;
 for(let f=0;f<nf;f++)for(let k=0;k<j.faceNV[f];k++)if(ptSet.has(j.faceV[f*4+k])){dead.add(f);break;}
 E.removeFaces(L,dead);
 const n=j.pts.length/3;const remap=new Int32Array(n);let k=0;
 const pts=[],flags=[],mass=[];
 for(let i=0;i<n;i++){if(ptSet.has(i)){remap[i]=-1;continue;}remap[i]=k++;
  pts.push(j.pts[i*3],j.pts[i*3+1],j.pts[i*3+2]);if(j.ptFlags&&j.ptFlags.length)flags.push(j.ptFlags[i]);if(j.mass&&j.mass.length)mass.push(j.mass[i]);}
 j.pts=pts;if(j.ptFlags&&j.ptFlags.length)j.ptFlags=flags;if(j.mass&&j.mass.length)j.mass=mass;
 for(let f=0;f<j.faceNV.length;f++)for(let q=0;q<4;q++){const v=j.faceV[f*4+q];j.faceV[f*4+q]=v>=0&&remap[v]>=0?remap[v]:0;}
 for(const nme in j.sels){const s=j.sels[nme];const np=[],nw=[];
  s.p.forEach((p,ix)=>{if(remap[p]>=0){np.push(remap[p]);if(s.pw)nw.push(s.pw[ix]);}});s.p=np;if(s.pw)s.pw=nw;}
 if(j.sharp)j.sharp=j.sharp.map(([a,b])=>[remap[a],remap[b]]).filter(([a,b])=>a>=0&&b>=0);};

// flat normals for given faces (visual LODs after moving points); the sign
// follows the face's previous normal so the file's own convention survives
E.refreshNormals=function(L,faces){
 const j=L.j;const P=i=>[j.pts[i*3],j.pts[i*3+1],j.pts[i*3+2]];
 for(const f of faces){const nv=j.faceNV[f];if(nv<3)continue;
  const a=P(j.faceV[f*4]),b=P(j.faceV[f*4+1]),c=P(j.faceV[f*4+2]);
  let n=cross(sub3(b,a),sub3(c,a));const l=Math.hypot(...n)||1;n=[n[0]/l,n[1]/l,n[2]/l];
  const oi=j.faceN[f*4];const old=oi>=0&&oi*3+2<j.normals.length?[j.normals[oi*3],j.normals[oi*3+1],j.normals[oi*3+2]]:null;
  if(old&&dot3(old,n)<0)n=[-n[0],-n[1],-n[2]];
  j.normals.push(n[0],n[1],n[2]);const ni=j.normals.length/3-1;
  for(let k=0;k<nv;k++)j.faceN[f*4+k]=ni;}};
E.facesOfPoints=function(L,ptSet){const j=L.j,out=new Set();for(let f=0;f<j.faceNV.length;f++)for(let k=0;k<j.faceNV[f];k++)if(ptSet.has(j.faceV[f*4+k])){out.add(f);break;}return out;};

// ---------------------------------------------------------------- selections
E.createSel=function(L,name,faces,pts){const j=L.j;if(!name)return false;
 if(j.sels[name])return false;
 const P=new Set(pts||[]);for(const f of faces||[])for(let k=0;k<j.faceNV[f];k++)P.add(j.faceV[f*4+k]);
 j.sels[name]={p:[...P].sort((a,b)=>a-b),f:[...(faces||[])].sort((a,b)=>a-b)};L.selNames=Object.keys(j.sels);return true;};
E.renameSel=function(L,oldName,newName){const j=L.j;if(!j.sels[oldName]||!newName||j.sels[newName])return false;
 const out={};for(const k in j.sels)out[k===oldName?newName:k]=j.sels[k];j.sels=out;L.selNames=Object.keys(out);
 if(VEH.sel.has(oldName)){VEH.sel.delete(oldName);VEH.sel.add(newName);}return true;};
E.deleteSel=function(L,name){const j=L.j;if(!j.sels[name])return false;delete j.sels[name];L.selNames=Object.keys(j.sels);VEH.sel.delete(name);return true;};
E.addToSel=function(L,name,faces,pts){const j=L.j;const s=j.sels[name];if(!s)return false;
 const P=new Set(s.p),F=new Set(s.f);for(const p of pts||[])P.add(p);for(const f of faces||[]){F.add(f);for(let k=0;k<j.faceNV[f];k++)P.add(j.faceV[f*4+k]);}
 if(s.pw){const w={};s.p.forEach((p,i)=>w[p]=s.pw[i]);s.p=[...P].sort((a,b)=>a-b);s.pw=s.p.map(p=>w[p]!==undefined?w[p]:1);}else s.p=[...P].sort((a,b)=>a-b);
 s.f=[...F].sort((a,b)=>a-b);return true;};
E.removeFromSel=function(L,name,faces,pts){const j=L.j;const s=j.sels[name];if(!s)return false;
 const F=new Set(faces||[]),P=new Set(pts||[]);
 s.f=s.f.filter(f=>!F.has(f));
 // points: drop explicit ones and those no longer used by remaining faces
 const used=new Set();for(const f of s.f)for(let k=0;k<j.faceNV[f];k++)used.add(j.faceV[f*4+k]);
 const keepIdx=[];s.p.forEach((p,i)=>{if(P.has(p)&&!used.has(p))return;if(F.size&&!used.has(p)&&!P.has(p)&&isFaceOnlyPoint(j,p,F))return;keepIdx.push(i);});
 s.pw=s.pw?keepIdx.map(i=>s.pw[i]):undefined;s.p=keepIdx.map(i=>s.p[i]);if(!s.pw)delete s.pw;return true;};
function isFaceOnlyPoint(j,p,F){for(const f of F)for(let k=0;k<j.faceNV[f];k++)if(j.faceV[f*4+k]===p)return true;return false;}
E.selBounds=function(L,name){const s=VEH.selOf(L,name);if(!s)return null;const mn=[1e9,1e9,1e9],mx=[-1e9,-1e9,-1e9];let any=false;
 const use=i=>{any=true;for(let k=0;k<3;k++){const v=L.curPos[i*3+k];if(v<mn[k])mn[k]=v;if(v>mx[k])mx[k]=v;}};
 for(const i of s.p)use(i);for(const f of s.f)for(let k=0;k<L.j.faceNV[f];k++)use(L.j.faceV[f*4+k]);
 return any?{min:mn,max:mx,center:[(mn[0]+mx[0])/2,(mn[1]+mx[1])/2,(mn[2]+mx[2])/2]}:null;};

// ---------------------------------------------------------------- memory points
E.memLod=function(){return VEH.lods.find(L=>L.kind==='Memory')||null;};
E.setMemPoint=function(L,name,xyzFile){
 L=L||E.memLod();if(!L)return false;
 const s=VEH.selOf(L,name);
 E.snapshot(L,'bod '+name);
 if(s&&s.p.length){const i=s.p[0];E.setPoint(L,i,xyzFile);
  const faces=E.facesOfPoints(L,new Set([i]));if(faces.size&&L.cat==='visual')E.refreshNormals(L,faces);}
 else{const i=E.addPoint(L,xyzFile,0);L.j.sels[name]={p:[i],f:[]};L.selNames=Object.keys(L.j.sels);}
 E.touch(L);return true;};
E.setSelPoints=function(L,name,positionsFile){// move all points of a selection (axis = 2)
 const s=VEH.selOf(L,name);if(!s)return false;E.snapshot(L,'body '+name);
 const idx=[...s.p].sort((a,b)=>a-b);idx.forEach((i,k)=>{if(positionsFile[k])E.setPoint(L,i,positionsFile[k]);});
 E.touch(L);return true;};
E.moveSel=function(L,name,deltaFile){const s=VEH.selOf(L,name);if(!s)return false;
 const P=new Set(s.p);for(const f of s.f)for(let k=0;k<L.j.faceNV[f];k++)P.add(L.j.faceV[f*4+k]);
 for(const i of P){E.setPoint(L,i,[L.j.pts[i*3]+deltaFile[0],L.j.pts[i*3+1]+deltaFile[1],L.j.pts[i*3+2]+deltaFile[2]]);}
 if(L.cat==='visual'){const faces=E.facesOfPoints(L,P);E.refreshNormals(L,faces);}
 return true;};
E.deleteMem=function(L,name){L=L||E.memLod();const s=VEH.selOf(L,name);if(!s)return false;
 E.snapshot(L,'smazat '+name);
 // points used only by this selection go away, shared ones stay
 const others=new Set();for(const n in L.j.sels){if(n===name)continue;for(const p of L.j.sels[n].p)others.add(p);}
 const dead=new Set(s.p.filter(p=>!others.has(p)));
 delete L.j.sels[name];L.selNames=Object.keys(L.j.sels);VEH.sel.delete(name);
 E.removePoints(L,dead);E.touch(L);return true;};

// ---------------------------------------------------------------- proxies
E.nextProxyIndex=function(L,path){let mx=0;for(const p of L.proxies)if(p.path.toLowerCase()===path.toLowerCase())mx=Math.max(mx,p.index);return mx+1;};
E.addProxy=function(L,path,frameFile,scale,boneSel,index){
 E.snapshot(L,'proxy '+path.split(/[\\/]/).pop());
 const s=scale||0.25;const o=frameFile.o,y=frameFile.y,z=frameFile.z;
 const i0=E.addPoint(L,o),i1=E.addPoint(L,VEH.v3.add(o,VEH.v3.scale(y,2*s))),i2=E.addPoint(L,VEH.v3.add(o,VEH.v3.scale(z,s)));
 const f=E.addFace(L,[i0,i1,i2],'','',[[0,0],[0,1],[1,0]]);
 const idx=index||E.nextProxyIndex(L,path);
 const name='proxy:'+path+'.'+String(idx).padStart(3,'0');
 L.j.sels[name]={p:[i0,i1,i2],f:[f]};
 if(boneSel&&L.j.sels[boneSel]){E.addToSel(L,boneSel,[f],[i0,i1,i2]);}
 L.selNames=Object.keys(L.j.sels);E.touch(L);return name;};
E.setProxyFrame=function(L,sel,frameFile,scale){
 const s=L.j.sels[sel];if(!s||s.p.length!==3)return false;
 E.snapshot(L,'proxy posun');
 const idx=[...s.p].sort((a,b)=>a-b);const sc=scale||0.25;
 E.setPoint(L,idx[0],frameFile.o);E.setPoint(L,idx[1],VEH.v3.add(frameFile.o,VEH.v3.scale(frameFile.y,2*sc)));E.setPoint(L,idx[2],VEH.v3.add(frameFile.o,VEH.v3.scale(frameFile.z,sc)));
 E.touch(L);return true;};
E.deleteProxy=function(L,sel){const s=L.j.sels[sel];if(!s)return false;E.snapshot(L,'smazat proxy');
 const pts=new Set(s.p);delete L.j.sels[sel];VEH.sel.delete(sel);E.removePoints(L,pts);L.selNames=Object.keys(L.j.sels);E.touch(L);return true;};
E.setProxyPath=function(L,sel,newPath){const s=L.j.sels[sel];if(!s)return false;E.snapshot(L,'proxy cesta');
 const m=sel.match(/\.(\d+)$/);const idx=m?parseInt(m[1],10):1;const name='proxy:'+newPath+'.'+String(idx).padStart(3,'0');
 if(L.j.sels[name])return false;E.renameSel(L,sel,name);E.touch(L);return name;};
E.copyProxy=function(L,sel,target){const p=L.proxies.find(x=>x.sel===sel);if(!p||!target)return false;
 const fr=VEH.proxyFrame(L,p);
 // rest pose frame (basePos), not the animated one
 const P=i=>[L.basePos[i*3],L.basePos[i*3+1],L.basePos[i*3+2]];const tri=p.tri.map(P);
 const rest={o:tri[0],y:norm3(sub3(tri[1],tri[0])),z:norm3(sub3(tri[2],tri[0]))};rest.x=cross(rest.y,rest.z);
 const bone=VEH.pointSelections(L,p.tri[0]).find(n=>!/^proxy:/i.test(n));
 return E.addProxy(target,p.path,rest,fr.scale,bone&&target.j.sels[bone]?bone:null,p.index);};
// Proxy rotation shown to the user is the rotation RELATIVE to the parent
// (identity = proxy aligned with the vehicle, what every vanilla door/crew
// proxy has). In file space that is simply the frame matrix R_f; expressed
// in engine axes it becomes F R_f F with F = yaw 180 (F = F^-1).
const FYAW=[-1,0,0,0, 0,1,0,0, 0,0,-1,0, 0,0,0,1];
function relToUser(Rf){return VEH.view.space==='file'?Rf:mul(FYAW,mul(Rf,FYAW));}
function canonEuler(e){// prefer the representation with the smallest angles
 const alt=[e[0]+(e[0]>0?-180:180),180-e[1],e[2]+(e[2]>0?-180:180)].map(v=>((v+180)%360+360)%360-180);
 const sum=a=>Math.abs(a[0])+Math.abs(a[1])+Math.abs(a[2]);
 const pick=sum(alt)<sum(e)-1e-6?alt:e;return pick.map(v=>Math.abs(v)<1e-4?0:+v.toFixed(2));}
E.frameFromUser=function(posUser,rotDegUser){
 const o=VEH.userToFile(posUser);
 const Ru=VEH.m4.eulerDeg(rotDegUser[0],rotDegUser[1],rotDegUser[2]);
 const Rf=relToUser(Ru);        // the transform is its own inverse
 return {o:o,x:VEH.m4.applyDir(Rf,[1,0,0]),y:VEH.m4.applyDir(Rf,[0,1,0]),z:VEH.m4.applyDir(Rf,[0,0,1])};};
E.frameToUser=function(fr){
 const Rf=VEH.m4.fromFrame([0,0,0],fr.x,fr.y,fr.z);
 return {pos:VEH.fileToUser(fr.o),rot:canonEuler(VEH.m4.toEulerDeg(relToUser(Rf)))};};

// ---------------------------------------------------------------- properties, mass
E.setProp=function(L,key,value){E.snapshot(L,'vlastnost '+key);const p=L.j.props;const i=p.findIndex(kv=>kv[0].toLowerCase()===key.toLowerCase());
 if(i>=0)p[i][1]=String(value);else p.push([key,String(value)]);VEH.dirty=true;return true;};
E.delProp=function(L,key){E.snapshot(L,'smazat vlastnost '+key);L.j.props=L.j.props.filter(kv=>kv[0].toLowerCase()!==key.toLowerCase());VEH.dirty=true;return true;};
E.massTotal=function(L){return (L.j.mass||[]).reduce((s,v)=>s+v,0);};
E.setMassTotal=function(L,total){const m=L.j.mass;if(!m||!m.length){if(!L.npts)return false;E.snapshot(L,'hmotnost');L.j.mass=new Array(L.npts).fill(total/L.npts);VEH.dirty=true;return true;}
 const cur=E.massTotal(L);E.snapshot(L,'hmotnost');
 if(cur>1e-9){const k=total/cur;for(let i=0;i<m.length;i++)m[i]*=k;}else{for(let i=0;i<m.length;i++)m[i]=total/m.length;}VEH.dirty=true;return true;};
E.compMass=function(L,name){const s=VEH.selOf(L,name);if(!s||!L.j.mass)return 0;let t=0;for(const p of s.p)t+=L.j.mass[p]||0;return t;};
E.setCompMass=function(L,name,kg){const s=VEH.selOf(L,name);if(!s||!s.p.length)return false;
 if(!L.j.mass||!L.j.mass.length)L.j.mass=new Array(L.npts).fill(0);
 E.snapshot(L,'hmotnost '+name);const cur=E.compMass(L,name);
 if(cur>1e-9){const k=kg/cur;for(const p of s.p)L.j.mass[p]*=k;}else{for(const p of s.p)L.j.mass[p]=kg/s.p.length;}VEH.dirty=true;return true;};

// ---------------------------------------------------------------- LODs
E.deleteLod=function(idx){if(VEH.lods.length<=1)return false;E.snapshotAll('smazat LOD');
 VEH.model.lods.splice(idx,1);VEH.lods.splice(idx,1);VEH.lods.forEach((L,i)=>L.idx=i);
 if(VEH.activeLod>=VEH.lods.length)VEH.activeLod=VEH.lods.length-1;VEH.anim.build&&VEH.anim.build();return true;};
E.duplicateLod=function(idx,res){const src=VEH.lods[idx];if(!src)return false;E.snapshotAll('kopie LODu');
 const j=structuredClone(src.j);j.res=+res;const kind=VEH.lodKindOf(+res);j.kind=kind[0];j.cat=kind[1];
 VEH.model.lods.splice(idx+1,0,j);const N=VEH.buildLod(j,idx+1);VEH.lods.splice(idx+1,0,N);VEH.lods.forEach((L,i)=>L.idx=i);
 VEH.activeLod=idx+1;VEH.anim.build&&VEH.anim.build();return true;};
E.setLodRes=function(idx,res){const L=VEH.lods[idx];if(!L)return false;E.snapshotAll('rozlišení LODu');
 L.j.res=+res;const kind=VEH.lodKindOf(+res);L.j.kind=kind[0];L.j.cat=kind[1];L.res=+res;L.kind=kind[0];L.cat=kind[1];L.label=VEH.lodLabel(L.j);L.dirtyGeom=true;return true;};
VEH.lodKindOf=function(res){
 const T=[[1e13,'Geometry'],[2e13,'Geometry Buoyancy'],[4e13,'Geometry PhysX'],[1e15,'Memory'],[2e15,'LandContact'],[3e15,'Roadway'],[4e15,'Paths'],[5e15,'HitPoints'],[6e15,'View Geometry'],[7e15,'Fire Geometry'],[8e15,'View Cargo Geometry'],[9e15,'View Cargo Fire Geometry'],[1e16,'View Commander'],[1.1e16,'View Commander Geometry'],[1.2e16,'View Commander Fire Geometry'],[1.3e16,'View Pilot Geometry'],[1.4e16,'View Pilot Fire Geometry'],[1.5e16,'View Gunner Geometry'],[1.6e16,'View Gunner Fire Geometry'],[1.7e16,'Sub Parts'],[1.8e16,'ShadowVolume View Cargo'],[1.9e16,'ShadowVolume View Pilot'],[2e16,'ShadowVolume View Gunner'],[2.1e16,'Wreck']];
 for(const [v,n] of T){if(Math.abs(res-v)<=v*1e-3){const cat=['Memory','LandContact','Roadway','Paths','HitPoints'].includes(n)?'memory':(n.startsWith('ShadowVolume')?'shadow':'geometry');return [n,cat];}}
 if(res>=10000&&res<20000)return ['ShadowVolume '+(res-10000),'shadow'];
 if(Math.abs(res-1000)<0.5)return ['View Gunner','visual'];if(Math.abs(res-1100)<0.5)return ['View Pilot','visual'];if(Math.abs(res-1200)<0.5)return ['View Cargo','visual'];
 return ['Resolution '+res,'visual'];};

// ---------------------------------------------------------------- save
E.save=async function(path,noBackup){
 if(!VEH.model)return {ok:false,error:'žádný model'};
 const target=path||VEH.path;
 try{
  const lods=VEH.lods.map(L=>L.j);
  const r=await VEH.api.save(target,lods,!noBackup);
  VEH.dirty=false;
  const other=/\.e3m$/i.test(target)!==(VEH.model.format==='E3M');
  if(VEH.e3m)VEH.e3m.saved(r);
  // another format has another set of fields: show the file as it was written
  if(other){await VEH.open(target);if(VEH.e3m)VEH.e3m.saved(r);return r;}
  if(VEH.model.format==='E3M')VEH.model.e3mDraft=!!r.draft;
  if(target!==VEH.path){VEH.path=target;VEH.name=target.split(/[\\/]/).pop();VEH.dir=target.replace(/[\\/][^\\/]*$/,'');VEH.model.path=target;VEH.model.name=VEH.name;}
  VEH.toast('Uloženo '+VEH.name+' ('+Math.round(r.bytes/1024)+' kB'+(r.backup?', záloha '+r.backup.split(/[\\/]/).pop():'')+')');
  VEH.status();VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();
  return r;}
 catch(e){alert('Uložení selhalo: '+e.message);return {ok:false,error:e.message};}};

// ---------------------------------------------------------------- gizmo (translate the selected points / proxy)
// target: {L, pts:[indices], center(file), proxy?:sel}
VEH.gizmoTarget=function(){
 const A=VEH.lods[VEH.activeLod];if(!A||!A.npts)return null;
 const pts=new Set();let proxy=null;
 for(const n of VEH.sel){const s=VEH.selOf(A,n);if(!s)continue;
  if(/^proxy:/i.test(n)){proxy=n;for(const p of s.p)pts.add(p);continue;}
  if(s.f.length)continue;                     // face selections are not dragged (too easy to wreck)
  for(const p of s.p)pts.add(p);}
 for(const p of VEH.picked.pts)pts.add(p);
 if(!pts.size)return null;
 const c=[0,0,0];for(const i of pts){c[0]+=A.curPos[i*3];c[1]+=A.curPos[i*3+1];c[2]+=A.curPos[i*3+2];}
 const k=1/pts.size;return {L:A,pts:[...pts],center:[c[0]*k,c[1]*k,c[2]*k],proxy:proxy};};
const GAX=[[1,0,0],[0,1,0],[0,0,-1]];   // disp-space directions of ENGINE X,Y,Z
const GCOL=[[1,0.3,0.3,1],[0.35,1,0.35,1],[0.35,0.55,1,1]];
function gizLen(){return Math.max(0.15,cam.dist*0.09);}
VEH.drawGizmo=function(mvp,line,point,flushLines,flushPoints){
 const t=VEH.gizmoTarget();if(!t)return;
 const c=VEH.fileToDisp(t.center),L=gizLen();
 for(let a=0;a<3;a++){const d=GAX[a];const tip=[c[0]+d[0]*L,c[1]+d[1]*L,c[2]+d[2]*L];
  const on=VEH.gizmo&&VEH.gizmo.axis===a;
  line(c,tip,on?[1,1,1,1]:GCOL[a]);point(tip,on?[1,1,1,1]:GCOL[a]);}
 point(c,[1,0.9,0.3,1]);
 flushLines(mvp,false);flushPoints(mvp,10,false);};
function axisParam(r,g,ax){// parameter along axis (through g, dir ax) closest to the ray
 const w0=sub3(r.o,g),a=dot3(r.d,r.d),b=dot3(r.d,ax),c=dot3(ax,ax),d=dot3(r.d,w0),e=dot3(ax,w0);
 const den=a*c-b*b;if(Math.abs(den)<1e-9)return null;return (a*e-b*d)/den;}
VEH.gizmoHit=function(e){
 const t=VEH.gizmoTarget();if(!t)return false;
 const mvp=VEH.mvp();const c=VEH.fileToDisp(t.center),L=gizLen();
 const sc=VEH.project(c,mvp);if(!sc)return false;
 let best=-1,bd=12;
 for(let a=0;a<3;a++){const d=GAX[a];const tip=VEH.project([c[0]+d[0]*L,c[1]+d[1]*L,c[2]+d[2]*L],mvp);if(!tip)continue;
  // distance from mouse to the segment
  const vx=tip[0]-sc[0],vy=tip[1]-sc[1],wx=e.clientX-sc[0],wy=e.clientY-sc[1];const l2=vx*vx+vy*vy||1;
  let u=(vx*wx+vy*wy)/l2;u=Math.max(0,Math.min(1,u));const dx=sc[0]+vx*u-e.clientX,dy=sc[1]+vy*u-e.clientY;const dist=Math.hypot(dx,dy);
  if(dist<bd&&u>0.15){bd=dist;best=a;}}
 if(best<0)return false;
 const r=ray(e);const s0=axisParam(r,c,GAX[best]);if(s0===null)return false;
 E.snapshot(t.L,t.proxy?'proxy posun':'posun bodů');
 VEH.gizmo={axis:best,target:t,s0:s0,c:c,orig:t.pts.map(i=>[t.L.j.pts[i*3],t.L.j.pts[i*3+1],t.L.j.pts[i*3+2]]),moved:false};
 return true;};
VEH.gizmoMove=function(e){
 const g=VEH.gizmo;if(!g)return;const r=ray(e);const s=axisParam(r,g.c,GAX[g.axis]);if(s===null)return;
 let d=s-g.s0;
 const snap=VEH.view.snap||0;if(snap>0)d=Math.round(d/snap)*snap;
 // engine-axis delta -> file delta: engine X = -file X, engine Z = -file Z
 const eng=[0,0,0];eng[g.axis]=d;const df=VEH.engToFile(eng);
 g.target.pts.forEach((i,k)=>{const o=g.orig[k];E.setPoint(g.target.L,i,[o[0]+df[0],o[1]+df[1],o[2]+df[2]]);});
 g.moved=true;g.delta=d;
 const L=g.target.L;L.basePos=new Float32Array(L.j.pts);L.curPos.set(L.basePos);L.dirtyGeom=true;L.edgesDirty=true;L.dirtySel=true;
 if(VEH.anim.ready)VEH.anim.apply();
 VEH.ui&&VEH.ui.refreshNumbers&&VEH.ui.refreshNumbers();render();};
VEH.gizmoEnd=function(){const g=VEH.gizmo;VEH.gizmo=null;if(!g)return;
 if(!g.moved){VEH.undo.pop();return;}
 const L=g.target.L;
 if(L.cat==='visual'){E.refreshNormals(L,E.facesOfPoints(L,new Set(g.target.pts)));}
 E.touch(L);VEH.toast('Posun o '+VEH.fmt(g.delta,3)+' m po '+['X','Y','Z'][g.axis]);
 VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();};
E.nudge=function(mvEng){const t=VEH.gizmoTarget();if(!t)return false;
 E.snapshot(t.L,'posun o krok');const df=VEH.engToFile(mvEng);
 for(const i of t.pts)E.setPoint(t.L,i,[t.L.j.pts[i*3]+df[0],t.L.j.pts[i*3+1]+df[1],t.L.j.pts[i*3+2]+df[2]]);
 if(t.L.cat==='visual')E.refreshNormals(t.L,E.facesOfPoints(t.L,new Set(t.pts)));
 E.touch(t.L);VEH.ui&&VEH.ui.refreshNumbers&&VEH.ui.refreshNumbers();render();return true;};
E.deleteHovered=async function(){
 const A=VEH.lods[VEH.activeLod];if(!A)return;
 const prox=[...VEH.sel].filter(n=>/^proxy:/i.test(n));
 const mem=[...VEH.sel].filter(n=>!/^proxy:/i.test(n)&&VEH.selOf(A,n)&&!VEH.selOf(A,n).f.length);
 if(prox.length){if(!await dzConfirm('Smazat proxy '+prox.join(', ')+'?','Smazat'))return;for(const p of prox)E.deleteProxy(A,p);}
 else if(mem.length){if(!await dzConfirm('Smazat body '+mem.join(', ')+' (i jejich body v LODu)?','Smazat'))return;for(const m of mem)E.deleteMem(A,m);}
 else if(VEH.picked.faces.size){if(!await dzConfirm('Smazat '+VEH.picked.faces.size+' ručně vybraných facet?','Smazat'))return;
  E.snapshot(A,'smazat facety');E.removeFaces(A,new Set(VEH.picked.faces));VEH.picked.faces.clear();E.touch(A);}
 else{VEH.toast('Vyber proxy, paměťový bod nebo Ctrl+klikem facety');return;}
 VEH.sel.clear();VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();VEH.status();render();};
})();
