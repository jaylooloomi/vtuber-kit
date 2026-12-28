// Each reaction lasts three seconds. Tracks use normalized distances and
// return [horizontal, vertical, roll, zoom, eye closure, jaw opening].
const {sin, cos, PI, abs, exp, max, min} = Math
const tau = 2 * PI
const clamp = n => max(0, min(1, n))
const tracks = [
  ['揮擺招呼','👋','star', ({s,c})=>[s(3),-.4*abs(s(3)),.6*s(3),.4,0,.6*abs(c(3))]],
  ['鞠躬致謝','🙏','heart', ({b})=>[0,b,.14*b,-b,b,.1]],
  ['點頭同意','👍','spark', ({p})=>[0,p(3),0,.45*p(3),.6*p(3),.25]],
  ['搖頭拒絕','🙅','cross', ({s})=>[s(5),0,-.65*s(5),-.2,.4,.24]],
  ['歪頭疑惑','❓','question', ({b})=>[.55*b,-.2,b,.45*b,0,.38*b]],
  ['恍然大悟','💡','ray', ({hit})=>[0,-hit(.33),-.38*hit(.33),hit(.35),hit(.2),hit(.4)]],
  ['開懷大笑','🤣','note', ({p,s})=>[.3*s(2),-p(7),.4*s(2),.65,.95,.4+.6*p(7)]],
  ['掩笑偷樂','🤭','heart', ({s,p})=>[-.5,.5*p(9),-.8+.15*s(9),-.3,.7,.35*p(9)]],
  ['害羞躲開','☺️','flower', ({b,s})=>[-b,.85*b,-.6*b+.1*s(6),-.85*b,.65*b,0]],
  ['送你飛吻','😘','heart', ({hit})=>[.35,-.2,.45,hit(.46)-hit(.23),hit(.44),.45*hit(.5)]],
  ['心動怦怦','💓','heart', ({p,s})=>[.25*s(2),-.45*p(6),.38*s(2),p(6),0,.3]],
  ['放空發呆','😶','bubble', ({s})=>[.22*s(1),.2*s(2),.23,-.62,.3,.19]],
  ['驚嚇後退','😱','ray', ({hit,s})=>[.32*s(11),-hit(.2),-.5*hit(.2),-1,0,.8]],
  ['氣到發抖','💢','cross', ({s,p})=>[.4*s(16),-.3*p(8),.18*s(16),.9,0,.7*p(4)]],
  ['委屈落淚','😭','drop', ({s,p})=>[.2*s(6),.55+.4*p(5),-.4,-.4,.85,.25+.45*p(5)]],
  ['慌張張望','😰','drop', ({s,p})=>[s(4),-.4*p(6),.75*s(2),-.55,0,p(6)]],
  ['冒冷汗','😓','drop', ({b,s})=>[.85*b+.1*s(10),.6*b,.65*b,-b,.3,.12]],
  ['打個哈欠','🥱','bubble', ({b})=>[0,-b,-.45*b,.6*b,b,b*b]],
  ['打瞌睡','💤','sleep', ({p})=>[0,p(3),p(3)*.9,-.45,1.1*p(3),.2]],
  ['突然驚醒','⏰','ray', ({hit,b})=>[0,hit(.22)-hit(.45),.65*hit(.22),b-hit(.22),hit(.23),hit(.5)]],
  ['左右律動','🎵','note', ({s,c})=>[s(2),.65*c(4),-.7*s(2),.4*c(4),0,.55*abs(s(4))]],
  ['搖滾甩頭','🎸','bolt', ({s,c})=>[.45*s(5),c(5),s(5),.6*c(5),.65,.8]],
  ['華爾滋','🎶','flower', ({s,c})=>[s(1),c(1),s(2),.65*c(1),.45,.27]],
  ['節拍重擊','🥁','ray', ({p})=>[0,p(6)**3,0,p(6)**3,.5*p(6),.75*p(6)]],
  ['高音延長','🎤','note', ({b,s})=>[-.4*b,-.9*b+.1*s(12),-.78*b,b,.9*b,.88*b]],
  ['輕聲耳語','🤫','bubble', ({s,p})=>[.95,.25,.8+.1*s(3),1,0,.35*p(9)]],
  ['快速解說','💬','spark', ({s,p})=>[.6*s(2),.28*s(7),.26*s(3),.45,0,p(11)]],
  ['認真傾聽','👂','question', ({p})=>[-.85,.3*p(2),-.95,.78,.15*p(2),0]],
  ['思考中','💭','bubble', ({s,c})=>[.45*s(1),-.75,.68*c(1),-.3,.48,.08]],
  ['否認三連','❌','cross', ({s,p})=>[s(3),.55*p(3),-s(3),.65,.88,p(3)]],
  ['勝利歡呼','🏆','confetti', ({p,s})=>[.45*s(3),-p(3),.6*s(3),p(3),.8*p(3),1]],
  ['彩帶派對','🎉','confetti', ({s,c})=>[s(4),-.65*abs(c(4)),.75*c(4),.65,.3,.75]],
  ['掌聲鼓勵','👏','star', ({s,p})=>[.25*s(6),-.4*p(8),.5,.8*p(8),0,.5*p(4)]],
  ['集氣加油','🔥','bolt', ({b,s})=>[.3*b*s(12),b-.9*s(1)*.2,0,b,.7*b,.8*b]],
  ['幸運降臨','🍀','flower', ({s,c})=>[-s(2),-.75*c(2),.5*c(2),.25,.3,.4]],
  ['許願祈禱','🌠','star', ({b,s})=>[0,.7*b,.12*s(2),-.5*b,1,.18*abs(s(4))]],
  ['倒數三二一','🚀','ray', ({p,r})=>[0,-r*p(3),0,r*p(3),0,p(3)]],
  ['爆衝靠近','⚡','bolt', ({hit,s})=>[.15*s(8),-.6*hit(.4),-.3,1-2*hit(.2),0,.78]],
  ['左側探頭','👀','question', ({s})=>[-1,.45*s(2),.95,-.5,0,.2]],
  ['右側探頭','👀','question', ({s})=>[1,.45*s(2),-.95,-.5,0,.2]],
  ['冰凍哆嗦','❄️','snow', ({s,c})=>[.52*s(19),.18*c(13),-.26,-.78,.65,.4*abs(s(16))]],
  ['微風輕拂','🍃','leaf', ({s,c})=>[.65*s(1),.36*c(1),.6*s(1),-.2,.88,.12]],
  ['水中漂浮','🫧','bubble', ({s,c})=>[-.75*c(1),s(2),.42*c(2),.45*s(1),0,.4]],
  ['暈頭轉向','💫','star', ({s,c})=>[c(3),s(3),-c(3),-.45,.7,.32]],
  ['打噴嚏','🤧','drop', ({hit})=>[0,hit(.5)-hit(.29),-.6*hit(.5),hit(.5)-hit(.29),hit(.5),hit(.32)]],
  ['連續打嗝','😳','bubble', ({hit})=>[0,-hit(.25)-hit(.62),.45*hit(.62),.45,.35,hit(.25)+hit(.62)]],
  ['俏皮眨眼','😉','spark', ()=>[.45,-.3,-.85,.6,0,.28]],
  ['滿天星光','✨','spark', ({s,b})=>[s(1),-b,.45*s(1),b,.6*b,.48]],
  ['晚安入夢','🌙','sleep', ({r})=>[-.75*r,.9*r,-r,-r,1.65*r,.16]],
  ['下播道別','👋','confetti', ({s,r})=>[s(3)*(1-r),r,.7*s(3)*(1-r),-r,r,.55*(1-r)]]
]
export const motions = tracks.map(([name]) => name)

export function pose(index,t) {
  const r = clamp(t/3)
  const a = tau*r
  const s = n => sin(a*n)
  const c = n => cos(a*n)
  const p = n => (1-c(n))/2
  const hit = center => exp(-(((r-center)*12)**2))
  const [,fx,,track] = tracks[index]
  const [x,y,tilt,scale,blink,mouth] = track({s,c,p,hit,r,b:p(1),u:3*r})
  const w = sin(PI/2*min(1,r*6,(1-r)*6))**2
  return {x:24*x*w,y:24*y*w,tilt:.22*tilt*w,scale:1+(scale<0?.14:.059)*scale*w,
    wink:index===46&&abs(t-1.24)<.37?clamp(1.25*exp(-(((t-1.24)/.138)**2))):0,blink:clamp(blink)*w,mouth:clamp(mouth)*w,fx}
}

// Canvas paths keep accents visible even in OBS installations without emoji fonts.
const paths = {
  heart:'M0 9 C-22 -5 -6 -14 0 -6 C6 -14 22 -5 0 9Z',
  star:'M0 -11L3 -4L11 -3L5 2L7 10L0 6L-7 10L-5 2L-11 -3L-3 -4Z',
  spark:'M0 -12Q1 -1 9 0Q1 1 0 12Q-1 1 -9 0Q-1 -1 0 -12Z',
  note:'M-4 -6L7 -10V3A4 3 0 1 1 5 0V-5L-2 -2V7A4 3 0 1 1 -4 4Z',
  drop:'M0 -11Q-13 7 0 9Q13 7 0 -11Z',
  leaf:'M-8 8Q-10 -9 9 -8Q8 10 -8 8Z',
  ray:'M-1 9L-3 -9H3L1 9Z',
  cross:'M-8 -5L-5 -8L0 -3L5 -8L8 -5L3 0L8 5L5 8L0 3L-5 8L-8 5L-3 0Z',
  bolt:'M0 -11L-8 2H-1L-4 12L9 -2H2L7 -11Z',
  sleep:'M-7 -8H7V-5L-2 5H7V8H-7V5L2 -5H-7Z',
  question:'M-7 -5C-7 -15 12 -13 6 -3L2 1V3H-2V0L2 -5C4 -9 -3 -10 -3 -5ZM-2 5H2V9H-2Z',
  confetti:'M-3 -7H3V7H-3Z'
}
const colors = {heart:'#ff659b',drop:'#60ceff',leaf:'#81e2ab',cross:'#ff615a',snow:'#99eaff',sleep:'#ada2ff',flower:'#ff9fcb',bolt:'#ffbc24',bubble:'#82e6ff'}
const cache = {}
export function effects(ctx,index,t) {
  if(t<=0 || t>=3) return
  const type = tracks[index][2]
  const falling = ['confetti','snow','leaf','drop'].includes(type)
  const count = type==='confetti'?36:type==='ray'?16:10
  for(let i=0;i<count;i++) {
    const q = (t*.55+i*.381966)%1
    const angle = tau*i/count
    const side = i%2?1:-1
    const x = type==='ray'?320+sin(angle)*(225+55*q):
      320+side*(199+64*abs(sin(i*23))+18*sin(t*4+i))
    const y = type==='ray'?315+cos(angle)*(245+45*q):
      45+(falling?q:1-q)*(falling?660:450)
    ctx.save()
    ctx.translate(x,y)
    ctx.rotate(type==='ray'?-angle:falling && type!=='drop'?angle+t*3:.25*sin(angle+t*4))
    const size = (.9+.75*abs(cos(i*3.7)))*sin(PI*q)**.5
    ctx.scale(size,size)
    ctx.globalAlpha *= min(1,t*4,(3-t)*4)*sin(PI*q)**.5
    ctx.fillStyle = ctx.strokeStyle = colors[type] || ['#ffce52','#ff88b2','#9af5f4','#b897ff'][i%4]
    ctx.shadowBlur = 5
    ctx.shadowColor = '#40286055'
    if(type==='bubble') {
      ctx.lineWidth=1.7
      ctx.beginPath();ctx.arc(0,0,8,0,tau);ctx.stroke()
      ctx.beginPath();ctx.arc(-3,-3,1.7,0,tau);ctx.fill()
    } else if(type==='flower' || type==='snow') {
      for(let j=0;j<6;j++) {
        ctx.rotate(PI/3)
        if(type==='flower') {
          ctx.beginPath();ctx.ellipse(0,5,3,5,0,0,tau);ctx.fill()
        } else {
          ctx.fillRect(-1,0,2,10);ctx.fillRect(-3,6,6,1.5)
        }
      }
      ctx.fillStyle='#fff7be'
      ctx.beginPath();ctx.arc(0,0,3,0,tau);ctx.fill()
    } else {
      ctx.fill(cache[type] ??= new Path2D(paths[type]))
    }
    ctx.restore()
  }
}
