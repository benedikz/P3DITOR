// ============================================================================
// P3DITOR vehicle mode - motions of a skinned E3M: the .e3a clips that lie in
// `anims` beside the model, named <model>_<motion>.e3a.
//
// A clip holds for every bone how it turns and shifts about its rest place,
// relative to the bone above it (velvet-engine crates/velvet_anim/README.md).
// 20_anim.js bends the model; here it only gets the matrices of the moment.
//
//   VEH.motion.play(name, speed) | stop() | seek(name, 0..1) | info()
// ============================================================================
(function(){
const MO=VEH.motion={dir:'',all:[],clips:{},now:null,t:0,speed:1,playing:false,bones:false,floor:true};
const U=VEH.ui,{h,btn,cols,col,rng}=U,M4=VEH.m4;
const NAMES={stand:'stojí',alert:'zbystří',eat:'žere',lie:'leží',sleep:'spí',down:'lehá si',up:'vstává',walk:'krok',pace:'rychlý krok',trot:'klus',lope:'volné skoky',run:'běh',sprint:'úprk',
 howl:'vyje',sneak:'plíží se',bite:'kousne',shake:'otřepe se',leap:'skok',hit:'zásah',twitch:'škubne uchem',swish:'švihne ocasem',rise:'zvedne se',freeze:'přikrčí se',groom:'myje se',
 sit:'sedí',sitdown:'sedá si',situp:'zvedá se',stretch:'protáhne se',threat:'hrozí'};

function unpack(a,b,c){
 const i=(a>>15)|((b>>15)<<1),v=[a&32767,b&32767,c].map(x=>(x/32767*2-1)/Math.SQRT2);
 v.splice(i,0,Math.sqrt(Math.max(0,1-v[0]*v[0]-v[1]*v[1]-v[2]*v[2])));return v;}

async function load(name){
 if(MO.clips[name])return MO.clips[name];
 const c=MO.all.find(x=>x.name===name);if(!c)throw new Error('pohyb '+name+' není: '+MO.all.map(x=>x.name).join(', '));
 const r=await fetch('/api/file?path='+encodeURIComponent(c.path));if(!r.ok)throw new Error(c.path+': HTTP '+r.status);
 const raw=await r.arrayBuffer(),v=new DataView(raw);
 if(String.fromCharCode(...new Uint8Array(raw,0,4))!=='E3A1')throw new Error(c.path+' není .e3a');
 const size=v.getUint32(4,true),head=JSON.parse(new TextDecoder().decode(new Uint8Array(raw,8,size)));
 const wide=head.tracks.reduce((n,t)=>n+(t.turn===true?3:0)+(t.span?3:0),0);
 let at=8+size;const rest=(raw.byteLength-at)/2;
 if(rest<wide*head.frames)throw new Error(c.path+' je neúplný');
 head.data=new Uint16Array(wide*head.frames);for(let i=0;i<head.data.length;i++)head.data[i]=v.getUint16(at+i*2,true);
 head.wide=wide;head.seconds=Math.max(1,head.frames-1)/head.rate;
 return MO.clips[name]=head;}

// bone -> its matrix against the bone above, in file space; null when nothing plays
MO.pose=function(){
 const c=MO.now&&MO.clips[MO.now];if(!c||!MO.at)return null;
 const f=Math.min(c.frames-1,Math.max(0,MO.t*(c.frames-1))),f0=Math.floor(f),f1=Math.min(c.frames-1,f0+1),u=f-f0;
 const out={};let k=0;
 const get=(fr,i)=>c.data[fr*c.wide+i];
 for(const t of c.tracks){
  let q=t.turn,s=t.shift;
  if(t.turn===true){const a=unpack(get(f0,k),get(f0,k+1),get(f0,k+2)),b=unpack(get(f1,k),get(f1,k+1),get(f1,k+2));
   const way=a[0]*b[0]+a[1]*b[1]+a[2]*b[2]+a[3]*b[3]<0?-1:1;
   q=a.map((x,i)=>x*(1-u)+b[i]*way*u);const n=Math.hypot(...q);q=q.map(x=>x/n);k+=3;}
  if(t.span){s=[0,1,2].map(i=>t.from[i]+t.span[i]*(get(f0,k+i)*(1-u)+get(f1,k+i)*u)/65535);k+=3;}
  const o=MO.at[t.bone.toLowerCase()];if(!o)continue;
  // an E3M looks along +z, the LODs here along -z
  const [x,y,z,w]=[-q[0],-q[1],q[2],q[3]],p=[o[0],o[1],-o[2]],d=[s[0],s[1],-s[2]];
  const R=[1-2*(y*y+z*z),2*(x*y+z*w),2*(x*z-y*w),0, 2*(x*y-z*w),1-2*(x*x+z*z),2*(y*z+x*w),0, 2*(x*z+y*w),2*(y*z-x*w),1-2*(x*x+y*y),0, 0,0,0,1];
  out[t.bone.toLowerCase()]=M4.mul(M4.translate([p[0]+d[0],p[1]+d[1],p[2]+d[2]]),M4.mul(R,M4.translate([-p[0],-p[1],-p[2]])));}
 return out;};

function show(){VEH.anim.apply();const r=document.getElementById('vmotion');if(r&&document.activeElement!==r)r.value=MO.t;
 const n=document.getElementById('vmotionT'),c=MO.now&&MO.clips[MO.now];if(n&&c)n.textContent=(MO.t*c.seconds).toFixed(2)+' / '+c.seconds.toFixed(2)+' s';
 render();}

let raf=false,last=0;
function tick(ts){
 const c=MO.now&&MO.clips[MO.now];if(!MO.playing||!c){raf=false;return;}
 const dt=Math.min(0.1,(ts-last)/1000);last=ts;
 let t=MO.t+dt*MO.speed/c.seconds;
 // what does not go round waits a moment at its end, and begins again
 if(t>=1){if(c.loops)t%=1;else if(t<1+0.7*MO.speed/c.seconds){MO.over=t;t=1;}else t=0;}
 else if(MO.t===1&&!c.loops&&MO.over){MO.over+=dt*MO.speed/c.seconds;t=MO.over>1+0.7*MO.speed/c.seconds?0:1;}
 MO.t=t;MO.gone=(MO.gone||0)+dt*MO.speed*(c.travel?c.travel[2]:0)/c.seconds;show();requestAnimationFrame(tick);}

MO.play=async function(name,speed){const c=await load(name);if(speed)MO.speed=+speed;
 if(MO.now!==name){MO.t=0;MO.gone=0;MO.over=0;}
 MO.now=name;MO.playing=true;if(!raf){raf=true;last=performance.now();requestAnimationFrame(tick);}
 U.anim();return {name,seconds:c.seconds,loops:!!c.loops,speed:c.travel?c.travel[2]/c.seconds:0};};
MO.pause=function(){MO.playing=!MO.playing;if(MO.playing&&!raf&&MO.now){raf=true;last=performance.now();requestAnimationFrame(tick);}U.anim();return MO.playing;};
MO.stop=function(){MO.playing=false;MO.now=null;show();U.anim();return true;};
MO.seek=async function(name,t){await load(name);MO.now=name;MO.playing=false;MO.t=Math.max(0,Math.min(1,+t||0));show();U.anim();return MO.info();};
MO.info=function(){return {motions:MO.all.map(c=>c.name),now:MO.now,at:MO.t,speed:MO.speed,playing:MO.playing};};

MO.find=async function(){
 MO.playing=false;MO.now=null;MO.clips={};MO.all=[];MO.at=null;
 const d=VEH.model&&VEH.model.e3m;if(!d||!(d.bones||[]).some(b=>b.at)||!VEH.path)return;
 MO.at={};for(const b of d.bones)MO.at[b.name.toLowerCase()]=b.at||[0,0,0];
 const cut=Math.max(VEH.path.lastIndexOf('/'),VEH.path.lastIndexOf('\\')),stem=VEH.path.slice(cut+1).replace(/\.e3m$/i,'');
 for(const dir of ['anims','../anims']){
  const r=await fetch('/api/browse?ext=e3a&dir='+encodeURIComponent(VEH.path.slice(0,cut+1)+dir));if(!r.ok)continue;
  const j=await r.json();
  MO.all=(j.files||[]).filter(f=>f.name.toLowerCase().startsWith(stem.toLowerCase()+'_')).map(f=>({name:f.name.slice(stem.length+1,-4),path:f.path})).filter(f=>f.name!=='none');
  if(MO.all.length)break;}
 U.anim();};

// ---------------------------------------------------------------- pane
function motionCol(){
 const box=h('div',{}),c=MO.now&&MO.clips[MO.now];
 box.appendChild(h('div',{class:'btns'},btn(MO.playing?'Zastavit':'Pokračovat',()=>MO.pause(),'mini'),btn('Základní postoj',()=>MO.stop(),'mini'),
  btn('Kostra',()=>{MO.bones=!MO.bones;U.anim();render();},'mini'+(MO.bones?' primary':'')),
  btn('Zem',()=>{MO.floor=!MO.floor;U.anim();render();},'mini'+(MO.floor?' primary':'')),
  ...[0.25,0.5,1].map(s=>btn(s+'×',()=>{MO.speed=s;U.anim();},'mini'+(MO.speed===s?' primary':'')))));
 const r=rng(0,1,0.002,MO.t,v=>{if(!MO.now)return;MO.playing=false;MO.t=v;show();});r.id='vmotion';box.appendChild(r);
 box.appendChild(h('p',{class:'note',id:'vmotionT'},c?(MO.t*c.seconds).toFixed(2)+' / '+c.seconds.toFixed(2)+' s':'Vyber pohyb.'));
 const list=h('div',{class:'btns'});
 for(const m of MO.all)list.appendChild(btn(NAMES[m.name]||m.name,()=>MO.play(m.name).catch(e=>VEH.toast(e.message,5000)),'mini'+(MO.now===m.name?' primary':'')));
 box.appendChild(list);return box;}
const pane=U.anim;
U.anim=function(){
 const r=pane.apply(this,arguments),el=document.getElementById('vanim');
 if(el&&MO.all.length){const bones=VEH.model.e3m.bones,by={};for(const b of bones)(by[b.parent||'']=by[b.parent||'']||[]).push(b.name);
  const tree=[],walk=(n,d)=>{tree.push('  '.repeat(d)+n);for(const x of by[n]||[])walk(x,d+1);};for(const n of by['']||[])walk(n,0);
  if(!VEH.anim.sources.length)el.innerHTML='';
  el.prepend(cols(col('Pohyby',motionCol()),col('Kostra, '+bones.length+' kostí',h('pre',{class:'tree'},tree.join('\n')))));}
 return r;};

// ---------------------------------------------------------------- drawn over the model
VEH.drawExtra=function(line,point){
 const A=VEH.anim,F=VEH.fileToDisp;if(!MO.at)return;
 if(MO.floor&&MO.now){
  // the ground goes back under it as fast as it would walk on
  const s=0.25,n=8,off=((MO.gone||0)%s+s)%s;
  for(let i=-n;i<=n;i++){const a=i*s,c=[0.55,0.6,0.7,i?0.25:0.5];
   line(F([a,0,-n*s]),F([a,0,n*s]),c);line(F([-n*s,0,a+off]),F([n*s,0,a+off]),[0.55,0.6,0.7,0.25]);}}
 if(MO.bones)for(const b of VEH.model.e3m.bones){
  const k=b.name.toLowerCase(),me=A.boneMap[k];if(!me)continue;
  const go=(key)=>{const o=MO.at[key],m=A.boneMap[key].M,p=[o[0],o[1],-o[2]];return F([m[0]*p[0]+m[4]*p[1]+m[8]*p[2]+m[12],m[1]*p[0]+m[5]*p[1]+m[9]*p[2]+m[13],m[2]*p[0]+m[6]*p[1]+m[10]*p[2]+m[14]]);};
  const at=go(k);point(at,[0.3,0.95,1,1]);if(me.parent&&MO.at[me.parent]&&me.parent!=='root')line(go(me.parent),at,[0.3,0.95,1,0.9]);}};

// ---------------------------------------------------------------- hooks
const before=VEH.loadJson;
VEH.loadJson=function(){const was=MO.now&&{n:MO.now,t:MO.t,p:MO.playing,path:VEH.path};const r=before.apply(this,arguments);
 MO.find().then(()=>{if(was&&was.path===VEH.path&&MO.all.some(c=>c.name===was.n))(was.p?MO.play(was.n):MO.seek(was.n,was.t));}).catch(e=>VEH.toast(e.message,5000));return r;};
const O=VEH.bridge&&VEH.bridge.ops;
if(O){
 O['motion.list']=()=>MO.info();
 O['motion.play']=(a)=>MO.play(a.name,a.speed);
 O['motion.seek']=(a)=>MO.seek(a.name,a.at);
 O['motion.bones']=(a)=>{MO.bones=a.on!==false;U.anim();render();return MO.bones;};
 O['motion.stop']=()=>MO.stop();}
})();
