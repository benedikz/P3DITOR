// ============================================================================
// P3DITOR vehicle mode - review: Claude proposes, the user decides.
//
// Claude sends a set of faces (to delete, to select, ...) with a title, a text
// and a few camera views. The faces light up, the camera flies to the first
// view and a panel asks "Schválit / Zamítnout". While the panel is open a plain
// click on a face adds it to the proposal or takes it out, so the user can
// correct the proposal before approving. The answer goes back through the
// bridge (review.poll) with the final face list and the user's note.
//
// Also here: camera.fly (a visible camera move instead of a jump) and
// activity (a line under the Claude indicator saying what Claude is doing).
// ============================================================================
(function(){
const B=VEH.bridge;
const RV=VEH.review={active:false,id:0,result:null};

function h(tag,attrs,...kids){const e=document.createElement(tag);
 for(const k in attrs||{}){if(k==='class')e.className=attrs[k];else if(k.startsWith('on'))e.addEventListener(k.slice(2),attrs[k]);else e.setAttribute(k,attrs[k]);}
 for(const c of kids)if(c!=null)e.appendChild(typeof c==='string'?document.createTextNode(c):c);
 return e;}

// ---------------------------------------------------------------- camera fly
// A short eased move, so the user sees where the view goes. Headless tabs do
// not run requestAnimationFrame, hence the timer and the final snap.
VEH.cameraFly=function(fromEng,atEng,ms){
 const c0=VEH.cameraGet();
 VEH.cameraLook(fromEng,atEng);const c1=VEH.cameraGet();
 VEH.cameraSet(c0);
 ms=ms===undefined?900:ms;
 if(document.hidden||ms<=0){VEH.cameraSet(c1);return Promise.resolve(c1);}
 let dy=c1.yaw-c0.yaw;while(dy>Math.PI)dy-=2*Math.PI;while(dy<-Math.PI)dy+=2*Math.PI;
 const t0=performance.now();
 return new Promise(res=>{const step=()=>{
  const u=Math.min(1,(performance.now()-t0)/ms),e=u<.5?2*u*u:1-Math.pow(-2*u+2,2)/2;
  const L=(a,b)=>a+(b-a)*e;
  VEH.cameraSet({yaw:c0.yaw+dy*e,pitch:L(c0.pitch,c1.pitch),dist:Math.exp(L(Math.log(c0.dist),Math.log(c1.dist))),
   target:[0,1,2].map(k=>L(c0.target[k],c1.target[k]))});
  if(u<1)setTimeout(step,16);else{VEH.cameraSet(c1);res(c1);}};step();});};
B.ops['camera.fly']=async function(a){if(!a.from||!a.at)throw new Error('from=x,y,z at=x,y,z');return VEH.cameraFly(a.from,a.at,a.ms);};

// ---------------------------------------------------------------- activity
B.ops.activity=function(a){const el=B.indicator();let ln=el.querySelector('.act');
 if(!ln){ln=h('div',{class:'act'});el.insertBefore(ln,el.querySelector('.prog'));}
 const t=String(a.text||'');ln.textContent=t;ln.style.display=t?'block':'none';
 if(t)VEH.log('Claude: '+t);return true;};

// ---------------------------------------------------------------- review panel
function panel(){let el=document.getElementById('vreview');
 if(!el){el=h('div',{id:'vreview'});document.body.appendChild(el);}
 return el;}
function counts(){const cur=VEH.picked.faces;let add=0,rem=0;
 for(const f of cur)if(!RV.faces.has(f))add++;
 for(const f of RV.faces)if(!cur.has(f))rem++;
 return {n:cur.size,add:add,rem:rem};}
RV.refresh=function(){if(!RV.active)return;const el=document.getElementById('vreview');if(!el)return;
 const c=counts(),s=el.querySelector('.cnt');
 if(s)s.textContent=c.n+' ploch'+(c.add?'  ·  +'+c.add+' přidáno':'')+(c.rem?'  ·  −'+c.rem+' odebráno':'');};
function goView(i){const v=RV.views[i];if(!v)return;
 VEH.cameraFly(v.from,v.at,v.ms);
 panel().querySelectorAll('.views button').forEach((b,k)=>b.classList.toggle('on',k===i));}
function finish(verdict){
 const el=panel();
 RV.result={id:RV.id,verdict:verdict,faces:[...VEH.picked.faces].sort((a,b)=>a-b),
  added:[...VEH.picked.faces].filter(f=>!RV.faces.has(f)),removed:[...RV.faces].filter(f=>!VEH.picked.faces.has(f)),
  comment:(el.querySelector('textarea')||{}).value||'',camera:VEH.cameraGet(),at:Date.now()};
 RV.active=false;VEH.reviewActive=false;el.classList.remove('on');
 if(RV.prevShade!==undefined){VEH.view.shade=RV.prevShade;RV.prevShade=undefined;}
 VEH.picked.faces.clear();VEH.afterSelChange();
 VEH.toast(verdict==='approve'?'Schváleno – posílám Claudovi':'Zamítnuto – posílám Claudovi');}
B.ops['review.start']=async function(a){
 const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];if(!L)throw new Error('LOD');
 if(L.idx!==VEH.activeLod)VEH.setActiveLod(L.idx);
 RV.id++;RV.active=true;RV.result=null;VEH.reviewActive=true;
 // textures (UV checkers) drown the highlight: flat shading while the review runs
 if(RV.prevShade===undefined){RV.prevShade=VEH.view.shade;VEH.view.shade='flat';}
 RV.faces=new Set((a.faces||[]).map(Number).filter(f=>f>=0&&f<L.nfaces));
 RV.views=a.views||[];
 // optional groups (arrays of faces): a click toggles the whole group, so a
 // correction always follows the part boundaries, never single triangles
 RV.groupOf=null;
 if(Array.isArray(a.groups)){RV.groups=a.groups.map(g=>g.map(Number));RV.groupOf=new Map();
  RV.groups.forEach((g,k)=>g.forEach(f=>RV.groupOf.set(f,k)));}
 VEH.sel.clear();VEH.picked.pts.clear();VEH.picked.faces=new Set(RV.faces);VEH.afterSelChange();
 const el=panel();el.innerHTML='';
 el.appendChild(h('div',{class:'ttl'},'Claude navrhuje'));
 el.appendChild(h('div',{class:'hd'},a.title||'Revize'));
 if(a.text)el.appendChild(h('div',{class:'tx'},a.text));
 el.appendChild(h('div',{class:'cnt'}));
 el.appendChild(h('div',{class:'hint'},(a.groups?'Klik = přidat / odebrat celý díl (plochu mezi hranami)':'Klik na plochu = přidat / odebrat z návrhu')+' · RMB otáčet · kolečko zoom'));
 if(RV.views.length){const vs=h('div',{class:'views'});
  RV.views.forEach((v,i)=>vs.appendChild(h('button',{onclick:()=>goView(i)},v.label||('Pohled '+(i+1)))));
  el.appendChild(vs);}
 el.appendChild(h('div',{class:'tools'},
  h('button',{onclick:()=>{VEH.picked.faces=new Set(RV.faces);VEH.afterSelChange();}},'Obnovit návrh'),
  h('button',{onclick:()=>{VEH.view.hideUnselected=!VEH.view.hideUnselected;render();}},'Jen návrh (H)')));
 el.appendChild(h('textarea',{placeholder:'Poznámka pro Clauda (nepovinné)…',rows:'2'}));
 el.appendChild(h('div',{class:'foot'},
  h('button',{class:'no',onclick:()=>finish('reject')},'Zamítnout'),
  h('button',{class:'yes',onclick:()=>finish('approve')},'Schválit')));
 el.classList.add('on');RV.refresh();
 if(RV.views.length)goView(0);
 VEH.toast('Claude: '+(a.title||'návrh')+' – čekám na schválení',5000);
 return {id:RV.id,faces:RV.faces.size};};
B.ops['review.poll']=function(){return RV.result?RV.result:{pending:RV.active,id:RV.id};};
B.ops['review.cancel']=function(){if(RV.active){RV.active=false;VEH.reviewActive=false;if(RV.prevShade!==undefined){VEH.view.shade=RV.prevShade;RV.prevShade=undefined;}panel().classList.remove('on');VEH.picked.faces.clear();VEH.afterSelChange();}return true;};

// while a review is open a plain click toggles the face under the cursor and
// never clears the proposal (the normal click drops the hand-picked faces)
const click0=VEH.click;
VEH.click=function(e,d){
 if(!RV.active)return click0(e,d);
 const hit=VEH.pick(e);if(!hit||hit.kind!=='face')return;
 const g=RV.groupOf&&RV.groupOf.has(hit.f)?RV.groups[RV.groupOf.get(hit.f)]:[hit.f];
 const on=!VEH.picked.faces.has(hit.f);
 for(const f of g){if(on)VEH.picked.faces.add(f);else VEH.picked.faces.delete(f);}
 VEH.afterSelChange();};
const after0=VEH.afterSelChange;
VEH.afterSelChange=function(){after0();RV.refresh();};
// Escape must not wipe a proposal under review
addEventListener('keydown',e=>{if(RV.active&&e.key==='Escape'){e.stopImmediatePropagation();}},true);

const css=`
 #vreview{position:fixed;right:16px;bottom:40px;z-index:950;width:330px;display:none;flex-direction:column;gap:7px;padding:14px 16px 12px;
  background:rgba(20,20,20,.92);backdrop-filter:blur(18px);border:1px solid rgba(240,192,96,.45);border-radius:14px;
  box-shadow:0 16px 48px rgba(0,0,0,.55);font:12px 'Inter',sans-serif;color:var(--text,#eee)}
 #vreview.on{display:flex}
 #vreview .ttl{font:600 .68rem 'Inter',sans-serif;letter-spacing:.08em;text-transform:uppercase;color:#f0c060}
 #vreview .hd{font:600 14px 'Inter',sans-serif}
 #vreview .tx{color:rgba(255,255,255,.75);line-height:1.45;white-space:pre-wrap}
 #vreview .cnt{font:500 11px 'Roboto Mono',monospace;color:#f0c060}
 #vreview .hint{font-size:10.5px;color:rgba(255,255,255,.5)}
 #vreview .views,#vreview .tools{display:flex;flex-wrap:wrap;gap:5px}
 #vreview button{height:28px;border:none;border-radius:8px;padding:0 11px;font:600 11.5px 'Inter',sans-serif;cursor:pointer;background:rgba(255,255,255,.09);color:#eee}
 #vreview button:hover{background:rgba(255,255,255,.16)}
 #vreview .views button.on{background:rgba(240,192,96,.3)}
 #vreview textarea{resize:vertical;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.1);border-radius:8px;color:#fff;font:12px 'Inter',sans-serif;padding:6px 8px;outline:none}
 #vreview .foot{display:flex;gap:8px;justify-content:flex-end;margin-top:2px}
 #vreview .foot button{height:32px;padding:0 16px}
 #vreview .foot .yes{background:#7be27b;color:#000}
 #vreview .foot .no{background:rgba(255,90,90,.85);color:#fff}
 #vclaude .act{display:none;font:500 11px 'Inter',sans-serif;color:#f0c060;max-width:320px;white-space:normal}
`;const s=document.createElement('style');s.textContent=css;document.head.appendChild(s);
})();
