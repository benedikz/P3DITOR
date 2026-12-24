// ============================================================================
// P3DITOR vehicle mode - core: state, coordinates, API, events, camera.
//
// Runs inside the sculpt editor page (shares gl, cam, viewMat, persp, mul,
// ray, dzPrompt...). While VEH.active the sculpt handlers are cut off with
// capture-phase listeners and render() is redirected to VEH.render().
//
// Spaces:  file  = what the .p3d stores (X right-in-file, Y up, Z)
//          engine= file yawed 180 deg: (-x, y, -z)  - what GetMemoryPointPos,
//                  Crew, lights and the user's numbers use
//          disp  = engine with Z negated = (-fx, fy, fz): a right-handed copy
//                  for WebGL so the driver's door shows on the left.
// ============================================================================
// every script error goes to the server log too, so a headless test run or
// Claude can read what broke without the devtools open
window.VEH_ERRORS=[];
addEventListener('error',e=>{const rec={msg:String(e.message||e),file:(e.filename||'').split('/').pop(),line:e.lineno||0,col:e.colno||0,t:Date.now()};
 window.VEH_ERRORS.push(rec);
 if(location.protocol.startsWith('http'))try{fetch('/api/jserror',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(rec)});}catch(_e){}});
addEventListener('unhandledrejection',e=>{const rec={msg:'promise: '+String(e.reason&&e.reason.message||e.reason),file:'',line:0,col:0,t:Date.now()};
 window.VEH_ERRORS.push(rec);
 if(location.protocol.startsWith('http'))try{fetch('/api/jserror',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(rec)});}catch(_e){}});
const VEH = window.VEH = {
 active:false, served:location.protocol.startsWith('http'),
 model:null, path:null, dir:'', name:'',
 lods:[], activeLod:0,
 sel:new Set(),            // highlighted selection names (active LOD)
 picked:{faces:new Set(), pts:new Set()},   // hand-picked faces/points (for new selections)
 hover:null,               // {kind:'face'|'pt'|'proxy', ...}
 view:{wire:false, labels:true, proxies:true, proxyMesh:true, geoAlpha:0.38, space:'engine',
       grid:true, shade:'rvmat', memory:true, bbox:false, axes:true, cull:false, hullEdges:true,
       hideUnselected:false, lights:false, maxTex:0},
 marks:[], undo:[], redo:[], dirty:false,
 cache:{tex:new Map(), rvmat:new Map(), proxy:new Map()},
 anim:{values:{}, sources:[], bones:[], playing:{}},
 lastError:null,
};

// ---------------------------------------------------------------- math
VEH.m4 = {
 ident(){return [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1];},
 mul(a,b){return mul(a,b);},                       // column-major, same as editor
 translate(v){return [1,0,0,0, 0,1,0,0, 0,0,1,0, v[0],v[1],v[2],1];},
 scale(s){return [s,0,0,0, 0,s,0,0, 0,0,s,0, 0,0,0,1];},
 axisAngle(ax,ang){const [x,y,z]=norm3(ax),c=Math.cos(ang),s=Math.sin(ang),t=1-c;
  return [t*x*x+c, t*x*y+s*z, t*x*z-s*y, 0,
          t*x*y-s*z, t*y*y+c, t*y*z+s*x, 0,
          t*x*z+s*y, t*y*z-s*x, t*z*z+c, 0,
          0,0,0,1];},
 fromFrame(o,x,y,z){return [x[0],x[1],x[2],0, y[0],y[1],y[2],0, z[0],z[1],z[2],0, o[0],o[1],o[2],1];},
 apply(m,p){const w=m[3]*p[0]+m[7]*p[1]+m[11]*p[2]+m[15]||1;
  return [(m[0]*p[0]+m[4]*p[1]+m[8]*p[2]+m[12])/w,(m[1]*p[0]+m[5]*p[1]+m[9]*p[2]+m[13])/w,(m[2]*p[0]+m[6]*p[1]+m[10]*p[2]+m[14])/w];},
 applyDir(m,d){return [m[0]*d[0]+m[4]*d[1]+m[8]*d[2], m[1]*d[0]+m[5]*d[1]+m[9]*d[2], m[2]*d[0]+m[6]*d[1]+m[10]*d[2]];},
 invertRigid(m){// rotation + translation only
  const r=[m[0],m[4],m[8], m[1],m[5],m[9], m[2],m[6],m[10]];  // transposed 3x3 (rows)
  const t=[m[12],m[13],m[14]];
  const nt=[-(r[0]*t[0]+r[1]*t[1]+r[2]*t[2]), -(r[3]*t[0]+r[4]*t[1]+r[5]*t[2]), -(r[6]*t[0]+r[7]*t[1]+r[8]*t[2])];
  return [r[0],r[3],r[6],0, r[1],r[4],r[7],0, r[2],r[5],r[8],0, nt[0],nt[1],nt[2],1];},
 eulerDeg(x,y,z){// Rz*Ry*Rx applied to column vectors, degrees
  const a=x*Math.PI/180,b=y*Math.PI/180,c=z*Math.PI/180;
  const Rx=VEH.m4.axisAngle([1,0,0],a),Ry=VEH.m4.axisAngle([0,1,0],b),Rz=VEH.m4.axisAngle([0,0,1],c);
  return mul(Rz,mul(Ry,Rx));},
 toEulerDeg(m){// inverse of eulerDeg for a pure rotation (column-major)
  const r00=m[0],r10=m[1],r20=m[2],r21=m[6],r22=m[10],r01=m[4],r11=m[5];
  const sy=Math.sqrt(r00*r00+r10*r10);
  let x,y,z;
  if(sy>1e-6){x=Math.atan2(r21,r22);y=Math.atan2(-r20,sy);z=Math.atan2(r10,r00);}
  else{x=Math.atan2(-r01,r11);y=Math.atan2(-r20,sy);z=0;}
  return [x,y,z].map(v=>v*180/Math.PI);},
};
VEH.v3={add:(a,b)=>[a[0]+b[0],a[1]+b[1],a[2]+b[2]],sub:sub3,scale:(a,s)=>[a[0]*s,a[1]*s,a[2]*s],
 len:a=>Math.hypot(a[0],a[1],a[2]),dot:dot3,cross:cross,norm:norm3,
 lerp:(a,b,t)=>[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t,a[2]+(b[2]-a[2])*t]};

// ---------------------------------------------------------------- spaces
VEH.fileToDisp=p=>[-p[0],p[1],p[2]];
VEH.dispToFile=p=>[-p[0],p[1],p[2]];
VEH.fileToEng=p=>[-p[0],p[1],-p[2]];
VEH.engToFile=p=>[-p[0],p[1],-p[2]];
VEH.dispToEng=p=>[p[0],p[1],-p[2]];
VEH.engToDisp=p=>[p[0],p[1],-p[2]];
// user-facing coordinates (engine or raw file space) <-> file space
VEH.fileToUser=p=>VEH.view.space==='file'?[p[0],p[1],p[2]]:VEH.fileToEng(p);
VEH.userToFile=p=>VEH.view.space==='file'?[p[0],p[1],p[2]]:VEH.engToFile(p);
// matrices: file -> disp is a reflection (det -1); done per point, not in GL
VEH.fmt=(v,d=3)=>(Math.abs(v)<5e-7?0:v).toFixed(d).replace(/\.?0+$/,m=>m.includes('.')?'':m)||'0';
VEH.fmt3=(p,d=3)=>p.map(v=>VEH.fmt(v,d)).join(', ');

// ---------------------------------------------------------------- API
VEH.api={
 async json(url,opt){const r=await fetch(url,opt);
  const t=await r.text();let j;try{j=JSON.parse(t);}catch(_e){throw new Error('server: '+t.slice(0,200));}
  if(!r.ok||(j&&j.ok===false&&j.error))throw new Error(j&&j.error?j.error:('HTTP '+r.status));
  return j;},
 model(path,force){return VEH.api.json('/api/model?path='+encodeURIComponent(path)+(force?'&force=1':''));},
 proxy(path){return VEH.api.json('/api/proxy?path='+encodeURIComponent(path)+'&rel='+encodeURIComponent(VEH.dir||''));},
 rvmat(path){return VEH.api.json('/api/rvmat?path='+encodeURIComponent(path)+'&rel='+encodeURIComponent(VEH.dir||''));},
 browse(dir){return VEH.api.json('/api/browse?dir='+encodeURIComponent(dir||''));},
 texUrl(path){return '/api/tex?path='+encodeURIComponent(path)+'&rel='+encodeURIComponent(VEH.dir||'');},
 save(path,lods,backup){return VEH.api.json('/api/save',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({path:path,lods:lods,backup:backup!==false,source:VEH.model?VEH.model.path:null,e3m:VEH.model&&VEH.model.e3m||null})});},
 shot(png,name,out){return VEH.api.json('/api/shot',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({png:png,name:name,out:out})});},
};

// ---------------------------------------------------------------- toasts + log
VEH.toast=function(text,ms){
 let box=document.getElementById('vtoasts');
 if(!box){box=document.createElement('div');box.id='vtoasts';document.body.appendChild(box);}
 const t=document.createElement('div');t.className='vtoast';t.textContent=text;box.appendChild(t);
 requestAnimationFrame(()=>t.classList.add('on'));
 setTimeout(()=>{t.classList.remove('on');setTimeout(()=>t.remove(),400);},ms||3200);
 VEH.log(text);};
VEH.logLines=[];
VEH.log=function(text){VEH.logLines.push(new Date().toLocaleTimeString()+'  '+text);
 if(VEH.logLines.length>200)VEH.logLines.shift();
 const el=document.getElementById('vlog');if(el){el.textContent=VEH.logLines.slice(-40).join('\n');el.scrollTop=el.scrollHeight;}};
// The status line used to be one string held together by dots and pipes. It
// is now a row of chips in the island's own style, parked top right at the
// island's height, so the model name, the active LOD and the counts each read
// as their own thing instead of running into one another.
VEH.status=function(){
 const st=document.getElementById('stat');if(!st)return;
 st.innerHTML='';
 const chip=(text,cls)=>{const s=document.createElement('span');s.className='sc'+(cls?' '+cls:'');s.textContent=text;st.appendChild(s);return s;};
 if(!VEH.model){chip('vozidlový režim','nm');chip('bez modelu','mut');return;}
 const L=VEH.lods[VEH.activeLod];
 const nm=chip(VEH.name,'nm');nm.title=VEH.path||'';
 if(VEH.dirty)chip('neuloženo','warn');
 if(L){chip(L.label,'hi');if(L.npts){chip(L.npts+' b');chip(L.ntri+' tri');}}
 if(VEH.sel.size)chip([...VEH.sel].slice(0,2).join(', ')+(VEH.sel.size>2?' +'+(VEH.sel.size-2):''),'hi');
 if(VEH.picked.faces.size||VEH.picked.pts.size)chip('ručně '+VEH.picked.faces.size+'f '+VEH.picked.pts.size+'b','hi');
 chip(VEH.view.space==='file'?'soubor':'engine','mut');
 const m=VEH.model;
 if(m.format==='E3M')chip(m.e3mDraft?'E3M koncept':'E3M',m.e3mDraft?'warn':'hi');
 else if(m.format&&m.format!=='MLOD')chip(m.format,'warn');
 if(!m.modelcfg&&m.format!=='E3M')chip('bez model.cfg','mut');
 if(m.errors&&m.errors.length)chip('chyby','warn').title=m.errors.join('\n');};

// ---------------------------------------------------------------- LOD runtime
VEH.lodLabel=function(j){
 const k=j.kind||'';
 if(j.cat==='visual'){
  if(k.startsWith('Resolution'))return 'Vizuální '+VEH.fmt(j.res,3);
  return k;}
 return k;};
VEH.lodKey=function(j){return j.cat==='visual'?String(j.res):j.kind;};

VEH.buildLod=function(j,idx){
 const n=j.pts.length/3;
 const L={j:j,idx:idx,res:j.res,kind:j.kind,cat:j.cat,label:VEH.lodLabel(j),visible:true,
  npts:n,nfaces:j.faceNV?j.faceNV.length:0,ntri:0,
  basePos:new Float32Array(j.pts),        // file space
  curPos:new Float32Array(j.pts),         // after animation
  gl:null,dirtyGeom:true,dirtySel:true,edges:null,
  selNames:Object.keys(j.sels||{}),proxies:j.proxies||[],
  bbox:null,center:[0,0,0]};
 for(let f=0;f<L.nfaces;f++)L.ntri+=(j.faceNV[f]>=4)?2:(j.faceNV[f]===3?1:0);
 VEH.updateBBox(L);
 return L;};
VEH.updateBBox=function(L){
 const p=L.curPos,n=L.npts;
 if(!n){L.bbox=null;L.center=[0,0,0];return;}
 const mn=[1e9,1e9,1e9],mx=[-1e9,-1e9,-1e9];
 for(let i=0;i<n;i++){for(let k=0;k<3;k++){const v=p[i*3+k];if(v<mn[k])mn[k]=v;if(v>mx[k])mx[k]=v;}}
 L.bbox=[mn,mx];L.center=[(mn[0]+mx[0])/2,(mn[1]+mx[1])/2,(mn[2]+mx[2])/2];};
VEH.modelBBox=function(){
 let mn=[1e9,1e9,1e9],mx=[-1e9,-1e9,-1e9],any=false;
 for(const L of VEH.lods){if(!L.bbox||L.cat==='memory'&&VEH.lods.some(o=>o.cat!=='memory'&&o.bbox))continue;
  any=true;for(let k=0;k<3;k++){mn[k]=Math.min(mn[k],L.bbox[0][k]);mx[k]=Math.max(mx[k],L.bbox[1][k]);}}
 if(!any)return [[-1,-1,-1],[1,1,1]];
 return [mn,mx];};

// selection helpers (active LOD unless given)
VEH.selOf=function(L,name){if(!L||!L.j.sels)return null;
 if(L.j.sels[name])return L.j.sels[name];
 const ln=name.toLowerCase();for(const k in L.j.sels)if(k.toLowerCase()===ln)return L.j.sels[k];return null;};
VEH.findLod=function(key){
 if(key===undefined||key===null)return null;
 if(typeof key==='number'&&Number.isInteger(key)&&key>=0&&key<VEH.lods.length&&!(key>=1e3))return VEH.lods[key];
 const s=String(key).toLowerCase().trim();
 if(/^\d+$/.test(s)&&+s<VEH.lods.length&&!VEH.lods.some(L=>String(L.res)===s&&L.cat==='visual'&&+s>=VEH.lods.length))return VEH.lods[+s];
 for(const L of VEH.lods){if(String(L.res)===s||String(L.res).toLowerCase()===s)return L;}
 for(const L of VEH.lods){if(L.kind.toLowerCase()===s||L.label.toLowerCase()===s)return L;}
 const al={geometry:'Geometry',geo:'Geometry',memory:'Memory',mem:'Memory',pamet:'Memory','paměť':'Memory',
  view:'View Geometry',viewgeo:'View Geometry',fire:'Fire Geometry',firegeo:'Fire Geometry',land:'LandContact',
  landcontact:'LandContact',visual:'visual',vis:'visual',shadow:'shadow'};
 if(al[s]){if(al[s]==='visual'||al[s]==='shadow')return VEH.lods.find(L=>L.cat===al[s])||null;
  return VEH.lods.find(L=>L.kind===al[s])||null;}
 const num=parseFloat(s);if(!isNaN(num))return VEH.lods.find(L=>Math.abs(L.res-num)<=Math.abs(num)*1e-6+1e-9)||null;
 return null;};

// ---------------------------------------------------------------- loading
VEH.open=async function(path){
 if(!VEH.served){alert('Vozidlový režim potřebuje běžící server: py mlod_edit.py serve');return false;}
 VEH.toast('Načítám '+path.split(/[\\/]/).pop()+' …');
 let j;
 try{j=await VEH.api.model(path);}catch(e){alert('Model se nenačetl: '+e.message);return false;}
 return VEH.loadJson(j);};
VEH.loadJson=function(j){
 VEH.model=j;VEH.path=j.path;VEH.name=j.name;VEH.dir=j.path.replace(/[\\/][^\\/]*$/,'');
 VEH.undo=[];VEH.redo=[];VEH.dirty=false;VEH.sel.clear();VEH.picked.faces.clear();VEH.picked.pts.clear();
 VEH.marks=[];VEH.hover=null;VEH.cache.proxy.clear();
 VEH.lods=(j.lods||[]).map((l,i)=>l.pts?VEH.buildLod(l,i):{j:l,idx:i,res:l.res,kind:l.kind,cat:l.cat,label:VEH.lodLabel(l),visible:false,npts:0,nfaces:0,ntri:0,bbox:null,proxies:[],selNames:[],curPos:new Float32Array(0),basePos:new Float32Array(0)});
 // default visibility: first visual LOD + memory; geometry hidden until asked
 let firstVis=VEH.lods.findIndex(L=>L.cat==='visual');
 if(firstVis<0)firstVis=0;
 VEH.lods.forEach((L,i)=>{L.visible=(i===firstVis)||L.cat==='memory'&&L.kind==='Memory';});
 VEH.activeLod=firstVis;
 if(VEH.anim&&VEH.anim.build)VEH.anim.build();
 if(VEH.heat&&VEH.heat.load)VEH.heat.load();
 if(!VEH.active)VEH.activate();
 VEH.cameraFit();
 if(VEH.ui&&VEH.ui.rebuild)VEH.ui.rebuild();
 VEH.status();
 try{const rec=JSON.parse(localStorage.getItem('p3d.recent')||'[]').filter(p=>p!==j.path);rec.unshift(j.path);
  localStorage.setItem('p3d.recent',JSON.stringify(rec.slice(0,12)));}catch(_e){}
 const det=j.detection||{};
 VEH.toast((det.isVehicle?'Vozidlo: ':'Model: ')+j.name+' · '+VEH.lods.length+' LODů'+(j.format==='ODOL'?' (ODOL, jen hlavička)':''));
 render();
 return true;};

// ---------------------------------------------------------------- mode switch
VEH.activate=function(){
 if(VEH.active)return;
 VEH.active=true;
 document.body.classList.add('veh');
 for(const id of ['load','imp3d','embed','save','saveAs'])(document.getElementById(id)||{}).style&&(document.getElementById(id).style.display='none');
 const tw=document.getElementById('texwrap');if(tw)tw.style.display='none';
 const tt=document.getElementById('texTab');if(tt)tt.style.display='none';
 if(VEH.ui&&VEH.ui.show)VEH.ui.show(true);
 if(VEH.bridge&&VEH.bridge.start)VEH.bridge.start();
 VEH.status();render();};
VEH.deactivate=function(){
 if(!VEH.active)return;
 VEH.active=false;
 document.body.classList.remove('veh');
 for(const id of ['load','imp3d','embed','save','saveAs']){const b=document.getElementById(id);if(b)b.style.display='';}
 const tw=document.getElementById('texwrap');if(tw)tw.style.display='';
 const tt=document.getElementById('texTab');if(tt)tt.style.display='';
 if(VEH.ui&&VEH.ui.show)VEH.ui.show(false);
 VEH.overlayClear();
 try{rebuild();}catch(_e){render();}};

// render redirect
(function(){const sculptRender=render;
 window.render=render=function(){if(VEH.active){try{VEH.render();}catch(e){VEH.lastError=e;console.error(e);}}else sculptRender();};})();

// ---------------------------------------------------------------- camera
VEH.cameraFit=function(bbox,padding){
 const bb=bbox||VEH.modelBBox();
 const mn=VEH.fileToDisp(bb[0]),mx=VEH.fileToDisp(bb[1]);
 const c=[(mn[0]+mx[0])/2,(mn[1]+mx[1])/2,(mn[2]+mx[2])/2];
 const d=Math.hypot(mx[0]-mn[0],mx[1]-mn[1],mx[2]-mn[2])||1;
 cam.cx=c[0];cam.cy=c[1];cam.cz=c[2];cam.dist=Math.max(0.3,d*(padding||0.95));
 if(!bbox){cam.yaw=-2.35;cam.pitch=0.32;}   // from the front-left, slightly above
 render();};
VEH.cameraFitSelection=function(name){
 const L=VEH.lods[VEH.activeLod];const s=VEH.selOf(L,name);
 if(!s){VEH.toast('Selekce '+name+' v LODu není');return false;}
 const mn=[1e9,1e9,1e9],mx=[-1e9,-1e9,-1e9];let any=false;
 const use=(i)=>{any=true;for(let k=0;k<3;k++){const v=L.curPos[i*3+k];if(v<mn[k])mn[k]=v;if(v>mx[k])mx[k]=v;}};
 for(const i of s.p)use(i);
 for(const f of s.f){const nv=L.j.faceNV[f];for(let k=0;k<nv;k++)use(L.j.faceV[f*4+k]);}
 if(!any)return false;
 for(let k=0;k<3;k++){if(mx[k]-mn[k]<0.2){mn[k]-=0.1;mx[k]+=0.1;}}
 VEH.cameraFit([mn,mx],1.4);return true;};
VEH.cameraSet=function(a){
 if(a.yaw!==undefined)cam.yaw=+a.yaw;if(a.pitch!==undefined)cam.pitch=Math.max(-1.55,Math.min(1.55,+a.pitch));
 if(a.dist!==undefined)cam.dist=Math.max(0.05,+a.dist);
 if(a.target){const d=VEH.engToDisp(a.target);cam.cx=d[0];cam.cy=d[1];cam.cz=d[2];}
 render();return VEH.cameraGet();};
VEH.cameraGet=function(){const vm=viewMat();
 return {yaw:cam.yaw,pitch:cam.pitch,dist:cam.dist,target:VEH.dispToEng([cam.cx,cam.cy,cam.cz]),eye:VEH.dispToEng(vm.eye)};};
VEH.cameraLook=function(fromEng,atEng){
 const f=VEH.engToDisp(fromEng),t=VEH.engToDisp(atEng);
 const d=sub3(f,t);const dist=Math.hypot(d[0],d[1],d[2])||1;
 cam.cx=t[0];cam.cy=t[1];cam.cz=t[2];cam.dist=dist;
 cam.pitch=Math.asin(Math.max(-1,Math.min(1,d[1]/dist)));
 cam.yaw=Math.atan2(d[0],d[2]);
 render();return VEH.cameraGet();};
VEH.proj=function(){const w=innerWidth,h=innerHeight;const far=Math.max(200,cam.dist*40);return persp(0.9,w/h,Math.max(0.01,cam.dist*0.002),far);};
VEH.mvp=function(){return mul(VEH.proj(),viewMat().m);};
VEH.project=function(pDisp,mvp){const m=mvp||VEH.mvp(),w=innerWidth,h=innerHeight;
 const X=m[0]*pDisp[0]+m[4]*pDisp[1]+m[8]*pDisp[2]+m[12];
 const Y=m[1]*pDisp[0]+m[5]*pDisp[1]+m[9]*pDisp[2]+m[13];
 const W=m[3]*pDisp[0]+m[7]*pDisp[1]+m[11]*pDisp[2]+m[15];
 if(W<=1e-6)return null;
 return [(X/W+1)/2*w,(1-Y/W)/2*h,W];};

// ---------------------------------------------------------------- input
VEH.drag=null;VEH.gizmo=null;
VEH.inPanel=function(e){const t=e.target;return !!(t&&t.closest&&t.closest('#ui,#dlg,#vbrowse,#island,.tab,#vtoasts,#vnudge,#vreview,#vclaude,.vpanel'));};
function vehStop(e){e.stopPropagation();e.stopImmediatePropagation&&e.stopImmediatePropagation();}

addEventListener('mousedown',e=>{
 if(!VEH.active||VEH.inPanel(e))return;
 // back in the viewport: a panel field must not keep the keyboard (WSAD, gizmo keys)
 const ae=document.activeElement;if(ae&&ae!==document.body&&ae.blur)ae.blur();
 vehStop(e);
 if(e.button===0){
  if(VEH.gizmoHit&&VEH.gizmoHit(e))return;
  VEH.drag={b:0,x:e.clientX,y:e.clientY,moved:false,shift:e.shiftKey,ctrl:e.ctrlKey,alt:e.altKey};
  return;}
 VEH.drag={b:e.button,x:e.clientX,y:e.clientY,shift:e.shiftKey,moved:false};
},true);
addEventListener('mousemove',e=>{
 if(!VEH.active)return;
 if(VEH.gizmo){vehStop(e);VEH.gizmoMove&&VEH.gizmoMove(e);return;}
 if(VEH.drag){vehStop(e);
  const dx=e.clientX-VEH.drag.x,dy=e.clientY-VEH.drag.y;
  if(Math.abs(dx)+Math.abs(dy)>2)VEH.drag.moved=true;
  if(VEH.drag.b===2&&!VEH.drag.shift){cam.yaw-=dx*0.007;cam.pitch=Math.max(-1.55,Math.min(1.55,cam.pitch+dy*0.007));}
  else if(VEH.drag.b===1||(VEH.drag.b===2&&VEH.drag.shift)){const s=cam.dist*0.0016,vm=viewMat();
   cam.cx-=vm.right[0]*dx*s;cam.cy+=dy*s;cam.cz-=vm.right[2]*dx*s;}
  else if(VEH.drag.b===0){/* left drag without gizmo: nothing (future box select) */}
  VEH.drag.x=e.clientX;VEH.drag.y=e.clientY;render();return;}
 if(VEH.inPanel(e))return;
 vehStop(e);
 VEH.hoverUpdate&&VEH.hoverUpdate(e);
},true);
addEventListener('mouseup',e=>{
 if(!VEH.active)return;
 if(VEH.gizmo){vehStop(e);VEH.gizmoEnd&&VEH.gizmoEnd(e);return;}
 if(VEH.drag){vehStop(e);
  const d=VEH.drag;VEH.drag=null;
  if(d.b===0&&!d.moved&&!VEH.inPanel(e))VEH.click&&VEH.click(e,d);
  else if(d.b===2&&!d.moved&&!VEH.inPanel(e))VEH.contextClick&&VEH.contextClick(e);
  render();}
},true);
addEventListener('dblclick',e=>{
 if(!VEH.active||VEH.inPanel(e))return;vehStop(e);
 const hit=VEH.pick&&VEH.pick(e);
 if(hit&&hit.p){cam.cx=hit.p[0];cam.cy=hit.p[1];cam.cz=hit.p[2];render();}
},true);
addEventListener('contextmenu',e=>{if(VEH.active&&!VEH.inPanel(e)){e.preventDefault();vehStop(e);}},true);
addEventListener('wheel',e=>{
 if(!VEH.active||VEH.inPanel(e))return;
 vehStop(e);e.preventDefault();
 if(e.ctrlKey||e.deltaMode!==0||Math.abs(e.deltaY)>=Math.abs(e.deltaX)){
  cam.dist*=Math.exp((e.deltaMode===0?e.deltaY*0.0012:Math.sign(e.deltaY)*0.12));
  cam.dist=Math.max(0.05,Math.min(800,cam.dist));}
 else{cam.yaw+=e.deltaX*0.005;}
 render();
},{capture:true,passive:false});
addEventListener('keydown',e=>{
 if(!VEH.active)return;
 const tag=e.target&&e.target.tagName;
 // typing in a field keeps every key; a focused slider or checkbox keeps only its arrows
 // and space - WSAD/QE and the shortcuts still reach the viewport (dzTyping, mlod_edit.py)
 if(window.dzTyping?dzTyping(e):(tag==='INPUT'||tag==='SELECT'||tag==='TEXTAREA'))return;
 if(tag==='INPUT'&&/^(Arrow|Page|Home|End| )/.test(e.key))return;
 if(document.getElementById('dlg').classList.contains('on'))return; // dialogs: Enter/Esc handled there
 if(VEH.liv&&VEH.liv.key&&VEH.liv.key(e)){vehStop(e);return;}  // the Polep tab's tools and its own undo / save
 const k=e.key.toLowerCase();
 if(VEH.nudge&&VEH.nudge.active&&!e.ctrlKey&&/^[wsrfadqe1-6]$/.test(k))return;   // the gizmo panel owns its keys (F is not "fit", 1-6 not LODs)
 if(['w','a','s','d','q','e'].includes(k)&&!e.ctrlKey)return;     // fly keys pass through to the sculpt flyer
 vehStop(e);
 if(e.ctrlKey&&k==='z'){e.preventDefault();VEH.edit&&(e.shiftKey?VEH.edit.redo():VEH.edit.undo());return;}
 if(e.ctrlKey&&k==='y'){e.preventDefault();VEH.edit&&VEH.edit.redo();return;}
 if(e.ctrlKey&&k==='s'){e.preventDefault();VEH.edit&&VEH.edit.save();return;}
 if(k==='escape'){VEH.sel.clear();VEH.picked.faces.clear();VEH.picked.pts.clear();VEH.ui&&VEH.ui.refreshSel&&VEH.ui.refreshSel();VEH.status();render();return;}
 if(k==='f'){VEH.cameraFit();return;}
 if(k==='g'){VEH.view.grid=!VEH.view.grid;render();return;}
 if(k==='l'){VEH.view.labels=!VEH.view.labels;render();return;}
 if(k==='x'&&!e.ctrlKey){VEH.view.wire=!VEH.view.wire;VEH.ui&&VEH.ui.syncView&&VEH.ui.syncView();render();return;}
 if(k==='h'){VEH.view.hideUnselected=!VEH.view.hideUnselected;render();return;}
 if(k==='delete'){VEH.edit&&VEH.edit.deleteHovered&&VEH.edit.deleteHovered();return;}
 if(/^[1-9]$/.test(k)){const i=+k-1;if(VEH.lods[i]){VEH.setActiveLod(i);}return;}
 if(k==='0'&&VEH.lods.length){const M=VEH.lods.findIndex(L=>L.kind==='Memory');if(M>=0)VEH.setActiveLod(M);return;}
 // arrows nudge the selected memory point / proxy
 const st=e.shiftKey?0.05:(e.altKey?0.001:0.01);
 const mv={ArrowLeft:[-st,0,0],ArrowRight:[st,0,0],ArrowUp:[0,0,st],ArrowDown:[0,0,-st],PageUp:[0,st,0],PageDown:[0,-st,0]}[e.key];
 if(mv&&VEH.edit&&VEH.edit.nudge){e.preventDefault();VEH.edit.nudge(mv);}
},true);

VEH.setActiveLod=function(i){
 const L=typeof i==='number'?VEH.lods[i]:VEH.findLod(i);if(!L)return false;
 VEH.activeLod=L.idx;L.visible=true;VEH.sel.clear();VEH.picked.faces.clear();VEH.picked.pts.clear();VEH.hover=null;
 VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();VEH.status();render();return true;};

// ---------------------------------------------------------------- overlay (labels)
VEH.overlay=function(){let c=document.getElementById('vlab');
 if(!c){c=document.createElement('canvas');c.id='vlab';document.body.appendChild(c);}
 if(c.width!==innerWidth||c.height!==innerHeight){c.width=innerWidth;c.height=innerHeight;}
 return c;};
VEH.overlayClear=function(){const c=document.getElementById('vlab');if(c)c.getContext('2d').clearRect(0,0,c.width,c.height);};

// ---------------------------------------------------------------- CSS
(function(){const css=`
 body.veh #gl{cursor:crosshair}
 #vlab{position:absolute;left:0;top:0;pointer-events:none;z-index:1}
 #vtoasts{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:60;display:flex;flex-direction:column;gap:6px;align-items:center;pointer-events:none}
 .vtoast{background:rgba(20,20,20,.88);backdrop-filter:blur(16px);border:1px solid rgba(255,255,255,.12);border-radius:10px;
  padding:8px 14px;font:500 12px 'Inter',sans-serif;color:#eee;opacity:0;transform:translateY(8px);transition:opacity .25s,transform .25s;max-width:70vw}
 .vtoast.on{opacity:1;transform:none}
 #vui .vrow{display:flex;align-items:center;gap:6px;padding:3px 4px;border-radius:5px;cursor:pointer;font:12px 'Inter',sans-serif;min-height:24px}
 #vui .vrow:hover{background:var(--panel2)}
 #vui .vrow.on{background:rgba(255,255,255,.12)}
 #vui .vrow.act{outline:1px solid rgba(255,255,255,.35)}
 #vui .vrow .nm{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 #vui .vrow .ct{font:500 10px 'Roboto Mono',monospace;color:var(--mut);white-space:nowrap}
 #vui .eye{width:16px;height:16px;flex:none;border:1px solid var(--border2);border-radius:3px;display:inline-flex;align-items:center;justify-content:center;font-size:10px;color:#fff}
 #vui .eye.on{background:#fff;color:#000}
 #vui .sw{width:10px;height:10px;flex:none;border-radius:2px;border:1px solid rgba(255,255,255,.25)}
 #vui .vlist{max-height:220px;overflow-y:auto;border:1px solid var(--border);padding:3px;margin-top:4px}
 #vui .vlist::-webkit-scrollbar{width:7px}#vui .vlist::-webkit-scrollbar-thumb{background:var(--border2)}
 #vui input[type=text],#vui input[type=search]{width:100%;background:var(--panel2);color:var(--text);border:1px solid var(--border2);padding:5px 7px;font:12px 'Inter',sans-serif;outline:none}
 #vui input[type=text]:focus{border-color:#6a6a74}
 #vui .kv{display:grid;grid-template-columns:auto 1fr;gap:4px 8px;align-items:center;margin:4px 0}
 #vui .kv label{font:500 10px 'Roboto Mono',monospace;color:var(--mut);text-transform:uppercase;letter-spacing:.5px;white-space:nowrap}
 #vui .n3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:4px}
 #vui .badge{display:inline-block;padding:2px 7px;border-radius:9px;font:600 10px 'Inter',sans-serif;letter-spacing:.06em;text-transform:uppercase;border:1px solid var(--border2);color:var(--mut);margin-right:4px}
 #vui .badge.ok{background:#fff;color:#000;border-color:#fff}
 #vui .badge.warn{border-color:#8a6a2a;color:#f0c060}
 #vui .mini{padding:4px 7px;font-size:11px}
 #vui .btns{display:flex;flex-wrap:wrap;gap:2px;margin-top:6px}
 #vui .btns button{margin:0}
 #vui .anim{display:grid;grid-template-columns:1fr 64px 26px;gap:6px;align-items:center;margin:2px 0}
 #vui .anim .nm{font:12px 'Inter',sans-serif;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 #vui .anim input[type=range]{grid-column:1/4;margin:0;height:16px}
 #vui .anim .val{text-align:right}
 #vui pre{font:11px/1.45 'Roboto Mono',monospace;color:var(--mut);white-space:pre-wrap;word-break:break-all;margin:4px 0;max-height:160px;overflow:auto;background:var(--panel2);padding:6px}
 #vui .hint2{font:11px 'Inter',sans-serif;color:var(--mut);margin:4px 0}
 #vui .chk{display:inline-flex;align-items:center;gap:5px;font:12px 'Inter',sans-serif;margin:2px 8px 2px 0;cursor:pointer}
 #vui .chk input{accent-color:#fff}
 #vui .weight{color:#f0c060}
 #vbrowse{position:fixed;inset:0;z-index:900;display:none;align-items:center;justify-content:center;background:rgba(0,0,0,.72)}
 #vbrowse.on{display:flex}
 #vbrowseBox{width:640px;max-width:94vw;max-height:84vh;display:flex;flex-direction:column;background:rgba(20,20,20,.92);backdrop-filter:blur(20px);
  border:1px solid rgba(255,255,255,.1);border-radius:14px;box-shadow:0 16px 48px rgba(0,0,0,.5);padding:16px 18px 14px}
 #vbrowse .ttl{font:600 .74rem 'Inter',sans-serif;letter-spacing:.06em;text-transform:uppercase;color:var(--mut);margin-bottom:8px}
 #vbrowse input{width:100%;background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.1);border-radius:9px;color:#fff;font:12.5px 'Roboto Mono',monospace;padding:8px 10px;outline:none}
 #vbrowse .list{flex:1;overflow:auto;margin-top:8px;border:1px solid rgba(255,255,255,.08);border-radius:8px;min-height:200px}
 #vbrowse .it{display:flex;gap:8px;align-items:center;padding:6px 10px;cursor:pointer;font:12.5px 'Inter',sans-serif;border-bottom:1px solid rgba(255,255,255,.04)}
 #vbrowse .it:hover{background:rgba(255,255,255,.07)}
 #vbrowse .it.on{background:rgba(255,255,255,.14)}
 #vbrowse .it .sz{margin-left:auto;font:10px 'Roboto Mono',monospace;color:var(--mut)}
 #vbrowse .foot{display:flex;gap:8px;justify-content:flex-end;margin-top:12px}
 #vbrowse .foot button{height:32px;border:none;border-radius:8px;padding:0 14px;font:600 .76rem 'Inter',sans-serif;cursor:pointer;background:rgba(255,255,255,.09);color:var(--text)}
 #vbrowse .foot button.primary{background:#fff;color:#000}
 #vbrowse .recent{display:flex;flex-wrap:wrap;gap:4px;margin-top:8px}
 #vbrowse .recent button{height:auto;padding:4px 8px;font:500 11px 'Roboto Mono',monospace;border-radius:6px}
 #island button.vonly{display:none}
 body.veh #island button.vonly{display:inline-flex}
 /* sits clear of the hint line the renderer draws along the bottom of the
    canvas - at bottom:14px the two overlapped and neither could be read */
 #vclaude{position:fixed;left:14px;bottom:40px;z-index:5;display:none;flex-direction:column;gap:5px;padding:6px 10px;
  background:rgba(20,20,20,.85);backdrop-filter:blur(16px);border:1px solid rgba(255,255,255,.1);border-radius:12px;font:600 11px 'Inter',sans-serif;color:var(--text)}
 body.veh #vclaude{display:flex}
 #vclaude .row{display:flex;align-items:center;gap:8px}
 #vclaude .dot{width:8px;height:8px;border-radius:50%;background:#555;flex:none}
 #vclaude .dot.on{background:#7be27b;box-shadow:0 0 8px #7be27b}
 #vclaude .dot.busy{background:#f0c060;box-shadow:0 0 8px #f0c060}
 #vclaude .prog{display:none;flex-direction:column;gap:3px;min-width:210px}
 #vclaude .prog.on{display:flex}
 #vclaude .prog .bar{height:4px;border-radius:2px;background:rgba(255,255,255,.12);overflow:hidden}
 #vclaude .prog .bar i{display:block;height:100%;width:0;border-radius:2px;background:#7be27b;transition:width .25s ease}
 #vclaude .prog.busy .bar i{background:#f0c060}
 #vclaude .prog .lbl{font:500 10px 'Roboto Mono',monospace;color:rgba(255,255,255,.62);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:260px}
`;const s=document.createElement('style');s.textContent=css;document.head.appendChild(s);})();
