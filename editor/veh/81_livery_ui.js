// ============================================================================
// P3DITOR vehicle mode - the Polep tab (livery editor UI, see 80_livery.js).
//
// Four columns: the project, the tool with its brush and colour, the layer
// stack (top of the list = top of the stack) and the active layer's
// properties. Text layers pick any installed font by family, then by face,
// or by weight and width when the font is variable; the list shows each name
// in its own face. Fields take effect as you type or scrub; one undo step
// per change, not per keystroke.
// ============================================================================
(function(){
const U=VEH.ui,LV=VEH.liv;if(!U||!LV)return;
const {h,btn,lbl,seg,numIn,rng,cols,col,empty}=U;
const ico=U.icon;
const WIDTH_PCT={1:50,2:62.5,3:75,4:87.5,5:100,6:112.5,7:125,8:150,9:200};
const STRETCH_NAMES=[[62.5,'extra úzké'],[75,'úzké'],[87.5,'polo úzké'],[100,'normální'],[112.5,'polo široké'],[125,'široké']];

function ibtn(icon,title,fn,cls){return h('button',{class:'ib2'+(cls?' '+cls:''),title,onclick:fn},ico(icon));}
function slider(min,max,step,val,fmt,oninput,onchange){
 const v=h('span',{class:'val'},fmt(val));
 const r=rng(min,max,step,val,x=>{v.textContent=fmt(x);oninput(x);});
 if(onchange)r.onchange=()=>onchange(parseFloat(r.value));
 return h('div',{class:'slider'},r,v);}
function field(label,el){return h('div',{class:'lvf'},h('label',{},label),el);}
function colorIn(val,onchange){const i=h('input',{type:'color',class:'lvcol'});i.value=val||'#ffffff';
 i.oninput=()=>onchange(i.value,true);i.onchange=()=>onchange(i.value,false);return i;}
function palette(onpick){
 const p=LV.proj&&LV.proj.palette||[];const box=h('div',{class:'lvpal'});
 for(const c of p)box.appendChild(h('button',{class:'sw',title:c+' (pravým tlačítkem odebrat)',style:'background:'+c,
  onclick:()=>onpick(c),oncontextmenu:(e)=>{e.preventDefault();LV.proj.palette=p.filter(x=>x!==c);LV.markDirty();U.liv();}}));
 box.appendChild(h('button',{class:'sw add',title:'přidat barvu štětce do palety',onclick:()=>{
  if(!LV.proj.palette)LV.proj.palette=[];if(!LV.proj.palette.includes(LV.brush.color))LV.proj.palette.push(LV.brush.color);LV.markDirty();U.liv();}},'+'));
 return box;}

// ---------------------------------------------------------------- project
function projectCol(){
 const c=col("Polep",h("div",{id:"vlivHead",class:"lvhead"},LV.headText?LV.headText():""));
 LV.uiHead();
 if(!LV.proj){
  const list=h('div',{class:'vlist'});c.appendChild(list);
  list.appendChild(empty('hledám polepy u modelu…'));
  if(VEH.dir){VEH.api.json('/api/livery/list?dir='+encodeURIComponent(VEH.dir)).then(j=>{list.innerHTML='';
   if(!j.projects.length)list.appendChild(empty('U tohoto modelu zatím žádný polep není.'));
   for(const p of j.projects)list.appendChild(h('div',{class:'vrow',title:p.path,onclick:()=>LV.open(p.path).catch(e=>VEH.toast(e.message))},
    ico('liv'),h('span',{class:'nm'},p.name),h('span',{class:'ct'},new Date(p.mtime*1000).toLocaleDateString())));}).catch(e=>{list.innerHTML='';list.appendChild(empty(e.message));});}
  c.appendChild(h('div',{class:'btns'},btn('Nový polep…',()=>LV.create(),'primary')));
  c.appendChild(h('p',{class:'note'},'Polep je sada vrstev nad jednou texturou modelu (karoserie). Maluje se, maže a píše přímo na model, přes švy a díly, jako by to byla jedna plocha.'));
  return c;}
 c.appendChild(h('div',{class:'btns'},
  btn('Uložit',()=>LV.save().catch(e=>VEH.toast(e.message)),'primary'),
  LV.proj.bake&&LV.proj.bake.length?btn('Zapéct do textury',()=>LV.bake().catch(e=>VEH.toast(e.message))):null,
  btn('Zavřít',async()=>{if(LV.dirty&&!await dzConfirm('Polep má neuložené změny. Zavřít bez uložení?','Zavřít polep'))return;LV.close();})));
 c.appendChild(lbl('Na modelu'));
 c.appendChild(seg([['live','živě','vrstvy nad podkladem, tak jak je kreslíš'],['baked','zapečené','textura z posledního zapečení, s rzí a špínou'],['off','bez polepu','podklad bez vrstev']],
  LV.show==='live'&&!LV.ready?'live':LV.show,v=>{LV.show=v;render();}));
 const base=h('input',{type:'text',value:LV.proj.target.base||''});
 base.onchange=()=>{LV.proj.target.base=base.value.trim();LV.markDirty();render();};
 c.appendChild(field('podklad',base));
 c.appendChild(h('p',{class:'note'},'Ctrl+S uloží polep, Ctrl+Z a Ctrl+Y vrací a opakuje. Klávesy B (štětec), R (guma), V, T a I přepínají nástroje, Esc vrátí myš kameře. WSAD, Q a E létají kamerou v každém nástroji.'));
 return c;}
LV.create=async function(){
 const name=await dzPrompt('Jméno nového polepu:','polep','Nový polep');if(!name)return;
 const M=VEH.lods.find(L=>L.cat==='visual'&&L.npts);if(!M){VEH.toast('Model nemá vizuální LOD');return;}
 // the target: the sheet most faces of the model use
 const cnt=new Map();for(let f=0;f<M.nfaces;f++){const t=M.j.textures[M.j.faceTex[f]]||'';if(t&&!t.startsWith('#'))cnt.set(t,(cnt.get(t)||0)+1);}
 const top=[...cnt].sort((a,b)=>b[1]-a[1])[0];if(!top){VEH.toast('Model nemá textury');return;}
 const bn=top[0].split(/[\\/]/).pop().replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
 const slug=name.normalize('NFD').replace(/[̀-ͯ]/g,'').replace(/[^a-z0-9]+/gi,'_').toLowerCase()||'polep';
 const path=VEH.dir+'\\livery\\'+slug+'.livery.json';
 const proj={version:1,name,target:{match:bn+'$',base:top[0]},dir:slug,palette:['#ffffff','#000000'],
  layers:[{id:'malba1',type:'paint',name:'Malba 1',visible:true,opacity:1}]};
 await VEH.api.json('/api/livery/save',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path,project:proj,images:{}})});
 await LV.open(path);};

// ---------------------------------------------------------------- tool
function toolCol(){
 const c=col('Nástroj');
 const tools=[['off','frame','Kamera'],['brush','brush','Štětec'],['erase','erase','Guma'],['move','move','Posun'],['text','text','Text'],['image','image','Obrázek']];
 const box=h('div',{class:'seg lvtools'});
 for(const [id,icon,label] of tools){const b=h('button',{class:LV.tool===id?'on':'',title:label,onclick:()=>LV.setTool(id)},ico(icon),h('span',{},label));box.appendChild(b);}
 c.appendChild(box);
 const B=LV.brush;
 c.appendChild(lbl('Štětec'));
 // size on a log scale: 2 mm .. 1 m reads evenly
 const toS=v=>Math.exp(v),fromS=s=>Math.log(s);
 c.appendChild(field('velikost',slider(Math.log(0.002),Math.log(1),0.01,fromS(B.size),v=>(toS(v)*200).toFixed(toS(v)<0.05?1:0)+' cm',v=>{B.size=toS(v);render();})));
 c.appendChild(field('tvrdost',slider(0,1,0.01,B.hard,v=>Math.round(v*100)+' %',v=>{B.hard=v;})));
 c.appendChild(field('krytí',slider(0.02,1,0.01,B.opacity,v=>Math.round(v*100)+' %',v=>{B.opacity=v;})));
 const mir=h('input',{type:'checkbox'});mir.checked=!!B.mirror;mir.onchange=()=>{B.mirror=mir.checked;};
 c.appendChild(h('label',{class:'ck'},mir,h('span',{class:'bx'},ico('check')),h('span',{class:'tx'},'Zrcadlit na druhý bok')));
 c.appendChild(lbl('Barva'));
 c.appendChild(h('div',{class:'lvcolrow'},colorIn(B.color,(v)=>{B.color=v;}),palette(col=>{B.color=col;U.liv();})));
 c.appendChild(h('p',{class:'note'},'Průměr štětce je na modelu v centimetrech. Shift a kolečko ho mění, stejně jako [ a ]. Guma maže z malby i z textu, štětec s Altem maže taky, na textu štětec vrací smazané.'));
 return c;}

// ---------------------------------------------------------------- layers
function layersCol(){
 const c=col('Vrstvy');
 if(!LV.proj){c.appendChild(empty('Otevři nebo založ polep.'));return c;}
 const list=h('div',{class:'vlist tall lvlayers'});
 const L=LV.proj.layers;
 for(let i=L.length-1;i>=0;i--){const Ly=L[i];
  const glyph=Ly.type==='paint'?'brush':(Ly.type==='text'?'text':'image');
  const eye=U.eyeBtn(Ly.visible,(e)=>{e.stopPropagation();LV.set(Ly,{visible:!Ly.visible});U.liv();});
  const row=h('div',{class:'vrow'+(Ly.id===LV.active?' on':''),onclick:()=>{LV.active=Ly.id;U.liv();render();},
   ondblclick:async()=>{const n=await dzPrompt('Jméno vrstvy:',Ly.name,'Přejmenovat');if(n){LV.set(Ly,{name:n});U.liv();}}},
   eye,h('span',{class:'lvg'},ico(glyph)),h('span',{class:'nm'},Ly.type==='text'?(Ly.name==='Text'?(Ly.text||'').split('\n')[0]:Ly.name):Ly.name),
   h('span',{class:'ct'},Math.round((Ly.opacity??1)*100)+' %'));
  list.appendChild(row);}
 c.appendChild(list);
 const A=LV.activeLayer();
 c.appendChild(h('div',{class:'btns'},
  btn('+ Malba',()=>LV.add('paint')),
  btn('+ Text',()=>{LV.setTool('text');VEH.toast('Klikni na model, kam text patří');}),
  btn('+ Obrázek',()=>{LV.setTool('image');VEH.toast('Klikni na model, kam obrázek patří');})));
 c.appendChild(h('div',{class:'btns'},
  ibtn('up','o vrstvu výš',()=>A&&LV.moveLayer(A.id,1)),ibtn('down','o vrstvu níž',()=>A&&LV.moveLayer(A.id,-1)),
  ibtn('copy','duplikovat',()=>A&&LV.duplicate(A.id)),
  btn(A&&A.type!=='paint'?'Obnovit smazané':'Vyčistit',()=>A&&LV.clearLayer(A.id),'mini'),
  ibtn('trash','smazat vrstvu',async()=>{if(A&&await dzConfirm('Smazat vrstvu '+A.name+'?','Smazat'))LV.remove(A.id);},'danger')));
 return c;}

// ---------------------------------------------------------------- properties
function bestFace(fam,cur){
 const v=fam.faces.find(f=>f.axes&&f.axes.length&&!!f.italic===!!cur.italic)||fam.faces.find(f=>f.axes&&f.axes.length);
 if(v){const w=v.axes.find(a=>a.tag==='wght'),s=v.axes.find(a=>a.tag==='wdth');
  return {family:fam.family,file:v.file,index:v.index,italic:!!v.italic,
   weight:w?Math.max(w.min,Math.min(w.max,cur.weight||400)):v.weight,stretch:s?Math.max(s.min,Math.min(s.max,cur.stretch||100)):(WIDTH_PCT[v.width]||100)};}
 let best=null,bs=1e9;
 for(const f of fam.faces){const sc=Math.abs(f.weight-(cur.weight||400))+(!!f.italic!==!!cur.italic?2000:0)+Math.abs((WIDTH_PCT[f.width]||100)-(cur.stretch||100))*4;
  if(sc<bs){bs=sc;best=f;}}
 return {family:fam.family,file:best.file,index:best.index,italic:!!best.italic,weight:best.weight,stretch:WIDTH_PCT[best.width]||100};}
function fontPicker(Ly){
 const wrap=h('div',{class:'fpick'});
 const inp=h('input',{type:'search',placeholder:'hledat písmo'});inp.value=Ly.font.family;
 inp.style.fontFamily='"'+Ly.font.family+'",sans-serif';
 const list=h('div',{class:'flist'});wrap.appendChild(inp);wrap.appendChild(list);
 let sel=0;
 const show=async(f)=>{const fonts=await LV.fonts();list.innerHTML='';f=(f||'').toLowerCase();sel=0;
  for(const fam of fonts){if(f&&!fam.family.toLowerCase().includes(f))continue;
   list.appendChild(h('div',{class:'fi'+(fam.family===Ly.font.family?' on':''),style:'font-family:"'+fam.family+'",sans-serif',
    onmousedown:(e)=>{e.preventDefault();choose(fam);}},h('span',{class:'fn'},fam.family),
    h('span',{class:'tag'},fam.variable?'variabilní':(fam.faces.length+' řezů'))));}
  list.classList.add('on');
  const on=list.querySelector('.fi.on');if(on)on.scrollIntoView({block:'center'});};
 inp.onfocus=()=>{inp.select();show('');};
 inp.oninput=()=>show(inp.value);
 inp.onblur=()=>setTimeout(()=>{list.classList.remove('on');inp.value=Ly.font.family;},160);
 inp.onkeydown=(e)=>{const its=[...list.querySelectorAll('.fi')];
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();sel=Math.max(0,Math.min(its.length-1,sel+(e.key==='ArrowDown'?1:-1)));its.forEach((x,i)=>x.classList.toggle('kb',i===sel));if(its[sel])its[sel].scrollIntoView({block:'nearest'});}
  if(e.key==='Enter'){e.preventDefault();const it=its[sel];if(it)it.dispatchEvent(new MouseEvent('mousedown'));inp.blur();}
  if(e.key==='Escape'){inp.blur();}};
 async function choose(fam){LV.set(Ly,{font:bestFace(fam,Ly.font)});U.liv();}
 return wrap;}
async function faceControls(Ly,box){
 const fonts=await LV.fonts();const fam=fonts.find(f=>f.family===Ly.font.family);
 box.innerHTML='';if(!fam){box.appendChild(h('p',{class:'note'},'Písmo '+Ly.font.family+' v počítači není.'));return;}
 const face=fam.faces.find(f=>f.file===Ly.font.file&&(f.index||0)===(Ly.font.index||0))||fam.faces[0];
 const w=face.axes&&face.axes.find(a=>a.tag==='wght'),s=face.axes&&face.axes.find(a=>a.tag==='wdth');
 if(w)box.appendChild(field('tloušťka',slider(w.min,w.max,1,Ly.font.weight||w.def,v=>String(Math.round(v)),v=>LV.set(Ly,{font:Object.assign({},Ly.font,{weight:Math.round(v)})},true))));
 if(s){const opts=STRETCH_NAMES.filter(([p])=>p>=s.min-0.01&&p<=s.max+0.01);
  box.appendChild(field('šířka',seg(opts.map(([p,n])=>[String(p),n]),String(Ly.font.stretch||100),v=>{LV.set(Ly,{font:Object.assign({},Ly.font,{stretch:+v})});})));}
 const statics=fam.faces.filter(f=>!(f.axes&&f.axes.length));
 const italics=fam.faces.filter(f=>f.italic);
 if(statics.length>1||(!w&&statics.length)){
  const sl=h('select',{class:'lvsel'});
  statics.forEach((f,i)=>{const o=h('option',{value:String(i)},f.style+' · '+f.weight);if(f===face)o.selected=true;sl.appendChild(o);});
  sl.onchange=()=>{const f=statics[+sl.value];LV.set(Ly,{font:{family:fam.family,file:f.file,index:f.index,weight:f.weight,stretch:WIDTH_PCT[f.width]||100,italic:!!f.italic}});U.liv();};
  box.appendChild(field('řez',sl));}
 else if(w&&italics.length&&italics.some(f=>f.axes&&f.axes.length)){
  const it=h('input',{type:'checkbox'});it.checked=!!Ly.font.italic;
  it.onchange=()=>{LV.set(Ly,{font:bestFace(fam,Object.assign({},Ly.font,{italic:it.checked}))});U.liv();};
  box.appendChild(h('label',{class:'ck'},it,h('span',{class:'bx'},ico('check')),h('span',{class:'tx'},'kurzíva')));}}
function num(v,step,unit,onv){const i=numIn(v,step,x=>onv(x,false));i.classList.add('w80');i.oninput=()=>{const x=parseFloat(i.value);if(isFinite(x))onv(x,true);};
 return h('span',{class:'lvnum'},i,h('span',{class:'u'},unit));}
function propsCol(){
 const c=col('Vlastnosti');c.id='vlivProps';
 const Ly=LV.activeLayer();
 if(!LV.proj||!Ly){c.appendChild(empty('Vyber vrstvu.'));return c;}
 c.dataset.layer=Ly.id;
 const op=field('krytí vrstvy',slider(0,1,0.01,Ly.opacity??1,v=>Math.round(v*100)+' %',v=>LV.set(Ly,{opacity:v},true)));
 if(Ly.type==='paint'){c.appendChild(op);c.appendChild(h('p',{class:'note'},'Rastrová vrstva v UV textury. Štětec a guma do ní kreslí přes celý model najednou, i přes švy a spáry dílů.'));return c;}
 if(Ly.type==='text'){
  const ta=h('textarea',{id:'vlivText',rows:'2',spellcheck:'false'});ta.value=Ly.text||'';
  ta.oninput=()=>LV.set(Ly,{text:ta.value},true);
  ta.onblur=()=>U.liv();
  c.appendChild(ta);
  c.appendChild(lbl('Písmo'));c.appendChild(fontPicker(Ly));
  const fbox=h('div',{class:'lvfc'});c.appendChild(fbox);faceControls(Ly,fbox);
  c.appendChild(h('div',{class:'lvgrid'},
   field('výška verzálek',num(+(Ly.size*100).toFixed(2),'0.05','cm',(x,live)=>LV.set(Ly,{size:Math.max(0.002,x/100)},live||true))),
   field('prostrkání',num(Ly.tracking||0,'1','‰',(x)=>LV.set(Ly,{tracking:x},true))),
   field('řádkování',num(Math.round((Ly.leading||1.4)*100),'1','%',(x)=>LV.set(Ly,{leading:Math.max(0.5,x/100)},true))),
   field('natočení',num(+(Ly.rot||0).toFixed(1),'0.5','°',(x)=>LV.set(Ly,{rot:x},true)))));
  c.appendChild(field('zarovnání',seg([['left','vlevo'],['center','na střed'],['right','vpravo']],Ly.align||'center',v=>LV.set(Ly,{align:v}))));
  c.appendChild(lbl('Barva'));
  c.appendChild(h('div',{class:'lvcolrow'},colorIn(Ly.color,(v,live)=>LV.set(Ly,{color:v},true)),palette(col=>{LV.set(Ly,{color:col});U.liv();})));
  c.appendChild(h('div',{class:'lvgrid'},
   field('obrys',num(+((Ly.outline&&Ly.outline.w||0)*1000).toFixed(1),'0.1','mm',(x)=>LV.set(Ly,{outline:{w:Math.max(0,x/1000),color:(Ly.outline&&Ly.outline.color)||'#000000'}},true))),
   field('barva obrysu',colorIn((Ly.outline&&Ly.outline.color)||'#000000',(v)=>LV.set(Ly,{outline:{w:(Ly.outline&&Ly.outline.w)||0,color:v}},true)))));}
 else{
  const src=h('input',{type:'text',value:Ly.src||''});src.onchange=()=>{LV.set(Ly,{src:src.value.trim()});};
  c.appendChild(field('soubor',src));
  c.appendChild(h('div',{class:'lvgrid'},
   field('výška',num(+(Ly.size*100).toFixed(2),'0.1','cm',(x)=>LV.set(Ly,{size:Math.max(0.002,x/100)},true))),
   field('poměr stran',num(Math.round((Ly.aspect||1)*100),'1','%',(x)=>LV.set(Ly,{aspect:Math.max(0.05,x/100)},true))),
   field('natočení',num(+(Ly.rot||0).toFixed(1),'0.5','°',(x)=>LV.set(Ly,{rot:x},true)))));}
 const mir=h('input',{type:'checkbox'});mir.checked=!!Ly.mirror;mir.onchange=()=>{LV.set(Ly,{mirror:mir.checked});};
 c.appendChild(h('label',{class:'ck'},mir,h('span',{class:'bx'},ico('check')),h('span',{class:'tx'},'Zrcadlit na druhý bok (čte se správně z obou stran)')));
 c.appendChild(h('div',{class:'btns'},
  btn('↺ 90°',()=>{LV.set(Ly,{rot:((Ly.rot||0)+90+540)%360-180});U.liv();},'mini'),
  btn('↻ 90°',()=>{LV.set(Ly,{rot:((Ly.rot||0)-90+540)%360-180});U.liv();},'mini'),
  btn('Rovně',()=>{LV.set(Ly,{rot:0});U.liv();},'mini'),
  btn('Ukázat',()=>{const p=VEH.fileToEng(Ly.anchor.p),n=VEH.fileToEng(Ly.anchor.n),d=Math.max(1.2,Math.max(Ly._w||0.5,Ly._h||0.5)*2.6);
   VEH.cameraLook([p[0]+n[0]*d,p[1]+n[1]*d+0.25,p[2]+n[2]*d],p);},'mini')));
 c.appendChild(op);
 c.appendChild(h('p',{class:'note'},'Posun: táhni po modelu, šipky posouvají po milimetru (Shift po centimetru), Shift a kolečko točí, Ctrl a kolečko mění velikost, o 90° otočí tlačítka nahoře.'));
 return c;}

// ---------------------------------------------------------------- pane
U.liv=function(){
 const el=document.getElementById('vliv');if(!el)return;
 U.setCount('liv',LV.proj?LV.proj.layers.length:'');
 // typing in the properties must not lose the caret to a rebuild
 const ae=document.activeElement,props=document.getElementById('vlivProps');
 const keepProps=props&&ae&&props.contains(ae)&&props.dataset.layer===LV.active;
 const grid=el.querySelector('.cols');
 if(keepProps&&grid&&grid.children.length===4){
  const old=[...grid.children];
  grid.replaceChild(projectCol(),old[0]);grid.replaceChild(toolCol(),old[1]);grid.replaceChild(layersCol(),old[2]);return;}
 el.innerHTML='';
 el.appendChild(cols(projectCol(),toolCol(),layersCol(),propsCol()));};

document.head.appendChild(h('style',{},`
 #vui .lvhead{font:600 .78rem/1.35 'Inter',sans-serif;color:var(--text)}
 #vui .lvf{display:grid;grid-template-columns:96px 1fr;align-items:center;gap:10px}
 #vui .lvf>label{font:600 .62rem/1 'Inter',sans-serif;color:var(--mut);text-transform:uppercase;letter-spacing:.09em}
 #vui .lvgrid{display:grid;grid-template-columns:1fr;gap:6px}
 #vui .lvnum{display:inline-flex;align-items:center;gap:6px}
 #vui .lvnum .u{font:500 11px 'Roboto Mono',monospace;color:var(--mut)}
 #vui .lvtools button{gap:6px;padding:0 9px}
 #vui .lvtools svg{width:14px;height:14px}
 #vui .lvcolrow{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
 #vui input.lvcol{width:34px;height:28px;padding:0;border:1px solid var(--ge);border-radius:8px;background:none;cursor:pointer}
 #vui .lvpal{display:flex;gap:4px;flex-wrap:wrap}
 #vui .lvpal .sw{width:22px;height:22px;border-radius:7px;border:1px solid rgba(255,255,255,.18);padding:0;margin:0;cursor:pointer}
 #vui .lvpal .sw.add{background:var(--g1);color:var(--text);font:600 13px/1 'Inter',sans-serif}
 #vui .lvlayers .lvg svg{width:14px;height:14px;opacity:.75}
 #vui .ib2{display:inline-flex;align-items:center;justify-content:center;width:30px;height:28px;border:none;border-radius:9px;background:var(--g1);color:var(--text);cursor:pointer}
 #vui .ib2:hover{background:var(--g2)}#vui .ib2 svg{width:15px;height:15px}
 #vui .ib2.danger{color:#e59c94}
 #vui textarea{width:100%;resize:vertical;min-height:52px;background:var(--g1);color:var(--text);border:1px solid var(--ge);border-radius:10px;
  padding:8px 10px;font:600 14px/1.35 'Inter',sans-serif;outline:none}
 #vui textarea:focus{border-color:rgba(255,255,255,.22);background:rgba(255,255,255,.1)}
 #vui select.lvsel{width:100%;background:var(--g1);color:var(--text);border:1px solid var(--ge);border-radius:10px;padding:7px 9px;font:12.5px 'Inter',sans-serif;outline:none}
 #vui select.lvsel option{background:#1b1b1f;color:#eee}
 #vui .fpick{position:relative}
 #vui .fpick input{font-size:15px}
 #vui .flist{display:none;position:absolute;left:0;right:0;bottom:calc(100% + 6px);max-height:46vh;overflow-y:auto;z-index:30;
  background:rgba(22,22,26,.97);backdrop-filter:blur(18px);border:1px solid var(--ge);border-radius:12px;padding:4px;box-shadow:0 14px 40px rgba(0,0,0,.55)}
 #vui .flist.on{display:block}
 #vui .flist .fi{display:flex;align-items:center;gap:10px;padding:7px 10px;border-radius:8px;cursor:pointer;font-size:17px;line-height:1.15;color:var(--text)}
 #vui .flist .fi:hover,#vui .flist .fi.kb{background:var(--g2)}
 #vui .flist .fi.on{background:#fff;color:#000}
 #vui .flist .fn{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 #vui .flist .tag{font:500 10px 'Roboto Mono',monospace;opacity:.55;white-space:nowrap}
 #vui .lvfc{display:flex;flex-direction:column;gap:6px}
`));
})();
