// Vowels and live speech share the same continuous jaw / rounding / smile controls.
export const vowels = {
  A:{mouth:1,round:.1,smile:.12},
  I:{mouth:.24,round:0,smile:.96},
  U:{mouth:.29,round:1,smile:0},
  E:{mouth:.54,round:0,smile:.78},
  O:{mouth:.83,round:.91,smile:0}
}

const cache=new WeakMap()
const clamp=n=>Math.max(0,Math.min(1,n||0))
const canvas=(width,height)=>Object.assign(document.createElement('canvas'),{width,height})

// Recover foreground colour from the painted stroke. Sampling the same column
// above and below the lips preserves blush and shading in the face underlay.
function isolate(data,seam,w,adult,direction){
  const {width,height,data:p}=data
  const stride=4*width
  for(let i=0;i<width;i++){
    const u=(i+.5-width/2)/w
    const y=height/2+seam[i]
    const edge=clamp((1.19-Math.abs(u))*7)
    const span=adult?13:6
    const above=(height/2-span)*stride+i*4
    const below=above+2*span*stride
    for(let j=0,k=i*4;j<height;j++,k+=stride){
      const dy=j+.5-y
      if(!edge || Math.abs(dy)>span){
        p[k+3]=0
        continue
      }
      if(adult){
        // Follow the original lip line. The fuller part of a turned lip is
        // towards the nose. Keep the gloss, but feather the skin boundary.
        const mid=direction*.34
        const x=(u-mid)/(1-Math.sign(u-mid)*mid)
        const taper=clamp(1-x*x)
        const thickness=dy<0 ? 6.6 : 10.5
        const radius=1.4+thickness*taper**1.5
        const tip=clamp((1.055-Math.abs(u))*11)
        const alpha=clamp((radius+1-Math.abs(dy))/2.65)*tip
        p[k+3]*=alpha
      }else{
        const f=(j-height/2+span)/(2*span)
        const skin=c=>p[above+c]*(1-f)+p[below+c]*f
        const depth=skin(1)-p[k+1]
        const alpha=clamp((depth-2)/78)*edge*clamp((4-Math.abs(dy))*.9)
        if(alpha>.03){
          for(let c=0;c<3;c++){
            const base=skin(c)
            p[k+c]=base+(p[k+c]-base)/alpha
          }
          p[k+3]*=alpha
        }else p[k+3]=0
      }
    }
  }
}

// Fit the lip seam from the illustration's dark line, once per decoded image.
// The two sides retain the artwork's texture, lipstick and skin tones.
function fit(img,a) {
  const adult=!!a.style
  const number=Number(a.src?.match(/(\d+)\.png/)?.[1])
  const group=Math.floor((number-1)/10)
  const cartoon=a.direction?[11,8,11,8,8]:[10,7,12,8,8]
  const mature=a.direction?[26,18,22,16]:[28,20,25,19]
  const w=adult?mature[number<=62?0:number<=68?1:number<=74?2:3]:cartoon[group]||9
  const rx=Math.ceil(w*1.65),ry=adult?26:16
  const x=Math.round(a.x)-rx,y=Math.round(a.y)-ry
  const src=canvas(2*rx,2*ry)
  const ctx=src.getContext('2d')
  ctx.drawImage(img,-x,-y)
  const data=ctx.getImageData(0,0,2*rx,2*ry)
  const pixels=data.data
  const seam=[]
  for(let i=0;i<2*rx;i++){
    const u=(i+.5-rx)/w
    const guess=(a.direction||0)*u*(adult?3.5:1.6)+(a.slope||0)*u*w/a.d+(adult?0:1.8-2*clamp(u*u))
    let best=Infinity,line=guess
    for(let j=-6;j<=6;j++){
      const offset=((ry+j)*2*rx+i)*4
      const score=pixels[offset+1]+(j-guess)**2*(adult?4:7)
      if(score<best){line=j+.5;best=score}
    }
    seam.push(guess+(line-guess)*clamp((1.1-Math.abs(u))*8))
  }
  const smooth=seam.map((v,i)=>(2*v+(seam[i-1]??v)+(seam[i+1]??v))/4)
  isolate(data,smooth,w,adult,a.direction||0)
  ctx.putImageData(data,0,0)
  // Trace the cartoon line with a quadratic instead of amplifying the
  // antialiased pixels into a jagged edge when the jaw opens.
  if(!adult){
    const left=smooth[rx-w],right=smooth[rx+w-1]
    const center=smooth.slice(rx-3,rx+3).reduce((sum,v)=>sum+v,0)/6
    for(let i=0;i<smooth.length;i++){
      const t=Math.max(-1,Math.min(1,(i+.5-rx)/(w-.5)))
      const curve=center+t*(right-left)*.5+t*t*((left+right)*.5-center)
      smooth[i]=curve*.94+smooth[i]*.06
    }
  }
  const parts={}
  for(const key of ['cavity','teeth','tongue','upperLip','lowerLip']){
    parts[key]=canvas(2*rx,2*ry).getContext('2d')
  }
  return {src,parts,seam:smooth,rx,ry,x,y,w,adult}
}

function source(img,a){
  if(!cache.has(img))cache.set(img,fit(img,a))
  return cache.get(img)
}

function build(img,a,s){
  const rig=source(img,a)
  const {src,parts,seam,rx,ry,w,adult}=rig
  const {upperLip,lowerLip,cavity,teeth,tongue}=parts
  for(const c of Object.values(parts))c.clearRect(0,0,rx*2,ry*2)
  const open=clamp(s.mouth),round=clamp(s.round),smile=clamp(s.smile)*(1-round)
  const gap=open*(adult?13:Math.min(11,w*1.22))
  const width=w*(1+.11*smile-(adult?.32:.42)*round)
  const aperture=width*(adult?.85*(1-.25*round):.96)
  const top=[],bottom=[]
  for(let i=0;i<2*rx;i++){
    const dx=i+.5-rx
    const u=Math.abs(dx)/width
    // A continuous inverse map keeps the outer edge fixed during puckering.
    const sx=rx+Math.sign(dx)*(u<1?u*w:w+(Math.abs(dx)-width)*(rx-w)/(rx-width))
    const k=Math.max(0,Math.floor(sx-.5))
    const seamY=ry+seam[k]+((seam[k+1]??seam[k])-seam[k])*clamp(sx-.5-k)
    const lift=smile*(adult?4:2.4)*clamp(u*u)*clamp((rx-Math.abs(dx))/(rx-width))
    const profile=clamp(1-(dx/aperture)**2)**(.84-.36*round)
    const upper=seamY-lift-gap*profile*(adult?.24:.32)
    const lower=upper+gap*profile
    upperLip.drawImage(src,sx-.5,0,1,seamY+1,i,0,1,upper+1)
    lowerLip.drawImage(src,sx-.5,seamY-1,1,ry*2-seamY+1,i,lower-1,1,ry*2-lower+1)
    top.push([i+.5,upper])
    bottom.push([i+.5,lower])
  }
  for(const c of [upperLip,lowerLip]){
    c.save()
    c.globalCompositeOperation='destination-in'
    const rim=c===upperLip?top:bottom
    const side=c===upperLip?-1:1
    const reach=adult ? ry : 1.35+2.65*(1-clamp(open*3))
    const mask=new Path2D()
    for(const [x,y] of rim)mask.lineTo(x,y)
    for(let j=rim.length-1;j>=0;j--)mask.lineTo(rim[j][0],rim[j][1]+reach*side)
    mask.closePath()
    c.fillStyle='#000'
    c.fill(mask)
    c.restore()
  }
  if(gap<.05)return rig
  // On small drawings a single ink stroke becomes two contours. Continue
  // that same stroke around the opening, including its antialiased corners.
  if(!adult){
    for(const c of [upperLip,lowerLip]){
      c.save()
      c.globalAlpha=.68*clamp(gap/2)
      c.strokeStyle=c===upperLip?'#8a3849':'#c05662'
      c.lineWidth=.95
      c.lineCap='round'
      c.beginPath()
      for(const [x,y] of c===upperLip?top:bottom){
        if(Math.abs(x-rx)<width+.5)c.lineTo(x,y)
      }
      c.stroke()
      c.restore()
    }
  }
  const shape=new Path2D()
  for(const point of top.concat(bottom.reverse())){
    if(Math.abs(point[0]-rx)<=aperture+.5)shape.lineTo(...point)
  }
  shape.closePath()
  const shade=cavity.createLinearGradient(0,ry-gap*.2,0,ry+gap)
  shade.addColorStop(0,adult?'#260e15':'#742139')
  shade.addColorStop(1,adult?'#772b39':'#dd5666')
  cavity.fillStyle=shade
  cavity.fill(shape)
  cavity.strokeStyle=shade
  cavity.lineWidth=adult?1.25:.72
  cavity.globalAlpha=clamp(gap/1.4)
  cavity.stroke(shape)
  cavity.globalAlpha=1
  teeth.save()
  teeth.clip(shape)
  teeth.globalAlpha=clamp(1.4-1.6*round)*clamp((gap-.8)/2)
  const line=top[Math.floor(top.length/2)][1]+Math.min(gap*.51,adult?3.45:2.6)*(1-round*.83)
  const enamel=teeth.createLinearGradient(0,line-3,0,line)
  enamel.addColorStop(0,adult?'#9f756e':'#ffcabf')
  enamel.addColorStop(1,'#fff9f1')
  teeth.fillStyle=enamel
  teeth.beginPath()
  teeth.moveTo(rx-aperture,0)
  teeth.lineTo(rx+aperture,0)
  teeth.lineTo(rx+aperture,line-2)
  teeth.quadraticCurveTo(rx,line+1.9,rx-aperture,line-2)
  teeth.fill()
  teeth.restore()
  tongue.save()
  tongue.clip(shape)
  const ty=line+gap*.74
  tongue.globalAlpha=clamp((gap-.8)/2)
  const tint=tongue.createRadialGradient(rx,ty-gap*.3,0,rx,ty-gap*.3,aperture)
  tint.addColorStop(0,adult?'#c47478':'#ffa0a8')
  tint.addColorStop(1,adult?'#631e31':'#de445f')
  tongue.fillStyle=tint
  tongue.beginPath()
  tongue.ellipse(rx,ty,aperture*.77,gap*.41,0,0,Math.PI*2)
  tongue.fill()
  tongue.restore()
  return rig
}

export function paintMouth(ctx,img,a,s={}){
  if(!s.mouth&&!s.smile&&!s.round){
    const {src,x,y}=source(img,a)
    ctx.drawImage(src,x,y)
    return
  }
  const {parts,x,y}=build(img,a,s)
  for(const c of Object.values(parts))ctx.drawImage(c.canvas,x,y)
}

export function mouthLayers(img,a){
  const out={}
  const {parts,x,y}=build(img,a,vowels.A)
  for(const [name,c] of Object.entries(parts)){
    const layer=out[name]=canvas(img.width,img.height)
    layer.getContext('2d').drawImage(c.canvas,x,y)
  }
  for(const [vowel,s] of Object.entries({Neutral:{},...vowels})){
    const layer=out['mouth'+vowel]=canvas(img.width,img.height)
    paintMouth(layer.getContext('2d'),img,a,s)
  }
  return out
}
