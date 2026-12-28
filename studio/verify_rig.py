"""Run with Playwright while studio is served locally on port 8833."""
import base64
from pathlib import Path
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
    page=browser.new_page()
    page.goto('http://127.0.0.1:8833/NOTICE.md')
    result=page.evaluate("""async()=>{
      const {avatars}=await import('./avatars.js'),{draw,prepare}=await import('./render.js')
      const sheet=document.createElement('canvas'),canvas=document.createElement('canvas')
      canvas.width=640;canvas.height=800;sheet.width=1000;sheet.height=960
      const c=canvas.getContext('2d',{willReadFrequently:true}),sc=sheet.getContext('2d')
      sc.fillStyle='#29263a';sc.fillRect(0,0,1000,960)
      const sample=[0,22,52,65]
      let count=0
      for(const [i,a] of avatars.entries()){
        const img=await (await import('./views.js')).loadViews(a)
        await prepare(img,a)
        const hashes=new Set()
        for(const [j,s] of [{x:-1,y:-.25,roll:-.3},{},{x:1,y:.25,roll:.3},{left:1,right:1},{mouth:1,round:.5},{left:1},{right:1},{mouth:.7,smile:1},{y:-1},{y:1},{x:-1,left:1,right:1,mouth:1},{x:1,left:1,right:1,mouth:1}].entries()){
          draw(c,img,a,-1,0,0,s)
          const data=c.getImageData(0,0,640,800).data
          let hash=0,n=0
          for(let k=0;k<data.length;k+=16){
            if(data[k+3]>128)n++
            hash=Math.imul(hash^data[k]^data[k+3],16777619)
          }
          if(n<9000||n>90000)throw Error([i,j,n])
          hashes.add(hash)
          if(sample.includes(i)&&j<5)sc.drawImage(canvas,0,16,640,768,j*200,sample.indexOf(i)*240,200,240)
          count++
        }
        if(hashes.size!==12)throw Error('duplicate poses '+a.name+' '+hashes.size)
      }
      return [count,sheet.toDataURL()]
    }""")
    print(result[0])
    Path(__file__).with_name('poses.png').write_bytes(base64.b64decode(result[1].split(',')[1]))
    browser.close()
