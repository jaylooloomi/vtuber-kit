// The rig stores the eye centres in source pixels. Local x goes towards
// the temple, so both lids share one curve despite their opposite winding.
const cache = new WeakMap()
const clamp = (x, lo=0, hi=1) => Math.max(lo, Math.min(hi, x))
const W=80, H=64, X=W/2, Y=H/2

function surface(width=W,height=H) {
  const canvas=document.createElement('canvas')
  canvas.width=width
  canvas.height=height
  return canvas.getContext('2d')
}

function geometry(a,side) {
  const id=Number(a.src.match(/(\d+)\.png$/)?.[1])
  const adult=!!a.style
  const narrow=id===26
  const far=a.direction===side
  const r=(adult ? a.d*.48 : a.d*.56)*(far?.54:1)
  const h=adult ? (id<66?3.9:5.2) : a.d*(narrow?.30:.413)
  const tilt=adult ? (id<66 ? 2 : 3) : 2
  const x=a.eyes?a.eyes[side<0?0:1]:a.x+side*a.d
  const y=a.e+side*(a.slope||0)
  return {x,y,id,side,adult,h,r,tilt,profile:!!a.direction}
}

function aperture({r,h,tilt,adult},closed,upperOnly=false) {
  const p=new Path2D()
  // The upper lid travels further than the lower one. Both meet on a
  // shallow arc at closure, without resizing the underlying iris.
  const t=1-closed, k=h*(adult?.35:.28)
  const upper=-h*1.36*t+k*1.82*closed, lower=h*1.36*t+k*1.82*closed
  const width=r*(adult?.61:.90)
  const outer=-tilt*(1-.18*closed)
  const inner=tilt*(1-closed)
  p.moveTo(-r,inner)
  p.bezierCurveTo(-width,upper+inner*.5,width,upper+outer*.5,r,outer)
  if(!upperOnly) {
    p.bezierCurveTo(width,lower+outer*.5,-width,lower+inner*.5,-r,inner)
    p.closePath()
  }
  return p
}

function eyelash(c,g,t) {
  const {r,h,adult,tilt}=g
  c.save()
  c.lineJoin=c.lineCap='round'
  c.strokeStyle=c.fillStyle=adult?'#341d22':'#321725'
  c.lineWidth=adult?1.75:3
  c.stroke(aperture(g,t,true))
  const outer=-tilt*(1-.18*t)
  c.beginPath()
  c.moveTo(r*.57,outer-(1-t)*h*.76+t*h*.21)
  c.quadraticCurveTo(r,outer+1,r*1.28,outer-h*.38)
  c.quadraticCurveTo(r*.98,outer+3,r*.67,outer-(1-t)*h*.49+t*h*.25)
  c.fill()
  if(!adult) {
    c.lineWidth=1.3
    c.beginPath()
    c.moveTo(r*.83,outer+1)
    c.quadraticCurveTo(r*1.05,outer-1,r*1.04,outer-h*.34)
    c.stroke()
  }
  c.restore()
}

function build(img,g) {
  const {r,h,adult,side,x,y,id}=g
  const source=surface()
  source.translate(X,Y)
  source.scale(side,1)
  source.drawImage(img,-x,-y)
  const pixels=source.getImageData(0,0,W,H).data
  function rgb(u,v){
    const i=4*(Math.round(u+X)+W*Math.round(v+Y))
    return [pixels[i],pixels[i+1],pixels[i+2]]
  }
  const skin=surface(), sclera=surface(), iris=surface(), highlight=surface()
  const lashes=surface(), closed=surface()
  for(const c of [skin,sclera,iris,highlight,lashes,closed])c.translate(X,Y)
  const mask=skin.createImageData(W,H)
  // Sample the lower orbital area, using a neighbourhood median so that
  // isolated hair strokes, freckles and jewellery do not smear over the eye.
  const median=(u,v)=>{
    const samples=[]
    for(let j=-2;j<=2;j++)for(let i=-4;i<=4;i++)samples.push(rgb(u+i,v+j))
    samples.sort((a,b)=>a[1]-b[1])
    return samples[26]
  }
  const samples=[-1,0,1].map(t=>median(.48*r*t,h+(adult?6:5)))
  for(let j=0;j<H;j++)for(let i=0;i<W;i++){
    const u=i-X, v=j-Y
    const dx=(u-r*.075)/(r*(adult?1.45:1.34))
    const dy=(v+(adult?1:2)+u*g.tilt/r)/(h+(adult?6:7))
    const distance=Math.hypot(dx,dy)
    const opacity=clamp((1.08-distance)*5)
    // Preserve the rim of the magnifier over the left eye.
    if(!g.profile&&id===37 && side<0 && Math.abs(Math.hypot(u-22,v+3)-27)<3.4)continue
    if(!opacity)continue
    const index=4*(j*W+i)
    const mix=clamp(Math.abs(u)/r)
    const tint=samples[u>0?2:0]
    for(let k=0;k<3;k++) {
      const color=samples[1][k]*(1-mix)+tint[k]*mix
      const depth=clamp((1-dy)*.5)
      const crease=Math.exp(-(((dy+.59)/.18)**2))
      mask.data[index+k]=color*(1-depth*(adult?.17:.052)-crease*(adult?.085:.032))
    }
    mask.data[index+3]=Math.round(255*opacity)
  }
  skin.putImageData(mask,0,0)

  const opening=aperture(g,0)
  const white=sclera.createLinearGradient(0,-h,0,h)
  white.addColorStop(0,adult?'#845e5c':'#a297b7')
  white.addColorStop(.46,adult?'#b59993':'#fff9fc')
  white.addColorStop(1,adult?'#f0dad0':'#fff9f8')
  sclera.fillStyle=white
  sclera.fill(opening)
  sclera.save()
  sclera.clip(opening)
  // Keep the original shadows near each canthus.
  for(const direction of [-1,1]){
    const inner=adult ? 8.5 : r*.78
    const edge=direction<0 ? -X : inner
    sclera.drawImage(source.canvas,X+edge,0,X-inner,H,edge,-Y,X-inner,H)
  }
  sclera.restore()

  // Extract the original painted iris. Split saturated glints out of the
  // texture, filling underneath with neighbouring pigment.
  const radius=adult ? Math.min(r*.8,id<66?7.8:8.55) : r*.79
  const glints=highlight.createImageData(W,H)
  const pigment=iris.createImageData(W,H)
  for(let j=0;j<H;j++)for(let i=0;i<W;i++){
    const u=i-X,v=j-Y
    const d=Math.hypot(u/radius,v/(adult?radius:h*1.09))
    if(d>1.05)continue
    const index=4*(j*W+i)
    const color=rgb(u,v)
    const fill=rgb(u*.45,v*.45)
    const bright=clamp((Math.min(...color)-(adult?148:205))/42)
    const alpha=clamp((1.05-d)*16)
    for(let k=0;k<3;k++){
      glints.data[index+k]=color[k]
      pigment.data[index+k]=color[k]*(1-bright)+fill[k]*bright
    }
    pigment.data[index+3]=255*alpha
    glints.data[index+3]=255*alpha*bright
  }
  iris.putImageData(pigment,0,0)
  highlight.putImageData(glints,0,0)
  highlight.fillStyle='rgba(255,255,255,.48)'
  highlight.beginPath()
  highlight.arc(-side*radius*.32,-h*.34,adult?.59:1.1,0,Math.PI*2)
  highlight.fill()

  // Preserve the exact illustrated lash silhouette, eyeliner and lid folds.
  lashes.drawImage(skin.canvas,-X,-Y)
  lashes.globalCompositeOperation='source-in'
  lashes.drawImage(source.canvas,-X,-Y)
  lashes.globalCompositeOperation='destination-out'
  lashes.fill(opening)
  lashes.globalCompositeOperation='source-over'
  eyelash(closed,g,1)
  let rim
  if(!g.profile&&id===37 && side<0){
    rim=surface()
    rim.translate(X,Y)
    for(const c of [closed,lashes,rim]){
      c.save()
      c.beginPath()
      c.arc(22,-3,30,0,Math.PI*2)
      c.arc(22,-3,24,0,Math.PI*2)
      c.clip('evenodd')
      c.drawImage(source.canvas,-X,-Y)
      c.restore()
    }
  }
  const parts={skin,sclera,iris,highlight,lashes,closed}
  return {...g,parts,rim}
}

function rig(img,a) {
  let data=cache.get(img)
  if(!data || data.a!==a){
    data={a,eyes:[-1,1].map(side=>build(img,geometry(a,side)))}
    cache.set(img,data)
  }
  return data.eyes
}

function local(c,g){
  c.translate(g.x,g.y)
  c.scale(g.side,1)
}

export function eyeLayers(img,a) {
  const result={}
  for(const g of rig(img,a)) {
    for(const [name,part] of Object.entries(g.parts)) {
      const c=surface(img.width,img.height)
      local(c,g)
      if(name==='iris'||name==='highlight')c.clip(aperture(g,0))
      c.drawImage(part.canvas,-X,-Y)
      result['eye'+(g.side<0?'L_':'R_')+name]=c.canvas
    }
  }
  return result
}

export function paintEyes(ctx,img,a,s) {
  for(const g of rig(img,a)) {
    const t=clamp((g.side<0?s.left:s.right)||0)
    const dx=g.side*g.r*(g.adult?.226:.19)*clamp(s.gazeX||0,-1,1)
    const dy=g.h*.235*clamp(s.gazeY||0,-1,1)
    const parts=g.parts
    ctx.save()
    local(ctx,g)
    const alpha=ctx.globalAlpha
    ctx.drawImage(parts.skin.canvas,-X,-Y)
    if(t<.99){
      ctx.save()
      ctx.clip(aperture(g,t))
      ctx.drawImage(parts.sclera.canvas,-X,-Y)
      ctx.drawImage(parts.iris.canvas,-X+dx,-Y+dy)
      ctx.drawImage(parts.highlight.canvas,-X+dx,-Y+dy)
      ctx.restore()
    }
    const blend=clamp(t*4)
    if(blend<1){
      ctx.globalAlpha=alpha*(1-blend)
      ctx.drawImage(parts.lashes.canvas,-X,-Y)
    }
    ctx.globalAlpha=alpha*blend
    if(t>=.99)ctx.drawImage(parts.closed.canvas,-X,-Y)
    else if(blend>0){
      eyelash(ctx,g,t)
      if(g.rim)ctx.drawImage(g.rim.canvas,-X,-Y)
    }
    ctx.restore()
  }
}
