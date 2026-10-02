// ============================================================================
// P3DITOR vehicle mode - nudge: the user fine-tunes a part Claude placed.
//
// Claude sends a few selections (parts) with a pivot each. A panel lets the
// user move the active part in small steps (0.5 / 1 / 5 mm) along the vehicle
// axes and tilt it about the pivot's side axis (a tailgate or hood hinge).
// The geometry moves live; "Hotovo" sends the total offset of every part back
// through the bridge (nudge.poll), in FILE space, so Claude can apply it to
// the generator. "Vrátit" puts the active part back where it started.
// Keys while the panel is open: W/S forward/back, R/F up/down, A/D right/left,
// Q/E tilt, 1..6 step size (0,5 mm .. 10 cm). Buttons never take the keyboard
// focus, so the keys keep working after a click.
// ============================================================================
(function(){
const B=VEH.bridge,E=VEH.edit;
const NG=VEH.nudge={active:false,id:0,result:null,parts:[],cur:0,step:0.001,rstep:0.1};

function h(tag,attrs,...kids){const e=document.createElement(tag);
 for(const k in attrs||{}){if(k==='class')e.className=attrs[k];else if(k.startsWith('on'))e.addEventListener(k.slice(2),attrs[k]);else e.setAttribute(k,attrs[k]);}
 for(const c of kids)if(c!=null)e.appendChild(typeof c==='string'?document.createTextNode(c):c);
 return e;}
function panel(){let el=document.getElementById('vnudge');if(!el){el=h('div',{id:'vnudge'});document.body.appendChild(el);}return el;}

function partPoints(L,name){const s=VEH.selOf(L,name);if(!s)return null;
 const P=new Set(s.p);for(const f of s.f)for(let k=0;k<L.j.faceNV[f];k++)P.add(L.j.faceV[f*4+k]);return [...P];}
function refresh(L,pts){if(L.cat==='visual'&&E.facesOfPoints&&E.refreshNormals)E.refreshNormals(L,E.facesOfPoints(L,new Set(pts)));E.touch(L);render();}

// move / tilt in file space; the pivot follows the part
function shift(p,d){const L=p.L;for(const i of p.pts)E.setPoint(L,i,[L.j.pts[i*3]+d[0],L.j.pts[i*3+1]+d[1],L.j.pts[i*3+2]+d[2]]);
 for(let k=0;k<3;k++){p.d[k]+=d[k];p.pivot[k]+=d[k];}refresh(L,p.pts);show();}
function tilt(p,deg){const L=p.L,a=deg*Math.PI/180,c=Math.cos(a),s=Math.sin(a),o=p.pivot;
 for(const i of p.pts){const y=L.j.pts[i*3+1]-o[1],z=L.j.pts[i*3+2]-o[2];
  E.setPoint(L,i,[L.j.pts[i*3],o[1]+c*y-s*z,o[2]+s*y+c*z]);}
 p.pitch+=deg;refresh(L,p.pts);show();}
function reset(p){const L=p.L;p.pts.forEach((i,k)=>E.setPoint(L,i,p.orig[k]));
 p.d=[0,0,0];p.pitch=0;p.pivot=p.pivot0.slice();refresh(L,p.pts);show();}

const STEPS=[0.0005,0.001,0.005,0.01,0.05,0.1];
// tilt grows with the step: 0.1 deg for mm steps, 1 / 2 / 5 deg for the cm steps
function tiltStep(){return NG.step>=0.1?5:NG.step>=0.05?2:NG.step>=0.01?1:NG.rstep;}
// vehicle directions -> file space (file: nose at -Z, vehicle right at -X)
const DIRS={fwd:[0,0,-1],back:[0,0,1],up:[0,1,0],down:[0,-1,0],right:[-1,0,0],left:[1,0,0]};
function go(dir){const p=NG.parts[NG.cur];if(!p)return;const v=DIRS[dir];shift(p,v.map(x=>x*NG.step));}

function mm(v){return (v*1000).toFixed(1);}
function show(){const el=panel(),p=NG.parts[NG.cur];if(!p)return;
 const o=el.querySelector('.off');
 if(o)o.textContent='dopředu '+mm(-p.d[2])+' · nahoru '+mm(p.d[1])+' · doprava '+mm(-p.d[0])+' mm'+(p.canTilt?' · sklon '+p.pitch.toFixed(2)+'°':'');
 el.querySelectorAll('.parts button').forEach((b,k)=>b.classList.toggle('on',k===NG.cur));
 el.querySelectorAll('.steps button').forEach(b=>b.classList.toggle('on',Number(b.dataset.s)===NG.step));
 el.querySelectorAll('.tiltrow').forEach(r=>r.style.display=p.canTilt?'flex':'none');}
function finish(verdict){const el=panel();
 NG.result={id:NG.id,verdict:verdict,parts:NG.parts.map(p=>({sel:p.sel,d:p.d.map(v=>+v.toFixed(5)),pitch:+p.pitch.toFixed(3),pivot:p.pivot0})),
  comment:(el.querySelector('textarea')||{}).value||'',at:Date.now()};
 NG.active=false;el.classList.remove('on');VEH.toast('Posun odeslán Claudovi');}

B.ops['nudge.start']=function(a){
 const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];if(!L)throw new Error('LOD');
 if(L.idx!==VEH.activeLod)VEH.setActiveLod(L.idx);
 NG.parts=(a.parts||[]).map(q=>{const pts=partPoints(L,q.sel);if(!pts)throw new Error('selekce '+q.sel+' není');
  const pv=q.pivot||[0,0,0];
  return {L:L,sel:q.sel,label:q.label||q.sel,pts:pts,orig:pts.map(i=>[L.j.pts[i*3],L.j.pts[i*3+1],L.j.pts[i*3+2]]),
   d:[0,0,0],pitch:0,pivot:pv.slice(),pivot0:pv.slice(),canTilt:!!q.pivot};});
 if(!NG.parts.length)throw new Error('parts');
 E.snapshot(L,'doladění dílů');
 NG.id++;NG.active=true;NG.result=null;NG.cur=0;NG.step=a.step||0.001;
 const el=panel();el.innerHTML='';
 el.appendChild(h('div',{class:'ttl'},'Doladění polohy'));
 el.appendChild(h('div',{class:'hd'},a.title||'Posuň díl'));
 if(a.text)el.appendChild(h('div',{class:'tx'},a.text));
 const pr=h('div',{class:'parts'});NG.parts.forEach((p,k)=>pr.appendChild(h('button',{onclick:()=>{NG.cur=k;show();}},p.label)));el.appendChild(pr);
 const st=h('div',{class:'steps'},h('span',{},'Krok'));
 [[0.0005,'0,5 mm'],[0.001,'1 mm'],[0.005,'5 mm'],[0.01,'1 cm'],[0.05,'5 cm'],[0.1,'10 cm']].forEach(([v,t])=>{const b=h('button',{onclick:()=>{NG.step=v;show();}},t);b.dataset.s=v;st.appendChild(b);});
 el.appendChild(st);
 const pad=(l1,d1,l2,d2)=>h('div',{class:'row'},h('button',{onclick:()=>go(d1)},l1),h('button',{onclick:()=>go(d2)},l2));
 el.appendChild(pad('↑ Nahoru (R)','up','↓ Dolů (F)','down'));
 el.appendChild(pad('◀ Dopředu (W)','fwd','Dozadu ▶ (S)','back'));
 el.appendChild(pad('Doleva (A)','left','Doprava (D)','right'));
 el.appendChild(h('div',{class:'row tiltrow'},
  h('button',{onclick:()=>{const p=NG.parts[NG.cur];if(p&&p.canTilt)tilt(p,-tiltStep());}},a.tiltLabels?a.tiltLabels[0]+' (Q)':'↺ Otevřít (Q)'),
  h('button',{onclick:()=>{const p=NG.parts[NG.cur];if(p&&p.canTilt)tilt(p,tiltStep());}},a.tiltLabels?a.tiltLabels[1]+' (E)':'↻ Přivřít (E)')));
 el.appendChild(h('div',{class:'off'}));
 el.appendChild(h('div',{class:'hint'},'Klávesy W/S R/F A/D Q/E · 1–6 = krok · kamera jako vždy · klik mimo panel vrací klávesy'));
 el.appendChild(h('textarea',{placeholder:'Poznámka pro Clauda (nepovinné)…',rows:'2'}));
 el.appendChild(h('div',{class:'foot'},
  h('button',{class:'no',onclick:()=>{const p=NG.parts[NG.cur];if(p)reset(p);}},'Vrátit díl'),
  h('button',{class:'yes',onclick:()=>finish('done')},'Hotovo')));
 el.classList.add('on');show();
 if(a.view&&a.view.from&&a.view.at)VEH.cameraFly(a.view.from,a.view.at,a.view.ms);
 VEH.toast('Claude: '+(a.title||'doladění')+' – posuň díl a dej Hotovo',5000);
 return {id:NG.id,parts:NG.parts.length};};
B.ops['nudge.poll']=function(){return NG.result?NG.result:{pending:NG.active,id:NG.id};};
B.ops['nudge.cancel']=function(){NG.active=false;panel().classList.remove('on');return true;};

addEventListener('mousedown',e=>{const b=e.target&&e.target.closest&&e.target.closest('#vnudge button,#vreview button');if(b)e.preventDefault();},true);
addEventListener('keydown',e=>{if(!NG.active)return;const t=e.target;if(window.dzTyping?dzTyping(e):(t&&(t.tagName==='TEXTAREA'||t.tagName==='INPUT')))return;
 const k=e.key.toLowerCase(),p=NG.parts[NG.cur];
 const map={w:'fwd',s:'back',r:'up',f:'down',a:'left',d:'right'};
 if(map[k]){go(map[k]);}
 else if(k==='q'&&p&&p.canTilt)tilt(p,-tiltStep());
 else if(k==='e'&&p&&p.canTilt)tilt(p,tiltStep());
 else if(/^[1-6]$/.test(k)){NG.step=STEPS[+k-1];show();}
 else return;
 e.preventDefault();e.stopImmediatePropagation();},true);

const css=`
 #vnudge{position:fixed;right:16px;bottom:40px;z-index:950;width:320px;display:none;flex-direction:column;gap:7px;padding:14px 16px 12px;
  background:rgba(20,20,20,.92);backdrop-filter:blur(18px);border:1px solid rgba(120,200,255,.45);border-radius:14px;
  box-shadow:0 16px 48px rgba(0,0,0,.55);font:12px 'Inter',sans-serif;color:var(--text,#eee)}
 #vnudge.on{display:flex}
 #vnudge .ttl{font:600 .68rem 'Inter',sans-serif;letter-spacing:.08em;text-transform:uppercase;color:#78c8ff}
 #vnudge .hd{font:600 14px 'Inter',sans-serif}
 #vnudge .tx{color:rgba(255,255,255,.75);line-height:1.45;white-space:pre-wrap}
 #vnudge .parts,#vnudge .steps,#vnudge .row{display:flex;flex-wrap:wrap;gap:5px;align-items:center}
 #vnudge .row button{flex:1}
 #vnudge .steps span{font-size:11px;color:rgba(255,255,255,.6);margin-right:4px}
 #vnudge button{height:28px;border:none;border-radius:8px;padding:0 11px;font:600 11.5px 'Inter',sans-serif;cursor:pointer;background:rgba(255,255,255,.09);color:#eee}
 #vnudge button:hover{background:rgba(255,255,255,.16)}
 #vnudge .parts button.on,#vnudge .steps button.on{background:rgba(120,200,255,.32)}
 #vnudge .off{font:500 11px 'Roboto Mono',monospace;color:#78c8ff}
 #vnudge .hint{font-size:10.5px;color:rgba(255,255,255,.5)}
 #vnudge textarea{resize:vertical;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.1);border-radius:8px;color:#fff;font:12px 'Inter',sans-serif;padding:6px 8px;outline:none}
 #vnudge .foot{display:flex;gap:8px;justify-content:flex-end;margin-top:2px}
 #vnudge .foot button{height:32px;padding:0 16px}
 #vnudge .foot .yes{background:#7be27b;color:#000}
 #vnudge .foot .no{background:rgba(255,255,255,.12);color:#fff}
`;const s=document.createElement('style');s.textContent=css;document.head.appendChild(s);
})();
