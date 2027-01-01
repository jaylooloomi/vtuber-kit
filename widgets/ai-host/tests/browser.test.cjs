// 用真的 Chrome 開直播頁檢查：人物畫出來前不能開始、壞檔換橘髮、字幕不碰下巴、會眨眼和對嘴。語音和 AI 都是假的。
// 用法：node browser.test.cjs [只跑哪幾項的字] 。要 playwright-core（或用 PLAYWRIGHT 指到它）和 Chrome；SHOTS=資料夾 會存截圖
const path=require('path'),assert=require('assert'),fs=require('fs'),{serve,without,WEB}=require('./page-server.cjs'),{chromium}=require(process.env.PLAYWRIGHT||'playwright-core');
const HOSTS=require('../web/characters/list.json'),SHOTS=process.env.SHOTS,VIEW={width:1280,height:720};
const CHIN={'01':657,'02':655,'03':665,'04':645,'05':668,'06':645,'07':616,'10':578};   // original.png（1024×1024）上量的下巴最低點
const LONG='欸我跟你講，剛剛那個轉彎我真的以為小青要撞牆了，結果他居然閃過去，還順便吃到一顆，這什麼操作啦，我看不懂。';   // 53 字，1280×720 會排四行
let browser;
async function open(query,opt={},auto){const s=await serve(opt),c=await browser.newContext({viewport:VIEW}),p=await c.newPage(),errors=[];p.on('console',m=>m.type()==='error'&&errors.push(m.text()));
 // 每 50 毫秒記一次：開始鈕第一次能按的時候，畫布上有沒有人
 await p.addInitScript(()=>{if(top!==window)return;const t0=performance.now(),r=window.__r={};setInterval(()=>{const g=document.getElementById('go'),w=document.getElementById('host')?.contentWindow;if(!w)return;
  const on=!!w.Anime25D&&w.Anime25D.state().layers>0;if(on)r.host??=performance.now()-t0;if(g&&!g.disabled&&!r.go){r.go=performance.now()-t0;r.hostAtGo=on}},50)});
 await p.goto(s.url+'live.html'+query);
 return {p,s,errors,shot:n=>SHOTS&&p.screenshot({path:path.join(SHOTS,n+'.png')}),ready:()=>p.waitForFunction(()=>window.__r.go,null,{timeout:90000}),
  text:i=>p.locator('#'+i).innerText(),look:()=>p.evaluate(()=>AI.look),close:async()=>{await c.close();s.close()}}}
/** 開始後看幾秒：有沒有出聲、眼睛閉過、嘴巴跟著聲音開合 */
async function lively(o){await o.p.evaluate(()=>{const f=document.getElementById('host').contentWindow,l=window.__l={shut:0,open:0,mic:0,quiet:0};new BroadcastChannel('anime25d-camera').onmessage=e=>{const m=e.data.cam?.mic||0;l.mic=Math.max(l.mic,m);if(l.mic>.3&&m<.05)l.quiet++};
  setInterval(()=>f.Anime25D.state().cam.eL<.05?l.shut++:l.open++,20)});
 await o.p.waitForFunction(()=>{const l=window.__l;return stats.spoken.length>0&&l.shut>1&&l.open>20&&l.mic>.3&&l.quiet>2},null,{timeout:30000})}
/** 1280×720 的四行字幕離下巴多遠，一般和 obs=1 都量。用固定的測試句，量完還原 */
async function caption(o,id){for(const obs of[false,true]){const m=await o.p.evaluate(([t,obs,chin])=>{document.body.classList.toggle('obs',obs);const c=document.getElementById('cap'),f=document.getElementById('host'),v=f.contentDocument.getElementById('cv').getBoundingClientRect(),b=f.getBoundingClientRect();
   document.getElementById('go').style.display='none';c.textContent=t;c.style.fontSize='clamp(14px,1.35vw,23px)';c.style.visibility='visible';
   const g=document.createRange();g.selectNodeContents(c);return {lines:new Set([...g.getClientRects()].map(r=>Math.round(r.top))).size,gap:c.getBoundingClientRect().top-(b.top+v.top+v.height*chin/1024)}},[LONG,obs,CHIN[id]]);
  await o.p.waitForTimeout(250);await o.shot(`cap-${id}${obs?'-obs':''}`);console.log(`     ${id}${obs?' obs':''} 四行字幕離下巴 ${m.gap.toFixed(0)} px`);assert.strictEqual(m.lines,4);assert(m.gap>=5,`${id} obs=${obs} 字幕離下巴只有 ${m.gap.toFixed(1)} px`)}
 await o.p.evaluate(()=>{document.body.classList.remove('obs');document.getElementById('go').style.display='';const c=document.getElementById('cap');c.style.visibility='hidden';c.style.fontSize=''})}
const T={};
for(const id of['','02','10'])T[`${id||'橘髮'}：畫出來才能開始，開始後會眨眼、對嘴，外表描述正確${id?'，四行字幕不碰下巴':''}`]=async()=>{const o=await open(id?'?host='+id:''),n=id||'hair';
 assert.strictEqual(await o.p.locator('#go').isDisabled(),true);assert(/準備中/.test(await o.text('wait')));await o.shot(n+'-1-loading');
 await o.ready();const r=await o.p.evaluate(()=>window.__r);console.log(`     ${n} 人物 ${(r.host/1000).toFixed(1)} 秒、可以開始 ${(r.go/1000).toFixed(1)} 秒`);
 assert.strictEqual(r.hostAtGo,true,'人物還沒出來就能按開始');assert(r.go>=r.host-60);assert.strictEqual(await o.p.locator('#wait').isVisible(),false);await o.shot(n+'-2-ready');
 if(CHIN[id])await caption(o,id);await o.p.waitForTimeout(500);assert.strictEqual(o.s.log.says.length,0,'沒按開始就在產生語音');await o.p.click('#go');await lively(o);await o.shot(n+'-3-talking');
 await o.p.evaluate(()=>think('chat'));const t=o.s.log.thinks.at(-1);assert(t);assert.strictEqual(t.look,id?HOSTS.find(c=>c.id===id).look:await o.p.evaluate(()=>DEFAULT_HOST.look));await o.close()};
const NOFACE=()=>without(fs.readFileSync(path.join(WEB,'characters/02/character.psd')),/^face$/);
for(const [kind,name] of[['missing','檔案不存在'],['broken','檔案壞掉'],['noface','解析得開但沒有臉']])T[`02 ${name}：提示、換回橘髮、描述也換回`]=async()=>{const o=await open('?host=02',{fault:(psd=>p=>p.endsWith('/02/character.psd')?psd:null)(kind==='noface'?NOFACE():kind)});
 await o.p.waitForFunction(()=>startGate.swapped(),null,{timeout:60000});assert.strictEqual(await o.p.locator('#go').isDisabled(),true);assert(/換一位/.test(await o.text('wait')));await o.shot(kind+'-1-swapping');
 await o.ready();const r=await o.p.evaluate(()=>window.__r);assert.strictEqual(r.hostAtGo,true);const say=await o.text('wait');assert(/代班/.test(say));assert(!/psd|HTTP|エラー|\//.test(say));await o.shot(kind+'-2-orange');
 assert(/model=host\.psd/.test(await o.p.locator('#host').getAttribute('src')));assert(/橘色短髮/.test(await o.look()));assert(o.errors.some(m=>m.includes('02/character.psd')),'主控台要有詳細原因');
 await o.p.click('#go');await lively(o);await o.shot(kind+'-3-talking');await o.close()};
T['橘髮也壞：清楚的錯誤，不能開始，還沒好之前不會自動開始']=async()=>{const o=await open('?host=02&autostart=1',{fault:p=>p.endsWith('.psd')?'missing':null});
 await o.p.waitForFunction(()=>startGate.host.state==='failed',null,{timeout:60000});await o.p.waitForTimeout(2500);assert.strictEqual(await o.p.locator('#go').isDisabled(),true);assert(/不能開始/.test(await o.text('go')));
 assert(!/psd|HTTP|エラー/.test(await o.text('wait')));assert.strictEqual(await o.p.evaluate(()=>started),false);assert.strictEqual(o.s.log.says.length,0);await o.shot('failed');await o.close()};
T['autostart=1：人物畫出來才自己開始，不接 YouTube']=async()=>{const o=await open('?obs=1&host=02&autostart=1');
 await o.p.waitForFunction(()=>{const on=(document.getElementById('host').contentWindow.Anime25D?.state().layers||0)>0;if(started&&window.__a===undefined)window.__a=on;return started},null,{timeout:90000,polling:50});
 assert.strictEqual(await o.p.evaluate(()=>window.__a),true);await lively(o);assert.strictEqual(o.s.log.youtube,0);await o.shot('autostart');await o.close()};
T['都好了之後人物、遊戲的子頁壞掉：關上開始鈕，換人、重載一次，再壞就不能開始']=async()=>{const down=new Set(),o=await open('?host=10',{fault:p=>down.has(p)?'missing':null});await o.ready();
 const wreck=(id,to)=>o.p.evaluate(([id,to])=>{document.getElementById(id).contentWindow.location.replace(to)},[id,to]),go=()=>o.p.locator('#go'),off=()=>o.p.waitForFunction(()=>document.getElementById('go').disabled,null,{timeout:10000});
 await wreck('host','/gone.html');await off();await o.p.waitForFunction(()=>startGate.swapped()&&!document.getElementById('go').disabled,null,{timeout:60000});assert(/橘色短髮/.test(await o.look()));await o.shot('lost-host');
 await wreck('game','about:blank');await off();await o.p.waitForFunction(()=>!document.getElementById('go').disabled,null,{timeout:60000});   // 自動重載一次，救回來
 // 剛壞掉就馬上按（比定時檢查更早）：也不能開始
 down.add('/snake.html');await o.p.evaluate(()=>new Promise(r=>{const f=document.getElementById('game');f.addEventListener('load',()=>{document.getElementById('go').click();r()},{once:true});f.contentWindow.location.replace('/gone.html')}));
 await o.p.waitForFunction(()=>startGate.game.state==='failed',null,{timeout:10000});assert.strictEqual(await go().isDisabled(),true);assert(/遊戲載入失敗，不能開始/.test(await o.text('go')));const say=await o.text('wait');assert(/重新整理/.test(say)&&!/html|HTTP|\//.test(say));
 assert.deepStrictEqual(await o.p.evaluate(()=>[started,stats.matches]),[false,0]);await o.shot('lost-game');await o.close()};
T['電腦很忙、頁面卡住 12 秒：不會誤判成清單讀不到而換人']=async()=>{const s=await serve(),p=await browser.newPage({viewport:VIEW});
 await p.addInitScript(()=>{if(top!==window)return;const f=window.fetch;window.fetch=(...a)=>{const r=f(...a);if(/list\.json/.test(a[0])){window.fetch=f;const t=performance.now();while(performance.now()-t<12000);}return r}});
 await p.goto(s.url+'live.html?host=10');await p.waitForFunction(()=>startGate.host.state!=='waiting',null,{timeout:60000});assert.strictEqual(await p.evaluate(()=>startGate.swapped()),false);await p.close();s.close()};
T['遊戲載不到：重載一次後清楚說明，隔一下才自己再試，還沒好之前不會開始']=async()=>{let n=0;const o=await open('?host=10&autostart=1',{fault:p=>p==='/snake.html'&&++n?'missing':null});
 await o.p.waitForFunction(()=>startGate.game.state==='failed'&&startGate.host.state==='ready',null,{timeout:60000});await o.p.waitForTimeout(1000);assert.strictEqual(n,2,'遊戲只能重載一次');assert(/遊戲載入失敗，不能開始/.test(await o.text('go')));assert(/遊戲現在打不開/.test(await o.text('wait')));
 assert.strictEqual(await o.p.evaluate(()=>started),false);assert.strictEqual(o.s.log.says.length,0);await o.shot('game-missing');await o.close()};
T['autostart 開演前失敗幾次：自己再試，好了就開演，不用重新整理']=async()=>{let n=0;const o=await open('?host=02&autostart=1',{fault:p=>/(character|host)\.psd$/.test(p)&&++n<=3?'missing':null});
 await o.p.waitForFunction(()=>live,null,{timeout:120000});assert.strictEqual(n,4);assert.deepStrictEqual(o.s.log.events.filter(e=>e!=='up'),['swap','retry','retry','start']);assert.strictEqual(await o.p.evaluate(()=>performance.getEntriesByType('navigation')[0].type),'navigate');await o.shot('retry-ok');await o.close()};
T['開始後人物、遊戲壞掉或停住：停說話、換橘髮、重載，好了接著演；救太多次就是安全畫面']=async()=>{const o=await open('?host=02&autostart=1'),js=f=>o.p.evaluate(f),on=()=>o.p.waitForFunction(()=>live,null,{timeout:60000}),off=n=>o.p.waitForFunction(n=>!live&&tries.host+tries.game===n,n,{timeout:60000,polling:20});await on();
 await o.p.waitForFunction(()=>cur?.src,null,{timeout:30000});await js(()=>document.getElementById('host').contentWindow.location.replace('/gone.html'));await off(1);assert.strictEqual(await js(()=>cur),null,'還在說話');assert.strictEqual(await o.p.locator('#cap').isVisible(),false);await on();
 assert.deepStrictEqual(await js(()=>[actor.model,stats.matches]),['host.psd',1]);await lively(o);
 await js(()=>{document.getElementById('game').contentWindow.requestAnimationFrame=()=>0});await off(2);await on();assert.strictEqual(await js(()=>stats.matches),2);await lively(o);
 for(const n of[3,4]){await js(()=>document.getElementById('game').contentWindow.location.replace('about:blank'));await off(n);await on()}
 await js(()=>document.getElementById('game').contentWindow.location.replace('about:blank'));await o.p.waitForSelector('#safe',{timeout:20000});await o.shot('safe');assert.deepStrictEqual(o.s.log.events,['start','swap','up','reload','up','reload','up','reload','up','safe']);await o.close()};
for(const id of['01','03','04','05','06','07'])T[`${id}：四行字幕不碰下巴`]=async()=>{const o=await open('?host='+id);await o.ready();await caption(o,id);await o.close()};
// 一次開兩項，不把電腦塞滿
(async()=>{browser=await chromium.launch({channel:'chrome',headless:true,args:['--use-angle=d3d11','--autoplay-policy=no-user-gesture-required']});let bad=0;
 const todo=Object.entries(T).filter(([n])=>{const w=process.argv.slice(2);return !w.length||w.some(w=>n.includes(w))});
 if(!todo.length){console.log('沒有符合的測試');bad=1}
 await Promise.all(Array.from({length:+process.env.JOBS||2},async()=>{while(todo.length){const[n,f]=todo.shift();try{await f();console.log('ok  ',n)}catch(e){bad++;console.log('FAIL',n,'-',e.message.split('\n').slice(0,3).join(' '))}}}));
 await browser.close();process.exit(bad?1:0)})().catch(e=>{console.error(e.message);process.exit(1)});
