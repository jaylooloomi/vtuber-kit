import {pose,effects} from './motions.js'
import {avatars} from './avatars.js'
import {live} from './tracking.js'
import {bind,createSurface,spring} from './rig.js'

const idle={x:0,y:0,tilt:0,scale:1,mouth:0,blink:0}
const layer=document.createElement('canvas')
const paint=layer.getContext('2d')
let surface,rig,selected
function eye(c,img,a,side,closed){
  if(closed<.015)return
  const adult=!!a.style
  const eye=side<0?rig.bones.eyeL:rig.bones.eyeR
  const x=eye.x,y=eye.y-(adult?0:3)
  const rx=adult?24:a.d*.79,ry=adult?10:a.d*.61
  c.save()
  c.translate(x,y)
  c.beginPath()
  c.ellipse(0,0,rx,ry,0,0,Math.PI*2)
  c.clip()
  if(adult)c.drawImage(img,x-rx,y+10,rx*2,5,-rx,-ry,rx*2,ry*2)
  else {
    const skin=c.createLinearGradient(0,-ry,0,ry)
    skin.addColorStop(0,'#ffdaca')
    skin.addColorStop(1,'#ffebdf')
    c.fillStyle=skin
    c.fillRect(-rx,-ry,2*rx,2*ry)
  }
  const line=ry*.2*closed
  const open=ry*(1-closed)
  if(open>.75)c.drawImage(img,x-rx,y-ry,rx*2,ry*2,-rx,line-open,rx*2,open*2)
  c.globalAlpha=closed**2
  c.strokeStyle='#301924'
  c.lineWidth=adult?2:3.6
  c.lineCap='round'
  c.beginPath()
  c.moveTo(-rx*.82,line-ry*.22)
  c.quadraticCurveTo(0,line+ry*.42,rx*.82,line-ry*.22)
  c.stroke()
  c.restore()
}

function lips(c,a,s){
  const adult=!!a.style
  const gap=s.mouth*(adult?13:15)
  if(gap<.45 && s.smile<.12)return
  const width=(adult?20:10)*(1+.2*s.smile-.46*s.round)
  const corner=-s.smile*(adult?3:4)
  c.save()
  c.translate(rig.bones.lips.x,rig.bones.lips.y)
  c.beginPath()
  c.moveTo(-width,corner)
  c.quadraticCurveTo(0,-gap*.42-corner,width,corner)
  c.bezierCurveTo(width*.75,gap*1.18,-width*.75,gap*1.18,-width,corner)
  c.closePath()
  c.fillStyle=adult?'#491e28':'#852e46'
  c.fill()
  c.clip()
  c.fillStyle='#f8e8df'
  c.fillRect(-width*.78,-gap*.4,width*1.56,gap*(.53-.15*s.round))
  c.fillStyle=adult?'#ad5361':'#ff8794'
  c.beginPath()
  c.ellipse(0,gap*.92,width*.8,Math.max(.1,gap*.47),0,0,Math.PI*2)
  c.fill()
  c.restore()
}

export function draw(c,img,a,index,t,time,signal=live,swing=0){
  const p=index<0?idle:pose(index,t)
  const {width:w,height:h}=img
  if(selected!==a){rig=bind(a,w,h);selected=a}
  const scale=Math.min(430/w,570/h)*p.scale
  const auto=signal.tracking?0:Math.max(0,1-Math.abs(time%4.7-3)*8)
  const blink=Math.max(auto,signal.blink||0,p.blink)
  const s={
    x:signal.x||0,y:signal.y||0,roll:signal.roll||0,swing,
    brow:signal.brow||0,smile:signal.smile||0,round:signal.round||0,
    mouth:Math.max(signal.mouth||0,p.mouth)
  }
  if(layer.width!==w||layer.height!==h){layer.width=w;layer.height=h}
  paint.clearRect(0,0,w,h)
  paint.drawImage(img,0,0)
  eye(paint,img,a,-1,Math.max(blink,signal.left||0))
  eye(paint,img,a,1,Math.max(blink,signal.right||0))
  lips(paint,a,s)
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
}
// Repeatable preview without requesting media permissions.
function preview(t){
  const speech=Math.max(0,Math.sin(t*2.1))*(.55+.45*Math.sin(t*18))
  const blink=Math.max(0,1-Math.abs(t%3.1-1.65)*8)
  return {tracking:true,x:.88*Math.sin(t*1.45),y:.52*Math.sin(t*2.9),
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
    if(current)draw(c,current.img,current.a,index,Math.max(0,t),now/1000,signal,follow(now/1000,signal.x+signal.roll*.5))
    requestAnimationFrame(frame)
  }
  requestAnimationFrame(frame)
  return {
    async select(i){
      const id=++request,a=avatars[i],img=new Image()
      img.src=a.src
      await img.decode()
      if(id===request){current={img,a};follow=spring()}
    },
    demo(enabled){demo=enabled},
    play(i){index=i;at=performance.now()},
    stop(){index=-1}
  }
}
