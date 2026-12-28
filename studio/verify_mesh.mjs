import {profile} from './views.js'
import {bind,poseMesh} from './rig.js'
import {avatars} from './avatars.js'
import {readFileSync} from 'node:fs'
let min=100,flips=0
for(const a of avatars.flatMap(a=>[a,profile(a,'left'),profile(a,'right')])){
const b=readFileSync(new URL(a.src,import.meta.url)),r=bind(a,b.readUInt32BE(16),b.readUInt32BE(20))
for(const brow of [-1,1])for(const mouth of [0,1])for(const x of (a.direction?[-.14,.14]:[-1,1]))for(const y of [-1,1])for(const roll of [-1,1])for(const swing of [-1,1]){
 const v=poseMesh(r,{x,y,roll,swing,brow,mouth})
 for(let i=0;i<r.indices.length;i+=3){
 const A=r.indices[i]*4,B=r.indices[i+1]*4,C=r.indices[i+2]*4
 const area=((v[B]-v[A])*(v[C+1]-v[A+1])-(v[C]-v[A])*(v[B+1]-v[A+1]))/(r.w*r.h/48/56)
 min=Math.min(area,min)
 if(!(area>0))flips++
 }
}}
console.log({min,flips})
if(flips)process.exitCode=1
