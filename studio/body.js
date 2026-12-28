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

// Composite order for the front-facing rig. Facial expressions are inserted
// just before the crown. The two source plates contain no eyes or lips.
const frontOrder=[
  'underpaint','hairBackL','hairBackR','costume','shoulderL','shoulderR',
  'neck','earL','earR','hairRoots','face','forehead','nose','browL','browR',
  'hairCrown','hairSideL','hairSideR','bangL','bangCenter','bangR'
]

// Fit the chin from the edge under the cheeks, not the outer silhouette
// (often a scarf or a ponytail). Follow a separate path on each side.
export function jawLine(rgba,w,a){
  const {x,y,e,d}=a, adult=!!a.style
  const radius=(a.style==='帥氣'?2.02:adult?1.8:1.88)*d
  const line=new Int16Array(w)
  const luminance=(u,v)=>{
    const j=(v*w+u)*4
    return (rgba[j]+2*rgba[j+1]+rgba[j+2])*rgba[j+3]/1020
  }
  for(const side of [-1,1]){
    let last=0,previous=0
    for(let i=0;i<radius;i++){
      const t=i/radius, u=x+side*i
      const target=e+(y-e)*(adult?1.61:1.70)*Math.sqrt(1-t**(adult?1.7:2.4))
      const predicted=i?last+target-previous:target
      let best=-Infinity,chin=target
      for(let v=Math.round(target-.23*d);v<=target+.23*d;v++){
        const edge=luminance(u,v-2)-luminance(u,v)
        const score=edge-1.5*square(v-target)-(i?7:0)*square(v-predicted)
        if(score>best){best=score;chin=v}
      }
      line[u]=chin
      last=chin
      previous=target
    }
  }
  return line
}

// Find the brow ridge by local contrast, excluding the upper lashes. Unlike
// the legacy overlay, the isolated brow must not lift the fringe with it.
function frontBrow(rgba,w,a,side){
  const {x,e,d,slope=0}=a,adult=!!a.style
  const path=new Int16Array(w),visible=new Uint8Array(w)
  const band=Math.round(adult?d*.14:d*.09)
  const value=(u,v)=>rgba[(w*v+u)*4+1]
  let previous=0,lastTarget=0
  for(let i=Math.round(d*.32);i<d*1.68;i++){
    const u=x+side*i,t=i/d
    const arch=1-square((t-1.08)/.79)
    const target=e+side*slope-d*(adult?.31+.17*arch:1+.15*arch)
    const expected=previous?previous+target-lastTarget:target
    let best=-Infinity,row=Math.round(target)
    for(let v=Math.round(target-.22*d);v<=target+.22*d;v++){
      if(v>e+side*slope-d*(adult?.29:.89))break
      const centre=value(u,v)*.5+(value(u,v-1)+value(u,v+1))*.25
      const above=value(u,v-band-1),below=value(u,v+band+1)
      const score=(above+below)*.5-centre-2*square(v-expected)-.38*square(v-target)
      if(score>best){best=score;row=v}
    }
    path[u]=row
    previous=row
    lastTarget=target
    // A brow against skin has warm, relatively bright pixels on both sides.
    visible[u]=[row-band-1,row+band+1].every(v=>{
      const k=4*(v*w+u)
      return rgba[k]>(adult?94:194) && rgba[k]>rgba[k+2]+(adult?8:12) && rgba[k+1]>=rgba[k+2]-(adult?9:5)
    }) ? 1 : 0
  }
  return {path,visible,band}
}

function frontMasks(plates,w,h,a,rgba,brows,put){
  const {x,e,y,d}=a, adult=!!a.style
  const sample=c=>c.getContext('2d').getImageData(0,0,w,h).data
  const skin=sample(plates.skin),roots=new Uint32Array(sample(plates.roots).buffer)
  const base=new Uint32Array(rgba.buffer)
  const jaw=jawLine(rgba,w,a)
  const width=a.style==='帥氣'?2.02:adult?1.80:1.88
  const height=adult?2.58:2.08
  const forehead=adult?-.43:-.93
  const near=(u,v)=>4*(Math.round(v)*w+Math.round(u))
  const shade=[]
  // Match the freshly painted base to cheek skin on this individual.
  for(let c=0;c<3;c++){
    const deltas=[]
    for(const side of [-1,1])for(let n=0;n<8;n++){
      const k=near(x+side*(.57+n*.04)*d,e+(adult?.83:.88)*d)
      deltas.push(rgba[k+c]-skin[k+c])
    }
    shade.push(clamp(deltas.sort((a,b)=>a-b)[8],-35,35))
  }
  function tone(k){
    const colour=c=>clamp(skin[k+c]+shade[c],0,255)
    return colour(0) | colour(1)<<8 | colour(2)<<16 | 0xff000000
  }
  const opaque=i=>rgba[i*4+3]>=210

  // The chin is often much darker than the forehead (including beards).
  // Continue the painted skin between the actual upper/lower lip margins,
  // carrying local colour and lighting over the unseen skin texture.
  const id=parseInt(a.src.split('/').pop(),10)
  const half=adult?(id<=62?32:id<=68?23:id<=74?28:22):Math.max(14,.42*d)
  function lipSkin(u,v,k){
    const f=(u-x)/half
    const radius=Math.sqrt(1-f*f)
    const seam=y+Math.round((a.slope||0)*f-(adult?3:0)*f*f)
    const top=seam-(adult?Math.ceil(3+(id===53?5:7)*radius):6)
    const bottom=seam+(adult?Math.ceil(4+10*radius):6)
    if(v<=top || v>=bottom)return 0
    const lo=near(u,top),hi=near(u,bottom),t=(v-top)/(bottom-top)
    const color=c=>{
      const skinEdge=skin[lo+c]*(1-t)+skin[hi+c]*t
      const edge=rgba[lo+c]*(1-t)+rgba[hi+c]*t
      return clamp(Math.round(edge+(skin[k+c]-skinEdge)*.75),0,255)
    }
    return color(0) | color(1)<<8 | color(2)<<16 | 0xff000000
  }

  // Separate texture ownership from the visible footprint. No pixels from
  // inside the orbital or lip masks may be used for hair, bleed, or skin.
  return (u,v,i,original)=>{
    const right=+(u>=x),side=right?1:-1
    const dx=Math.abs(u-x)/d,dy=(v-e)/d
    if(dx>2.65 || dy< -3.32 || v>y+(y-e)*.98)return original
    if((roots[i]>>>24) && opaque(i))put(19,i,u,v,roots[i])
    // The high, brushed-back blond wave on 71 sits above the forehead.
    // Include the centre part from the crest down to the curved hairline.
    if(id===71 && dx<.64 && dy>=-2.82 && dy< -2.18+.11*dx)return 17
    const vertical=dy-side*(a.slope||0)/d
    const orbit=square((dx-1.04)/(adult?.62:.78))+square((vertical+(adult?.02:.07))/(adult?.25:.61))
    const lip=Math.abs(u-x)<half && Math.abs(v-y)<16 ? lipSkin(u,v,4*i):0
    const lash=adult?2:Math.max(Math.abs((dx-1.26)/.65),Math.abs((vertical+.23)/.36))
    const eye=orbit<1 || lash<1
    const mouth=!!lip
    const erased=eye||mouth
    const dome=dy<0 && square(dx/width)+square(dy/height)<=1
    const inside=dome || (dy>=0 && v<=jaw[u])
    if(!inside && !erased){
      if(original===9 || original===11 || original===12 || original===10){
        if(v>y && dx<1.2)return 6
        return dy<0?(dx<.65?17:16+2*right):14+right
      }
      return original
    }
    if(!opaque(i) && !erased)return original
    const k=4*i,fill=lip||tone(k)
    const {path,visible:exposed,band}=brows[right]
    const ridge=path[u] && Math.abs(v-path[u])<=band
    const isBrow=!erased && ridge && (exposed[u] || adult)
    const nose=!erased && square(dx/(adult?.56:.17))+square(((v-e)/(y-e)-.57)/(adult?.245:.15))<1
    const r=rgba[k],g=rgba[k+1],b=rgba[k+2]
    const warm=r>g+5 && r>b+(adult?7:13) && g>b-(adult?9:1)
    const visible=warm && r>(adult?100:229) && g>(adult?60:181) && (adult || r-g<56)
    // Below the brows, keep the cheek contour and its drawn outline.
    // Above them, distinguish fringe and forehead by local complexion.
    const fringe=!erased && !isBrow && !nose &&
      (dy<(adult?-.27:-.56) || (dx<(adult?.3:.45) && dy<.06) ||
       (dx>1.67 && dy<.42)) && !visible
    const plate=erased||nose||isBrow||fringe ? fill : base[i]
    // The underlying face/forehead overlap so vertical brow movement
    // never exposes scalp through their horizontal junction.
    if(dy>=forehead-.26)put(9,i,u,v,plate)
    if(dy<forehead+.12)put(20,i,u,v,plate)
    if(fringe){
      // Continue a slim arc under an occluding hair lock. Keep the original
      // lock intact above this line; it can swing away independently.
      if(ridge && !exposed[u] && dx<1.57 && dx>.43 &&
         Math.abs(v-path[u])<=(adult?2:1))put(11+right,i,u,v,adult?0xff2b2434:0xff594158)
      return dx<.65?17:16+2*right
    }
    if(isBrow)return 11+right
    if(nose)return 10
    return 0
  }
}

function separate(img,a,plates){
  const w=img.width,h=img.height,{x,e,y,d}=a
  const adult=!!a.style, male=a.style==='帥氣'
  const layers={},bounds={},planes=[]
  for(const name of plates?[...names,'hairRoots','forehead']:names){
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
  const brows=[-1,1].map(side=>(plates?frontBrow:traceBrow)(rgba,w,a,side))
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

  const front=plates && frontMasks(plates,w,h,a,rgba,brows,put)
  for(let v=0,i=0;v<h;v++)for(let u=0;u<w;u++,i++){
    if(!rgba[4*i+3])continue
    const id=region(u,v,i)
    const part=labels[i]=front?front(u,v,i,id):id
    if(part)put(part,i,u,v,source[i])
  }

  // Keep a narrow bleed behind moving seams. Extend the forehead over the
  // original brow using the skin/hair colours immediately above and below it.
  const margin=Math.ceil(.19*d)
  for(let v=0,i=0;v<h;v++)for(let u=0;u<w;u++,i++){
    const id=labels[i]
    if(!id || (front && [9,10,11,12,16,17,18].includes(id)))continue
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

export function bodyLayers(img,a,plates){
  if(plates){
    const {layers}=separate(img,a,plates)
    return Object.fromEntries(frontOrder.map(name=>[name,layers[name]]))
  }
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
