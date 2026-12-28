import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {broadcast} from './broadcast.js'
import {avatars} from './avatars.js'
import {bind} from './rig.js'
import {bindSeparate,poseSeparate} from './separate-head.js'
assert.equal(broadcast(1.64,{},true).x,0)
assert.ok(broadcast(1.64,{},true).gazeX<-.2)
assert.ok(broadcast(2,{},true).x<-.15)
assert.equal(broadcast(2.1,{},true).mouth,0)
assert.equal(broadcast(2.1,{tracking:true,x:.86}).x,.86)
let frames=0
for(const a of avatars){
  const png=readFileSync(new URL(a.src,import.meta.url))
  const r=bind(a,png.readUInt32BE(16),png.readUInt32BE(20))
  bindSeparate(r,a)
  let body=0
  for(let i=0;i<100;i++){
    const s=broadcast(i/5,{},true)
    body+=(s.x+.45*s.roll-body)*.58
    poseSeparate(r,{...s,body,swing:0})
    const v=r.vertices
    for(let k=0;k<r.indices.length;k+=3){
      const u=r.indices[k]*4,b=r.indices[k+1]*4,c=r.indices[k+2]*4
      assert.ok((v[b]-v[u])*(v[c+1]-v[u+1])>(v[c]-v[u])*(v[b+1]-v[u+1]),a.name)
    }
    frames++
  }
}
console.log(frames,'broadcast poses passed')
