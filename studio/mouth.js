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

// Fit the lip seam from the illustration's dark line, once per decoded image.
// The two sides retain the artwork's texture, lipstick and skin tones.
function fit(img,a) {
  const adult=!!a.style
  const number=Number(a.src?.match(/(\d+)\.png/)?.[1])
  const w=a.direction?(adult?(number<=62?21:16):9):adult?(number<=62?28:number<=68?20:number<=74?25:19):
    number<=10?10:number<=20?7:number<=30?12:8
  const rx=Math.ceil(w*1.65),ry=adult?26:16
  const x=Math.round(a.x)-rx,y=Math.round(a.y)-ry
  const src=canvas(2*rx,2*ry)
  const ctx=src.getContext('2d')
  ctx.drawImage(img,-x,-y)
  const pixels=ctx.getImageData(0,0,2*rx,2*ry).data
  const seam=[]
  for(let i=0;i<2*rx;i++){
    const u=(i+.5-rx)/w
    const guess=(a.slope||0)*u*w/a.d+(adult?0:1.8-2*clamp(u*u))
    let best=Infinity,line=guess
    for(let j=-6;j<=6;j++){
      const offset=((ry+j)*2*rx+i)*4
      const score=pixels[offset+1]+(j-guess)**2*(adult?4:7)
      if(score<best){line=j+.5;best=score}
    }
    seam.push(guess+(line-guess)*clamp((1.1-Math.abs(u))*8))
  }
  const smooth=seam.map((v,i)=>(2*v+(seam[i-1]??v)+(seam[i+1]??v))/4)
  const parts={}
  for(const key of ['cavity','teeth','tongue','upperLip','lowerLip']){
    parts[key]=canvas(2*rx,2*ry).getContext('2d')
  }
  return {src,parts,seam:smooth,rx,ry,x,y,w,adult}
}

function build(img,a,s){
  if(!cache.has(img))cache.set(img,fit(img,a))
  const rig=cache.get(img)
  const {src,parts,seam,rx,ry,w,adult}=rig
  const {upperLip,lowerLip,cavity,teeth,tongue}=parts
  for(const c of Object.values(parts))c.clearRect(0,0,rx*2,ry*2)
  const open=clamp(s.mouth),round=clamp(s.round),smile=clamp(s.smile)*(1-round)
  const gap=open*(adult?13:Math.min(12,w*1.3))
  const width=w*(1+.11*smile-.32*round)
  const aperture=width*(adult?.85:.95)*(1-.25*round)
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
    const upper=seamY-lift-gap*profile*.24
    const lower=upper+gap*profile
    upperLip.drawImage(src,sx-.5,0,1,seamY+1,i,0,1,upper+1)
    lowerLip.drawImage(src,sx-.5,seamY-1,1,ry*2-seamY+1,i,lower-1,1,ry*2-lower+1)
    top.push([i+.5,upper])
    bottom.push([i+.5,lower])
  }
  for(const c of [upperLip,lowerLip]){
    c.save()
    c.globalCompositeOperation='destination-in'
    const fade=c.createLinearGradient(0,0,0,2*ry)
    fade.addColorStop(0,'transparent')
    fade.addColorStop(.26,'black')
    fade.addColorStop(.78,'black')
    fade.addColorStop(1,'transparent')
    c.fillStyle=fade
    c.fillRect(0,0,2*rx,2*ry)
    const border=c===upperLip?0:2*ry
    const mask=new Path2D()
    mask.moveTo(0,border)
    for(const point of c===upperLip?top:bottom)mask.lineTo(...point)
    mask.lineTo(2*rx,border)
    mask.closePath()
    c.fillStyle='#000'
    c.fill(mask)
    c.restore()
  }
  if(gap<.05)return rig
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
  cavity.lineWidth=1.25
  cavity.stroke(shape)
  teeth.save()
  teeth.clip(shape)
  teeth.globalAlpha=clamp(1.4-1.6*round)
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

export function paintMouth(ctx,img,a,s){
  if(!s.mouth&&!s.smile&&!s.round)return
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
  for(const [vowel,s] of Object.entries(vowels)){
    const layer=out['mouth'+vowel]=canvas(img.width,img.height)
    paintMouth(layer.getContext('2d'),img,a,s)
  }
  return out
}
