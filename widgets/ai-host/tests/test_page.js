// 直接拿 live.html 裡的留言程式來跑（假時鐘、假伺服器），不用瀏覽器
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert');
const html=fs.readFileSync(path.join(__dirname,'..','web','live.html'),'utf8');
const pick=re=>{const m=html.match(re);assert(m,'live.html 找不到 '+re);return m[0]};
const code=[pick(/^const AI=.*$/m),pick(/^\/\/ AI 在背景想[\s\S]*?(?=^async function yt)/m),
 'function tick(t){'+pick(/^ if\(!AI\.busy&&AI\.pending\.length.*think\('reply'.*$/m)+'}','this.AI=AI;this.tick=tick;this.poll=poll;'].join('\n');
function page(){const p={clock:0,calls:[],inbox:[],server:()=>({busy:true})};
 const ctx={now:()=>p.clock,C:{leader:null,put(){}},state:()=>'',clip:async()=>{},setTimeout(){},
  post:async(u,d)=>{p.calls.push({t:p.clock,names:d.comments.map(c=>c.name)});return p.server(d)},
  fetch:async()=>({json:async()=>p.inbox.splice(0)})};
 vm.createContext(ctx);vm.runInContext(code,ctx);p.AI=ctx.AI;
 p.send=async(...l)=>{p.inbox.push(...l);await ctx.poll()};
 p.run=async sec=>{for(let i=0;i<sec;i++){p.clock++;await ctx.poll();ctx.tick(p.clock);await new Promise(r=>setImmediate(r))}};
 return p}
let id=0;const c=(name,paid='')=>({id:++id,name,text:'嗨 '+name,nth:1,paid});
const ok=d=>({say:'回'+d.comments[0].name,mood:'joy',to:d.comments[0].name});
const T={
 async '腦不能用時留言不會掉，恢復後會回'(){const p=page();await p.send(c('阿明'));await p.run(60);assert.strictEqual(p.AI.replies.length,0);
  p.server=ok;await p.run(10);assert.strictEqual(p.AI.replies.map(r=>r.text).join(),'回阿明');assert.strictEqual(p.AI.replies[0].c.name,'阿明')},
 async '重試要隔幾秒'(){const p=page();await p.send(c('阿明'));await p.run(60);assert(p.calls.length>=8&&p.calls.length<=20,'60 秒呼叫了 '+p.calls.length+' 次')},
 async '連線丟例外也不掉'(){const p=page();p.server=()=>{throw Error('net')};await p.send(c('阿明'));await p.run(30);p.server=ok;await p.run(10);assert.strictEqual(p.AI.replies.length,1)},
 async '超過約三分鐘才放棄'(){const p=page();await p.send(c('阿明'));await p.run(150);p.server=ok;await p.run(10);assert.strictEqual(p.AI.replies.length,1);
  const q=page();await q.send(c('阿明'));await q.run(200);q.server=ok;await q.run(10);assert.strictEqual(q.AI.replies.length,0);assert.strictEqual(q.AI.pending.length,0)},
 async 'AI 拒答三次才丟'(){const p=page();p.server=()=>({rejected:true});await p.send(c('阿明'));await p.run(60);assert.strictEqual(p.calls.length,3);assert.strictEqual(p.AI.pending.length,0)},
 async '贊助留言維持優先'(){const p=page();await p.send(c('甲'));await p.run(2);await p.send(c('金主','贊助 NT$75'));await p.run(20);p.server=ok;await p.run(10);
  assert.strictEqual(p.AI.replies[0].text,'回金主')},
 async '故障期間湧入的留言保留'(){const p=page();for(let i=0;i<30;i++)await p.send(c('u'+i));await p.run(20);assert.strictEqual(p.AI.pending.length+(p.AI.busy?1:0),30)},
};
(async()=>{let bad=0;for(const[n,f]of Object.entries(T)){try{await f();console.log('ok  ',n)}catch(e){bad++;console.log('FAIL',n,'-',e.message.split('\n')[0])}}process.exit(bad?1:0)})();
