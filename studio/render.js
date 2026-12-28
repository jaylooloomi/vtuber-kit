import {paintBody} from './body.js'
import {paintEyes} from './eyes.js'
import {paintMouth} from './mouth.js'
import {loadViews,chooseView} from './views.js'
import {pose,effects} from './motions.js'
import {avatars} from './avatars.js'
import {live} from './tracking.js'
import {bind,createSurface,spring} from './rig.js'

const idle={x:0,y:0,tilt:0,scale:1,mouth:0,blink:0}
const layer=document.createElement('canvas')
const paint=layer.getContext('2d')
let surface,rig,selected
export function draw(c,front,model,index,t,time,signal=live,swing=0,last=0){
  const {img,a}=chooseView(front,model,signal.x||0,last)
  const dir=a.direction||0
  const p=index<0?idle:pose(index,t)
  const {width:w,height:h}=img
  if(selected!==a){rig=bind(a,w,h);selected=a}
  const scale=Math.min(430/w,570/h)*p.scale
  const auto=signal.tracking?0:Math.max(0,1-Math.abs(time%4.7-3)*8)
  const blink=Math.max(auto,signal.blink||0,p.blink)
  const s={
    left:Math.max(blink,signal.left||0),right:Math.max(blink,signal.right||0),
    gazeX:signal.gazeX||0,gazeY:signal.gazeY||0,
    x:dir?(signal.x-dir*.89)*.66:signal.x||0,y:signal.y||0,roll:signal.roll||0,swing,
    brow:signal.brow||0,smile:signal.smile||0,round:signal.round||0,
    mouth:Math.max(signal.mouth||0,p.mouth)
  }
  if(layer.width!==w||layer.height!==h){layer.width=w;layer.height=h}
  paint.clearRect(0,0,w,h)
  paintBody(paint,img,a,s)
  paintEyes(paint,img,a,s)
  paintMouth(paint,img,a,s)
  c.clearRect(0,0,640,800)
  c.save()
  c.translate(320+p.x,419+p.y+5*Math.sin(time*2))
  c.rotate(p.tilt+.012*Math.sin(time*1.5))
  c.scale(scale,scale)
  c.translate(-w/2,-h/2)
  const deform=Math.abs(s.x)+Math.abs(s.y)+Math.abs(s.roll)+Math.abs(s.brow)+Math.abs(swing)+s.mouth
  if(deform>.001 && surface===undefined)surface=createSurface()
  if(deform<=.001||!surface?.(c,layer,rig,s))c.drawImage(layer,0,0)
  c.restore()
  if(index>=0)effects(c,index,t)
  return dir
}
// Repeatable preview without requesting media permissions.
function preview(t){
  const speech=Math.max(0,Math.sin(t*2.1))*(.55+.45*Math.sin(t*18))
  const blink=Math.max(0,1-Math.abs(t%3.1-1.65)*8)
  return {tracking:true,gazeX:.44*Math.sin(t),gazeY:.2*Math.cos(t),x:.98*Math.sin(t*1.45),y:.52*Math.sin(t*2.9),
    roll:.35*Math.sin(t*1.1),left:blink,right:blink,mouth:speech,
    smile:.55,round:.5+.5*Math.cos(t*7),brow:Math.sin(t*2)}
}
export function start(canvas){
  const c=canvas.getContext('2d')
  let follow=spring()
  let demo=false
  let current,request=0,index=-1,at=0
  function frame(now){
    const t=(now-at)/1000
    if(t>=3)index=-1
    const signal=demo?preview(now/1000):live
    if(current)current.last=draw(c,current.img,current.a,index,Math.max(0,t),now/1000,signal,follow(now/1000,signal.x+signal.roll*.5),current.last)
    requestAnimationFrame(frame)
  }
  requestAnimationFrame(frame)
  return {
    async select(i){
      const id=++request,a=avatars[i],img=await loadViews(a)
      if(id===request){current={img,a};follow=spring()}
    },
    demo(enabled){demo=enabled},
    play(i){index=i;at=performance.now()},
    stop(){index=-1}
  }
}
