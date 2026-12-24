// ============================================================================
// P3DITOR vehicle mode - the E3M pane: checker, looks (states), sockets,
// motions and what the parts mean.
//
// VEH.model.e3m is the META document of the file. The page edits only what a
// person writes there (states, socket rules, tags, uses); meshes, points and
// placements are taken from the LODs again whenever the server saves.
// ============================================================================
(function(){
const X=VEH.e3m={report:null,lost:[],left:[],look:{}};
const U=VEH.ui,{h,btn,cols,col,empty,setCount}=U;
const TAGS=['glass','metal','wood','cloth','rubber','paint','light','food','noise','sharp','openable','breakable','transparent'];
const USES=['sit','lie','cover','vault','climb','enter','open','eat','drink','light','heat','store','break'];

const doc=()=>VEH.model&&VEH.model.e3m;
function changed(){VEH.dirty=true;X.report=null;VEH.status();U.e3m();render();}
function visual(){return VEH.lods.filter(L=>L.cat==='visual');}
function partNames(){const s=new Set();for(const L of visual())for(const n of L.selNames)if(!/^proxy:/i.test(n))s.add(n);return [...s];}
const words=(t)=>String(t||'').split(/[,;]/).map(x=>x.trim()).filter(Boolean);

// ---------------------------------------------------------------- looks
// Faces of the group's parts that the chosen look does not list are hidden.
X.apply=function(){
 const d=doc();
 for(const L of VEH.lods){let hid=null;
  if(d&&L.cat==='visual')for(const g of d.states||[]){
   const look=X.look[g.name];if(!look||!g.looks[look])continue;
   const on=new Set([...g.looks[look],...(g.always||[])].map(n=>n.toLowerCase()));
   const shown=new Set(),off=[];
   for(const n of new Set(Object.values(g.looks).flat())){const s=VEH.selOf(L,n);if(!s)continue;
    if(on.has(n.toLowerCase()))for(const f of s.f)shown.add(f);else off.push(s.f);}
   for(const n of g.always||[]){const s=VEH.selOf(L,n);if(s)for(const f of s.f)shown.add(f);}
   for(const fs of off)for(const f of fs)if(!shown.has(f)){if(!hid)hid=new Set();hid.add(f);}}
  if(hid||L.stateHidden){L.stateHidden=hid;L.dirtyGeom=true;}}
};
X.show=function(group,look){
 const g=(doc().states||[]).find(x=>x.name===group);if(!g)throw new Error('skupina '+group+' není');
 if(look&&!g.looks[look])throw new Error('stav '+look+' ve skupině není: '+Object.keys(g.looks).join(', '));
 if(look)X.look[group]=look;else delete X.look[group];
 X.apply();U.e3m();render();return X.look;};

// ---------------------------------------------------------------- checker
X.check=async function(){
 const r=await VEH.api.json('/api/e3m/check',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({lods:VEH.lods.map(L=>L.j),e3m:doc()||null,source:VEH.path})});
 X.report=r.report;X.lost=r.lost||[];X.left=[];U.e3m();return r.report;};
X.saved=function(r){X.report=r.report||null;X.lost=r.lost||[];X.left=r.left||[];
 if(r.draft)VEH.toast('Model má chyby, uložil se jako koncept',5000);
 if(X.left.length)VEH.toast('P3D neumí uložit: '+X.left.map(k=>LEFT[k]).join(', '),7000);};
const LEFT={states:'stavy',motions:'pohyby (patří do model.cfg)',uses:'použití',parts:'význam částí',heat:'teplo'};
X.convert=function(){return VEH.edit.save(VEH.path.replace(/\.p3d$/i,'')+'.e3m');};

function reportCol(){
 const box=h('div',{});
 const bar=h('div',{class:'btns'},btn('Zkontrolovat',()=>X.check().catch(e=>VEH.toast(e.message,5000)),'mini'));
 if(doc())bar.appendChild(btn('Uložit jako P3D',()=>VEH.edit.save(VEH.path.replace(/\.e3m$/i,'')+'.p3d'),'mini'));
 else bar.appendChild(btn('Převést na E3M',()=>X.convert(),'mini'));
 box.appendChild(bar);
 if(!X.report){box.appendChild(empty(doc()?'Změny ještě nejsou zkontrolované.':'Kontrola projde model, jako by byl E3M.'));return box;}
 const bad=X.report.filter(r=>r.level==='error').length;
 box.appendChild(h('p',{class:'note'},X.report.length?('Chyby: '+bad+', upozornění: '+(X.report.length-bad)+(bad?'. Uloží se jako koncept, který hra nenačte.':'.')):'V pořádku, nic k opravě.'));
 const list=h('div',{class:'vlist tall'});
 for(const r of X.report)list.appendChild(h('div',{class:'vrow',title:r.code,onclick:()=>goTo(r)},
  h('span',{class:'sw',style:'background:'+(r.level==='error'?'#e06060':'#f0c060')}),h('span',{class:'nm',style:'white-space:normal'},r.where+': '+r.text)));
 for(const n of X.lost)list.appendChild(h('div',{class:'vrow'},h('span',{class:'nm'},'nepřevedený pohyb: '+n)));
 if(list.children.length)box.appendChild(list);
 return box;}
// a finding about a mesh/part opens it
function goTo(r){
 const d=doc(),[a,b]=r.where.split('/');if(!d)return;
 const i=(d.meshes||[]).findIndex(m=>m.name===a||m.name===b);if(i<0)return;
 const L=VEH.lods.find(l=>Math.abs(l.res-d.meshes[i].p3d.res)<=l.res*1e-6);if(!L)return;
 VEH.setActiveLod(L.idx);if(b&&VEH.selOf(L,b)){VEH.sel.add(b);VEH.afterSelChange();VEH.cameraFitSelection(b);}}

// ---------------------------------------------------------------- states
function statesCol(d){
 const box=h('div',{});
 for(const g of d.states||[]){
  const head=h('div',{class:'vrow'},h('span',{class:'nm'},g.name),
   h('label',{class:'chk',title:'každá viditelná plocha musí patřit některému stavu'},
    h('input',Object.assign({type:'checkbox',onchange:(e)=>{g.exhaustive=e.target.checked;changed();}},g.exhaustive?{checked:'checked'}:{})),'úplná'),
   btn('Smazat',async()=>{if(!await dzConfirm('Smazat skupinu stavů '+g.name+'?','Smazat'))return;
    d.states=d.states.filter(x=>x!==g);delete X.look[g.name];X.apply();changed();},'mini'));
  box.appendChild(head);
  const row=h('div',{class:'btns'},btn('vše',()=>X.show(g.name,null),'mini'+(X.look[g.name]?'':' primary')));
  for(const n of Object.keys(g.looks))row.appendChild(btn(n+(g.default===n?' •':''),()=>X.show(g.name,n),'mini'+(X.look[g.name]===n?' primary':'')));
  row.appendChild(btn('+',async()=>{const n=await dzPrompt('Název stavu:','','Nový stav');if(!n)return;
   g.looks[n]=[...VEH.sel].filter(s=>!/^proxy:/i.test(s));if(!g.default)g.default=n;X.look[g.name]=n;X.apply();changed();},'mini'));
  box.appendChild(row);
  const cur=X.look[g.name];
  if(cur){const i=h('input',{type:'text',title:'části viditelné v tomto stavu'});i.value=g.looks[cur].join(', ');
   i.onchange=()=>{g.looks[cur]=words(i.value);X.apply();changed();};box.appendChild(i);
   box.appendChild(h('div',{class:'btns'},
    btn('Vzít vybrané části',()=>{g.looks[cur]=[...VEH.sel].filter(s=>!/^proxy:/i.test(s));X.apply();changed();},'mini'),
    btn('Výchozí',()=>{g.default=cur;changed();},'mini'),
    btn('Smazat stav',()=>{delete g.looks[cur];if(g.default===cur)g.default=Object.keys(g.looks)[0]||null;delete X.look[g.name];X.apply();changed();},'mini')));}
  const al=h('input',{type:'text',placeholder:'vždy viditelné části'});al.value=(g.always||[]).join(', ');
  al.onchange=()=>{const w=words(al.value);if(w.length)g.always=w;else delete g.always;X.apply();changed();};box.appendChild(al);}
 if(!(d.states||[]).length)box.appendChild(empty('Model má jen jednu podobu.'));
 box.appendChild(h('div',{class:'btns'},btn('Nová skupina',async()=>{const n=await dzPrompt('Název skupiny, například growth nebo damage:','','Stavy');if(!n)return;
  (d.states=d.states||[]).push({name:n,default:null,exhaustive:true,looks:{}});changed();},'mini')));
 return box;}

// ---------------------------------------------------------------- sockets
function socketsCol(d){
 const box=h('div',{class:'vlist tall'});
 for(const s of d.sockets||[]){
  const open=X.openSocket===s.name;
  box.appendChild(h('div',{class:'vrow'+(open?' on':''),onclick:()=>{X.openSocket=open?null:s.name;U.e3m();}},
   h('span',{class:'nm'},s.name),h('span',{class:'ct'},(s.accepts||[]).join(', ')+(s.capacity?' ×'+s.capacity:''))));
  if(!open)continue;
  const kv=h('div',{class:'kv'});
  const field=(label,val,set)=>{const i=h('input',{type:'text'});i.value=val;i.onchange=()=>{set(i.value.trim());changed();};kv.appendChild(h('label',{},label));kv.appendChild(i);};
  const list=(k)=>(v)=>{const w=words(v);if(w.length)s[k]=w;else delete s[k];};
  field('jméno',s.name,v=>{if(v){s.name=v;X.openSocket=v;}});
  field('přijme',(s.accepts||[]).join(', '),list('accepts'));
  field('kusů',s.capacity||'',v=>{const n=parseInt(v,10);if(n>0)s.capacity=n;else delete s.capacity;});
  field('až když stojí',(s.requires||[]).join(', '),list('requires'));
  box.appendChild(kv);box.appendChild(h('p',{class:'note'},s.model));}
 return (d.sockets||[]).length?box:empty('Model nemá sloty. Přidáš je v záložce Proxy.');}

// ---------------------------------------------------------------- meaning
function meaningCol(d){
 const box=h('div',{}),name=[...VEH.sel].find(n=>!/^proxy:/i.test(n));
 if(name){const p=(d.parts||{})[name]||{};
  box.appendChild(h('div',{class:'sub'},name));
  const set=(k,v)=>{d.parts=d.parts||{};const q=d.parts[name]=d.parts[name]||{};
   if(v&&v.length)q[k]=v;else delete q[k];if(!Object.keys(q).length)delete d.parts[name];changed();};
  const row=h('div',{class:'btns'});
  for(const t of TAGS){const on=(p.tags||[]).includes(t);
   row.appendChild(btn(t,()=>set('tags',on?p.tags.filter(x=>x!==t):[...(p.tags||[]),t]),'mini'+(on?' primary':'')));}
  box.appendChild(row);
  const i=h('input',{type:'text',placeholder:'k čemu část je, jednou větou'});i.value=p.about||'';i.onchange=()=>set('about',i.value.trim());box.appendChild(i);
  const use=h('div',{class:'btns'});
  for(const t of USES)use.appendChild(btn(t,()=>{const at=d.uses.findIndex(u=>u.type===t&&u.part===name);
   if(at>=0)d.uses.splice(at,1);else d.uses.push({type:t,part:name});changed();},'mini'+(d.uses.some(u=>u.type===t&&u.part===name)?' primary':'')));
  box.appendChild(h('div',{class:'sub'},'dá se použít na'));box.appendChild(use);}
 else box.appendChild(empty('Vyber část modelu, tady jí dáš význam.'));
 const n=Object.keys(d.parts||{});
 if(n.length)box.appendChild(h('p',{class:'note'},'Popsané části: '+n.join(', ')));
 return box;}

// ---------------------------------------------------------------- heat
// what gives heat (watts from a part) and what the model is made of for it, from outside in
const LAYERS={'dřevo':[600,1600,.15,.9,0],'ocel':[7850,490,45,.8,0],'cihla':[1800,840,.7,.92,0],'látka':[250,1300,.05,.85,0],'minerální vata':[60,1000,.04,.9,0],'sklo':[2500,840,1,.9,.35]};
function heatCol(d){
 const box=h('div',{class:'vlist tall'}),H=d.heat||{},keep=()=>{const q={};if((H.sources||[]).length)q.sources=H.sources;if((H.layers||[]).length)q.layers=H.layers;
  if(Object.keys(q).length)d.heat=q;else delete d.heat;changed();};
 const kv=(o,rows)=>{const k=h('div',{class:'kv'});
  for(const [label,key,usual,text] of rows){const i=h('input',{type:'text'});i.value=text?text.get(o):(o[key]??'');i.placeholder=usual;
   i.onchange=()=>{const v=i.value.trim().replace(',','.');if(text)text.set(o,v);else if(v===''||!isFinite(+v))delete o[key];else o[key]=+v;keep();};
   k.appendChild(h('label',{},label));k.appendChild(i);}
  return k;};
 const dir={get:o=>(o.dir||[]).join(' '),set:(o,v)=>{const n=v.split(/[ ;]+/).map(Number);if(n.length===3&&n.every(isFinite))o.dir=n;else delete o.dir;}};
 const when={get:o=>Object.entries(o.when||{}).map(([g,l])=>g+': '+l.join(', ')).join('; '),set:(o,v)=>{const [g,l]=v.split(':');if(l)o.when={[g.trim()]:words(l)};else delete o.when;}};
 for(const s of H.sources||[]){
  box.appendChild(h('div',{class:'vrow'},h('span',{class:'nm'},s.name||s.part||s.point),h('span',{class:'ct'},(s.power||0)+' W'),
   btn('Smazat',()=>{H.sources=H.sources.filter(x=>x!==s);keep();},'mini')));
  box.appendChild(kv(s,[['výkon (W)','power','1000'],['sálá (0–1)','radiant','0.3'],['hřeje model (0–1)','inside','0.3'],['kužel (°)','cone','360'],['směr x y z','dir','0 0 1',dir],['hoří ve stavu','when','vždy',when]]));}
 const name=[...VEH.sel].find(n=>!/^proxy:/i.test(n));
 if(name&&!(H.sources||[]).some(s=>s.part===name))box.appendChild(h('div',{class:'btns'},btn('„'+name+'“ vydává teplo',()=>{(H.sources=H.sources||[]).push({name,part:name,power:1000});keep();},'mini')));
 else if(!name&&!(H.sources||[]).length)box.appendChild(empty('Vyber část, která hřeje.'));
 box.appendChild(h('div',{class:'sub'},'vrstvy zvenku dovnitř'));
 for(const l of H.layers||[]){
  box.appendChild(h('div',{class:'vrow'},h('span',{class:'nm'},l.name),h('span',{class:'ct'},((l.thickness||0)*1000)+' mm'),
   btn('Smazat',()=>{H.layers=H.layers.filter(x=>x!==l);keep();},'mini')));
  box.appendChild(kv(l,[['tloušťka (m)','thickness','0.02'],['hustota','density','600'],['tepelná kapacita','capacity','1500'],['vodivost','conducts','0.15'],['pohltí (0–1)','absorbs','0.9'],['propustí na cm','passes','0']]));}
 const add=h('div',{class:'btns'});
 for(const [n,v] of Object.entries(LAYERS))add.appendChild(btn(n,()=>{(H.layers=H.layers||[]).push({name:n,thickness:.02,density:v[0],capacity:v[1],conducts:v[2],absorbs:v[3],passes:v[4]});keep();},'mini'));
 box.appendChild(add);
 return box;}

function motionsCol(d){
 const list=h('div',{class:'vlist tall'});
 for(const m of d.motions||[]){const v=m.degrees?m.degrees.map(x=>VEH.fmt(x,1)+'°').join(' → '):m.metres?m.metres.map(x=>VEH.fmt(x,3)+' m').join(' → '):'skrytí';
  list.appendChild(h('div',{class:'vrow',onclick:()=>U.tab('anim')},h('span',{class:'nm'},m.name),h('span',{class:'ct'},m.bone+' · '+v)));}
 return (d.motions||[]).length?list:empty('Model nemá pohyblivé části.');}

U.e3m=function(){
 const el=document.getElementById('ve3m');if(!el)return;el.innerHTML='';
 const d=doc();
 setCount('e3m',X.report&&X.report.length?X.report.length:null);
 if(!VEH.model){el.appendChild(empty('Není načtený model.'));return;}
 if(!d){el.appendChild(cols(col('Kontrola a převod',reportCol())));return;}
 el.appendChild(cols(col('Kontrola',reportCol()),col('Stavy',statesCol(d)),col('Sloty',socketsCol(d)),col('Význam vybrané části',meaningCol(d)),col('Teplo',heatCol(d)),col('Pohyby',motionsCol(d))));};

// ---------------------------------------------------------------- hooks
const load=VEH.loadJson;
VEH.loadJson=function(j){
 const same=VEH.path===j.path;X.report=null;X.lost=[];X.left=[];X.openSocket=null;if(!same)X.look={};
 const r=load(j);X.apply();return r;};
const after=VEH.afterSelChange;
if(after)VEH.afterSelChange=function(){const r=after.apply(this,arguments);if(doc()&&U.isTab('e3m'))U.e3m();return r;};

const O=VEH.bridge&&VEH.bridge.ops;
if(O){
 O['e3m.check']=()=>X.check();
 O['e3m.convert']=()=>X.convert();
 O['e3m.meta']=()=>doc()||null;
 O['e3m.look']=(a)=>X.show(a.group,a.look||null);}
})();
