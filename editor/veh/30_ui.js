// ============================================================================
// P3DITOR vehicle mode - bottom dock.
//
// The panel used to be a 340px column on the right with eight accordions
// stacked in it, so most of the screen was model and the controls queued up
// in a single narrow file. Lists were capped at 220px and scrolled inside a
// panel that also scrolled; a selection list next to its detail was simply
// not possible at that width.
//
// It is now a dock along the bottom edge, the place Cinema 4D and Blender put
// the editor you keep reaching for. The sections became TABS, so one thing is
// on screen at a time instead of eight, and the full window width lets each
// tab lay itself out in columns - list beside detail, checkboxes in a real
// grid. Drag the top edge to resize, click the active tab to fold it away.
//
// Controls are drawn here rather than inherited from the browser: checkbox,
// segmented switch, slider and the drag-to-scrub number field. Native ones
// carry their own platform look and break the surface.
// ============================================================================
(function(){
const U=VEH.ui={};
const E=()=>VEH.edit;
VEH.view.hiddenCfg=true;VEH.view.snap=0;

// ---------------------------------------------------------------- DOM helpers
function h(tag,attrs,...kids){const el=document.createElement(tag);
 if(attrs)for(const k in attrs){const v=attrs[k];if(k==='class')el.className=v;else if(k==='style')el.style.cssText=v;else if(k.startsWith('on'))el[k]=v;else if(k==='html')el.innerHTML=v;else if(v!==undefined&&v!==null)el.setAttribute(k,v);}
 for(const kd of kids.flat()){if(kd===null||kd===undefined)continue;el.appendChild(typeof kd==='string'?document.createTextNode(kd):kd);}
 return el;}
function btn(label,onclick,cls){return h('button',{class:cls||'',onclick:onclick},label);}
function lbl(text){return h('div',{class:'lbl'},text);}
function sub(text){return h('div',{class:'sub'},text);}

// ---------------------------------------------------------------- icons
// 24x24, stroke only, currentColor, so one set reads on any panel shade.
const ICONS={
 e3m:'M12 2.5l8.2 4.75v9.5L12 21.5l-8.2-4.75v-9.5L12 2.5zM8.5 9h7M8.5 12h5M8.5 15h7',
 view:'M1.5 12S5.5 5 12 5s10.5 7 10.5 7-4 7-10.5 7S1.5 12 1.5 12z|c12,12,3',
 lod:'M12 2.5 2.5 7.2 12 11.9l9.5-4.7L12 2.5zM2.5 16.8 12 21.5l9.5-4.7M2.5 12 12 16.7 21.5 12',
 sel:'M3.5 3.5l6.4 15.4 2.3-6.7 6.7-2.3L3.5 3.5z',
 proxy:'M21 16V8l-9-5-9 5v8l9 5 9-5zM3.3 7.5 12 12.4l8.7-4.9M12 21.6V12.4',
 mem:'|c12,12,8|c12,12,3.2M12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3',
 props:'M4 21v-6M4 11V3M12 21v-9M12 8V3M20 21v-4M20 13V3M1.5 15h5M9.5 8h5M17.5 17h5',
 mat:'M3 3h18v18H3zM3 15l5-5 4 4 3-3 6 6',
 anim:'M22 12h-4l-3 8.5L9 3.5 6 12H2',
 claude:'M4 17.5l6-5.5-6-5.5M12.5 19h7.5',
 help:'M9 9a3 3 0 1 1 4.2 2.8c-.8.4-1.2 1-1.2 1.9v.4M12 17.6v.1|c12,12,9.5',
 chev:'M6 9.5l6 6 6-6',
 check:'M4.5 12.5l5 5 10-11',
 eye:'M1.5 12S5.5 5 12 5s10.5 7 10.5 7-4 7-10.5 7S1.5 12 1.5 12z|c12,12,3',
 eyeoff:'M10.6 5.2A9.9 9.9 0 0 1 12 5c6.5 0 10.5 7 10.5 7a18 18 0 0 1-3.2 4M6.2 6.6A17.6 17.6 0 0 0 1.5 12S5.5 19 12 19c1.9 0 3.5-.6 4.9-1.4M2.5 2.5l19 19',
 frame:'M3 8.5V3h5.5M21 8.5V3h-5.5M3 15.5V21h5.5M21 15.5V21h-5.5',
 undo:'M3.5 8.5h11a5.5 5.5 0 0 1 0 11H8M3.5 8.5 8 4M3.5 8.5 8 13',
 reload:'M20.5 12a8.5 8.5 0 1 1-2.6-6.1M20.5 4v5h-5',
 plus:'M12 5v14M5 12h14',
 trash:'M4 6.5h16M9.5 6.5V4h5v2.5M6.5 6.5 7.5 21h9l1-14.5',
 play:'M6.5 4.5 19 12 6.5 19.5z',
 stop:'M6 6h12v12H6z',
 search:'|c11,11,7M16.2 16.2 21.5 21.5',
 folder:'M2.5 6.5a2 2 0 0 1 2-2h4l2 2.5h9a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-15a2 2 0 0 1-2-2z',
 save:'M4.5 3.5h11L20.5 8.5v12h-16zM8 3.5v6h8v-6M8 20.5v-7h8v7',
 saveas:'M4.5 3.5h11L20.5 8.5v12h-16zM12 11v7M8.5 14.5 12 11l3.5 3.5',
 camera:'M3 8.5h3.5L8 6h8l1.5 2.5H21v11H3zM12 17a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7z',
 sculpt:'M14.5 3.5 20.5 9.5 9 21H3v-6zM12.5 5.5 18.5 11.5',
 file:'M13.5 2.5H6.5v19h11V6.5zM13.5 2.5v4h4',
 heat:'|c12,12,3.4|c12,12,7.6M12 1.2v2.2M12 20.6v2.2M1.2 12h2.2M20.6 12h2.2',
 liv:'M14.2 4.8l5 5M3.5 20.5l1.6-5.2L16.6 3.8a2.4 2.4 0 0 1 3.4 3.4L8.5 18.7z',
 text:'M5 6V4h14v2M12 4v16M9 20h6',
 image:'M3.5 4.5h17v15h-17zM3.5 16l5-5 4 4 2.5-2.5 5.5 5.5|c15.5,9,1.6',
 brush:'M14.2 4.8l5 5M3.5 20.5l1.6-5.2L16.6 3.8a2.4 2.4 0 0 1 3.4 3.4L8.5 18.7z',
 erase:'M8.5 20.5h12M4.7 15.3l9.6-9.6a2 2 0 0 1 2.8 0l2.2 2.2a2 2 0 0 1 0 2.8L11 19H8.4z',
 move:'M12 2.5v19M2.5 12h19M12 2.5 9.5 5M12 2.5 14.5 5M12 21.5 9.5 19M12 21.5 14.5 19M2.5 12 5 9.5M2.5 12 5 14.5M21.5 12 19 9.5M21.5 12 19 14.5',
 up:'M6 14.5l6-6 6 6',
 down:'M6 9.5l6 6 6-6',
 copy:'M8.5 8.5h11v11h-11zM5 15.5H4.5v-11h11V5',
 light:'M9 18.5h6M10 21.5h4M12 2.5a6.5 6.5 0 0 0-3.8 11.8c.5.4.8 1 .8 1.7v.5h6V16c0-.7.3-1.3.8-1.7A6.5 6.5 0 0 0 12 2.5z',
};
function ico(name,cls){
 const d=ICONS[name]||'';
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
 svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('fill','none');
 svg.setAttribute('stroke','currentColor');svg.setAttribute('stroke-width','1.7');
 svg.setAttribute('stroke-linecap','round');svg.setAttribute('stroke-linejoin','round');
 if(cls)svg.setAttribute('class',cls);
 for(const part of d.split('|')){
  if(!part)continue;
  if(part[0]==='c'){const[m,cx,cy,r]=part.match(/^c([\d.]+),([\d.]+),([\d.]+)/);
   const ci=document.createElementNS('http://www.w3.org/2000/svg','circle');
   ci.setAttribute('cx',cx);ci.setAttribute('cy',cy);ci.setAttribute('r',r);svg.appendChild(ci);
   const rest=part.slice(m.length);if(rest){const p=document.createElementNS('http://www.w3.org/2000/svg','path');p.setAttribute('d',rest);svg.appendChild(p);}
   continue;}
  const p=document.createElementNS('http://www.w3.org/2000/svg','path');p.setAttribute('d',part);svg.appendChild(p);}
 return svg;}
U.icon=ico;

// ---------------------------------------------------------------- controls
// A checkbox the panel draws itself: the native one paints with the OS accent
// and ignores the surface it sits on.
function chk(label,key,onchange){
 const i=h('input',{type:'checkbox'});i.checked=!!VEH.view[key];i.dataset.key=key;
 i.onchange=()=>{VEH.view[key]=i.checked;for(const L of VEH.lods){L.dirtySel=true;if(key==='hiddenCfg'||key==='lights')L.dirtyGeom=true;}if(onchange)onchange(i.checked);render();};
 return h('label',{class:'ck'},i,h('span',{class:'bx'},ico('check')),h('span',{class:'tx'},label));}

// Two or three mutually exclusive choices read better as one switch than as a
// dropdown that hides its own options.
function seg(options,value,onchange){
 const box=h('div',{class:'seg'});
 const bs=options.map(([v,t,title])=>{
  const b=h('button',{class:(String(v)===String(value)?'on':''),title:title||'',onclick:()=>{
   bs.forEach(x=>x.classList.remove('on'));b.classList.add('on');onchange(v);}},t);
  box.appendChild(b);return b;});
 return box;}

// Drag across a number to scrub it, the way an attribute manager does; the
// field still types and still fires change.
function numIn(v,step,onchange){
 const i=h('input',{type:'number',step:step||'any',class:'num'});
 i.value=(typeof v==='number')?(+v.toFixed(4)):v;
 if(onchange)i.onchange=()=>onchange(parseFloat(i.value));
 const st=parseFloat(step)||0.01;
 i.onpointerdown=(e)=>{
  if(document.activeElement===i)return;              // typing beats scrubbing
  let x0=e.clientX,v0=parseFloat(i.value)||0,moved=false;
  const mv=(ev)=>{const dx=ev.clientX-x0;if(!moved&&Math.abs(dx)<3)return;moved=true;
   i.setPointerCapture&&i.setPointerCapture(e.pointerId);
   const mul=ev.shiftKey?10:(ev.altKey?0.1:1);
   i.value=+(v0+dx*st*mul).toFixed(5);i.dispatchEvent(new Event('input',{bubbles:true}));};
  const up=()=>{removeEventListener('pointermove',mv);removeEventListener('pointerup',up);
   if(moved){i.dispatchEvent(new Event('change',{bubbles:true}));i.blur();}};
  addEventListener('pointermove',mv);addEventListener('pointerup',up);};
 return i;}

function n3(vals,onchange){const box=h('div',{class:'n3'});
 const ins=vals.map((v,k)=>numIn(v,'0.001',()=>onchange&&onchange(ins.map(x=>parseFloat(x.value)||0))));
 ['X','Y','Z'].forEach((ax,k)=>box.appendChild(h('label',{class:'ax a'+ax},h('span',{},ax),ins[k])));
 box.ins=ins;return box;}

function rng(min,max,step,value,oninput){
 const r=h('input',{type:'range',min:String(min),max:String(max),step:String(step)});
 r.value=value;r.oninput=()=>oninput(parseFloat(r.value));return r;}

function eyeBtn(on,onclick){
 return h('span',{class:'eye'+(on?' on':''),title:on?'skrýt':'zobrazit',onclick:onclick},ico(on?'eye':'eyeoff'));}

function A(){return VEH.lods[VEH.activeLod];}
function fmtU(pFile){return VEH.fmt3(VEH.fileToUser(pFile));}
function cols(...kids){return h('div',{class:'cols'},...kids);}
function col(title,...kids){return h('div',{class:'col'},title?lbl(title):null,...kids);}
function empty(text){return h('div',{class:'nores'},text);}

// ---------------------------------------------------------------- procedural colours
// A material can carry a flat colour instead of a file, written as
// '#(argb,8,8,3)color(0.84,0.77,0.66,1,co)'. As a path it is unreadable, so
// wherever one turns up it gets drawn as the colour it actually is.
const PROC=/^#\(\s*(\w+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)\s*(\w+)\s*\((.*)\)\s*$/i;
function procColor(tex){
 const m=PROC.exec(String(tex||'').trim());
 if(!m||m[5].toLowerCase()!=='color')return null;
 const a=m[6].split(',').map(x=>x.trim());
 const num=(i,d)=>{const v=parseFloat(a[i]);return isFinite(v)?Math.max(0,Math.min(1,v)):d;};
 return {fmt:m[1],w:+m[2],h:+m[3],mips:+m[4],
  r:num(0,1),g:num(1,1),b:num(2,1),a:num(3,1),
  type:(a[4]||'CO').replace(/[^\w]/g,'')};}
function procText(p){
 const f=(v)=>(Math.round(v*1e6)/1e6).toString();
 return '#('+p.fmt+','+p.w+','+p.h+','+p.mips+')color('+[f(p.r),f(p.g),f(p.b),f(p.a)].join(',')+','+p.type+')';}
function toHex(p){const c=(v)=>Math.round(v*255).toString(16).padStart(2,'0');return '#'+c(p.r)+c(p.g)+c(p.b);}
function fromHex(hex,p){const n=parseInt(hex.slice(1),16);
 return Object.assign({},p,{r:((n>>16)&255)/255,g:((n>>8)&255)/255,b:(n&255)/255});}
// the chip: real colour over a checker so alpha is visible rather than implied
function swatch(p,size){const s=size||14;
 return h('span',{class:'csw',style:'width:'+s+'px;height:'+s+'px'},
  h('i',{style:'background:rgba('+[p.r,p.g,p.b].map(v=>Math.round(v*255)).join(',')+','+p.a+')'}));}
// name cell for a texture path, or the colour itself when it is procedural
function texCell(tex,cls){
 const p=procColor(tex);
 if(!p)return h('span',{class:cls||'nm'},tex?tex.split(/[\\/]/).pop():'bez textury');
 return h('span',{class:(cls||'nm')+' texc'},swatch(p),
  h('span',{class:'hx'},toHex(p)+(p.a<1?' a'+Math.round(p.a*100):'')),
  h('span',{class:'ty'},p.type));}

// ---------------------------------------------------------------- tabs
const TABS=[
 ['view','Zobrazení','vview'],
 ['lod','LODy','vlods'],
 ['sel','Selekce','vsel'],
 ['proxy','Proxy','vproxy'],
 ['mem','Paměť','vmem'],
 ['props','Vlastnosti','vprops'],
 ['mat','Materiály','vmat'],
 ['anim','Animace','vanim'],
 ['e3m','E3M','ve3m'],
 ['heat','Zaměření','vheat'],
 ['light','Světla','vlight'],
 ['liv','Polep','vliv'],
 ['claude','Claude','vclaudeSec'],
 ['help','Nápověda','vhelp'],
];
let activeTab=localStorage.getItem('p3d.tab')||'view';

U.tab=function(id){
 activeTab=id;localStorage.setItem('p3d.tab',id);
 for(const t of document.querySelectorAll('#vtabs .vtab'))t.classList.toggle('on',t.dataset.tab===id);
 for(const p of document.querySelectorAll('#vbody .pane'))p.classList.toggle('on',p.dataset.tab===id);
 const d=document.getElementById('vdock');if(d)d.classList.remove('fold');};

U.fold=function(on){
 const d=document.getElementById('vdock');if(!d)return;
 const f=(on===undefined)?!d.classList.contains('fold'):!!on;
 d.classList.toggle('fold',f);localStorage.setItem('p3d.fold',f?'1':'0');
 setTimeout(U.measure,20);setTimeout(U.measure,300);};

// Whatever floats above the canvas has to know how tall the dock is, or the
// toasts and the Claude indicator end up underneath it.
U.measure=function(){
 const d=document.getElementById('vdock');
 const px=(d&&getComputedStyle(d).display!=='none')?d.getBoundingClientRect().height:0;
 document.documentElement.style.setProperty('--dockh',Math.round(px)+'px');};

// ---------------------------------------------------------------- build dock
U.init=function(){
 if(document.getElementById('vdock'))return;
 document.head.appendChild(h('style',{},CSS));

 const dock=h('div',{id:'vdock'});
 dock.appendChild(h('div',{id:'vgrip',title:'táhnutím změníš výšku'}));

 const bar=h('div',{id:'vbar'});
 const tabs=h('div',{id:'vtabs'});
 for(const [id,label] of TABS){
  const t=h('button',{class:'vtab',['data-tab']:id,onclick:()=>{
   if(activeTab===id)U.fold();else U.tab(id);}},ico(id),h('span',{class:'tl'},label),h('span',{class:'cnt'}));
  tabs.appendChild(t);}
 bar.appendChild(tabs);
 // Nothing else lives in this bar. The model name, the active LOD and the
 // counts sit in the status pill top right, and the file actions are in the
 // island, which leaves the whole width for the ten tabs.
 bar.appendChild(h('button',{id:'vfold',title:'sbalit / rozbalit',onclick:()=>U.fold()},ico('chev')));
 dock.appendChild(bar);

 const body=h('div',{id:'vbody'});
 const root=h('div',{id:'vui'});
 for(const [id,,inner] of TABS)root.appendChild(h('div',{class:'pane',['data-tab']:id},h('div',{id:inner})));
 body.appendChild(root);dock.appendChild(body);
 document.body.appendChild(dock);

 // height: drag the top edge, remember it. --dh is the BODY height; the bar
 // and grip sit above it, and --dockh (on :root) is the whole thing, so the
 // toast stack, the Claude indicator and the atlas can stay clear of it.
 const clamp=(v)=>Math.max(150,Math.min(innerHeight-160,v));
 const setH=(v)=>{dock.style.setProperty('--dh',clamp(v)+'px');U.measure();};
 setH(+(localStorage.getItem('p3d.dockH')||300));
 let drag=null;
 document.getElementById('vgrip').onpointerdown=(e)=>{
  drag={y:e.clientY,h:document.getElementById('vbody').getBoundingClientRect().height};
  e.target.setPointerCapture(e.pointerId);dock.classList.add('sizing');};
 addEventListener('pointermove',(e)=>{if(!drag)return;setH(drag.h+(drag.y-e.clientY));});
 addEventListener('pointerup',()=>{if(!drag)return;drag=null;dock.classList.remove('sizing');
  localStorage.setItem('p3d.dockH',String(Math.round(document.getElementById('vbody').getBoundingClientRect().height)));});
 addEventListener('resize',()=>{setH(parseFloat(dock.style.getPropertyValue('--dh'))||300);});

 U.tab(activeTab);
 if(localStorage.getItem('p3d.fold')==='1')U.fold(true);
 U.helpPane();

 // island buttons
 const isl=document.getElementById('island');
 if(isl&&VEH.served){
  const mk=(id,icon,text,fn,cls)=>h('button',{id:id,class:cls||'',onclick:fn},ico(icon),h('span',{},text));
  const only=(id,icon,title,fn)=>h('button',{id:id,class:'ionly vonly',title:title,onclick:fn},ico(icon));
  isl.insertBefore(mk('vOpen','folder','Otevřít model',()=>U.openDialog()),isl.firstChild);
  isl.appendChild(h('div',{class:'isep vonly'}));
  isl.appendChild(mk('vSave','save','Uložit',()=>E().save(),'primary vonly'));
  isl.appendChild(mk('vSaveAs','saveas','Uložit jako',()=>U.saveAs(),'vonly'));
  isl.appendChild(mk('vShot','camera','Screenshot',()=>U.shot(),'vonly'));
  isl.appendChild(h('div',{class:'isep vonly'}));
  // camera and history are per-model actions, so they belong beside the file
  // buttons rather than eating room in the tab bar
  isl.appendChild(only('vFit','frame','rámovat model (F)',()=>VEH.cameraFit()));
  isl.appendChild(only('vUndo','undo','zpět (Ctrl+Z)',()=>E().undo()));
  isl.appendChild(only('vReload','reload','načíst soubor znovu',async()=>{
   if(VEH.dirty&&!await dzConfirm('Neuložené změny zahodit a načíst soubor znovu?','Znovu načíst'))return;
   const j=await VEH.api.model(VEH.path,true);VEH.loadJson(j);}));
  isl.appendChild(h('div',{class:'isep vonly'}));
  isl.appendChild(mk('vExit','sculpt','Sochař',()=>{if(VEH.dirty&&!confirm('Neuložené změny zahodit?'))return;VEH.deactivate();},'vonly'));}
 U.viewBox();U.measure();
};
U.show=function(on){U.init();setTimeout(U.measure,20);};

function setCount(tab,n){const t=document.querySelector('#vtabs .vtab[data-tab="'+tab+'"] .cnt');if(t)t.textContent=(n===null||n===undefined||n==='')?'':String(n);}

// ---------------------------------------------------------------- identity
// The model line lives in the status pill now (VEH.status, top right), so all
// this has to do is keep it current.
U.header=function(){VEH.status();};

// ---------------------------------------------------------------- view
U.viewBox=function(){
 const el=document.getElementById('vview');if(!el)return;el.innerHTML='';
 const grid=h('div',{class:'ckgrid'},
  chk('Drátovka','wire'),chk('Hrany geometrie','hullEdges'),chk('Popisky','labels'),
  chk('Proxy','proxies'),chk('Meshe proxy','proxyMesh'),chk('Mřížka','grid'),
  chk('Osy','axes'),chk('Obálka LODu','bbox'),chk('Jen výběr','hideUnselected'),
  chk('hiddenSelections z configu','hiddenCfg'),chk('Cull jako hra','cull'));   // lights: the Světla tab (82_lights.js)

 const shade=seg([['rvmat','rvmat','normály, spekulár, emise'],['plain','textura','jen albedo'],['flat','bez textur','']],
  VEH.view.shade,v=>{VEH.view.shade=v;render();});
 const space=seg([['engine','engine','+X vpravo, +Y nahoru, +Z vpřed'],['file','soubor','x,y,z syrově jak v .p3d']],
  VEH.view.space,v=>{VEH.view.space=v;U.rebuild();VEH.status();render();});
 const snap=seg([['0','vyp'],['0.001','1 mm'],['0.005','5 mm'],['0.01','1 cm'],['0.05','5 cm'],['0.1','10 cm']],
  String(VEH.view.snap||0),v=>{VEH.view.snap=+v;});
 const alpha=rng(0.05,1,0.05,VEH.view.geoAlpha,v=>{VEH.view.geoAlpha=v;aval.textContent=Math.round(v*100)+' %';render();});
 const aval=h('span',{class:'val'},Math.round(VEH.view.geoAlpha*100)+' %');

 el.appendChild(cols(
  col('Co je vidět',grid),
  col('Stínování',shade,lbl('Souřadnice'),space,lbl('Snap gizma'),snap),
  col('Průhlednost geometrie',h('div',{class:'slider'},alpha,aval))));};
U.syncView=function(){for(const i of document.querySelectorAll('#vview input[type=checkbox]'))i.checked=!!VEH.view[i.dataset.key];
 VEH.status();};

// ---------------------------------------------------------------- LODs
U.lods=function(){
 const el=document.getElementById('vlods');if(!el)return;el.innerHTML='';
 setCount('lod',VEH.lods.length||'');
 if(!VEH.lods.length){el.appendChild(empty('Není načtený model.'));return;}
 const list=h('div',{class:'vlist tall'});
 VEH.lods.forEach((L,i)=>{
  const row=h('div',{class:'vrow'+(i===VEH.activeLod?' on act':''),onclick:()=>VEH.setActiveLod(i)},
   eyeBtn(L.visible,(e)=>{e.stopPropagation();L.visible=!L.visible;U.lods();render();}),
   h('span',{class:'key'},String(i+1<10?i+1:'')),
   h('span',{class:'nm',title:'rozlišení '+L.res},L.label),
   L.npts?h('span',{class:'ct'},L.npts+' b'):null,
   L.npts?h('span',{class:'ct'},L.ntri+' tri'):null,
   L.selNames.length?h('span',{class:'ct'},L.selNames.length+' sel'):null,
   L.proxies.length?h('span',{class:'ct'},L.proxies.length+' px'):null);
  list.appendChild(row);});

 const vis=h('div',{class:'btns'},
  btn('Jen aktivní',()=>{VEH.lods.forEach((L,i)=>L.visible=i===VEH.activeLod);U.lods();render();},'mini'),
  btn('Vše',()=>{VEH.lods.forEach(L=>L.visible=true);U.lods();render();},'mini'),
  btn('Geometrie',()=>{const any=VEH.lods.some(L=>L.cat==='geometry'&&L.visible);VEH.lods.forEach(L=>{if(L.cat==='geometry')L.visible=!any;});U.lods();render();},'mini'),
  btn('Vizuální',()=>{const any=VEH.lods.some(L=>L.cat==='visual'&&L.visible);VEH.lods.forEach(L=>{if(L.cat==='visual')L.visible=!any;});U.lods();render();},'mini'));
 const ops=h('div',{class:'btns'},
  btn('Duplikovat',async()=>{const r=await dzPrompt('Rozlišení nového LODu (například 4, 1e13, 6e15):',String(A().res),'Kopie LODu');if(r===null||r==='')return;E().duplicateLod(VEH.activeLod,parseFloat(r));U.rebuild();render();},'mini'),
  btn('Rozlišení',async()=>{const r=await dzPrompt('Nové rozlišení aktivního LODu:',String(A().res),'Rozlišení');if(r===null||r==='')return;E().setLodRes(VEH.activeLod,parseFloat(r));U.rebuild();render();},'mini'),
  btn('Smazat LOD',async()=>{if(!await dzConfirm('Smazat LOD '+A().label+'?','Smazat LOD'))return;E().deleteLod(VEH.activeLod);U.rebuild();render();},'mini danger'));

 const L=A();
 const det=h('div',{class:'kv'});
 if(L){det.appendChild(h('label',{},'aktivní'));det.appendChild(h('span',{class:'vv'},L.label));
  det.appendChild(h('label',{},'druh'));det.appendChild(h('span',{class:'vv'},L.kind));
  det.appendChild(h('label',{},'rozlišení'));det.appendChild(h('span',{class:'vv mono'},String(L.res)));
  if(L.bbox){det.appendChild(h('label',{},'obálka od'));det.appendChild(h('span',{class:'vv mono'},fmtU(L.bbox[0])));
   det.appendChild(h('label',{},'obálka do'));det.appendChild(h('span',{class:'vv mono'},fmtU(L.bbox[1])));}}

 el.appendChild(cols(col('Seznam LODů',list),col('Viditelnost',vis,lbl('Operace'),ops),col('Aktivní LOD',det)));};

// ---------------------------------------------------------------- selections
let selFilter='';
U.selections=function(){
 const el=document.getElementById('vsel');if(!el)return;el.innerHTML='';
 const L=A();if(!L){el.appendChild(empty('Není načtený model.'));return;}
 setCount('sel',L.selNames.filter(n=>!/^proxy:/i.test(n)).length||'');
 const search=h('input',{type:'search',placeholder:'hledat selekci'});search.value=selFilter;
 search.oninput=()=>{selFilter=search.value;U.selList();};

 const act=h('div',{class:'btns'},
  btn('Rámovat',()=>{const n=[...VEH.sel][0];if(n)VEH.cameraFitSelection(n);},'mini'),
  btn('Jen výběr',()=>{VEH.view.hideUnselected=!VEH.view.hideUnselected;U.syncView();render();},'mini'),
  btn('Přejmenovat',async()=>{const n=[...VEH.sel][0];if(!n)return;const r=await dzPrompt('Nové jméno selekce:',n,'Přejmenovat');if(!r||r===n)return;
   E().snapshot(L,'přejmenovat');if(!E().renameSel(L,n,r))VEH.toast('Jméno už existuje.');E().touch(L);U.rebuild();render();},'mini'),
  btn('Smazat selekci',async()=>{if(!VEH.sel.size)return;if(!await dzConfirm('Smazat selekce '+[...VEH.sel].join(', ')+'? Body a facety zůstanou.','Smazat'))return;
   E().snapshot(L,'smazat selekce');for(const n of [...VEH.sel])E().deleteSel(L,n);E().touch(L);U.rebuild();render();},'mini danger'));

 const man=h('div',{class:'btns'},
  btn('Nová z ručního výběru',async()=>{if(!VEH.picked.faces.size&&!VEH.picked.pts.size){VEH.toast('Nejdřív Ctrl+klikem posbírej facety nebo body.');return;}
   const r=await dzPrompt('Jméno nové selekce ('+VEH.picked.faces.size+' facet, '+VEH.picked.pts.size+' bodů):','','Nová selekce');if(!r)return;
   E().snapshot(L,'nová selekce');if(!E().createSel(L,r,[...VEH.picked.faces],[...VEH.picked.pts]))VEH.toast('Selekce už existuje.');
   VEH.picked.faces.clear();VEH.picked.pts.clear();E().touch(L);VEH.sel.clear();VEH.sel.add(r);U.rebuild();render();},'mini'),
  btn('Přidat ruční do',async()=>{if(!VEH.picked.faces.size&&!VEH.picked.pts.size){VEH.toast('Nic ručně vybraného.');return;}
   const r=await dzPrompt('Do které selekce přidat?',[...VEH.sel][0]||'','Přidat do selekce');if(!r)return;
   E().snapshot(L,'do selekce');if(!E().addToSel(L,r,[...VEH.picked.faces],[...VEH.picked.pts]))VEH.toast('Selekce není.');VEH.picked.faces.clear();VEH.picked.pts.clear();E().touch(L);U.rebuild();render();},'mini'),
  btn('Odebrat ruční z',async()=>{const r=await dzPrompt('Ze které selekce odebrat ručně vybrané facety a body?',[...VEH.sel][0]||'','Odebrat');if(!r)return;
   E().snapshot(L,'ze selekce');E().removeFromSel(L,r,[...VEH.picked.faces],[...VEH.picked.pts]);VEH.picked.faces.clear();VEH.picked.pts.clear();E().touch(L);U.rebuild();render();},'mini'),
  btn('Zrušit ruční výběr',()=>{VEH.picked.faces.clear();VEH.picked.pts.clear();VEH.afterSelChange();},'mini'));

 el.appendChild(cols(
  col('Selekce aktivního LODu',search,h('div',{id:'vselList'})),
  col('Akce',act,lbl('Ruční výběr'),man,
   h('p',{class:'note'},'Klik na plochu vybere její selekci, další klik cykluje, Shift přidává. Ctrl a klik sbírá facety nebo body ručně. Komponenty geometrie jsou odlišené barvou.'))));
 U.selList();};
U.selList=function(){
 const box=document.getElementById('vselList');if(!box)return;box.innerHTML='';
 const L=A();if(!L)return;
 const f=selFilter.toLowerCase();
 const names=L.selNames.filter(n=>!/^proxy:/i.test(n));
 const comps=names.filter(n=>/^component\d+$/i.test(n)),rest=names.filter(n=>!/^component\d+$/i.test(n));
 const mk=(n,ci)=>{const s=L.j.sels[n];
  return h('div',{class:'vrow'+(VEH.sel.has(n)?' on':''),'data-sel':n,
   onclick:(e)=>{if(!e.shiftKey){VEH.sel.clear();VEH.picked.faces.clear();VEH.picked.pts.clear();}if(VEH.sel.has(n)&&e.shiftKey)VEH.sel.delete(n);else VEH.sel.add(n);VEH.afterSelChange();},
   ondblclick:()=>VEH.cameraFitSelection(n)},
   ci>=0?h('span',{class:'sw',style:'background:rgb('+VEH.compColor(ci).map(v=>Math.round(v*255)).join(',')+')'}):null,
   h('span',{class:'nm',title:n},n),
   s.pw?h('span',{class:'wt',title:'vážená selekce'},'váhy'):null,
   h('span',{class:'ct'},s.p.length+' b'),
   s.f.length?h('span',{class:'ct'},s.f.length+' f'):null,
   (L.j.mass&&ci>=0)?h('span',{class:'ct'},E().compMass(L,n).toFixed(0)+' kg'):null);};
 const list=h('div',{class:'vlist tall'});
 let shown=0;
 for(const n of rest){if(f&&!n.toLowerCase().includes(f))continue;list.appendChild(mk(n,-1));shown++;}
 if(comps.length){
  const open=localStorage.getItem('p3d.comps')==='1'||!!f;
  const head=h('div',{class:'vrow grouphead',onclick:()=>{localStorage.setItem('p3d.comps',open?'0':'1');U.selList();}},
   ico('chev','tw'+(open?' open':'')),h('span',{class:'nm'},'Komponenty'),h('span',{class:'ct'},comps.length),
   L.j.mass?h('span',{class:'ct'},E().massTotal(L).toFixed(0)+' kg'):null);
  head.classList.toggle('opened',open);
  list.appendChild(head);
  if(open)comps.forEach((n,i)=>{if(f&&!n.toLowerCase().includes(f))return;list.appendChild(mk(n,i));shown++;});}
 if(!shown&&!comps.length)list.appendChild(empty(f?'Nic neodpovídá hledání.':'LOD nemá pojmenované selekce.'));
 box.appendChild(list);};
U.refreshSel=function(){for(const r of document.querySelectorAll('#vselList .vrow[data-sel]'))r.classList.toggle('on',VEH.sel.has(r.dataset.sel));
 for(const r of document.querySelectorAll('#vproxyList .vrow[data-sel]'))r.classList.toggle('on',VEH.sel.has(r.dataset.sel));
 for(const r of document.querySelectorAll('#vmemList .vrow[data-sel]'))r.classList.toggle('on',VEH.sel.has(r.dataset.sel));
 U.proxyDetail();U.memDetail();};

// ---------------------------------------------------------------- proxies
U.proxies=function(){
 const el=document.getElementById('vproxy');if(!el)return;el.innerHTML='';
 const L=A();if(!L){el.appendChild(empty('Není načtený model.'));return;}
 setCount('proxy',L.proxies.length||'');
 const list=h('div',{class:'vlist tall',id:'vproxyList'});
 if(!L.proxies.length)list.appendChild(empty('Tento LOD nemá proxy.'));
 for(const p of L.proxies){const bone=VEH.pointSelections(L,p.tri[0]).filter(n=>!/^proxy:/i.test(n));
  const e=VEH.cache.proxy.get(p.path.toLowerCase());
  list.appendChild(h('div',{class:'vrow'+(VEH.sel.has(p.sel)?' on':''),'data-sel':p.sel,title:p.path,
   onclick:(ev)=>{if(!ev.shiftKey)VEH.sel.clear();VEH.sel.add(p.sel);VEH.afterSelChange();},ondblclick:()=>VEH.cameraFitSelection(p.sel)},
   h('span',{class:'nm'},p.path.split(/[\\/]/).pop()+'.'+String(p.index).padStart(3,'0')),
   bone.length?h('span',{class:'ct'},bone[0]):null,
   (e&&e.err)?h('span',{class:'ct bad'},'nenalezeno'):((e&&e.odol)?h('span',{class:'ct'},'ODOL'):null)));}
 const b=h('div',{class:'btns'},
  btn('Přidat proxy',async()=>{const path=await U.browse('P:\\',{title:'Model proxy (.p3d)',gamePath:true});if(!path)return;
   const gp=U.toGamePath(path);const bone=await dzPrompt('Do selekce (kost), volitelné:','','Proxy');
   const name=E().addProxy(L,gp,E().frameFromUser(VEH.dispToEng([cam.cx,cam.cy,cam.cz]),[0,0,0]),0.25,bone||null);
   VEH.sel.clear();VEH.sel.add(name);U.rebuild();render();},'mini'),
  btn('Kopírovat do LODu',async()=>{const sel=[...VEH.sel].find(n=>/^proxy:/i.test(n));if(!sel){VEH.toast('Vyber proxy.');return;}
   const r=await dzPrompt('Do kterého LODu? Číslo 1 až '+VEH.lods.length+', nebo geometry, view, fire, memory.','','Kopie proxy');if(!r)return;
   let T=VEH.findLod(r);if(!T&&/^\d+$/.test(r))T=VEH.lods[+r-1];if(!T){VEH.toast('LOD nenalezen.');return;}
   E().copyProxy(L,sel,T);U.rebuild();render();},'mini'),
  btn('Načíst meshe znovu',()=>{VEH.cache.proxy.clear();render();},'mini'),
  btn('Smazat proxy',()=>E().deleteHovered(),'mini danger'));
 el.appendChild(cols(col('Proxy v LODu',list),col('Akce',b),col('Vybraná proxy',h('div',{id:'vproxyDetail'}))));
 U.proxyDetail();};
U.proxyDetail=function(){
 const box=document.getElementById('vproxyDetail');if(!box)return;box.innerHTML='';
 const L=A();if(!L)return;
 const sel=[...VEH.sel].find(n=>/^proxy:/i.test(n));const p=sel&&L.proxies.find(x=>x.sel===sel);
 if(!p){box.appendChild(empty('Vyber proxy v seznamu.'));return;}
 const fr=VEH.proxyFrame(L,p);const u=E().frameToUser(fr);
 const path=h('input',{type:'text'});path.value=p.path;
 const pos=n3(u.pos),rot=n3(u.rot);const sc=numIn(fr.scale,'0.01');
 const kv=h('div',{class:'kv'});
 kv.appendChild(h('label',{},'cesta'));kv.appendChild(path);
 kv.appendChild(h('label',{},'pozice'));kv.appendChild(pos);
 kv.appendChild(h('label',{},'rotace'));kv.appendChild(rot);
 kv.appendChild(h('label',{},'měřítko'));kv.appendChild(sc);
 box.appendChild(kv);
 box.appendChild(h('div',{class:'btns'},
  btn('Použít',()=>{
   const P=pos.ins.map(i=>parseFloat(i.value)||0),Rr=rot.ins.map(i=>parseFloat(i.value)||0);
   const fr2=E().frameFromUser(P,Rr);E().setProxyFrame(L,p.sel,fr2,parseFloat(sc.value)||0.25);
   if(path.value.trim()&&path.value.trim()!==p.path){const nn=E().setProxyPath(L,p.sel,path.value.trim());if(nn){VEH.sel.clear();VEH.sel.add(nn);}}
   U.rebuild();render();},'mini primary'),
  btn('Vybrat soubor',async()=>{const f=await U.browse(VEH.dir,{title:'Model proxy (.p3d)'});if(f)path.value=U.toGamePath(f);},'mini'),
  btn('Rámovat',()=>VEH.cameraFitSelection(p.sel),'mini')));
 const bones=VEH.pointSelections(L,p.tri[0]).filter(n=>!/^proxy:/i.test(n));
 box.appendChild(h('p',{class:'note'},bones.length
  ?('Trojúhelník stojí na bodech '+p.tri.join(', ')+' a patří do selekcí '+bones.join(', ')+'.')
  :('Trojúhelník stojí na bodech '+p.tri.join(', ')+' a nepatří do žádné kosti, takže se s animací nehýbe.')));};
U.toGamePath=function(abs){
 // absolute path -> game path via the prefix map the server inferred
 const pm=(VEH.model&&VEH.model.prefixMap)||{};
 let best=null;
 for(const pref in pm){const dir=pm[pref];if(abs.toLowerCase().startsWith(dir.toLowerCase()+'\\')){if(!best||dir.length>best[1].length)best=[pref,dir];}}
 let rel;
 if(best)rel=best[0]+abs.slice(best[1].length);
 else if(/^P:\\/i.test(abs))rel=abs.slice(3);
 else rel=abs;
 rel=rel.replace(/\.(p3d|e3m)$/i,'');
 return '\\'+rel.replace(/^\\+/,'');};

// ---------------------------------------------------------------- memory
U.memory=function(){
 const el=document.getElementById('vmem');if(!el)return;el.innerHTML='';
 const M=E().memLod();
 if(!M){setCount('mem','');
  el.appendChild(cols(col('Paměťový LOD',empty('Model nemá Memory LOD.'),
   btn('Přidat Memory LOD',()=>{E().snapshotAll('memory LOD');const j={res:1e15,kind:'Memory',cat:'memory',major:28,minor:256,flags:0,pts:[],ptFlags:[],normals:[],textures:[''],materials:[''],sels:{},props:[['autocenter','0']],mass:null,sharp:null,otherTaggs:[],proxies:[],faceNV:[],faceV:[],faceN:[],faceUV:[],faceFlags:[],faceTex:[],faceMat:[]};
    VEH.model.lods.push(j);VEH.lods.push(VEH.buildLod(j,VEH.lods.length));U.rebuild();render();},'mini')),
   col('K čemu je',h('p',{class:'note'},'Memory LOD drží pojmenované body a osy: závěsy dveří, pozice kol, ústí hlavně, body pro animace. Bez něj se rotace v model.cfg nemá o co opřít, pokud nepoužije typ direct s osou zapsanou přímo v configu.'))));
  return;}
 setCount('mem',M.selNames.filter(n=>!M.j.sels[n].f.length&&!/^proxy:/i.test(n)).length||'');
 const search=h('input',{type:'search',placeholder:'hledat bod'});search.value=U.memFilter||'';
 search.oninput=()=>{U.memFilter=search.value;U.memList();};
 const b=h('div',{class:'btns'},
  btn('Přidat bod',async()=>{const n=await dzPrompt('Jméno paměťového bodu:','','Nový bod');if(!n)return;
   const c=VEH.dispToEng([cam.cx,cam.cy,cam.cz]);E().setMemPoint(M,n,VEH.userToFile(VEH.view.space==='file'?VEH.engToFile(c):c));
   VEH.setActiveLod(M.idx);VEH.sel.clear();VEH.sel.add(n);U.rebuild();render();},'mini'),
  btn('Přidat osu',async()=>{const n=await dzPrompt('Jméno osy, dva body od začátku ke konci:','','Nová osa');if(!n)return;
   const c=VEH.dispToEng([cam.cx,cam.cy,cam.cz]);E().snapshot(M,'osa '+n);
   const a=VEH.userToFile(VEH.view.space==='file'?VEH.engToFile(c):c),bpt=[a[0],a[1]+0.5,a[2]];
   const i0=E().addPoint(M,a),i1=E().addPoint(M,bpt);M.j.sels[n]={p:[i0,i1],f:[]};E().touch(M);
   VEH.setActiveLod(M.idx);VEH.sel.clear();VEH.sel.add(n);U.rebuild();render();},'mini'),
  btn('Duplikovat',async()=>{const n=[...VEH.sel][0];const s=n&&VEH.selOf(M,n);if(!s){VEH.toast('Vyber bod nebo osu.');return;}
   const nn=await dzPrompt('Jméno kopie:',n+'_2','Kopie');if(!nn||M.j.sels[nn])return;E().snapshot(M,'kopie '+n);
   const idx=[...s.p].sort((a,b)=>a-b).map(i=>E().addPoint(M,[M.j.pts[i*3],M.j.pts[i*3+1],M.j.pts[i*3+2]]));M.j.sels[nn]={p:idx,f:[]};E().touch(M);
   VEH.sel.clear();VEH.sel.add(nn);U.rebuild();render();},'mini'),
  btn('Zrcadlit X',async()=>{const n=[...VEH.sel][0];const s=n&&VEH.selOf(M,n);if(!s){VEH.toast('Vyber bod nebo osu.');return;}
   const guess=n.replace(/_1_(\d)/,'_2_$1').replace(/left/i,'right').replace(/_l(\b|_)/i,'_r$1');
   const nn=await dzPrompt('Jméno zrcadleného bodu:',guess===n?n+'_mirror':guess,'Zrcadlit');if(!nn)return;E().snapshot(M,'zrcadlo '+n);
   const idx=[...s.p].sort((a,b)=>a-b).map(i=>E().addPoint(M,[-M.j.pts[i*3],M.j.pts[i*3+1],M.j.pts[i*3+2]]));
   if(M.j.sels[nn]){const old=M.j.sels[nn];old.p.forEach((i,k)=>{if(idx[k]!==undefined){E().setPoint(M,i,[M.j.pts[idx[k]*3],M.j.pts[idx[k]*3+1],M.j.pts[idx[k]*3+2]]);}});E().removePoints(M,new Set(idx));}
   else M.j.sels[nn]={p:idx,f:[]};
   E().touch(M);VEH.sel.clear();VEH.sel.add(nn);U.rebuild();render();},'mini'),
  btn('Smazat',()=>E().deleteHovered(),'mini danger'));
 el.appendChild(cols(
  col('Body a osy',search,h('div',{id:'vmemList'})),
  col('Akce',b),
  col('Vybraný bod',h('div',{id:'vmemDetail'}))));
 U.memList();U.memDetail();};
U.memList=function(){
 const box=document.getElementById('vmemList');if(!box)return;box.innerHTML='';
 const M=E().memLod();if(!M)return;const f=(U.memFilter||'').toLowerCase();
 const list=h('div',{class:'vlist tall',id:'vmemListInner'});
 let n0=0;
 for(const n of M.selNames){const s=M.j.sels[n];if(s.f.length||/^proxy:/i.test(n))continue;if(f&&!n.toLowerCase().includes(f))continue;
  const p0=s.p.length?VEH.fileToUser([M.curPos[s.p[0]*3],M.curPos[s.p[0]*3+1],M.curPos[s.p[0]*3+2]]):null;
  list.appendChild(h('div',{class:'vrow'+(VEH.sel.has(n)?' on':''),'data-sel':n,
   onclick:(e)=>{if(VEH.activeLod!==M.idx){VEH.activeLod=M.idx;M.visible=true;U.rebuild();}if(!e.shiftKey)VEH.sel.clear();VEH.sel.add(n);VEH.afterSelChange();},
   ondblclick:()=>{VEH.setActiveLod(M.idx);VEH.sel.add(n);VEH.cameraFitSelection(n);}},
   h('span',{class:'nm'},n),h('span',{class:'ct mono'},s.p.length===2?'osa':(s.p.length>2?s.p.length+' b':(p0?VEH.fmt3(p0,2):'')))));n0++;}
 if(!n0)list.appendChild(empty(f?'Nic neodpovídá hledání.':'Memory LOD je prázdný.'));
 box.appendChild(list);};
U.memDetail=function(){
 const box=document.getElementById('vmemDetail');if(!box)return;box.innerHTML='';
 const M=E().memLod();if(!M||VEH.activeLod!==M.idx){box.appendChild(empty('Přepni na Memory LOD.'));return;}
 const n=[...VEH.sel].find(x=>!/^proxy:/i.test(x)&&VEH.selOf(M,x));
 if(!n){box.appendChild(empty('Vyber bod v seznamu.'));return;}
 const s=VEH.selOf(M,n);const idx=[...s.p].sort((a,b)=>a-b);
 box.appendChild(sub(n+(idx.length===2?' (osa, začátek a konec)':'')));
 const rows=idx.map(i=>n3(VEH.fileToUser([M.j.pts[i*3],M.j.pts[i*3+1],M.j.pts[i*3+2]])));
 rows.forEach(r=>box.appendChild(r));
 if(idx.length===2){const a=idx.map(i=>[M.j.pts[i*3],M.j.pts[i*3+1],M.j.pts[i*3+2]]);const d=sub3(a[1],a[0]);
  const kv=h('div',{class:'kv'});
  kv.appendChild(h('label',{},'délka'));kv.appendChild(h('span',{class:'vv mono'},VEH.fmt(Math.hypot(...d),3)+' m'));
  kv.appendChild(h('label',{},'směr'));kv.appendChild(h('span',{class:'vv mono'},VEH.fmt3(VEH.fileToUser(d).map((v,k)=>v-VEH.fileToUser([0,0,0])[k]),3)));
  box.appendChild(kv);}
 box.appendChild(h('div',{class:'btns'},
  btn('Použít',()=>{const P=rows.map(r=>VEH.userToFile(r.ins.map(i=>parseFloat(i.value)||0)));E().setSelPoints(M,n,P);U.rebuild();render();},'mini primary'),
  btn('Rámovat',()=>VEH.cameraFitSelection(n),'mini')));
 U._memRows=rows;U._memName=n;};
U.refreshNumbers=function(){U.memDetail();U.proxyDetail();};

// ---------------------------------------------------------------- properties + mass
U.props=function(){
 const el=document.getElementById('vprops');if(!el)return;el.innerHTML='';
 const L=A();if(!L){el.appendChild(empty('Není načtený model.'));return;}
 const kv=h('div',{class:'kv props'});
 const props=L.j.props||[];
 for(const [k,v] of props){const ki=h('input',{type:'text'});ki.value=k;const vi=h('input',{type:'text'});vi.value=v;
  vi.onchange=()=>{E().setProp(L,k,vi.value);U.header();};
  ki.onchange=()=>{E().snapshot(L,'klíč');E().delProp(L,k);VEH.undo.pop();E().setProp(L,ki.value,vi.value);VEH.undo.pop();U.props();};
  kv.appendChild(ki);kv.appendChild(vi);kv.appendChild(h('button',{class:'ib danger',title:'smazat vlastnost',onclick:()=>{E().delProp(L,k);U.props();}},ico('trash')));}
 const pb=h('div',{class:'btns'},
  btn('Přidat vlastnost',async()=>{const k=await dzPrompt('Klíč, například class, autocenter, lodnoshadow, canocclude, map:','','Nová vlastnost');if(!k)return;
   const v=await dzPrompt('Hodnota pro '+k+':','','Nová vlastnost');if(v===null)return;E().setProp(L,k,v);U.props();},'mini'));
 if(L.cat==='geometry'){pb.appendChild(btn('class=vehicle',()=>{E().setProp(L,'class','vehicle');U.props();},'mini'));pb.appendChild(btn('autocenter=0',()=>{E().setProp(L,'autocenter','0');U.props();},'mini'));}
 if(L.cat==='visual'){pb.appendChild(btn('lodnoshadow=1',()=>{E().setProp(L,'lodnoshadow','1');U.props();},'mini'));}

 const mass=h('div',{});
 if(L.j.mass&&L.j.mass.length){
  const tot=E().massTotal(L);const ti=numIn(tot,'1');
  const kv2=h('div',{class:'kv'});kv2.appendChild(h('label',{},'celkem kg'));kv2.appendChild(ti);mass.appendChild(kv2);
  mass.appendChild(btn('Nastavit celkem, škáluje vše',()=>{E().setMassTotal(L,parseFloat(ti.value)||0);U.rebuild();},'mini'));
  const cm=[0,0,0];let ws=0;for(let i=0;i<L.npts;i++){const w=L.j.mass[i]||0;ws+=w;cm[0]+=w*L.basePos[i*3];cm[1]+=w*L.basePos[i*3+1];cm[2]+=w*L.basePos[i*3+2];}
  if(ws>0){const kv3=h('div',{class:'kv'});kv3.appendChild(h('label',{},'těžiště'));kv3.appendChild(h('span',{class:'vv mono'},fmtU([cm[0]/ws,cm[1]/ws,cm[2]/ws])));mass.appendChild(kv3);}}
 else{mass.appendChild(empty(L.cat==='geometry'?'Geometry LOD nemá hmotnost, takže by ve hře neměl fyziku.':'LOD nemá #Mass#, což je mimo Geometry v pořádku.'));
  if(L.cat==='geometry'&&L.npts)mass.appendChild(btn('Přidat hmotnost',async()=>{const r=await dzPrompt('Celková hmotnost v kg:','1000','Hmotnost');if(!r)return;E().setMassTotal(L,parseFloat(r)||0);U.rebuild();},'mini'));}

 const comps=h('div',{});
 if(L.j.mass&&L.j.mass.length){
  const cn=L.selNames.filter(n=>/^component\d+$/i.test(n));
  if(cn.length){const list=h('div',{class:'vlist tall'});
   cn.forEach((n,i)=>{const mi=numIn(E().compMass(L,n),'1');mi.className='num w80';mi.onchange=()=>{E().setCompMass(L,n,parseFloat(mi.value)||0);U.rebuild();};
    list.appendChild(h('div',{class:'vrow',onclick:()=>{VEH.sel.clear();VEH.sel.add(n);VEH.afterSelChange();}},
     h('span',{class:'sw',style:'background:rgb('+VEH.compColor(i).map(v=>Math.round(v*255)).join(',')+')'}),
     h('span',{class:'nm'},n),mi,h('span',{class:'ct'},'kg')));});
   comps.appendChild(list);}
  else comps.appendChild(empty('LOD nemá komponenty.'));}
 else comps.appendChild(empty('Bez hmotnosti nejsou komponenty vážené.'));

 el.appendChild(cols(
  col('#Property# aktivního LODu',props.length?kv:empty('LOD nemá vlastnosti.'),pb),
  col('Hmotnost (#Mass#)',mass),
  col('Hmotnost po komponentách',comps)));
 const ot=(L.j.otherTaggs||[]);
 if(ot.length)el.appendChild(h('p',{class:'note'},'Další TAGGy, které se při uložení zachovají: '+ot.map(t=>t.name).join(', ')+'.'));};

// ---------------------------------------------------------------- materials
U.materials=function(){
 const el=document.getElementById('vmat');if(!el)return;el.innerHTML='';
 const L=A();if(!L){el.appendChild(empty('Není načtený model.'));return;}
 const groups=new Map();
 for(let f=0;f<L.nfaces;f++){const k=L.j.faceTex[f]+'|'+L.j.faceMat[f];let g=groups.get(k);if(!g){g={tex:L.j.textures[L.j.faceTex[f]]||'',mat:L.j.materials[L.j.faceMat[f]]||'',faces:[]};groups.set(k,g);}g.faces.push(f);}
 setCount('mat',groups.size||'');
 const list=h('div',{class:'vlist tall'});
 if(!groups.size)list.appendChild(empty('LOD nemá facety.'));
 for(const g of groups.values()){
  const te=g.tex?VEH.cache.tex.get(g.tex.toLowerCase()):null;const rv=g.mat?VEH.cache.rvmat.get(g.mat.toLowerCase()):null;
  list.appendChild(h('div',{class:'vrow',title:g.tex+'\n'+g.mat,onclick:()=>{VEH.picked.faces=new Set(g.faces);VEH.sel.clear();VEH.afterSelChange();U.matDetail(g);}},
   texCell(g.tex),
   h('span',{class:'ct dim'},g.mat?g.mat.split(/[\\/]/).pop():'bez rvmat'),
   h('span',{class:'ct'},g.faces.length+' f'),
   (te&&te.err)?h('span',{class:'ct bad'},'tex'):null,
   (rv&&rv.err)?h('span',{class:'ct bad'},'rvmat'):null));}

 const extra=h('div',{});
 const cfg=VEH.model.vehicle&&VEH.model.vehicle.cfg;
 if(cfg&&Array.isArray(cfg.hiddenSelections)&&cfg.hiddenSelections.length){
  extra.appendChild(lbl('hiddenSelections z config.cpp'));
  const l2=h('div',{class:'vlist'});
  cfg.hiddenSelections.forEach((n,i)=>{const t=(cfg.hiddenSelectionsTextures||[])[i]||'',m=(cfg.hiddenSelectionsMaterials||[])[i]||'';
   const has=!!VEH.selOf(L,n);
   l2.appendChild(h('div',{class:'vrow'+(has?'':' off'),title:t+'\n'+m,onclick:()=>{if(has){VEH.sel.clear();VEH.sel.add(n);VEH.afterSelChange();}}},
    h('span',{class:'key'},String(i)),h('span',{class:'nm'},n),
    t?texCell(t,'ct dim'):h('span',{class:'ct dim'},''),
    has?null:h('span',{class:'ct bad'},'není v LODu')));});
  extra.appendChild(l2);
  extra.appendChild(h('p',{class:'note'},'Index je pořadí, které používá skript UpdateLights. Zapíná se přepínačem hiddenSelections z configu v Zobrazení, volba Světla zkouší variantu _e.rvmat.'));}
 const secs=VEH.model.modelcfg&&VEH.model.modelcfg.sections;
 if(secs&&secs.length){const missing=secs.filter(s=>!VEH.selOf(L,s));
  extra.appendChild(h('p',{class:'note'},missing.length
   ?('V model.cfg je '+secs.length+' sections a v tomto LODu chybí '+missing.slice(0,8).join(', ')+(missing.length>8?' a další':'')+'.')
   :('Všech '+secs.length+' sections z model.cfg je v tomto LODu.')));}
 if(!extra.childNodes.length)extra.appendChild(empty('Model nemá config.cpp ani sections.'));

 el.appendChild(cols(
  col('Skupiny textura a rvmat',list),
  col('Detail skupiny',h('div',{id:'vmatDetail'},empty('Klikni na skupinu.'))),
  col('Z configu',extra)));};
// Editing a procedural colour is a text edit on every face in the group, so
// it gets a picker rather than a prompt asking for the whole string back.
function colorEditor(g,pc){
 let cur=Object.assign({},pc);
 const box=h('div',{class:'cedit'});
 const prev=swatch(cur,26);
 const pick=h('input',{type:'color'});pick.value=toHex(cur);
 const alpha=rng(0,1,0.01,cur.a,v=>{cur.a=v;av.textContent=Math.round(v*100)+' %';repaint();});
 const av=h('span',{class:'val'},Math.round(cur.a*100)+' %');
 const kind=seg([['CO','CO','albedo'],['NOHQ','NOHQ','normálová'],['SMDI','SMDI','spekulární'],['MC','MC','maska']],
  cur.type.toUpperCase(),v=>{cur.type=v;repaint();});
 const out=h('code',{class:'cstr'},procText(cur));
 function repaint(){
  const i=prev.querySelector('i');
  i.style.background='rgba('+[cur.r,cur.g,cur.b].map(v=>Math.round(v*255)).join(',')+','+cur.a+')';
  out.textContent=procText(cur);}
 pick.oninput=()=>{cur=Object.assign(fromHex(pick.value,cur),{a:cur.a,type:cur.type});repaint();};
 box.appendChild(h('div',{class:'crow'},prev,pick,
  btn('Použít na '+g.faces.length+' facet',()=>{
   const L=A();E().snapshot(L,'barva');const str=procText(cur);
   let ti=L.j.textures.indexOf(str);if(ti<0){L.j.textures.push(str);ti=L.j.textures.length-1;}
   for(const f of g.faces)L.j.faceTex[f]=ti;
   E().touch(L);g.tex=str;U.rebuild();render();},'primary')));
 box.appendChild(lbl('Průhlednost'));
 box.appendChild(h('div',{class:'slider'},alpha,av));
 box.appendChild(lbl('Druh mapy'));
 box.appendChild(kind);
 box.appendChild(out);
 return box;}

U.matDetail=async function(g){
 const box=document.getElementById('vmatDetail');if(!box)return;box.innerHTML='';
 const kv=h('div',{class:'kv'});
 const pc=procColor(g.tex);
 kv.appendChild(h('label',{},'textura'));
 kv.appendChild(pc?texCell(g.tex,'vv'):h('span',{class:'vv mono brk'},g.tex||'žádná'));
 kv.appendChild(h('label',{},'rvmat'));kv.appendChild(h('span',{class:'vv mono brk'},g.mat||'žádný'));
 kv.appendChild(h('label',{},'facet'));kv.appendChild(h('span',{class:'vv mono'},String(g.faces.length)));
 const te=g.tex?VEH.texGet(g.tex):null;
 if(te){kv.appendChild(h('label',{},'rozměr'));kv.appendChild(h('span',{class:'vv mono'},te.ok?te.w+'x'+te.h:(te.err?'nenalezena':'načítám')));}
 box.appendChild(kv);
 if(pc)box.appendChild(colorEditor(g,pc));
 const info=h('pre',{});box.appendChild(info);
 let txt='';
 if(g.mat){const rv=VEH.rvmatGet(g.mat);if(rv.data){const d=rv.data;
   txt+='PixelShader   '+d.PixelShaderID+' / '+d.VertexShaderID+'\nambient       '+JSON.stringify(d.ambient)+'\ndiffuse       '+JSON.stringify(d.diffuse)+'\nforcedDiffuse '+JSON.stringify(d.forcedDiffuse)+'\nemmisive      '+JSON.stringify(d.emmisive)+'\nspecular      '+JSON.stringify(d.specular)+' power '+d.specularPower+(d.renderFlags?'\nrenderFlags   '+JSON.stringify(d.renderFlags):'')+'\n\n';
   for(const s of d.stages)txt+='Stage'+s.i+' '+s.kind.padEnd(7)+' '+s.texture+'\n';}
  else txt+=rv.err?('rvmat: '+rv.err):'rvmat: načítám';}
 info.textContent=txt;
 const b=h('div',{class:'btns'});
 if(g.mat)b.appendChild(btn('Text rvmatu',async()=>{try{const r=await fetch('/api/file?path='+encodeURIComponent(g.mat));info.textContent=await r.text();}catch(e){VEH.toast(e.message);}},'mini'));
 if(g.tex&&!g.tex.startsWith('#'))b.appendChild(btn('Otevřít texturu',()=>window.open(VEH.api.texUrl(g.tex),'_blank'),'mini'));
 b.appendChild(btn('Změnit rvmat facet',async()=>{const L=A();const r=await dzPrompt('Cesta k rvmat pro '+g.faces.length+' facet:',g.mat,'rvmat');if(r===null)return;
  E().snapshot(L,'rvmat');let mi=L.j.materials.indexOf(r);if(mi<0){L.j.materials.push(r);mi=L.j.materials.length-1;}for(const f of g.faces)L.j.faceMat[f]=mi;E().touch(L);U.rebuild();render();},'mini'));
 b.appendChild(btn('Změnit texturu facet',async()=>{const L=A();const r=await dzPrompt('Cesta k textuře pro '+g.faces.length+' facet:',g.tex,'textura');if(r===null)return;
  E().snapshot(L,'textura');let ti=L.j.textures.indexOf(r);if(ti<0){L.j.textures.push(r);ti=L.j.textures.length-1;}for(const f of g.faces)L.j.faceTex[f]=ti;E().touch(L);U.rebuild();render();},'mini'));
 box.appendChild(b);};

// hidden selection index per face (for grouping) and the override per group
VEH.faceHiddenSel=function(L){
 const cfg=VEH.model&&VEH.model.vehicle&&VEH.model.vehicle.cfg;
 const out=new Int16Array(L.nfaces).fill(-1);
 if(!cfg||!Array.isArray(cfg.hiddenSelections))return out;
 cfg.hiddenSelections.forEach((n,i)=>{const s=VEH.selOf(L,n);if(!s)return;for(const f of s.f)if(out[f]<0)out[f]=i;});
 return out;};
VEH.hiddenSel=function(L,g){
 if(!VEH.view.hiddenCfg||g.hs===undefined||g.hs<0)return null;
 const cfg=VEH.model&&VEH.model.vehicle&&VEH.model.vehicle.cfg;if(!cfg)return null;
 let tex=(cfg.hiddenSelectionsTextures||[])[g.hs]||null,mat=(cfg.hiddenSelectionsMaterials||[])[g.hs]||null;
 if(VEH.view.lights&&mat&&!/_e\.rvmat$/i.test(mat))mat=mat.replace(/\.rvmat$/i,'_e.rvmat');
 return {tex:tex,mat:mat};};

// ---------------------------------------------------------------- animations
U.anim=function(){
 const el=document.getElementById('vanim');if(!el)return;el.innerHTML='';
 const An=VEH.anim;
 if(!An.ready||!An.sources.length){setCount('anim','');
  el.appendChild(empty(VEH.model&&VEH.model.modelcfg
   ?'model.cfg nemá pro tento model animace.'
   :'Vedle modelu není model.cfg. Hledá se i v nadřazených složkách.'));return;}
 setCount('anim',An.sources.length);
 const quick=h('div',{class:'btns'},
  btn('Otevřít dveře',()=>An.doors(true),'mini'),btn('Zavřít dveře',()=>An.doors(false),'mini'),
  btn('Točit koly',()=>An.wheels(true),'mini'),btn('Stop',()=>{An.wheels(false);An.stopAll();},'mini'),
  btn('Reset',()=>An.reset(),'mini'));
 const box=h('div',{id:'vanimList'});
 for(const s of An.sources){
  const row=h('div',{class:'anim','data-src':s.key});
  const val=numIn(An.values[s.key],'0.01');val.classList.add('val');
  const r=rng(s.min,s.max,(s.max-s.min)/200,An.values[s.key],v=>{An.set(s.key,v,true);val.value=v.toFixed(3);render();});
  val.onchange=()=>{An.set(s.key,parseFloat(val.value)||0);};
  const play=h('button',{class:'ib',title:'přehrát',onclick:()=>{
   const on=!!An.playing[s.key];
   if(on){An.play(s.key,0);}else{An.play(s.key,(s.max-s.min)*(s.loop?0.6:0.5));}
   play.innerHTML='';play.appendChild(ico(on?'play':'stop'));}},ico(An.playing[s.key]?'stop':'play'));
  row.appendChild(h('span',{class:'nm',title:s.anims.join(', ')},s.name));
  row.appendChild(s.loop?h('span',{class:'ct'},'smyčka'):h('span',{}));
  row.appendChild(val);row.appendChild(play);row.appendChild(r);
  box.appendChild(row);}
 const tree=[];const bm=An.boneMap;
 const walk=(k,d)=>{const bn=bm[k];tree.push('  '.repeat(d)+bn.name+(bn.anims.length?'   ['+bn.anims.map(a=>a.name+':'+a.type).join(', ')+']':'')+(bn.implicit?'   není v kostře':''));for(const c of bn.children)walk(c,d+1);};
 for(const k of An.order)if(!bm[k].parent||!bm[bm[k].parent])walk(k,0);
 el.appendChild(cols(
  col('Zdroje',quick,box),
  col('Kostra '+(VEH.model.modelcfg.skeletonName||'')+', '+An.order.length+' kostí',h('pre',{class:'tree'},tree.join('\n')))));};
U.syncAnim=function(key){const An=VEH.anim;
 for(const row of document.querySelectorAll('#vanimList .anim')){const k=row.dataset.src;if(key&&k!==key)continue;const v=An.values[k];
  const r=row.querySelector('input[type=range]'),n=row.querySelector('input[type=number]');if(r&&document.activeElement!==r)r.value=v;if(n&&document.activeElement!==n)n.value=(+v).toFixed(3);}};

// ---------------------------------------------------------------- focus heatmap
// Painted by the user, read by Claude. The panel is deliberately thin: a
// brush, a readout of what is painted, and the one command that fetches it.
U.heat=function(){
 const el=document.getElementById('vheat');if(!el)return;el.innerHTML='';
 const H=VEH.heat;if(!H){el.appendChild(empty('Modul značek se nenačetl.'));return;}
 setCount('heat',H.marks.length||'');

 const mode=seg([['off','vypnuto','myš ovládá kameru'],['paint','kreslit','tažením maluješ'],['erase','mazat','tažením mažeš']],
  H.mode,v=>{H.mode=v;H.hover=null;U.heat();render();});
 const rad=rng(0.01,1.5,0.01,H.radius,v=>{H.radius=v;rv.textContent=(v*100).toFixed(0)+' cm';render();});
 const rv=h('span',{class:'val'},(H.radius*100).toFixed(0)+' cm');
 const str=rng(0.1,1,0.05,H.strength,v=>{H.strength=v;sv.textContent=Math.round(v*100)+' %';});
 const sv=h('span',{class:'val'},Math.round(H.strength*100)+' %');
 const ck=(label,get,set)=>{const i=h('input',{type:'checkbox'});i.checked=get();
  i.onchange=()=>{set(i.checked);render();};
  return h('label',{class:'ck'},i,h('span',{class:'bx'},ico('check')),h('span',{class:'tx'},label));};

 const note=h('input',{type:'text',placeholder:'vzkaz ke značkám, přečte ho Claude'});
 note.value=H.note||'';
 note.onchange=()=>{H.note=note.value;H.save();};

 const rep=H.report();
 const list=h('div',{class:'vlist tall'});
 if(!rep.blobs.length)list.appendChild(empty('Zapni kreslení a táhni po modelu. Shift a kolečko mění velikost štětce, Alt maže.'));
 rep.blobs.slice(0,12).forEach((b,i)=>{
  const c=H.ramp(b.peak);
  list.appendChild(h('div',{class:'vrow',title:b.selections.map(s=>s.name).join(', '),
   onclick:()=>{const d=b.radius*4+0.5;VEH.cameraLook([b.at[0]+d,b.at[1]+d*0.6,b.at[2]+d],b.at);}},
   h('span',{class:'sw',style:'background:rgb('+c.map(v=>Math.round(v*255)).join(',')+')'}),
   h('span',{class:'nm'},b.selections.length?b.selections[0].name:'místo '+(i+1)),
   h('span',{class:'ct mono'},VEH.fmt3(b.at,2)),
   h('span',{class:'ct mono'},(b.radius*100).toFixed(0)+' cm')));});

 const stat=h('div',{class:'kv'});
 stat.appendChild(h('label',{},'značek'));stat.appendChild(h('span',{class:'vv mono'},String(H.marks.length)));
 stat.appendChild(h('label',{},'míst'));stat.appendChild(h('span',{class:'vv mono'},String(rep.blobs.length)));

 el.appendChild(cols(
  col('Štětec',mode,
   ck('Zobrazit značky',()=>H.show,v=>{H.show=v;}),
   lbl('Poloměr'),h('div',{class:'slider'},rad,rv),
   lbl('Síla'),h('div',{class:'slider'},str,sv),
   h('div',{class:'btns'},btn('Smazat vše',()=>H.clearAll(),'mini danger'))),
  col('Označená místa',stat,list),
  col('Vzkaz pro Clauda',note,
   h('p',{class:'note'},'Namaluj, kam se mám podívat, a napiš k tomu větu. Vyzvednu si to příkazem:'),
   h('pre',{},'py p3ditor_ctl.py heat'),
   h('p',{class:'note'},'Dostanu souřadnice každého místa v engine osách, jeho poloměr a selekce, které zasahuje, takže se tam umím rovnou podívat kamerou.'))));};

// ---------------------------------------------------------------- Claude
U.claude=function(){
 const el=document.getElementById('vclaudeSec');if(!el||el.dataset.built)return;el.dataset.built='1';
 el.appendChild(cols(
  col('Log',h('pre',{id:'vlog'},VEH.logLines.join('\n')),
   h('div',{class:'btns'},
    btn('Vymazat značky',()=>{VEH.marks=[];render();},'mini'),
    btn('Vymazat log',()=>{VEH.logLines=[];VEH.log('');},'mini'))),
  col('Co Claude umí',h('p',{class:'note'},'Claude ovládá editor přes server, takže může hýbat kamerou, přepínat LODy a výběry, nastavovat animace, upravovat model i dělat screenshoty. Všechno, co provede, se zapisuje do logu vlevo.'),
   h('pre',{},'py p3ditor_ctl.py help'))));};

// ---------------------------------------------------------------- help
U.helpPane=function(){
 const el=document.getElementById('vhelp');if(!el||el.dataset.built)return;el.dataset.built='1';
 const keys=(rows)=>{const t=h('div',{class:'keys'});
  for(const [k,d] of rows){t.appendChild(h('div',{class:'kk'},...k.split('+').map((x,i)=>h('kbd',{},x))));t.appendChild(h('div',{class:'kd'},d));}
  return t;};
 el.appendChild(cols(
  col('Kamera',keys([['RMB','otáčet'],['Shift+RMB','posun'],['MMB','posun'],['kolečko','zoom'],['W+S+A+D','let scénou'],['Q+E','nahoru a dolů'],['F','rámovat model'],['dvojklik','střed otáčení']])),
  col('Zobrazení',keys([['1 – 9','aktivní LOD'],['0','paměťový LOD'],['X','drátovka'],['L','popisky'],['G','mřížka'],['H','jen výběr'],['Esc','zrušit výběr']])),
  col('Výběr a úpravy',keys([['klik','vybere selekci plochy, další klik cykluje'],['Shift+klik','přidá do výběru'],['Ctrl+klik','sbírá facety a body ručně'],['šipky','posun vybraného bodu'],['Shift+šipka','po 5 cm'],['Alt+šipka','po 1 mm'],['Del','smaže vybrané proxy nebo bod'],['Ctrl+Z','zpět'],['Ctrl+Y','znovu'],['Ctrl+S','uložit']])),
  col('Souřadnice',h('p',{class:'note'},'Panel počítá v souřadnicích enginu, tedy +X vpravo, +Y nahoru a +Z vpřed. To je přesně to, co vrací GetMemoryPointPos. Soubor .p3d má tytéž osy otočené o 180 stupňů kolem Y a přepnout se dá v záložce Zobrazení.'),
   h('p',{class:'note'},'Číselná pole se dají přetáhnout myší doleva a doprava místo psaní. Shift zrychlí krok desetkrát, Alt ho zpomalí.'))));};

// ---------------------------------------------------------------- rebuild all
U.rebuild=function(){U.init();U.header();U.lods();U.selections();U.proxies();U.memory();U.props();U.materials();U.anim();U.heat();U.liv&&U.liv();U.lightsPane&&U.lightsPane();U.e3m&&U.e3m();U.claude();U.helpPane();};
// the controls, for panes that live in their own files (81_livery_ui.js)
Object.assign(U,{h,btn,lbl,sub,seg,numIn,rng,cols,col,empty,eyeBtn,setCount,swatch});
U.isTab=id=>activeTab===id;

// ---------------------------------------------------------------- file browser
U.browse=function(startDir,opts){
 opts=opts||{};
 return new Promise(resolve=>{
  let ov=document.getElementById('vbrowse');
  if(ov)ov.remove();
  ov=h('div',{id:'vbrowse',class:'on'});
  const box=h('div',{id:'vbrowseBox'});
  box.appendChild(h('div',{class:'ttl'},opts.title||'Otevřít model (.p3d, .e3m)'));
  const inp=h('input',{type:'text',placeholder:'cesta ke složce nebo souboru, například P:\\ nebo C:\\repos\\'});
  box.appendChild(inp);
  const recentBox=h('div',{class:'recent'});box.appendChild(recentBox);
  const list=h('div',{class:'list'});box.appendChild(list);
  const foot=h('div',{class:'foot'});
  const cancel=btn('Zrušit',()=>done(null));const ok=btn(opts.okLabel||'Otevřít',()=>done(inp.value.trim()),'primary');
  foot.appendChild(cancel);foot.appendChild(ok);box.appendChild(foot);
  ov.appendChild(box);document.body.appendChild(ov);
  function done(v){ov.remove();removeEventListener('keydown',key,true);resolve(v||null);}
  function key(e){if(e.key==='Escape'){e.stopPropagation();done(null);}else if(e.key==='Enter'&&document.activeElement===inp){e.stopPropagation();e.preventDefault();go(inp.value.trim());}}
  addEventListener('keydown',key,true);
  ov.onmousedown=(e)=>{if(e.target===ov)done(null);};
  let cur='';
  try{const rec=JSON.parse(localStorage.getItem('p3d.recent')||'[]');for(const r of rec.slice(0,8))recentBox.appendChild(btn(r.split(/[\\/]/).pop(),()=>done(r)));}catch(_e){}
  async function go(dir){
   list.innerHTML='';
   if(dir&&/\.(p3d|e3m)$/i.test(dir)){done(dir);return;}
   let j;try{j=await VEH.api.browse(dir);}catch(e){list.appendChild(h('div',{class:'it'},e.message));return;}
   cur=j.dir;if(!opts.saveAs)inp.value=cur?cur+'\\':'';
   if(j.parent!==null&&j.parent!==undefined)list.appendChild(h('div',{class:'it up',onclick:()=>go(j.parent)},ico('undo'),'nahoru'));
   for(const d of j.dirs)list.appendChild(h('div',{class:'it',onclick:()=>go(d.path)},ico('proxy'),d.name));
   for(const f of j.files){const it=h('div',{class:'it',onclick:()=>{for(const x of list.children)x.classList.remove('on');it.classList.add('on');inp.value=f.path;},ondblclick:()=>done(f.path)},ico('lod'),f.name,h('span',{class:'sz'},(f.size/1024).toFixed(0)+' kB'));list.appendChild(it);}
   if(!j.dirs.length&&!j.files.length)list.appendChild(h('div',{class:'it',style:'color:var(--mut)'},'prázdná složka'));}
  if(opts.saveAs&&opts.name)inp.value=(startDir||'')+'\\'+opts.name;
  go(startDir||'');
  setTimeout(()=>inp.focus(),50);});};
U.openDialog=async function(){const p=await U.browse(VEH.dir||'',{title:'Otevřít model (.p3d MLOD nebo .e3m)'});if(!p)return;
 if(VEH.dirty&&!await dzConfirm('Neuložené změny zahodit?','Otevřít'))return;VEH.open(p);};
U.saveAs=async function(){if(!VEH.model)return;const p=await U.browse(VEH.dir,{title:'Uložit jako',okLabel:'Uložit',saveAs:true,name:VEH.name});if(!p)return;
 let path=p;if(!/\.(p3d|e3m)$/i.test(path))path+=VEH.model.format==='E3M'?'.e3m':'.p3d';
 E().save(path);};
U.shot=async function(){const url=VEH.screenshot();try{const r=await VEH.api.shot(url,VEH.name.replace(/\.(p3d|e3m)$/i,'')+'_'+Date.now());VEH.toast('Screenshot: '+r.path);}catch(e){VEH.toast(e.message);}};

// ---------------------------------------------------------------- CSS
const CSS=`
 /* The island at the top already settled this palette: translucent white over
    a blurred near-black, no solid greys, and white-on-black for whatever is
    active. The dock follows it exactly so the two read as one surface.
      rest  rgba(255,255,255,.07)
      hover rgba(255,255,255,.14)
      edge  rgba(255,255,255,.10)
      on    #fff on #000
    Every icon is display:block - an inline SVG sits on the text baseline and
    leaves a descender gap underneath, which is what tipped the glyphs off
    centre inside the buttons. */
 /* The base sheet gives every button svg a 6px right margin for the sculpt
    toolbar, which pushed icon-only buttons 3px off centre here. */
 #vdock svg{display:block;margin:0}

 /* #uiTab is the old slide-out handle for the right panel. It is
    position:fixed and lives OUTSIDE #ui, so hiding #ui never touched it and
    the handle stayed on the edge with nothing behind it. */
 body.veh #ui,body.veh #uiTab,body.veh #texTab{display:none!important}
 body.veh #texwrap{bottom:calc(var(--dockh,0px) + 14px)}
 body.veh #vtoasts{bottom:calc(var(--dockh,0px) + 16px)}
 body.veh #vclaude{bottom:calc(var(--dockh,0px) + 14px)}

 #vdock{--dh:300px;--dur:.26s;
  --g1:rgba(255,255,255,.07);--g2:rgba(255,255,255,.14);--ge:rgba(255,255,255,.10);
  position:fixed;left:0;right:0;bottom:0;z-index:6;display:none;flex-direction:column;
  background:rgba(20,20,20,.85);backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px);
  border-top:1px solid var(--ge);box-shadow:0 -12px 36px rgba(0,0,0,.5);
  font:13px/1.5 'Inter',system-ui,sans-serif}
 body.veh #vdock{display:flex}
 #vdock.sizing{user-select:none}

 /* The resize strip is absolute, not a flex row: as its own row it pushed
    the tab bar 8px down and left a dead band above the buttons. It now
    overlays the top edge and its handle sits in the slack the 30px tabs
    leave inside the 46px bar. */
 #vgrip{position:absolute;left:0;right:0;top:0;height:7px;z-index:2;cursor:ns-resize}
 #vgrip::after{content:'';position:absolute;left:50%;top:2px;width:44px;height:3px;
  transform:translateX(-50%);border-radius:2px;background:var(--g2);transition:background .16s}
 #vgrip:hover::after{background:rgba(255,255,255,.34)}

 /* bar */
 #vbar{flex:none;display:flex;align-items:center;gap:8px;height:46px;padding:0 8px;
  border-bottom:1px solid var(--ge)}
 #vdock.fold #vbar{border-bottom:none}
 #vtabs{display:flex;align-items:center;gap:3px;overflow-x:auto;scrollbar-width:none;flex:1;min-width:0}
 #vtabs::-webkit-scrollbar{display:none}
 /* same box as an island button: 30px tall, 10px radius, 0 11px padding,
    600 .74rem Inter, 6px gap to the icon. Not uppercase - the extra tracking
    cost about 90px across ten tabs and they stopped fitting. */
 .vtab{display:inline-flex;align-items:center;justify-content:center;gap:6px;
  height:30px;margin:0;padding:0 11px;border:none;border-radius:10px;background:transparent;
  color:var(--text);opacity:.6;line-height:1;
  font:600 .74rem 'Inter',sans-serif;
  cursor:pointer;white-space:nowrap;transition:background .16s,opacity .16s,color .16s}
 .vtab:hover{background:var(--g1);opacity:1}
 .vtab.on{background:#fff;color:#000;opacity:1}
 .vtab svg{width:15px;height:15px;flex:none}
 .vtab .cnt{margin-left:-1px}
 .vtab .tl{line-height:1}
 .vtab .cnt{font:500 10px/1 'Roboto Mono',monospace;letter-spacing:0;opacity:.6}
 .vtab.on .cnt{opacity:.55}
 .vtab .cnt:empty{display:none}

 #vfold{display:inline-flex;align-items:center;justify-content:center;
  margin:0;width:30px;height:30px;padding:0;flex:none;
  border:none;border-radius:10px;background:var(--g1);color:var(--text);cursor:pointer}
 #vfold:hover{background:var(--g2)}
 #vfold svg{width:16px;height:16px;transition:transform var(--dur) cubic-bezier(.2,.8,.2,1)}
 #vdock.fold #vfold svg{transform:rotate(180deg)}

 #vdock .ib{display:inline-flex;align-items:center;justify-content:center;
  margin:0;width:30px;height:30px;padding:0;flex:none;
  border:none;border-radius:10px;background:var(--g1);color:var(--text);cursor:pointer;
  transition:background .16s,color .16s}
 #vdock .ib:hover{background:var(--g2)}
 #vdock .ib svg{width:15px;height:15px}
 #vdock .ib.danger{color:#e59c94}
 #vdock .ib.danger:hover{background:rgba(220,90,80,.22);color:#fff}

 /* body */
 #vbody{flex:none;overflow:auto;padding:16px;height:var(--dh);
  transition:height var(--dur) cubic-bezier(.2,.8,.2,1),opacity .18s,padding var(--dur)}
 #vdock.fold #vbody{height:0;opacity:0;padding-top:0;padding-bottom:0;overflow:hidden}
 #vbody::-webkit-scrollbar{width:9px}
 #vbody::-webkit-scrollbar-thumb{background:var(--g2);border-radius:5px}
 #vbody::-webkit-scrollbar-track{background:transparent}
 .pane{display:none}
 .pane.on{display:block;animation:vfade .22s ease}
 @keyframes vfade{from{opacity:0;transform:translateY(5px)}to{opacity:1;transform:none}}

 .cols{display:grid;gap:22px;align-items:start;
  grid-template-columns:repeat(auto-fit,minmax(272px,1fr))}
 .col{min-width:0;display:flex;flex-direction:column;gap:8px}
 #vui .lbl{font:600 .66rem/1 'Inter',sans-serif;text-transform:uppercase;letter-spacing:.11em;
  color:var(--mut);margin:0;padding:0}
 .col>.lbl:not(:first-child){margin-top:10px}
 #vui .sub{font:600 .76rem/1.3 'Inter',sans-serif;color:var(--text);margin:0}
 .note{font:12px/1.6 'Inter',sans-serif;color:var(--mut);margin:0;max-width:52ch}
 .nores{font:12px/1.5 'Inter',sans-serif;color:var(--mut);padding:11px 13px;border-radius:12px;
  border:1px solid var(--ge);background:rgba(255,255,255,.03)}

 /* checkbox */
 .ckgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(168px,1fr));gap:2px 14px}
 #vui .ck{display:inline-flex;align-items:center;gap:9px;font:12.5px/1 'Inter',sans-serif;
  cursor:pointer;padding:5px 0;margin:0;min-height:28px;color:var(--text)}
 #vui .ck input{position:absolute;opacity:0;width:0;height:0;pointer-events:none}
 #vui .ck .bx{display:inline-flex;align-items:center;justify-content:center;
  width:17px;height:17px;flex:none;border-radius:6px;border:1px solid var(--ge);
  background:var(--g1);transition:background .15s,border-color .15s}
 #vui .ck .bx svg{width:11px;height:11px;stroke:#000;stroke-width:3;opacity:0;transform:scale(.5);
  transition:opacity .15s,transform .15s cubic-bezier(.2,1.4,.4,1)}
 #vui .ck:hover .bx{background:var(--g2)}
 #vui .ck input:checked+.bx{background:#fff;border-color:#fff}
 #vui .ck input:checked+.bx svg{opacity:1;transform:none}
 #vui .ck input:focus-visible+.bx{box-shadow:0 0 0 2px rgba(255,255,255,.35)}
 #vui .ck .tx{user-select:none;line-height:1}

 /* segmented switch */
 .seg{display:inline-flex;align-self:flex-start;max-width:100%;flex-wrap:wrap;
  background:var(--g1);border-radius:12px;padding:3px;gap:3px}
 .seg button{display:inline-flex;align-items:center;justify-content:center;
  margin:0;height:26px;padding:0 11px;border:none;border-radius:9px;background:transparent;
  color:var(--text);opacity:.6;line-height:1;cursor:pointer;
  font:600 .72rem 'Inter',sans-serif;transition:background .14s,opacity .14s,color .14s}
 .seg button:hover{background:var(--g1);opacity:1}
 .seg button.on{background:#fff;color:#000;opacity:1}

 /* slider */
 .slider{display:flex;align-items:center;gap:10px}
 .slider input[type=range]{flex:1}
 .slider .val{font:500 11px/1 'Roboto Mono',monospace;color:var(--text);min-width:38px;text-align:right}
 #vui input[type=range]{-webkit-appearance:none;appearance:none;height:18px;background:transparent;margin:0}
 #vui input[type=range]::-webkit-slider-runnable-track{height:3px;border-radius:2px;background:var(--g2)}
 #vui input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:13px;height:13px;margin-top:-5px;
  border-radius:50%;background:#fff;border:none;box-shadow:0 1px 4px rgba(0,0,0,.6);cursor:grab}
 #vui input[type=range]::-webkit-slider-thumb:active{cursor:grabbing}
 #vui input[type=range]::-moz-range-track{height:3px;border-radius:2px;background:var(--g2)}
 #vui input[type=range]::-moz-range-thumb{width:13px;height:13px;border:none;border-radius:50%;background:#fff}

 /* fields */
 #vui input[type=text],#vui input[type=search],#vui input[type=number]{width:100%;
  background:var(--g1);color:var(--text);border:1px solid var(--ge);border-radius:10px;
  padding:8px 10px;font:12.5px/1.2 'Inter',sans-serif;outline:none;
  transition:border-color .15s,background .15s}
 #vui input:focus{border-color:rgba(255,255,255,.22);background:rgba(255,255,255,.1)}
 #vui input::placeholder{color:var(--mut)}
 #vui input[type=number]{font-family:'Roboto Mono',monospace;font-size:12px;cursor:ew-resize}
 #vui input[type=number]::-webkit-inner-spin-button{display:none}
 #vui .num.w80{width:86px;flex:none}
 .n3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:5px}
 .n3 .ax{position:relative;display:block}
 .n3 .ax>span{position:absolute;left:9px;top:50%;transform:translateY(-50%);pointer-events:none;
  font:600 9.5px/1 'Inter',sans-serif;letter-spacing:.08em;color:var(--mut)}
 .n3 .ax input{padding-left:22px}
 .n3 .aX>span{color:#e0605a}.n3 .aY>span{color:#7fc06a}.n3 .aZ>span{color:#5f95dd}

 /* key and value */
 #vui .kv{display:grid;grid-template-columns:auto 1fr;gap:7px 12px;align-items:center;margin:0}
 #vui .kv label{font:600 .64rem/1 'Inter',sans-serif;color:var(--mut);text-transform:uppercase;
  letter-spacing:.09em;white-space:nowrap}
 #vui .kv .vv{font:12.5px/1.3 'Inter',sans-serif;color:var(--text);min-width:0;
  overflow:hidden;text-overflow:ellipsis}
 #vui .kv .vv.mono{font:12px/1.3 'Roboto Mono',monospace}
 #vui .kv .vv.brk{word-break:break-all;white-space:normal;overflow:visible}
 #vui .kv.props{grid-template-columns:1fr 1fr auto}

 /* lists */
 #vui .vlist{max-height:180px;overflow-y:auto;border:1px solid var(--ge);border-radius:12px;
  padding:4px;background:rgba(255,255,255,.03)}
 #vui .vlist.tall{max-height:min(46vh,340px)}
 #vui .vlist::-webkit-scrollbar{width:8px}
 #vui .vlist::-webkit-scrollbar-thumb{background:var(--g2);border-radius:4px}
 #vui .vlist::-webkit-scrollbar-track{background:transparent}
 #vui .vrow{display:flex;align-items:center;gap:8px;padding:0 8px;min-height:30px;
  border-radius:9px;cursor:pointer;font:12.5px/1.2 'Inter',sans-serif;transition:background .12s}
 #vui .vrow:hover{background:var(--g1)}
 #vui .vrow.on{background:var(--g2)}
 #vui .vrow.act{box-shadow:inset 0 0 0 1px rgba(255,255,255,.35)}
 #vui .vrow.off{opacity:.45}
 #vui .vrow .nm{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 #vui .vrow .ct{display:inline-flex;align-items:center;height:19px;padding:0 7px;flex:none;
  font:500 10.5px/1 'Roboto Mono',monospace;color:var(--mut);white-space:nowrap;
  border-radius:6px;background:var(--g1)}
 #vui .vrow .ct.dim{background:transparent;padding:0;opacity:.75}
 #vui .vrow .ct.bad{color:#f0a49b;background:rgba(220,90,80,.2)}
 #vui .vrow .key{display:inline-flex;align-items:center;justify-content:center;
  width:16px;flex:none;font:600 10px/1 'Roboto Mono',monospace;color:var(--mut)}
 #vui .vrow .wt{display:inline-flex;align-items:center;height:19px;padding:0 7px;flex:none;
  font:600 9.5px/1 'Inter',sans-serif;text-transform:uppercase;letter-spacing:.08em;
  color:#f0c98a;background:rgba(240,190,110,.16);border-radius:6px}
 #vui .vrow .sw{width:11px;height:11px;flex:none;border-radius:3px;border:1px solid rgba(255,255,255,.28)}
 #vui .grouphead{color:var(--mut)}
 #vui .grouphead .tw{width:13px;height:13px;flex:none;transform:rotate(-90deg);transition:transform .18s}
 #vui .grouphead.opened .tw{transform:none}
 #vui .eye{display:inline-flex;align-items:center;justify-content:center;
  width:24px;height:24px;flex:none;border-radius:8px;border:none;
  color:var(--text);opacity:.5;background:var(--g1);
  transition:background .14s,color .14s,opacity .14s}
 #vui .eye svg{width:13px;height:13px}
 #vui .eye:hover{background:var(--g2);opacity:1}
 #vui .eye.on{background:#fff;color:#000;opacity:1}

 /* buttons: the island pill */
 #vui .btns{display:flex;flex-wrap:wrap;gap:5px;margin:0}
 #vui .btns button{display:inline-flex;align-items:center;justify-content:center;gap:6px;
  margin:0;height:30px;padding:0 12px;border:none;border-radius:10px;
  background:var(--g1);color:var(--text);line-height:1;cursor:pointer;
  font:600 .74rem 'Inter',sans-serif;white-space:nowrap;
  transition:background .16s,color .16s}
 #vui .btns button:hover{background:var(--g2)}
 #vui .btns button.primary{background:#fff;color:#000}
 #vui .btns button.primary:hover{background:#e6e6e6}
 #vui .btns button.danger{color:#e59c94}
 #vui .btns button.danger:hover{background:rgba(220,90,80,.22);color:#fff}
 #vui .btns button svg{width:14px;height:14px}

 /* animation rows */
 #vui .anim{display:grid;grid-template-columns:1fr auto 78px 30px;gap:8px;align-items:center;
  padding:8px 0;border-bottom:1px solid var(--ge)}
 #vui .anim:last-child{border-bottom:none}
 #vui .anim .nm{font:12.5px/1.2 'Inter',sans-serif;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 #vui .anim input[type=range]{grid-column:1/5;margin:0}
 #vui .anim .val{text-align:right}

 /* preformatted */
 #vui pre{font:11.5px/1.55 'Roboto Mono',monospace;color:var(--mut);white-space:pre-wrap;
  word-break:break-word;margin:0;max-height:260px;overflow:auto;background:var(--g1);
  border:1px solid var(--ge);border-radius:12px;padding:11px 13px}
 #vui pre.tree{white-space:pre;max-height:min(46vh,340px)}
 #vui pre::-webkit-scrollbar{width:8px;height:8px}
 #vui pre::-webkit-scrollbar-thumb{background:var(--g2);border-radius:4px}

 /* keyboard help */
 .keys{display:grid;grid-template-columns:auto 1fr;gap:7px 14px;align-items:center}
 .keys .kk{display:flex;gap:3px;justify-content:flex-end}
 .keys .kd{font:12px/1.4 'Inter',sans-serif;color:var(--mut)}
 #vui kbd{display:inline-flex;align-items:center;justify-content:center;height:21px;padding:0 7px;
  font:500 10.5px/1 'Roboto Mono',monospace;color:var(--text);background:var(--g1);
  border:1px solid var(--ge);border-radius:7px;white-space:nowrap}


 /* file browser */
 #vbrowse .it svg{display:block;width:15px;height:15px;flex:none;color:var(--mut)}
 #vbrowse .it.up svg{transform:rotate(90deg)}

 /* the island grew icons too, and they need the same baseline fix */
 #island button svg{display:block;width:15px;height:15px;flex:none}
 #island button{gap:7px}

 /* ── status line ──────────────────────────────────────────
    Ambient readout, not a control: no box, no border, just text. It mirrors
    the Claude indicator on the left, sitting at the same height on the right
    just above the dock. It rests at low opacity so it never competes with the
    model and comes up to full on hover. A text shadow carries it over bright
    geometry, which is what the background box used to do. */
 body.veh #stat{left:auto;right:16px;top:auto;bottom:calc(var(--dockh,0px) + 16px);
  max-width:min(46vw,620px);display:flex;align-items:center;height:auto;padding:2px 0;
  background:none;border:none;border-radius:0;box-shadow:none;backdrop-filter:none;
  -webkit-backdrop-filter:none;
  font:500 10.5px/1.4 'Roboto Mono',monospace;letter-spacing:.02em;color:#fff;
  text-shadow:0 1px 4px rgba(0,0,0,.95),0 0 2px rgba(0,0,0,.8);
  overflow:hidden;white-space:nowrap;opacity:.26;transition:opacity .2s ease;cursor:default}
 body.veh #stat:hover{opacity:1}
 body.veh #stat .sc{flex:none;color:inherit;opacity:.72}
 body.veh #stat .sc+.sc{margin-left:8px;padding-left:8px;
  border-left:1px solid rgba(255,255,255,.28)}
 body.veh #stat .sc.nm{font:600 11px/1.4 'Inter',sans-serif;opacity:1;
  min-width:0;flex:0 1 auto;overflow:hidden;text-overflow:ellipsis}
 body.veh #stat .sc.hi{opacity:1}
 body.veh #stat .sc.warn{color:#f0c98a;opacity:1}

 /* ── procedural colour ────────────────────────────────────
    The checker behind the chip is what makes aa half-transparent colour read as
    transparent instead of just darker. */
 #vui .csw{position:relative;display:inline-block;flex:none;border-radius:5px;overflow:hidden;
  box-shadow:inset 0 0 0 1px rgba(255,255,255,.22);
  background-image:linear-gradient(45deg,#3a3a3f 25%,transparent 25%,transparent 75%,#3a3a3f 75%),
   linear-gradient(45deg,#3a3a3f 25%,transparent 25%,transparent 75%,#3a3a3f 75%);
  background-size:8px 8px;background-position:0 0,4px 4px;background-color:#242428}
 #vui .csw i{position:absolute;inset:0;display:block}
 #vui .texc{display:inline-flex;align-items:center;gap:7px;min-width:0}
 #vui .texc .hx{font:500 11px/1 'Roboto Mono',monospace;color:var(--text)}
 #vui .texc .ty{font:600 9px/1 'Inter',sans-serif;letter-spacing:.09em;color:var(--mut);
  background:var(--g1);border-radius:5px;padding:3px 5px}
 #vui .cedit{display:flex;flex-direction:column;gap:8px;padding:11px;border-radius:12px;
  border:1px solid var(--ge);background:rgba(255,255,255,.03)}
 #vui .cedit .crow{display:flex;align-items:center;gap:9px}
 #vui .cedit input[type=color]{width:42px;height:30px;padding:2px;flex:none;cursor:pointer;
  background:var(--g1);border:1px solid var(--ge);border-radius:9px}
 #vui .cedit input[type=color]::-webkit-color-swatch-wrapper{padding:0}
 #vui .cedit input[type=color]::-webkit-color-swatch{border:none;border-radius:7px}
 #vui .cedit input[type=color]::-moz-color-swatch{border:none;border-radius:7px}
 #vui .cedit .crow button{flex:1}
 #vui .cstr{font:10.5px/1.5 'Roboto Mono',monospace;color:var(--mut);word-break:break-all}

 /* icon-only island button, square like the dock's */
 #island button.ionly{width:30px;padding:0;justify-content:center}

 @media (max-width:1240px){.vtab .tl{display:none}.vtab{padding:0 9px}}
 @media (max-width:820px){#stat{max-width:56vw}}
`;

// boot the panel (hidden until vehicle mode)
U.init();
})();
