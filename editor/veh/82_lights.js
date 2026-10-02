// ============================================================================
// P3DITOR vehicle mode - vehicle lights ("Světla" tab).
//
// Switches the car's light functions the way CarScript.UpdateLights does: the
// selection under each function gets the config's lit rvmat (frontReflectorMatOn,
// brakeReflectorMatOn, ...) instead of its off material. Which selection belongs
// to which function follows the vanilla SELECTION_ID order of hiddenSelections
// (0/1 front, 2/3 brake, 4/5 reverse, 6/7 tail, 8 dashboard); the DAYZEROPlus
// extras go by name (light_highbeam_*, light_blinker_1_* left, _2_* right) and
// so does any proxy part's selection of the same family, e.g. a third brake
// light "light_brake_3" on a tailgate proxy. Blinkers blink. Daylight dims
// (view.sun) so the emission reads the way it does at night in game.
// ============================================================================
(function(){
const LT=VEH.lights={on:{},phase:true,timer:0};
VEH.view.sun=VEH.view.sun===undefined?1:VEH.view.sun;
try{const s=parseFloat(localStorage.getItem('p3d.sun'));if(isFinite(s))VEH.view.sun=s;}catch(_e){}

// key, label, hiddenSelections indices, name pattern, config key of the lit rvmat
const FUNCS=[
 {k:'low',     t:'Potkávací',          idx:[0,1], mat:'frontReflectorMatOn'},
 {k:'high',    t:'Dálková',            re:/^light_highbeam/i, mat:'rplHighbeamMatOn'},
 {k:'tail',    t:'Obrysová / koncová', idx:[6,7], mat:'TailReflectorMatOn'},
 {k:'brake',   t:'Brzdová',            idx:[2,3], re:/^light_brake_3/i, mat:'brakeReflectorMatOn'},
 {k:'reverse', t:'Zpátečka',           idx:[4,5], mat:'ReverseReflectorMatOn'},
 {k:'blinkL',  t:'Blinkr levý',        re:/^light_blinker_1_/i, mat:'rplBlinkerMatOn', blink:true},
 {k:'blinkR',  t:'Blinkr pravý',       re:/^light_blinker_2_/i, mat:'rplBlinkerMatOn', blink:true},
 {k:'dash',    t:'Palubka',            idx:[8], mat:'dashboardMatOn'},
];
LT.FUNCS=FUNCS;
const PRESETS=[
 ['Zhasnuto',{}],
 ['Noční jízda',{low:1,tail:1,dash:1}],
 ['Dálková',{low:1,high:1,tail:1,dash:1}],
 ['Brzdění',{low:1,tail:1,brake:1,dash:1}],
 ['Couvání',{low:1,tail:1,reverse:1,dash:1}],
 ['Blinkr vlevo',{low:1,tail:1,blinkL:1,dash:1}],
 ['Výstražná',{blinkL:1,blinkR:1}],
 ['Vše',{low:1,high:1,tail:1,brake:1,reverse:1,blinkL:1,blinkR:1,dash:1}],
];
LT.PRESETS=PRESETS;
function cfg(){return VEH.model&&VEH.model.vehicle&&VEH.model.vehicle.cfg||null;}
function funcOfName(name,cfgIdx){
 for(let i=0;i<FUNCS.length;i++){const F=FUNCS[i];
  if(cfgIdx!==undefined&&cfgIdx>=0&&F.idx&&F.idx.includes(cfgIdx))return i;
  if(F.re&&F.re.test(name||''))return i;}
 return -1;}
LT.matOf=function(i){const c=cfg();return c?(c[FUNCS[i].mat]||null):null;};
// a car may ship lit sheets too (the Jasan: rplLampTexOn for the lamps, rplLensTexOn for the
// tail lens - its script swaps them in with the lit rvmat), so the editor swaps them as well
LT.litTex=function(i,faceTex){const c=cfg();if(!c)return null;const k=FUNCS[i].k;if(k==='dash')return null;
 const on=(k==='tail'?c.rplLensTexOn:c.rplLampTexOn)||null,off=(k==='tail'?c.rplLensTexOff:c.rplLampTexOff)||null;
 // only faces on that very sheet: a selection can also hold faces on another one (the Jasan's
 // side repeaters are on jasan_lights_co, the blades on jasan_lamps_co)
 const norm=s=>String(s||'').toLowerCase().replace(/\//g,'\\').replace(/^\\+/,'');
 if(!on||(off&&faceTex&&norm(faceTex)!==norm(off)))return null;
 return on;};
LT.isLit=function(i){const F=FUNCS[i];if(!LT.on[F.k])return false;return F.blink?LT.phase:true;};

// grouping: hiddenSelections indices as before; selections of a light family that config
// does not list (proxies, extras) get 1000 + function index, so they can be switched too
const fhs0=VEH.faceHiddenSel;
VEH.faceHiddenSel=function(L){
 const out=fhs0(L);
 const c=cfg();if(!c)return out;
 for(const n of L.selNames){if(/^proxy:/i.test(n))continue;
  const i=funcOfName(n);if(i<0)continue;
  const s=L.j.sels[n];if(!s)continue;
  for(const f of s.f)if(out[f]<0)out[f]=1000+i;}
 return out;};
const hs0=VEH.hiddenSel;
VEH.hiddenSel=function(L,g){
 if(g.hs===undefined||g.hs<0)return null;
 const c=cfg();if(!c)return hs0(L,g);
 if(g.hs>=1000){const i=g.hs-1000;
  if(LT.isLit(i)){const m=LT.matOf(i);if(m)return {tex:null,mat:m};}
  return null;}
 const base=hs0(L,g)||{tex:null,mat:null};
 const name=(c.hiddenSelections||[])[g.hs];
 const i=funcOfName(name,g.hs);
 if(i>=0&&LT.isLit(i)){const m=LT.matOf(i);if(m)return {tex:LT.litTex(i,base.tex||g.tex)||base.tex,mat:m};}
 return VEH.view.hiddenCfg?base:null;};

function anyBlink(){return FUNCS.some(F=>F.blink&&LT.on[F.k]);}
function tick(){LT.phase=!LT.phase;render();}
LT.set=function(on,sun){
 if(on){LT.on={};for(const k in on)if(on[k])LT.on[k]=true;}
 if(sun!==undefined){VEH.view.sun=Math.max(0,Math.min(1,+sun));try{localStorage.setItem('p3d.sun',String(VEH.view.sun));}catch(_e){}}
 if(anyBlink()&&!LT.timer){LT.phase=true;LT.timer=setInterval(tick,400);}      // ~75 blinks a minute
 if(!anyBlink()&&LT.timer){clearInterval(LT.timer);LT.timer=0;LT.phase=true;}
 // the rvmats of what just came on: fetched now, not on first draw
 for(let i=0;i<FUNCS.length;i++)if(LT.on[FUNCS[i].k]){const m=LT.matOf(i);if(m)VEH.rvmatGet(m);}
 VEH.ui&&VEH.ui.lightsPane&&VEH.ui.lightsPane();render();
 return LT.describe();};
LT.toggle=function(k){const on=Object.assign({},LT.on);on[k]=!on[k];return LT.set(on);};
LT.describe=function(){
 const c=cfg(),A=VEH.lods[VEH.activeLod];
 return {sun:VEH.view.sun,on:Object.keys(LT.on),hasConfig:!!c,
  funcs:FUNCS.map((F,i)=>({k:F.k,label:F.t,on:!!LT.on[F.k],mat:LT.matOf(i),
   sels:selsOf(i,A)}))};};
function selsOf(i,L){const c=cfg(),F=FUNCS[i],out=[];if(!L)return out;
 if(c&&F.idx)for(const x of F.idx){const n=(c.hiddenSelections||[])[x];if(n&&VEH.selOf(L,n))out.push(n);}
 for(const n of L.selNames)if(F.re&&F.re.test(n)&&!out.includes(n))out.push(n);
 return out;}

// bridge: lights.set {on:{low:1,...}, sun:0.1} / lights.preset {name} / lights.get
function regOps(){const B=VEH.bridge;if(!B||!B.ops){setTimeout(regOps,200);return;}
 B.ops['lights.set']=(a)=>LT.set(a.on||(a.on===null?{}:undefined),a.sun);
 B.ops['lights.preset']=(a)=>{const p=PRESETS.find(x=>x[0].toLowerCase()===String(a.name||'').toLowerCase());if(!p)throw new Error('předvolba: '+PRESETS.map(x=>x[0]).join(', '));return LT.set(p[1],a.sun);};
 B.ops['lights.get']=()=>LT.describe();}
regOps();

// ---------------------------------------------------------------- pane
function paneInit(){const U=VEH.ui;if(!U||!U.h){setTimeout(paneInit,200);return;}
 const {h,btn,lbl,seg,rng,cols,col,empty}=U;
 U.lightsPane=function(){
  const el=document.getElementById('vlight');if(!el)return;el.innerHTML='';
  U.setCount('light',Object.keys(LT.on).length||'');
  const c=cfg(),A=VEH.lods[VEH.activeLod];
  // daylight
  const sv=h('span',{class:'val'},Math.round(VEH.view.sun*100)+' %');
  const sr=rng(0,1,0.01,VEH.view.sun,v=>{VEH.view.sun=v;sv.textContent=Math.round(v*100)+' %';render();});
  sr.onchange=()=>{try{localStorage.setItem('p3d.sun',String(VEH.view.sun));}catch(_e){}};
  const day=col('Denní světlo',h('div',{class:'slider'},sr,sv),
   seg([['1','den'],['0.35','soumrak'],['0.06','noc']],
    String(VEH.view.sun>=0.99?1:(Math.abs(VEH.view.sun-0.35)<0.01?0.35:(Math.abs(VEH.view.sun-0.06)<0.01?0.06:''))),v=>LT.set(undefined,+v)),
   h('p',{class:'note'},'Ztlumí slunce i oblohu. Emise rozsvícených světel zůstává, takže v noci vidíš, jak svítí rvmaty.'));
  // functions
  const grid=h('div',{class:'ltgrid'});
  FUNCS.forEach((F,i)=>{
   const m=LT.matOf(i),sels=selsOf(i,A),can=!!(c&&m&&sels.length);
   const b=h('button',{class:'ltb'+(LT.on[F.k]?' on':'')+(can?'':' dis'),title:(m||'config nemá '+F.mat)+'\n'+(sels.join(', ')||'žádná selekce v LODu'),
    onclick:()=>{if(!can){VEH.toast(!c?'Model nemá třídu v config.cpp':(!m?'Config nemá '+F.mat:'V LODu chybí selekce'));return;}LT.toggle(F.k);}},
    h('i',{class:'dot '+F.k}),h('span',{},F.t));
   grid.appendChild(b);});
  const fcol=col('Funkce',c?grid:empty('Světla se řídí configem vozidla - tenhle model v config.cpp třídu nemá. Otevři model, na který config ukazuje (např. jasan\\DZO_Jasan.p3d).'),
   h('div',{class:'btns'},...PRESETS.map(([n,on])=>btn(n,()=>LT.set(on),'mini'))));
  // what each one uses
  const list=h('div',{class:'vlist'});
  FUNCS.forEach((F,i)=>{const m=LT.matOf(i),sels=selsOf(i,A);
   list.appendChild(h('div',{class:'vrow'+(LT.on[F.k]?' on':''),onclick:()=>{if(sels.length){VEH.sel.clear();for(const n of sels)VEH.sel.add(n);VEH.afterSelChange();}}},
    h('i',{class:'dot '+F.k}),h('span',{class:'nm'},F.t),
    h('span',{class:'ct dim'},m?m.split(/[\\/]/).pop():'—'),
    h('span',{class:'ct'},sels.length?sels.length+' sel':'žádná')));});
  el.appendChild(cols(day,fcol,col('rvmat a selekce',list,h('p',{class:'note'},'Klik na řádek označí selekce té funkce v aktivním LODu. Blinkry blikají jako ve hře.'))));};
 document.head.appendChild(h('style',{},`
  #vui .ltgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:6px}
  #vui .ltb{display:flex;align-items:center;gap:9px;height:34px;padding:0 12px;border:none;border-radius:10px;background:var(--g1);color:var(--text);cursor:pointer;font:600 .74rem 'Inter',sans-serif;text-align:left}
  #vui .ltb:hover{background:var(--g2)}
  #vui .ltb.on{background:#fff;color:#000}
  #vui .ltb.dis{opacity:.38}
  #vui .dot{width:10px;height:10px;border-radius:50%;flex:none;background:#777;box-shadow:0 0 0 1px rgba(255,255,255,.15)}
  #vui .dot.low{background:#f4f1df}#vui .dot.high{background:#dfe9ff}#vui .dot.tail{background:#b3262a}#vui .dot.brake{background:#ff3030}
  #vui .dot.reverse{background:#ffffff}#vui .dot.blinkL,#vui .dot.blinkR{background:#ff9a1f}#vui .dot.dash{background:#7fd0ff}
 `));
 U.lightsPane();}
paneInit();
})();
