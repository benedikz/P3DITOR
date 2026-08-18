# -*- coding: utf-8 -*-
r"""Rychly nahledovy renderer MLOD p3d (painter's algorithm, texturovane facy
prumernou barvou UV regionu + lambert stinovani). Vystup PNG se 3 pohledy."""
import io, math, struct, sys, os
from PIL import Image, ImageDraw

def read_mlod(path):
    d = open(path,'rb').read()
    assert d[:4]==b'MLOD'
    i = 12
    assert d[i:i+4]==b'P3DM'
    npts,nnorm,nfaces = struct.unpack_from('<iii', d, i+12)
    i += 28
    pts=[]
    for k in range(npts):
        x,y,z,_ = struct.unpack_from('<fffi', d, i); pts.append((x,y,z)); i+=16
    norms=[]
    for k in range(nnorm):
        norms.append(struct.unpack_from('<fff', d, i)); i+=12
    faces=[]
    for k in range(nfaces):
        nv = struct.unpack_from('<i', d, i)[0]; i+=4
        vs=[]
        for s in range(4):
            pi,ni,u,v = struct.unpack_from('<iiff', d, i); i+=16
            if s<nv: vs.append((pi,ni,u,v))
        i+=4
        j=d.index(b'\x00',i); i=j+1
        j=d.index(b'\x00',i); i=j+1
        faces.append(vs)
    return pts,norms,faces

def render(path, texpng, out, views=None):
    pts,norms,faces = read_mlod(path)
    tex = Image.open(texpng).convert("RGB") if texpng else None
    S=520; PAD=30
    if views is None:
        views = [("front", lambda p:( p[0], p[1]), lambda p: p[2]),
                 ("side",  lambda p:( p[2], p[1]), lambda p:-p[0]),
                 ("3q",    lambda p:( 0.7*p[0]+0.7*p[2], p[1]+0.25*(0.7*p[0]-0.7*p[2])), lambda p:(p[0]-p[2]))]
    img = Image.new("RGB",(S*len(views),S),(28,28,32))
    xs=[p[0] for p in pts]; ys=[p[1] for p in pts]; zs=[p[2] for p in pts]
    for vi,(name,proj,depth) in enumerate(views):
        px=[proj(p) for p in pts]
        minx=min(a for a,b in px); maxx=max(a for a,b in px)
        miny=min(b for a,b in px); maxy=max(b for a,b in px)
        sc=(S-2*PAD)/max(maxx-minx, maxy-miny, 1e-6)
        def spt(p):
            a,b = proj(p)
            return (vi*S+PAD+(a-minx)*sc, S-PAD-(b-miny)*sc)
        order = sorted(range(len(faces)), key=lambda k: sum(depth(pts[v[0]]) for v in faces[k])/max(len(faces[k]),1))
        dr = ImageDraw.Draw(img)
        L = (0.5,0.75,0.45)
        for k in order:
            f=faces[k]
            if len(f)<3: continue
            # backface culling: zaporna 2D plocha (cw) = odvracena faca
            pp=[spt(pts[v[0]]) for v in f]
            area=0.0
            for q in range(len(pp)):
                x1,y1=pp[q]; x2,y2=pp[(q+1)%len(pp)]
                area += x1*y2 - x2*y1
            if area <= 0: continue   # (otoceno po empirii)
            n = norms[f[0][1]] if f[0][1]<len(norms) else (0,1,0)
            lam = max(0.25, n[0]*L[0]+n[1]*L[1]+n[2]*L[2])
            def sample(cu, cv):
                tx=min(tex.width-1,max(0,int(cu*tex.width))); ty=min(tex.height-1,max(0,int(cv*tex.height)))
                r=g=b=c=0
                for dx in range(-2,3):
                    for dy in range(-2,3):
                        xx=min(tex.width-1,max(0,tx+dx)); yy=min(tex.height-1,max(0,ty+dy))
                        pr,pg,pb = tex.getpixel((xx,yy)); r+=pr; g+=pg; b+=pb; c+=1
                return (int(r/c*lam), int(g/c*lam), int(b/c*lam))
            if tex and len(f)==4:
                # quad = bilinear pas 0->1 / 3->2: M slabu, at jsou videt pruhy
                M=14
                P=[pts[v[0]] for v in f]; U=[(v[2],v[3]) for v in f]
                def lerp(a,b,t): return tuple(a[q]+(b[q]-a[q])*t for q in range(len(a)))
                for si in range(M):
                    t0,t1 = si/float(M), (si+1)/float(M)
                    c0,c1 = lerp(P[0],P[1],t0), lerp(P[0],P[1],t1)
                    c3,c2 = lerp(P[3],P[2],t0), lerp(P[3],P[2],t1)
                    uv0 = lerp(U[0],U[1],(t0+t1)/2); uv1 = lerp(U[3],U[2],(t0+t1)/2)
                    col = sample((uv0[0]+uv1[0])/2,(uv0[1]+uv1[1])/2)
                    dr.polygon([spt(c0),spt(c1),spt(c2),spt(c3)], fill=col)
                continue
            if tex:
                cu=sum(v[2] for v in f)/len(f); cv=sum(v[3] for v in f)/len(f)
                col = sample(cu,cv)
            else:
                col=(int(200*lam),)*3
            poly=[spt(pts[v[0]]) for v in f]
            dr.polygon(poly, fill=col)
        dr.text((vi*S+8,6), name, fill=(200,200,200))
    img.save(out)
    print("render:", out, "(%d pts, %d faces)"%(len(pts),len(faces)))

if __name__=="__main__":
    render(sys.argv[1], sys.argv[2] if len(sys.argv)>2 else None, sys.argv[3] if len(sys.argv)>3 else "render.png")
