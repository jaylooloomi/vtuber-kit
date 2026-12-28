"""From studio/, run against the local server to test layer seams before projection."""
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox','--disable-accelerated-2d-canvas'])
    page=browser.new_page()
    page.goto('http://127.0.0.1:8833/NOTICE.md')
    print(page.evaluate("""async()=>{
      const {avatars}=await import('./avatars.js'),{paintBody}=await import('./body.js')
      const {loadViews,chooseView}=await import('./views.js')
      const canvas=document.createElement('canvas'),c=canvas.getContext('2d',{willReadFrequently:true})
      let failures=[],count=0
      for(const [i,a] of avatars.entries()){
        const base=await loadViews(a)
        for(const dir of [-1,0,1]){
          const {img,a:model}=chooseView(base,a,dir)
          const w=canvas.width=img.width,h=canvas.height=img.height
          c.drawImage(img,0,0)
          const src=c.getImageData(0,0,w,h).data
          for(const sign of [-1,1]){
            c.clearRect(0,0,w,h)
            paintBody(c,img,model,{x:dir?sign*.14:sign,y:sign,brow:sign,roll:-sign,swing:-sign})
            const dst=c.getImageData(0,0,w,h).data
            let holes=0
            for(let k=3;k<dst.length;k+=4)if(src[k]===255&&dst[k]<240)holes++
            if(holes)failures.push([i+1,dir,sign,holes])
            count++
          }
        }
      }
      if(failures.length)throw Error(JSON.stringify(failures))
      return count
    }"""))
    browser.close()
