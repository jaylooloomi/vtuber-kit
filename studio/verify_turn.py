"""Check rendered motion across the old angle cutoffs, in both directions."""
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox','--disable-accelerated-2d-canvas'])
    page=browser.new_page()
    page.goto('http://127.0.0.1:8833/NOTICE.md')
    print(page.evaluate("""async()=>{
      const {avatars}=await import('./avatars.js'),{draw,prepare}=await import('./render.js')
      const c=document.createElement('canvas')
      c.width=640;c.height=800
      const ctx=c.getContext('2d')
      const sample=document.createElement('canvas')
      sample.width=160;sample.height=200
      const sc=sample.getContext('2d',{willReadFrequently:true})
      let peak=0,frames=0,pairs=0
      for(const [i,a] of avatars.entries()){
        const img=new Image();img.src=a.src;await img.decode()
        await prepare(img,a)
        for(const sign of [-1,1]){
          let old
          for(const x of [.68,.70,.82,.84]){
            draw(ctx,img,a,-1,0,0,{x:x*sign,tracking:true})
            sc.clearRect(0,0,160,200)
            sc.drawImage(c,0,0,160,200)
            const pixels=sc.getImageData(0,0,160,200).data
            frames++
            if(old){
              let delta=0
              for(let k=0;k<pixels.length;k++)delta+=Math.abs(old[k]-pixels[k])
              delta/=pixels.length
              if(!(delta>0 && delta<4))throw Error([a.name,x,sign,delta])
              peak=Math.max(peak,delta)
              pairs++
              old=null
            }else old=pixels
          }
        }
      }
      return {frames,pairs,peak}
    }"""))
    browser.close()
