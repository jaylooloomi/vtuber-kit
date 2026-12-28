import {anchors} from './angles/anchors.js'

const views=new WeakMap()
export function profile(a,side){
  const number=parseInt(a.src.split('/').pop(),10)
  const [l,r,e,x,y,slope=0]=anchors[side][number-1]
  return {...a,src:'angles/'+side+'/'+number+'.png',direction:side==='left'?-1:1,
    eyes:[l,r],x,y,e,slope}
}
export async function loadViews(a){
  const img=new Image()
  const entries=await Promise.all([a,profile(a,'left'),profile(a,'right')].map(async model=>{
    const art=model===a?img:new Image()
    art.src=model.src
    await art.decode()
    return {img:art,a:model}
  }))
  views.set(img,entries)
  return img
}

// Two thresholds keep a noisy tracking sample from alternating key drawings.
export function chooseView(img,a,x,last=0){
  const available=views.get(img)
  if(!available)return {img,a}
  const threshold=last && Math.sign(x)===last ? .69 : .83
  return available[Math.abs(x)<threshold?0:x<0?1:2]
}
