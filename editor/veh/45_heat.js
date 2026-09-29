// ============================================================================
// P3DITOR vehicle mode - focus marks.
//
// A way to point at geometry instead of describing it. You smear over the
// model with the mouse, a glowing cloud appears where you dragged, and Claude
// reads it back over the bridge: where each blob sits in engine coordinates,
// how wide it is, which selections it covers.
//
// It is drawn in 2D, into the same overlay canvas the labels use, as additive
// radial gradients. That is what gives it the soft nebula falloff. Shading it
// on the mesh instead would make a blob as coarse as the triangles under it,
// and a flat panel could not hold a gradient at all - which is exactly how
// the first attempt looked before this one replaced it.
//
// Each dab still ANCHORS to the surface: the point under the cursor is picked
// once, in 3D, and kept in file space. Every frame that anchor is projected
// back to the screen, so the cloud sticks to the model when the camera orbits
// instead of smearing across the viewport. Dabs whose surface has turned away
// fade out, so marks on the far side do not shine through the near one.
// ============================================================================
(function(){
const H=VEH.heat={};
H.radius=0.11;          // metres, on the model
H.strength=0.5;
H.mode='off';           // 'off' | 'paint' | 'erase'
H.show=true;
H.note='';              // a line the user can leave for Claude
H.marks=[];             // {p:[file xyz], n:[file normal], r:metres, w:0..1}
H.hover=null;           // brush ring position

const MAXM=1500;

// ---------------------------------------------------------------- data
H.clearAll=function(){H.marks=[];H.save();VEH.ui&&VEH.ui.heat&&VEH.ui.heat();render();};
H.clear=H.clearAll;

function key(){return 'p3d.heat.'+(VEH.path||'');}
H.save=function(){
 try{
  if(!H.marks.length&&!H.note){localStorage.removeItem(key());return;}
  localStorage.setItem(key(),JSON.stringify({note:H.note,marks:H.marks.map(m=>({
   p:m.p.map(v=>+v.toFixed(4)),n:m.n.map(v=>+v.toFixed(3)),
   r:+m.r.toFixed(4),w:+m.w.toFixed(3)}))}));
 }catch(_e){}};
H.load=function(){
 try{
  H.marks=[];H.note='';
  const raw=localStorage.getItem(key());if(!raw)return;
  const j=JSON.parse(raw);H.note=j.note||'';
  if(Array.isArray(j.marks))H.marks=j.marks.filter(m=>m&&m.p&&m.p.length===3&&m.n);
 }catch(_e){H.marks=[];}};

// ---------------------------------------------------------------- painting
function faceNormal(L,f){
 const j=L.j,pos=L.curPos;
 const ia=j.faceV[f*4],ib=j.faceV[f*4+1],ic=j.faceV[f*4+2];
 const a=[pos[ia*3],pos[ia*3+1],pos[ia*3+2]],b=[pos[ib*3],pos[ib*3+1],pos[ib*3+2]],c=[pos[ic*3],pos[ic*3+1],pos[ic*3+2]];
 const n=cross(sub3(b,a),sub3(c,a));const l=Math.hypot(n[0],n[1],n[2]);
 return l>1e-9?[n[0]/l,n[1]/l,n[2]/l]:[0,1,0];}

H.add=function(pFile,nFile,r,w){
 // a dab close to the previous one just brightens it, so holding still does
 // not pile up hundreds of marks on one spot
 const last=H.marks[H.marks.length-1];
 if(last){const d=Math.hypot(last.p[0]-pFile[0],last.p[1]-pFile[1],last.p[2]-pFile[2]);
  if(d<r*0.3){last.w=Math.min(1,last.w+w*0.45);return last;}}
 const m={p:pFile,n:nFile,r:r,w:Math.min(1,w)};
 H.marks.push(m);
 if(H.marks.length>MAXM)H.marks.shift();
 return m;};

H.eraseAt=function(pFile,r){
 const before=H.marks.length;
 H.marks=H.marks.filter(m=>Math.hypot(m.p[0]-pFile[0],m.p[1]-pFile[1],m.p[2]-pFile[2])>r);
 return before-H.marks.length;};

H.strokeAt=function(e,erase){
 const hit=VEH.pick(e);
 if(!hit||hit.kind!=='face')return false;
 const p=[-hit.p[0],hit.p[1],hit.p[2]];          // pick returns display space
 if(erase)return H.eraseAt(p,H.radius)>0;
 H.add(p,faceNormal(hit.L,hit.f),H.radius,H.strength);
 return true;};

// ---------------------------------------------------------------- colour
// A nebula rather than a thermal camera: indigo at the thin edge, through
// violet and magenta, to a hot pink-white core.
H.ramp=function(v){
 const t=v<0?0:(v>1?1:v);
 const stops=[[0.16,0.10,0.48],[0.31,0.14,0.78],[0.55,0.22,0.92],
              [0.85,0.35,0.93],[1.00,0.70,0.97]];
 const x=t*(stops.length-1),i=Math.min(stops.length-2,Math.floor(x)),f=x-i;
 const e=f*f*(3-2*f);
 const a=stops[i],b=stops[i+1];
 return [a[0]+(b[0]-a[0])*e,a[1]+(b[1]-a[1])*e,a[2]+(b[2]-a[2])*e];};
function rgba(c,a){return 'rgba('+Math.round(c[0]*255)+','+Math.round(c[1]*255)+','+Math.round(c[2]*255)+','+a.toFixed(3)+')';}

// ---------------------------------------------------------------- 2D pass
// Called from the overlay pass, before the labels.
H.paint2d=function(ctx,cv){
 if(!VEH.active)return;
 const dpr=cv.width/Math.max(1,innerWidth);
 if(H.show&&H.marks.length){
  const mvp=VEH.mvp();
  let eye=null;
  try{eye=VEH.engToDisp(VEH.cameraGet().eye);}catch(_e){}
  ctx.save();
  ctx.globalCompositeOperation='lighter';      // additive, so clouds bloom
  for(const m of H.marks){
   const disp=VEH.fileToDisp(m.p);
   const sp=VEH.project(disp,mvp);
   if(!sp)continue;
   // screen radius: project a point one radius to the side of the anchor
   let rp=0;
   for(const off of [[m.r,0,0],[0,m.r,0],[0,0,m.r]]){
    const q=VEH.project(VEH.fileToDisp([m.p[0]+off[0],m.p[1]+off[1],m.p[2]+off[2]]),mvp);
    if(q)rp=Math.max(rp,Math.hypot(q[0]-sp[0],q[1]-sp[1]));}
   rp=Math.max(7,rp)*dpr;
   const x=sp[0]*dpr,y=sp[1]*dpr;
   if(x<-rp||y<-rp||x>cv.width+rp||y>cv.height+rp)continue;
   // fade what has turned away from the camera
   let face=1;
   if(eye){
    const v=[eye[0]-disp[0],eye[1]-disp[1],eye[2]-disp[2]];
    const l=Math.hypot(v[0],v[1],v[2])||1;
    const nd=[-m.n[0],m.n[1],m.n[2]];                 // file normal -> display
    const d=(v[0]*nd[0]+v[1]*nd[1]+v[2]*nd[2])/l;
    face=d<=0?0:Math.min(1,d*2.4);}
   if(face<=0.02)continue;
   const c=H.ramp(m.w);
   const a=Math.pow(m.w,0.7)*0.42*face;
   const g=ctx.createRadialGradient(x,y,0,x,y,rp);
   g.addColorStop(0,rgba(c,a));
   g.addColorStop(0.42,rgba(c,a*0.40));
   g.addColorStop(1,rgba(c,0));
   ctx.fillStyle=g;
   ctx.beginPath();ctx.arc(x,y,rp,0,6.2832);ctx.fill();}
  ctx.restore();}
 // brush ring, so the size is visible before pressing
 if(H.mode!=='off'&&H.hover){
  ctx.save();
  ctx.strokeStyle=H.mode==='erase'?'rgba(255,150,180,.8)':'rgba(200,160,255,.85)';
  ctx.lineWidth=1.25*dpr;ctx.setLineDash([5*dpr,4*dpr]);
  ctx.beginPath();ctx.arc(H.hover.x*dpr,H.hover.y*dpr,Math.max(7,H.hover.r)*dpr,0,6.2832);ctx.stroke();
  ctx.restore();}};

// ---------------------------------------------------------------- report
// What Claude reads. Coordinates come out in the UI space so they can be
// pasted straight into `cam look`.
H.report=function(){
 const out={note:H.note||null,marks:H.marks.length,space:VEH.view.space,blobs:[]};
 if(!H.marks.length)return out;
 const L=VEH.lods[VEH.activeLod];
 const used=new Uint8Array(H.marks.length);
 const order=H.marks.map((m,i)=>i).sort((a,b)=>H.marks[b].w-H.marks[a].w);
 for(const seed of order){
  if(used[seed])continue;
  const s=H.marks[seed];const R0=s.r*2.4;
  let n=0,w=0,cx=0,cy=0,cz=0,far=0,peak=0,rad=0;
  for(let i=0;i<H.marks.length;i++){
   if(used[i])continue;
   const m=H.marks[i];
   const d=Math.hypot(m.p[0]-s.p[0],m.p[1]-s.p[1],m.p[2]-s.p[2]);
   if(d>R0)continue;
   used[i]=1;n++;w+=m.w;cx+=m.p[0]*m.w;cy+=m.p[1]*m.w;cz+=m.p[2]*m.w;
   if(d>far)far=d;if(m.w>peak)peak=m.w;if(m.r>rad)rad=m.r;}
  if(!n)continue;
  const cf=[cx/w,cy/w,cz/w];
  const reach=far+rad;
  const sels=[];
  if(L&&L.npts){
   const pos=L.curPos;
   for(const nm of L.selNames){
    if(/^proxy:/i.test(nm))continue;
    const sel=VEH.selOf(L,nm);if(!sel||!sel.p.length)continue;
    let hit=0;
    for(const i of sel.p){
     const dx=pos[i*3]-cf[0],dy=pos[i*3+1]-cf[1],dz=pos[i*3+2]-cf[2];
     if(dx*dx+dy*dy+dz*dz<=reach*reach)hit++;}
    if(hit)sels.push({name:nm,points:hit,ofSel:+(hit/sel.p.length).toFixed(3)});}
   // the selection that is MOSTLY inside the blob names the spot better than
   // the body-wide one that merely overlaps it
   sels.sort((a,b)=>b.ofSel-a.ofSel);}
  out.blobs.push({at:VEH.fileToUser(cf).map(v=>+v.toFixed(4)),
   radius:+reach.toFixed(3),dabs:n,peak:+peak.toFixed(2),
   selections:sels.slice(0,6)});}
 out.blobs.sort((a,b)=>b.dabs*b.peak-a.dabs*a.peak);
 return out;};

// ---------------------------------------------------------------- input
(function(){
 const c=document.getElementById('gl');if(!c)return;
 let painting=false;
 const armed=()=>VEH.active&&H.mode!=='off';
 const erasing=(e)=>H.mode==='erase'||e.altKey||e.ctrlKey;
 function ring(e){
  // screen size of the brush, measured at the point under the cursor
  const hit=VEH.pick(e);
  let r=40;
  if(hit&&hit.kind==='face'){
   const mvp=VEH.mvp();
   const p=[-hit.p[0],hit.p[1],hit.p[2]];
   const sp=VEH.project(VEH.fileToDisp(p),mvp);
   if(sp){r=0;for(const off of [[H.radius,0,0],[0,H.radius,0],[0,0,H.radius]]){
    const q=VEH.project(VEH.fileToDisp([p[0]+off[0],p[1]+off[1],p[2]+off[2]]),mvp);
    if(q)r=Math.max(r,Math.hypot(q[0]-sp[0],q[1]-sp[1]));}}}
  H.hover={x:e.clientX,y:e.clientY,r:r};}
 c.addEventListener('pointerdown',(e)=>{
  if(!armed()||e.button!==0)return;
  e.stopPropagation();e.preventDefault();
  painting=true;try{c.setPointerCapture(e.pointerId);}catch(_e){}
  if(H.strokeAt(e,erasing(e)))render();},true);
 c.addEventListener('pointermove',(e)=>{
  if(!armed()){if(H.hover){H.hover=null;render();}return;}
  ring(e);
  if(painting){e.stopPropagation();e.preventDefault();H.strokeAt(e,erasing(e));}
  render();},true);
 const stop=()=>{if(!painting)return;painting=false;H.save();VEH.ui&&VEH.ui.heat&&VEH.ui.heat();};
 c.addEventListener('pointerup',stop,true);
 c.addEventListener('pointercancel',stop,true);
 c.addEventListener('pointerleave',()=>{if(H.hover){H.hover=null;render();}},true);
 c.addEventListener('wheel',(e)=>{
  if(!armed()||!e.shiftKey)return;
  e.stopPropagation();e.preventDefault();
  H.radius=Math.max(0.01,Math.min(3,H.radius*(e.deltaY>0?1.12:0.893)));
  VEH.ui&&VEH.ui.heat&&VEH.ui.heat();render();},true);
})();
})();
