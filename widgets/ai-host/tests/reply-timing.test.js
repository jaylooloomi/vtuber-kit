// 觀眾留言一定要有回應，不管一局剩幾秒時送來。拿 live.html 裡真的主迴圈和說話程式來跑（假時鐘、假遊戲、假 AI），不用瀏覽器
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert');
const WEB=path.join(__dirname,'..','web'),html=fs.readFileSync(path.join(WEB,'live.html'),'utf8'),Commentator=require('../web/commentary.js');
const pick=re=>{const m=html.match(re);assert(m,'live.html 找不到 '+re);return m[0]};
const code=[pick(/^const AI=.*$/m),pick(/^async function speak[\s\S]*?(?=^function bubble)/m),pick(/^function cut\(\).*$/m),pick(/^\/\/ AI 在背景想[\s\S]*?(?=^async function yt)/m),
 'function loop(){const t=now();'+pick(/if\(live\)\{const g=G\.game;[\s\S]*?(?=^ \/\/ 表情與動作)/m)+'}','function ended(t){'+pick(/if\(t==='matchEnd'\)\{.*?300\)\}/)+'}','this.AI=AI;this.ended=ended;this.loop=loop;this.poll=poll;'].join('\n');
/** 一局 90 秒、結束後 13 秒開下一局。busy：每幾秒撞一次牆（內建台詞一直有話講）；think：AI 想幾秒 */
function show({left,busy=2,think=3.3,say=d=>({say:'回答'+d.n,mood:'joy',to:''}),sec=4.5,seed=7}){
 let r=seed;const rand=()=>(r=(r*16807)%2147483647)/2147483647,p={clock:100,spoken:[],cutShort:[],notes:[],asked:0,inbox:[],timers:[],playing:[]};
 const game={status:'playing',remaining:left,players:[{id:0,score:10,alive:true,cells:[1]},{id:1,score:60,alive:true,cells:[1]}]},C=new Commentator(rand);
 const len=t=>/^回答/.test(t)?sec:Math.max(1.4,t.length*.19);   // 語音大約多長
 const wait=s=>new Promise(ok=>p.timers.push([p.clock+s,ok]));
 const box={now:()=>p.clock,C,G:{game},live:true,gate:{dead:false},limit:()=>undefined,stats:{spoken:[],latency:[],fail:0},W:{__vol(){}},an:{},gap:3,last:0,cur:null,again:0,mood:'',moodAt:0,Commentator,console,
  $:()=>({style:{}}),bubble(){},note:(w,y)=>p.notes.push([w,y]),state:()=>game.status==='playing'?`剩${Math.ceil(game.remaining)}秒`:'這局打完了',setTimeout(f,ms){if(ms===300)p.timers.push([p.clock+.3,f])},draws:()=>'',
  clip:async t=>({text:t,duration:len(t)}),
  ctx:{createBufferSource(){const s={connect(){},start(){p.playing.push({s,end:p.clock+s.buffer.duration});p.spoken.push({t:p.clock,text:s.buffer.text,left:game.remaining,status:game.status})},stop(){p.cutShort.push(s.buffer.text);p.playing=p.playing.filter(x=>x.s!==s)}};return s}},
  post:async(u,d)=>{if(u!=='think')return{};if(!d.comments){await wait(1.5);return{}}p.asked++;p.state=d.state;await wait(think);return say({...d,n:p.asked})},
  fetch:async()=>({json:async()=>p.inbox.splice(0)}),
  begin(){game.status='playing';game.remaining=90;box.again=0;C.event('start',{},game,p.clock)}};
 vm.createContext(box);vm.runInContext(code,box);box.AI.recent=[];
 const settle=async()=>{for(let i=0;i<4;i++)await new Promise(r=>setImmediate(r))};
 p.AI=box.AI;p.send=async(...l)=>{p.inbox.push(...l.map((text,i)=>({id:Math.round(p.clock*1000)+i,name:'觀眾'+i,text,nth:1,paid:'',at:0,mid:''})));await box.poll()};
 p.run=async s=>{let hit=0;for(const end=p.clock+s;p.clock<end-1e-6;){p.clock+=.1;const was=game.remaining;
   if(game.status==='playing'){game.remaining-=.1;
    if(busy&&p.clock>=hit){hit=p.clock+busy;C.last={};C.event('crash',{playerId:0,cause:'wall'},game,p.clock)}
    if(was>10&&game.remaining<=10)C.event('tenSeconds',{},game,p.clock);
    if(game.remaining<=0){game.status='over';C.event('matchEnd',{winner:1},game,p.clock);box.ended('matchEnd')}}
   for(const x of p.playing.filter(x=>p.clock>=x.end)){p.playing.splice(p.playing.indexOf(x),1);x.s.onended&&x.s.onended()}
   const due=p.timers.filter(x=>x[0]<=p.clock);p.timers=p.timers.filter(x=>x[0]>p.clock);due.forEach(x=>x[1]());await settle();box.loop();await settle();if(Math.round(p.clock*10)%7===0)await box.poll()}};
 p.answers=()=>p.spoken.filter(x=>/^回答/.test(x.text));return p}
const T={
 async '錄影裡的情況：剩 27 秒留言、前面台詞講不停，也要講到回覆'(){const p=show({left:27});await p.send('問題');const t=p.clock;await p.run(65);
  assert.strictEqual(p.answers().length,1,`AI 想好了 ${p.asked} 次，一次都沒講出來`);assert(p.answers()[0].t-t<40,'太久才回')},
 async '不管剩幾秒送來，都剛好回一次，而且不會講到一半被最後十秒蓋掉'(){const bad=[];for(const busy of[0,1.5,2,3.1])for(const sec of[2,4.5,8])for(let left=6;left<=40;left+=1.7){const p=show({left,busy,sec,seed:Math.round(left*100)+1});await p.send('問題');await p.run(65);
   const n=p.answers().length;if(n!==1||p.cutShort.some(x=>/^回答/.test(x)))bad.push(`剩 ${left.toFixed(1)} 秒、每 ${busy} 秒撞一次、回覆長 ${sec} 秒：講了 ${n} 次${p.cutShort.some(x=>/^回答/.test(x))?'、被切斷':''}`)}
  assert.strictEqual(bad.length,0,`${bad.length} 種沒有好好回，例如 ${bad.slice(0,3).join('；')}`)},
 async '最後十秒還是不講回覆'(){for(const left of[9,12,16,20]){const p=show({left});await p.send('問題');await p.run(65);for(const a of p.answers())assert(a.status!=='playing'||a.left>10,`剩 ${a.left.toFixed(1)} 秒還在講回覆`)}},
 async '過期的答案不講，用最新的戰況再問一次'(){const p=show({left:31,busy:0,think:3});p.AI.replies.push({kind:'reply',p:5,mood:'joy',text:'剩一分鐘啦',at:100,until:100,ai:true,sec:3,l:[{name:'甲',text:'問題',got:100}]});await p.run(30);
  assert(!p.spoken.some(x=>x.text==='剩一分鐘啦'));assert.strictEqual(p.answers().length,1);assert.strictEqual(p.notes.length,0)},
 async '比賽結束後不講結束前的戰況，馬上用結果再問一次'(){for(const left of[3,7,13,16,19,24]){const p=show({left,say:d=>({say:'回答：'+d.state,mood:'joy',to:''})});await p.send('問題');await p.run(65);const a=p.answers();
  assert.strictEqual(a.length,1,`剩 ${left} 秒：講了 ${a.length} 次`);assert(a[0].status==='playing'||!/剩/.test(a[0].text),`剩 ${left} 秒送出，結束後還講「${a[0].text}」`)}},
 async '重問時告訴 AI 上次沒講出來；它還是以為答過了而回空的，就再問，不當成不想回'(){let n=0;const p=show({left:14,say:d=>d.comments[0].again?++n<2?{say:''}:{say:'回答第二次',mood:'joy',to:''}:{say:'回答第一次',mood:'joy',to:''}});await p.send('問題');await p.run(65);
  assert.deepStrictEqual(p.answers().map(x=>x.text),['回答第二次']);assert.strictEqual(p.notes.length,0)},
 async 'AI 決定不回：不念內容，但要讓觀眾知道有看到；紀錄寫原因'(){const p=show({left:60,say:()=>({say:'',mood:'calm',to:''})});await p.send('問題');await p.run(40);
  assert.strictEqual(p.asked,1);assert.strictEqual(p.spoken.filter(x=>/留言/.test(x.text)).length,1);assert.deepStrictEqual(p.notes.map(n=>n[0]),['skip']);assert(/^1 則：AI 看過後決定不回$/.test(p.notes[0][1]),p.notes[0][1])},
 async '台詞三次都不合格：也要有回應和原因'(){const p=show({left:80,say:()=>({rejected:true})});await p.send('問題');await p.run(50);
  assert.strictEqual(p.asked,3);assert(p.spoken.some(x=>/留言|等等回你/.test(x.text)));assert.deepStrictEqual(p.notes.map(n=>n[0]),['skip']);assert(/不合格/.test(p.notes[0][1]))},
 async 'AI 一直沒回應，超過三分鐘才放棄：有說看到了，紀錄寫原因'(){const p=show({left:80,say:()=>({busy:true})});await p.send('問題');await p.run(200);
  assert(p.spoken.some(x=>/留言|等等回你/.test(x.text)));assert.deepStrictEqual(p.notes.map(n=>n[0]),['skip']);assert(/超過三分鐘.*AI/.test(p.notes[0][1]),p.notes[0][1])},
 async '一次好幾則只挑一則回：其他幾則要寫進紀錄，不說內容和名字'(){const p=show({left:80,busy:0});await p.send('秘密一','秘密二','秘密三','秘密四');await p.run(30);
  assert.strictEqual(p.answers().length,1);assert.deepStrictEqual(p.notes.map(n=>n[0]),['skip']);assert(/^3 則：/.test(p.notes[0][1]));assert(!/秘密|觀眾\d/.test(JSON.stringify(p.notes)))},
 async '一直有留言不回時，紀錄一分鐘最多一行，有看到也不會一直說'(){const p=show({left:80,say:()=>({say:''})});for(let i=0;i<60;i++){await p.send('問題');await p.run(5)}
  assert(p.notes.length>=4&&p.notes.length<=6,'300 秒寫了 '+p.notes.length+' 行');assert.strictEqual(p.notes.reduce((n,x)=>n+parseInt(x[1]),0)>=48,true);assert(p.spoken.filter(x=>/留言/.test(x.text)).length<=12)},
};
(async()=>{let bad=0;for(const[n,f]of Object.entries(T)){try{await f();console.log('ok  ',n)}catch(e){bad++;console.log('FAIL',n,'-',e.message.split('\n')[0])}}process.exit(bad?1:0)})();
