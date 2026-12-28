"""Render 16-frame WebGL2 inspection reels. Run from studio with port 8833 serving it."""
import base64
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from playwright.sync_api import sync_playwright

groups = [int(x) for x in sys.argv[1:]] or [1, 17, 33, 49, 65]
if not set(groups) <= {1, 17, 33, 49, 65}:
    raise SystemExit('Use the first ID of each group: 1 17 33 49 65')
Path('qa').mkdir(exist_ok=True)
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox','--disable-accelerated-2d-canvas','--enable-unsafe-swiftshader'])
    t=b.new_page()
    t.goto('http://127.0.0.1:8833/NOTICE.md')
    t.evaluate("""async()=>{
 if(!document.createElement("canvas").getContext("webgl2"))throw Error("WebGL2 required")
 const {avatars}=await import('./avatars.js'),{draw,prepare}=await import('./render.js')
 const canvas=document.createElement('canvas'),out=document.createElement('canvas')
 canvas.width=640;canvas.height=800;out.width=960;out.height=800
 const c=canvas.getContext('2d'),o=out.getContext('2d')
 window.load=async ids=>{
 window.models=[]
 for(const i of ids){
 const img=new Image(),a=avatars[i-1];img.src=a.src;await img.decode()
 const m=await prepare(img,a)
 if(!m.rig.torso||m.parts.length!==24)throw Error(i)
 models.push({img,a,i})
 }}
 window.frame=(j,n)=>{
 o.fillStyle='#242539';o.fillRect(0,0,960,800)
 for(const [k,{img,a,i}] of models.entries()){
 const x=.94*Math.sin(j*2*Math.PI/n),blink=Math.max(0,Math.min(1,1-(Math.abs(j-3)-.45)/1.55))
 const s={tracking:true,x,y:.4*x,roll:-.36*x,body:.68*x,mouth:Math.max(0,.82*Math.sin(j*1.21)),round:.4+.4*Math.cos(j),smile:.25,left:blink,right:blink,gazeX:-.23*x}
 draw(c,img,a,-1,0,0,s,.26*Math.cos(j*2*Math.PI/n))
 const sc=Math.min(430/img.width,570/img.height),w=a.d*sc*(a.style?6.7:6.25)
 const u=320+(a.x-img.width/2)*sc,v=419+(a.e-img.height/2)*sc
 const l=k%4*240,h=Math.floor(k/4)*200
 o.drawImage(canvas,u-w*.5,v-w*(a.style?.23:.31),w,w*5/6,l,h,240,200)
 o.fillStyle='#181828';o.fillRect(l,h,26,19);o.fillStyle='white';o.font='14px sans-serif';o.fillText(i,l+4,h+15)
 }
 return out.toDataURL('image/jpeg',.95)
 }
 }""")
    for first in groups:
        ids = list(range(first, first+16))
        t.evaluate('ids=>load(ids)', ids)
        output = f'qa/{first:02d}-{first+15:02d}.mp4'
        with TemporaryDirectory() as tmp:
            for j in range(16):
                data = t.evaluate('j=>frame(j,16)', j)
                Path(tmp, f'{j:02d}.jpg').write_bytes(base64.b64decode(data.split(',')[1]))
            subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-framerate', '10',
                            '-i', str(Path(tmp, '%02d.jpg')), '-pix_fmt', 'yuv420p',
                            '-crf', '15', output], check=True)
        print(output, flush=True)
    b.close()
