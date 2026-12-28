// Bind in source pixels. Each character's eye spacing and eye-to-lip span
// establish the local coordinate frame. Positive z points toward the viewer.
const smooth = (lo,hi,x) => {
  const t=Math.max(0,Math.min(1,(x-lo)/(hi-lo)))
  return t*t*(3-2*t)
}
export function bind(a,w,h){
  const {x,e,y,d}=a, adult=!!a.style
  const chin=y+(y-e)*(adult?.60:.72)
  const neck=chin+d*.45
  const joints=[
    ['body',null,w/2,h],['neck','body',x,neck],['head','neck',x,e],
    ['jaw','head',x,y],['hair','head',x,e-d],
    ['eyeL','head',a.eyes?.[0]??x-d,e-(a.slope||0)],['eyeR','head',a.eyes?.[1]??x+d,e+(a.slope||0)],
    ['lips','jaw',x,y]
  ]
  const bones={}
  for(const [name,parent,bx,by] of joints){
    const base=bones[parent] || {x:0,y:0}
    bones[name]={parent,x:bx,y:by,localX:bx-base.x,localY:by-base.y}
  }
  const points=[],triangles=[],cols=48,rows=56
  for(let j=0;j<=rows;j++)for(let i=0;i<=cols;i++){
    const u=i*w/cols,v=j*h/rows
    const dx=u-x,dy=v-e
    const lateral=Math.abs(dx)/d
    const side=smooth(1.45,2.55,lateral)
    const head=1-smooth(chin-d*(.45+side*.65),neck+d*1.65,v)
    const hair=side*head*smooth(-2.5,1,dy/d)
    const jaw=smooth(y-d*.25,chin,v)*(1-smooth(chin,neck,v))*(1-smooth(.6,1.9,lateral))
    // A rounded face with shallow temples. Keep the forehead and jaw
    // connected to the cheeks as they approach the hair and collar.
    const skull=1/(1+(lateral/2.02)**2)
    const forehead=smooth(.65,3.3,-dy/d)
    const chinWeight=smooth(e,chin,v)
    const depth=skull*(1-.63*forehead-.23*chinWeight)
    const nose=Math.exp(-((dx/d)**2*4+((v-e-.6*(y-e))/d)**2*3))
    const z=d*(depth*(adult?2.02:1.72)+nose*(adult?.31:.16)-.42*side)
    const brow=Math.exp(-(((Math.abs(dx)-d)/d)**2*3+((dy+(adult?.45:.82)*d)/d)**2*12))
    points.push({u,v,dx,dy,z,head,hair,jaw,brow,chinWeight,side})
    if(i&&j){
      const k=j*(cols+1)+i
      triangles.push(k-cols-2,k-cols-1,k,k-cols-2,k,k-1)
    }
  }
  return {bones,points,indices:new Uint16Array(triangles),vertices:new Float32Array(points.length*4),neck,d,e,x,w,h}
}

// Pose the continuous weighted surface. Project yaw and pitch before roll;
// neck follows the body, trailing hair follows a damped spring.
export function poseMesh(r,s){
  const {neck,head}=r.bones
  const yaw=s.x*.42,pitch=s.y*.21,roll=s.roll*.13
  const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch)
  const cr=Math.cos(roll),sr=Math.sin(roll)
  let k=0
  for(const p of r.points){
    const X=p.dx*(cy+.55*(1-cy)*p.side)+p.z*sy
    const Z=p.z*cy-p.dx*sy
    const Y=p.dy*cp+Z*sp*(1-.32*p.chinWeight)+head.localY
    const tx=X*cr-Y*sr+neck.x+head.localX+s.x*r.d*.16
    const ty=X*sr+Y*cr+neck.y
    const vx=p.u+(tx-p.u)*p.head+p.hair*s.swing*r.d*.19
    const vy=p.v+(ty-p.v)*p.head+p.jaw*r.d*.105*s.mouth-p.brow*s.brow*r.d*.095
    r.vertices[k++]=vx
    r.vertices[k++]=vy
    r.vertices[k++]=p.u/r.w
    r.vertices[k++]=p.v/r.h
  }
  return r.vertices
}

export function spring(){
  let offset=0,speed=0,previous=0
  return (now,target)=>{
    const dt=Math.min(.04,Math.max(0,now-previous))
    previous=now
    speed+=((target-offset)*74-speed*12)*dt
    offset+=speed*dt
    return Math.max(-1,Math.min(1,offset-target))
  }
}

export function createSurface(){
  const canvas=document.createElement('canvas')
  const gl=canvas.getContext('webgl2',{alpha:true,premultipliedAlpha:true,antialias:true})
  if(!gl)return null
  const program=gl.createProgram()
  function shader(type,src){
    const stage=gl.createShader(type)
    gl.shaderSource(stage,src)
    gl.compileShader(stage)
    if(!gl.getShaderParameter(stage,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(stage))
    gl.attachShader(program,stage)
  }
  shader(gl.VERTEX_SHADER,`#version 300 es
    layout(location=0) in vec4 point;
    uniform vec2 size;
    out vec2 uv;
    void main(){
      uv=point.zw;
      gl_Position=vec4((point.xy+64.)/size*vec2(2.,-2.)+vec2(-1.,1.),0.,1.);
    }`)
  shader(gl.FRAGMENT_SHADER,`#version 300 es
    precision highp float;
    uniform sampler2D art;
    in vec2 uv;
    out vec4 color;
    void main(){color=texture(art,uv);}`)
  gl.linkProgram(program)
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program))
  gl.useProgram(program)
  const size=gl.getUniformLocation(program,'size')
  gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer())
  gl.enableVertexAttribArray(0)
  gl.vertexAttribPointer(0,4,gl.FLOAT,false,0,0)
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,gl.createBuffer())
  gl.bindTexture(gl.TEXTURE_2D,gl.createTexture())
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true)
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR)
  for(const key of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,key,gl.CLAMP_TO_EDGE)
  return (ctx,art,rig,s)=>{
    if(gl.isContextLost())return false
    if(canvas.width!==art.width+128||canvas.height!==art.height+128){
      canvas.width=art.width+128
      canvas.height=art.height+128
      gl.viewport(0,0,canvas.width,canvas.height)
      gl.uniform2f(size,canvas.width,canvas.height)
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,rig.indices,gl.STATIC_DRAW)
    }
    gl.clear(gl.COLOR_BUFFER_BIT)
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,art)
    gl.bufferData(gl.ARRAY_BUFFER,poseMesh(rig,s),gl.DYNAMIC_DRAW)
    gl.drawElements(gl.TRIANGLES,rig.indices.length,gl.UNSIGNED_SHORT,0)
    ctx.drawImage(canvas,-64,-64)
    return true
  }
}
