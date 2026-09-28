// ============================================================================
// P3DITOR vehicle mode - side panel, file browser, hidden selections.
// Lives inside #ui (the sculpt panel); while body.veh the sculpt sections
// are hidden and #vui shows instead, so the slide tab keeps working.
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
function chk(label,key,onchange){const i=h('input',{type:'checkbox'});i.checked=!!VEH.view[key];i.dataset.key=key;
 i.onchange=()=>{VEH.view[key]=i.checked;for(const L of VEH.lods){L.dirtySel=true;if(key==='hiddenCfg'||key==='lights')L.dirtyGeom=true;}if(onchange)onchange(i.checked);render();};
 return h('label',{class:'chk'},i,label);}
function numIn(v,step,onchange){const i=h('input',{type:'number',step:step||'any'});i.value=(typeof v==='number')?(+v.toFixed(4)):v;if(onchange)i.onchange=()=>onchange(parseFloat(i.value));return i;}
function n3(vals,onchange){const box=h('div',{class:'n3'});const ins=vals.map((v,k)=>numIn(v,'0.001',()=>onchange&&onchange(ins.map(x=>parseFloat(x.value)||0))));ins.forEach(i=>box.appendChild(i));box.ins=ins;return box;}
function grp(id,title,open,...kids){const g=h('div',{class:'sec grp'+(open?' open':''),id:id},
 h('div',{class:'ghead',html:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>'+title}),
 h('div',{class:'gbody'},...kids));
 const st=localStorage.getItem('p3d.grp.'+id);if(st==='1')g.classList.add('open');else if(st==='0')g.classList.remove('open');
 g.querySelector('.ghead').onclick=()=>{g.classList.toggle('open');localStorage.setItem('p3d.grp.'+id,g.classList.contains('open')?'1':'0');try{placeTabs();}catch(_e){}};
 return g;}
function A(){return VEH.lods[VEH.activeLod];}
function fmtU(pFile){return VEH.fmt3(VEH.fileToUser(pFile));}

// ---------------------------------------------------------------- build panel
U.init=function(){
 if(document.getElementById('vui'))return;
 const ui=document.getElementById('ui');
 const css=h('style',{},`body.veh #ui > .sec:not(#vui){display:none} #vui{display:none;padding:0} body.veh #vui{display:block}
  #vui > .sec{border-bottom:1px solid var(--border)} #vui .head{padding:12px 14px} #vui .head .nm{font:600 13px 'Inter',sans-serif;word-break:break-all}`);
 document.head.appendChild(css);
 const root=h('div',{id:'vui',class:'sec'});
 root.appendChild(h('div',{class:'head',id:'vhead'}));
 root.appendChild(grp('gVView','Zobrazení',true,h('div',{id:'vview'})));
 root.appendChild(grp('gVLods','LODy',true,h('div',{id:'vlods'})));
 root.appendChild(grp('gVSel','Selekce',true,h('div',{id:'vsel'})));
 root.appendChild(grp('gVProxy','Proxy',false,h('div',{id:'vproxy'})));
 root.appendChild(grp('gVMem','Paměťové body a osy',false,h('div',{id:'vmem'})));
 root.appendChild(grp('gVProps','Vlastnosti a hmotnost',false,h('div',{id:'vprops'})));
 root.appendChild(grp('gVMat','Materiály a textury',false,h('div',{id:'vmat'})));
 root.appendChild(grp('gVAnim','Animace (model.cfg)',true,h('div',{id:'vanim'})));
 root.appendChild(grp('gVClaude','Claude',false,h('div',{id:'vclaudeSec'})));
 root.appendChild(grp('gVHelp','Nápověda',false,h('div',{class:'hint',style:'margin-top:0',html:
  '<kbd>RMB</kbd> otáčet · <kbd>Shift+RMB</kbd>/<kbd>MMB</kbd> posun · kolečko zoom · <kbd>WSAD/QE</kbd> let · <kbd>F</kbd> rámovat model · dvojklik = střed otáčení<br>'+
  '<kbd>1–9</kbd> aktivní LOD, <kbd>0</kbd> paměť · <kbd>X</kbd> drátovka · <kbd>L</kbd> popisky · <kbd>G</kbd> mřížka · <kbd>H</kbd> jen výběr · <kbd>Esc</kbd> zrušit výběr<br>'+
  'Klik na plochu = její selekce (další klik cykluje), <kbd>Shift</kbd> přidá, <kbd>Ctrl</kbd>+klik sbírá facety/body ručně (→ Nová selekce). '+
  'Klik na bod/proxy = vybrat; šipky gizma nebo <kbd>←→↑↓ PgUp PgDn</kbd> posouvají (Shift 5 cm, Alt 1 mm). <kbd>Del</kbd> smaže vybrané proxy/body. <kbd>Ctrl+Z</kbd>/<kbd>Ctrl+Y</kbd> zpět/znovu, <kbd>Ctrl+S</kbd> uložit.<br>'+
  'Souřadnice jsou engine (+X vpravo, +Y nahoru, +Z vpřed), přepínač v Zobrazení. Ovládání z Claude: <b>py p3ditor_ctl.py help</b>.'})));
 ui.insertBefore(root,ui.firstChild);
 // island buttons
 const isl=document.getElementById('island');
 if(isl&&VEH.served){
  const mk=(id,text,fn,cls)=>{const b=h('button',{id:id,class:cls||'',onclick:fn},h('span',{},text));return b;};
  isl.insertBefore(mk('vOpen','Otevřít .p3d',()=>U.openDialog()),isl.firstChild);
  isl.appendChild(h('div',{class:'isep vonly'}));
  isl.appendChild(mk('vSave','Uložit',()=>E().save(),'primary vonly'));
  isl.appendChild(mk('vSaveAs','Uložit jako',()=>U.saveAs(),'vonly'));
  isl.appendChild(mk('vShot','Screenshot',()=>U.shot(),'vonly'));
  isl.appendChild(mk('vExit','Sochař',()=>{if(VEH.dirty&&!confirm('Neuložené změny zahodit?'))return;VEH.deactivate();},'vonly'));}
 U.viewBox();
};
U.show=function(on){U.init();try{placeTabs();}catch(_e){}};

// ---------------------------------------------------------------- header
U.header=function(){
 const el=document.getElementById('vhead');if(!el)return;el.innerHTML='';
 const m=VEH.model;
 if(!m){el.appendChild(h('div',{class:'nm'},'Vozidlový režim'));el.appendChild(h('div',{class:'hint2'},'Otevři .p3d (MLOD) přes „Otevřít .p3d" nahoře. Server: py mlod_edit.py serve'));return;}
 const det=m.detection||{};
 el.appendChild(h('div',{class:'nm'},VEH.name+(VEH.dirty?' *':'')));
 const badges=h('div',{style:'margin:6px 0 4px'});
 badges.appendChild(h('span',{class:'badge '+(det.isVehicle?'ok':''),title:(det.reasons||[]).join('\n')},det.isVehicle?'vozidlo':'model'));
 badges.appendChild(h('span',{class:'badge'},m.format));
 if(m.vehicle)badges.appendChild(h('span',{class:'badge',title:m.vehicle.file},m.vehicle.className));
 if(m.modelcfg)badges.appendChild(h('span',{class:'badge',title:m.modelcfg.file},'model.cfg · '+m.modelcfg.animations.length+' anim'));
 else badges.appendChild(h('span',{class:'badge warn'},'bez model.cfg'));
 el.appendChild(badges);
 if(det.reasons&&det.reasons.length)el.appendChild(h('div',{class:'hint2'},det.reasons.join(' · ')));
 if(m.errors&&m.errors.length)el.appendChild(h('div',{class:'hint2',style:'color:#f0c060'},m.errors.join('\n')));
 el.appendChild(h('div',{class:'hint2',style:'word-break:break-all'},m.path));
 const b=h('div',{class:'btns'});
 b.appendChild(btn('Znovu načíst',async()=>{if(VEH.dirty&&!await dzConfirm('Neuložené změny zahodit a načíst soubor znovu?','Znovu načíst'))return;const j=await VEH.api.model(VEH.path,true);VEH.loadJson(j);},'mini'));
 b.appendChild(btn('Rámovat (F)',()=>VEH.cameraFit(),'mini'));
 b.appendChild(btn('Zpět (Ctrl+Z)',()=>E().undo(),'mini'));
 el.appendChild(b);};

// ---------------------------------------------------------------- view
U.viewBox=function(){
 const el=document.getElementById('vview');if(!el)return;el.innerHTML='';
 el.appendChild(h('div',{},chk('Drátovka','wire'),chk('Hrany geometrie','hullEdges'),chk('Popisky','labels'),chk('Proxy','proxies'),chk('Meshe proxy','proxyMesh'),
  chk('Mřížka','grid'),chk('Osy','axes'),chk('Obálka LODu','bbox'),chk('Jen výběr','hideUnselected'),chk('hiddenSelections z configu','hiddenCfg'),chk('Světla (_e rvmat)','lights'),chk('Cull jako hra','cull')));
 const al=h('input',{type:'range',min:'0.05',max:'1',step:'0.05'});al.value=VEH.view.geoAlpha;
 al.oninput=()=>{VEH.view.geoAlpha=+al.value;render();};
 el.appendChild(lbl('Průhlednost geometrie'));el.appendChild(al);
 const kv=h('div',{class:'kv'});
 const shade=h('select',{},h('option',{value:'rvmat'},'rvmat (normály, spekulár, emise)'),h('option',{value:'plain'},'jen textura'),h('option',{value:'flat'},'bez textur'));
 shade.value=VEH.view.shade;shade.onchange=()=>{VEH.view.shade=shade.value;render();};
 const space=h('select',{},h('option',{value:'engine'},'engine (+X vpravo, +Z vpřed)'),h('option',{value:'file'},'soubor (.p3d syrově)'));
 space.value=VEH.view.space;space.onchange=()=>{VEH.view.space=space.value;U.rebuild();VEH.status();render();};
 const snap=h('select',{},...[['0','vypnuto'],['0.001','1 mm'],['0.005','5 mm'],['0.01','1 cm'],['0.05','5 cm'],['0.1','10 cm']].map(([v,t])=>h('option',{value:v},t)));
 snap.value=String(VEH.view.snap||0);snap.onchange=()=>{VEH.view.snap=+snap.value;};
 kv.appendChild(h('label',{},'Stínování'));kv.appendChild(shade);kv.appendChild(h('label',{},'Souřadnice'));kv.appendChild(space);kv.appendChild(h('label',{},'Snap gizma'));kv.appendChild(snap);
 el.appendChild(kv);};
U.syncView=function(){for(const i of document.querySelectorAll('#vview input[type=checkbox]'))i.checked=!!VEH.view[i.dataset.key];};

// ---------------------------------------------------------------- LODs
U.lods=function(){
 const el=document.getElementById('vlods');if(!el)return;el.innerHTML='';
 if(!VEH.lods.length){el.appendChild(h('div',{class:'hint2'},'—'));return;}
 const list=h('div',{class:'vlist',style:'max-height:260px'});
 VEH.lods.forEach((L,i)=>{
  const eye=h('span',{class:'eye'+(L.visible?' on':''),title:'zobrazit / skrýt',onclick:(e)=>{e.stopPropagation();L.visible=!L.visible;U.lods();render();}},L.visible?'●':'');
  const row=h('div',{class:'vrow'+(i===VEH.activeLod?' on act':''),onclick:()=>VEH.setActiveLod(i)},
   eye,h('span',{class:'ct',style:'width:14px'},String(i+1<10?i+1:'')),h('span',{class:'nm',title:'rozlišení '+L.res},L.label),
   h('span',{class:'ct'},(L.npts?L.npts+' b · '+L.ntri+' tri':'')+(L.selNames.length?' · '+L.selNames.length+' sel':'')+(L.proxies.length?' · '+L.proxies.length+' px':'')));
  list.appendChild(row);});
 el.appendChild(list);
 const b=h('div',{class:'btns'});
 b.appendChild(btn('Jen aktivní',()=>{VEH.lods.forEach((L,i)=>L.visible=i===VEH.activeLod);U.lods();render();},'mini'));
 b.appendChild(btn('Vše',()=>{VEH.lods.forEach(L=>L.visible=true);U.lods();render();},'mini'));
 b.appendChild(btn('Geometrie ±',()=>{const any=VEH.lods.some(L=>L.cat==='geometry'&&L.visible);VEH.lods.forEach(L=>{if(L.cat==='geometry')L.visible=!any;});U.lods();render();},'mini'));
 b.appendChild(btn('Vizuální ±',()=>{const any=VEH.lods.some(L=>L.cat==='visual'&&L.visible);VEH.lods.forEach(L=>{if(L.cat==='visual')L.visible=!any;});U.lods();render();},'mini'));
 b.appendChild(btn('Duplikovat…',async()=>{const r=await dzPrompt('Rozlišení nového LODu (např. 4, 1e13, 6e15):',String(A().res),'Kopie LODu');if(r===null||r==='')return;E().duplicateLod(VEH.activeLod,parseFloat(r));U.rebuild();render();},'mini'));
 b.appendChild(btn('Rozlišení…',async()=>{const r=await dzPrompt('Nové rozlišení aktivního LODu:',String(A().res),'Rozlišení');if(r===null||r==='')return;E().setLodRes(VEH.activeLod,parseFloat(r));U.rebuild();render();},'mini'));
 b.appendChild(btn('Smazat LOD',async()=>{if(!await dzConfirm('Smazat LOD '+A().label+'?','Smazat LOD'))return;E().deleteLod(VEH.activeLod);U.rebuild();render();},'mini danger'));
 el.appendChild(b);
 const L=A();if(L)el.appendChild(h('div',{class:'hint2'},'Aktivní: '+L.label+' · '+L.kind+(L.bbox?' · obálka '+fmtU(L.bbox[0])+' … '+fmtU(L.bbox[1]):'')));};

// ---------------------------------------------------------------- selections
let selFilter='';
U.selections=function(){
 const el=document.getElementById('vsel');if(!el)return;el.innerHTML='';
 const L=A();if(!L){return;}
 const search=h('input',{type:'search',placeholder:'hledat selekci…'});search.value=selFilter;
 search.oninput=()=>{selFilter=search.value;U.selList();};
 el.appendChild(search);
 el.appendChild(h('div',{id:'vselList'}));
 const b=h('div',{class:'btns'});
 b.appendChild(btn('Rámovat',()=>{const n=[...VEH.sel][0];if(n)VEH.cameraFitSelection(n);},'mini'));
 b.appendChild(btn('Jen výběr (H)',()=>{VEH.view.hideUnselected=!VEH.view.hideUnselected;U.syncView();render();},'mini'));
 b.appendChild(btn('Přejmenovat…',async()=>{const n=[...VEH.sel][0];if(!n)return;const r=await dzPrompt('Nové jméno selekce:',n,'Přejmenovat');if(!r||r===n)return;
  E().snapshot(L,'přejmenovat');if(!E().renameSel(L,n,r))alert('Jméno už existuje.');E().touch(L);U.rebuild();render();},'mini'));
 b.appendChild(btn('Smazat selekci',async()=>{if(!VEH.sel.size)return;if(!await dzConfirm('Smazat selekce '+[...VEH.sel].join(', ')+'? (body a facety zůstanou)','Smazat'))return;
  E().snapshot(L,'smazat selekce');for(const n of [...VEH.sel])E().deleteSel(L,n);E().touch(L);U.rebuild();render();},'mini danger'));
 b.appendChild(btn('Nová z ručního výběru…',async()=>{if(!VEH.picked.faces.size&&!VEH.picked.pts.size){alert('Nejdřív Ctrl+klikem posbírej facety nebo body.');return;}
  const r=await dzPrompt('Jméno nové selekce ('+VEH.picked.faces.size+' facet, '+VEH.picked.pts.size+' bodů):','','Nová selekce');if(!r)return;
  E().snapshot(L,'nová selekce');if(!E().createSel(L,r,[...VEH.picked.faces],[...VEH.picked.pts]))alert('Selekce už existuje.');
  VEH.picked.faces.clear();VEH.picked.pts.clear();E().touch(L);VEH.sel.clear();VEH.sel.add(r);U.rebuild();render();},'mini'));
 b.appendChild(btn('Přidat ruční do…',async()=>{if(!VEH.picked.faces.size&&!VEH.picked.pts.size){alert('Nic ručně vybraného.');return;}
  const r=await dzPrompt('Do které selekce přidat?',[...VEH.sel][0]||'','Přidat do selekce');if(!r)return;
  E().snapshot(L,'do selekce');if(!E().addToSel(L,r,[...VEH.picked.faces],[...VEH.picked.pts]))alert('Selekce není.');VEH.picked.faces.clear();VEH.picked.pts.clear();E().touch(L);U.rebuild();render();},'mini'));
 b.appendChild(btn('Odebrat ruční z…',async()=>{const r=await dzPrompt('Ze které selekce odebrat ručně vybrané facety/body?',[...VEH.sel][0]||'','Odebrat');if(!r)return;
  E().snapshot(L,'ze selekce');E().removeFromSel(L,r,[...VEH.picked.faces],[...VEH.picked.pts]);VEH.picked.faces.clear();VEH.picked.pts.clear();E().touch(L);U.rebuild();render();},'mini'));
 b.appendChild(btn('Zrušit ruční výběr',()=>{VEH.picked.faces.clear();VEH.picked.pts.clear();VEH.afterSelChange();},'mini'));
 el.appendChild(b);
 el.appendChild(h('div',{class:'hint2'},'Klik na plochu vybere její selekci, Shift přidá, Ctrl+klik sbírá facety/body ručně. Komponenty geometrie jsou barevně.'));
 U.selList();};
U.selList=function(){
 const box=document.getElementById('vselList');if(!box)return;box.innerHTML='';
 const L=A();if(!L)return;
 const f=selFilter.toLowerCase();
 const names=L.selNames.filter(n=>!/^proxy:/i.test(n));
 const comps=names.filter(n=>/^component\d+$/i.test(n)),rest=names.filter(n=>!/^component\d+$/i.test(n));
 const mk=(n,ci)=>{const s=L.j.sels[n];
  const row=h('div',{class:'vrow'+(VEH.sel.has(n)?' on':''),'data-sel':n,
   onclick:(e)=>{if(!e.shiftKey){VEH.sel.clear();VEH.picked.faces.clear();VEH.picked.pts.clear();}if(VEH.sel.has(n)&&e.shiftKey)VEH.sel.delete(n);else VEH.sel.add(n);VEH.afterSelChange();},
   ondblclick:()=>VEH.cameraFitSelection(n)},
   ci>=0?h('span',{class:'sw',style:'background:rgb('+VEH.compColor(ci).map(v=>Math.round(v*255)).join(',')+')'}):null,
   h('span',{class:'nm',title:n},n),
   s.pw?h('span',{class:'weight',title:'vážená selekce'},'⚖'):null,
   h('span',{class:'ct'},s.p.length+'b'+(s.f.length?' '+s.f.length+'f':'')+(L.j.mass&&ci>=0?' '+E().compMass(L,n).toFixed(0)+'kg':'')));
  return row;};
 const list=h('div',{class:'vlist'});
 let shown=0;
 for(const n of rest){if(f&&!n.toLowerCase().includes(f))continue;list.appendChild(mk(n,-1));shown++;}
 if(comps.length){
  const open=localStorage.getItem('p3d.comps')==='1'||!!f;
  const head=h('div',{class:'vrow',style:'color:var(--mut)',onclick:()=>{localStorage.setItem('p3d.comps',open?'0':'1');U.selList();}},h('span',{class:'nm'},(open?'▾ ':'▸ ')+'Komponenty ('+comps.length+')'+(L.j.mass?' · '+E().massTotal(L).toFixed(0)+' kg':'')));
  list.appendChild(head);
  if(open)comps.forEach((n,i)=>{if(f&&!n.toLowerCase().includes(f))return;list.appendChild(mk(n,i));shown++;});}
 if(!shown&&!comps.length)list.appendChild(h('div',{class:'hint2'},'LOD nemá pojmenované selekce.'));
 box.appendChild(list);};
U.refreshSel=function(){for(const r of document.querySelectorAll('#vselList .vrow[data-sel]'))r.classList.toggle('on',VEH.sel.has(r.dataset.sel));
 for(const r of document.querySelectorAll('#vproxyList .vrow[data-sel]'))r.classList.toggle('on',VEH.sel.has(r.dataset.sel));
 for(const r of document.querySelectorAll('#vmemList .vrow[data-sel]'))r.classList.toggle('on',VEH.sel.has(r.dataset.sel));
 U.proxyDetail();U.memDetail();};

// ---------------------------------------------------------------- proxies
U.proxies=function(){
 const el=document.getElementById('vproxy');if(!el)return;el.innerHTML='';
 const L=A();if(!L)return;
 const list=h('div',{class:'vlist',id:'vproxyList'});
 if(!L.proxies.length)list.appendChild(h('div',{class:'hint2'},'LOD nemá proxy.'));
 for(const p of L.proxies){const bone=VEH.pointSelections(L,p.tri[0]).filter(n=>!/^proxy:/i.test(n));
  const e=VEH.cache.proxy.get(p.path.toLowerCase());
  list.appendChild(h('div',{class:'vrow'+(VEH.sel.has(p.sel)?' on':''),'data-sel':p.sel,title:p.path,
   onclick:(ev)=>{if(!ev.shiftKey)VEH.sel.clear();VEH.sel.add(p.sel);VEH.afterSelChange();},ondblclick:()=>VEH.cameraFitSelection(p.sel)},
   h('span',{class:'nm'},p.path.split(/[\\/]/).pop()+'.'+String(p.index).padStart(3,'0')),
   h('span',{class:'ct'},(bone.length?bone[0]+' · ':'')+(e&&e.err?'✗ nenalezeno':(e&&e.odol?'ODOL':'')))));}
 el.appendChild(list);
 el.appendChild(h('div',{id:'vproxyDetail'}));
 const b=h('div',{class:'btns'});
 b.appendChild(btn('Přidat proxy…',async()=>{const path=await U.browse('P:\\',{title:'Model proxy (.p3d)',gamePath:true});if(!path)return;
  const gp=U.toGamePath(path);const bone=await dzPrompt('Do selekce (kost), volitelné:','','Proxy');
  const name=E().addProxy(L,gp,E().frameFromUser(VEH.dispToEng([cam.cx,cam.cy,cam.cz]),[0,0,0]),0.25,bone||null);
  VEH.sel.clear();VEH.sel.add(name);U.rebuild();render();},'mini'));
 b.appendChild(btn('Smazat proxy',()=>E().deleteHovered(),'mini danger'));
 b.appendChild(btn('Kopírovat do LODu…',async()=>{const sel=[...VEH.sel].find(n=>/^proxy:/i.test(n));if(!sel){alert('Vyber proxy.');return;}
  const r=await dzPrompt('Do kterého LODu? (číslo 1-'+VEH.lods.length+', nebo geometry/view/fire/memory)','','Kopie proxy');if(!r)return;
  let T=VEH.findLod(r);if(!T&&/^\d+$/.test(r))T=VEH.lods[+r-1];if(!T){alert('LOD nenalezen.');return;}
  E().copyProxy(L,sel,T);U.rebuild();render();},'mini'));
 b.appendChild(btn('Načíst meshe znovu',()=>{VEH.cache.proxy.clear();render();},'mini'));
 el.appendChild(b);
 U.proxyDetail();};
U.proxyDetail=function(){
 const box=document.getElementById('vproxyDetail');if(!box)return;box.innerHTML='';
 const L=A();if(!L)return;
 const sel=[...VEH.sel].find(n=>/^proxy:/i.test(n));const p=sel&&L.proxies.find(x=>x.sel===sel);if(!p)return;
 const fr=VEH.proxyFrame(L,p);const u=E().frameToUser(fr);
 box.appendChild(sub('Vybraná proxy'));
 const path=h('input',{type:'text'});path.value=p.path;
 const pos=n3(u.pos),rot=n3(u.rot);const sc=numIn(fr.scale,'0.01');
 const kv=h('div',{class:'kv'});
 kv.appendChild(h('label',{},'cesta'));kv.appendChild(path);
 kv.appendChild(h('label',{},'pozice'));kv.appendChild(pos);
 kv.appendChild(h('label',{},'rotace °'));kv.appendChild(rot);
 kv.appendChild(h('label',{},'měřítko'));kv.appendChild(sc);
 box.appendChild(kv);
 const b=h('div',{class:'btns'});
 b.appendChild(btn('Použít',()=>{
  const P=pos.ins.map(i=>parseFloat(i.value)||0),Rr=rot.ins.map(i=>parseFloat(i.value)||0);
  const fr2=E().frameFromUser(P,Rr);E().setProxyFrame(L,p.sel,fr2,parseFloat(sc.value)||0.25);
  if(path.value.trim()&&path.value.trim()!==p.path){const nn=E().setProxyPath(L,p.sel,path.value.trim());if(nn){VEH.sel.clear();VEH.sel.add(nn);}}
  U.rebuild();render();},'mini primary'));
 b.appendChild(btn('Vybrat soubor…',async()=>{const f=await U.browse(VEH.dir,{title:'Model proxy (.p3d)'});if(f)path.value=U.toGamePath(f);},'mini'));
 b.appendChild(btn('Rámovat',()=>VEH.cameraFitSelection(p.sel),'mini'));
 box.appendChild(b);
 const bones=VEH.pointSelections(L,p.tri[0]).filter(n=>!/^proxy:/i.test(n));
 box.appendChild(h('div',{class:'hint2'},'trojúhelník body '+p.tri.join(', ')+(bones.length?' · v selekcích '+bones.join(', '):' · v žádné kosti (nehýbe se s animací)')));};
U.toGamePath=function(abs){
 // absolute path -> game path via the prefix map the server inferred
 const pm=(VEH.model&&VEH.model.prefixMap)||{};
 let best=null;
 for(const pref in pm){const dir=pm[pref];if(abs.toLowerCase().startsWith(dir.toLowerCase()+'\\')){if(!best||dir.length>best[1].length)best=[pref,dir];}}
 let rel;
 if(best)rel=best[0]+abs.slice(best[1].length);
 else if(/^P:\\/i.test(abs))rel=abs.slice(3);
 else rel=abs;
 rel=rel.replace(/\.p3d$/i,'');
 return '\\'+rel.replace(/^\\+/,'');};

// ---------------------------------------------------------------- memory
U.memory=function(){
 const el=document.getElementById('vmem');if(!el)return;el.innerHTML='';
 const M=E().memLod();
 if(!M){el.appendChild(h('div',{class:'hint2'},'Model nemá Memory LOD.'));
  el.appendChild(btn('Přidat Memory LOD',()=>{E().snapshotAll('memory LOD');const j={res:1e15,kind:'Memory',cat:'memory',major:28,minor:256,flags:0,pts:[],ptFlags:[],normals:[],textures:[''],materials:[''],sels:{},props:[['autocenter','0']],mass:null,sharp:null,otherTaggs:[],proxies:[],faceNV:[],faceV:[],faceN:[],faceUV:[],faceFlags:[],faceTex:[],faceMat:[]};
   VEH.model.lods.push(j);VEH.lods.push(VEH.buildLod(j,VEH.lods.length));U.rebuild();render();},'mini'));return;}
 const search=h('input',{type:'search',placeholder:'hledat bod…'});search.value=U.memFilter||'';search.oninput=()=>{U.memFilter=search.value;U.memList();};
 el.appendChild(search);
 el.appendChild(h('div',{id:'vmemList'}));
 el.appendChild(h('div',{id:'vmemDetail'}));
 const b=h('div',{class:'btns'});
 b.appendChild(btn('Přidat bod…',async()=>{const n=await dzPrompt('Jméno paměťového bodu:','','Nový bod');if(!n)return;
  const c=VEH.dispToEng([cam.cx,cam.cy,cam.cz]);E().setMemPoint(M,n,VEH.userToFile(VEH.view.space==='file'?VEH.engToFile(c):c));
  VEH.setActiveLod(M.idx);VEH.sel.clear();VEH.sel.add(n);U.rebuild();render();},'mini'));
 b.appendChild(btn('Přidat osu…',async()=>{const n=await dzPrompt('Jméno osy (dva body, začátek→konec):','','Nová osa');if(!n)return;
  const c=VEH.dispToEng([cam.cx,cam.cy,cam.cz]);E().snapshot(M,'osa '+n);
  const a=VEH.userToFile(VEH.view.space==='file'?VEH.engToFile(c):c),bpt=[a[0],a[1]+0.5,a[2]];
  const i0=E().addPoint(M,a),i1=E().addPoint(M,bpt);M.j.sels[n]={p:[i0,i1],f:[]};E().touch(M);
  VEH.setActiveLod(M.idx);VEH.sel.clear();VEH.sel.add(n);U.rebuild();render();},'mini'));
 b.appendChild(btn('Duplikovat…',async()=>{const n=[...VEH.sel][0];const s=n&&VEH.selOf(M,n);if(!s){alert('Vyber bod/osu.');return;}
  const nn=await dzPrompt('Jméno kopie:',n+'_2','Kopie');if(!nn||M.j.sels[nn])return;E().snapshot(M,'kopie '+n);
  const idx=[...s.p].sort((a,b)=>a-b).map(i=>E().addPoint(M,[M.j.pts[i*3],M.j.pts[i*3+1],M.j.pts[i*3+2]]));M.j.sels[nn]={p:idx,f:[]};E().touch(M);
  VEH.sel.clear();VEH.sel.add(nn);U.rebuild();render();},'mini'));
 b.appendChild(btn('Zrcadlit X…',async()=>{const n=[...VEH.sel][0];const s=n&&VEH.selOf(M,n);if(!s){alert('Vyber bod/osu.');return;}
  const guess=n.replace(/_1_(\d)/,'_2_$1').replace(/left/i,'right').replace(/_l(\b|_)/i,'_r$1');
  const nn=await dzPrompt('Jméno zrcadleného bodu:',guess===n?n+'_mirror':guess,'Zrcadlit');if(!nn)return;E().snapshot(M,'zrcadlo '+n);
  const idx=[...s.p].sort((a,b)=>a-b).map(i=>E().addPoint(M,[-M.j.pts[i*3],M.j.pts[i*3+1],M.j.pts[i*3+2]]));
  if(M.j.sels[nn]){const old=M.j.sels[nn];old.p.forEach((i,k)=>{if(idx[k]!==undefined){E().setPoint(M,i,[M.j.pts[idx[k]*3],M.j.pts[idx[k]*3+1],M.j.pts[idx[k]*3+2]]);}});E().removePoints(M,new Set(idx));}
  else M.j.sels[nn]={p:idx,f:[]};
  E().touch(M);VEH.sel.clear();VEH.sel.add(nn);U.rebuild();render();},'mini'));
 b.appendChild(btn('Smazat',()=>E().deleteHovered(),'mini danger'));
 el.appendChild(b);
 U.memList();U.memDetail();};
U.memList=function(){
 const box=document.getElementById('vmemList');if(!box)return;box.innerHTML='';
 const M=E().memLod();if(!M)return;const f=(U.memFilter||'').toLowerCase();
 const list=h('div',{class:'vlist',id:'vmemListInner'});
 for(const n of M.selNames){const s=M.j.sels[n];if(s.f.length||/^proxy:/i.test(n))continue;if(f&&!n.toLowerCase().includes(f))continue;
  const p0=s.p.length?VEH.fileToUser([M.curPos[s.p[0]*3],M.curPos[s.p[0]*3+1],M.curPos[s.p[0]*3+2]]):null;
  list.appendChild(h('div',{class:'vrow'+(VEH.sel.has(n)?' on':''),'data-sel':n,
   onclick:(e)=>{if(VEH.activeLod!==M.idx){VEH.activeLod=M.idx;M.visible=true;U.rebuild();}if(!e.shiftKey)VEH.sel.clear();VEH.sel.add(n);VEH.afterSelChange();},
   ondblclick:()=>{VEH.setActiveLod(M.idx);VEH.sel.add(n);VEH.cameraFitSelection(n);}},
   h('span',{class:'nm'},n),h('span',{class:'ct'},s.p.length===2?'osa':(s.p.length>2?s.p.length+' b':(p0?VEH.fmt3(p0,2):'')))));}
 box.appendChild(list);};
U.memDetail=function(){
 const box=document.getElementById('vmemDetail');if(!box)return;box.innerHTML='';
 const M=E().memLod();if(!M||VEH.activeLod!==M.idx)return;
 const n=[...VEH.sel].find(x=>!/^proxy:/i.test(x)&&VEH.selOf(M,x));if(!n)return;
 const s=VEH.selOf(M,n);const idx=[...s.p].sort((a,b)=>a-b);
 box.appendChild(sub(n+(idx.length===2?' (osa: začátek → konec)':'')));
 const rows=idx.map(i=>n3(VEH.fileToUser([M.j.pts[i*3],M.j.pts[i*3+1],M.j.pts[i*3+2]])));
 rows.forEach(r=>box.appendChild(r));
 if(idx.length===2){const a=idx.map(i=>[M.j.pts[i*3],M.j.pts[i*3+1],M.j.pts[i*3+2]]);const d=sub3(a[1],a[0]);
  box.appendChild(h('div',{class:'hint2'},'délka '+VEH.fmt(Math.hypot(...d),3)+' m · směr '+VEH.fmt3(VEH.fileToUser(d).map((v,k)=>v-VEH.fileToUser([0,0,0])[k]),3)));}
 const b=h('div',{class:'btns'});
 b.appendChild(btn('Použít',()=>{const P=rows.map(r=>VEH.userToFile(r.ins.map(i=>parseFloat(i.value)||0)));E().setSelPoints(M,n,P);U.rebuild();render();},'mini primary'));
 b.appendChild(btn('Rámovat',()=>VEH.cameraFitSelection(n),'mini'));
 box.appendChild(b);
 U._memRows=rows;U._memName=n;};
U.refreshNumbers=function(){U.memDetail();U.proxyDetail();};

// ---------------------------------------------------------------- properties + mass
U.props=function(){
 const el=document.getElementById('vprops');if(!el)return;el.innerHTML='';
 const L=A();if(!L)return;
 el.appendChild(sub('#Property# aktivního LODu'));
 const kv=h('div',{class:'kv',style:'grid-template-columns:1fr 1fr auto'});
 for(const [k,v] of L.j.props||[]){const ki=h('input',{type:'text'});ki.value=k;const vi=h('input',{type:'text'});vi.value=v;
  vi.onchange=()=>{E().setProp(L,k,vi.value);U.header();};ki.onchange=()=>{E().snapshot(L,'klíč');E().delProp(L,k);VEH.undo.pop();E().setProp(L,ki.value,vi.value);VEH.undo.pop();U.props();};
  kv.appendChild(ki);kv.appendChild(vi);kv.appendChild(btn('✕',()=>{E().delProp(L,k);U.props();},'mini danger'));}
 el.appendChild(kv);
 const b=h('div',{class:'btns'});
 b.appendChild(btn('Přidat vlastnost…',async()=>{const k=await dzPrompt('Klíč (např. class, autocenter, lodnoshadow, canocclude, map):','','Nová vlastnost');if(!k)return;
  const v=await dzPrompt('Hodnota pro '+k+':','','Nová vlastnost');if(v===null)return;E().setProp(L,k,v);U.props();},'mini'));
 if(L.cat==='geometry'){b.appendChild(btn('class=vehicle',()=>{E().setProp(L,'class','vehicle');U.props();},'mini'));b.appendChild(btn('autocenter=0',()=>{E().setProp(L,'autocenter','0');U.props();},'mini'));}
 if(L.cat==='visual'){b.appendChild(btn('lodnoshadow=1',()=>{E().setProp(L,'lodnoshadow','1');U.props();},'mini'));}
 el.appendChild(b);
 el.appendChild(sub('Hmotnost (#Mass#)'));
 if(L.j.mass&&L.j.mass.length){
  const tot=E().massTotal(L);const ti=numIn(tot,'1');
  const kv2=h('div',{class:'kv'});kv2.appendChild(h('label',{},'celkem kg'));kv2.appendChild(ti);el.appendChild(kv2);
  el.appendChild(btn('Nastavit celkem (škáluje vše)',()=>{E().setMassTotal(L,parseFloat(ti.value)||0);U.rebuild();},'mini'));
  const comps=L.selNames.filter(n=>/^component\d+$/i.test(n));
  if(comps.length){const list=h('div',{class:'vlist',style:'max-height:180px'});
   comps.forEach((n,i)=>{const mi=numIn(E().compMass(L,n),'1');mi.style.width='80px';mi.onchange=()=>{E().setCompMass(L,n,parseFloat(mi.value)||0);U.rebuild();};
    list.appendChild(h('div',{class:'vrow',onclick:()=>{VEH.sel.clear();VEH.sel.add(n);VEH.afterSelChange();}},h('span',{class:'sw',style:'background:rgb('+VEH.compColor(i).map(v=>Math.round(v*255)).join(',')+')'}),h('span',{class:'nm'},n),mi,h('span',{class:'ct'},'kg')));});
   el.appendChild(list);}
  const cm=[0,0,0];let ws=0;for(let i=0;i<L.npts;i++){const w=L.j.mass[i]||0;ws+=w;cm[0]+=w*L.basePos[i*3];cm[1]+=w*L.basePos[i*3+1];cm[2]+=w*L.basePos[i*3+2];}
  if(ws>0)el.appendChild(h('div',{class:'hint2'},'těžiště '+fmtU([cm[0]/ws,cm[1]/ws,cm[2]/ws])));}
 else{el.appendChild(h('div',{class:'hint2'},L.cat==='geometry'?'Geometry LOD bez hmotnosti - ve hře by neměl fyziku.':'LOD nemá #Mass# (to je v pořádku mimo Geometry).'));
  if(L.cat==='geometry'&&L.npts)el.appendChild(btn('Přidat hmotnost…',async()=>{const r=await dzPrompt('Celková hmotnost v kg:','1000','Hmotnost');if(!r)return;E().setMassTotal(L,parseFloat(r)||0);U.rebuild();},'mini'));}
 const ot=(L.j.otherTaggs||[]);if(ot.length)el.appendChild(h('div',{class:'hint2'},'Další TAGGy (zachovají se): '+ot.map(t=>t.name).join(', ')));};

// ---------------------------------------------------------------- materials
U.materials=function(){
 const el=document.getElementById('vmat');if(!el)return;el.innerHTML='';
 const L=A();if(!L)return;
 const groups=new Map();
 for(let f=0;f<L.nfaces;f++){const k=L.j.faceTex[f]+'|'+L.j.faceMat[f];let g=groups.get(k);if(!g){g={tex:L.j.textures[L.j.faceTex[f]]||'',mat:L.j.materials[L.j.faceMat[f]]||'',faces:[]};groups.set(k,g);}g.faces.push(f);}
 el.appendChild(sub('Skupiny textura · rvmat ('+groups.size+')'));
 const list=h('div',{class:'vlist'});
 for(const g of groups.values()){
  const te=g.tex?VEH.cache.tex.get(g.tex.toLowerCase()):null;const rv=g.mat?VEH.cache.rvmat.get(g.mat.toLowerCase()):null;
  list.appendChild(h('div',{class:'vrow',title:g.tex+'\n'+g.mat,onclick:()=>{VEH.picked.faces=new Set(g.faces);VEH.sel.clear();VEH.afterSelChange();U.matDetail(g);}},
   h('span',{class:'nm'},(g.tex?g.tex.split(/[\\/]/).pop():'(bez textury)')+' · '+(g.mat?g.mat.split(/[\\/]/).pop():'(bez rvmat)')),
   h('span',{class:'ct'},g.faces.length+'f'+(te&&te.err?' ✗tex':'')+(rv&&rv.err?' ✗rvmat':''))));}
 el.appendChild(list);
 el.appendChild(h('div',{id:'vmatDetail'}));
 const cfg=VEH.model.vehicle&&VEH.model.vehicle.cfg;
 if(cfg&&Array.isArray(cfg.hiddenSelections)&&cfg.hiddenSelections.length){
  el.appendChild(sub('hiddenSelections z config.cpp ('+cfg.hiddenSelections.length+')'));
  const l2=h('div',{class:'vlist',style:'max-height:160px'});
  cfg.hiddenSelections.forEach((n,i)=>{const t=(cfg.hiddenSelectionsTextures||[])[i]||'',m=(cfg.hiddenSelectionsMaterials||[])[i]||'';
   const has=!!VEH.selOf(L,n);
   l2.appendChild(h('div',{class:'vrow',title:t+'\n'+m,style:has?'':'opacity:.45',onclick:()=>{if(has){VEH.sel.clear();VEH.sel.add(n);VEH.afterSelChange();}}},
    h('span',{class:'ct',style:'width:16px'},String(i)),h('span',{class:'nm'},n),h('span',{class:'ct'},(t?t.split(/[\\/]/).pop():'-')+' · '+(m?m.split(/[\\/]/).pop():'-')+(has?'':' · není v LODu'))));});
  el.appendChild(l2);
  el.appendChild(h('div',{class:'hint2'},'Index = pořadí, které skript (UpdateLights) používá. Zapnuto přepínačem „hiddenSelections z configu" v Zobrazení; „Světla" zkusí *_e.rvmat.'));}
 const secs=VEH.model.modelcfg&&VEH.model.modelcfg.sections;
 if(secs&&secs.length){const missing=secs.filter(s=>!VEH.selOf(L,s));
  el.appendChild(h('div',{class:'hint2'},'sections[] v model.cfg: '+secs.length+(missing.length?' · v tomto LODu chybí: '+missing.slice(0,8).join(', ')+(missing.length>8?'…':''):' · všechny jsou v LODu')));}};
U.matDetail=async function(g){
 const box=document.getElementById('vmatDetail');if(!box)return;box.innerHTML='';
 box.appendChild(sub('Skupina'));
 const info=h('pre',{});box.appendChild(info);
 let txt='textura: '+(g.tex||'-')+'\nrvmat:   '+(g.mat||'-')+'\nfacet:   '+g.faces.length+'\n';
 const te=g.tex?VEH.texGet(g.tex):null;if(te)txt+='textura '+(te.ok?te.w+'x'+te.h:(te.err?'NENALEZENA':'načítám…'))+'\n';
 if(g.mat){const rv=VEH.rvmatGet(g.mat);if(rv.data){const d=rv.data;txt+='\nPixelShader '+d.PixelShaderID+' / '+d.VertexShaderID+'\nambient '+JSON.stringify(d.ambient)+'\ndiffuse '+JSON.stringify(d.diffuse)+'\nforcedDiffuse '+JSON.stringify(d.forcedDiffuse)+'\nemmisive '+JSON.stringify(d.emmisive)+'\nspecular '+JSON.stringify(d.specular)+' power '+d.specularPower+(d.renderFlags?'\nrenderFlags '+JSON.stringify(d.renderFlags):'')+'\n';
   for(const s of d.stages)txt+='Stage'+s.i+' '+s.kind.padEnd(7)+' '+s.texture+'\n';}
  else txt+=rv.err?('rvmat: '+rv.err):'rvmat: načítám…';}
 info.textContent=txt;
 const b=h('div',{class:'btns'});
 if(g.mat)b.appendChild(btn('Text rvmatu',async()=>{try{const r=await fetch('/api/file?path='+encodeURIComponent(g.mat));info.textContent=await r.text();}catch(e){alert(e.message);}},'mini'));
 if(g.tex&&!g.tex.startsWith('#'))b.appendChild(btn('Otevřít texturu',()=>window.open(VEH.api.texUrl(g.tex),'_blank'),'mini'));
 b.appendChild(btn('Změnit rvmat facet…',async()=>{const L=A();const r=await dzPrompt('Cesta k rvmat pro '+g.faces.length+' facet:',g.mat,'rvmat');if(r===null)return;
  E().snapshot(L,'rvmat');let mi=L.j.materials.indexOf(r);if(mi<0){L.j.materials.push(r);mi=L.j.materials.length-1;}for(const f of g.faces)L.j.faceMat[f]=mi;E().touch(L);U.rebuild();render();},'mini'));
 b.appendChild(btn('Změnit texturu facet…',async()=>{const L=A();const r=await dzPrompt('Cesta k textuře pro '+g.faces.length+' facet:',g.tex,'textura');if(r===null)return;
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
 if(!An.ready||!An.sources.length){el.appendChild(h('div',{class:'hint2'},VEH.model&&VEH.model.modelcfg?'model.cfg nemá pro tento model animace.':'model.cfg nenalezen vedle modelu (hledá se i v nadřazených složkách).'));return;}
 const b=h('div',{class:'btns'});
 b.appendChild(btn('Otevřít dveře',()=>An.doors(true),'mini'));b.appendChild(btn('Zavřít dveře',()=>An.doors(false),'mini'));
 b.appendChild(btn('Točit koly',()=>An.wheels(true),'mini'));b.appendChild(btn('Stop',()=>{An.wheels(false);An.stopAll();},'mini'));
 b.appendChild(btn('Reset',()=>An.reset(),'mini'));
 el.appendChild(b);
 const box=h('div',{id:'vanimList'});
 for(const s of An.sources){
  const row=h('div',{class:'anim','data-src':s.key});
  const val=numIn(An.values[s.key],'0.01');val.className='val';
  const rng=h('input',{type:'range',min:String(s.min),max:String(s.max),step:String((s.max-s.min)/200)});rng.value=An.values[s.key];
  rng.oninput=()=>{An.set(s.key,parseFloat(rng.value),true);val.value=(+rng.value).toFixed(3);render();};
  val.onchange=()=>{An.set(s.key,parseFloat(val.value)||0);};
  const play=btn(An.playing[s.key]?'■':'▶',()=>{if(An.playing[s.key]){An.play(s.key,0);play.textContent='▶';}else{An.play(s.key,(s.max-s.min)*(s.loop?0.6:0.5));play.textContent='■';}},'mini');
  play.style.padding='2px 5px';
  row.appendChild(h('span',{class:'nm',title:s.anims.join(', ')+'\n'+s.kind},s.name+(s.loop?' ↻':'')));row.appendChild(val);row.appendChild(play);row.appendChild(rng);
  box.appendChild(row);}
 el.appendChild(box);
 const tree=[];const bm=An.boneMap;
 const walk=(k,d)=>{const bn=bm[k];tree.push(' '.repeat(d*2)+bn.name+(bn.anims.length?'  ['+bn.anims.map(a=>a.name+':'+a.type).join(', ')+']':'')+(bn.implicit?'  (není v kostře!)':''));for(const c of bn.children)walk(c,d+1);};
 for(const k of An.order)if(!bm[k].parent||!bm[bm[k].parent])walk(k,0);
 el.appendChild(sub('Kostra '+(VEH.model.modelcfg.skeletonName||'')+' ('+An.order.length+' kostí)'));
 el.appendChild(h('pre',{},tree.join('\n')));};
U.syncAnim=function(key){const An=VEH.anim;
 for(const row of document.querySelectorAll('#vanimList .anim')){const k=row.dataset.src;if(key&&k!==key)continue;const v=An.values[k];
  const r=row.querySelector('input[type=range]'),n=row.querySelector('input[type=number]');if(r&&document.activeElement!==r)r.value=v;if(n&&document.activeElement!==n)n.value=(+v).toFixed(3);}};

// ---------------------------------------------------------------- Claude section
U.claude=function(){
 const el=document.getElementById('vclaudeSec');if(!el||el.dataset.built)return;el.dataset.built='1';
 el.appendChild(h('div',{class:'hint2'},'Claude ovládá editor přes server: kamera, LODy, výběry, animace, úpravy i screenshoty. Vše, co udělá, se zapisuje sem.'));
 el.appendChild(h('pre',{id:'vlog',style:'max-height:220px'},VEH.logLines.join('\n')));
 const b=h('div',{class:'btns'});
 b.appendChild(btn('Vymazat značky',()=>{VEH.marks=[];render();},'mini'));
 b.appendChild(btn('Vymazat log',()=>{VEH.logLines=[];VEH.log('');},'mini'));
 el.appendChild(b);};

// ---------------------------------------------------------------- rebuild all
U.rebuild=function(){U.init();U.header();U.lods();U.selections();U.proxies();U.memory();U.props();U.materials();U.anim();U.claude();try{placeTabs();}catch(_e){}};

// ---------------------------------------------------------------- file browser
U.browse=function(startDir,opts){
 opts=opts||{};
 return new Promise(resolve=>{
  let ov=document.getElementById('vbrowse');
  if(ov)ov.remove();
  ov=h('div',{id:'vbrowse',class:'on'});
  const box=h('div',{id:'vbrowseBox'});
  box.appendChild(h('div',{class:'ttl'},opts.title||'Otevřít model (.p3d)'));
  const inp=h('input',{type:'text',placeholder:'cesta ke složce nebo souboru… (P:\\, C:\\repos\\…)'});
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
   if(dir&&/\.p3d$/i.test(dir)){done(dir);return;}
   let j;try{j=await VEH.api.browse(dir);}catch(e){list.appendChild(h('div',{class:'it'},'✗ '+e.message));return;}
   cur=j.dir;if(!opts.saveAs)inp.value=cur?cur+'\\':'';
   if(j.parent!==null&&j.parent!==undefined)list.appendChild(h('div',{class:'it',onclick:()=>go(j.parent)},'⬑ ..'));
   for(const d of j.dirs)list.appendChild(h('div',{class:'it',onclick:()=>go(d.path)},'📁 '+d.name));
   for(const f of j.files){const it=h('div',{class:'it',onclick:()=>{for(const x of list.children)x.classList.remove('on');it.classList.add('on');if(opts.saveAs)inp.value=f.path;else inp.value=f.path;},ondblclick:()=>done(f.path)},'▪ '+f.name,h('span',{class:'sz'},(f.size/1024).toFixed(0)+' kB'));list.appendChild(it);}
   if(!j.dirs.length&&!j.files.length)list.appendChild(h('div',{class:'it',style:'color:var(--mut)'},'(prázdno)'));}
  if(opts.saveAs&&opts.name)inp.value=(startDir||'')+'\\'+opts.name;
  go(startDir||'');
  setTimeout(()=>inp.focus(),50);});};
U.openDialog=async function(){const p=await U.browse(VEH.dir||'',{title:'Otevřít model (.p3d, MLOD)'});if(!p)return;
 if(VEH.dirty&&!await dzConfirm('Neuložené změny zahodit?','Otevřít'))return;VEH.open(p);};
U.saveAs=async function(){if(!VEH.model)return;const p=await U.browse(VEH.dir,{title:'Uložit jako…',okLabel:'Uložit',saveAs:true,name:VEH.name});if(!p)return;
 let path=p;if(!/\.p3d$/i.test(path))path+='.p3d';
 E().save(path);};
U.shot=async function(){const url=VEH.screenshot();try{const r=await VEH.api.shot(url,VEH.name.replace(/\.p3d$/i,'')+'_'+Date.now());VEH.toast('Screenshot: '+r.path);}catch(e){alert(e.message);}};

// boot the panel (hidden until vehicle mode)
U.init();
})();
