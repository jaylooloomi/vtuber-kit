"""pinkhood（粉髮貓耳連帽女孩）專用，座標全部量自她的 host.png，不能直接套到別的角色。
把帽子拆成內側、下半、上半，辮子和髮夾獨立出來，看得到的地方換回定稿圖的顏色，再畫閉眼線。
用法：先跑 fix.py，再跑 python pinkhood.py <工作資料夾>（要有 host.psd 和 host.png），輸出 .rgba 和 order.json。"""
import json, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from need import need
need("numpy", "PIL", "psd_tools", "cv2")
import cv2
cv2.setNumThreads(2)
import numpy as np
from PIL import Image
from psd_tools import PSDImage
if len(sys.argv)!=2: sys.exit("用法：python pinkhood.py <工作資料夾>")
N=1024; B=Path(sys.argv[1])
for f in("host.psd","host.png"):
    if not (B/f).is_file(): sys.exit(f"工作資料夾少了 {f}：{B/f}")
psd=PSDImage.open(B/"host.psd")
orig=np.array(Image.open(B/"host.png").convert("RGB")).astype(np.float32)
def full(n):
    c=Image.new("RGBA",(N,N)); l=next(l for l in psd.descendants() if l.name==n)
    c.paste(l.topil().convert("RGBA"),(l.left,l.top)); a=np.array(c).astype(np.float32); a[a[...,3]<16,3]=0; return a
def poly(pts,aa=4):
    m=np.zeros((N*aa,N*aa),np.uint8); cv2.fillPoly(m,[np.array([[int(x*aa),int(y*aa)] for x,y in pts],np.int32)],255)
    return cv2.resize(m,(N,N),interpolation=cv2.INTER_AREA).astype(np.float32)/255
K=lambda r:cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*r+1,2*r+1))
ero=lambda m,r:cv2.erode(m.astype(np.float32),K(r)); dil=lambda m,r:cv2.dilate(m.astype(np.float32),K(r))
def blur(m,s):
    if s<12: return cv2.GaussianBlur(m,(0,0),s)
    H,W=m.shape[:2]; q=4 if s<40 else 16   # 大範圍模糊在縮小圖上算
    return cv2.resize(cv2.GaussianBlur(cv2.resize(m,(max(1,W//q),max(1,H//q)),interpolation=cv2.INTER_AREA),(0,0),s/q),(W,H),interpolation=cv2.INTER_LINEAR)
def spread(rgb,w):
    """用附近看得到的顏色補滿看不到的地方。"""
    out=np.zeros_like(rgb); done=np.zeros(w.shape,np.float32)
    for s in (2,5,12,30,80,200):
        k=blur(w,s); c=blur(rgb*w[...,None],s)/np.maximum(k,1e-6)[...,None]
        t=np.clip(k*6,0,1)*(1-done); out+=c*t[...,None]; done+=t
    out+=c*(1-done)[...,None]
    return out*(1-w[...,None])+rgb*w[...,None]
def layer(rgb,a): return np.dstack([rgb,np.clip(a,0,1)*255]).astype(np.float32)
Y,X=np.mgrid[0:N,0:N].astype(np.float32)

top,back,front=full("topwear"),full("back hair"),full("front hair")
# ---- 帽子／外套分界（帽緣黑線的外側）----
LL=[(272,695),(290,704),(303,712),(320,719),(340,728),(360,736),(380,745),(400,755),(420,765),(440,776),(460,788),(480,803),(494,815)]
LI=[(494,815),(484,795),(472,776),(452,750),(432,728),(415,712)]
RI=[(612,716),(605,730),(590,750),(575,765),(560,783),(550,793),(540,806),(535,815)]
RL=[(535,815),(560,797),(580,784),(600,773),(620,760),(640,748),(660,738),(680,728),(700,718),(720,710),(728,706)]
jacket=poly([(0,690)]+[(262,690)]+LL+LI+[(415,640),(612,640)]+RI+RL+[(760,700),(N,690),(N,N),(0,N)])
pins_zone=poly([(341,320),(320,344),(304,362),(289,381),(276,400),(262,440),(770,440),(747,400),(731,380),(716,360),(701,340),(684,320)])
ta=top[...,3]/255
hood_a=ta*(1-jacket)*(1-pins_zone)
tip=np.clip((Y-728)/12,0,1)*(Y>728)
jack_a=ta*np.maximum(jacket,tip)*(1-pins_zone)
# 帽子整個外形（含開口）
sil=(hood_a>.5).astype(np.uint8); cs,_=cv2.findContours(cv2.morphologyEx(np.maximum(sil,(poly([(494,815),(535,815),(612,716),(415,712)])>.5).astype(np.uint8)),cv2.MORPH_CLOSE,K(3)),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)
sil=np.zeros((N,N),np.uint8); cv2.drawContours(sil,[max(cs,key=cv2.contourArea)],-1,1,-1); sil=sil.astype(np.float32)

# ---- 外套往帽緣底下延伸，帽子轉動時不露背景 ----
FL=[(252,699),(258,686),(284,676),(300,682),(320,691),(340,700),(380,717),(420,740),(460,772),(480,792),(494,815)]
FR=[(535,815),(560,789),(580,770),(600,753),(620,735),(640,720),(660,710),(680,700),(694,693),(708,694),(722,700),(733,709)]
under=np.maximum(poly(FL+[(x,y+3) for x,y in LL[:0:-1]]),poly(FR+[(x,y+3) for x,y in RL[-2::-1]]))
src=((jack_a>.98)&(top[...,:3].max(2)<95)).astype(np.float32); src=ero(src,2)
fill=spread(top[...,:3],src)
a=np.maximum(jack_a,under); w=np.where(jack_a>=under,1,jack_a)[...,None]
jacket_l=layer(top[...,:3]*w+fill*(1-w),a)

# ---- 後髮：後片、前面的辮子和捲髮 ----
bc,ba=back[...,:3],back[...,3]/255
skinny=((bc[...,1]-bc[...,2]>-4)&(bc[...,1]>110)&(ba>.3)&(Y<840)).astype(np.float32); skinny=np.clip(blur(dil(skinny,3),1.5)*1.3,0,1)
bc=bc*(1-skinny[...,None])+spread(bc,((ba>.9)&(skinny<.02)).astype(np.float32))*skinny[...,None]
zone=np.maximum(poly([(150,488),(335,488),(352,540),(375,600),(400,650),(425,660),(447,664),(452,700),(470,760),(470,N),(276,N),(272,800),(262,745),(248,708),(247,690),(249,664),(258,648),(236,640),(150,620)]),
                poly([(700,488),(860,488),(860,720),(676,720),(690,640),(705,560)]))
zf=blur(zone,3.5)
stray=poly([(150,630),(236,640),(258,648),(249,664),(247,690),(248,708),(262,745),(272,800),(276,N),(150,N)])
braid_a=ba*zf*(1-stray)
keep=np.maximum(1-ero(zone,14),stray)
hair_dark=np.array([150,58,92],np.float32)
rear_rgb=bc*keep[...,None]+hair_dark*(1-keep)[...,None]
hang=np.clip((700-Y)/20,0,1)
rear_a=ba*np.maximum(keep,hang)
inset=blur(ero(sil,22),2); inset=np.where(Y<540,inset,1)
rear=layer(rear_rgb,rear_a*inset); braid=layer(bc,braid_a)
front=layer(front[...,:3],front[...,3]/255*inset)

# ---- 髮夾：形狀自己描，顏色用原圖 ----
PINS=[[(331,362),(340,358),(378,350),(384,354),(384,362),(381,368),(345,375),(332,372)],[(312,348),(328,350),(338,358),(332,363),(322,357),(312,354)],
[(297,381),(303,375),(322,368),(331,369),(336,378),(325,384),(304,390),(298,388)],[(330,370),(336,367),(342,370),(349,378),(370,395),(371,399),(363,406),(356,404),(333,382)],
[(287,408),(291,402),(310,400),(340,402),(358,408),(364,414),(362,420),(355,422),(345,421),(340,416),(310,417),(292,418),(287,414)],
[(635,364),(640,360),(690,335),(700,331),(706,341),(695,352),(672,362),(660,369),(658,377),(645,378),(637,374)],[(659,366),(677,370),(677,375),(659,372)],
[(657,404),(676,378),(683,371),(695,370),(706,364),(712,360),(718,364),(716,371),(722,379),(722,386),(716,391),(695,386),(686,398),(677,408),(664,412),(658,409)]]
pm=np.max([poly(p) for p in PINS],0)
chroma=orig.max(2)-orig.min(2)
soft=np.clip((78-chroma)/28,0,1)*(dil(pm,2)>.5)
pin_a=blur(np.maximum(ero(pm,2),soft*np.clip((140-orig.max(2))/30,0,1)),.8)
pins=layer(orig,pin_a)
NECK=[(470,662),(480,665),(500,668),(516,669),(535,668),(552,665),(562,662)]   # 領口前緣

hood=layer(top[...,:3],hood_a*np.clip((782-Y)/34,0,1))
def band(l,lo,hi): o=l.copy(); o[...,3]*=np.clip(np.minimum(Y-lo,hi-Y),0,1); return o
# 由後到前
order=["back hair-1","handwear-l","handwear-r","topwear","neck","headwear-2","back hair-2","ears-r","ears-l","face","mouth",
 "eyewhite-r","eyewhite-l","irides-r","irides-l","front hair","eyebrow-l","eyebrow-r","eyelash-r","eyelash-l","headwear-3","headwear-4"]
nk=full("neck"); nk[...,3]*=poly([(440,500),(600,500),(600,NECK[-1][1])]+[p for p in NECK[::-1]]+[(440,NECK[0][1])])
nk[...,:3]=np.array([206,120,112],np.float32)   # 被下巴遮住的陰影膚色，看得到的部分後面會換成定稿圖
made={"neck":nk,"back hair-1":rear,"topwear":jacket_l,"headwear-2":band(hood,535,N+9),"back hair-2":braid,"front hair":front,"headwear-3":pins,"headwear-4":band(hood,-9,555)}
L={n:(made[n] if n in made else full(n)) for n in order}

# ---- 看得到的地方用定稿圖的像素；邊緣的灰色改成附近的顏色 ----
for n in order:
    if n in("mouth","headwear-3"): continue
    L[n][...,3]=np.clip((L[n][...,3]/255-.2)/.5,0,1)*255
seen=np.ones((N,N),np.float32); vis={}
for n in reversed(order): al=L[n][...,3]/255*(n!="mouth"); vis[n]=seen*al; seen=seen*(1-al)
nopin=1-np.clip(blur(dil(pin_a>.05,8),4)*1.6-.3,0,1)
mbox=poly([(480,586),(556,586),(556,616),(480,616)])
paper=dil(((orig.min(2)>225)&(seen>.5)).astype(np.float32),1)   # 白底和它的邊
eyes=np.max([L[k][...,3]/255 for k in L if k[:4] in('eyel','eyew','irid','eyeb')],0); eyes2=dil((eyes>.1).astype(np.float32),1); eyes=dil((eyes>.03).astype(np.float32),4)
over=dil((np.maximum(L["front hair"][...,3],np.maximum(L["face"][...,3],np.maximum(L["ears-r"][...,3],L["ears-l"][...,3])))>12).astype(np.float32),2)
nearhair=dil((L['front hair'][...,3]>12).astype(np.float32),3)
eyes3=dil(eyes2,3)
def recolor(n):
    al=L[n][...,3]/255; ys,xs=np.nonzero(al>0)
    q=(slice(max(0,ys.min()-24),ys.max()+25),slice(max(0,xs.min()-24),xs.max()+25))   # 只算有內容的範圍
    al,rgb,o,v=al[q],L[n][q][...,:3],orig[q],vis[n][q]
    own=((v>(.12 if n[:3]=='eye' or n=='irides-r' or n=='irides-l' or n[:4]=='head' else .3))&(paper[q]<.5)).astype(np.float32)
    k=np.maximum(blur(own,5),1e-4)[...,None]
    d=np.abs(blur(o*own[...,None],5)/k-blur(rgb*own[...,None],5)/k).max(2)
    w=own if n[:4] in('eyel','eyeb','face') else own*(d<70); trust=ero((al>.95).astype(np.float32),4)
    if n in("front hair","back hair-1"): w=w*nopin[q]; trust=np.maximum(trust,1-nopin[q])
    if n=="face": w=w*(1-mbox[q])
    if n[:9]=="back hair":
        w=w*(1-over[q]); src=((w>.9)&(al>.9)&(Y[q]<850)&(o[...,0]>195)&(o[...,0]-o[...,1]>75)).astype(np.float32)
        lum=rgb.mean(2); m=np.maximum(blur(al,9),1e-3); tex=np.clip(lum/np.maximum(blur(lum*al,9)/m,1),.74,1.2)
        hid=np.clip(spread(rgb*(1-src[...,None])+o*src[...,None],src)*np.dstack([tex**.45,tex*.97,tex**.9*.98]),0,255); t=(over[q]*(Y[q]<850))[...,None]
        edge=blur(dil(((v>.3)&(over[q]<.5)).astype(np.float32),5),2)[...,None]   # 貼著看得到的頭髮：沿用旁邊的顏色
        hid=hid*(1-edge)+spread(rgb*(1-w[...,None])+o*w[...,None],(w>.9).astype(np.float32))*edge
        rgb=rgb*(1-t)+hid*t; trust=np.maximum(trust,over[q])
    if n=="face": seenw=w.copy(); w=w*(1-nearhair[q]); trust=trust*(1-nearhair[q]*(v>.05))
    if n in("face","front hair"):
        w=w*(1-(eyes[q] if n=='face' else eyes2[q]))
        if n=="face": trust=trust*(1-eyes[q])   # 眼睛底下整片用周圍膚色補
        else: trust=np.maximum(trust,eyes2[q]*ero((al>.95).astype(np.float32),1))
    good=np.maximum(w,trust)[...,None]; base=rgb*(1-w[...,None])+o*w[...,None]
    src=(good[...,0]>.9).astype(np.float32); fill=spread(base,src)
    if n=="face":   # 眼皮只用亮的膚色補，不混到瀏海陰影
        lid=eyes[q]*(Y[q]<600); g2=spread(base,src*ero((base[...,1]>np.where(Y[q]>515,170,200)).astype(np.float32),2)); fill=fill*(1-lid[...,None])+g2*lid[...,None]
        e=np.maximum(blur(lid,2.5),np.clip(blur(lid,9)*1.5,0,1)*np.clip((Y[q]-515)/12,0,1))[...,None]*(al>.95)[...,None]*(Y[q]>428)[...,None]; base=base*(1-e)+g2*e
    out=base*good+fill*(1-good)
    if n=="face":
        z=(seenw*nearhair[q]*(1-eyes[q])*(1-mbox[q])*(np.abs(o-fill).max(2)<38))[...,None]; out=out*(1-z)+o*z
    if n=="front hair":
        core=ero((al>.95).astype(np.float32),3); hs=((core>.5)&(eyes3[q]<.5)&(o[...,0]>190)&(o[...,0]-o[...,1]>60)).astype(np.float32)
        flat=spread(o,hs); rim=np.clip(blur(1-ero((al>.5).astype(np.float32),1),.8),0,1)[...,None]*.6
        flat=flat*(1-rim)+np.array([150,56,84],np.float32)*rim
        z=(blur(eyes3[q],1.5)*(1-ero(core,2)))[...,None]; out=out*(1-z)+flat*z
    L[n][q][...,:3]=out
with ThreadPoolExecutor(4) as ex: list(ex.map(recolor,[n for n in order if n not in("mouth","headwear-3")]))
for n in("eyebrow-l","eyebrow-r"):
    a=L[n][...,3]/255; bg=spread(orig,(1-dil((a>.02).astype(np.float32),3)))
    k=np.clip(((bg-orig).max(2)-10)/45,0,1)*np.minimum(a*1.5,1)
    L[n]=layer(np.clip((orig-bg*(1-k[...,None]))/np.maximum(k,.05)[...,None],0,255),k)
for n in("eyelash-l","eyelash-r"): L[n][...,3]*=np.clip((247-L[n][...,0])/26,0,1)
# 閉眼線：兩頭漸細、弧度小
def lid(x0,x1,y,arch,mirror):
    t=np.linspace(0,1,120); xs=x0+t*(x1-x0); ys=y-arch*np.sin(np.pi*t)+5*(1-t)**2
    w=7.2*np.minimum(1,(t/.10+.35))*np.clip((1-t)/.62,0,1)**.8
    up=[(a,b-c*.6) for a,b,c in zip(xs,ys,w)]; dn=[(a,b+c*.4) for a,b,c in zip(xs[::-1],ys[::-1],w[::-1])]
    ps=[up+dn,[(x0+12,y-3),(x0-9,y+2),(x0-13,y-1),(x0+2,y+8)],[(x0+16,y+2),(x0+1,y+13),(x0+26,y+3)]]
    for i in(1,2):
        m=np.max([poly([((mirror-a) if i==2 else a,b) for a,b in p]) for p in ps],0)
        layer(np.full((N,N,3),(52,14,30),np.float32),m).round().astype("uint8").tofile(B/f"eye_close-{i}.rgba")
lid(345,472,529,9,1037)
# 嘴巴底下補膚色；閉嘴線直接從定稿圖取
sk=spread(orig,((1-dil(mbox,1))*(vis["face"]>.9)).astype(np.float32))
f=blur(mbox,1.5)[...,None]; f=np.maximum(f,mbox[...,None]); L["face"][...,:3]=L["face"][...,:3]*(1-f)+sk*f
m=np.clip((np.abs(orig-sk).max(2)-14)/60,0,1)*poly([(484,588),(552,588),(552,609),(484,609)])
mc=np.where(m[...,None]>.02,(orig-sk*(1-m[...,None]))/np.maximum(m,.02)[...,None],orig)
np.clip(layer(np.clip(mc,0,255),m),0,255).round().astype("uint8").tofile(B/"mouth_close.rgba")
# 兩片帽子重疊處要一樣
ov=(Y>535)&(Y<555); L["headwear-2"][ov,:3]=L["headwear-4"][ov,:3]

# ---- 帽子內側：用原圖看得到的深紫紅往裡面補 ----
seen=np.ones((N,N),np.float32)
for n in order: seen*=1-L[n][...,3]/255
inner_src=ero(((seen>.97)&(ero(sil,3)>.5)).astype(np.float32),2)
print("帽內可取樣像素",int(inner_src.sum()),"中位色",np.median(orig[inner_src>0],0))
ia=blur(ero(sil,7),1.2)*(Y<800)
inner=spread(orig,inner_src)
fold=poly([(556,636),(640,636),(706,668),(700,694),(612,718),(556,718)])
dk=inner_src*(orig.max(2)<75)*(fold>.5); fw=(blur(fold,4)*(1-inner_src))[...,None]
inner=inner*(1-fw)+spread(orig,dk)*fw
L["headwear-1"]=layer(inner,ia); order=["headwear-1"]+order

edge=(Y>=1021)|((Y>=1014)&(blur(orig.min(2),1)>150)&(orig.max(2)-orig.min(2)<40))
for n in order: L[n][edge,3]=0
for n in order: np.asarray(L[n]).clip(0,255).round().astype("uint8").tofile(B/f"{n}.rgba")
names=[]
for n in order: names+=["mouth_close","mouth_open"] if n=="mouth" else [n]
i=names.index("eyelash-l")+1; names[i:i]=["eye_close-1","eye_close-2"]
(B/"order.json").write_text(json.dumps(names),encoding="utf-8")
