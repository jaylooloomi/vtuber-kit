"""Run alongside python -m http.server 8833 in studio/."""
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
    page=b.new_page()
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto('http://localhost:8833/?obs=1&avatar=80')
    page.wait_for_timeout(500)
    assert page.locator('canvas').evaluate("c=>c.toDataURL().length>20000")
    print(page.evaluate("""async()=>{
      const {avatars}=await import('./avatars.js'),{motions}=await import('./motions.js'),{draw,prepare}=await import('./render.js')
      if(avatars.length!==80||new Set(motions).size!==50)throw Error('count')
      const canvas=document.createElement('canvas')
      canvas.width=640;canvas.height=800
      const ctx=canvas.getContext('2d',{willReadFrequently:true})
      const sheet=document.createElement('canvas')
      sheet.width=1200;sheet.height=1200
      const sc=sheet.getContext('2d')
      document.body.replaceChildren(sheet)
      sheet.id='sheet'
      let total=0
      for(const [i,a] of avatars.entries()){
        const img=await (await import('./views.js')).loadViews(a)
        await prepare(img,a)
        if(img.width<200||img.height<300)throw Error(a.name)
        ctx.clearRect(0,0,640,800);ctx.drawImage(img,0,0)
        const pixels=ctx.getImageData(0,0,img.width,img.height).data
        for(let k=0;k<pixels.length/4;k++){
          const x=k%img.width,y=Math.floor(k/img.width)
          if((!x||!y||x===img.width-1||y===img.height-1)&&pixels[4*k+3])throw Error(a.name)
        }
        draw(ctx,img,a,-1,0,0)
        sc.drawImage(canvas,i%10*120,Math.floor(i/10)*150,120,150)
        const unique=new Set()
        for(const j of motions.keys()){
          let ids=[]
          for(const t of [.65,1.4,2.15]){
            draw(ctx,img,a,j,t,0)
            const data=ctx.getImageData(0,0,640,800).data
            let hash=1,count=0
            for(let k=3;k<data.length;k+=124){
              if(data[k]>128)count++
              hash=Math.imul(hash^data[k]^data[k-1],16777619)
            }
            if(count<1200||count>13000)throw Error([i,j,t,count])
            ids.push(hash)
          }
          if(new Set(ids).size<2)throw Error('static '+[i,j])
          unique.add(ids.join())
          total++
        }
        if(unique.size!==50)throw Error('duplicate '+i)
      }
      return total
    }"""))
    import base64, pathlib
    pathlib.Path(__file__).with_name('contact.png').write_bytes(base64.b64decode(page.locator('#sheet').evaluate('c=>c.toDataURL().split(",")[1]')))
    assert not errors,errors
    b.close()
