// ============================================================================
// P3DITOR - actors: a skinned character MLOD played by a clip, next to the
// opened model (a workbench with its lever, a vehicle and its driver...).
//
// A clip (DAYZEROPlus tools/anim/clip.py) holds per frame a 3x4 skinning
// matrix per bone, already in file space: skinned = M * bind point. The
// character's points are skinned on the CPU with the weights of its bone
// selections (the BI character MLODs are weighted to the player skeleton),
// like 20_anim.js does for model.cfg bones.
// Placement: engine space position + yaw (deg, the game's: 0 = facing +Z,
// 90 = facing +X) relative to the opened model.
// drive: {source: [value per frame]} sets the opened model's animation
// sources from the clip (a lever that follows the hand).
//
//   VEH.actor.load({model, clip, pos:[x,y,z], yaw, lod:1})   -> promise
//   VEH.actor.seek(seconds) | play(speed) | stop() | info()
// ============================================================================
(function(){
const AC=VEH.actor={a:null,t:0,playing:false,speed:1};
const M4=VEH.m4;

function waitLods(e){return new Promise((res,rej)=>{const t0=performance.now();
 (function poll(){if(e.lods)return res(e);if(e.err)return rej(new Error(e.err));
  if(performance.now()-t0>30000)return rej(new Error('character model timeout'));setTimeout(poll,50);})();});}

function placeMatrix(pos,yaw){
 // engine: T(pos) * Ry(yaw), the game's yaw turns +Z towards +X; file = F * engine * F, F = diag(-1,1,-1)
 const a=(yaw||0)*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
 // engine rotation about Y taking +Z to +X: x' = x c + z s, z' = -x s + z c
 // conjugated by F: x' = x c + z s, z' = -x s + z c (F commutes with a rotation about Y)
 const p=pos||[0,0,0];
 return [c,0,-s,0, 0,1,0,0, s,0,c,0, -p[0],p[1],-p[2],1];}   // column-major, file space

AC.load=async function(o){
 const e=VEH.proxyModel(o.model);await waitLods(e);
 const res=o.lod||1;
 const L=e.lods.find(l=>l.cat==='visual'&&Math.abs(l.res-res)<1e-6)||e.lods.find(l=>l.cat==='visual')||e.lods[0];
 const r=await fetch('/api/file?path='+encodeURIComponent(o.clip));if(!r.ok)throw new Error('clip: HTTP '+r.status);
 const clip=await r.json();
 // bind: per clip bone, the points and weights of its selection
 const binds=[];
 clip.bones.forEach((n,bi)=>{const s=VEH.selOf(L,n);if(!s||!s.p||!s.p.length)return;
  const idx=Int32Array.from(s.p),w=new Float32Array(idx.length);
  if(s.pw&&s.pw.length===idx.length)for(let k=0;k<idx.length;k++)w[k]=s.pw[k];else w.fill(1);
  binds.push({bi:bi,idx:idx,w:w});});
 AC.a={entry:e,L:L,clip:clip,binds:binds,model:placeMatrix(o.pos,o.yaw),pos:o.pos||[0,0,0],yaw:o.yaw||0,visible:true};
 AC.t=0;AC.apply();render();
 return AC.info();};

AC.place=function(pos,yaw){if(!AC.a)return false;AC.a.pos=pos||AC.a.pos;AC.a.yaw=(yaw===undefined)?AC.a.yaw:yaw;
 AC.a.model=placeMatrix(AC.a.pos,AC.a.yaw);render();return true;};

AC.apply=function(){
 const a=AC.a;if(!a)return;const c=a.clip,L=a.L,nb=c.bones.length;
 const ft=Math.max(0,Math.min(c.frames-1,AC.t*c.fps)),f0=Math.floor(ft),f1=Math.min(c.frames-1,f0+1),u=ft-f0;
 const m0=c.m[f0],m1=c.m[f1];
 const n=L.npts,base=L.basePos,cur=L.curPos,acc=new Float32Array(n*3),ws=new Float32Array(n);
 const M=new Float32Array(12);
 for(const b of a.binds){const o=b.bi*12;for(let k=0;k<12;k++)M[k]=m0[o+k]*(1-u)+m1[o+k]*u;
  for(let k=0;k<b.idx.length;k++){const i=b.idx[k],w=b.w[k];if(!w)continue;
   const x=base[i*3],y=base[i*3+1],z=base[i*3+2];
   acc[i*3]+=w*(M[0]*x+M[1]*y+M[2]*z+M[3]);acc[i*3+1]+=w*(M[4]*x+M[5]*y+M[6]*z+M[7]);acc[i*3+2]+=w*(M[8]*x+M[9]*y+M[10]*z+M[11]);ws[i]+=w;}}
 for(let i=0;i<n;i++){const w=ws[i];
  if(w<=0){cur[i*3]=base[i*3];cur[i*3+1]=base[i*3+1];cur[i*3+2]=base[i*3+2];continue;}
  cur[i*3]=acc[i*3]/w;cur[i*3+1]=acc[i*3+1]/w;cur[i*3+2]=acc[i*3+2]/w;}
 L.dirtyGeom=true;L.edgesDirty=true;
 // the opened model's sources from the clip
 if(c.drive&&VEH.anim&&VEH.anim.ready){for(const src in c.drive){const v=c.drive[src];
  const val=v[f0]*(1-u)+v[f1]*u;VEH.anim.set(src,val,true);}}};

AC.seek=function(s){AC.t=Math.max(0,+s||0);AC.apply();render();return AC.info();};
let raf=false,last=0;
function tick(ts){if(!AC.playing){raf=false;return;}
 const dt=Math.min(0.1,(ts-last)/1000);last=ts;const a=AC.a;if(!a){raf=false;return;}
 const len=(a.clip.frames-1)/a.clip.fps;AC.t+=dt*AC.speed;if(AC.t>len)AC.t=AC.loop?AC.t%len:len;
 AC.apply();render();if(!AC.loop&&AC.t>=len)AC.playing=false;
 requestAnimationFrame(tick);}
AC.play=function(speed,loop){AC.speed=speed||1;AC.loop=!!loop;AC.playing=true;if(!raf){raf=true;last=performance.now();requestAnimationFrame(tick);}return true;};
AC.stop=function(){AC.playing=false;return true;};
AC.clear=function(){AC.a=null;AC.playing=false;render();return true;};
AC.info=function(){const a=AC.a;if(!a)return {loaded:false};
 return {loaded:true,frames:a.clip.frames,fps:a.clip.fps,seconds:(a.clip.frames-1)/a.clip.fps,t:AC.t,bones:a.binds.length,points:a.L.npts,pos:a.pos,yaw:a.yaw,drive:Object.keys(a.clip.drive||{})};};

// drawn by 10_render.js after the opened model's LODs
AC.draw=function(drawLodMesh,nmatOf){const a=AC.a;if(!a||!a.visible)return;
 drawLodMesh(a.L,a.model,nmatOf(a.model),1,true);};
})();
