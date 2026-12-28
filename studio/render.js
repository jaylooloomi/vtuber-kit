import {broadcast} from './broadcast.js'
import {animate,drawMeshes,flat,prepare,puppet} from './puppets.js'
export {prepare}
import {pose,effects} from './motions.js'
import {avatars} from './avatars.js'
import {live} from './tracking.js'
import {createSurface,spring} from './rig.js'

const idle={x:0,y:0,tilt:0,scale:1,mouth:0,blink:0}
let surface
export function draw(c,img,a,index,t,time,signal=live,swing=0){
  const p=index<0?idle:pose(index,t)
  const {width:w,height:h}=img
  const model=puppet(img)
  const scale=Math.min(430/w,570/h)*p.scale
  // Closing is faster than reopening. A short hold makes contact
  // visible even if the source is captured at 24 fps.
  const phase=time%4.7-3
  const auto=signal.tracking?0:Math.max(0,Math.min(1,1+phase/.085,1-(phase-.034)/.145))
  const blink=Math.max(index===46?0:(signal.autoBlink??auto),signal.blink||0,p.blink)
  const s={
    left:Math.max(blink,p.wink||0,signal.left||0),right:Math.max(blink,signal.right||0),
    gazeX:signal.gazeX||0,gazeY:signal.gazeY||0,
    x:signal.x||0,y:signal.y||0,roll:signal.roll||0,swing,body:signal.body||0,breath:signal.breath||0,
    brow:signal.brow||0,smile:signal.smile||0,round:signal.round||0,
    mouth:Math.max(signal.mouth||0,p.mouth)
  }
  animate(model,s)
  c.clearRect(0,0,640,800)
  c.save()
  c.translate(320+p.x,419+p.y)
  c.rotate(p.tilt)
  c.scale(scale,scale)
  c.translate(-w/2,-h/2)
  if(surface===undefined)surface=createSurface(drawMeshes)
  if(!surface?.(c,model,s))flat(c,model,s)
  c.restore()
  if(index>=0)effects(c,index,t)
}
export function start(canvas){
  const c=canvas.getContext('2d')
  let follow=spring()
  let demo=false,epoch=0,body=0,last=0,playback=null
  let current,request=0,index=-1,at=0
  function frame(now){
    const t=(now-at)/1000
    if(t>=3)index=-1
    const signal=broadcast((now-epoch)/1000,live,demo)
    if(playback)Object.assign(signal,playback())
    const dt=Math.max(0,Math.min(.1,(now-last)/1000))
    body+=(signal.x+.45*signal.roll-body)*(1-Math.exp(-dt/.23))
    last=now
    signal.body=body
    if(current)draw(c,current.img,current.a,index,Math.max(0,t),now/1000,signal,follow(now/1000,signal.x+signal.roll*.5))
    requestAnimationFrame(frame)
  }
  requestAnimationFrame(frame)
  return {
    async select(i){
      const id=++request,a=avatars[i],img=new Image()
      img.src=a.src
      await img.decode()
      if(id!==request)return
      await prepare(img,a)
      if(id===request){current={img,a};follow=spring()}
    },
    demo(enabled){demo=enabled;epoch=performance.now()},
    voice(read){playback=read},
    play(i){index=i;at=performance.now()},
    stop(){index=-1}
  }
}
