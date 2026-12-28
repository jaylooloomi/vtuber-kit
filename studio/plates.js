// Register each painted scalp and blank face to its own eye line and jaw.
function canvas(img){
  return Object.assign(document.createElement('canvas'),{width:img.width,height:img.height})
}

const cache=new WeakMap()
export function loadPlates(img,a){
  if(!cache.has(img))cache.set(img,register(img,a))
  return cache.get(img)
}

async function register(img,a){
  const raw=new Image()
  raw.src=a.src.replace('art/','bases/')
  await raw.decode()
  const {x,y,e,d}=a,adult=!!a.style
  const w=raw.width,h=raw.height
  const skin=canvas(img),roots=canvas(img)
  const c=skin.getContext('2d')
  const top=e-(adult?2.8:2.32)*d
  const bottom=y+(y-e)*1.1
  const wide=d*2.24
  // Sample only the interior of the painted oval. Narrow the sample near
  // the chin so that the reference outline never appears inside the face.
  for(let row=Math.floor(top);row<=bottom;row++){
    const t=Math.max(0,(row-top)/(bottom-top))
    const half=w*(adult?.24:.32)*(1-.44*Math.pow(t,7))
    c.drawImage(raw,w*.5-half,h*((adult?.35:.34)+t*.55),2*half,1,x-wide,row,2*wide,1)
  }
  const cap=roots.getContext('2d')
  const rx=2.48*d,ry=d*(adult?3.4:3.22)
  cap.save()
  cap.translate(x,e)
  cap.scale(rx,ry)
  cap.beginPath()
  cap.moveTo(-1,-1)
  cap.lineTo(1,-1)
  cap.lineTo(1,-.08)
  cap.lineTo(.87,-.08)
  cap.bezierCurveTo(.77,-.94,-.77,-.94,-.87,-.08)
  cap.lineTo(-1,-.08)
  cap.closePath()
  cap.clip()
  cap.drawImage(raw,-1,-1,2,1.58)
  cap.restore()
  return {skin,roots}
}
