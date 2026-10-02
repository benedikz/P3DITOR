// ============================================================================
// P3DITOR vehicle mode - livery editor ("Polep").
//
// A livery is a stack of layers over one texture sheet (the body atlas), the
// way an image editor stacks them, except that every tool works on the MODEL:
//   paint  raster layers in the sheet's own UV space - brush and eraser
//   text   lettering in any installed font, pinned to the surface
//   image  a picture (an emblem) pinned the same way
// Everything is drawn on the GPU straight into the sheet. What makes that work
// is a position map: the target faces (the car and its door / hood / tailgate
// proxies, in their rest pose) rendered in UV space, so every texel knows the
// point of the body it lands on and that point's normal. A brush dab is then
// "every texel within r of this 3D point", which runs across UV seams, door
// gaps and islands without the brush ever knowing they exist; text and images
// are projected onto that same map from a frame on the surface (anchor,
// normal, up), so they read the right way from outside on either flank.
//
// Strokes go through a stroke buffer (coverage max-blended per stroke, the
// layer rebuilt from its pre-stroke copy), so opacity works per stroke like
// in an image editor instead of piling up dab on dab. Text and image layers
// keep a mask in their own space: the eraser cuts them, the brush brings back
// what was cut.
//
// Layers are premultiplied on the GPU; PNGs on disk are straight alpha. The
// composite of all layers is exported for the bake (composite.png), which
// lays the rust and dirt back over it.
//
// Spaces: GPU work is in display space (VEH: x mirrored file space, right
// handed), the project file stores FILE space like the .p3d does.
// ============================================================================
(function(){
const LV=VEH.liv={proj:null,tool:'off',show:'live',ready:false,dirty:false,
 brush:{size:0.04,hard:0.85,opacity:1,color:'#00805c',mirror:false},
 active:null,undo:[],redo:[],hover:null,status:''};
const D2F=VEH.dispToFile,F2D=VEH.fileToDisp;
const TOOLS=[['off','kamera','myš ovládá kameru'],['brush','štětec','B: maluje do vrstvy, na textu vrací smazané, s Altem maže'],
 ['erase','guma','R: maže z vrstvy, z textu i obrázku'],['move','posun','V: táhni text nebo obrázek po povrchu, Shift+kolečko točí, Ctrl+kolečko mění velikost'],
 ['text','text','T: klikni na model a napiš'],['image','obrázek','I: klikni na model a vlož obrázek']];
const STRETCH=[[50,'ultra-condensed'],[62.5,'extra-condensed'],[75,'condensed'],[87.5,'semi-condensed'],[100,'normal'],
 [112.5,'semi-expanded'],[125,'expanded'],[150,'extra-expanded'],[200,'ultra-expanded']];
const UNDO_BYTES=320e6;

// ---------------------------------------------------------------- GL plumbing
let G=null;            // GPU state, built lazily
function ext(n){const e=gl.getExtension(n);if(!e)throw new Error('WebGL rozšíření '+n+' chybí');return e;}
function shader(type,src){const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);
 if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw new Error('shader: '+gl.getShaderInfoLog(s));return s;}
function program(vs,fs){const p=gl.createProgram();gl.attachShader(p,shader(gl.VERTEX_SHADER,vs));gl.attachShader(p,shader(gl.FRAGMENT_SHADER,fs));
 gl.linkProgram(p);if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw new Error(gl.getProgramInfoLog(p));
 const u={},a={};const nu=gl.getProgramParameter(p,gl.ACTIVE_UNIFORMS);
 for(let i=0;i<nu;i++){const inf=gl.getActiveUniform(p,i);u[inf.name.replace(/\[0\]$/,'')]=gl.getUniformLocation(p,inf.name);}
 const na=gl.getProgramParameter(p,gl.ACTIVE_ATTRIBUTES);
 for(let i=0;i<na;i++){const inf=gl.getActiveAttrib(p,i);a[inf.name]=gl.getAttribLocation(p,inf.name);}
 return {p,u,a};}
const HP='#ifdef GL_FRAGMENT_PRECISION_HIGH\nprecision highp float;\n#else\nprecision mediump float;\n#endif\n';
const VQ='attribute vec2 q;varying vec2 vUV;void main(){vUV=q*0.5+0.5;gl_Position=vec4(q,0.0,1.0);}';
function tex(w,h,type,filter,mips){const t=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,t);
 gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,w,h,0,gl.RGBA,type||gl.UNSIGNED_BYTE,null);
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,mips?gl.LINEAR_MIPMAP_LINEAR:(filter||gl.LINEAR));
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,filter||gl.LINEAR);
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
 return t;}
function fbo(t){const f=gl.createFramebuffer();gl.bindFramebuffer(gl.FRAMEBUFFER,f);
 gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,t,0);
 const st=gl.checkFramebufferStatus(gl.FRAMEBUFFER);gl.bindFramebuffer(gl.FRAMEBUFFER,null);
 if(st!==gl.FRAMEBUFFER_COMPLETE)throw new Error('framebuffer '+st);return f;}
function target(f,w,h){gl.bindFramebuffer(gl.FRAMEBUFFER,f);gl.viewport(0,0,w,h);}
function done(){gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.disable(gl.SCISSOR_TEST);gl.disable(gl.BLEND);
 if(G&&G.minmax)gl.blendEquation(gl.FUNC_ADD);gl.viewport(0,0,cv.width,cv.height);gl.enable(gl.DEPTH_TEST);}
function quad(pr){gl.bindBuffer(gl.ARRAY_BUFFER,G.quad);gl.enableVertexAttribArray(pr.a.q);gl.vertexAttribPointer(pr.a.q,2,gl.FLOAT,false,8,0);
 gl.drawArrays(gl.TRIANGLES,0,6);gl.disableVertexAttribArray(pr.a.q);}
function bindT(unit,t){gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(gl.TEXTURE_2D,t);}
const pow2=v=>{let p=1;while(p<v)p*=2;return p;};

function initGL(){
 if(G)return G;
 ext('OES_texture_float');ext('OES_texture_float_linear');ext('WEBGL_color_buffer_float');
 const mm=gl.getExtension('EXT_blend_minmax');
 G={S:Math.min(4096,VEH.texCap()),P:0,minmax:mm};
 G.P=Math.min(2048,G.S);                        // position map: float, 2048 is 2.8 mm on a car
 if(mm){gl.MAX_=mm.MAX_EXT;gl.MIN_=mm.MIN_EXT;}
 G.quad=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,G.quad);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,1,1,-1,-1,1,1,-1,1]),gl.STATIC_DRAW);
 G.uvBuf=gl.createBuffer();G.rectBuf=gl.createBuffer();
 // target faces in UV space -> position (w=1) or normal
 G.pUV=program(`attribute vec2 uv;attribute vec3 p;attribute vec3 n;varying vec3 vP;varying vec3 vN;
  void main(){vP=p;vN=n;gl_Position=vec4(uv*2.0-1.0,0.0,1.0);}`,HP+`varying vec3 vP;varying vec3 vN;uniform int which;
  void main(){gl_FragColor=which==0?vec4(vP,1.0):vec4(normalize(vN),1.0);}`);
 // one pixel of padding round every island: empty texels take a neighbour (w drops to 0.5)
 G.pDil=program(VQ,HP+`varying vec2 vUV;uniform sampler2D src;uniform sampler2D val;uniform vec2 px;uniform int isPos;
  vec4 pick(vec2 o){return texture2D(val,vUV+o*px);}
  void main(){vec4 c=texture2D(src,vUV);if(texture2D(val,vUV).w>0.25){gl_FragColor=c;return;}
   vec2 o[8];o[0]=vec2(1,0);o[1]=vec2(-1,0);o[2]=vec2(0,1);o[3]=vec2(0,-1);o[4]=vec2(1,1);o[5]=vec2(-1,-1);o[6]=vec2(1,-1);o[7]=vec2(-1,1);
   for(int i=0;i<8;i++){if(pick(o[i]).w>0.25){vec4 s=texture2D(src,vUV+o[i]*px);gl_FragColor=isPos==1?vec4(s.xyz,0.5):s;return;}}
   gl_FragColor=vec4(0.0);}`);
 // brush coverage into the stroke buffer (max-blended)
 G.pDab=program(VQ,HP+`varying vec2 vUV;uniform sampler2D pos;uniform sampler2D nrm;
  uniform vec3 B;uniform vec3 Bn;uniform float R;uniform float hard;uniform float aa;
  void main(){vec4 P=texture2D(pos,vUV);if(P.w<0.25)discard;
   vec3 N=normalize(texture2D(nrm,vUV).xyz);if(dot(N,Bn)<0.2)discard;
   float d=distance(P.xyz,B);float inner=min(R*hard,R-aa);
   float a=1.0-smoothstep(inner,R,d);if(a<=0.0)discard;gl_FragColor=vec4(a);}`);
 // layer = pre-stroke copy combined with the stroke buffer
 G.pApply=program(VQ,HP+`varying vec2 vUV;uniform sampler2D base;uniform sampler2D strokeT;uniform vec3 col;uniform float op;uniform int erase;
  void main(){vec4 b=texture2D(base,vUV);float m=texture2D(strokeT,vUV).a*op;
   gl_FragColor=erase==1?b*(1.0-m):vec4(col*m,m)+b*(1.0-m);}`);
 // copy (with opacity) - layers into the composite, textures into backups
 G.pCopy=program(VQ,HP+`varying vec2 vUV;uniform sampler2D src;uniform float op;void main(){gl_FragColor=texture2D(src,vUV)*op;}`);
 // a text / image decal projected from its frame onto the position map
 G.pDecal=program(VQ,HP+`varying vec2 vUV;uniform sampler2D pos;uniform sampler2D nrm;uniform sampler2D img;uniform sampler2D mask;
  uniform vec3 P;uniform vec3 Rv;uniform vec3 Uv;uniform vec3 Nv;uniform vec2 size;uniform vec2 uvs;uniform float depth;uniform float op;uniform int hasMask;
  void main(){vec4 X=texture2D(pos,vUV);if(X.w<0.25)discard;
   vec3 N=normalize(texture2D(nrm,vUV).xyz);if(dot(N,Nv)<0.25)discard;
   vec3 q=X.xyz-P;if(abs(dot(q,Nv))>depth)discard;
   float u=dot(q,Rv)/size.x+0.5;float v=0.5-dot(q,Uv)/size.y;
   if(u<0.0||u>1.0||v<0.0||v>1.0)discard;
   vec2 tc=vec2(u,v)*uvs;vec4 c=texture2D(img,tc);
   if(hasMask==1)c*=1.0-texture2D(mask,tc).a;
   gl_FragColor=c*op;}`);
 // brush coverage on a decal's own mask, in the decal's plane (into its stroke buffer)
 G.pMask=program(VQ,HP+`varying vec2 vUV;uniform vec2 uvs;uniform vec2 size;uniform vec2 C;uniform float R;uniform float hard;uniform float aa;
  void main(){vec2 uv=vUV/uvs;if(uv.x>1.0||uv.y>1.0)discard;
   vec2 m=vec2((uv.x-0.5)*size.x,(0.5-uv.y)*size.y);float d=distance(m,C);
   float a=1.0-smoothstep(min(R*hard,R-aa),R,d);if(a<=0.0)discard;gl_FragColor=vec4(a);}`);
 // mask = pre-stroke mask with the stroke: the eraser adds to it, the brush takes it back
 G.pMaskApply=program(VQ,HP+`varying vec2 vUV;uniform sampler2D base;uniform sampler2D strokeT;uniform float op;uniform int erase;
  void main(){float b=texture2D(base,vUV).a;float m=texture2D(strokeT,vUV).a*op;
   gl_FragColor=vec4(erase==1?b+(1.0-b)*m:b*(1.0-m));}`);
 G.comp=tex(G.S,G.S,gl.UNSIGNED_BYTE,gl.LINEAR,true);G.compFb=fbo(G.comp);
 G.stroke=tex(G.S,G.S);G.strokeFb=fbo(G.stroke);
 G.back=tex(G.S,G.S);G.backFb=fbo(G.back);
 for(const k of ['posA','posB','nrmA','nrmB']){G[k]=tex(G.P,G.P,gl.FLOAT,gl.LINEAR);G[k+'Fb']=fbo(G[k]);}
 done();return G;}

// ---------------------------------------------------------------- geometry
// Every triangle of the visual LOD and its proxies, rest pose and current
// pose, so the brush can be aimed at what is drawn and still paint where
// the part sits when closed.
LV.geo=null;
function visLod(){return VEH.lods.find(L=>L.cat==='visual'&&L.npts)||null;}
function matchTarget(t){const p=LV.proj;if(!p||!t)return false;
 if(!LV._re||LV._reSrc!==p.target.match){LV._re=new RegExp(p.target.match,'i');LV._reSrc=p.target.match;}
 return LV._re.test(t);}
function proxyModelMat(fr){const o=F2D(fr.o),x=F2D(fr.x),y=F2D(fr.y),z=F2D(fr.z);
 return VEH.m4.fromFrame(o,[-x[0],-x[1],-x[2]],y,z);}
function buildGeo(){
 const M=visLod();if(!M)return null;
 const parts=[{L:M,rest:null,cur:null}],ident=[M];
 for(const p of M.proxies||[]){const e=VEH.proxyModel(p.path);
  if(e.loading)return 'wait';ident.push(e);if(!e.lods)continue;
  const PL=e.lods.find(L=>L.cat==='visual')||e.lods[0];if(!PL||!PL.npts)continue;
  parts.push({L:PL,rest:proxyModelMat(VEH.proxyFrame({curPos:M.basePos},p)),cur:proxyModelMat(VEH.proxyFrame(M,p)),e:e});}
 const rest=[],cur=[],nrm=[],uv=[],tgt=[];
 for(const pt of parts){const L=pt.L,j=L.j;
  const hidden=new Set();for(const n of L.selNames)if(/^proxy:/i.test(n))for(const f of j.sels[n].f)hidden.add(f);
  const T=(m,pos,i)=>{const d=[-pos[i*3],pos[i*3+1],pos[i*3+2]];return m?VEH.m4.apply(m,d):d;};
  const Nn=(m,i)=>{const k=i*3;if(i<0||k+2>=j.normals.length)return null;const d=[-j.normals[k],j.normals[k+1],j.normals[k+2]];return m?VEH.m4.applyDir(m,d):d;};
  for(let f=0;f<L.nfaces;f++){const nv=j.faceNV[f];if(nv<3||hidden.has(f))continue;
   const isT=matchTarget(j.textures[j.faceTex[f]]||'')?1:0;
   const tris=nv>=4?[[0,1,2],[0,2,3]]:[[0,1,2]];
   for(const t of tris){
    const vi=t.map(k=>j.faceV[f*4+k]),ni=t.map(k=>j.faceN[f*4+k]);
    const a=T(pt.rest,L.basePos,vi[0]),b=T(pt.rest,L.basePos,vi[1]),c=T(pt.rest,L.basePos,vi[2]);
    const gn=norm3(cross(sub3(b,a),sub3(c,a)));
    rest.push(...a,...b,...c);
    cur.push(...T(pt.cur,L.curPos,vi[0]),...T(pt.cur,L.curPos,vi[1]),...T(pt.cur,L.curPos,vi[2]));
    // stored normals face into the body here (the mesh shader flips them per side); the
    // face's own cross product points out, so it decides which way each normal goes
    for(let k=0;k<3;k++){let n=Nn(pt.rest,ni[k]);if(!n||!isFinite(n[0])||Math.hypot(...n)<1e-6)n=gn;
     if(dot3(n,gn)<0)n=[-n[0],-n[1],-n[2]];nrm.push(...norm3(n));}
    for(const k of t)uv.push(j.faceUV[f*8+k*2],j.faceUV[f*8+k*2+1]);
    tgt.push(isT);}}}
 const g={rest:new Float32Array(rest),cur:new Float32Array(cur),nrm:new Float32Array(nrm),uv:new Float32Array(uv),tgt:new Uint8Array(tgt),n:tgt.length,ident};
 // target triangles: bounds (rest, display space) and UV rects, plus a grid to find them fast
 const CELL=0.06,grid=new Map();g.cell=CELL;g.grid=grid;
 g.bb=new Float32Array(g.n*6);g.uvr=new Float32Array(g.n*4);
 for(let i=0;i<g.n;i++){if(!g.tgt[i])continue;
  const r=g.rest,o=i*9;
  const mn=[Math.min(r[o],r[o+3],r[o+6]),Math.min(r[o+1],r[o+4],r[o+7]),Math.min(r[o+2],r[o+5],r[o+8])];
  const mx=[Math.max(r[o],r[o+3],r[o+6]),Math.max(r[o+1],r[o+4],r[o+7]),Math.max(r[o+2],r[o+5],r[o+8])];
  g.bb.set([...mn,...mx],i*6);
  const u=g.uv,q=i*6;g.uvr.set([Math.min(u[q],u[q+2],u[q+4]),Math.min(u[q+1],u[q+3],u[q+5]),Math.max(u[q],u[q+2],u[q+4]),Math.max(u[q+1],u[q+3],u[q+5])],i*4);
  for(let x=Math.floor(mn[0]/CELL);x<=Math.floor(mx[0]/CELL);x++)for(let y=Math.floor(mn[1]/CELL);y<=Math.floor(mx[1]/CELL);y++)for(let z=Math.floor(mn[2]/CELL);z<=Math.floor(mx[2]/CELL);z++){
   const k=x+','+y+','+z;let a=grid.get(k);if(!a){a=[];grid.set(k,a);}a.push(i);}}
 return g;}
function trisNear(p,r){const g=LV.geo,C=g.cell,out=new Set();
 for(let x=Math.floor((p[0]-r)/C);x<=Math.floor((p[0]+r)/C);x++)for(let y=Math.floor((p[1]-r)/C);y<=Math.floor((p[1]+r)/C);y++)for(let z=Math.floor((p[2]-r)/C);z<=Math.floor((p[2]+r)/C);z++){
  const a=g.grid.get(x+','+y+','+z);if(!a)continue;
  for(const i of a){const b=g.bb,o=i*6;
   if(p[0]+r<b[o]||p[0]-r>b[o+3]||p[1]+r<b[o+1]||p[1]-r>b[o+4]||p[2]+r<b[o+2]||p[2]-r>b[o+5])continue;out.add(i);}}
 return [...out];}

// the position / normal maps: target triangles rasterised in UV space, then padded
function bakeMaps(){
 const g=LV.geo,Gs=initGL();
 const verts=[];for(let i=0;i<g.n;i++){if(!g.tgt[i])continue;
  for(let k=0;k<3;k++)verts.push(g.uv[i*6+k*2],g.uv[i*6+k*2+1],g.rest[i*9+k*3],g.rest[i*9+k*3+1],g.rest[i*9+k*3+2],g.nrm[i*9+k*3],g.nrm[i*9+k*3+1],g.nrm[i*9+k*3+2]);}
 const pr=Gs.pUV;gl.useProgram(pr.p);gl.disable(gl.DEPTH_TEST);gl.disable(gl.BLEND);gl.disable(gl.CULL_FACE);
 gl.bindBuffer(gl.ARRAY_BUFFER,Gs.uvBuf);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(verts),gl.STATIC_DRAW);
 gl.enableVertexAttribArray(pr.a.uv);gl.vertexAttribPointer(pr.a.uv,2,gl.FLOAT,false,32,0);
 gl.enableVertexAttribArray(pr.a.p);gl.vertexAttribPointer(pr.a.p,3,gl.FLOAT,false,32,8);
 gl.enableVertexAttribArray(pr.a.n);gl.vertexAttribPointer(pr.a.n,3,gl.FLOAT,false,32,20);
 for(const [w,fb] of [[0,Gs.posAFb],[1,Gs.nrmAFb]]){target(fb,Gs.P,Gs.P);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
  gl.uniform1i(pr.u.which,w);gl.drawArrays(gl.TRIANGLES,0,verts.length/8);}
 for(const k of ['uv','p','n'])gl.disableVertexAttribArray(pr.a[k]);
 // pad 6 texels (1.7 cm): bilinear and mip lookups at island edges then read the island
 const d=Gs.pDil;gl.useProgram(d.p);gl.uniform2f(d.u.px,1/Gs.P,1/Gs.P);gl.uniform1i(d.u.src,0);gl.uniform1i(d.u.val,1);
 let pos=['posA','posB'],nrm=['nrmA','nrmB'];
 for(let it=0;it<6;it++){
  target(Gs[nrm[1]+'Fb'],Gs.P,Gs.P);bindT(0,Gs[nrm[0]]);bindT(1,Gs[pos[0]]);gl.uniform1i(d.u.isPos,0);quad(d);
  target(Gs[pos[1]+'Fb'],Gs.P,Gs.P);bindT(0,Gs[pos[0]]);bindT(1,Gs[pos[0]]);gl.uniform1i(d.u.isPos,1);quad(d);
  pos=[pos[1],pos[0]];nrm=[nrm[1],nrm[0]];}
 Gs.pos=Gs[pos[0]];Gs.nrm=Gs[nrm[0]];
 done();}

// ---------------------------------------------------------------- picking
// Nearest triangle along the mouse ray, current pose; a hit on a target face
// also gives the rest-pose point, its smooth normal and its UV.
LV.pick=function(e){
 const g=LV.geo;if(!g)return null;
 const r=ray(e),o=r.o,d=r.d,c=g.cur;let best=-1,bt=1e9,bu=0,bv=0;
 for(let i=0;i<g.n;i++){const k=i*9;
  const e1x=c[k+3]-c[k],e1y=c[k+4]-c[k+1],e1z=c[k+5]-c[k+2],e2x=c[k+6]-c[k],e2y=c[k+7]-c[k+1],e2z=c[k+8]-c[k+2];
  const px=d[1]*e2z-d[2]*e2y,py=d[2]*e2x-d[0]*e2z,pz=d[0]*e2y-d[1]*e2x;const det=e1x*px+e1y*py+e1z*pz;
  if(det>-1e-12&&det<1e-12)continue;const inv=1/det;
  const tx=o[0]-c[k],ty=o[1]-c[k+1],tz=o[2]-c[k+2];const u=(tx*px+ty*py+tz*pz)*inv;if(u<0||u>1)continue;
  const qx=ty*e1z-tz*e1y,qy=tz*e1x-tx*e1z,qz=tx*e1y-ty*e1x;const v=(d[0]*qx+d[1]*qy+d[2]*qz)*inv;if(v<0||u+v>1)continue;
  const t=(e2x*qx+e2y*qy+e2z*qz)*inv;if(t>1e-4&&t<bt){bt=t;best=i;bu=u;bv=v;}}
 if(best<0)return null;
 const w0=1-bu-bv,i=best,R=g.rest,N=g.nrm,U=g.uv;
 const lerp3=(A)=>[A[i*9]*w0+A[i*9+3]*bu+A[i*9+6]*bv,A[i*9+1]*w0+A[i*9+4]*bu+A[i*9+7]*bv,A[i*9+2]*w0+A[i*9+5]*bu+A[i*9+8]*bv];
 return {tri:i,t:bt,target:!!g.tgt[i],p:lerp3(R),cur:lerp3(g.cur),n:norm3(lerp3(N)),
  uv:[U[i*6]*w0+U[i*6+2]*bu+U[i*6+4]*bv,U[i*6+1]*w0+U[i*6+3]*bu+U[i*6+5]*bv]};};
// area-weighted normal of the target faces within r of p (a decal sits on the
// average of its footprint, not on whatever facet the cursor is over)
function avgNormal(p,r,fallback){const g=LV.geo;let s=[0,0,0];
 for(const i of trisNear(p,r)){const o=i*9,R=g.rest;
  const a=[R[o],R[o+1],R[o+2]],b=[R[o+3],R[o+4],R[o+5]],c=[R[o+6],R[o+7],R[o+8]];
  const cen=[(a[0]+b[0]+c[0])/3,(a[1]+b[1]+c[1])/3,(a[2]+b[2]+c[2])/3];
  const dd=Math.hypot(cen[0]-p[0],cen[1]-p[1],cen[2]-p[2]);if(dd>r)continue;
  const n=[g.nrm[o]+g.nrm[o+3]+g.nrm[o+6],g.nrm[o+1]+g.nrm[o+4]+g.nrm[o+7],g.nrm[o+2]+g.nrm[o+5]+g.nrm[o+8]];
  const ar=Math.hypot(...cross(sub3(b,a),sub3(c,a)))*0.5*(1-dd/r*0.5);
  if(fallback&&dot3(norm3(n),fallback)<0.3)continue;      // the other side of a thin part
  s=[s[0]+n[0]*ar,s[1]+n[1]*ar,s[2]+n[2]*ar];}
 const l=Math.hypot(...s);return l>1e-9?[s[0]/l,s[1]/l,s[2]/l]:fallback;}

// ---------------------------------------------------------------- layers
let uid=0;
const newId=(p)=>(p||'l')+Date.now().toString(36)+(uid++).toString(36);
LV.layer=id=>LV.proj&&LV.proj.layers.find(l=>l.id===id)||null;
LV.activeLayer=()=>LV.layer(LV.active);
function gpuLayer(Ly){
 const Gs=initGL();
 if(Ly.type==='paint'&&!Ly._tex){Ly._tex=tex(Gs.S,Gs.S);Ly._fb=fbo(Ly._tex);target(Ly._fb,Gs.S,Gs.S);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);done();}
 return Ly;}
function loadImg(url){return new Promise((res,rej)=>{const im=new Image();im.onload=()=>res(im);im.onerror=()=>rej(new Error('obrázek se nenačetl: '+url));im.src=url;});}
async function loadPaint(Ly){
 gpuLayer(Ly);if(!Ly.file)return;
 const im=await loadImg('/api/livery/img?path='+encodeURIComponent(projAbs(Ly.file))+'&t='+Date.now());
 let src=im;if(im.width!==G.S){const c=document.createElement('canvas');c.width=c.height=G.S;c.getContext('2d').drawImage(im,0,0,G.S,G.S);src=c;}
 gl.bindTexture(gl.TEXTURE_2D,Ly._tex);gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true);gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,false);
 gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,src);gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,false);}
function projAbs(rel){if(/^[a-z]:[\\/]/i.test(rel))return rel;return LV.projDir+'\\'+rel.replace(/\//g,'\\');}

// ---- decal frame (display space) of a text / image layer, optionally mirrored to the other flank
function frameOf(Ly,mirror){
 const a=Ly.anchor;let p=a.p,n=a.n,up=a.up;
 if(mirror){p=[-p[0],p[1],p[2]];n=[-n[0],n[1],n[2]];up=[-up[0],up[1],up[2]];}
 const P=F2D(p),N=norm3(F2D(n));let U=F2D(up);
 U=sub3(U,VEH.v3.scale(N,dot3(U,N)));if(Math.hypot(...U)<1e-6)U=Math.abs(N[1])<0.9?[0,1,0]:[0,0,1];U=norm3(U);
 let R=norm3(cross(U,N));
 const t=(Ly.rot||0)*Math.PI/180,c=Math.cos(t),s=Math.sin(t);
 const R2=[R[0]*c+U[0]*s,R[1]*c+U[1]*s,R[2]*c+U[2]*s],U2=[U[0]*c-R[0]*s,U[1]*c-R[1]*s,U[2]*c-R[2]*s];
 return {P,N,R:R2,U:U2};}

// ---- fonts
const FONTS={list:null,faces:new Map()};
LV.fonts=async function(){if(FONTS.list)return FONTS.list;const j=await VEH.api.json('/api/fonts');FONTS.list=j.fonts;return FONTS.list;};
function faceAlias(f){return 'p3dlv_'+(f.file+'#'+(f.index||0)).replace(/[^a-z0-9]/gi,'_').slice(-60);}
async function ensureFace(fd){
 const key=faceAlias(fd);let e=FONTS.faces.get(key);
 if(e)return e.p;
 const list=await LV.fonts();const fam=list.find(x=>x.family===fd.family);
 const face=(fam&&fam.faces.find(x=>x.file===fd.file&&(x.index||0)===(fd.index||0)))||null;
 const desc={};
 const ax=k=>face&&face.axes.find(a=>a.tag===k);
 if(ax('wght'))desc.weight=ax('wght').min+' '+ax('wght').max;else if(face)desc.weight=String(face.weight);
 if(ax('wdth'))desc.stretch=ax('wdth').min+'% '+ax('wdth').max+'%';
 desc.style=face&&face.italic?'italic':'normal';
 const ff=new FontFace(key,'url(/api/font?file='+encodeURIComponent(fd.file)+'&index='+(fd.index||0)+')',desc);
 const p=ff.load().then(()=>{document.fonts.add(ff);return face;});
 FONTS.faces.set(key,{p});return p;}
function stretchKw(pct){let best=STRETCH[4];for(const s of STRETCH)if(Math.abs(s[0]-pct)<Math.abs(best[0]-pct))best=s;return best[1];}
function setFont(ctx,fd,px){ctx.font=(fd.italic?'italic ':'')+Math.round(fd.weight||400)+' '+px.toFixed(2)+'px "'+faceAlias(fd)+'"';
 if('fontStretch' in ctx)ctx.fontStretch=stretchKw(fd.stretch||100);ctx.fontKerning='normal';}

// ---- decal images: text rendered to a canvas, pictures loaded; both power of two for mipmaps
async function renderText(Ly){
 await ensureFace(Ly.font);
 const cap=Math.max(0.002,Ly.size);
 const c=document.createElement('canvas'),ctx=c.getContext('2d');
 setFont(ctx,Ly.font,400);const capR=Math.max(0.2,ctx.measureText('H').actualBoundingBoxAscent/400);
 let ppm=Math.max(800,Math.min(2400,260/cap));          // >= ~2x the sheet's texel density, cap >= 260 px
 const lines=String(Ly.text||'').split('\n');
 const lay=(ppm)=>{const fpx=cap*ppm/capR;setFont(ctx,Ly.font,fpx);
  const ls=(Ly.tracking||0)/1000*fpx;if('letterSpacing' in ctx)ctx.letterSpacing=ls.toFixed(2)+'px';
  const ms=lines.map(t=>ctx.measureText(t||' '));
  const wid=ms.map((m,i)=>Math.max(0,m.width-(lines[i].length?ls:0)));
  const lead=(Ly.leading||1.4)*cap*ppm;
  const capPx=cap*ppm,blockH=capPx+lead*(lines.length-1);
  // ink above the cap line and below the last baseline (accents, descenders)
  const up=Math.max(capPx,...ms.map(m=>m.actualBoundingBoxAscent))-capPx;
  const dn=Math.max(0,...ms.map(m=>m.actualBoundingBoxDescent));
  const ol=(Ly.outline&&Ly.outline.w>0)?Ly.outline.w*ppm:0;
  const pad=Math.ceil(ol+6);
  const half=Math.max(blockH/2+up,blockH/2+dn)+pad;
  const W=Math.ceil(Math.max(...wid,1)+2*pad),H=Math.ceil(half*2);
  return {fpx,ls,wid,lead,capPx,blockH,W,H,ol,pad,half};};
 let L=lay(ppm);
 if(L.W>4096||L.H>4096){ppm*=Math.min(4096/L.W,4096/L.H)*0.98;L=lay(ppm);}
 c.width=pow2(L.W);c.height=pow2(L.H);
 setFont(ctx,Ly.font,L.fpx);if('letterSpacing' in ctx)ctx.letterSpacing=L.ls.toFixed(2)+'px';
 ctx.textBaseline='alphabetic';ctx.lineJoin='round';
 const top=L.half-L.blockH/2;          // cap line of the first line
 lines.forEach((t,i)=>{
  const w=L.wid[i];const al=Ly.align||'center';
  const x=al==='left'?L.pad:(al==='right'?L.W-L.pad-w:(L.W-w)/2);
  const y=top+L.capPx+i*L.lead;
  if(L.ol>0){ctx.strokeStyle=Ly.outline.color||'#000';ctx.lineWidth=L.ol*2;ctx.strokeText(t,x,y);}
  ctx.fillStyle=Ly.color||'#fff';ctx.fillText(t,x,y);});
 return {canvas:c,w:L.W/ppm,h:L.H/ppm,uvs:[L.W/c.width,L.H/c.height]};}
async function renderImage(Ly){
 if(!Ly.src)throw new Error('obrázek nemá zdroj');
 const url=Ly.src.startsWith('livery:')?('/api/livery/img?path='+encodeURIComponent(projAbs(Ly.src.slice(7)))):VEH.api.texUrl(Ly.src);
 const im=await loadImg(url);
 const scale=Math.min(1,2048/Math.max(im.width,im.height));
 const W=Math.round(im.width*scale),H=Math.round(im.height*scale);
 const c=document.createElement('canvas');c.width=pow2(W);c.height=pow2(H);c.getContext('2d').drawImage(im,0,0,W,H);
 const h=Math.max(0.002,Ly.size);
 return {canvas:c,w:h*(im.width/im.height)*(Ly.aspect||1),h:h,uvs:[W/c.width,H/c.height]};}
async function decalTex(Ly){
 const key=JSON.stringify(Ly.type==='text'?[Ly.text,Ly.font,Ly.size,Ly.tracking,Ly.leading,Ly.align,Ly.color,Ly.outline]:[Ly.src,Ly.size,Ly.aspect]);
 if(Ly._key===key&&Ly._img)return;
 const r=Ly.type==='text'?await renderText(Ly):await renderImage(Ly);
 if(!Ly._img)Ly._img=gl.createTexture();
 gl.bindTexture(gl.TEXTURE_2D,Ly._img);gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true);gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,false);
 gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,r.canvas);gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,false);
 gl.generateMipmap(gl.TEXTURE_2D);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
 const a=gl.getExtension('EXT_texture_filter_anisotropic');if(a)gl.texParameterf(gl.TEXTURE_2D,a.TEXTURE_MAX_ANISOTROPY_EXT,8);
 // the mask follows the image's canvas; a new size keeps what was erased, scaled
 const cw=r.canvas.width,ch=r.canvas.height;
 if(Ly._mask&&(Ly._mw!==cw||Ly._mh!==ch)){const old={t:Ly._mask,w:Ly._mw,h:Ly._mh};Ly._mask=null;resizeMask(Ly,cw,ch,old);}
 Ly._w=r.w;Ly._h=r.h;Ly._uvs=r.uvs;Ly._cw=cw;Ly._ch=ch;Ly._key=key;}
function ensureMask(Ly){if(Ly._mask)return;const Gs=initGL();
 Ly._mask=tex(Ly._cw,Ly._ch);Ly._maskFb=fbo(Ly._mask);Ly._mw=Ly._cw;Ly._mh=Ly._ch;
 target(Ly._maskFb,Ly._mw,Ly._mh);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);done();}
function resizeMask(Ly,cw,ch,old){ensureMask(Ly);
 target(Ly._maskFb,Ly._mw,Ly._mh);const pr=G.pCopy;gl.useProgram(pr.p);bindT(0,old.t);gl.uniform1i(pr.u.src,0);gl.uniform1f(pr.u.op,1);quad(pr);done();
 gl.deleteTexture(old.t);}
async function loadMask(Ly){if(!Ly.mask)return;await decalTex(Ly);ensureMask(Ly);
 const im=await loadImg('/api/livery/img?path='+encodeURIComponent(projAbs(Ly.mask))+'&t='+Date.now());
 const c=document.createElement('canvas');c.width=Ly._mw;c.height=Ly._mh;c.getContext('2d').drawImage(im,0,0,c.width,c.height);
 gl.bindTexture(gl.TEXTURE_2D,Ly._mask);gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true);
 gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,c);gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,false);}

// ---------------------------------------------------------------- composite
LV.dirtyComp=true;
function compose(rect){
 if(!LV.ready)return;const Gs=G;
 target(Gs.compFb,Gs.S,Gs.S);
 if(rect){gl.enable(gl.SCISSOR_TEST);gl.scissor(rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]);}
 gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
 gl.enable(gl.BLEND);gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);gl.disable(gl.DEPTH_TEST);
 for(const Ly of LV.proj.layers){
  if(!Ly.visible||!(Ly.opacity>0))continue;
  if(Ly.type==='paint'&&Ly._tex){const pr=Gs.pCopy;gl.useProgram(pr.p);bindT(0,Ly._tex);gl.uniform1i(pr.u.src,0);gl.uniform1f(pr.u.op,Ly.opacity);quad(pr);}
  else if((Ly.type==='text'||Ly.type==='image')&&Ly._img){
   const pr=Gs.pDecal;gl.useProgram(pr.p);
   bindT(0,Gs.pos);bindT(1,Gs.nrm);bindT(2,Ly._img);bindT(3,Ly._mask||Ly._img);
   gl.uniform1i(pr.u.pos,0);gl.uniform1i(pr.u.nrm,1);gl.uniform1i(pr.u.img,2);gl.uniform1i(pr.u.mask,3);gl.uniform1i(pr.u.hasMask,Ly._mask?1:0);
   gl.uniform2f(pr.u.size,Ly._w,Ly._h);gl.uniform2f(pr.u.uvs,Ly._uvs[0],Ly._uvs[1]);
   gl.uniform1f(pr.u.depth,Math.max(0.06,0.35*Math.max(Ly._w,Ly._h)));gl.uniform1f(pr.u.op,Ly.opacity);
   for(const m of Ly.mirror?[false,true]:[false]){const fr=frameOf(Ly,m);
    gl.uniform3fv(pr.u.P,fr.P);gl.uniform3fv(pr.u.Rv,fr.R);gl.uniform3fv(pr.u.Uv,fr.U);gl.uniform3fv(pr.u.Nv,fr.N);quad(pr);}}}
 gl.bindTexture(gl.TEXTURE_2D,Gs.comp);gl.generateMipmap(gl.TEXTURE_2D);
 done();LV.dirtyComp=false;}
LV.refresh=async function(full){
 if(!LV.ready)return;
 for(const Ly of LV.proj.layers){if(Ly.type!=='paint'&&Ly.visible){try{await decalTex(Ly);}catch(e){VEH.log('polep: '+e.message);}}}
 compose(null);render();};
let refreshQ=null;
LV.refreshSoon=function(){if(refreshQ)return;refreshQ=requestAnimationFrame(async()=>{refreshQ=null;await LV.refresh();});};

// what the mesh shader asks for: the base sheet and the composite for target faces
LV.bindFor=function(texPath){
 if(!LV.proj||!LV.ready||LV.show==='off'||!matchTarget(texPath))return null;
 if(LV.show==='baked')return null;
 return {base:LV.proj.target.base,tex:G.comp,mask:G.maskTex||null};};

// ---------------------------------------------------------------- strokes
// stroke buffer: per-dab coverage max-blended, the layer rebuilt from its
// pre-stroke copy, so a stroke's opacity is the opacity, not a sum of dabs
let ST=null;
function rectsFor(p,r){
 // the islands' padding (6 texels of the 2048 map) has to be painted too, or seams show
 const g=LV.geo,S=G.S,pad=Math.ceil(6*S/G.P)+2;const out=[];
 for(const i of trisNear(p,r)){const u=g.uvr,o=i*4;out.push([Math.floor(u[o]*S)-pad,Math.floor(u[o+1]*S)-pad,Math.ceil(u[o+2]*S)+pad,Math.ceil(u[o+3]*S)+pad]);}
 // merge overlapping rects so no texel is drawn twice
 let merged=true;
 while(merged){merged=false;
  for(let a=0;a<out.length&&!merged;a++)for(let b=a+1;b<out.length;b++){const A=out[a],B=out[b];
   if(A[0]<=B[2]&&B[0]<=A[2]&&A[1]<=B[3]&&B[1]<=A[3]){out[a]=[Math.min(A[0],B[0]),Math.min(A[1],B[1]),Math.max(A[2],B[2]),Math.max(A[3],B[3])];out.splice(b,1);merged=true;break;}}}
 return out.map(R=>[Math.max(0,R[0]),Math.max(0,R[1]),Math.min(S,R[2]),Math.min(S,R[3])]).filter(R=>R[2]>R[0]&&R[3]>R[1]);}
function growRect(acc,R){if(!acc)return R.slice();return [Math.min(acc[0],R[0]),Math.min(acc[1],R[1]),Math.max(acc[2],R[2]),Math.max(acc[3],R[3])];}
function hexRGB(h){const n=parseInt(String(h||'#000').slice(1),16);return [((n>>16)&255)/255,((n>>8)&255)/255,(n&255)/255];}

function strokeBegin(Ly,erase){
 initGL();
 if(Ly.type==='paint'){
  gpuLayer(Ly);
  // pre-stroke copy and an empty stroke buffer
  target(G.backFb,G.S,G.S);gl.disable(gl.BLEND);gl.disable(gl.DEPTH_TEST);const pr=G.pCopy;gl.useProgram(pr.p);bindT(0,Ly._tex);gl.uniform1i(pr.u.src,0);gl.uniform1f(pr.u.op,1);quad(pr);
  target(G.strokeFb,G.S,G.S);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);done();
  ST={Ly,erase,rect:null,last:null,kind:'paint'};}
 else{ensureMask(Ly);
  // the mask gets the same treatment: a pre-stroke copy and a stroke buffer of its own size
  if(!Ly._mBack||Ly._mbw!==Ly._mw||Ly._mbh!==Ly._mh){
   for(const k of ['_mBack','_mStroke'])if(Ly[k])gl.deleteTexture(Ly[k]);
   Ly._mBack=tex(Ly._mw,Ly._mh);Ly._mBackFb=fbo(Ly._mBack);Ly._mStroke=tex(Ly._mw,Ly._mh);Ly._mStrokeFb=fbo(Ly._mStroke);Ly._mbw=Ly._mw;Ly._mbh=Ly._mh;}
  target(Ly._mBackFb,Ly._mw,Ly._mh);gl.disable(gl.BLEND);gl.disable(gl.DEPTH_TEST);const pr=G.pCopy;gl.useProgram(pr.p);bindT(0,Ly._mask);gl.uniform1i(pr.u.src,0);gl.uniform1f(pr.u.op,1);quad(pr);
  target(Ly._mStrokeFb,Ly._mw,Ly._mh);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);done();
  ST={Ly,erase,rect:[0,0,Ly._mw,Ly._mh],last:null,kind:'mask'};}}
function dabAt(p,n){
 const b=LV.brush,r=b.size;
 if(ST.kind==='paint'){
  const pts=[[p,n]];if(b.mirror)pts.push([[-p[0],p[1],p[2]],[-n[0],n[1],n[2]]]);
  for(const [pp,nn] of pts){const rs=rectsFor(pp,r);if(!rs.length)continue;
   target(G.strokeFb,G.S,G.S);gl.enable(gl.BLEND);gl.disable(gl.DEPTH_TEST);
   if(G.minmax){gl.blendEquation(gl.MAX_);gl.blendFunc(gl.ONE,gl.ONE);}else gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
   const pr=G.pDab;gl.useProgram(pr.p);bindT(0,G.pos);bindT(1,G.nrm);gl.uniform1i(pr.u.pos,0);gl.uniform1i(pr.u.nrm,1);
   gl.uniform3fv(pr.u.B,pp);gl.uniform3fv(pr.u.Bn,nn);gl.uniform1f(pr.u.R,r);gl.uniform1f(pr.u.hard,b.hard);gl.uniform1f(pr.u.aa,0.0016);
   gl.enable(gl.SCISSOR_TEST);
   for(const R of rs){gl.scissor(R[0],R[1],R[2]-R[0],R[3]-R[1]);quad(pr);ST.rect=growRect(ST.rect,R);}
   done();}
  applyStroke();}
 else{
  // on a decal: the eraser cuts its mask, the brush gives back what was cut
  const Ly=ST.Ly;let any=false;
  for(const m of Ly.mirror?[false,true]:[false]){const fr=frameOf(Ly,m);
   const q=sub3(p,fr.P);if(Math.abs(dot3(q,fr.N))>Math.max(0.06,0.35*Math.max(Ly._w,Ly._h))||dot3(n,fr.N)<0.2)continue;
   const C=[dot3(q,fr.R),dot3(q,fr.U)];
   if(Math.abs(C[0])>Ly._w/2+r||Math.abs(C[1])>Ly._h/2+r)continue;
   target(Ly._mStrokeFb,Ly._mw,Ly._mh);gl.enable(gl.BLEND);gl.disable(gl.DEPTH_TEST);
   if(G.minmax){gl.blendEquation(gl.MAX_);gl.blendFunc(gl.ONE,gl.ONE);}else gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
   const pr=G.pMask;gl.useProgram(pr.p);
   gl.uniform2f(pr.u.uvs,Ly._uvs[0],Ly._uvs[1]);gl.uniform2f(pr.u.size,Ly._w,Ly._h);gl.uniform2f(pr.u.C,C[0],C[1]);
   gl.uniform1f(pr.u.R,r);gl.uniform1f(pr.u.hard,b.hard);gl.uniform1f(pr.u.aa,0.0016);
   quad(pr);done();any=true;}
  if(any){target(Ly._maskFb,Ly._mw,Ly._mh);gl.disable(gl.BLEND);gl.disable(gl.DEPTH_TEST);
   const pr=G.pMaskApply;gl.useProgram(pr.p);bindT(0,Ly._mBack);bindT(1,Ly._mStroke);gl.uniform1i(pr.u.base,0);gl.uniform1i(pr.u.strokeT,1);
   gl.uniform1f(pr.u.op,b.opacity);gl.uniform1i(pr.u.erase,ST.erase?1:0);quad(pr);done();}}
 LV.dirtyComp=true;}

function applyStroke(){
 if(!ST||!ST.rect)return;const R=ST.rect,Ly=ST.Ly,b=LV.brush;
 target(Ly._fb,G.S,G.S);gl.disable(gl.BLEND);gl.disable(gl.DEPTH_TEST);gl.enable(gl.SCISSOR_TEST);gl.scissor(R[0],R[1],R[2]-R[0],R[3]-R[1]);
 const pr=G.pApply;gl.useProgram(pr.p);bindT(0,G.back);bindT(1,G.stroke);gl.uniform1i(pr.u.base,0);gl.uniform1i(pr.u.strokeT,1);
 gl.uniform3fv(pr.u.col,hexRGB(b.color));gl.uniform1f(pr.u.op,b.opacity);gl.uniform1i(pr.u.erase,ST.erase?1:0);quad(pr);done();}
function strokeEnd(){
 if(!ST)return;
 if(ST.kind==='paint'&&ST.rect){pushUndo({kind:'px',id:ST.Ly.id,where:'layer',rect:ST.rect,before:readRect(G.backFb,ST.rect)});}
 else if(ST.kind==='mask'){pushUndo({kind:'px',id:ST.Ly.id,where:'mask',rect:ST.rect,before:readRect(ST.Ly._mBackFb,ST.rect)});}
 ST=null;LV.markDirty();}
function readRect(fb,R){const w=R[2]-R[0],h=R[3]-R[1],buf=new Uint8Array(w*h*4);
 gl.bindFramebuffer(gl.FRAMEBUFFER,fb);gl.readPixels(R[0],R[1],w,h,gl.RGBA,gl.UNSIGNED_BYTE,buf);gl.bindFramebuffer(gl.FRAMEBUFFER,null);return buf;}
function writeRect(t,R,buf){gl.bindTexture(gl.TEXTURE_2D,t);gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,false);gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,false);
 gl.texSubImage2D(gl.TEXTURE_2D,0,R[0],R[1],R[2]-R[0],R[3]-R[1],gl.RGBA,gl.UNSIGNED_BYTE,buf);}

// ---------------------------------------------------------------- undo
function snapLayers(){return JSON.stringify(LV.proj.layers.map(clean));}
function clean(Ly){const o={};for(const k in Ly)if(k[0]!=='_')o[k]=Ly[k];return o;}
function undoBytes(){return LV.undo.reduce((s,u)=>s+(u.before?u.before.length:0)+(u.after&&u.after.length||0),0);}
function pushUndo(u){LV.undo.push(u);LV.redo=[];while(LV.undo.length>1&&undoBytes()>UNDO_BYTES)LV.undo.shift();if(LV.undo.length>120)LV.undo.shift();}
LV.snapshot=function(label){pushUndo({kind:'json',label,before:snapLayers(),active:LV.active});};
// a deleted layer keeps its pixels until the project closes, so undo brings it back whole
LV.grave=new Map();
function applyJson(str){
 const keep=new Map(LV.proj.layers.map(l=>[l.id,l]));
 const pool=id=>keep.get(id)||LV.grave.get(id);
 LV.proj.layers=JSON.parse(str).map(o=>{const old=pool(o.id);if(old){for(const k in old)if(k[0]!=='_')delete old[k];Object.assign(old,o);LV.grave.delete(o.id);return old;}return o;});
 for(const [id,old] of keep)if(!LV.proj.layers.includes(old))LV.grave.set(id,old);
 return Promise.all(LV.proj.layers.map(l=>l.type==='paint'&&!l._tex?loadPaint(l):null));}
function swapPx(u){const Ly=LV.layer(u.id);if(!Ly)return;
 const fb=u.where==='layer'?Ly._fb:Ly._maskFb,t=u.where==='layer'?Ly._tex:Ly._mask;
 const now=readRect(fb,u.rect);writeRect(t,u.rect,u.before);u.before=now;}
LV.doUndo=async function(redo){
 const from=redo?LV.redo:LV.undo,to=redo?LV.undo:LV.redo;const u=from.pop();if(!u){VEH.toast(redo?'Není co opakovat':'Není co vrátit');return;}
 if(u.kind==='px')swapPx(u);
 else{const now=snapLayers();await applyJson(u.before);u.before=now;}
 to.push(u);LV.markDirty();await LV.refresh();LV.ui();};

// ---------------------------------------------------------------- project
LV.markDirty=function(){LV.dirty=true;LV.ui&&LV.uiHead&&LV.uiHead();};
function freeLayer(Ly){for(const k of ['_tex','_img','_mask'])if(Ly[k])gl.deleteTexture(Ly[k]);for(const k of ['_fb','_maskFb'])if(Ly[k])gl.deleteFramebuffer(Ly[k]);
 for(const k in Ly)if(k[0]==='_')delete Ly[k];}
LV.close=function(){if(LV.proj)for(const l of LV.proj.layers)freeLayer(l);for(const l of LV.grave.values())freeLayer(l);LV.grave.clear();LV.proj=null;LV.ready=false;LV.geo=null;LV.undo=[];LV.redo=[];LV.active=null;LV.dirty=false;render();LV.ui();};
LV.open=async function(path){
 // the same project with unsaved work: keep it, never reload over it
 if(LV.proj&&LV.dirty&&LV.path===path)return LV.describe();
 if(LV.proj&&LV.dirty&&!await dzConfirm('Polep '+(LV.proj.name||'')+' má neuložené změny. Zahodit je?','Jiný polep'))return LV.describe();
 const j=await VEH.api.json('/api/livery/load?path='+encodeURIComponent(path));
 if(LV.proj)LV.close();
 LV.proj=j.project;LV.path=j.path;LV.projDir=j.path.replace(/[\\/][^\\/]*$/,'');
 LV.proj.layers=LV.proj.layers||[];
 for(const l of LV.proj.layers){if(!l.id)l.id=newId();if(l.opacity===undefined)l.opacity=1;if(l.visible===undefined)l.visible=true;}
 LV.active=(LV.proj.layers[LV.proj.layers.length-1]||{}).id||null;
 if(LV.proj.palette&&LV.proj.palette[0])LV.brush.color=LV.proj.palette[0];
 try{localStorage.setItem('p3d.liv.'+(VEH.path||''),path);}catch(_e){}
 LV.status='načítám…';LV.ui();
 await LV.prepare();
 VEH.toast('Polep: '+(LV.proj.name||path.split(/[\\/]/).pop()));return LV.describe();};
// geometry + maps + layer textures; waits for the proxies to load
LV.prepare=async function(){
 if(!LV.proj)return;LV.ready=false;
 for(let k=0;k<200;k++){const g=buildGeo();if(g==='wait'){await new Promise(r=>setTimeout(r,150));continue;}LV.geo=g;break;}
 if(!LV.geo||LV.geo==='wait'){LV.status='model se nenačetl';LV.ui();return;}
 initGL();bakeMaps();
 // where the sheet is paint: the layers show only there, as the bake applies them
 if(G.maskTex){gl.deleteTexture(G.maskTex);G.maskTex=null;}
 if(LV.proj.target&&LV.proj.target.mask){try{
  const im=await loadImg('/api/livery/img?path='+encodeURIComponent(projAbs(LV.proj.target.mask)));
  const t=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,t);gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,false);gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,false);
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,im);gl.generateMipmap(gl.TEXTURE_2D);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
  G.maskTex=t;}catch(e){VEH.toast('Maska laku: '+e.message);}}
 // files only for what is not on the GPU yet: a model reload re-runs this, and reading the
 // layers back from disk then would throw away every stroke since the last save
 for(const Ly of LV.proj.layers){try{if(Ly.type==='paint'){if(!Ly._tex)await loadPaint(Ly);}
  else{const had=!!Ly._mask;await decalTex(Ly);if(!had)await loadMask(Ly);}}catch(e){VEH.toast('Vrstva '+Ly.name+': '+e.message);}}
 LV.ready=true;LV.status='';LV._geoParts=LV.geo.parts;
 await LV.refresh();LV.ui();};
// the model or its proxies were reloaded: the maps follow
LV.check=function(){
 if(!LV.proj||!LV.ready||!LV.geo)return;
 const M=visLod();if(!M)return;
 const now=[M,...(M.proxies||[]).map(p=>VEH.cache.proxy.get(p.path.toLowerCase())||null)];
 if(now.some(x=>!x||x.loading))return;          // the renderer is still asking for them
 const was=LV.geo.ident;
 if(was.length!==now.length||now.some((x,i)=>x!==was[i])){LV.ready=false;LV.prepare();}};

function png(fb,w,h){const buf=readRect(fb,[0,0,w,h]);
 // premultiplied -> straight
 for(let i=0;i<buf.length;i+=4){const a=buf[i+3];if(a&&a<255){const s=255/a;buf[i]=Math.min(255,buf[i]*s+0.5);buf[i+1]=Math.min(255,buf[i+1]*s+0.5);buf[i+2]=Math.min(255,buf[i+2]*s+0.5);}}
 const c=document.createElement('canvas');c.width=w;c.height=h;const ctx=c.getContext('2d');
 const id=ctx.createImageData(w,h);id.data.set(buf);ctx.putImageData(id,0,0);return c.toDataURL('image/png');}
LV.save=async function(){
 if(!LV.proj||!LV.ready)throw new Error('není otevřený polep');
 LV.status='ukládám…';LV.ui();
 if(LV.dirtyComp)compose(null);
 const images={};const base=(LV.proj.dir||'layers').replace(/[\\/]+$/,'');
 for(const Ly of LV.proj.layers){
  if(Ly.type==='paint'){Ly.file=Ly.file||base+'/'+Ly.id+'.png';images[Ly.file]=png(Ly._fb,G.S,G.S);}
  else if(Ly._mask){Ly.mask=Ly.mask||base+'/'+Ly.id+'_mask.png';images[Ly.mask]=png(Ly._maskFb,Ly._mw,Ly._mh);}}
 const exp=LV.proj.export||(base+'/composite.png');LV.proj.export=exp;images[exp]=png(G.compFb,G.S,G.S);
 const proj=Object.assign({},LV.proj,{layers:LV.proj.layers.map(clean)});
 const r=await VEH.api.json('/api/livery/save',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path:LV.path,project:proj,images})});
 LV.dirty=false;LV.status='uloženo '+new Date().toLocaleTimeString();LV.ui();VEH.toast('Polep uložen ('+r.images.length+' obrázků)');return r;};
LV.bake=async function(){if(LV.dirty)await LV.save();
 const r=await VEH.api.json('/api/livery/bake',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path:LV.path})});
 VEH.toast('Zapékám do textury ('+r.steps+' kroků) - průběh vlevo dole');return r;};

// ---------------------------------------------------------------- editing
LV.add=function(type,hit){
 if(!LV.proj||!LV.ready)return null;
 LV.snapshot('nová vrstva');
 const t=LV.activeLayer()&&LV.activeLayer().type!=='paint'?LV.activeLayer():null;
 const base={id:newId(type[0]),type,visible:true,opacity:1};
 let Ly;
 if(type==='paint')Ly=Object.assign(base,{name:'Malba '+(LV.proj.layers.filter(l=>l.type==='paint').length+1)});
 else{
  const p=hit?hit.p:[0,1,0],n=hit?hit.n:[0,1,0];
  const up=Math.abs(n[1])<0.7?[0,1,0]:[0,0,1];   // flanks: world up; hood / roof: toward the windscreen (read from the front)
  const anchor={p:D2F(p),n:D2F(n),up:D2F(up)};
  if(type==='text')Ly=Object.assign(base,{name:'Text',text:'TEXT',font:t&&t.font?Object.assign({},t.font):LV.defaultFont(),
   size:t&&t.size||0.07,tracking:0,leading:1.4,align:'center',color:t&&t.color||LV.brush.color,outline:{w:0,color:'#000000'},anchor,rot:0,mirror:false});
  else Ly=Object.assign(base,{name:'Obrázek',src:LV.lastImage||'',size:0.25,aspect:1,anchor,rot:0,mirror:false});}
 const i=LV.proj.layers.findIndex(l=>l.id===LV.active);
 LV.proj.layers.splice(i<0?LV.proj.layers.length:i+1,0,Ly);LV.active=Ly.id;
 if(type==='paint')gpuLayer(Ly);
 LV.markDirty();LV.refreshSoon();LV.ui();return Ly;};
LV.defaultFont=function(){return {family:'Bahnschrift',file:'C:\\Windows\\Fonts\\bahnschrift.ttf',index:0,weight:600,stretch:100,italic:false};};
LV.remove=function(id){const i=LV.proj.layers.findIndex(l=>l.id===id);if(i<0)return;LV.snapshot('smazat vrstvu');
 const [Ly]=LV.proj.layers.splice(i,1);LV.grave.set(Ly.id,Ly);LV.active=(LV.proj.layers[Math.min(i,LV.proj.layers.length-1)]||{}).id||null;LV.markDirty();LV.refreshSoon();LV.ui();};
LV.moveLayer=function(id,d){const L=LV.proj.layers,i=L.findIndex(l=>l.id===id),j=i+d;if(i<0||j<0||j>=L.length)return;
 LV.snapshot('pořadí');[L[i],L[j]]=[L[j],L[i]];LV.markDirty();LV.refreshSoon();LV.ui();};
LV.duplicate=function(id){const Ly=LV.layer(id);if(!Ly)return;LV.snapshot('duplikovat');
 const c=JSON.parse(JSON.stringify(clean(Ly)));c.id=newId(Ly.type[0]);c.name=Ly.name+' kopie';delete c.file;delete c.mask;
 const i=LV.proj.layers.indexOf(Ly);LV.proj.layers.splice(i+1,0,c);LV.active=c.id;
 if(Ly.type==='paint'){gpuLayer(c);target(c._fb,G.S,G.S);gl.disable(gl.BLEND);const pr=G.pCopy;gl.useProgram(pr.p);bindT(0,Ly._tex);gl.uniform1i(pr.u.src,0);gl.uniform1f(pr.u.op,1);quad(pr);done();}
 LV.markDirty();LV.refreshSoon();LV.ui();};
LV.clearLayer=function(id){const Ly=LV.layer(id);if(!Ly)return;
 if(Ly.type==='paint'){pushUndo({kind:'px',id,where:'layer',rect:[0,0,G.S,G.S],before:readRect(Ly._fb,[0,0,G.S,G.S])});target(Ly._fb,G.S,G.S);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);done();}
 else if(Ly._mask){pushUndo({kind:'px',id,where:'mask',rect:[0,0,Ly._mw,Ly._mh],before:readRect(Ly._maskFb,[0,0,Ly._mw,Ly._mh])});target(Ly._maskFb,Ly._mw,Ly._mh);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);done();}
 LV.markDirty();LV.refreshSoon();};
// property edits from the panel: one undo step per change, not per keystroke
let editT=0;
LV.set=function(Ly,patch,coalesce){
 const now=Date.now();if(!coalesce||now-editT>900)LV.snapshot('úprava');editT=now;
 Object.assign(Ly,patch);LV.markDirty();LV.refreshSoon();};
LV.setTool=function(t){LV.tool=t;if(t!=='off'&&VEH.heat)VEH.heat.mode='off';LV.hover=null;
 const c=document.getElementById('gl');if(c)c.style.cursor=t==='off'?'':(t==='move'?'move':'none');
 LV.ui();render();return t;};

// ---------------------------------------------------------------- input
function hitDecal(hit){
 // top-most visible text / image layer under a surface point (either copy when mirrored)
 const L=LV.proj.layers;
 for(let i=L.length-1;i>=0;i--){const Ly=L[i];if(!Ly.visible||(Ly.type!=='text'&&Ly.type!=='image')||!Ly._w)continue;
  for(const m of Ly.mirror?[false,true]:[false]){const fr=frameOf(Ly,m);const q=sub3(hit.p,fr.P);
   if(Math.abs(dot3(q,fr.N))>Math.max(0.06,0.35*Math.max(Ly._w,Ly._h))||dot3(hit.n,fr.N)<0.25)continue;
   const u=dot3(q,fr.R),v=dot3(q,fr.U);
   if(Math.abs(u)<=Ly._w/2&&Math.abs(v)<=Ly._h/2)return {Ly,mirror:m,u,v};}}
 return null;}
let DR=null;     // move drag
function moveTo(Ly,mirror,hit,du,dv){
 // keep the grabbed point of the decal under the cursor, on the surface's average normal
 const r=Math.max(Ly._w,Ly._h)*0.5;
 let n=avgNormal(hit.p,Math.max(0.03,r),hit.n);
 const a=Ly.anchor;let up=F2D(a.up);if(mirror)up=[-up[0],up[1],up[2]];
 const tmp={anchor:{p:D2F(hit.p),n:D2F(n),up:D2F(up)},rot:Ly.rot};
 const fr=frameOf(tmp,false);
 const P=sub3(hit.p,[fr.R[0]*du+fr.U[0]*dv,fr.R[1]*du+fr.U[1]*dv,fr.R[2]*du+fr.U[2]*dv]);
 let pf=D2F(P),nf=D2F(n),uf=D2F(up);
 if(mirror){pf=[-pf[0],pf[1],pf[2]];nf=[-nf[0],nf[1],nf[2]];uf=[-uf[0],uf[1],uf[2]];}
 Ly.anchor={p:pf,n:nf,up:uf};}
(function(){
 const c=document.getElementById('gl');if(!c)return;
 let down=false,lastHit=null;
 const armed=()=>VEH.active&&LV.proj&&LV.ready&&LV.tool!=='off';
 const paintTarget=()=>{const Ly=LV.activeLayer();if(!Ly)return null;return Ly;};
 function brushHover(e){const hit=LV.pick(e);LV.hover=hit&&hit.target?hit:null;return hit;}
 function spacedDabs(hit){
  // dabs every 12 % of the radius along the 3D path since the last one
  const step=Math.max(0.0008,LV.brush.size*0.12);
  if(!lastHit){dabAt(hit.p,hit.n);lastHit=hit;return;}
  const d=Math.hypot(hit.p[0]-lastHit.p[0],hit.p[1]-lastHit.p[1],hit.p[2]-lastHit.p[2]);
  if(d>LV.brush.size*6){dabAt(hit.p,hit.n);lastHit=hit;return;}     // a jump (another panel): no bridge across the gap
  const n=Math.floor(d/step);
  for(let k=1;k<=n;k++){const t=k*step/d;
   const p=VEH.v3.lerp(lastHit.p,hit.p,t),nn=norm3(VEH.v3.lerp(lastHit.n,hit.n,t));dabAt(p,nn);}
  if(n>0)lastHit={p:VEH.v3.lerp(lastHit.p,hit.p,n*step/d),n:hit.n};}
 c.addEventListener('pointerdown',async(e)=>{
  if(!armed()||e.button!==0)return;
  e.stopPropagation();e.preventDefault();try{c.setPointerCapture(e.pointerId);}catch(_e){}
  const hit=LV.pick(e);
  if(LV.tool==='brush'||LV.tool==='erase'){
   if(!hit||!hit.target)return;const Ly=paintTarget();
   if(!Ly){VEH.toast('Vyber vrstvu, do které se maluje');return;}
   if(Ly.type!=='paint'&&!Ly._w)return;
   if(!Ly.visible){VEH.toast('Vrstva je skrytá');return;}
   // Alt held with the brush erases for that stroke
   down=true;lastHit=null;strokeBegin(Ly,LV.tool==='erase'||e.altKey);spacedDabs(hit);compose(ST&&ST.rect||null);render();}
  else if(LV.tool==='move'){
   if(!hit||!hit.target)return;const d=hitDecal(hit);
   if(!d){return;}
   LV.active=d.Ly.id;LV.snapshot('posun');DR={Ly:d.Ly,mirror:d.mirror,du:d.u,dv:d.v};down=true;LV.ui();}
  else if(LV.tool==='text'||LV.tool==='image'){
   if(!hit||!hit.target){VEH.toast('Klikni na lakovanou plochu');return;}
   const Ly=LV.add(LV.tool,hit);
   if(Ly&&Ly.type==='image'&&!Ly.src){await LV.pickImage(Ly);}
   LV.setTool('move');
   setTimeout(()=>{const t=document.getElementById('vlivText');if(t){t.focus();t.select();}},60);}},true);
 c.addEventListener('pointermove',(e)=>{
  if(!armed()){if(LV.hover){LV.hover=null;render();}return;}
  if(DR&&down){e.stopPropagation();const hit=LV.pick(e);if(hit&&hit.target){moveTo(DR.Ly,DR.mirror,hit,DR.du,DR.dv);LV.markDirty();compose(null);}render();return;}
  const hit=brushHover(e);
  if(down&&ST){e.stopPropagation();if(hit&&hit.target){spacedDabs(hit);compose(ST.kind==='paint'?ST.rect:null);}}
  render();},true);
 const stop=()=>{if(!down)return;down=false;if(ST)strokeEnd();if(DR){DR=null;LV.ui();}lastHit=null;compose(null);render();};
 c.addEventListener('pointerup',stop,true);c.addEventListener('pointercancel',stop,true);
 c.addEventListener('pointerleave',()=>{if(LV.hover){LV.hover=null;render();}},true);
 c.addEventListener('wheel',(e)=>{
  if(!armed())return;
  if(LV.tool==='move'&&(e.shiftKey||e.ctrlKey)){const Ly=LV.activeLayer();if(!Ly||Ly.type==='paint')return;
   e.stopPropagation();e.preventDefault();
   if(e.shiftKey)LV.set(Ly,{rot:((Ly.rot||0)+(e.deltaY>0?1:-1)*(e.altKey?1:5)+540)%360-180},true);
   else LV.set(Ly,{size:Math.max(0.003,Ly.size*(e.deltaY>0?0.95:1.0526))},true);
   LV.ui();return;}
  if((LV.tool==='brush'||LV.tool==='erase')&&e.shiftKey){e.stopPropagation();e.preventDefault();
   LV.brush.size=Math.max(0.002,Math.min(1.5,LV.brush.size*(e.deltaY>0?0.9:1.111)));LV.ui();render();}},{capture:true,passive:false});
})();

// keys while the Polep tab owns the viewport (called first by the core handler)
LV.key=function(e){
 if(!LV.proj)return false;
 const onTab=document.querySelector('#vtabs .vtab.on[data-tab="liv"]');
 if(!onTab&&LV.tool==='off')return false;
 const k=e.key.toLowerCase();
 if(e.ctrlKey&&k==='z'){e.preventDefault();LV.doUndo(e.shiftKey);return true;}
 if(e.ctrlKey&&k==='y'){e.preventDefault();LV.doUndo(true);return true;}
 if(e.ctrlKey&&k==='s'){e.preventDefault();LV.save().catch(er=>VEH.toast(er.message));return true;}
 if(e.ctrlKey)return false;
 // W A S D Q E stay with the camera in every tool (the fly keys); the eraser is R
 const map={b:'brush',r:'erase',v:'move',t:'text',i:'image'};
 if(map[k]){LV.setTool(map[k]);return true;}
 if(k==='escape'&&LV.tool!=='off'){LV.setTool('off');return true;}
 if(LV.tool==='off')return false;
 if(k==='['||k===']'){LV.brush.size=Math.max(0.002,Math.min(1.5,LV.brush.size*(k===']'?1.15:0.87)));LV.ui();render();return true;}
 const Ly=LV.activeLayer();
 if(Ly&&Ly.type!=='paint'&&LV.tool==='move'){
  const st=e.shiftKey?0.01:(e.altKey?0.0002:0.001);
  const mv={arrowleft:[-st,0],arrowright:[st,0],arrowup:[0,st],arrowdown:[0,-st]}[k];
  if(mv){const fr=frameOf(Ly,false);const d=[fr.R[0]*mv[0]+fr.U[0]*mv[1],fr.R[1]*mv[0]+fr.U[1]*mv[1],fr.R[2]*mv[0]+fr.U[2]*mv[1]];
   const pf=D2F(VEH.v3.add(fr.P,d));LV.set(Ly,{anchor:Object.assign({},Ly.anchor,{p:pf})},true);LV.ui();return true;}
  if(k==='delete'){LV.remove(Ly.id);return true;}}
 return false;};

// ---------------------------------------------------------------- drawing hooks
// brush ring on the surface (mesh shader) and the decal outline (overlay)
LV.brushUniform=function(){
 if(!LV.proj||!LV.ready||!LV.hover||!(LV.tool==='brush'||LV.tool==='erase'))return null;
 return {p:LV.hover.cur,r:LV.brush.size,w:Math.max(0.0008,cam.dist*0.0016),erase:LV.tool==='erase'};};
LV.paint2d=function(ctx,cvs){
 if(!LV.proj||!LV.ready||LV.tool==='off')return;
 const Ly=LV.activeLayer();if(!Ly||(Ly.type!=='text'&&Ly.type!=='image')||!Ly._w||!Ly.visible)return;
 const dpr=cvs.width/Math.max(1,innerWidth),mvp=VEH.mvp();
 for(const m of Ly.mirror?[false,true]:[false]){const fr=frameOf(Ly,m);const hw=Ly._w/2,hh=Ly._h/2;
  const cs=[[-hw,-hh],[hw,-hh],[hw,hh],[-hw,hh]].map(([u,v])=>VEH.project([fr.P[0]+fr.R[0]*u+fr.U[0]*v,fr.P[1]+fr.R[1]*u+fr.U[1]*v,fr.P[2]+fr.R[2]*u+fr.U[2]*v],mvp));
  if(cs.some(x=>!x))continue;
  ctx.save();ctx.strokeStyle=m?'rgba(255,200,120,.55)':'rgba(120,220,255,.9)';ctx.lineWidth=1.3*dpr;ctx.setLineDash([6*dpr,4*dpr]);
  ctx.beginPath();cs.forEach((p,i)=>i?ctx.lineTo(p[0]*dpr,p[1]*dpr):ctx.moveTo(p[0]*dpr,p[1]*dpr));ctx.closePath();ctx.stroke();
  // the up edge, so the reading direction is never in doubt
  const t0=VEH.project([fr.P[0]+fr.U[0]*hh,fr.P[1]+fr.U[1]*hh,fr.P[2]+fr.U[2]*hh],mvp),t1=VEH.project([fr.P[0]+fr.U[0]*(hh+Math.min(0.04,hh*0.4)),fr.P[1]+fr.U[1]*(hh+Math.min(0.04,hh*0.4)),fr.P[2]+fr.U[2]*(hh+Math.min(0.04,hh*0.4))],mvp);
  if(t0&&t1){ctx.setLineDash([]);ctx.beginPath();ctx.moveTo(t0[0]*dpr,t0[1]*dpr);ctx.lineTo(t1[0]*dpr,t1[1]*dpr);ctx.stroke();}
  ctx.restore();}};

// ---------------------------------------------------------------- report (bridge)
LV.describe=function(){
 if(!LV.proj)return {open:false};
 return {open:true,path:LV.path,ready:LV.ready,dirty:LV.dirty,tool:LV.tool,size:G&&G.S,active:LV.active,
  layers:LV.proj.layers.map(l=>{const o={id:l.id,type:l.type,name:l.name,visible:l.visible,opacity:l.opacity};
   if(l.type==='text')Object.assign(o,{text:l.text,font:l.font.family+' '+l.font.weight+(l.font.stretch!==100?' w'+l.font.stretch:''),size:l.size,color:l.color,mirror:!!l.mirror});
   if(l.type==='image')Object.assign(o,{src:l.src,size:l.size});
   if(l.anchor)Object.assign(o,{at:VEH.fileToUser(l.anchor.p).map(v=>+v.toFixed(4)),rot:l.rot});
   return o;})};};
function regOps(){const B=VEH.bridge;if(!B||!B.ops){setTimeout(regOps,200);return;}
 B.ops['livery.state']=()=>LV.describe();
 B.ops['livery.open']=async(a)=>LV.open(a.path);
 B.ops['livery.save']=async()=>{await LV.save();return LV.describe();};
 B.ops['livery.tool']=(a)=>LV.setTool(a.tool||'off');
 B.ops['livery.show']=(a)=>{LV.show=a.show||'live';render();return LV.show;};
 B.ops['livery.close']=()=>{LV.close();return true;};}
regOps();

// keep the maps in step with model reloads
setInterval(()=>{try{LV.check();}catch(e){}},700);
// closing or reloading the page with unsaved strokes asks first
addEventListener('beforeunload',(e)=>{if(LV.proj&&LV.dirty){e.preventDefault();e.returnValue='';}});
const prevLoad=VEH.loadJson;
VEH.loadJson=function(j){const r=prevLoad.apply(this,arguments);
 try{const last=localStorage.getItem('p3d.liv.'+(j.path||''));
  if(last&&(!LV.proj||LV.path!==last))LV.open(last).catch(e=>VEH.log('polep: '+e.message));else if(LV.proj)setTimeout(()=>LV.prepare(),300);}catch(_e){}
 return r;};

// ---------------------------------------------------------------- UI (Polep tab)
LV.ui=function(){const U=VEH.ui;if(U&&U.liv)U.liv();};
LV.uiHead=function(){const el=document.getElementById('vlivHead');if(el)el.textContent=headText();};
LV.headText=()=>headText();
function headText(){if(!LV.proj)return 'žádný polep';return (LV.proj.name||'polep')+(LV.dirty?' · neuloženo':'')+(LV.status?' · '+LV.status:'');}

LV.pickImage=async function(Ly){
 const p=await dzPrompt('Obrázek: cesta k .png / .paa (P:\\…, herní cesta), nebo livery:soubor.png ze složky polepu',Ly.src||LV.lastImage||'','Obrázek');
 if(p===null)return;LV.lastImage=p;LV.set(Ly,{src:p});LV.ui();};

})();
