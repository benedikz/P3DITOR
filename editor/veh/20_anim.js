// ============================================================================
// P3DITOR vehicle mode - model.cfg skeleton + animations.
//
// Bones come from CfgSkeletons (parents first), animations from CfgModels;
// each animation is attached to the bone named by its selection. A bone's
// matrix is the product of its animations (rotation / rotationX|Y|Z /
// translation / translationX|Y|Z / direct / hide) evaluated from the source
// value in its rest pose, then multiplied by the parent's matrix. Points of
// every LOD whose selection carries a bone name are skinned on the CPU
// (weights from the selection), proxies follow because their triangle is
// made of LOD points, memory points likewise.
//
// Axes: two-point memory selections (first point = start), rotationX/Y/Z and
// translationX/Y/Z use the ENGINE axes (file -X, Y, -Z). translation moves by
// offset x axis vector (RV: offsets are multiples of the axis length).
// ============================================================================
(function(){
const A=VEH.anim;
const M4=VEH.m4;
A.ready=false;A.sources=[];A.srcMap={};A.boneMap={};A.bones=[];A.anims=[];A.values={};A.playing={};A.tweens={};

function num(v,def){
 if(typeof v==='number')return v;
 if(v===undefined||v===null)return def;
 let s=String(v).trim().replace(/^"|"$/g,'').trim();
 if(!s)return def;
 s=s.replace(/\brad\s*\(\s*(-?[\d.]+(?:e-?\d+)?)\s*\)/gi,'($1*0.017453292519943295)').replace(/\brad\s*(-?[\d.]+(?:e-?\d+)?)/gi,'($1*0.017453292519943295)');
 s=s.replace(/\bdeg\s*\(\s*(-?[\d.]+(?:e-?\d+)?)\s*\)/gi,'($1*57.29577951308232)').replace(/\bdeg\s*(-?[\d.]+(?:e-?\d+)?)/gi,'($1*57.29577951308232)');
 if(!/^[\d.eE+\-*/() ]+$/.test(s))return def;
 try{const r=Function('"use strict";return ('+s+')')();return isFinite(r)?r:def;}catch(_e){return def;}}
A.num=num;

function kindOf(src){
 if(/door|dvere|hood|trunk|bonnet|kapota|kufr|ramp/i.test(src))return 'door';
 if(/^wheel|kolo/i.test(src))return 'wheel';
 if(/damper|tlumic|suspension/i.test(src))return 'damper';
 if(/turn|steer|drivingwheel|volant/i.test(src))return 'steer';
 if(/rpm|speed|fuel|gauge|budik|indicator/i.test(src))return 'gauge';
 return 'other';}

A.build=function(){
 A.ready=false;A.sources=[];A.srcMap={};A.boneMap={};A.bones=[];A.anims=[];A.values={};A.playing={};A.tweens={};
 for(const L of VEH.lods){L.bind=null;L.hiddenFaces=null;}
 const mc=VEH.model&&VEH.model.modelcfg;
 if(!mc)return false;
 for(const pair of mc.bones||[]){const b=String(pair[0]),p=String(pair[1]||'');const lb=b.toLowerCase();
  if(A.boneMap[lb])continue;
  A.boneMap[lb]={name:b,key:lb,parent:p.toLowerCase(),anims:[],children:[],M:M4.ident(),hidden:false};A.bones.push(lb);}
 for(const a of mc.animations||[]){
  const sel=String(a.selection||'').toLowerCase();if(!sel)continue;
  if(!A.boneMap[sel]){A.boneMap[sel]={name:a.selection,key:sel,parent:'',anims:[],children:[],M:M4.ident(),hidden:false,implicit:true};A.bones.push(sel);}
  const an={name:a.name,type:String(a.type||'rotation').toLowerCase(),source:String(a.source||'').toLowerCase(),sourceName:String(a.source||''),
   selection:sel,axis:String(a.axis||'').toLowerCase(),begin:String(a.begin||'').toLowerCase(),end:String(a.end||'').toLowerCase(),
   memory:num(a.memory,1),minValue:num(a.minValue,num(a.minPhase,0)),maxValue:num(a.maxValue,num(a.maxPhase,1)),
   angle0:num(a.angle0,0),angle1:num(a.angle1,0),offset0:num(a.offset0,0),offset1:num(a.offset1,0),
   hideValue:num(a.hideValue,0.5),unHideValue:num(a.unHideValue,-1),sourceAddress:String(a.sourceAddress||'clamp').toLowerCase(),
   initPhase:num(a.initPhase,0),axisPos:a.axisPos,axisDir:a.axisDir,angle:num(a.angle,0),axisOffset:a.axisOffset,raw:a};
  A.boneMap[sel].anims.push(an);A.anims.push(an);
  if(!an.source)continue;
  let s=A.srcMap[an.source];
  if(!s){s={key:an.source,name:an.sourceName,min:an.minValue,max:an.maxValue,anims:[],kind:kindOf(an.source),loop:false};A.srcMap[an.source]=s;A.sources.push(s);}
  s.min=Math.min(s.min,an.minValue);s.max=Math.max(s.max,an.maxValue);s.anims.push(an.name);
  if(a.start!==undefined&&s.init===undefined)s.init=num(a.start);   // E3M carries the rest value itself
  if(an.sourceAddress==='loop')s.loop=true;}
 // AnimationSources from config: user sources without animations still count (initPhase)
 const cfgSrc=VEH.model.vehicle&&VEH.model.vehicle.cfg&&VEH.model.vehicle.cfg.AnimationSources;
 if(cfgSrc&&typeof cfgSrc==='object'){for(const k in cfgSrc){const lk=k.toLowerCase();const s=A.srcMap[lk];
  if(s){s.user=true;const ip=num(cfgSrc[k]&&cfgSrc[k].initPhase,null);if(ip!==null)s.init=ip;}}}
 for(const s of A.sources){
  if(s.max<=s.min)s.max=s.min+1;
  s.value=(s.init!==undefined)?s.init:((s.min<=0&&s.max>=0)?0:s.min);
  A.values[s.key]=s.value;}
 // children lists, topological order (parents first)
 for(const lb of A.bones){const b=A.boneMap[lb];if(b.parent&&A.boneMap[b.parent])A.boneMap[b.parent].children.push(lb);}
 const order=[];const seen=new Set();
 const visit=(lb,depth)=>{if(seen.has(lb)||depth>40)return;const b=A.boneMap[lb];if(b.parent&&A.boneMap[b.parent]&&!seen.has(b.parent))visit(b.parent,depth+1);seen.add(lb);order.push(lb);};
 for(const lb of A.bones)visit(lb,0);
 A.order=order;
 A.ready=true;
 A.apply();
 return true;};

// ---------------------------------------------------------------- axes
function memoryLod(){return VEH.lods.find(L=>L.kind==='Memory')||null;}
function selPoints(L,name){const s=VEH.selOf(L,name);if(!s)return null;
 const idx=[...s.p].sort((a,b)=>a-b);return idx.map(i=>[L.basePos[i*3],L.basePos[i*3+1],L.basePos[i*3+2]]);}
const ENGINE_AXIS={x:[-1,0,0],y:[0,1,0],z:[0,0,-1]};   // engine axes expressed in file space
function axisOf(an,L){
 // returns {a,b,dir} in file space or null
 let pts=null;
 const src=(an.memory===0)?L:(memoryLod()||L);
 if(an.begin&&an.end){const pa=selPoints(src,an.begin),pb=selPoints(src,an.end);
  if(pa&&pa.length&&pb&&pb.length)pts=[pa[0],pb[0]];}
 else if(an.axis){pts=selPoints(src,an.axis);if(!pts&&src!==L)pts=selPoints(L,an.axis);}
 const t=an.type;
 const fixed=t.endsWith('x')?ENGINE_AXIS.x:(t.endsWith('y')?ENGINE_AXIS.y:(t.endsWith('z')?ENGINE_AXIS.z:null));
 if(pts&&pts.length>=2){
  const a=pts[0],b=pts[1];
  if(fixed){const c=[(a[0]+b[0])/2,(a[1]+b[1])/2,(a[2]+b[2])/2];return {a:c,b:VEH.v3.add(c,fixed),dir:fixed,len:1};}
  const d=sub3(b,a);const len=Math.hypot(...d);return {a:a,b:b,dir:len>1e-9?VEH.v3.scale(d,1/len):[0,1,0],len:len};}
 if(pts&&pts.length===1){const a=pts[0];const dir=fixed||[0,1,0];return {a:a,b:VEH.v3.add(a,dir),dir:dir,len:1};}
 if(fixed)return {a:[0,0,0],b:fixed,dir:fixed,len:1};
 return null;}

function phase(an,value){
 const mn=an.minValue,mx=an.maxValue;
 let t=(mx===mn)?0:(value-mn)/(mx-mn);
 if(an.sourceAddress==='loop'){t=t-Math.floor(t);}
 else if(an.sourceAddress==='mirror'){const u=t/2-Math.floor(t/2);t=u<0.5?u*2:2-u*2;}
 else t=Math.max(0,Math.min(1,t));
 return t;}

// matrix (file space) for one animation at the current source value
function animMatrix(an,L,out){
 const v=A.values[an.source]!==undefined?A.values[an.source]:0;
 const t=phase(an,v);
 const ty=an.type;
 if(ty==='hide'){const hid=t>=an.hideValue&&!(an.unHideValue>=0&&t>=an.unHideValue&&an.unHideValue>an.hideValue);out.hidden=out.hidden||hid;return null;}
 if(ty.startsWith('rotation')){
  const ax=axisOf(an,L);if(!ax)return null;
  const ang=an.angle0+(an.angle1-an.angle0)*t;
  return mul(M4.translate(ax.a),mul(M4.axisAngle(ax.dir,ang),M4.translate(VEH.v3.scale(ax.a,-1))));}
 if(ty.startsWith('translation')){
  const ax=axisOf(an,L);if(!ax)return null;
  const off=an.offset0+(an.offset1-an.offset0)*t;
  const fixed=ty.length>11;
  const d=fixed?VEH.v3.scale(ax.dir,off):VEH.v3.scale(sub3(ax.b,ax.a),off);
  return M4.translate(d);}
 if(ty==='direct'){
  const pos=Array.isArray(an.axisPos)?an.axisPos.map(Number):[0,0,0];
  const dir=Array.isArray(an.axisDir)?norm3(an.axisDir.map(Number)):[0,1,0];
  const posF=VEH.engToFile(pos),dirF=VEH.engToFile(dir);
  const ang=an.angle*t;
  let M=mul(M4.translate(posF),mul(M4.axisAngle(dirF,ang),M4.translate(VEH.v3.scale(posF,-1))));
  if(Array.isArray(an.axisOffset)){M=mul(M4.translate(VEH.engToFile(an.axisOffset.map(Number)).map(x=>x*t)),M);}
  return M;}
 return null;}

// ---------------------------------------------------------------- bindings + skinning
function buildBind(L){
 const bones=[];let any=false;
 for(const lb of A.order){const s=VEH.selOf(L,lb);if(!s||!s.p.length)continue;
  const idx=Int32Array.from(s.p);const w=new Float32Array(idx.length);
  if(s.pw&&s.pw.length===idx.length)for(let k=0;k<idx.length;k++)w[k]=s.pw[k];else w.fill(1);
  bones.push({key:lb,idx:idx,w:w,faces:s.f});any=true;}
 return {bones:bones,any:any};}

A.apply=function(){
 if(!A.ready)return;
 // bone matrices, parents first; axes are looked up per LOD only for memory=0
 const memL=memoryLod(),moves=VEH.motion&&VEH.motion.pose();
 for(const lb of A.order){const b=A.boneMap[lb];
  const out={hidden:false};let M=moves&&moves[lb]||M4.ident();
  for(const an of b.anims){const m=animMatrix(an,memL||VEH.lods[0],out);if(m)M=mul(m,M);}
  const par=b.parent&&A.boneMap[b.parent];
  b.local=M;b.hidden=out.hidden||(par?par.hidden:false);
  b.M=par?mul(par.M,M):M;}
 for(const L of VEH.lods){
  if(!L.npts||moves&&VEH.motion.playing&&!L.visible)continue;
  if(!L.bind)L.bind=buildBind(L);
  const hidden=new Set();
  if(!L.bind.any){continue;}
  const n=L.npts,base=L.basePos,cur=L.curPos;
  const acc=new Float32Array(n*3),ws=new Float32Array(n);
  // the turn each point gets (file space, 3x3 by columns): its normals turn with it
  const rot=new Float32Array(n*9);
  for(const bd of L.bind.bones){const b=A.boneMap[bd.key];const M=b.M;
   if(b.hidden)for(const f of bd.faces)hidden.add(f);
   for(let k=0;k<bd.idx.length;k++){const i=bd.idx[k],w=bd.w[k];if(!w)continue;
    const x=base[i*3],y=base[i*3+1],z=base[i*3+2];
    acc[i*3]+=w*(M[0]*x+M[4]*y+M[8]*z+M[12]);acc[i*3+1]+=w*(M[1]*x+M[5]*y+M[9]*z+M[13]);acc[i*3+2]+=w*(M[2]*x+M[6]*y+M[10]*z+M[14]);ws[i]+=w;
    for(let c=0;c<3;c++)for(let r=0;r<3;r++)rot[i*9+c*3+r]+=w*M[c*4+r];}}
  for(let i=0;i<n;i++){const rest=Math.max(0,1-ws[i]);if(rest>0){rot[i*9]+=rest;rot[i*9+4]+=rest;rot[i*9+8]+=rest;}}
  L.curRot=rot;L.rotOn=ws;
  for(let i=0;i<n;i++){const w=ws[i];
   if(w<=0){cur[i*3]=base[i*3];cur[i*3+1]=base[i*3+1];cur[i*3+2]=base[i*3+2];continue;}
   const rest=Math.max(0,1-w),d=Math.max(1,w);
   cur[i*3]=(acc[i*3]+rest*base[i*3])/d;cur[i*3+1]=(acc[i*3+1]+rest*base[i*3+1])/d;cur[i*3+2]=(acc[i*3+2]+rest*base[i*3+2])/d;}
  const hadHidden=L.hiddenFaces&&L.hiddenFaces.size;
  L.hiddenFaces=hidden.size?hidden:null;
  L.dirtyGeom=true;L.edgesDirty=true;L.dirtySel=true;
  if(hadHidden||hidden.size)L.dirtyGeom=true;
  VEH.updateBBox(L);}
 // proxy models are rigid; their frames follow the parent's points automatically
 };

A.set=function(src,value,noRender){
 const key=String(src).toLowerCase();
 let s=A.srcMap[key];
 if(!s){const byName=A.sources.find(x=>x.name.toLowerCase()===key);if(byName)s=byName;}
 if(!s)return false;
 s.value=+value;A.values[s.key]=+value;
 A.apply();
 if(VEH.ui&&VEH.ui.syncAnim)VEH.ui.syncAnim(s.key);
 if(!noRender)render();
 return true;};
A.reset=function(){for(const k in A.playing)delete A.playing[k];for(const k in A.tweens)delete A.tweens[k];
 for(const s of A.sources){s.value=(s.init!==undefined)?s.init:((s.min<=0&&s.max>=0)?0:s.min);A.values[s.key]=s.value;}
 A.apply();if(VEH.ui&&VEH.ui.syncAnim)VEH.ui.syncAnim();render();};

// smooth change (doors) and continuous play (wheels)
let rafOn=false,rafLast=0;
function tick(ts){
 if(!rafOn)return;
 const dt=Math.min(0.1,(ts-rafLast)/1000);rafLast=ts;
 let busy=false;
 for(const k in A.playing){const s=A.srcMap[k];if(!s){delete A.playing[k];continue;}
  let v=A.values[k]+A.playing[k]*dt;
  if(s.loop){const span=s.max-s.min;v=s.min+((v-s.min)%span+span)%span;}else v=Math.max(s.min,Math.min(s.max,v));
  s.value=v;A.values[k]=v;busy=true;}
 for(const k in A.tweens){const tw=A.tweens[k];const s=A.srcMap[k];if(!s){delete A.tweens[k];continue;}
  const t=Math.min(1,(ts-tw.t0)/tw.ms);const e=t<0.5?2*t*t:1-Math.pow(-2*t+2,2)/2;
  s.value=tw.from+(tw.to-tw.from)*e;A.values[k]=s.value;busy=true;
  if(t>=1)delete A.tweens[k];}
 if(busy){A.apply();if(VEH.ui&&VEH.ui.syncAnim)VEH.ui.syncAnim();render();}
 if(Object.keys(A.playing).length||Object.keys(A.tweens).length)requestAnimationFrame(tick);else rafOn=false;}
function kick(){if(!rafOn){rafOn=true;rafLast=performance.now();requestAnimationFrame(tick);}}
A.tween=function(src,to,ms){const key=String(src).toLowerCase();const s=A.srcMap[key];if(!s)return false;
 A.tweens[key]={from:A.values[key],to:+to,t0:performance.now(),ms:ms||600};kick();return true;};
A.play=function(src,speed){const key=String(src).toLowerCase();if(!A.srcMap[key])return false;
 if(!speed){delete A.playing[key];return true;}A.playing[key]=+speed;kick();return true;};
A.stopAll=function(){for(const k in A.playing)delete A.playing[k];};
A.doors=function(open){let n=0;for(const s of A.sources){if(s.kind!=='door')continue;
 A.tween(s.key,open?s.max:s.min,650);n++;}return n;};
A.wheels=function(on){let n=0;for(const s of A.sources){if(s.kind!=='wheel')continue;
 if(on)A.play(s.key,(s.max-s.min)*0.6);else delete A.playing[s.key];n++;}return n;};

// info for UI / bridge
// a model with no model.cfg has an order but no bone records: skip those keys
// instead of throwing (the bridge 'open' op died on the first skeleton-less p3d)
A.describe=function(){return {ready:A.ready,bones:(A.order||[]).filter(k=>A.boneMap&&A.boneMap[k]).map(k=>({name:A.boneMap[k].name,parent:A.boneMap[k].parent,anims:(A.boneMap[k].anims||[]).map(a=>a.name),hidden:!!A.boneMap[k].hidden})),
 sources:(A.sources||[]).map(s=>({name:s.name,key:s.key,min:s.min,max:s.max,value:A.values[s.key],kind:s.kind,loop:s.loop,anims:s.anims,playing:A.playing[s.key]||0}))};};
})();
