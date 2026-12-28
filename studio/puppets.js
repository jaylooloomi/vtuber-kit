import {separateHead,poseSeparate} from './separate-head.js'
// A registered surface owns its own texture, triangle subset and local warp.
// The common head projection is evaluated only once per frame.
import {loadPlates} from './plates.js'
import {bodyLayers} from './body.js'
import {paintEye} from './eyes.js'
import {paintMouth} from './mouth.js'
import {bind,poseMesh} from './rig.js'

// The back hair rests on the shoulders. Side locks and bangs follow the skull.
const torsoParts=new Set(['underpaint','hairBackL','hairBackR','costume','shoulderL','shoulderR','neck'])
const models=new WeakMap()
const canvas=(width,height)=>Object.assign(document.createElement('canvas'),{width,height})
function part(name,source,rig,bounds){
  const {w,h,indices,points}=rig
  let [l,t,r,b]=bounds||[w,h,0,0]
  if(!bounds){
    const data=source.getContext('2d').getImageData(0,0,w,h).data
    for(let i=3;i<data.length;i+=4){
      if(!data[i])continue
      const p=i>>2,x=p%w,y=Math.floor(p/w)
      l=Math.min(l,x);t=Math.min(t,y);r=Math.max(r,x+1);b=Math.max(b,y+1)
    }
  }
  if(r<=l||b<=t)throw Error('Missing part: '+name)
  l=Math.floor(l)-3;t=Math.floor(t)-3
  const image=canvas(Math.ceil(r)-l+3,Math.ceil(b)-t+3)
  const ctx=image.getContext('2d')
  ctx.translate(-l,-t)
  if(source)ctx.drawImage(source,0,0)
  const cells=[]
  for(let k=0;k<indices.length;k+=6){
    const a=points[indices[k]],z=points[indices[k+2]]
    if(a.u>r+1||z.u<l-1||a.v>b+1||z.v<t-1)continue
    for(let j=k;j<k+6;j++)cells.push(indices[j])
  }
  return {name,image,ctx,l,t,indices:new Uint16Array(cells),dynamic:!source}
}

export async function prepare(img,a){
  if(!models.has(img))models.set(img,build(img,a))
  return models.get(img)
}
async function build(img,a){
  const plates=a.direction ? undefined : await loadPlates(img,a)
  const body=bodyLayers(img,a,plates)
  const rig=bind(a,img.width,img.height)
  if(plates)separateHead(img,body,rig,a)
  const parts=[]
  for(const [name,layer] of Object.entries(body)){
    if(name==='hairCrown'){
      for(const side of [-1,1]){
        const x=a.eyes?a.eyes[side<0?0:1]:a.x+side*a.d,y=a.e+side*(a.slope||0)
        parts.push(part(side<0?'eyeL':'eyeR',null,rig,[x-46,y-38,x+46,y+38]))
      }
      parts.push(part('mouth',null,rig,[a.x-54,a.y-30,a.x+54,a.y+30]))
    }
    parts.push(part(name,layer,rig))
  }
  const model={a,img,rig,parts}
  ready.set(img,model)
  return model
}
const ready=new WeakMap()
export function puppet(img){
  const model=ready.get(img)
  if(!model)throw Error('Call prepare(img,avatar) before drawing')
  return model
}

export function animate(model,s){
  const {a,img,parts}=model
  for(const p of parts){
    if(!p.dynamic)continue
    p.ctx.clearRect(p.l,p.t,p.image.width,p.image.height)
    if(p.name==='mouth')paintMouth(p.ctx,img,a,s)
    else paintEye(p.ctx,img,a,s,p.name==='eyeL'?-1:1)
  }
}

// dx, dy, horizontal squeeze, bend. The bend increases with distance
// below the hair attachment point. All translations use interocular units.
export function localWarp(name,s,a){
  const d=a.d,side=name.endsWith('L')?-1:1
  const {x,y,roll,swing,brow}=s
  const far=Math.max(0,side*x)
  if(name==='eyeL'||name==='eyeR')return [.024*x*d,.009*y*d,-.055*far*far,0]
  if(name==='mouth')return [.037*x*d,.014*y*d,-.033*x*x,0]
  if(name==='nose'&&!a.style)return [.039*x*d,.026*y*d,0,0]
  if(name.startsWith('brow'))return [.018*x*d,-.085*d*brow,0,0]
  if(name.startsWith('ear'))return [-.048*x*d,-.018*(y-side*roll)*d,0,0]
  if(name.startsWith('hairBack'))return [-.014*x*d,0,0,.017*swing-.005*x]
  if(name.startsWith('hairSide'))return [0,0,0,.022*swing-.006*x]
  if(name.startsWith('bang'))return [0,0,0,(name==='bangCenter'?.017:.023)*swing+.007*x]
  if(name.startsWith('shoulder'))return [0,-side*roll*d*.018,0,0]
  return [0,0,0,0]
}

export function flat(ctx,model,s){
  for(const p of model.parts){
    const [dx,dy,k,bend]=localWarp(p.name,s,model.a)
    const pivot=p.l+p.image.width*.5
    ctx.save()
    ctx.transform(1+k,0,bend,1,dx-k*pivot-bend*p.t,dy)
    ctx.drawImage(p.image,p.l,p.t)
    ctx.restore()
  }
}

export function drawMeshes(gl,program){
  const buffers=new WeakMap()
  const bounds=gl.getUniformLocation(program,'bounds')
  const warp=gl.getUniformLocation(program,'warp')
  const textures=new WeakMap()
  gl.enable(gl.BLEND)
  gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA)
  return (model,s)=>{
    const {rig,parts,a}=model
    if(rig.torso)poseSeparate(rig,s)
    else poseMesh(rig,s)
    let activeMesh
    for(const p of parts){
      const mesh=rig.torso&&torsoParts.has(p.name)?rig.torso:rig.vertices
      if(mesh!==activeMesh){
        gl.bufferData(gl.ARRAY_BUFFER,mesh,gl.DYNAMIC_DRAW)
        activeMesh=mesh
      }
      let texture=textures.get(p)
      const init=!texture
      if(init){
        const buffer=gl.createBuffer()
        buffers.set(p,buffer)
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,buffer)
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,p.indices,gl.STATIC_DRAW)
        texture=gl.createTexture()
        textures.set(p,texture)
        gl.bindTexture(gl.TEXTURE_2D,texture)
        gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR)
        for(const key of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,key,gl.CLAMP_TO_EDGE)
      }else gl.bindTexture(gl.TEXTURE_2D,texture)
      if(init)gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,p.image)
      else if(p.dynamic)gl.texSubImage2D(gl.TEXTURE_2D,0,0,0,gl.RGBA,gl.UNSIGNED_BYTE,p.image)
      gl.uniform4f(bounds,p.l,p.t,p.image.width,p.image.height)
      gl.uniform4fv(warp,localWarp(p.name,s,a))
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,buffers.get(p))
      gl.drawElements(gl.TRIANGLES,p.indices.length,gl.UNSIGNED_SHORT,0)
    }
  }
}
