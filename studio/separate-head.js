import {jawLine} from './body.js'

const smooth=t=>{t=Math.max(0,Math.min(1,t));return t*t*(3-2*t)}

// Reuse the cut edge of the face mask. Continue the shaded throat into
// the hidden strip, so turning or lifting the chin uncovers real neck pixels.
export function separateHead(img,body,rig,a){
  const {w,h,d}=rig
  const c=body.neck.getContext('2d')
  const temp=Object.assign(document.createElement('canvas'),{width:w,height:h})
  const source=temp.getContext('2d')
  source.drawImage(img,0,0)
  const rgba=source.getImageData(0,0,w,h).data
  const jaw=jawLine(rgba,w,a)
  const radius=d*(a.style==='帥氣'?1.86:a.style?1.60:1.32)
  const reach=Math.ceil(d*.51)
  const fringe=[body.hairSideL,body.hairSideR].map(layer=>layer.getContext('2d'))
  // Pixels below the jaw can include the original shadow painted on the
  // throat. They must not move a second time with the side locks.
  for(let u=Math.ceil(a.x-radius);u<=a.x+radius;u++){
    const top=Math.max(jaw[u]+1,Math.floor(a.y-.28*d))
    for(const side of fringe){
      c.drawImage(side.canvas,u,top,1,h-top,u,top,1,h-top)
      side.clearRect(u,top,1,h-top)
    }
  }
  // The first pixels after the ink still carry antialiasing from the
  // chin. Leaving them on a stationary surface creates a second contour.
  const fixed=['underpaint','hairBackL','hairBackR','neck','costume','shoulderL','shoulderR']
    .map(name=>body[name].getContext('2d'))
  const edge=a.style?3:2
  // Some pale outlines have a wide translucent halo against empty space.
  const cut=u=>rgba[4*(w*(jaw[u]+5)+u)+3]<100?5:edge
  for(let u=Math.ceil(a.x-radius);u<=a.x+radius;u++){
    const bottom=jaw[u]
    if(bottom<a.y-.25*d)continue
    for(const ctx of fixed)ctx.clearRect(u,bottom+1,1,cut(u))
    // Preserve the outer silhouette on the rotating mesh only.
    if(rgba[4*(w*(bottom+edge+1)+u)+3]<100){
      body.face.getContext('2d').drawImage(img,u,bottom+1,1,edge,u,bottom+1,1,edge)
    }
  }
  c.save()
  c.globalCompositeOperation='destination-over'
  for(let u=Math.ceil(a.x-radius);u<=a.x+radius;u++){
    const bottom=jaw[u]
    if(!bottom)continue
    const start=bottom+cut(u)+1
    if(rgba[4*(w*start+u)+3]<160)continue
    c.drawImage(img,u,start,1,1,u,bottom-reach,1,reach+edge+1)
  }
  // Keep a bleed under the high fur collars where they meet the neck.
  if(a.style==='帥氣'){
    const v=Math.round(a.y-.3*d)
    for(const side of [-1,1]){
      const u=Math.round(a.x+(side<0?-2.15:1.76)*d)
      c.drawImage(img,u,v,.39*d,1.9*d,u,v,.39*d,1.9*d)
    }
  }
  c.restore()
  if(a.src==='art/42.png'){
    // 兔音 has a translucent white jaw border over clear space. Move the
    // complete contour up to the alpha gap, including its anti-aliased fringe.
    const face=body.face.getContext('2d')
    for(let u=85;u<=182;u++){
      if(u>113 && u<154)continue
      let end=278
      while(end<297 && rgba[4*(end*w+u)+3]>8)end++
      if(end===297)continue
      for(const ctx of fixed)ctx.clearRect(u,266,1,end-265)
      face.clearRect(u,274,1,end-274)
      face.drawImage(img,u,274,1,end-274,u,274,1,end-274)
    }
  }
  // Carry a narrow bleed on the skull mesh where the outer eye masks
  // meet the moving side hair. Keep the iris and lid entirely out of it.
  if(a.style!=='帥氣'){
    const cheek=body.face.getContext('2d')
    cheek.save()
    cheek.globalCompositeOperation='destination-over'
    for(const side of [-1,1]){
      const u=Math.floor(a.x+d*(side<0?-2.12:1.69))
      const v=Math.floor(a.e-(a.style?.43:.13)*d)
      const height=d*(a.style?1.74:.8)
      cheek.drawImage(img,u,v,.43*d,height,u,v,.43*d,height)
    }
    cheek.restore()
  }
  bindSeparate(rig,a)
}

export function bindSeparate(rig,a){
  rig.torso=new Float32Array(rig.vertices.length)
  rig.adult=!!a.style
}

export function poseSeparate(r,s){
  const yaw=(r.adult?.265:.32)*s.x,roll=(r.adult?.071:.095)*s.roll
  const cos=Math.cos(roll),sin=Math.sin(roll)
  const cy=Math.cos(yaw),sy=Math.sin(yaw),pivot=r.neck-r.e
  let i=0
  for(const p of r.points){
    const {u,v,dx,dy}=p
    const lift=1-smooth((v-r.neck)/(r.h-r.neck))
    const bx=.036*r.d*(s.body||0)*lift,by=-.06*r.d*(s.breath||0)*lift
    r.torso[i]=u+bx; r.torso[i+1]=v+by
    r.torso[i+2]=u/r.w; r.torso[i+3]=v/r.h
    // Depth is constant down each facial meridian, including the jaw.
    const side=smooth((Math.abs(dx)/r.d-1.16)/1.32)
    const depth=1/(1+(dx/(2*r.d))**2)
    const X=dx*cy+r.d*sy*(.81*depth-.13*side)
    const Y=dy+r.d*.12*s.y*depth
    const tx=X*cos-(Y-pivot)*sin
    const ty=X*sin+(Y-pivot)*cos+pivot
    // The long locks terminate on the shoulders, outside the jaw.
    const lock=1-smooth((Math.abs(dx)/r.d-1.02)/1.06)*smooth((v-r.e)/(pivot-.25*r.d))
    r.vertices[i]=u+bx+(tx-dx)*lock
    r.vertices[i+1]=v+by+(ty-dy)*lock
    r.vertices[i+2]=u/r.w; r.vertices[i+3]=v/r.h
    i+=4
  }
}
