// Times are seconds. Eye movements start before the neck follows.
const clamp=x=>Math.max(0,Math.min(1,x))
function ease(t){
  t=clamp(t)
  return t*t*(3-2*t)
}
const pulse=(t,rise,hold,fall)=>ease(t/rise)-ease((t-rise-hold)/fall)
const looks=[
  [1.54,-.32,.08,1.05],[4.45,.17,-.06,.66],[7.17,-.39,.14,1.56],
  [10.6,.24,.07,.95],[14.24,-.29,-.04,1.37],[17.63,.12,.11,.7]
]
const blinks=[1.71,5.38,7.31,11.98,12.29,16.53,19.16]
// A silent rehearsal score, with gaps between phrases and changing lip width.
const phrases=[
  [.35,'47165845','12053231'],[2.28,'675839345','316620123'],
  [4.8,'47584','06510'],[6.46,'8756374758','1336012461'],
  [9.2,'675438','142610'],[11.33,'477638572','333206155'],
  [14.07,'887564384','013261056'],[17.1,'655884753','526512216']
]
function rehearsal(t){
  for(const [start,open,shape] of phrases){
    const u=(t-start)/.193
    if(u<0 || u>=open.length)continue
    const i=Math.floor(u),f=u-i
    const peak=Number(open[i])*.102
    const base=.025*pulse(u,.3,open.length-.7,.4)
    return {mouth:base+peak*pulse(f,.34,.08,.58),round:Number(shape[i])*.125*pulse(f,.25,.42,.33)}
  }
  return {mouth:0,round:0}
}
export function broadcast(time,input,demo=false){
  const t=time%20
  const voice=demo?rehearsal(t):input
  // Expand the chest on the short inhale. Anchor the lower torso.
  const cycle=(time%4.65)/4.65
  const breath=pulse(cycle,.36,.02,.62)-.49
  if(!demo && input.tracking)return {...input,breath}
  let x=0,y=0,gazeX=0,gazeY=0
  for(const [start,h,v,hold] of looks){
    const dt=t-start
    const focus=pulse(dt,.105,hold,.145)
    const head=pulse(dt-.105,.39,hold-.23,.53)
    x+=h*head*.68
    y+=v*head
    gazeX+=h*focus
    gazeY+=v*focus
  }
  const blink=Math.max(...blinks.map(at=>pulse(t-at,.085,.049,.146)))
  const accent=demo?Math.max(...phrases.map(([start])=>pulse(t-start+.12,.16,.04,.47))):0
  const nod=demo?Math.max(...phrases.map(([start,line])=>pulse(t-start-line.length*.193+.12,.16,.015,.31))):0
  return {...voice,tracking:true,x,y:y+.14*nod-.082*accent+.038*breath,
    roll:-.48*x+.036*Math.sin(time*1.9),gazeX:gazeX-x*.36,gazeY,left:0,right:0,autoBlink:blink,
    smile:demo?.16+.26*accent:0,brow:.32*accent-.1*nod,breath}
}
