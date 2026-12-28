"""Inspect layered expressions and transparency on every frontal character."""
import base64
from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox','--disable-accelerated-2d-canvas'])
    p=b.new_page()
    p.on('console',lambda m: print(m.text,flush=True) if m.text.startswith('Checked') else None)
    p.goto('http://127.0.0.1:8833/NOTICE.md')
    p.evaluate("""async()=>{
      const {avatars}=await import('./avatars.js'),{draw,prepare}=await import('./render.js')
      const canvas=document.createElement('canvas');canvas.width=640;canvas.height=800
      const ctx=canvas.getContext('2d',{willReadFrequently:true})
      window.check=async start=>{
        const sheet=document.createElement('canvas');sheet.width=1800;sheet.height=1250
        const c=sheet.getContext('2d')
        c.fillStyle='#252438';c.fillRect(0,0,1800,1250)
        let results=[]
        for(let i=start;i<start+10;i++){
          const a=avatars[i],img=new Image()
          img.src=a.src;await img.decode()
          const model=await prepare(img,a)
          if(model.parts.length!==24)throw Error(a.name+' missing part')
          const scale=Math.min(430/img.width,570/img.height)
          const x0=320+scale*(a.x-img.width/2)
          const y0=419+scale*(a.e-img.height/2)
          const width=(a.style?242:214)*scale
          const seen=new Set()
          let peak=0
          for(let j=0;j<6;j++){
            const sign=i%2?1:-1
            const s={tracking:true,x:sign*[0,.45,.92,.78,-.4,-.9][j],y:[0,-.1,.24,.15,-.2,.3][j],
              roll:.12*Math.sin(j),left:[0,.46,1,.55,0,1][j],right:[0,.46,1,.55,0,0][j],
              gazeX:.38*Math.sin(j),mouth:[0,.33,.85,.5,1,.16][j],smile:.25*j/6,
              brow:.35*Math.sin(j),round:j===2?.92:.02}
            draw(ctx,img,a,-1,0,0,s,.25*Math.sin(j))
            const px=ctx.getImageData(0,0,640,800).data
            let n=0,hash=1
            for(let k=3;k<px.length;k+=16){
              if(px[k]>180)n++
              hash=Math.imul(hash^px[k-1],16777619)
            }
            if(n<9000||n>90000)throw Error(a.name+' coverage '+n)
            seen.add(hash)
            const cx=Math.round(x0+s.x*a.d*scale*.56),cy=Math.round(y0+s.y*a.d*scale*.32)
            let holes=0
            for(let y=cy-12;y<cy+30;y++)for(let x=cx-22;x<cx+22;x++)
              if(px[(y*640+x)*4+3]<200)holes++
            peak=Math.max(peak,holes)
            c.drawImage(canvas,x0-width/2,y0-width*.31,width,width*.69,j*300,(i-start)*125,181,125)
            c.drawImage(canvas,0,0,640,800,j*300+182,(i-start)*125,100,125)
          }
          if(seen.size!==6)throw Error('static '+a.name)
          results.push([i+1,peak])
          console.log('Checked '+(i+1)+' '+peak)
        }
        return [sheet.toDataURL(),results]
      }
    }""")
    for start in range(0,80,10):
        data,rows=p.evaluate('start=>check(start)',start)
        Path(f'/tmp/faces{start}.png').write_bytes(base64.b64decode(data.split(',')[1]))
        assert all(not holes for _,holes in rows),rows
    b.close()
