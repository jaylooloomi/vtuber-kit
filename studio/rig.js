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
    // Fade the shared face projection out before it reaches the collar.
    // Keep the entire neck row together, including its underpaint.
    const mantle=a.style==='帥氣' ? smooth(1.35,3.45,lateral)*smooth(-.45,1.75,dy/d) : 0
    const head=(1-mantle)*(1-smooth(y-.96*d,chin+.17*d,v))
    const hair=side*head*smooth(-2.5,1,dy/d)
    const turn=(1-mantle)*(1-smooth(y-d*(.43+side*.52),chin+.30*d,v))
    const jaw=smooth(y-d*.32,chin-.2*d,v)*(1-smooth(chin-.2*d,neck,v))*(1-smooth(.6,1.9,lateral))
    // A rounded face with shallow temples. Keep the forehead and jaw
    // connected to the cheeks as they approach the hair and collar.
    const skull=1/(1+(lateral/2.02)**2)
    const forehead=smooth(.65,3.3,-dy/d)
    const chinWeight=smooth(e,chin,v)
    const depth=skull*(1-.63*forehead-.23*chinWeight)
    const nose=Math.exp(-((dx/d)**2*4+((v-e-.6*(y-e))/d)**2*3))
    const z=d*(depth*(adult?2.02:1.72)+nose*(adult?.31:.16)-.42*side)
    const brow=Math.exp(-(((Math.abs(dx)-d)/d)**2*3+((dy+(adult?.45:.82)*d)/d)**2*12))
    points.push({u,v,dx,dy,z,head,turn,hair,jaw,brow,chinWeight,side})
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
  const yaw=s.x*.32,pitch=s.y*.16,roll=s.roll*.10
  const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch)
  const cr=Math.cos(roll),sr=Math.sin(roll)
  let k=0
  for(const p of r.points){
    const X=p.dx*(cy+.55*(1-cy)*p.side)+p.z*sy
    const Z=p.z*cy-p.dx*sy
    const Y=p.dy*cp+Z*sp*(1-.32*p.chinWeight)+head.localY
    const tx=X*cr-Y*sr+neck.x+head.localX+s.x*r.d*.16
    const ty=X*sr+Y*cr+neck.y
    const vx=p.u+(tx-p.u)*p.turn+p.hair*s.swing*r.d*.19
    const vy=p.v+(ty-p.v)*p.head+p.jaw*r.d*.055*s.mouth-p.head*p.brow*s.brow*r.d*.095
    // Delayed shoulder turn fades toward the waist. Keep each shared seam aligned.
    const lift=1-smooth(r.neck,r.h,p.v)
    const chest=lift*(1-.78*p.head)
    r.vertices[k++]=vx+(s.body||0)*r.d*.04*lift
    r.vertices[k++]=vy-(s.breath||0)*r.d*.071*chest+(s.body||0)*p.dx*.014*chest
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

export function createSurface(meshRenderer){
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
    uniform vec4 bounds, warp;
    out vec2 uv;
    void main(){
      vec2 local=point.zw*(size-128.)-bounds.xy;
      uv=local/bounds.zw;
      float drop=max(0.,local.y);
      float bend=drop*smoothstep(0.,bounds.w,drop)*warp.w;
      vec2 offset=warp.xy+vec2((local.x-bounds.z*.5)*warp.z+bend,0.);
      gl_Position=vec4((point.xy+offset+64.)/size*vec2(2.,-2.)+vec2(-1.,1.),0.,1.);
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
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true)
  const render=meshRenderer(gl,program)
  return (ctx,model,s)=>{
    if(gl.isContextLost())return false
    const {w,h}=model.rig
    if(canvas.width!==w+128||canvas.height!==h+128){
      canvas.width=w+128
      canvas.height=h+128
      gl.viewport(0,0,canvas.width,canvas.height)
      gl.uniform2f(size,canvas.width,canvas.height)
    }
    gl.clear(gl.COLOR_BUFFER_BIT)
    render(model,s)
    ctx.drawImage(canvas,-64,-64)
    return true
  }
}
