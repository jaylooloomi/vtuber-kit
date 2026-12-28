import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {avatars} from './avatars.js'
import {bind} from './rig.js'
import {bindSeparate,poseSeparate} from './separate-head.js'
import {broadcast} from './broadcast.js'
import {pose} from './motions.js'

let maxDrift=0
for(const a of avatars){
  const png=readFileSync(new URL(a.src,import.meta.url))
  const rig=bind(a,png.readUInt32BE(16),png.readUInt32BE(20))
  bindSeparate(rig,a)
  for(const x of [-1,1])for(const y of [-1,1]){
    poseSeparate(rig,{x,y,roll:x,brow:y,mouth:1,swing:x,body:x*1.45,breath:.5})
    const v=rig.torso
    // Between eye line and chin, a vertical meridian must rotate as one
    // segment. Its x drift is allowed only from the specified roll.
    const angle=x*(rig.adult?.071:.095)
    const centre=rig.points.filter(p=>Math.abs(p.dx)<rig.d*.30 && p.v>=a.e && p.v<rig.neck)
    assert.ok(centre.length>=4)
    for(const p of centre){
      const idx=rig.points.indexOf(p)*4
      const q=centre.find(q=>q.u===p.u)
      const prev=rig.points.indexOf(q)*4
      const gap=p.v-q.v
      assert.ok(Math.abs(rig.vertices[idx]-rig.vertices[prev]+gap*Math.sin(angle))<.001,a.name)
      assert.ok(Math.abs(rig.vertices[idx+1]-rig.vertices[prev+1]-gap*Math.cos(angle))<.001,a.name)
    }
    rig.points.forEach((p,i)=>{
      if(p.v<rig.neck||Math.abs(p.dx)>rig.d)return
      const dx=Math.abs(v[i*4]-p.u)
      maxDrift=Math.max(maxDrift,dx)
      assert.ok(dx<rig.d*.06 && Math.abs(v[i*4+1]-p.v)<rig.d*.06,a.name)
    })
  }
}
for(const fps of [24,30,60]){
  let closed=0,last=false
  for(let i=0;i<20*fps;i++){
    const full=broadcast(i/fps,{},true).autoBlink===1
    if(full&&!last)closed++
    last=full
  }
  assert.equal(closed,7)
}
assert.equal(pose(46,1.24).wink,1)
assert.equal(pose(46,1.24).blink,0)
assert.equal(pose(48,2.2).blink,1)
for(const t of [1,2])assert.ok(Math.abs(pose(18,t-1/30).blink-pose(18,t).blink)<.03)
console.log({characters:avatars.length,maxDrift})
