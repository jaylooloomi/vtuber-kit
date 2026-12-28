// Texture-space decomposition. All coordinates are in original image pixels,
// before the head mesh rotates. L and R refer to the viewer's left and right.
const names = [
  'underpaint', 'hairBackL', 'hairBackR', 'costume', 'shoulderL', 'shoulderR',
  'neck', 'earL', 'earR', 'face', 'nose', 'browL', 'browR',
  'hairCrown', 'hairSideL', 'hairSideR', 'bangL', 'bangCenter', 'bangR'
]
const clamp = (n,lo,hi) => Math.max(lo,Math.min(hi,n))
const square = n => n*n

function canvas(w,h){
  const c=document.createElement('canvas')
  c.width=w
  c.height=h
  return c
}

// Trace a dark horizontal ridge per column. Restrict the search to a band
// above each eye to avoid moving eyelashes or a long vertical lock of hair.
function traceBrow(pixels,w,a,side){
  const {e,d,slope=0}=a
  const x=a.eyes ? a.eyes[side<0?0:1]-side*d : a.x
  const adult=!!a.style, mid=e+side*slope
  const lum=(u,v)=>{
    const k=4*(v*w+u)
    return (pixels[k]+2*pixels[k+1]+pixels[k+2])*.25
  }
  const band=Math.round(d*(adult?.13:.085))
  const path=new Int16Array(w)
  let prev=mid-d*(adult?.42:1.08)
  for(let i=Math.round(d*.30);i<d*1.67;i++){
    const u=x+side*i
    const arch=1-square((i-d)/(.75*d))
    const target=mid-d*((adult?.35:.98)+.12*arch)
    let best=-Infinity, row=prev
    for(let v=Math.floor(target-d*.21);v<target+d*.21;v++){
      if(v>=mid-d*(adult?.23:.80))continue
      const contrast=Math.min(lum(u,v-band),lum(u,v+band))-lum(u,v)
      const score=contrast-4*square(v-prev)-.9*square(v-target)
      if(score>best){best=score;row=v}
    }
    path[u]=row
    prev=row
  }
  const visible = new Uint8Array(w)
  let count=0
  for(let u=0;u<w;u++)if(path[u]){
    const above=4*((path[u]-band-1)*w+u),below=4*((path[u]+band+1)*w+u)
    if(adult || (pixels[above]>176 && pixels[below]>176 &&
        pixels[above]>pixels[above+2]+8 && pixels[below]>pixels[below+2]+8)){
      visible[u]=1
      count++
    }
  }
  // Some side-swept fringes cover the entire brow. Keep its region but
  // attenuate the motion there, rather than drawing a new brow over hair.
  const gain=clamp(count/(.45*d),.12,1)
  if(count>=.33*d)for(let u=0;u<w;u++)if(!visible[u])path[u]=0
  return {path,band,gain}
}

function separate(img,a){
  const w=img.width,h=img.height,{x,e,y,d}=a
  const adult=!!a.style, male=a.style==='帥氣'
  const layers={},bounds={},planes=[]
  for(const name of names){
    const layer=layers[name]=canvas(w,h)
    const ctx=layer.getContext('2d')
    const data=ctx.createImageData(w,h)
    const box=bounds[name]={left:w,top:h,right:0,bottom:0}
    planes.push({ctx,data,words:new Uint32Array(data.data.buffer),box})
  }
  const base=planes[0].ctx
  base.drawImage(img,0,0)
  const rgba=base.getImageData(0,0,w,h).data
  const source=new Uint32Array(rgba.buffer)
  const labels=new Uint8Array(w*h)
  const brows=[traceBrow(rgba,w,a,-1),traceBrow(rgba,w,a,1)]
  const jaw=y+(y-e)*(adult?.61:.72)
  const cheek=male?2.10:adult?1.84:1.89
  const neckWidth=male?1.92:adult?1.18:.48
  const shoulder=jaw+d*(male?-.54:adult?1.09:.69)
  const put=(part,i,u,v,word)=>{
    const {words,box}=planes[part]
    words[i]=word
    if(u<box.left)box.left=u
    if(u>=box.right)box.right=u+1
    if(v<box.top)box.top=v
    if(v>=box.bottom)box.bottom=v+1
  }

  function region(u,v,i){
    const turn=a.direction||0
    const torso=v>=jaw
    const origin=torso && turn ? w*.5+(x-w*.5)*.19 : x
    const right=+(u>=origin)
    const ratio=turn && !torso ? ((u-x)*turn>0 ? .55 : 1.21) : 1
    const dx=Math.abs(u-origin)/(d*ratio)
    const dy=(v-e)/d, lower=(v-e)/(jaw-e)
    const {path,band}=brows[right]
    if(path[u] && Math.abs(v-path[u])<=band)return 11+right
    if(square(dx/(adult?.58:.19))+square(((v-e)/(y-e)-.59)/(adult?.28:.16))<1)return 10
    // The eye sockets and lips stay part of the face plate. The expression
    // pass samples the original pixels from these areas after composition.
    const profile=cheek*Math.sqrt(Math.max(0,1-Math.pow(Math.max(0,lower),3.25)))
    if(lower>=0 && lower<1 && dx<profile)return 9
    // Retain the central root even when the fringe parts above the forehead.
    if(dx<.6 && dy<-(adult?1.86:1.68) && dy>-(adult?2.45:2.18)+dx*.35)return 17
    if(dy<0 && dy>-(adult?1.86:1.68) && dx<cheek){
      if(dy>-(adult?.25:.81) && dx<1.73)return 9
      const r=rgba[i*4],g=rgba[i*4+1],b=rgba[i*4+2]
      const skin=r>105 && r>g+7 && r>b+8 && g>b-8
      if(skin && dx<profile-.13)return 9
      return dx<.65?17:16+2*right
    }
    if(square((dx-cheek-.21)/.37)+square((dy-.31)/(adult?.76:.47))<1)return 7+right
    if(dy<-(adult?1.86:1.68))return 13
    if(v<jaw && dx>cheek+.54)return 1+right
    if(v<jaw)return 14+right
    if(dx<neckWidth && v<jaw+d*(adult?1.47:.46))return 6
    const slope=clamp((v-shoulder)/d,-1,2)
    if(dx>neckWidth && dx>1.4+slope && slope<.66)return 1+right
    if(dx>(adult?2.48:1.53)+.12*slope)return 4+right
    return 3
  }

  for(let v=0,i=0;v<h;v++)for(let u=0;u<w;u++,i++){
    if(!rgba[4*i+3])continue
    const part=labels[i]=region(u,v,i)
    put(part,i,u,v,source[i])
  }

  // Keep a narrow bleed behind moving seams. Extend the forehead over the
  // original brow using the skin/hair colours immediately above and below it.
  const margin=Math.ceil(.19*d)
  for(let v=0,i=0;v<h;v++)for(let u=0;u<w;u++,i++){
    const id=labels[i]
    if(!id)continue
    if(id===11||id===12){
      const {path,band}=brows[id-11]
      const top=path[u]-band-1, bottom=path[u]+band+1
      const weight=(v-top)/(bottom-top)
      put(0,i,u,v,source[i])
      for(let c=0;c<3;c++){
        const lo=rgba[4*(top*w+u)+c],hi=rgba[4*(bottom*w+u)+c]
        planes[0].data.data[4*i+c]=lo+(hi-lo)*weight
      }
      continue
    }
    const left=clamp(u-margin,0,w-1),right=clamp(u+margin,0,w-1)
    const top=clamp(v-margin,0,h-1)*w,bottom=clamp(v+margin,0,h-1)*w
    if(labels[top+left]!==id || labels[top+right]!==id ||
       labels[bottom+left]!==id || labels[bottom+right]!==id ||
       labels[top+u]!==id || labels[bottom+u]!==id ||
       labels[v*w+left]!==id || labels[v*w+right]!==id)put(0,i,u,v,source[i])
  }
  for(const {ctx,data} of planes)ctx.putImageData(data,0,0)
  return {img,a,layers,bounds,brows}
}

const bodyCache=new WeakMap()
function getBody(img,a){
  let active=bodyCache.get(img)
  if(active?.a!==a){active=separate(img,a);bodyCache.set(img,active)}
  return active
}

export function bodyLayers(img,a){
  return getBody(img,a).layers
}

export function paintBody(ctx,img,a,s={}){
  const {x=0,y=0,roll=0,swing=0,brow=0}=s
  if(Math.abs(x)+Math.abs(y)+Math.abs(roll)+Math.abs(swing)+Math.abs(brow)<.001){
    ctx.drawImage(img,0,0)
    return
  }
  const {layers,bounds,brows}=getBody(img,a)
  const d=a.d, adult=!!a.style
  function draw(name,dx=0,dy=0,angle=0,px=a.x,py=a.e,shear=0,stretch=0){
    const {left,top,right,bottom}=bounds[name]
    const w=right-left,h=bottom-top
    if(w<=0 || h<=0)return
    ctx.save()
    ctx.translate(px+d*dx,py+d*dy)
    if(angle)ctx.rotate(angle)
    if(shear || stretch)ctx.transform(1,0,shear,1+stretch,0,0)
    ctx.drawImage(layers[name],left,top,w,h,left-px,top-py,w,h)
    ctx.restore()
  }
  draw('underpaint')
  const lag=.055*swing-.017*x
  const root=a.e-d*(adult?1.86:1.68)
  for(const side of [-1,1]){
    const suffix=side<0?'L':'R'
    draw('hairBack'+suffix,0,0,0,a.x,root,lag*.23,.003*y+side*.002*roll)
  }
  draw('costume',0,0,0,a.x,img.height,.0015*x,-.002*y)
  for(const side of [-1,1]){
    const suffix=side<0?'L':'R'
    draw('shoulder'+suffix,0,0,0,a.x,img.height,.003*x,-side*.009*roll-.004*y)
  }
  draw('neck',-.008*x,.005*y)
  draw('earL',-.028*x,-.017*y-.016*roll)
  draw('earR',-.028*x,-.017*y+.016*roll)
  draw('face')
  draw('nose',x*(adult?.047:.028),y*.018)
  draw('hairCrown',0,0,0,a.x,root,.003*x,.002*y)
  for(const side of [-1,1]){
    const suffix=side<0?'L':'R'
    const lift=brow*brows[+(side>0)].gain
    draw('brow'+suffix,0,-lift*(adult?.072:.094),side*lift*.032,a.x+side*d,a.e-d*(adult?.42:1.08))
    draw('hairSide'+suffix,0,0,0,a.x,root,.17*lag,.002*y)
    draw('bang'+suffix,0,0,0,a.x,root,.011*swing,.004*y)
  }
  draw('bangCenter',0,0,0,a.x,root,.008*swing,.004*y)
}
