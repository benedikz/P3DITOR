// ============================================================================
// P3DITOR vehicle mode - rendering.
//
// Own WebGL programs (the sculpt shader has no textures per stage). Every LOD
// keeps an interleaved buffer [pos3 nrm3 uv2 col3 tan3] built from its JSON;
// faces are grouped by (texture, rvmat) so a group is one draw call with the
// diffuse/_ca texture, the rvmat's _nohq, _smdi and _mc (macro) stages and its colours.
// Geometry-type LODs are coloured per Component and drawn translucent with
// their edges; memory points as GL points with labels on the 2D overlay;
// proxies as frames (X red, Y green, Z blue) plus the referenced model's
// mesh loaded through /api/proxy.
// ============================================================================
(function(){
const R=VEH.R={progMesh:null,progLine:null,ready:false};

function compile(vs,fs){const p=gl.createProgram();gl.attachShader(p,sh(gl.VERTEX_SHADER,vs));gl.attachShader(p,sh(gl.FRAGMENT_SHADER,fs));
 gl.linkProgram(p);if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw new Error(gl.getProgramInfoLog(p));
 const u={},a={};const nu=gl.getProgramParameter(p,gl.ACTIVE_UNIFORMS);
 for(let i=0;i<nu;i++){const inf=gl.getActiveUniform(p,i);u[inf.name.replace(/\[0\]$/,'')]=gl.getUniformLocation(p,inf.name);}
 const na=gl.getProgramParameter(p,gl.ACTIVE_ATTRIBUTES);
 for(let i=0;i<na;i++){const inf=gl.getActiveAttrib(p,i);a[inf.name]=gl.getAttribLocation(p,inf.name);}
 return {p:p,u:u,a:a};}

R.init=function(){
 if(R.ready)return;
 R.progMesh=compile(`
  attribute vec3 p;attribute vec3 n;attribute vec2 t;attribute vec3 c;attribute vec3 tg;
  uniform mat4 mvp;uniform mat4 model;uniform mat3 nmat;
  varying vec3 vN;varying vec3 vT;varying vec2 vUV;varying vec3 vC;varying vec3 vP;
  void main(){vec4 wp=model*vec4(p,1.0);gl_Position=mvp*wp;vP=wp.xyz;vN=nmat*n;vT=nmat*tg;vUV=t;vC=c;}`,`
  precision mediump float;
  varying vec3 vN;varying vec3 vT;varying vec2 vUV;varying vec3 vC;varying vec3 vP;
  uniform sampler2D uCo;uniform sampler2D uNo;uniform sampler2D uSm;uniform sampler2D uMc;
  uniform int hasCo;uniform int hasNo;uniform int hasSm;uniform int hasMc;uniform int mode;
  uniform vec4 uAmb;uniform vec4 uDif;uniform vec4 uForced;uniform vec4 uEmis;uniform vec4 uSpec;
  uniform float uSpecPow;uniform float uAlpha;uniform vec4 uColor;uniform vec3 uEye;uniform int flip;
  uniform float uSun;                                                            /* daylight 0..1 (82_lights.js: den / soumrak / noc) */
  uniform sampler2D uLiv;uniform sampler2D uLivMask;uniform int hasLiv;          /* livery composite (80_livery.js), premultiplied; mask .a = paint */
  uniform vec4 uBrush;uniform float uBrushW;uniform int hasBrush;uniform vec3 uBrushCol;   /* the brush ring, on the surface */
  void main(){
   vec3 N=normalize(vN);
   if(flip==1 && gl_FrontFacing)N=-N;   /* DayZ MLOD: the visible side winds clockwise in our display space (GL back face); its stored normal is right there, so flip on the GL front face (seen from inside) - Bohemia sample_building had a dark roof the other way */
   vec3 L=normalize(vec3(0.45,0.8,0.35));
   vec3 V=normalize(uEye-vP);
   if(mode==1){gl_FragColor=uColor;return;}                       /* flat, unlit */
   if(mode==2){                                                    /* component colour, lit */
    float lam=0.45+0.55*max(0.0,dot(N,L))+0.15*max(0.0,dot(N,V));
    gl_FragColor=vec4(vC*lam,uAlpha);return;}
   vec4 tex=vec4(0.62,0.63,0.66,1.0);
   if(hasCo==1)tex=texture2D(uCo,vUV);
   if(hasNo==1){
    vec3 nt=texture2D(uNo,vUV).xyz*2.0-1.0;
    vec3 T=normalize(vT-N*dot(vT,N));vec3 B=cross(N,T);
    N=normalize(T*nt.x+B*nt.y+N*max(0.2,nt.z));}
   vec3 albedo=tex.rgb;
   if(hasLiv==1){vec4 lv=texture2D(uLiv,vUV)*texture2D(uLivMask,vUV).a;albedo=albedo*(1.0-lv.a)+lv.rgb;}
   if(hasMc==1){vec4 mc=texture2D(uMc,vUV);albedo=mix(albedo,mc.rgb,mc.a);}   /* rvmat macro stage (_mc): rust, wear over the colour */
   float ndl=max(0.0,dot(N,L));
   vec3 sky=mix(vec3(0.30,0.29,0.28),vec3(0.62,0.66,0.74),N.y*0.5+0.5);
   /* less daylight: the sun goes first, the sky dims to a blue night ambient - the lamps'
      emission below stays, so lit lights read the way they do after dark in game */
   float sun=clamp(uSun,0.0,1.0);
   sky*=mix(vec3(0.07,0.08,0.12),vec3(1.0),pow(sun,0.75));
   vec3 col=albedo*(uAmb.rgb*sky+uDif.rgb*ndl*1.05*sun+uForced.rgb*sun);
   float sp=1.0;float gl2=1.0;
   if(hasSm==1){vec4 sm=texture2D(uSm,vUV);sp=sm.g;gl2=max(0.15,sm.b);}
   vec3 H=normalize(L+V);
   float shin=clamp(uSpecPow*gl2,2.0,400.0);
   col+=uSpec.rgb*sp*pow(max(0.0,dot(N,H)),shin)*ndl*1.2*sun;
   float fres=pow(1.0-max(0.0,dot(N,V)),4.0);
   col+=uSpec.rgb*sp*fres*0.25*sky;
   /* emission: DayZ light rvmats carry their strength in emmisive.a (100 for a lamp, 1000
      for a brake light), on an HDR scale - a log of it keeps both bright without one
      washing out; a lit lens also covers more of what is behind it */
   /* 0.35*a^0.4: a tail light (20) 1.2x its lens, a lamp (100) 2.2x, a brake light (1000)
      5.5x - so the brake still outshines the tail lens it sits behind. A soft knee then
      keeps a bright lamp from flattening into one solid colour (no bloom here). */
   float ek=uEmis.a>0.0?clamp(0.35*pow(uEmis.a,0.4),0.0,6.0):0.0;
   vec3 emis=uEmis.rgb*albedo*ek;
   col+=emis;
   {float m=max(col.r,max(col.g,col.b));col/=1.0+max(m-0.85,0.0)*0.55;}   /* on the brightest channel: keeps the hue (amber stays amber, not yellow) */
   float elum=dot(emis,vec3(0.3,0.59,0.11));
   if(hasBrush==1){float d=distance(vP,uBrush.xyz);float ring=1.0-smoothstep(uBrushW*0.5,uBrushW,abs(d-uBrush.w));
    float dotc=1.0-smoothstep(uBrushW*0.7,uBrushW*1.4,d);col=mix(col,uBrushCol,max(ring,dotc)*0.92);}
   float a=tex.a*uDif.a*uAlpha;
   a=clamp(a+elum*0.35*uAlpha,0.0,1.0);
   if(mode==3)a=uAlpha;
   gl_FragColor=vec4(col,a);}`);
 R.progLine=compile(`attribute vec3 p;attribute vec4 c;uniform mat4 mvp;uniform float psz;varying vec4 vc;
  void main(){gl_Position=mvp*vec4(p,1.0);gl_PointSize=psz;vc=c;}`,`
  precision mediump float;varying vec4 vc;uniform int round;
  void main(){if(round==1){vec2 d=gl_PointCoord-0.5;if(dot(d,d)>0.25)discard;}gl_FragColor=vc;}`);
 R.white=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,R.white);
 gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array([160,162,168,255]));
 R.flatNo=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,R.flatNo);
 gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array([128,128,255,255]));
 R.bufLine=gl.createBuffer();R.bufTmp=gl.createBuffer();
 R.ready=true;};

// ---------------------------------------------------------------- textures
// Largest preview texture this context will hold. view.maxTex overrides it;
// 0 means "decide here". Hardware GL takes the 4k sheets a vehicle ships
// without complaint; the software rasterisers (SwiftShader in headless
// Chrome/Firefox, llvmpipe) start dropping them, which is what once showed as
// a grey cab with its colour, normal and specular 4k sheets all bound.
VEH.texCap=function(){
 if(VEH.view.maxTex)return VEH.view.maxTex;
 if(VEH._texCap)return VEH._texCap;
 let cap=Math.min(4096,gl.getParameter(gl.MAX_TEXTURE_SIZE)||2048);
 try{const dbg=gl.getExtension('WEBGL_debug_renderer_info');
  const r=dbg?String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL)):'';
  if(/swiftshader|llvmpipe|software|basic render|mesa offscreen/i.test(r))cap=2048;
 }catch(e){}
 VEH._texCap=cap;
 return cap;};

VEH.texGet=function(path){
 if(!path)return null;
 const key=path.toLowerCase();
 let e=VEH.cache.tex.get(key);
 if(e)return e;
 e={tex:null,ok:false,err:false,w:0,h:0,path:path};
 VEH.cache.tex.set(key,e);
 if(path.startsWith('#(')&&!/color\s*\(/i.test(path)){e.err=true;return e;}   // fresnel & co: nothing to show
 const im=new Image();
 im.onload=()=>{const tx=gl.createTexture();gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,tx);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,0);
  // Preview textures are capped, but the cap is now what this GL can actually
  // take (VEH.texCap), not a flat 2048. A flat 2048 halved every sheet the
  // vehicle ships at 4096, so a body painted at 3.2 mm per texel was shown at
  // 6.4 and read as blurred bodywork that is not blurred in game.
  let src=im;const cap=VEH.texCap();
  if(im.width>cap||im.height>cap){const c=document.createElement('canvas');const s=cap/Math.max(im.width,im.height);
   c.width=Math.max(1,Math.round(im.width*s));c.height=Math.max(1,Math.round(im.height*s));c.getContext('2d').drawImage(im,0,0,c.width,c.height);src=c;}
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,src);
  const pot=x=>x>0&&(x&(x-1))===0;
  if(pot(src.width)&&pot(src.height)){gl.generateMipmap(gl.TEXTURE_2D);
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.REPEAT);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.REPEAT);}
  else{gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);}
  const ext=gl.getExtension('EXT_texture_filter_anisotropic');
  if(ext)gl.texParameterf(gl.TEXTURE_2D,ext.TEXTURE_MAX_ANISOTROPY_EXT,Math.min(8,gl.getParameter(ext.MAX_TEXTURE_MAX_ANISOTROPY_EXT)));
  e.tex=tx;e.ok=true;e.w=im.width;e.h=im.height;render();};
 im.onerror=()=>{e.err=true;VEH.log('textura chybí: '+path);render();};
 im.src=VEH.api.texUrl(path);
 return e;};

VEH.rvmatGet=function(path){
 if(!path)return null;
 const key=path.toLowerCase();
 let e=VEH.cache.rvmat.get(key);
 if(e)return e;
 e={path:path,data:null,err:null,loading:true};
 VEH.cache.rvmat.set(key,e);
 VEH.api.rvmat(path).then(j=>{e.data=j;e.loading=false;
  // prefetch the shading stages
  for(const st of j.stages||[]){if(['nohq','smdi','ca','co','mc'].includes(st.kind)&&st.texture&&!/env_/i.test(st.texture))VEH.texGet(st.texture);}
  render();}).catch(err=>{e.err=err.message;e.loading=false;VEH.log('rvmat: '+path+' - '+err.message);});
 return e;};

// stage texture of a kind from a loaded rvmat
function stageTex(rv,kind){if(!rv||!rv.data)return null;
 for(const st of rv.data.stages||[]){if(st.kind===kind&&st.texture&&!/env_/i.test(st.texture))return st.texture;}
 return null;}
function isTransparentMat(rv,texPath){
 if(/_ca\.paa$/i.test(texPath||''))return true;
 if(!rv||!rv.data)return false;
 const d=rv.data;
 if(d.renderFlags&&d.renderFlags.some(f=>/nozwrite|alpha/i.test(String(f))))return true;
 if(Array.isArray(d.diffuse)&&d.diffuse.length>3&&d.diffuse[3]<0.999)return true;
 if(/glass|sklo/i.test(rv.path))return true;
 return false;}

// ---------------------------------------------------------------- component colours
const PALETTE=[];
for(let i=0;i<64;i++){const h=(i*0.618034)%1,s=0.55,l=0.55;
 const q=l<0.5?l*(1+s):l+s-l*s,p=2*l-q;const hue=(t)=>{t=(t+1)%1;if(t<1/6)return p+(q-p)*6*t;if(t<0.5)return q;if(t<2/3)return p+(q-p)*(2/3-t)*6;return p;};
 PALETTE.push([hue(h+1/3),hue(h),hue(h-1/3)]);}
VEH.compColor=function(i){return PALETTE[i%PALETTE.length];};

// ---------------------------------------------------------------- buffers
// face -> component index for geometry-type LODs (Component01.. selections)
function faceComponents(L){
 const nf=L.nfaces,out=new Int16Array(nf).fill(-1);
 const names=L.selNames.filter(n=>/^component\d+$/i.test(n)).sort();
 names.forEach((n,i)=>{for(const f of L.j.sels[n].f)out[f]=i;});
 L.compNames=names;return out;}

VEH.buildGeometry=function(L){
 R.init();
 const j=L.j,nf=L.nfaces;
 if(!nf){L.gl={tri:null,ntri:0,groups:[]};L.dirtyGeom=false;return;}
 const pos=L.curPos,nrm=j.normals;
 const comps=(L.cat==='geometry')?faceComponents(L):null;
 // group faces by (tex, mat, hidden-selection index from config)
 const groups=new Map();
 const hsel=(VEH.faceHiddenSel&&L.cat==='visual')?VEH.faceHiddenSel(L):null;
 for(let f=0;f<nf;f++){const hs=hsel?hsel[f]:-1;const k=(hs+1)*16777216+j.faceTex[f]*4096+j.faceMat[f];let g=groups.get(k);
  if(!g){g={tex:j.textures[j.faceTex[f]]||'',mat:j.materials[j.faceMat[f]]||'',hs:hs,faces:[],start:0,count:0};groups.set(k,g);}
  g.faces.push(f);}
 // proxy triangles are placeholders the engine never draws; hide them too
 if(!L.proxyFaces){L.proxyFaces=new Set();for(const n of L.selNames){if(/^proxy:/i.test(n))for(const f of j.sels[n].f)L.proxyFaces.add(f);}}
 if(L.proxyFaces.size){if(!L.hiddenFaces)L.hiddenFaces=new Set();for(const f of L.proxyFaces)L.hiddenFaces.add(f);}
 const STR=14;
 const data=new Float32Array(L.ntri*3*STR);
 let o=0,tri=0;
 const fn=[0,0,0];
 const tanOf=(a,b,c,ua,ub,uc)=>{// tangent along +u
  const e1=[b[0]-a[0],b[1]-a[1],b[2]-a[2]],e2=[c[0]-a[0],c[1]-a[1],c[2]-a[2]];
  const du1=ub[0]-ua[0],dv1=ub[1]-ua[1],du2=uc[0]-ua[0],dv2=uc[1]-ua[1];
  const r=du1*dv2-du2*dv1;if(Math.abs(r)<1e-12)return [1,0,0];
  const ir=1/r;return norm3([(e1[0]*dv2-e2[0]*dv1)*ir,(e1[1]*dv2-e2[1]*dv1)*ir,(e1[2]*dv2-e2[2]*dv1)*ir]);};
 const P=i=>[-pos[i*3],pos[i*3+1],pos[i*3+2]];           // file -> disp
 // an animated point's normal turns with it (file space), then file -> disp
 const rot=L.curRot,on=L.rotOn;
 const NR=(i,p)=>{if(i<0||i*3+2>=nrm.length)return null;const x=nrm[i*3],y=nrm[i*3+1],z=nrm[i*3+2];
  if(!rot||!on||!(on[p]>0))return [-x,y,z];const m=p*9;
  const a=rot[m]*x+rot[m+3]*y+rot[m+6]*z,b=rot[m+1]*x+rot[m+4]*y+rot[m+7]*z,c=rot[m+2]*x+rot[m+5]*y+rot[m+8]*z;
  const l=Math.hypot(a,b,c)||1;return [-a/l,b/l,c/l];};
 L.faceTri=new Int32Array(nf);                            // first triangle index of each face
 for(const g of groups.values()){
  g.start=tri*3;
  for(const f of g.faces){
   const nv=j.faceNV[f];if(nv<3||(L.hiddenFaces&&L.hiddenFaces.has(f))||(L.stateHidden&&L.stateHidden.has(f))){L.faceTri[f]=-1;continue;}
   L.faceTri[f]=tri;
   const vi=[j.faceV[f*4],j.faceV[f*4+1],j.faceV[f*4+2],j.faceV[f*4+3]];
   const ni=[j.faceN[f*4],j.faceN[f*4+1],j.faceN[f*4+2],j.faceN[f*4+3]];
   const uv=k=>[j.faceUV[f*8+k*2],j.faceUV[f*8+k*2+1]];
   const col=comps?VEH.compColor(comps[f]<0?63:comps[f]):[1,1,1];
   const a=P(vi[0]),b=P(vi[1]),c=P(vi[2]);
   // geometric normal (disp space) as fallback / for geometry LODs
   const e1=sub3(b,a),e2=sub3(c,a);const gn=cross(e1,e2);const gl_=Math.hypot(gn[0],gn[1],gn[2])||1;
   // RV front faces have an inward cross product in file space; the X flip
   // (a reflection) turns it outward here, so this already points out.
   fn[0]=gn[0]/gl_;fn[1]=gn[1]/gl_;fn[2]=gn[2]/gl_;
   const tg=tanOf(a,b,c,uv(0),uv(1),uv(2));
   const emit=(k)=>{const p=P(vi[k]);let n=(L.cat==='visual'||L.cat==='shadow')?NR(ni[k],vi[k]):null;if(!n)n=fn;
    const u=uv(k);
    data[o++]=p[0];data[o++]=p[1];data[o++]=p[2];data[o++]=n[0];data[o++]=n[1];data[o++]=n[2];
    data[o++]=u[0];data[o++]=u[1];data[o++]=col[0];data[o++]=col[1];data[o++]=col[2];
    data[o++]=tg[0];data[o++]=tg[1];data[o++]=tg[2];};
   emit(0);emit(1);emit(2);tri++;
   if(nv>=4){emit(0);emit(2);emit(3);tri++;}}
  g.count=tri*3-g.start;}
 if(!L.gl||!L.gl.tri)L.gl={tri:gl.createBuffer(),sel:gl.createBuffer(),edge:gl.createBuffer(),pts:gl.createBuffer(),nedge:0,npts:0};
 gl.bindBuffer(gl.ARRAY_BUFFER,L.gl.tri);gl.bufferData(gl.ARRAY_BUFFER,data,gl.DYNAMIC_DRAW);
 L.gl.ntri=tri*3;L.gl.groups=[...groups.values()];L.gl.stride=STR*4;
 L.triFace=new Int32Array(tri);for(let f=0;f<nf;f++){const t=L.faceTri[f];if(t<0)continue;L.triFace[t]=f;if(j.faceNV[f]>=4)L.triFace[t+1]=f;}
 L.dirtyGeom=false;L.edgesDirty=true;L.dirtySel=true;};

VEH.buildEdges=function(L){
 const j=L.j,nf=L.nfaces,pos=L.curPos;
 const seen=new Set(),arr=[];
 for(let f=0;f<nf;f++){const nv=j.faceNV[f];for(let k=0;k<nv;k++){const a=j.faceV[f*4+k],b=j.faceV[f*4+(k+1)%nv];
  const key=a<b?a*1048576+b:b*1048576+a;if(seen.has(key))continue;seen.add(key);
  arr.push(-pos[a*3],pos[a*3+1],pos[a*3+2],-pos[b*3],pos[b*3+1],pos[b*3+2]);}}
 gl.bindBuffer(gl.ARRAY_BUFFER,L.gl.edge);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(arr),gl.DYNAMIC_DRAW);
 L.gl.nedge=arr.length/3;L.edgesDirty=false;};

// selected faces (orange) + point list buffer
VEH.buildSelection=function(L){
 R.init();
 const j=L.j,pos=L.curPos;
 if(!L.gl||!L.gl.sel)L.gl=Object.assign(L.gl||{tri:null,ntri:0,groups:[]},{sel:gl.createBuffer(),edge:gl.createBuffer(),pts:gl.createBuffer(),nedge:0,npts:0});
 const faces=new Set(),pts=new Set();
 for(const n of VEH.sel){const s=VEH.selOf(L,n);if(!s)continue;for(const f of s.f)faces.add(f);for(const p of s.p)pts.add(p);}
 for(const f of VEH.picked.faces)faces.add(f);
 for(const p of VEH.picked.pts)pts.add(p);
 const arr=[];
 for(const f of faces){const nv=j.faceNV[f];if(nv<3)continue;
  const P=k=>{const i=j.faceV[f*4+k];return [-pos[i*3],pos[i*3+1],pos[i*3+2]];};
  const a=P(0),b=P(1),c=P(2);arr.push(...a,...b,...c);if(nv>=4){arr.push(...a,...c,...P(3));}}
 gl.bindBuffer(gl.ARRAY_BUFFER,L.gl.sel);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(arr),gl.DYNAMIC_DRAW);
 L.gl.nsel=arr.length/3;
 // points: all points that belong to no face (memory-like) + selected points
 const loose=[];
 if(!L.loosePts){const used=new Uint8Array(L.npts);for(let f=0;f<L.nfaces;f++)for(let k=0;k<j.faceNV[f];k++)used[j.faceV[f*4+k]]=1;
  L.loosePts=[];for(let i=0;i<L.npts;i++)if(!used[i])L.loosePts.push(i);}
 L.selPts=[...pts];
 L.dirtySel=false;};

// ---------------------------------------------------------------- proxies
VEH.proxyModel=function(path){
 const key=path.toLowerCase();
 let e=VEH.cache.proxy.get(key);
 if(e)return e;
 e={path:path,json:null,lods:null,err:null,loading:true,bbox:null};
 VEH.cache.proxy.set(key,e);
 VEH.api.proxy(path).then(j=>{e.json=j;e.loading=false;
  if(j.format==='ODOL'){e.bbox=j.bbox;e.odol=true;}
  else{e.lods=(j.lods||[]).map((l,i)=>VEH.buildLod(l,i));}
  render();}).catch(err=>{e.err=err.message;e.loading=false;VEH.log('proxy: '+path+' - '+err.message);render();});
 return e;};
// which LOD of the proxy model to show for a parent LOD
function proxyLodFor(e,parent){
 if(!e.lods||!e.lods.length)return null;
 let cand=null;
 if(parent.cat==='geometry'){cand=e.lods.find(L=>L.kind===parent.kind)||e.lods.find(L=>L.kind==='Geometry');}
 if(!cand)cand=e.lods.find(L=>L.cat==='visual');
 return cand||e.lods[0];}
// current frame (disp space matrix) of a proxy in LOD L
VEH.proxyFrame=function(L,pr){
 const P=i=>[L.curPos[i*3],L.curPos[i*3+1],L.curPos[i*3+2]];
 const tri=pr.tri.map(P);
 // origin at the right angle, long leg = Y, short leg = Z
 let bi=0,best=Infinity;
 for(let i=0;i<3;i++){const a=sub3(tri[(i+1)%3],tri[i]),b=sub3(tri[(i+2)%3],tri[i]);
  const la=Math.hypot(...a),lb=Math.hypot(...b);if(la<1e-9||lb<1e-9)continue;
  const c=Math.abs(dot3(a,b)/(la*lb));if(c<best){best=c;bi=i;}}
 const o=tri[bi];let a=sub3(tri[(bi+1)%3],o),b=sub3(tri[(bi+2)%3],o);
 if(Math.hypot(...a)<Math.hypot(...b)){const t=a;a=b;b=t;}
 const y=norm3(a);let z=sub3(b,VEH.v3.scale(y,dot3(b,y)));z=Math.hypot(...z)>1e-9?norm3(z):cross(y,[1,0,0]);
 const x=cross(y,z);
 return {o:o,x:x,y:y,z:z,scale:Math.hypot(...b)};};   // file space

// ---------------------------------------------------------------- draw helpers
function setAttribs(prog,stride){
 const a=prog.a;
 gl.enableVertexAttribArray(a.p);gl.vertexAttribPointer(a.p,3,gl.FLOAT,false,stride,0);
 if(a.n!==undefined&&a.n>=0){gl.enableVertexAttribArray(a.n);gl.vertexAttribPointer(a.n,3,gl.FLOAT,false,stride,12);}
 if(a.t!==undefined&&a.t>=0){gl.enableVertexAttribArray(a.t);gl.vertexAttribPointer(a.t,2,gl.FLOAT,false,stride,24);}
 if(a.c!==undefined&&a.c>=0){gl.enableVertexAttribArray(a.c);gl.vertexAttribPointer(a.c,3,gl.FLOAT,false,stride,32);}
 if(a.tg!==undefined&&a.tg>=0){gl.enableVertexAttribArray(a.tg);gl.vertexAttribPointer(a.tg,3,gl.FLOAT,false,stride,44);}}
function disableAttribs(prog){for(const k in prog.a){if(prog.a[k]>=0)gl.disableVertexAttribArray(prog.a[k]);}}

// line batch: arrays of [x,y,z,r,g,b,a]
const LB={pts:[],lines:[]};
function line(a,b,col){LB.lines.push(a[0],a[1],a[2],col[0],col[1],col[2],col[3]===undefined?1:col[3],b[0],b[1],b[2],col[0],col[1],col[2],col[3]===undefined?1:col[3]);}
function point(a,col){LB.pts.push(a[0],a[1],a[2],col[0],col[1],col[2],col[3]===undefined?1:col[3]);}
function flushLines(mvp,depth){
 const pr=R.progLine;gl.useProgram(pr.p);gl.uniformMatrix4fv(pr.u.mvp,false,new Float32Array(mvp));
 gl.bindBuffer(gl.ARRAY_BUFFER,R.bufLine);
 gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
 if(depth===false)gl.disable(gl.DEPTH_TEST);else gl.enable(gl.DEPTH_TEST);
 if(LB.lines.length){gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(LB.lines),gl.DYNAMIC_DRAW);
  gl.enableVertexAttribArray(pr.a.p);gl.vertexAttribPointer(pr.a.p,3,gl.FLOAT,false,28,0);
  gl.enableVertexAttribArray(pr.a.c);gl.vertexAttribPointer(pr.a.c,4,gl.FLOAT,false,28,12);
  gl.uniform1i(pr.u.round,0);gl.uniform1f(pr.u.psz,1);gl.drawArrays(gl.LINES,0,LB.lines.length/7);}
 LB.lines.length=0;gl.enable(gl.DEPTH_TEST);}
function flushPoints(mvp,size,depth){
 const pr=R.progLine;gl.useProgram(pr.p);gl.uniformMatrix4fv(pr.u.mvp,false,new Float32Array(mvp));
 gl.bindBuffer(gl.ARRAY_BUFFER,R.bufLine);
 gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
 if(depth===false)gl.disable(gl.DEPTH_TEST);
 if(LB.pts.length){gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(LB.pts),gl.DYNAMIC_DRAW);
  gl.enableVertexAttribArray(pr.a.p);gl.vertexAttribPointer(pr.a.p,3,gl.FLOAT,false,28,0);
  gl.enableVertexAttribArray(pr.a.c);gl.vertexAttribPointer(pr.a.c,4,gl.FLOAT,false,28,12);
  gl.uniform1i(pr.u.round,1);gl.uniform1f(pr.u.psz,size);gl.drawArrays(gl.POINTS,0,LB.pts.length/7);}
 LB.pts.length=0;gl.enable(gl.DEPTH_TEST);}

function drawGrid(){
 const bb=VEH.modelBBox();const ext=Math.max(6,Math.ceil(Math.max(Math.abs(bb[0][0]),Math.abs(bb[1][0]),Math.abs(bb[0][2]),Math.abs(bb[1][2]))*1.6));
 const y=0;
 for(let i=-ext;i<=ext;i++){const maj=i%5===0;const c=i===0?[0.8,0.8,0.85,0.7]:(maj?[0.5,0.5,0.56,0.45]:[0.36,0.36,0.42,0.22]);
  line([i,y,-ext],[i,y,ext],c);line([-ext,y,i],[ext,y,i],c);}}
function drawAxes(){
 // engine axes drawn at the origin: +X right (disp +X), +Y up, +Z forward (disp -Z)
 const L=0.6;line([0,0,0],[L,0,0],[1,0.3,0.3,1]);line([0,0,0],[0,L,0],[0.3,1,0.3,1]);line([0,0,0],[0,0,-L],[0.3,0.5,1,1]);}
function drawBox(mn,mx,col){
 const c=[[mn[0],mn[1],mn[2]],[mx[0],mn[1],mn[2]],[mx[0],mx[1],mn[2]],[mn[0],mx[1],mn[2]],[mn[0],mn[1],mx[2]],[mx[0],mn[1],mx[2]],[mx[0],mx[1],mx[2]],[mn[0],mx[1],mx[2]]];
 for(const [a,b] of [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]])line(c[a],c[b],col);}

// ---------------------------------------------------------------- material binding
function bindMaterial(pr,g,L,alphaMul){
 const view=VEH.view;
 let texPath=g.tex;let rv=null;
 // hidden selections: config textures/materials replace the face's own
 const hs=VEH.hiddenSel&&VEH.hiddenSel(L,g);
 if(hs){if(hs.tex)texPath=hs.tex;if(hs.mat)g.matEff=hs.mat;else g.matEff=g.mat;}else g.matEff=g.mat;
 if(view.shade==='rvmat'&&g.matEff){rv=VEH.rvmatGet(g.matEff);
  if(rv&&rv.err&&g.matEff!==g.mat&&g.mat)rv=VEH.rvmatGet(g.mat);}      // no *_e variant: fall back
 // faces without a texture take the rvmat's _co/_ca stage
 if(!texPath&&rv&&rv.data){texPath=stageTex(rv,'co')||stageTex(rv,'ca')||'';}
 if(view.shade==='flat')texPath='';
 // a livery open for this sheet: its base underneath, the layers' composite on top
 const lv=(texPath&&VEH.liv&&VEH.liv.bindFor)?VEH.liv.bindFor(texPath):null;
 if(lv&&lv.base)texPath=lv.base;
 gl.activeTexture(gl.TEXTURE4);gl.bindTexture(gl.TEXTURE_2D,lv?lv.tex:R.white);gl.uniform1i(pr.u.uLiv,4);gl.uniform1i(pr.u.hasLiv,lv?1:0);
 gl.activeTexture(gl.TEXTURE5);gl.bindTexture(gl.TEXTURE_2D,lv&&lv.mask?lv.mask:R.white);gl.uniform1i(pr.u.uLivMask,5);
 const te=texPath?VEH.texGet(texPath):null;
 gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,te&&te.ok?te.tex:R.white);gl.uniform1i(pr.u.uCo,0);gl.uniform1i(pr.u.hasCo,te&&te.ok?1:0);
 let hasNo=0,hasSm=0,hasMc=0;
 if(rv&&rv.data){
  const no=stageTex(rv,'nohq');const noE=no?VEH.texGet(no):null;
  if(noE&&noE.ok&&!no.startsWith('#(')){gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,noE.tex);hasNo=1;}
  const sm=stageTex(rv,'smdi');const smE=sm?VEH.texGet(sm):null;
  if(smE&&smE.ok){gl.activeTexture(gl.TEXTURE2);gl.bindTexture(gl.TEXTURE_2D,smE.tex);hasSm=1;}
  const mcP=stageTex(rv,'mc');const mcE=mcP&&!mcP.startsWith('#(')?VEH.texGet(mcP):null;
  if(mcE&&mcE.ok){gl.activeTexture(gl.TEXTURE3);gl.bindTexture(gl.TEXTURE_2D,mcE.tex);hasMc=1;}}
 // an E3M material names its own maps (PNG beside the model, green up as in glTF)
 const em=!hasNo&&view.shade!=='flat'&&VEH.model&&VEH.model.e3m&&(VEH.model.e3m.materials||[]).find(x=>(x.texture||'')===(g.tex||'')&&(x.source||'')===(g.mat||''));
 if(em&&em.maps&&em.maps.normal){const nE=VEH.texGet(em.maps.normal);
  if(nE&&nE.ok){gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,nE.tex);hasNo=1;}}
 gl.uniform1i(pr.u.uNo,1);gl.uniform1i(pr.u.hasNo,hasNo);gl.uniform1i(pr.u.uSm,2);gl.uniform1i(pr.u.hasSm,hasSm);gl.uniform1i(pr.u.uMc,3);gl.uniform1i(pr.u.hasMc,hasMc);
 const d=rv&&rv.data?rv.data:null;
 const v4=(a,def)=>{if(Array.isArray(a)&&a.length>=3)return [a[0],a[1],a[2],a.length>3?a[3]:1];return def;};
 // the BI Skin shader (character heads and bodies) keeps its rvmat colours on its own scale (ambient 4.4,
 // diffuse 0.29): read as a plain material it burns to flat white, so skin is shown as an ordinary lit surface
 const skin=!!(d&&Array.isArray(d.ambient)&&Math.max(d.ambient[0],d.ambient[1],d.ambient[2])>1.5);
 gl.uniform4fv(pr.u.uAmb,skin?[0.55,0.55,0.55,1]:v4(d&&d.ambient,[1,1,1,1]));
 gl.uniform4fv(pr.u.uDif,skin?[0.95,0.95,0.95,1]:v4(d&&d.diffuse,[1,1,1,1]));
 gl.uniform4fv(pr.u.uForced,skin?[0,0,0,0]:v4(d&&d.forcedDiffuse,[0,0,0,0]));
 gl.uniform4fv(pr.u.uEmis,skin?[0,0,0,0]:v4(d&&d.emmisive,[0,0,0,0]));
 gl.uniform4fv(pr.u.uSpec,v4(d&&d.specular,[0.2,0.2,0.2,1]));
 gl.uniform1f(pr.u.uSpecPow,d&&typeof d.specularPower==='number'?d.specularPower:30);
 gl.uniform1f(pr.u.uAlpha,alphaMul);
 return isTransparentMat(rv,texPath);}

// ---------------------------------------------------------------- main render
VEH.render=function(shotW,shotH){
 R.init();
 const shot=!!(shotW&&shotH);
 const w=shot?shotW:innerWidth,h=shot?shotH:innerHeight;
 if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h;}
 gl.viewport(0,0,w,h);
 {const s=VEH.view.sun===undefined?1:Math.max(0,Math.min(1,VEH.view.sun)),k=0.32+0.68*s;   // night: a darker backdrop
  gl.clearColor(0.105*k,0.11*k,0.125*Math.max(k,0.45),1);}
 gl.enable(gl.DEPTH_TEST);gl.depthMask(true);
 gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
 gl.disable(gl.CULL_FACE);
 const vm=viewMat(),proj=persp(0.9,w/h,Math.max(0.01,cam.dist*0.002),Math.max(200,cam.dist*40)),mvp=mul(proj,vm.m);
 const projectWH=(pDisp)=>{const X=mvp[0]*pDisp[0]+mvp[4]*pDisp[1]+mvp[8]*pDisp[2]+mvp[12],Y=mvp[1]*pDisp[0]+mvp[5]*pDisp[1]+mvp[9]*pDisp[2]+mvp[13],W=mvp[3]*pDisp[0]+mvp[7]*pDisp[1]+mvp[11]*pDisp[2]+mvp[15];
  if(W<=1e-6)return null;return [(X/W+1)/2*w,(1-Y/W)/2*h,W];};
 const savedProject=VEH.project;VEH.project=(p)=>projectWH(p);
 try{VEH._renderBody(w,h,vm,mvp,shot);}finally{VEH.project=savedProject;
  // hand the context back to the sculpt shader in a clean state
  disableAttribs(R.progMesh);disableAttribs(R.progLine);gl.useProgram(prog);
  gl.enableVertexAttribArray(loc.p);gl.enableVertexAttribArray(loc.t);gl.enableVertexAttribArray(loc.n);
  gl.depthMask(true);gl.disable(gl.BLEND);gl.disable(gl.CULL_FACE);}};
VEH._renderBody=function(w,h,vm,mvp,shot){
 const view=VEH.view;
 const labels=[];   // {p:[x,y], text, col, small}
 // grid + axes
 if(view.grid)drawGrid();
 if(view.axes)drawAxes();
 flushLines(mvp,true);
 const A=VEH.lods[VEH.activeLod];
 // ---- meshes
 const pr=R.progMesh;gl.useProgram(pr.p);
 gl.uniformMatrix4fv(pr.u.mvp,false,new Float32Array(mvp));
 gl.uniform3fv(pr.u.uEye,vm.eye);
 gl.uniform1f(pr.u.uSun,VEH.view.sun===undefined?1:VEH.view.sun);
 const bu=(!shot&&VEH.liv&&VEH.liv.brushUniform)?VEH.liv.brushUniform():null;
 gl.uniform1i(pr.u.hasBrush,bu?1:0);
 if(bu){gl.uniform4f(pr.u.uBrush,bu.p[0],bu.p[1],bu.p[2],bu.r);gl.uniform1f(pr.u.uBrushW,bu.w);
  gl.uniform3f(pr.u.uBrushCol,bu.erase?1:0.45,bu.erase?0.55:0.92,bu.erase?0.62:1);}
 const ident=VEH.m4.ident();
 const transparent=[];   // deferred draws: {L, g, model, alpha}
 const drawLodMesh=(L,model,nmat,alphaMul,isProxy)=>{
  if(!L.npts||!L.nfaces)return;
  if(L.dirtyGeom||!L.gl||!L.gl.tri)VEH.buildGeometry(L);
  gl.bindBuffer(gl.ARRAY_BUFFER,L.gl.tri);setAttribs(pr,L.gl.stride);
  gl.uniformMatrix4fv(pr.u.model,false,new Float32Array(model));
  gl.uniformMatrix3fv(pr.u.nmat,false,new Float32Array(nmat));
  gl.uniform1i(pr.u.flip,1);
  if(L.cat==='visual'||L.cat==='shadow'){
   // "Cull jako hra": the game draws one side of a face only. Both sides are
   // drawn here by default, which is why a mask whose border strip was wound
   // inside-out looked whole in the editor and had holes in game. Display
   // space mirrors X, so the game's clockwise front comes out counter-clockwise
   // = GL's default front: cull BACK.
   if(view.cull){gl.enable(gl.CULL_FACE);gl.cullFace(gl.BACK);}
   for(const g of L.gl.groups){
    if(view.hideUnselected&&L===A&&VEH.sel.size){/* draw only selected faces later */continue;}
    gl.uniform1i(pr.u.mode,0);
    const tr=bindMaterial(pr,g,L,alphaMul);
    if(tr){transparent.push({L:L,g:g,model:model,nmat:nmat,alpha:alphaMul});continue;}
    gl.drawArrays(gl.TRIANGLES,g.start,g.count);}
   if(view.cull)gl.disable(gl.CULL_FACE);}
  else{
   // geometry / memory-with-faces: component colours, translucent
   gl.uniform1i(pr.u.mode,2);gl.uniform1f(pr.u.uAlpha,Math.min(1,view.geoAlpha*alphaMul));
   gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);gl.depthMask(false);
   gl.enable(gl.CULL_FACE);gl.cullFace(gl.FRONT);gl.drawArrays(gl.TRIANGLES,0,L.gl.ntri);
   gl.cullFace(gl.BACK);gl.drawArrays(gl.TRIANGLES,0,L.gl.ntri);gl.disable(gl.CULL_FACE);
   gl.depthMask(true);gl.disable(gl.BLEND);}};
 const nmatOf=(m)=>[m[0],m[1],m[2],m[4],m[5],m[6],m[8],m[9],m[10]];
 for(const L of VEH.lods){if(!L.visible||L.cat==='memory')continue;drawLodMesh(L,ident,nmatOf(ident),1,false);}
 // a character next to the model (25_actor.js)
 if(VEH.actor&&VEH.actor.draw)VEH.actor.draw(drawLodMesh,nmatOf);
 // proxies of the active LOD (frames drawn later; meshes now)
 const proxyMats=[];
 if(A&&view.proxies&&A.proxies.length){
  for(const p of A.proxies){
   const fr=VEH.proxyFrame(A,p);
   // disp-space model matrix: file frame -> disp via the X flip on both sides
   const Fd=VEH.fileToDisp;const o=Fd(fr.o),x=Fd(fr.x),y=Fd(fr.y),z=Fd(fr.z);
   // proxy file space -> parent file space is (o + x*qx + y*qy + z*qz); with the disp flip
   // applied to q as well (qx -> -qx) the X column negates once more
   const model=VEH.m4.fromFrame(o,[-x[0],-x[1],-x[2]],y,z);
   p._frame=fr;p._model=model;proxyMats.push({p:p,model:model,fr:fr});
   if(view.proxyMesh){const e=VEH.proxyModel(p.path);
    if(e.lods){const PL=proxyLodFor(e,A);if(PL)drawLodMesh(PL,model,nmatOf(model),view.proxyAlpha===undefined?1:view.proxyAlpha,true);}}}}
 // deferred transparent groups
 if(transparent.length){gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);gl.depthMask(false);
  for(const t of transparent){gl.bindBuffer(gl.ARRAY_BUFFER,t.L.gl.tri);setAttribs(pr,t.L.gl.stride);
   gl.uniformMatrix4fv(pr.u.model,false,new Float32Array(t.model));gl.uniformMatrix3fv(pr.u.nmat,false,new Float32Array(t.nmat));
   gl.uniform1i(pr.u.mode,0);bindMaterial(pr,t.g,t.L,t.alpha);gl.drawArrays(gl.TRIANGLES,t.g.start,t.g.count);}
  gl.depthMask(true);gl.disable(gl.BLEND);}
 // ---- selection highlight on the active LOD
 if(A&&A.npts){
  if(A.dirtySel||!A.gl||!A.gl.sel)VEH.buildSelection(A);
  if(A.gl.nsel){gl.bindBuffer(gl.ARRAY_BUFFER,A.gl.sel);disableAttribs(pr);
   gl.enableVertexAttribArray(pr.a.p);gl.vertexAttribPointer(pr.a.p,3,gl.FLOAT,false,12,0);
   gl.vertexAttrib3f(pr.a.n,0,1,0);gl.vertexAttrib2f(pr.a.t,0,0);gl.vertexAttrib3f(pr.a.c,1,0.5,0.1);gl.vertexAttrib3f(pr.a.tg,1,0,0);
   gl.uniformMatrix4fv(pr.u.model,false,new Float32Array(ident));gl.uniformMatrix3fv(pr.u.nmat,false,new Float32Array(nmatOf(ident)));
   gl.uniform1i(pr.u.mode,1);gl.uniform4f(pr.u.uColor,1,0.5,0.12,view.hideUnselected?0.9:0.45);
   gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
   gl.enable(gl.POLYGON_OFFSET_FILL);gl.polygonOffset(-2,-2);gl.depthMask(false);
   gl.drawArrays(gl.TRIANGLES,0,A.gl.nsel);
   gl.depthMask(true);gl.disable(gl.POLYGON_OFFSET_FILL);gl.disable(gl.BLEND);}
  // hovered face
  if(VEH.hover&&VEH.hover.kind==='face'&&VEH.hover.L===A){
   const f=VEH.hover.f,j=A.j,pos=A.curPos,nv=j.faceNV[f];const P=k=>{const i=j.faceV[f*4+k];return [-pos[i*3],pos[i*3+1],pos[i*3+2]];};
   const arr=[...P(0),...P(1),...P(2)];if(nv>=4)arr.push(...P(0),...P(2),...P(3));
   gl.bindBuffer(gl.ARRAY_BUFFER,R.bufTmp);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(arr),gl.DYNAMIC_DRAW);
   gl.enableVertexAttribArray(pr.a.p);gl.vertexAttribPointer(pr.a.p,3,gl.FLOAT,false,12,0);
   gl.uniform1i(pr.u.mode,1);gl.uniform4f(pr.u.uColor,0.2,0.9,1,0.35);
   gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);gl.enable(gl.POLYGON_OFFSET_FILL);gl.polygonOffset(-3,-3);
   gl.drawArrays(gl.TRIANGLES,0,arr.length/3);gl.disable(gl.POLYGON_OFFSET_FILL);gl.disable(gl.BLEND);}}
 disableAttribs(pr);
 // ---- edges / wire
 const lp=R.progLine;gl.useProgram(lp.p);gl.uniformMatrix4fv(lp.u.mvp,false,new Float32Array(mvp));
 for(const L of VEH.lods){
  if(!L.visible||!L.nfaces||!L.gl)continue;
  const want=(L.cat==='visual'||L.cat==='shadow')?view.wire:(view.hullEdges||view.wire);
  if(!want)continue;
  if(L.edgesDirty||!L.gl.nedge)VEH.buildEdges(L);
  gl.bindBuffer(gl.ARRAY_BUFFER,L.gl.edge);
  gl.enableVertexAttribArray(lp.a.p);gl.vertexAttribPointer(lp.a.p,3,gl.FLOAT,false,12,0);
  gl.disableVertexAttribArray(lp.a.c);
  const col=L.cat==='visual'?[0.1,0.9,1,0.5]:[0.9,0.9,0.95,L===A?0.55:0.25];
  gl.vertexAttrib4f(lp.a.c,col[0],col[1],col[2],col[3]);
  gl.uniform1i(lp.u.round,0);gl.uniform1f(lp.u.psz,1);
  gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
  gl.drawArrays(gl.LINES,0,L.gl.nedge);gl.disable(gl.BLEND);}
 // ---- memory points, loose points, axes pairs
 const F=VEH.fileToDisp;
 const memLods=VEH.lods.filter(L=>L.visible&&(L.cat==='memory'||L===A));
 for(const L of memLods){
  if(!L.npts)continue;
  if(!L.loosePts){if(L.gl)VEH.buildSelection(L);else{L.loosePts=[];for(let i=0;i<L.npts;i++)L.loosePts.push(i);}}
  const isMem=L.cat==='memory';
  if(!isMem&&!L.loosePts.length)continue;
  const pos=L.curPos;
  const selPts=new Set(L===A?(L.selPts||[]):[]);
  // name lookup per point (first selection containing it) for labels
  if(!L.ptNames){L.ptNames=new Array(L.npts).fill(null);
   for(const n of L.selNames){if(/^proxy:/i.test(n))continue;const s=L.j.sels[n];
    if(s.p.length<=2&&s.f.length===0){for(const i of s.p)if(!L.ptNames[i])L.ptNames[i]=n;}}}
  const hoverPt=VEH.hover&&VEH.hover.kind==='pt'&&VEH.hover.L===L?VEH.hover.i:-1;
  for(const i of L.loosePts){const p=F([pos[i*3],pos[i*3+1],pos[i*3+2]]);
   const on=selPts.has(i),hv=i===hoverPt;
   point(p,on?[1,0.55,0.15,1]:(hv?[0.3,0.95,1,1]:(isMem?[1,0.92,0.35,0.95]:[0.7,0.7,0.8,0.9])));
   if(view.labels&&isMem&&L.ptNames[i]&&(L.loosePts.length<400||on||hv)){const sp=VEH.project(p,mvp);if(sp)labels.push({p:sp,text:L.ptNames[i],col:on?'#ffb060':'#ffe870',small:!on});}}
  // two-point selections = axes
  for(const n of L.selNames){const s=L.j.sels[n];if(s.p.length!==2||s.f.length)continue;
   const a=F([pos[s.p[0]*3],pos[s.p[0]*3+1],pos[s.p[0]*3+2]]),b=F([pos[s.p[1]*3],pos[s.p[1]*3+1],pos[s.p[1]*3+2]]);
   const on=VEH.sel.has(n);line(a,b,on?[1,0.55,0.15,1]:[1,0.92,0.35,0.6]);}}
 flushLines(mvp,true);flushPoints(mvp,9,true);
 // ---- proxy frames
 if(A&&view.proxies){
  const hoverPr=VEH.hover&&VEH.hover.kind==='proxy'?VEH.hover.sel:null;
  for(const {p,model,fr} of proxyMats){
   const o=VEH.m4.apply(model,[0,0,0]);
   const s=Math.max(0.12,Math.min(0.5,cam.dist*0.03));
   const X=VEH.m4.apply(model,[-s,0,0]),Y=VEH.m4.apply(model,[0,s,0]),Z=VEH.m4.apply(model,[0,0,s]);
   const on=VEH.sel.has(p.sel)||hoverPr===p.sel;
   line(o,X,on?[1,0.5,0.5,1]:[1,0.25,0.25,0.9]);line(o,Y,on?[0.6,1,0.6,1]:[0.25,1,0.25,0.9]);line(o,Z,on?[0.6,0.7,1,1]:[0.3,0.5,1,0.9]);
   // the triangle itself
   const T=p.tri.map(i=>F([A.curPos[i*3],A.curPos[i*3+1],A.curPos[i*3+2]]));
   line(T[0],T[1],[1,1,1,0.5]);line(T[1],T[2],[1,1,1,0.5]);line(T[2],T[0],[1,1,1,0.5]);
   point(o,on?[1,0.55,0.15,1]:[1,1,1,0.9]);
   const e=VEH.cache.proxy.get(p.path.toLowerCase());
   if(e&&e.odol&&e.bbox){const bb=e.bbox;const mn=bb[0],mx=bb[1];
    const c=[[mn[0],mn[1],mn[2]],[mx[0],mn[1],mn[2]],[mx[0],mx[1],mn[2]],[mn[0],mx[1],mn[2]],[mn[0],mn[1],mx[2]],[mx[0],mn[1],mx[2]],[mx[0],mx[1],mx[2]],[mn[0],mx[1],mx[2]]]
     .map(q=>VEH.m4.apply(model,[-q[0],q[1],q[2]]));
    for(const [a,b] of [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]])line(c[a],c[b],[0.8,0.8,0.9,0.6]);}
   if(view.labels){const sp=VEH.project(o,mvp);if(sp)labels.push({p:sp,text:p.path.split(/[\\/]/).pop()+'.'+String(p.index).padStart(3,'0')+(e&&e.err?' ✗':(e&&e.odol?' (ODOL)':'')),col:on?'#ffb060':'#e6e6f0',small:!on});}}}
 // bbox
 if(view.bbox&&A&&A.bbox){drawBox(F(A.bbox[0]).map((v,i)=>i===0?Math.min(v,F(A.bbox[1])[0]):v),F(A.bbox[1]).map((v,i)=>i===0?Math.max(v,F(A.bbox[0])[0]):v),[0.7,0.7,0.8,0.5]);}
 // marks (Claude / user annotations)
 for(const m of VEH.marks){const p=VEH.engToDisp(m.pos);const s=0.15;
  line([p[0]-s,p[1],p[2]],[p[0]+s,p[1],p[2]],[1,0.3,0.9,1]);line([p[0],p[1]-s,p[2]],[p[0],p[1]+s,p[2]],[1,0.3,0.9,1]);line([p[0],p[1],p[2]-s],[p[0],p[1],p[2]+s],[1,0.3,0.9,1]);
  const sp=VEH.project(p,mvp);if(sp)labels.push({p:sp,text:m.text||'',col:'#ff66dd',small:false});}
 if(VEH.drawExtra)VEH.drawExtra(line,point);
 flushLines(mvp,true);flushPoints(mvp,11,true);
 // gizmo
 if(VEH.drawGizmo)VEH.drawGizmo(mvp,line,point,flushLines,flushPoints);
 // ---- overlay labels
 let c;
 if(shot){c=VEH._shotOverlay||(VEH._shotOverlay=document.createElement('canvas'));c.width=w;c.height=h;}
 else c=VEH.overlay();
 const ctx=c.getContext('2d');ctx.clearRect(0,0,c.width,c.height);
 // focus marks go on first so labels and markers stay readable over them
 if(VEH.heat&&VEH.heat.paint2d)VEH.heat.paint2d(ctx,c);
 if(!shot&&VEH.liv&&VEH.liv.paint2d)VEH.liv.paint2d(ctx,c);
 if(labels.length){
  ctx.font='500 11px "Roboto Mono",monospace';ctx.textBaseline='middle';
  labels.sort((a,b)=>b.p[2]-a.p[2]);
  const taken=[];
  for(const l of labels){
   if(l.small&&labels.length>70)continue;      // crowded: only selected/hovered names
   const x=Math.round(l.p[0])+8,y=Math.round(l.p[1])-8;
   if(x<0||y<0||x>c.width||y>c.height)continue;
   let clash=false;for(const t of taken){if(Math.abs(t[0]-x)<70&&Math.abs(t[1]-y)<12){clash=true;break;}}
   if(clash&&l.small)continue;taken.push([x,y]);
   ctx.font=(l.small?'500 10px':'600 11px')+' "Roboto Mono",monospace';
   ctx.lineWidth=3;ctx.strokeStyle='rgba(0,0,0,0.8)';ctx.strokeText(l.text,x,y);ctx.fillStyle=l.col;ctx.fillText(l.text,x,y);}}
 // hover info box
 if(VEH.hover&&VEH.hover.text){ctx.font='500 11px "Roboto Mono",monospace';const t=VEH.hover.text.split('\n');
  const x=VEH.hover.sx+14,y=VEH.hover.sy+14;const wdt=Math.max(...t.map(s=>ctx.measureText(s).width))+14;
  ctx.fillStyle='rgba(15,15,18,0.88)';ctx.fillRect(x,y,wdt,t.length*15+8);ctx.strokeStyle='rgba(255,255,255,0.15)';ctx.strokeRect(x+0.5,y+0.5,wdt,t.length*15+8);
  ctx.fillStyle='#e8e8ee';t.forEach((s,i)=>ctx.fillText(s,x+7,y+12+i*15));}
 // The coordinate space and the key list used to be painted along the bottom
 // of the canvas as one long dot-separated string. Both now live in the dock:
 // the space as a badge in its header, the keys as a table in Nápověda.
};

// ---------------------------------------------------------------- picking
VEH.pick=function(e){
 const A=VEH.lods[VEH.activeLod];if(!A)return null;
 const r=ray(e);
 // ray in disp space -> file space: x negated
 const o=[-r.o[0],r.o[1],r.o[2]],d=[-r.d[0],r.d[1],r.d[2]];
 let best=null;
 // faces of the active LOD (skip when it is a memory LOD)
 if(A.nfaces){
  const j=A.j,pos=A.curPos;
  for(let f=0;f<A.nfaces;f++){
   const nv=j.faceNV[f];if(nv<3)continue;
   // never pick what is not drawn: a proxy's placeholder triangle is a metre
   // wide and sits in front of the panel it marks, so clicking the bodywork
   // beside a headlight used to report the headlight proxy instead
   if(A.hiddenFaces&&A.hiddenFaces.has(f))continue;
   const tris=nv>=4?[[0,1,2],[0,2,3]]:[[0,1,2]];
   for(const t of tris){
    const ia=j.faceV[f*4+t[0]],ib=j.faceV[f*4+t[1]],ic=j.faceV[f*4+t[2]];
    const a=[pos[ia*3],pos[ia*3+1],pos[ia*3+2]],b=[pos[ib*3],pos[ib*3+1],pos[ib*3+2]],c=[pos[ic*3],pos[ic*3+1],pos[ic*3+2]];
    const e1=sub3(b,a),e2=sub3(c,a),p=cross(d,e2),det=dot3(e1,p);
    if(Math.abs(det)<1e-12)continue;
    const inv=1/det,tv=sub3(o,a);const u=dot3(tv,p)*inv;if(u<0||u>1)continue;
    const q=cross(tv,e1);const v=dot3(d,q)*inv;if(v<0||u+v>1)continue;
    const tt=dot3(e2,q)*inv;if(tt>0.001&&(!best||tt<best.t))best={kind:'face',t:tt,f:f,L:A};}}}
 // points (memory LOD or loose points of active) and proxy origins: screen distance
 const mvp=VEH.mvp();
 const px=e.clientX,py=e.clientY;
 let bestPt=null;
 for(const L of VEH.lods){if(!L.visible||!(L.cat==='memory'||L===A))continue;
  if(!L.loosePts)continue;
  for(const i of L.loosePts){const sp=VEH.project(VEH.fileToDisp([L.curPos[i*3],L.curPos[i*3+1],L.curPos[i*3+2]]),mvp);if(!sp)continue;
   const dd=Math.hypot(sp[0]-px,sp[1]-py);if(dd<10&&(!bestPt||dd<bestPt.d))bestPt={kind:'pt',L:L,i:i,d:dd,w:sp[2]};}}
 if(VEH.view.proxies){for(const p of A.proxies){if(!p._model)continue;const sp=VEH.project(VEH.m4.apply(p._model,[0,0,0]),mvp);if(!sp)continue;
  const dd=Math.hypot(sp[0]-px,sp[1]-py);if(dd<12&&(!bestPt||dd<bestPt.d))bestPt={kind:'proxy',L:A,sel:p.sel,p:p,d:dd,w:sp[2]};}}
 if(bestPt){
  // a point in front of the hit face (or no face) wins
  if(!best||bestPt.w<=best.t*1.02)return bestPt;}
 if(best){best.p=[-(o[0]+d[0]*best.t),o[1]+d[1]*best.t,o[2]+d[2]*best.t];return best;}
 return null;};

let hoverTimer=0;
VEH.hoverUpdate=function(e){
 // a livery tool owns the cursor: no face tooltips over the brush
 if(VEH.liv&&VEH.liv.proj&&VEH.liv.tool&&VEH.liv.tool!=='off'){if(VEH.hover){VEH.hover=null;render();}return;}
 const now=performance.now();if(now-hoverTimer<30)return;hoverTimer=now;
 const h=VEH.pick(e);
 const A=VEH.lods[VEH.activeLod];
 if(h){h.sx=e.clientX;h.sy=e.clientY;
  if(h.kind==='face'){const names=VEH.faceSelections(A,h.f);
   const j=A.j;const tex=j.textures[j.faceTex[h.f]]||'(bez textury)',mat=j.materials[j.faceMat[h.f]]||'(bez rvmat)';
   h.text='faca #'+h.f+(j.faceNV[h.f]>=4?' (quad)':'')+'\n'+(names.length?names.join(', '):'(žádná selekce)')+'\n'+tex.split(/[\\/]/).pop()+' · '+mat.split(/[\\/]/).pop();}
  else if(h.kind==='pt'){const nm=(h.L.ptNames&&h.L.ptNames[h.i])||VEH.pointSelections(h.L,h.i).join(', ');
   const p=VEH.fileToUser([h.L.curPos[h.i*3],h.L.curPos[h.i*3+1],h.L.curPos[h.i*3+2]]);
   h.text=(nm||'bod #'+h.i)+'\n'+VEH.fmt3(p)+(h.L!==A?'\n('+h.L.label+')':'');}
  else if(h.kind==='proxy'){const fr=h.p._frame;const p=VEH.fileToUser(fr.o);
   const bone=VEH.pointSelections(A,h.p.tri[0]).filter(n=>!/^proxy:/i.test(n));
   h.text=h.p.path+'.'+String(h.p.index).padStart(3,'0')+'\n'+VEH.fmt3(p)+(bone.length?'\nv selekci: '+bone.join(', '):'');}}
 VEH.hover=h;render();};
VEH.faceSelections=function(L,f){const out=[];for(const n of L.selNames){if(/^component\d+$/i.test(n)&&L.cat!=='geometry')continue;if(L.j.sels[n].f.includes(f))out.push(n);}return out;};
VEH.pointSelections=function(L,i){const out=[];for(const n of L.selNames){if(L.j.sels[n].p.includes(i))out.push(n);}return out;};

VEH.click=function(e,d){
 const h=VEH.pick(e);
 const A=VEH.lods[VEH.activeLod];
 if(!h){if(!d.shift&&!d.ctrl&&!VEH.reviewActive){VEH.sel.clear();VEH.picked.faces.clear();VEH.picked.pts.clear();}
  VEH.afterSelChange();return;}
 if(h.kind==='face'){
  if(d.ctrl){// hand-pick faces for a new selection
   if(VEH.picked.faces.has(h.f))VEH.picked.faces.delete(h.f);else VEH.picked.faces.add(h.f);}
  else{const names=VEH.faceSelections(A,h.f).filter(n=>!/^proxy:/i.test(n));
   if(!d.shift){VEH.sel.clear();VEH.picked.faces.clear();VEH.picked.pts.clear();}
   if(names.length){// cycle through the selections of this face on repeated clicks
    const cur=names.find(n=>VEH.sel.has(n));let pick=names[0];
    if(cur&&!d.shift){pick=names[(names.indexOf(cur)+1)%names.length];}
    if(d.shift&&VEH.sel.has(pick))VEH.sel.delete(pick);else VEH.sel.add(pick);}}}
 else if(h.kind==='pt'){
  if(h.L!==A){VEH.setActiveLod(h.L.idx);}
  const names=VEH.pointSelections(h.L,h.i).filter(n=>!/^proxy:/i.test(n));
  if(d.ctrl){if(VEH.picked.pts.has(h.i))VEH.picked.pts.delete(h.i);else VEH.picked.pts.add(h.i);}
  else{if(!d.shift){VEH.sel.clear();VEH.picked.faces.clear();VEH.picked.pts.clear();}
   if(names.length)VEH.sel.add(names[0]);else VEH.picked.pts.add(h.i);}}
 else if(h.kind==='proxy'){
  if(!d.shift){VEH.sel.clear();VEH.picked.faces.clear();VEH.picked.pts.clear();}
  VEH.sel.add(h.sel);}
 VEH.afterSelChange();};
VEH.afterSelChange=function(){const A=VEH.lods[VEH.activeLod];if(A)A.dirtySel=true;
 VEH.ui&&VEH.ui.refreshSel&&VEH.ui.refreshSel();VEH.status();render();};

// screenshot of the viewport (GL canvas + label overlay), optionally at
// another size: the drawing buffer is resized for one frame and restored
VEH.screenshot=function(w,h){
 const shot=!!(w&&h);
 const W=shot?w:cv.width,H=shot?h:cv.height;
 if(shot)VEH.render(W,H);else VEH.render();
 const out=document.createElement('canvas');out.width=W;out.height=H;const ctx=out.getContext('2d');
 ctx.drawImage(cv,0,0,W,H);
 const lab=shot?VEH._shotOverlay:document.getElementById('vlab');
 if(lab)ctx.drawImage(lab,0,0,lab.width,lab.height,0,0,W,H);
 const url=out.toDataURL('image/png');
 if(shot)render();     // back to the window size
 return url;};
})();
