// ============================================================================
// P3DITOR - the actor's controls, in the Animace tab beside the model.cfg
// sources (25_actor.js does the skinning).
//
// Pick a clip (tools/anim/clips/*.json, made by clip_lib.py from a vanilla
// .anm) and it plays on the model that is open, as long as the model carries
// the player skeleton's bone selections. Play, pause, loop, speed, scrub, and
// turn the figure; the still model can be hidden so only the dancer is left.
// The clip browser remembers the folder it was last in.
//
// The page animates on requestAnimationFrame, which browsers stop in a hidden
// window: the clip only moves while the editor is on screen.
// ============================================================================
(function(){
const U=VEH.ui,AC=VEH.actor;if(!U||!AC)return;
const {h,btn,lbl,rng,cols,col,empty,chk}=U;
const ico=U.icon;
const DIR_KEY='p3d.actor.dir';
let dir=localStorage.getItem(DIR_KEY)||'';
let listing=null,busy=false,timer=null;

function time(t){return (Math.round(t*10)/10).toFixed(1)+' s';}

function browse(to){
 busy=true;U.anim();
 const q=to?('dir='+encodeURIComponent(to)+'&ext=json'):'ext=json';
 VEH.api.json('/api/browse?'+q).then(j=>{listing=j;dir=j.dir||'';
  if(dir)localStorage.setItem(DIR_KEY,dir);busy=false;U.anim();})
  .catch(e=>{busy=false;listing={dir:dir,error:e.message,dirs:[],files:[]};U.anim();});}

function load(clip){
 if(!VEH.path){VEH.toast('Nejdřív otevři model, na kterém se má klip přehrát.');return;}
 AC.load({model:VEH.path,clip:clip,pos:[0,0,0],yaw:AC.a?AC.a.yaw:180,lod:1})
  .then(()=>{AC.seek(0);U.anim();VEH.toast('Klip načten: '+clip.split(/[\\/]/).pop());})
  .catch(e=>VEH.toast('Klip se nenačetl: '+e.message));}

function tick(){
 const slider=document.getElementById('vactSeek');
 if(!slider||!AC.a){stopTimer();return;}
 if(document.activeElement!==slider)slider.value=AC.t;
 const out=document.getElementById('vactTime');
 if(out)out.textContent=time(AC.t);}

function startTimer(){if(!timer)timer=setInterval(tick,100);}
function stopTimer(){if(timer){clearInterval(timer);timer=null;}}

function controls(){
 const a=AC.a,secs=a.clip.frames/a.clip.fps;
 const play=h('button',{class:'ib',title:AC.playing?'pauza':'přehrát',onclick:()=>{
  if(AC.playing){AC.stop();stopTimer();}else{AC.play(AC.speed||1,AC.loop!==false);startTimer();}
  U.anim();}},ico(AC.playing?'stop':'play'));
 const seek=rng(0,secs,secs/400,Math.min(AC.t,secs),v=>{AC.seek(v);
  const out=document.getElementById('vactTime');if(out)out.textContent=time(v);});
 seek.id='vactSeek';
 const row=h('div',{class:'slider'},seek,h('span',{class:'val',id:'vactTime'},time(AC.t)));
 const speeds=h('div',{class:'btns'});
 for(const s of [0.25,0.5,1,2])speeds.appendChild(btn(s+'x',()=>{AC.speed=s;if(AC.playing)AC.play(s,AC.loop!==false);U.anim();},
  'mini'+((AC.speed||1)===s?' on':'')));
 const turn=h('div',{class:'btns'},
  btn('otočit',()=>{AC.place(null,((AC.a.yaw||0)+180)%360);U.anim();},'mini'),
  btn('na začátek',()=>{AC.seek(0);tick();},'mini'),
  btn('odebrat',()=>{AC.stop();stopTimer();AC.a=null;render();U.anim();},'mini'));
 const loop=h('label',{class:'ck'},h('input',{type:'checkbox',checked:AC.loop!==false,
  onchange:(e)=>{AC.loop=e.target.checked;if(AC.playing)AC.play(AC.speed||1,AC.loop);}}),h('span',{},'smyčka'));
 const solo=h('label',{class:'ck'},h('input',{type:'checkbox',checked:!VEH.lods.some(L=>L.cat==='visual'&&L.visible),
  onchange:(e)=>{VEH.lods.forEach(L=>{if(L.cat==='visual')L.visible=!e.target.checked;});U.lods();render();}}),
  h('span',{},'skrýt nehybný model'));
 const what=h('div',{class:'ct'},(a.clip.meta&&a.clip.meta.anm?String(a.clip.meta.anm).split(/[\\/]/).pop():'klip')
  +' · '+a.clip.frames+' snímků · '+a.clip.fps+' fps · '+time(secs)+' · '+a.binds.length+' kostí');
 if(AC.playing)startTimer();
 return col('Herec',what,h('div',{class:'btns'},play,loop,solo),row,lbl('Rychlost'),speeds,turn);}

function picker(){
 const box=h('div',{class:'vlist'});
 if(busy){box.appendChild(empty('hledám klipy…'));return col('Klipy',box);}
 if(!listing){browse(dir);box.appendChild(empty('hledám klipy…'));return col('Klipy',box);}
 if(listing.error)box.appendChild(empty(listing.error));
 if(listing.parent!==null&&listing.parent!==undefined)
  box.appendChild(h('div',{class:'vrow',onclick:()=>browse(listing.parent)},ico('lod'),h('span',{class:'nm'},'..')));
 for(const d of listing.dirs||[])
  box.appendChild(h('div',{class:'vrow',title:d.path,onclick:()=>browse(d.path)},ico('lod'),h('span',{class:'nm'},d.name)));
 for(const f of listing.files||[])
  box.appendChild(h('div',{class:'vrow',title:f.path,onclick:()=>load(f.path)},ico('anim'),h('span',{class:'nm'},f.name)));
 if(!(listing.dirs||[]).length&&!(listing.files||[]).length)box.appendChild(empty('Tady žádné klipy nejsou.'));
 return col('Klipy'+(listing.dir?' · '+listing.dir:''),box);}

// The Animace tab belongs to the model.cfg sources (30_ui.js); the actor adds
// a column of its own to it, and shows even when the model has no sources.
const sources=U.anim;
U.anim=function(){
 sources();
 const el=document.getElementById('vanim');if(!el)return;
 const mine=[AC.a?controls():null,picker()].filter(Boolean);
 let box=el.querySelector('.cols');
 if(!box){el.innerHTML='';box=cols();el.appendChild(box);}
 for(const c of mine)box.appendChild(c);};
})();
