// Source-pixel eye rigs. Local positive x points towards the temple.
// Cache only small eye patches. The exported canvases belong to the caller.
const cache=new WeakMap()
const W=80,H=64,X=W/2,Y=H/2
const clamp=(v,lo=0,hi=1)=>Math.max(lo,Math.min(hi,v))
const ease=v=>v*v*(3-2*v)
const mix=(a,b,t)=>a+(b-a)*t
function surface(width=W,height=H) {
  const canvas=document.createElement('canvas')
  canvas.width=width
  canvas.height=height
  return canvas.getContext('2d')
}

function geometry(a,side) {
  const id=parseInt(a.src.split('/').pop(),10)
  const adult=!!a.style, far=a.direction===side, d=a.d
  const r=(adult ? d*.475 : d*.56)*(far?.54:1)
  const h=adult ? (id<66?4.1:5.45) : d*(id===26?.30:.41)
  const tilt=adult ? (id<66 ? 2 : 3) : 2
  const x=a.eyes?a.eyes[side<0?0:1]:a.x+side*d
  const y=a.e+side*(a.slope||0)
  return {x,y,id,side,adult,h,r,tilt,d,far,profile:!!a.direction}
}

// Upper and lower margins follow different arcs. The lower lid lifts
// a little later. Both meet at the same curve without squashing the iris.
function margin(g,u,t,lower) {
  const {adult,h,tilt}=g
  const arc=Math.max(0,1-u*u)**(adult?.86:.60)
  const baseline=-u*tilt
  const open=baseline+arc*h*(lower?1:-1)
  const shut=baseline*.47+arc*h*(adult?.48:.385-(g.cheer||0)*.76)
  return mix(open,shut,lower?t*t:t)
}

function trace(p,g,t,lower=false,start=-1,end=1,offset=0,join=false){
  for(let i=0;i<=32;i++){
    const u=mix(start,end,i/32)
    const y=margin(g,u,t,lower)+offset
    if(!i&&!join)p.moveTo(g.r*u,y)
    else p.lineTo(g.r*u,y)
  }
}

function aperture(g,t) {
  const p=new Path2D()
  trace(p,g,t)
  trace(p,g,t,true,1,-1,0,true)
  p.closePath()
  return p
}

// Taper the lash roots toward the tear duct. The fan rotates down with
// the upper lid and the lower tuft travels with the lower lid instead.
function lash(c,g,t,lower) {
  const {r,h,adult,ink}=g
  const strength=lower?(adult?1:1.2):(adult?2.5:6.4)
  const p=new Path2D()
  trace(p,g,t,lower)
  for(let i=32;i>=0;i--){
    const u=i/16-1
    const w=strength*Math.sqrt(1-u*u)*(.76+.26*u)*(1-t*(lower?.95:adult?.15:.36))
    p.lineTo(r*u,margin(g,u,t,lower)+(lower?w:-w))
  }
  c.save()
  c.fillStyle=ink
  c.globalAlpha*=lower?(adult?.58:.39):.97
  c.fill(p)
  const count=lower?3:adult?6:4
  for(let i=0;i<count;i++){
    const u=.61+.32*i/(count-1), x=r*u
    const y=margin(g,u,t,lower)
    const dir=lower?1:-1
    const len=(lower?.125:.36)*r*(1-.35*t)*(.63+.37*i/(count-1))
    const tip=y+dir*len*(1.23-u*.5-.46*t)
    c.beginPath()
    c.moveTo(x-.12*r,y)
    c.quadraticCurveTo(x+.07*r,y+dir*.08*h,x+len,tip)
    c.quadraticCurveTo(x+len*.16,y+dir*len*.3,x-.1*r,y+dir*len*.68)
    c.fill()
  }
  c.restore()
}

function fold(c,g,t) {
  const p=new Path2D()
  // The lid crease follows only part of the lash displacement.
  trace(p,g,t*.53,false,-.76,.74,-(g.adult?3.6:7))
  c.save()
  c.lineWidth=g.adult?1:1.35
  c.strokeStyle=g.ink
  c.globalAlpha*=(g.adult?.32:.25)*(1-.58*t)
  c.stroke(p)
  c.restore()
}

function build(img,g) {
  const {r,h,d,adult,side,x,y,id}=g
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
  const lashes=surface(), lowerLashes=surface(), crease=surface(), closed=surface()
  const neutral=surface(), rim=surface()
  const parts={skin,sclera,iris,highlight,lowerLashes,lashes,crease,closed}
  for(const c of [...Object.values(parts),neutral,rim])c.translate(X,Y)
  const mask=skin.createImageData(W,H)
  const plate=neutral.createImageData(W,H)
  const frames=rim.createImageData(W,H)
  const median=(u,v,index=26)=>{
    const samples=[]
    for(let j=-2;j<=2;j++)for(let i=-4;i<=4;i++)samples.push(rgb(u+i,v+j))
    samples.sort((a,b)=>a[1]-b[1])
    return samples[index]
  }
  const pigmentColor=median(.3*r,-h,4).map((value,i)=>Math.min([77,50,62][i],value))
  g.ink='rgb('+pigmentColor.join(',')+')'
  const lens=id===37&&side<0
  const samples=[-1,0,1].map(t=>median(.48*r*t,h+(adult?6:lens?13:5)))
  const rx=Math.max(12,d*(adult?.63:.79)*(g.far?.55:1))
  const ry=d*(adult?.26:.625)
  for(let j=0;j<H;j++)for(let i=0;i<W;i++){
    const u=i-X+.5,v=j-Y+.5
    const dx=(u-.04*d)/rx,dy=(v+(adult?.02:.07)*d)/ry
    // Anime lash fans reach beyond the ellipse toward the temple.
    const wing=!adult&&!g.profile ? Math.max(Math.abs((u/d-.26)/.65),Math.abs((v/d+.23)/.36)) : 2
    const distance=Math.hypot(dx,dy)
    // The skin stops at a curved orbital edge even where the neutral
    // cutout includes rectangular bleed for the temples and bangs.
    const cutout=Math.min(distance,wing)
    if(cutout>1.15)continue
    const index=4*(j*W+i)
    const alpha=pixels[index+3]*clamp((1.15-cutout)/.1)
    const factor=clamp(Math.abs(u)/r)
    const tint=samples[u>0?2:0]
    // Keep the surrounding hair, frame edges and skin texture anchored.
    const skinDistance=adult?distance:Math.hypot(dx*.985,(dy+.04)*.98)
    const brow=adult?0:ease(clamp((-v/d-(id===23?.68:.57))*8))
    const edge=Math.max(brow,ease(clamp((skinDistance-(adult?.79:.92))/(adult?.31:.18))))
    const depth=clamp((1-dy)*.5)
    const shade=1-depth*(adult?.21:.034)-(adult?.093*Math.exp(-dy*dy*4):0)

    // A profile foreshortens the glasses. Keep the original metallic
    // rim in front of the eyelids instead of projecting a circular rim.
    const onRim=(cx,cy,a,b,t)=>Math.abs(Math.hypot((u-cx)/a,(v-cy)/b)-1)<t/a
    const profileFrame=(lens&&(g.far?onRim(12,-2,20,26,2.3):onRim(8,-4,31,30,2.7)))||
      (id===37&&side>0&&g.far&&onRim(5,2,16,21,1.4))||
      (id===7&&(g.far?onRim(3,5,13,24,1.4):onRim(-3,2,24,27,1.8)))
    const frame=g.profile?profileFrame:(
      (lens&&Math.abs(Math.hypot(u-22,v+3)-27.4)<3.15)||
      (id===7&&v>=0&&Math.abs(Math.hypot(u-1,v-1)-28.6)<1.9)||
      (id===37&&v>0&&Math.abs(Math.hypot(u-1,v-2)-23.5)<1.65)||
      (id===59&&Math.abs(u)>d*.61))
    for(let k=0;k<3;k++) {
      const color=mix(samples[1][k],tint[k],factor)
      const original=pixels[index+k]
      mask.data[index+k]=mix(color*shade,original,edge)
      plate.data[index+k]=original
      if(frame)frames.data[index+k]=original
    }
    mask.data[index+3]=plate.data[index+3]=alpha
    if(frame)frames.data[index+3]=alpha
  }
  skin.putImageData(mask,0,0)
  neutral.putImageData(plate,0,0)
  rim.putImageData(frames,0,0)
  if(id===7&&!g.profile){
    rim.save()
    rim.strokeStyle='rgba(65,73,96,.86)'
    rim.lineWidth=1.6
    rim.beginPath()
    rim.arc(1,1,28.6,Math.PI,2*Math.PI)
    rim.stroke()
    rim.restore()
  }
  if(id===37&&!g.profile){
    // The magnifier occludes part of the spectacles. Reconnect only
    // the slender upper rim, just above the visible lower semicircle.
    rim.save()
    rim.strokeStyle='rgba(116,78,56,.72)'
    rim.lineWidth=1.45
    rim.beginPath()
    rim.arc(1,2,23.5,Math.PI,2*Math.PI)
    rim.stroke()
    rim.restore()
  }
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
    const inner=adult ? 8.5 : r*.91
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
  // Preserve the drawn liner and lid textures in the exported neutral
  // stack. Separate the source strips at the crease and tear line.
  const strips=[lashes,lowerLashes,crease].map(c=>c.createImageData(W,H))
  const hole=sclera.getImageData(0,0,W,H).data
  for(let j=0;j<H;j++)for(let i=0;i<W;i++){
    const k=4*(j*W+i)
    if(!plate.data[k+3]||hole[k+3]===255)continue
    const u=clamp((i-X+.5)/r,-1,1),v=j-Y+.5
    const above=margin(g,u,0,false)
    const band=v> -u*g.tilt?1:v<above-(adult?3.6:7)?2:0
    const data=strips[band].data
    data[k]=plate.data[k]
    data[k+1]=plate.data[k+1]
    data[k+2]=plate.data[k+2]
    data[k+3]=plate.data[k+3]*(1-hole[k+3]/255)
  }
  lashes.putImageData(strips[0],0,0)
  lowerLashes.putImageData(strips[1],0,0)
  crease.putImageData(strips[2],0,0)
  lashes.drawImage(rim.canvas,-X,-Y)
  fold(closed,g,1)
  lash(closed,g,1,false)
  closed.drawImage(rim.canvas,-X,-Y)
  return {...g,parts,rim,neutral}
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

export function paintEye(ctx,img,a,s,side) {
  const base=rig(img,a)[side<0?0:1]
  // Lift the middle of a smiling anime eyelid; retain the painted
  // magnifier and spectacles at their original attachment points.
  const cheer=!a.style && ![7,37].includes(base.id) ? ease(clamp((s.smile-.22)/.61)) : 0
  const g=cheer ? {...base,cheer} : base
  const t=clamp((side<0?s.left:s.right)||0)
  const fixedLens=g.id===37 && side<0
  const dx=fixedLens?0:side*g.r*(g.adult?.20:.18)*clamp(s.gazeX||0,-1,1)
  const dy=fixedLens?0:g.h*.20*clamp(s.gazeY||0,-1,1)
  const {parts}=g
  ctx.save()
  local(ctx,g)
  const alpha=ctx.globalAlpha
  const blink=ease(clamp(t/.105))
  ctx.drawImage(g.neutral.canvas,-X,-Y)
  const opening=aperture(g,t)
  // Only cover the part swept by the lid. Never wash skin over the iris.
  if(t>0){
    const outside=new Path2D(opening)
    outside.rect(-X,-Y,W,H)
    ctx.save()
    ctx.clip(outside,'evenodd')
    ctx.globalAlpha=alpha*blink
    ctx.drawImage(parts.skin.canvas,-X,-Y)
    ctx.restore()
  }
  if(t<1&&(dx||dy)){
    ctx.save()
    ctx.clip(opening)
    // Subpixel gaze changes should move the existing glints, not blend
    // the white of the eye through a second semi-transparent iris.
    ctx.drawImage(g.neutral.canvas,-X+dx,-Y+dy)
    ctx.globalAlpha*=ease(clamp((Math.hypot(dx,dy)-.65)/1.45))
    ctx.drawImage(parts.sclera.canvas,-X,-Y)
    ctx.drawImage(parts.iris.canvas,-X+dx,-Y+dy)
    ctx.drawImage(parts.highlight.canvas,-X+dx*.85,-Y+dy*.8)
    ctx.restore()
  }
  ctx.globalAlpha=alpha*blink
  if(blink){
    fold(ctx,g,t)
    lash(ctx,g,t,true)
    lash(ctx,g,t,false)
  }
  ctx.globalAlpha=alpha
  if(!g.adult && (blink||dx||dy)){
    // Preserve the original fringe above the moving lash fan.
    ctx.save()
    ctx.beginPath()
    ctx.rect(-X,-Y,W,Y-(g.id===23?.74:.60)*g.d)
    if(g.id===32 && side===-1){
      ctx.moveTo(-38,-24)
      ctx.lineTo(-35,-24)
      ctx.quadraticCurveTo(-28,0,-14,10)
      ctx.lineTo(-22,-12)
      ctx.lineTo(-17,-8)
      ctx.lineTo(-24,-25)
      ctx.closePath()
      ctx.moveTo(36,-26)
      ctx.lineTo(36,0)
      ctx.lineTo(23,-8)
      ctx.lineTo(3,-22)
      ctx.closePath()
    }
    ctx.clip()
    ctx.drawImage(g.neutral.canvas,-X,-Y)
    ctx.restore()
  }
  if(g.id===7||g.id===37||blink||dx||dy)ctx.drawImage(g.rim.canvas,-X,-Y)
  ctx.restore()
}

export function paintEyes(ctx,img,a,s) {
  paintEye(ctx,img,a,s,-1)
  paintEye(ctx,img,a,s,1)
}
