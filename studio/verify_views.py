"""Exercise all 80 models at all three angles in headless Chromium."""
import base64
from pathlib import Path
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox','--disable-webgl','--disable-accelerated-2d-canvas'])
    page=browser.new_page()
    page.goto('http://127.0.0.1:8833/NOTICE.md')
    page.on('console',lambda msg: print(msg.text,flush=True) if msg.text.startswith('OK') else None)
    result=page.evaluate("""async()=>{
      const {avatars}=await import('./avatars.js'),{draw,prepare}=await import('./render.js')
      const {loadViews,chooseView}=await import('./views.js')
      const {motions}=await import('./motions.js')
      const canvas=document.createElement('canvas')
      canvas.width=640;canvas.height=800
      const c=canvas.getContext('2d',{willReadFrequently:true})
      const sheets=Array.from({length:4},()=>{
        const sheet=document.createElement('canvas');sheet.width=1920;sheet.height=1000
        return sheet.getContext('2d')
      })
      let frames=0
      for(const [i,a] of avatars.entries()){
        const img=await loadViews(a)
        for(const x of [-1,0,1]){
          const {img:art,a:view}=chooseView(img,a,x)
          await prepare(art,view)
          c.clearRect(0,0,640,800)
          c.drawImage(art,0,0)
          const {width:w,height:h}=art
          if(w<180||h<280||w>600||h>600)throw Error([i,x,w,h])
          const rgba=c.getImageData(0,0,w,h).data
          for(let k=0;k<w*h;k++){
            if(rgba[k*4+3]&&(k<w||k>=w*(h-1)||!(k%w)||k%w===w-1))throw Error('border '+[i,x])
          }
          draw(c,art,view,-1,0,0,{x:0})
          const sheet=sheets[Math.floor(i/20)]
          sheet.drawImage(canvas,(i%4*3+x+1)*160,Math.floor(i%20/4)*200,160,200)
          for(const j of motions.keys()){
            const t=[.65,1.4,2.15][(j+x+1)%3]
            draw(c,art,view,j,t,0,{x:x*.1,brow:.25,gazeX:x*.3,roll:.1})
            const data=c.getImageData(0,0,640,800).data
            let n=0
            for(let k=3;k<data.length;k+=124)if(data[k]>128)n++
            if(n<1200||n>13000)throw Error([i,j,x,n])
            frames++
          }
        }
        if((i+1)%5===0)console.log('OK '+(i+1))
      }
      return [frames,sheets.map(c=>c.canvas.toDataURL())]
    }""")
    assert result[0]==12000
    for i,data in enumerate(result[1]):
        Path(__file__).with_name(f'views-{i+1}.png').write_bytes(base64.b64decode(data.split(',')[1]))
    print(result[0])
    browser.close()
