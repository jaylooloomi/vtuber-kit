// 每秒畫幾張：什麼算慢、什麼不算、什麼時候算恢復。假時鐘，不開瀏覽器
const assert=require('assert'),FrameRate=require('../web/frame-rate.js');
/** run(秒, 瀏覽器每秒畫幾格, 遊戲和人物各有幾張新畫面)：平均地畫的話，遊戲最多 30，人物每兩格一次 */
function page(){const p={t:0,game:0,host:0,all:0,seen:[]},f=p.f=new FrameRate(()=>p.t);
 p.run=(sec,all,game=Math.min(30,all),host=Math.min(30,all/2))=>{const v=(x,i)=>typeof x==='function'?x(i):x;for(let i=0;i<sec;i++){p.t+=1;p.all+=all;p.game+=v(game,i);p.host+=v(host,i);f.read({game:p.game,host:p.host,all:p.all});if(f.slow!==p.seen.at(-1))p.seen.push(f.slow)}return f.slow};return p}
const T={
 '正常：不報；前 30 秒還不知道'(){const p=page();assert.strictEqual(p.run(25,60),null);assert(!/slow/.test(p.f.report()));p.run(3600,60);assert.deepStrictEqual(p.seen,[null,false]);assert.strictEqual(p.f.report(),'&host=30&game=30&slow=none')},
 '錄影裡的情況：瀏覽器每秒叫了 30 次，但新畫面只有 7～20 張，30 多秒內報一次，講得出是誰；停了以後報一次恢復'(){const p=page();p.run(300,60);const t=p.t;let at;const few=i=>7+i%14;for(let i=0;i<60&&!p.f.slow;i++){p.run(1,30,few(i),few(i));at=p.t-t}assert(at>=24&&at<=36,'過了 '+at+' 秒才報');assert(/slow=host game$/.test(p.f.report()),p.f.report());
  p.run(4*3600,30,few,few);assert.deepStrictEqual(p.seen,[null,false,true]);const e=p.t;for(let i=0;i<120&&p.f.slow;i++)p.run(1,60);assert(p.t-e>=45&&p.t-e<=62,'恢復要 '+(p.t-e)+' 秒');assert.deepStrictEqual(p.seen,[null,false,true,false])},
 '只有人物慢：說是人物'(){const p=page();p.run(60,60);p.run(40,40,28,20);assert.strictEqual(p.f.slow,true);assert(/host=20&game=28&slow=host$/.test(p.f.report()),p.f.report())},
 '只有遊戲慢：說是遊戲'(){const p=page();p.run(60,60);p.run(40,60,15,30);assert(/slow=game$/.test(p.f.report()),p.f.report())},
 '換局、載入、小卡：不報'(){const p=page();for(let i=0;i<60;i++){p.run(97,60);p.run(6,3)}for(let i=0;i<600;i++){p.run(4,60);p.run(2,5)}p.run(60,60);p.run(20,5);p.run(60,60);assert.deepStrictEqual(p.seen,[null,false])},
 '剛好在門檻上下：22 以上不報'(){const p=page();p.run(60,60);p.run(600,45,24,22.5);assert.strictEqual(p.f.slow,false)},
 '旁邊的程式停一下又繼續：不會一下恢復一下變慢'(){const p=page();p.run(60,60);for(let i=0;i<50;i++){p.run(60,10);p.run(25,60)}assert.deepStrictEqual(p.seen,[null,false,true])},
 '在背景、重新載入：不算，之前的判斷留著'(){const p=page();p.run(60,60);p.f.cut();p.t+=600;p.run(60,60);assert.deepStrictEqual(p.seen,[null,false]);
  p.run(40,10);assert.strictEqual(p.f.slow,true);p.f.cut();assert.strictEqual(p.f.report(),'&slow=host game','切走時沒有最新數字');p.t+=600;p.run(5,60);assert.strictEqual(p.f.slow,true);
  p.game=p.host=p.all=0;p.run(1,60);p.f.read({host:undefined,game:undefined,all:undefined});p.run(1,60);assert(p.f.list.every(r=>r.host>=0&&r.game>=0&&isFinite(r.game)))},
 '電腦睡著 8 小時：不算'(){const p=page();p.run(60,60);p.t+=8*3600;p.run(60,60);assert.deepStrictEqual(p.seen,[null,false])},
 'OBS 來源每秒 30 格：人物 15 是正常；更低才報'(){const p=page();p.run(600,30);assert.deepStrictEqual(p.seen,[null,false]);p.run(40,15);assert.strictEqual(p.f.slow,true);assert(/slow=host game$/.test(p.f.report()),p.f.report())},
 '一開始就慢：也會報'(){const p=page();p.run(31,12);assert.strictEqual(p.f.slow,true)},
 '紀錄不會越存越多'(){const p=page();p.run(5000,60);assert(p.f.list.length<=61)},
};
let bad=0;for(const[n,f]of Object.entries(T)){try{f();console.log('ok  ',n)}catch(e){bad++;console.log('FAIL',n,'-',e.message.split('\n')[0])}}process.exit(bad?1:0);
