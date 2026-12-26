import {avatars} from './avatars.js'
import {pose,effects} from './motions.js'
import {live} from './tracking.js'

const idle={x:0,y:0,tilt:0,scale:1,mouth:0,blink:0}
export function draw(c,img,a,index,t,time,signal=live){
  const p=index<0?idle:pose(index,t)
  const {width:w,height:h}=img
  const s=Math.min(430/w,570/h)*p.scale
  c.clearRect(0,0,640,800)
  c.save()
  c.translate(320+p.x+signal.x*12,419+p.y+signal.y*12+5*Math.sin(time*2))
  c.rotate(p.tilt+signal.x*.07+.012*Math.sin(time*1.5))
  c.scale(s,s)
  c.translate(-w/2,-h/2)
  c.drawImage(img,0,0)
  const {x,y,e,d}=a
  const blink=Math.max(signal.blink,p.blink,1-Math.abs(time%4.7-3)*10)
  if(blink>.48){
    for(const side of [-1,1]){
      c.save()
      c.translate(x+side*d,e-3)
      c.beginPath()
      c.ellipse(0,0,d*.79,d*.61,0,0,7)
      c.clip()
      const skin=c.createLinearGradient(0,-23,0,24)
      skin.addColorStop(0,'#ffdaca')
      skin.addColorStop(1,'#ffebdf')
      c.fillStyle=skin
      c.fillRect(-36,-30,72,60)
      c.strokeStyle='#432135'
      c.lineWidth=3.5
      c.lineCap='round'
      c.beginPath()
      c.moveTo(-21,1)
      c.quadraticCurveTo(0,13,21,1)
      c.stroke()
      c.restore()
    }
  }
  const m=Math.max(signal.mouth,p.mouth)
  if(m>.08){
    c.translate(x,y)
    c.scale(1,.22+.78*m)
    c.beginPath()
    c.moveTo(-10,-2)
    c.quadraticCurveTo(0,0,10,-2)
    c.bezierCurveTo(8,16,-8,16,-10,-2)
    c.fillStyle='#852e46'
    c.fill()
    c.clip()
    c.fillStyle='#ff8794'
    c.beginPath()
    c.ellipse(0,11,8,6,0,0,7)
    c.fill()
  }
  c.restore()
  if(index>=0)effects(c,index,t)
}

export function start(canvas){
  const c=canvas.getContext('2d')
  let current,request=0,index=-1,at=0
  function frame(now){
    const t=(now-at)/1000
    if(t>=3)index=-1
    if(current)draw(c,current.img,current.a,index,Math.max(0,t),now/1000)
    requestAnimationFrame(frame)
  }
  requestAnimationFrame(frame)
  return {
    async select(i){
      const id=++request,a=avatars[i],img=new Image()
      img.src=a.src
      await img.decode()
      if(id===request)current={img,a}
    },
    play(i){index=i;at=performance.now()},
    stop(){index=-1}
  }
}
