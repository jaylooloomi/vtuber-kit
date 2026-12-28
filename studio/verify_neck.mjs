import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {avatars} from './avatars.js'
import {bind,poseMesh} from './rig.js'
import {broadcast} from './broadcast.js'
import {pose} from './motions.js'

let maxDrift=0
for(const a of avatars){
  const png=readFileSync(new URL(a.src,import.meta.url))
  const rig=bind(a,png.readUInt32BE(16),png.readUInt32BE(20))
  for(const x of [-1,1])for(const y of [-1,1]){
    const v=poseMesh(rig,{x,y,roll:x,brow:y,mouth:1,swing:x,body:x*1.45,breath:.5})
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
