// ============================================================================
// P3DITOR vehicle mode - Claude bridge.
//
// The page long-polls /api/poll; p3ditor_ctl.py posts commands to /api/cmd,
// the server hands them here, the result goes back through /api/result.
// Every remote action is shown to the user (toast + log + indicator), so the
// user watches Claude drive the same view.
// ============================================================================
(function(){
const B=VEH.bridge={running:false,busy:false,ops:{},connected:false,count:0};

B.indicator=function(){let el=document.getElementById('vclaude');
 if(!el){el=document.createElement('div');el.id='vclaude';
  el.innerHTML='<div class="row"><span class="dot"></span><span class="txt">Claude: čekám na server</span></div>'
   +'<div class="prog"><div class="bar"><i></i></div><div class="lbl"></div></div>';
  document.body.appendChild(el);}
 return el;};
B.setDot=function(conn,busy){B.connected=conn;const el=B.indicator();const d=el.querySelector('.dot'),t=el.querySelector('.txt');
 d.className='dot'+(busy?' busy':(conn?' on':''));
 if(!conn)t.textContent='Claude: server neběží';else t.textContent=busy?('Claude pracuje… '+(B.lastOp||'')):('Claude: připojeno'+(B.count?' · '+B.count+' příkazů':''));};

// ---------------------------------------------------------------- progress
// Whatever rebuilds the model posts to /api/progress; the server hands it back
// on the next poll. A build with no step count still shows a moving bar, so
// "running" and "stuck" look different.
B.setProgress=function(p){
 const el=B.indicator(),box=el.querySelector('.prog');
 if(!p||p.done||!p.label){
  box.className='prog';if(B.progTimer){clearInterval(B.progTimer);B.progTimer=0;}B.prog=null;return;}
 B.prog=p;box.className='prog on busy';
 const draw=()=>{const q=B.prog;if(!q)return;
  const steps=+q.steps||0,step=+q.step||0;
  // no step count: a slow sweep, so "running" still reads differently from "stuck"
  const frac=steps>0?Math.max(0,Math.min(1,step/steps)):((Date.now()/2000)%1)*0.85+0.08;
  box.querySelector('.bar i').style.width=(frac*100).toFixed(1)+'%';
  box.querySelector('.lbl').textContent=q.label+(steps>0?('  '+step+'/'+steps):'');};
 draw();
 if(!p.steps&&!B.progTimer)B.progTimer=setInterval(draw,120);
 if(p.steps&&B.progTimer){clearInterval(B.progTimer);B.progTimer=0;}};

B.start=function(){if(B.running||!VEH.served)return;B.running=true;B.indicator();B.loop();};
B.loop=async function(){
 while(B.running){
  try{const r=await fetch('/api/poll?wait=25');if(!r.ok)throw new Error('HTTP '+r.status);
   const j=await r.json();if(!B.connected)B.setDot(true,false);
   B.setProgress(j.progress);
   B.watch(j.watch);
   for(const c of j.cmds||[])await B.exec(c);}
  catch(e){B.setDot(false,false);await new Promise(res=>setTimeout(res,2500));}}};

// ---------------------------------------------------------------- live reload
// The server stamps the model, its proxies, its textures and its config on
// every poll. A change to any of them reloads the model in place, so a rebuild
// running in a terminal shows up here without the user touching anything.
// Textures alone only drop the cache - reparsing the mesh for a repaint would
// throw the camera and the open doors away for nothing.
B.watch=function(w){
 if(!w||!VEH.path)return;
 const key=(a)=>a?a.join(','):'';
 const now={model:key(w.model),proxy:key(w.proxy),tex:key(w.tex),cfg:key(w.cfg)};
 if(!B.seen){B.seen=now;return;}
 const was=B.seen;B.seen=now;
 const geom=now.model!==was.model||now.proxy!==was.proxy||now.cfg!==was.cfg;
 const tex=now.tex!==was.tex;
 if(!geom&&!tex)return;
 if(tex){VEH.cache.tex.clear();VEH.cache.proxy.clear();VEH._texCap=0;B.texDirty=true;}
 if(geom)B.geomDirty=true;
 // A build writes the body, six proxies, the configs and seventeen textures one
 // after another. Each of those would otherwise be its own reload, so the work
 // is deferred and the timer restarted on every further change: it fires once,
 // when the writing has stopped for a moment.
 if(B.settle)clearTimeout(B.settle);
 B.settle=setTimeout(async function(){
  B.settle=0;
  if(B.busy||VEH.dirty)return;               // never interrupt an edit
  if(B.geomDirty){B.geomDirty=false;B.texDirty=false;await B.reload();}
  else if(B.texDirty){B.texDirty=false;VEH.log('Textury se změnily - překresluji');render();}
 },900);};

B.reload=async function(){
 const camWas=VEH.cameraGet();
 const animWas=Object.assign({},VEH.anim&&VEH.anim.values);
 const lodWas=VEH.lods.map(L=>({kind:L.kind,res:L.res,visible:!!L.visible}));
 const activeWas=VEH.activeLod,spaceWas=VEH.view.space;
 let j;
 try{j=await VEH.api.model(VEH.path,true);}
 catch(e){VEH.log('Přenačtení selhalo: '+e.message);return false;}
 const fit=VEH.cameraFit;VEH.cameraFit=function(){};      // keep the view
 try{VEH.loadJson(j);}finally{VEH.cameraFit=fit;}
 // A rebuild writes the p3d before its configs; if this load caught a config
 // half-written (the server reports it in errors), fetch once more shortly.
 const cfgErr=(j.errors||[]).some(e=>/^(model\.cfg|config\.cpp)/.test(String(e)));
 if(cfgErr&&!B.cfgRetry){B.cfgRetry=true;VEH.log('model.cfg se zrovna zapisoval - zkusím znovu');setTimeout(()=>{B.cfgRetry=false;B.reload();},1500);}
 VEH.view.space=spaceWas;
 VEH.lods.forEach((L,i)=>{const w=lodWas.find(x=>x.kind===L.kind&&x.res===L.res);
  if(w)L.visible=w.visible;});
 if(activeWas<VEH.lods.length)VEH.activeLod=activeWas;
 if(VEH.anim&&VEH.anim.set){for(const k in animWas){try{VEH.anim.set(k,animWas[k],true);}catch(_e){}}}
 VEH.cameraSet(camWas);
 if(VEH.ui&&VEH.ui.rebuild)VEH.ui.rebuild();
 VEH.toast('Model přenačten · '+VEH.name);
 render();return true;};
B.exec=async function(c){
 let res;B.lastOp=c.op;B.count++;
 try{const fn=B.ops[c.op];if(!fn)throw new Error('neznámý příkaz '+c.op);
  B.busy=true;B.setDot(true,true);
  const out=await fn(c.args||{});
  res={id:c.id,ok:true,result:out===undefined?null:out};
  if(c.op!=='state'&&c.op!=='screenshot'&&c.op!=='eval')VEH.log('Claude: '+c.op+' '+JSON.stringify(c.args||{}).slice(0,120));}
 catch(e){res={id:c.id,ok:false,error:String(e&&e.message||e)};VEH.log('Claude: '+c.op+' selhal: '+res.error);}
 finally{B.busy=false;B.setDot(true,false);}
 try{await fetch('/api/result',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(res)});}catch(_e){}};

// ---------------------------------------------------------------- state
function lodInfo(L){return {idx:L.idx,label:L.label,kind:L.kind,cat:L.cat,res:L.res,visible:!!L.visible,active:L.idx===VEH.activeLod,
 npts:L.npts,nfaces:L.nfaces,ntri:L.ntri,nsel:L.selNames.length,nproxy:L.proxies.length,
 bbox:L.bbox?userBox(L.bbox):null,props:L.j.props||[]};}
function userBox(bb){const a=VEH.fileToUser(bb[0]),b=VEH.fileToUser(bb[1]);
 return {min:[0,1,2].map(k=>+Math.min(a[k],b[k]).toFixed(4)),max:[0,1,2].map(k=>+Math.max(a[k],b[k]).toFixed(4))};}
function selInfo(L,name){const s=L.j.sels[name];const b=VEH.edit.selBounds(L,name);
 return {name:name,points:s.p.length,faces:s.f.length,weighted:!!s.pw,center:b?VEH.fileToUser(b.center):null,size:b?[b.max[0]-b.min[0],b.max[1]-b.min[1],b.max[2]-b.min[2]]:null};}
function proxyInfo(L,p){const fr=VEH.proxyFrame(L,p);const u=VEH.edit.frameToUser(fr);
 const bone=VEH.pointSelections(L,p.tri[0]).filter(n=>!/^proxy:/i.test(n));
 return {sel:p.sel,path:p.path,index:p.index,pos:u.pos.map(v=>+v.toFixed(4)),rotDeg:u.rot,scale:+fr.scale.toFixed(4),bones:bone};}
B.ops.state=function(a){
 if(!VEH.model)return {model:null,served:VEH.served,active:VEH.active};
 const A=VEH.lods[VEH.activeLod];
 const memL=VEH.edit.memLod();
 const mem={};
 if(memL){for(const n of memL.selNames){const s=memL.j.sels[n];if(s.f.length||s.p.length>2)continue;
  mem[n]=s.p.map(i=>VEH.fileToUser([memL.curPos[i*3],memL.curPos[i*3+1],memL.curPos[i*3+2]]).map(v=>+v.toFixed(4)));}}
 const full=!!a.full;
 return {model:{path:VEH.path,name:VEH.name,format:VEH.model.format,detection:VEH.model.detection,vehicleClass:VEH.model.vehicle&&VEH.model.vehicle.className,
   modelcfg:VEH.model.modelcfg?{file:VEH.model.modelcfg.file,class:VEH.model.modelcfg.class,skeleton:VEH.model.modelcfg.skeletonName,bones:VEH.model.modelcfg.bones.length,animations:VEH.model.modelcfg.animations.length}:null,
   errors:VEH.model.errors||[]},
  space:VEH.view.space,dirty:VEH.dirty,undo:VEH.undo.length,
  lods:VEH.lods.map(lodInfo),activeLod:VEH.activeLod,
  selections:A?A.selNames.filter(n=>!/^proxy:/i.test(n)).slice(0,full?5000:400).map(n=>selInfo(A,n)):[],
  highlighted:[...VEH.sel],picked:{faces:VEH.picked.faces.size,points:VEH.picked.pts.size},
  proxies:A?A.proxies.map(p=>proxyInfo(A,p)):[],
  memory:mem,
  anim:VEH.anim.describe(),
  camera:VEH.cameraGet(),view:VEH.view,marks:VEH.marks,
  textures:A?A.j.textures:[],materials:A?A.j.materials:[],
  lastError:VEH.lastError?String(VEH.lastError.message||VEH.lastError):null};};
B.ops.open=async function(a){if(!a.path)throw new Error('path');const ok=await VEH.open(a.path);if(!ok)throw new Error('model se nenačetl');return B.ops.state({});};
B.ops.reload=async function(){if(!VEH.path)throw new Error('nic není otevřené');
 // textures, rvmats and proxy models may have changed on disk too
 for(const e of VEH.cache.tex.values()){if(e.tex)try{gl.deleteTexture(e.tex);}catch(_e){}}
 VEH.cache.tex.clear();VEH.cache.rvmat.clear();VEH.cache.proxy.clear();
 const j=await VEH.api.model(VEH.path,true);VEH.loadJson(j);return B.ops.state({});};
B.ops.screenshot=function(a){const w=a.w||a.width,h=a.h||a.height;const png=VEH.screenshot(w,h);return {png:png,w:w||cv.width,h:h||cv.height,camera:VEH.cameraGet()};};
B.ops['camera.set']=function(a){return VEH.cameraSet(a);};
B.ops['camera.get']=function(){return VEH.cameraGet();};
B.ops['camera.fit']=function(a){if(a.selection){if(!VEH.cameraFitSelection(a.selection))throw new Error('selekce '+a.selection+' není v aktivním LODu');}else VEH.cameraFit();return VEH.cameraGet();};
B.ops['camera.look']=function(a){if(!a.from||!a.at)throw new Error('from=x,y,z at=x,y,z');return VEH.cameraLook(a.from,a.at);};
B.ops['lod.set']=function(a){const L=VEH.findLod(a.lod);if(!L)throw new Error('LOD '+a.lod+' není: '+VEH.lods.map(l=>l.idx+'='+l.label).join(', '));VEH.setActiveLod(L.idx);return lodInfo(L);};
B.ops['lod.visible']=function(a){const keys=Array.isArray(a.lods)?a.lods:[a.lods];const Ls=keys.map(k=>VEH.findLod(k)).filter(Boolean);
 if(a.only)for(const L of VEH.lods)L.visible=false;
 for(const L of Ls)L.visible=a.visible!==false;
 VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return VEH.lods.map(lodInfo);};
B.ops.select=function(a){const A=VEH.lods[VEH.activeLod];if(!A)throw new Error('žádný LOD');
 const names=Array.isArray(a.names)?a.names:(a.name?[a.name]:[]);
 if(!a.add){VEH.sel.clear();VEH.picked.faces.clear();VEH.picked.pts.clear();}
 const miss=[];for(const n of names){const real=A.selNames.find(s=>s.toLowerCase()===String(n).toLowerCase());if(real)VEH.sel.add(real);else miss.push(n);}
 VEH.afterSelChange();
 if(a.fit&&VEH.sel.size)VEH.cameraFitSelection([...VEH.sel][0]);
 return {highlighted:[...VEH.sel],missing:miss,info:[...VEH.sel].map(n=>selInfo(A,n))};};
B.ops['sel.list']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];if(!L)throw new Error('LOD');
 const re=a.filter?new RegExp(a.filter,'i'):null;return L.selNames.filter(n=>!re||re.test(n)).map(n=>selInfo(L,n));};
B.ops['sel.faces']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];const s=VEH.selOf(L,a.name);if(!s)throw new Error('selekce '+a.name);
 return {points:s.p.slice(0,a.limit||2000),weights:s.pw?s.pw.slice(0,a.limit||2000):null,faces:s.f.slice(0,a.limit||2000)};};
B.ops['sel.create']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];if(!a.name)throw new Error('name');
 VEH.edit.snapshot(L,'nová selekce '+a.name);
 const faces=a.faces||(a.fromPicked?[...VEH.picked.faces]:[]),pts=a.points||(a.fromPicked?[...VEH.picked.pts]:[]);
 if(!VEH.edit.createSel(L,a.name,faces,pts))throw new Error('selekce už existuje nebo prázdné jméno');
 VEH.edit.touch(L);VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return selInfo(L,a.name);};
B.ops['sel.rename']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];VEH.edit.snapshot(L,'přejmenovat');
 if(!VEH.edit.renameSel(L,a.name,a.newName))throw new Error('přejmenování selhalo');VEH.edit.touch(L);VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return selInfo(L,a.newName);};
B.ops['sel.delete']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];VEH.edit.snapshot(L,'smazat selekci');
 if(!VEH.edit.deleteSel(L,a.name))throw new Error('selekce '+a.name+' není');VEH.edit.touch(L);VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return true;};
B.ops['sel.add']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];VEH.edit.snapshot(L,'do selekce');
 if(!VEH.edit.addToSel(L,a.name,a.faces||(a.fromPicked?[...VEH.picked.faces]:[]),a.points||(a.fromPicked?[...VEH.picked.pts]:[])))throw new Error('selekce '+a.name+' není');
 VEH.edit.touch(L);VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return selInfo(L,a.name);};
B.ops['sel.remove']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];VEH.edit.snapshot(L,'ze selekce');
 if(!VEH.edit.removeFromSel(L,a.name,a.faces||[],a.points||[]))throw new Error('selekce '+a.name+' není');VEH.edit.touch(L);VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return selInfo(L,a.name);};
B.ops['sel.move']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];if(!a.delta)throw new Error('delta=x,y,z');
 VEH.edit.snapshot(L,'posun '+a.name);const df=VEH.userToFile(a.delta).map((v,i)=>v-VEH.userToFile([0,0,0])[i]);
 if(!VEH.edit.moveSel(L,a.name,df))throw new Error('selekce '+a.name+' není');VEH.edit.touch(L);VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return selInfo(L,a.name);};
B.ops['anim.set']=function(a){if(!VEH.anim.set(a.source,a.value))throw new Error('zdroj '+a.source+' není: '+VEH.anim.sources.map(s=>s.name).join(', '));return VEH.anim.describe().sources;};
B.ops['anim.tween']=function(a){if(!VEH.anim.tween(a.source,a.value,a.ms))throw new Error('zdroj '+a.source);return true;};
B.ops['anim.play']=function(a){if(!VEH.anim.play(a.source,a.speed))throw new Error('zdroj '+a.source);return true;};
// bridge calls are instant by default: requestAnimationFrame tweens stall in
// a hidden/headless tab, and a screenshot right after must show the result
B.ops['anim.doors']=function(a){if(a.animate)return VEH.anim.doors(a.open!==false);
 let n=0;for(const s of VEH.anim.sources){if(s.kind!=='door')continue;VEH.anim.set(s.key,a.open!==false?s.max:s.min,true);n++;}render();return n;};
B.ops['anim.wheels']=function(a){return VEH.anim.wheels(a.on!==false);};
B.ops['anim.reset']=function(){VEH.anim.reset();return true;};
B.ops['mem.set']=function(a){const L=VEH.edit.memLod();if(!L)throw new Error('model nemá Memory LOD');if(!a.name||!a.pos)throw new Error('name, pos');
 VEH.edit.setMemPoint(L,a.name,VEH.userToFile(a.pos));VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return B.ops.state({}).memory[a.name];};
B.ops['mem.del']=function(a){const L=VEH.edit.memLod();if(!L)throw new Error('Memory LOD');if(!VEH.edit.deleteMem(L,a.name))throw new Error('bod '+a.name+' není');VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return true;};
B.ops['mem.list']=function(){return B.ops.state({}).memory;};
B.ops['proxy.list']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];return L.proxies.map(p=>proxyInfo(L,p));};
// proxy lookup tolerant to slashes, case and a missing 'proxy:' prefix / index
function findProxy(L,sel){const norm=s=>String(s||'').replace(/\//g,'\\').toLowerCase().replace(/^proxy:/,'').replace(/^\\+/,'');
 const want=norm(sel);let p=L.proxies.find(x=>norm(x.sel)===want);
 if(!p)p=L.proxies.find(x=>norm(x.path)===want.replace(/\.\d+$/,''));
 if(!p)p=L.proxies.find(x=>norm(x.path).split('\\').pop()+'.'+String(x.index).padStart(3,'0')===want||norm(x.path).split('\\').pop()===want);
 return p||null;}
B.ops['proxy.set']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];const p=findProxy(L,a.sel);
 if(!p)throw new Error('proxy '+a.sel+' není: '+L.proxies.map(x=>x.path.split('\\').pop()+'.'+String(x.index).padStart(3,'0')).join(', '));const cur=VEH.edit.frameToUser(VEH.proxyFrame(L,p));
 const pos=a.pos||cur.pos,rot=a.rot||cur.rot;const fr=VEH.edit.frameFromUser(pos,rot);
 VEH.edit.setProxyFrame(L,p.sel,fr,a.scale||VEH.proxyFrame(L,p).scale);
 if(a.path&&a.path!==p.path){VEH.edit.setProxyPath(L,p.sel,a.path);}
 VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();const np=L.proxies.find(x=>x.path.toLowerCase()===(a.path||p.path).toLowerCase()&&x.index===p.index);return np?proxyInfo(L,np):true;};
B.ops['proxy.add']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];if(!a.path)throw new Error('path');
 const fr=VEH.edit.frameFromUser(a.pos||[0,0,0],a.rot||[0,0,0]);const name=VEH.edit.addProxy(L,a.path,fr,a.scale||0.25,a.bone||null,a.index);
 VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return proxyInfo(L,L.proxies.find(p=>p.sel===name));};
B.ops['proxy.del']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];const p=findProxy(L,a.sel);if(!p||!VEH.edit.deleteProxy(L,p.sel))throw new Error('proxy '+a.sel+' není');VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return true;};
B.ops['proxy.copy']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];const T=VEH.findLod(a.to);if(!T)throw new Error('cílový LOD');
 const p=findProxy(L,a.sel);if(!p)throw new Error('proxy '+a.sel+' není');
 const r=VEH.edit.copyProxy(L,p.sel,T);if(!r)throw new Error('kopie selhala');VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return r;};
B.ops['prop.set']=function(a){const L=a.lod!==undefined&&a.lod!==null?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];if(!L)throw new Error('LOD');
 if(a.value===null||a.value===undefined||a.value==='')VEH.edit.delProp(L,a.key);else VEH.edit.setProp(L,a.key,a.value);VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();return L.j.props;};
B.ops['mass.set']=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods.find(l=>l.kind==='Geometry');if(!L)throw new Error('Geometry LOD');
 if(a.component)VEH.edit.setCompMass(L,a.component,+a.kg);else VEH.edit.setMassTotal(L,+a.kg);VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();return {total:VEH.edit.massTotal(L)};};
B.ops['lod.delete']=function(a){const L=VEH.findLod(a.lod);if(!L)throw new Error('LOD');VEH.edit.deleteLod(L.idx);VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return VEH.lods.map(lodInfo);};
B.ops['lod.duplicate']=function(a){const L=VEH.findLod(a.lod);if(!L)throw new Error('LOD');VEH.edit.duplicateLod(L.idx,a.res);VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return VEH.lods.map(lodInfo);};
B.ops['lod.res']=function(a){const L=VEH.findLod(a.lod);if(!L)throw new Error('LOD');VEH.edit.setLodRes(L.idx,a.res);VEH.ui&&VEH.ui.rebuild&&VEH.ui.rebuild();render();return lodInfo(L);};
B.ops.view=function(a){const tex0=VEH.view.maxTex;
 for(const k in a){if(k in VEH.view){const v=a[k];VEH.view[k]=(typeof VEH.view[k]==='boolean')?!!(v===true||v===1||v==='1'||v==='true'):(typeof VEH.view[k]==='number'?+v:v);}}
 // a new cap only applies to textures uploaded after it, so drop what is cached
 if(VEH.view.maxTex!==tex0){VEH.cache.tex.clear();VEH._texCap=0;}
 for(const L of VEH.lods){L.dirtySel=true;}VEH.ui&&VEH.ui.syncView&&VEH.ui.syncView();render();return VEH.view;};
B.ops.say=function(a){VEH.toast('Claude: '+(a.text||''),Math.max(3000,Math.min(12000,(a.text||'').length*60)));return true;};
B.ops.mark=function(a){if(!a.pos)throw new Error('pos');VEH.marks.push({pos:VEH.view.space==='file'?VEH.fileToEng(a.pos):a.pos,text:a.text||''});render();return VEH.marks.length;};
// ---- focus heatmap: what the user painted for Claude to look at
B.ops['heat.get']=function(a){if(!VEH.heat)throw new Error('heatmapa není k dispozici');return VEH.heat.report(a||{});};
B.ops['heat.clear']=function(){if(!VEH.heat)throw new Error('heatmapa není k dispozici');
 VEH.heat.clearAll();return true;};
B.ops['heat.paint']=function(a){if(!VEH.heat)throw new Error('heatmapa není k dispozici');
 if(!a.at)throw new Error('at=x,y,z');
 const p=VEH.userToFile(a.at);
 if(a.erase){const n=VEH.heat.eraseAt(p,a.radius||VEH.heat.radius);VEH.heat.save();
  VEH.ui&&VEH.ui.heat&&VEH.ui.heat();render();return {removed:n};}
 VEH.heat.add(p,a.normal?VEH.userToFile(a.normal):[0,1,0],
  a.radius||VEH.heat.radius,a.strength!==undefined?a.strength:1);
 VEH.heat.save();VEH.ui&&VEH.ui.heat&&VEH.ui.heat();render();
 return {marks:VEH.heat.marks.length};};
B.ops['heat.note']=function(a){if(!VEH.heat)throw new Error('heatmapa není k dispozici');
 if(a.text!==undefined){VEH.heat.note=String(a.text);VEH.heat.save();VEH.ui&&VEH.ui.heat&&VEH.ui.heat();}
 return VEH.heat.note;};
B.ops['mark.clear']=function(){VEH.marks=[];render();return true;};
B.ops.save=async function(a){const r=await VEH.edit.save(a.path||null,a.backup===false);if(!r.ok)throw new Error(r.error||'save');return r;};
B.ops.undo=function(){return VEH.edit.undo();};
B.ops.redo=function(){return VEH.edit.redo();};
B.ops.materials=function(a){const L=a.lod!==undefined?VEH.findLod(a.lod):VEH.lods[VEH.activeLod];if(!L)throw new Error('LOD');
 const groups={};for(let f=0;f<L.nfaces;f++){const k=(L.j.textures[L.j.faceTex[f]]||'')+' | '+(L.j.materials[L.j.faceMat[f]]||'');groups[k]=(groups[k]||0)+1;}
 const rv={};for(const m of L.j.materials){if(!m)continue;const e=VEH.cache.rvmat.get(m.toLowerCase());rv[m]=e&&e.data?{shader:e.data.PixelShaderID,stages:e.data.stages.map(s=>s.kind+':'+s.texture),emmisive:e.data.emmisive,diffuse:e.data.diffuse}:(e&&e.err?'ERR '+e.err:'nenačteno');}
 return {groups:groups,rvmats:rv,hiddenSelections:VEH.model.vehicle&&VEH.model.vehicle.cfg?{names:VEH.model.vehicle.cfg.hiddenSelections,textures:VEH.model.vehicle.cfg.hiddenSelectionsTextures,materials:VEH.model.vehicle.cfg.hiddenSelectionsMaterials}:null};};
B.ops.pick=function(a){// what is under a screen position (fractions 0..1 or pixels)
 const x=a.x<=1?a.x*innerWidth:a.x,y=a.y<=1?a.y*innerHeight:a.y;const h=VEH.pick({clientX:x,clientY:y});if(!h)return null;
 const A=VEH.lods[VEH.activeLod];if(h.kind==='face')return {kind:'face',face:h.f,selections:VEH.faceSelections(A,h.f),point:VEH.dispToEng(h.p),texture:A.j.textures[A.j.faceTex[h.f]],material:A.j.materials[A.j.faceMat[h.f]]};
 if(h.kind==='pt')return {kind:'point',index:h.i,lod:h.L.label,selections:VEH.pointSelections(h.L,h.i),pos:VEH.fileToUser([h.L.curPos[h.i*3],h.L.curPos[h.i*3+1],h.L.curPos[h.i*3+2]])};
 return {kind:'proxy',sel:h.sel};};
B.ops.eval=function(a){let f;
 try{f=Function('VEH','cam','args','"use strict";return ('+a.js+'\n);');}          // expression
 catch(_e){f=Function('VEH','cam','args','"use strict";'+a.js);}                     // statements (use return)
 const r=f(VEH,cam,a);render();
 try{JSON.stringify(r);return r;}catch(_e){return String(r);}};
B.ops.ping=function(){return {t:Date.now(),active:VEH.active,model:VEH.name};};
B.ops.exit=function(){VEH.deactivate();return true;};

// ---------------------------------------------------------------- boot
if(VEH.served){B.start();
 const q=new URLSearchParams(location.search).get('open');
 if(q)setTimeout(()=>VEH.open(q),50);
 else fetch('/api/status').then(r=>r.json()).then(j=>{if(j.startPath&&!VEH.model)VEH.open(j.startPath);}).catch(()=>{});}
})();
