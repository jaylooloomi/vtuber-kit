// 開始前的門檻、開始後的看守、換人、外表描述跟著走。假時鐘、假畫面，不用瀏覽器：node host-ready.test.js
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert');
const WEB=path.join(__dirname,'..','web'),read=f=>fs.readFileSync(path.join(WEB,f),'utf8');
const Gate=require(path.join(WEB,'start-gate.js')),{ForegroundClock,Loader,StartGate,probeRig,probeGame,LIMIT,WAITS,LAST}=Gate,list=JSON.parse(read('characters/list.json'));
const H=vm.runInNewContext(read('hosts.js')+';({DEFAULT_HOST,findHost})'),HAIR=H.DEFAULT_HOST,C02=H.findHost(list,'02');
const tick=async(n=1)=>{while(n--)await new Promise(r=>setImmediate(r))},OK={ready:true},BAD={error:'壞了'};
/** live.html 的主程式整段拿來跑：DOM、聲音、遊戲是假的，人物和遊戲的狀態由 p.rig、p.game 決定 */
async function page({query='',host=C02,resume=async a=>{a.state='running'}}={}){
 const code=read('live.html').match(/<script>([^<]|<(?!\/script>))*<\/script>/g).at(-1).replace(/^<script>|<\/script>$/g,'');
 const p={el:{},clock:0,visible:true,rig:()=>null,game:()=>null,shown:[],fresh:[],setups:0,begun:0,posts:[],urls:[],events:[],errors:[],timers:[],loops:[],frames:[],painting:true,on:{},resume};
 const node=id=>({id,style:{},classList:{add(){},contains:()=>false},disabled:id==='go',textContent:'',hidden:false,contentWindow:{},addEventListener(){},setAttribute(){},removeAttribute(){},replaceChildren(){},append(){},focus(){},remove(){p.el[id]=null},cloneNode:()=>node(id),replaceWith(n){p.fresh.push(id);p.el[id]=n}});
 const api=()=>p.api??={game:{bot:{constructor:class{update(){}reset(){}},update(){}},onEvent(){},update(){},status:'playing',remaining:60,players:[]},world:{render(){}},cameraRig:{mode:'tactical'},ui:{store:{},applyPlayerMode(){},h:{onStart(){if(p.beginFails)throw Error('開不了');p.begun++}}}};
 p.newGame=()=>p.api=null;
 const ctx={URLSearchParams,console:{error:m=>p.errors.push(String(m))},performance:{now:()=>p.clock*1000},location:{search:query},BroadcastChannel:class{postMessage(){}},Commentator:class{static warm(){return[]}take(){return null}idle(){}event(){}},
  document:{getElementById:i=>i in p.el?p.el[i]:p.el[i]=node(i),querySelectorAll:()=>[],body:{classList:{add(){}}},get visibilityState(){return p.visible?'visible':'hidden'},addEventListener:(t,f)=>p.on[t]=f},
  ...Gate,FrameRate:require('../web/frame-rate.js'),probeRig:()=>p.rig(p.shown.at(-1)),probeGame:()=>{const r=p.game();return r&&r.ready?{...r,api:api()}:r},DEFAULT_HOST:HAIR,showHost:c=>p.shown.push(c.model),hostPick:Promise.resolve(host),
  setInterval:(f,ms)=>{p.loops.push({f,ms});return p.loops.length-1},clearInterval:i=>p.loops[i]=null,setTimeout:(f,ms)=>p.timers.push({f,ms}),
  requestAnimationFrame:f=>p.frames.push(f),addEventListener:(t,f)=>p.on[t]=f,
  AudioContext:class{constructor(){this.state='suspended'}resume(){return p.resume(this)}createAnalyser(){return{connect(){}}}},Float32Array,
  fetch:async(u,o)=>{p.urls.push(u);if(p.down)throw Error('連不上');if(o?.method){p.posts.push(u);if(u==='event')p.events.push(...JSON.parse(o.body).list)}return{ok:true,json:async()=>u==='event'?{ok:true}:/^youtube/.test(u)&&p.yt?p.yt(o?.method&&JSON.parse(o.body)):[]}}};ctx.window=ctx;
 vm.createContext(ctx);vm.runInContext(code+'\nthis.peek=()=>({started,look:AI.look})',ctx);p.gate=ctx.startGate;p.peek=ctx.peek;p.js=s=>vm.runInContext(s,ctx);await tick(2);
 p.poll=async()=>{for(const l of p.loops)if(l&&l.ms===100)l.f();await tick(6)};
 p.run=async(sec,step=.1)=>{for(let t=0;t<sec-1e-9;t+=step){p.clock+=step;if(p.visible&&p.painting)p.frames.splice(0).forEach(f=>f());await p.poll()}};
 p.see=v=>{p.visible=v;p.on.visibilitychange()};p.press=async()=>{p.el.go&&p.el.go.onclick();await tick(6)};
 p.good=async()=>{p.rig=p.game=()=>OK;await p.run(.2)};
 return p}
/** 已經開始、正在回一則留言的頁面。畫面會動：beat 一直加；p.stuck 裡有名字的那個停住 */
async function onAir(host=C02){const p=await page({host});let n=0;p.stuck={};p.stopped=0;const beat=k=>()=>p.stuck[k]?{ready:true,beat:7}:{ready:true,beat:++n};p.rig=beat('rig');p.game=beat('game');
 await p.run(.3);await p.press();assert.strictEqual(p.begun,1);p.fix=()=>{p.rig=beat('rig');p.game=beat('game');p.stuck={}};p.talk=()=>{p.freshAtStop=null;p.js(`cur={p:5,src:{stop(){hit()}},q:{kind:'reply',c:{name:'阿明'},text:'回阿明',until:0}}`)};
 p.js('this.setHit=f=>this.hit=f')(()=>{p.stopped++;p.freshAtStop=p.fresh.length});p.talk();p.what=()=>p.events.map(e=>e.what).join();return p}
const go=p=>p.el.go,T={
 async '開始後人物壞掉、變空白、畫面停住、不見：先停說話，換橘髮，好了接著演'(){for(const how of['壞掉','空白','停住','不見']){const p=await onAir();
  const old={壞掉:()=>BAD,空白:()=>({gone:'空白'}),停住:()=>({ready:true,beat:7}),不見:()=>null}[how];p.rig=m=>m==='host.psd'?null:old();await p.run(14);
  assert.deepStrictEqual(p.shown,['host.psd'],how);assert.strictEqual(p.stopped,1,how+'：要停說話');assert.strictEqual(p.freshAtStop,0,how+'：要先停說話再換人');assert.strictEqual(p.js('live'),false);assert.strictEqual(p.el.cap.style.visibility,'hidden');
  assert(/換一位/.test(p.el.wait.textContent)&&!p.el.wait.hidden);assert.strictEqual(p.peek().look,HAIR.look);
  p.clock+=60;p.fix();await p.run(.3);assert.strictEqual(p.js('live'),true,how+'：要接著演');assert.strictEqual(p.begun,1,'遊戲沒壞，不用重來');
  assert.strictEqual(p.js('JSON.stringify(AI.replies.map(r=>[r.text,r.until>now()+10]))'),'[["回阿明",true]]','講到一半的回覆要留著');assert.strictEqual(p.what(),'start,swap,up');assert(p.events[1].why);
  assert(/代班/.test(p.el.wait.textContent)&&!p.el.wait.hidden);p.timers.splice(0).forEach(t=>t.ms===8000&&t.f());await p.run(1);assert.strictEqual(p.el.wait.hidden,true,'代班的說明要收掉')}},
 async '開始後遊戲壞掉、變空白、畫面停住、顯示卡斷線：先停說話，重載，開新的一局'(){for(const bad of[()=>BAD,()=>({gone:'空白'}),()=>({ready:true,beat:7}),()=>null]){const p=await onAir();p.game=()=>p.fresh.length?null:bad();await p.run(14);
  assert.deepStrictEqual(p.fresh,['game'],''+bad);assert.strictEqual(p.stopped,1);assert.strictEqual(p.freshAtStop,0);assert.strictEqual(p.js('live'),false);assert(/遊戲重新載入中/.test(p.el.wait.textContent)&&!p.el.wait.hidden);assert.strictEqual(p.shown.length,0,'主持人沒壞，不用換');
  p.newGame();p.fix();await p.run(.3);assert.strictEqual(p.js('live'),true);assert.strictEqual(p.begun,2);assert.strictEqual(p.el.wait.hidden,true);assert.strictEqual(p.what(),'start,reload,up')}},
 async '開始後各救三次，再壞就是安全畫面：不露技術訊息、留紀錄、不再重載、不再問留言'(){for(const k of['rig','game']){const p=await onAir(),n=()=>k==='rig'?p.shown.length:p.fresh.length;
  for(let i=1;i<=3;i++){p[k]=()=>BAD;await p.poll();assert.strictEqual(n(),i,k+' 第 '+i+' 次');assert.strictEqual(p.el.safe?.hidden??true,true);p.newGame();p.fix();await p.run(.3);assert.strictEqual(p.js('live'),true)}
  p.talk();p[k]=()=>({error:'エラー: x.psd（HTTP 404）'});await p.run(.3);const c=n();assert.strictEqual(p.el.safe.hidden,false);assert.strictEqual(p.stopped,2,'安全畫面前也要停說話');assert.strictEqual(p.el.wait.hidden,true);assert.strictEqual(p.js('live'),false);
  assert.strictEqual(p.events.at(-1).what,'safe');assert(/404/.test(p.events.at(-1).why));p.fix();await p.run(300,1);assert.strictEqual(n(),c,'已經放棄就不要再載');assert.strictEqual(p.js('live'),false);
  p.timers=[];await p.js('poll()');assert.strictEqual(p.timers.length,0,'還在問留言，伺服器會以為有人用')}
  const text=read('live.html').match(/<div id="safe"[^>]*hidden>([^<]+)</)[1];assert(!/[A-Za-z\/]|HTTP|錯誤|失敗/.test(text),text)},
 async '講到一半的回覆沒對到是誰的留言也要留著，閒聊不留'(){for(const[kind,n]of[['reply',1],['chat',0]]){const p=await onAir();p.js(`cur={p:5,src:{stop(){}},q:{kind:'${kind}',c:null,text:'一起回大家',until:0}}`);p.rig=()=>BAD;await p.poll();assert.strictEqual(p.js('AI.replies.length'),n,kind)}},
 async '主持人和遊戲的次數分開算'(){const p=await onAir();for(let i=0;i<3;i++){p.rig=p.game=()=>BAD;await p.poll();p.newGame();p.fix();await p.run(.3)}assert.strictEqual(p.js('live'),true);assert.strictEqual(p.fresh.filter(x=>x==='game').length,3)},
 async '橘髮開始後壞掉：重載橘髮，不說換人'(){const p=await onAir(HAIR);p.rig=()=>BAD;await p.poll();assert.deepStrictEqual(p.shown,['host.psd']);assert(!/換一位|代班/.test(p.el.wait.textContent));p.fix();await p.run(.3);assert.strictEqual(p.js('live'),true)},
 async '分頁在背景、整頁沒在畫、電腦睡著：子頁不動也不算壞'(){for(const how of['背景','沒在畫','睡著']){const p=await onAir();p.stuck={rig:1,game:1};
  if(how==='背景')p.see(false);if(how==='沒在畫')p.painting=false;if(how==='睡著')for(let i=0;i<20;i++){p.clock+=3600;await p.run(.1)}else await p.run(1800,1);
  p.see(true);p.painting=true;p.stuck={};await p.run(5);assert.deepStrictEqual([p.shown.length,p.fresh.length,p.js('live')],[0,0,true],how)}},
 async '很慢的電腦：幾秒才畫一格也不算停住；真的停住要在十幾秒內發現'(){const p=await onAir();await p.run(600,5);assert.deepStrictEqual([p.shown.length,p.fresh.length],[0,0]);
  p.stuck.game=1;await p.run(11);assert.strictEqual(p.fresh.length,0,'太早');await p.run(3);assert.deepStrictEqual(p.fresh,['game'],'太晚')},
 async '開始後暫時沒畫面，十秒內回來：不換人、不停說話、不在觀眾面前寫字'(){const p=await onAir();p.timers.splice(0).forEach(t=>t.ms===8000&&t.f());for(const k of['rig','game']){p[k]=()=>null;await p.run(10);assert.strictEqual(p.el.wait.hidden,true,k);p.fix();await p.run(.3)}assert.deepStrictEqual([p.shown.length,p.fresh.length,p.stopped,p.js('live')],[0,0,0,true])},
 async '下一局開不起來：重載遊戲再開'(){const p=await onAir();p.js('cur=null;C.q=null;again=now()-1');p.js('Object.assign(G.game,{bot0:null})');p.beginFails=true;p.loops.find(l=>l&&l.ms===40).f();assert.deepStrictEqual(p.fresh,['game']);p.beginFails=false;p.newGame();await p.run(.3);assert.strictEqual(p.begun,2);assert.strictEqual(p.js('live'),true)},
 async '紀錄送不出去先留著，伺服器回來再送，不重複'(){const p=await onAir();p.down=true;p.rig=()=>BAD;await p.poll();p.fix();await p.run(.3);assert.strictEqual(p.what(),'start');p.clock+=30;p.down=false;for(let i=0;i<3;i++){p.loops.find(l=>l&&l.ms===3000).f();await tick(6)}assert.strictEqual(p.what(),'start,swap,up')},
 async '每秒量一次畫幾張，跟著問留言回報；開始前、背景、換人重載時都不算'(){const p=await onAir(),last=()=>p.urls.filter(u=>/^comments/.test(u)).at(-1),fresh={host:0,game:0},all={host:0,game:0};
  const sec=async(n,game)=>{for(let i=0;i<n;i++){p.clock++;all.game+=game;fresh.game+=Math.min(30,game);fresh.host+=game/2;for(const k of['host','game'])p.el[k].contentWindow={__seen:{beat:all[k],shown:fresh[k]}};for(const l of p.loops)if(l&&l.ms===1000)l.f()}await p.js('poll()')};
  await p.js('poll()');assert(/^comments\?after=\d+&page=\w+$/.test(last()),last());await sec(40,60);assert(/&host=30&game=30&slow=none$/.test(last()),last());
  p.see(false);await sec(300,1);p.see(true);assert(/slow=none$/.test(last())&&!/host=\d/.test(last()),last());p.js('live=false');await sec(300,1);p.js('live=true');await sec(5,60);assert(/game=30&slow=none$/.test(last()),last());
  await sec(40,12);assert(/&host=6&game=12&slow=host game$/.test(last()),last());await sec(70,60);assert(/slow=none$/.test(last()),last());assert(!p.errors.length,p.errors[0])},
 async '關頁面時子頁先被拆掉：不算壞掉，不留紀錄'(){const p=await onAir();p.on.pagehide();p.rig=p.game=()=>({gone:'空白'});await p.run(2);assert.deepStrictEqual([p.shown.length,p.fresh.length,p.what()],[0,0,'start']);p.on.pageshow();await p.run(.2);assert.strictEqual(p.shown.length,1)},
 async '從頁面接上的 YouTube，伺服器重開後自動再接；按了中斷就不接'(){const p=await onAir(),asked=[];let video='';p.yt=d=>{if(d){asked.push(d.url);video=d.url?'v':''}return video?{on:true,text:'',got:0,video}:{on:false,text:'',got:0}};
  const turn=async()=>{p.loops.find(l=>l&&l.ms===3000).f();await tick(6)};await turn();assert.deepStrictEqual(asked,[],'沒接過就不能自己去接');p.js("yt({url:'某場直播'})");await tick(6);await turn();assert.strictEqual(asked.length,1);
  video='';await turn();await turn();assert.deepStrictEqual(asked,['某場直播','某場直播']);p.js("yt({url:''})");await tick(6);await turn();assert.strictEqual(asked.length,3)},
 async '數畫了幾格：遊戲那一格出錯不算，人物停了也不再加'(){let q=[];let t=0;const w={location:{href:'http://x/s'},performance:{now:()=>t},requestAnimationFrame:f=>q.push(f),document:{readyState:'complete',querySelector:()=>({})},__APEX__:{world:{renderer:{getContext:()=>({isContextLost:()=>false})}}}},f={contentWindow:w};
  const beat=()=>probeGame(f).beat,frame=()=>q.splice(0).forEach(g=>{try{g(0)}catch{}});let broken=false;const loop=()=>{w.requestAnimationFrame(loop);if(broken)throw Error('壞了')};beat();loop();frame();frame();assert.strictEqual(beat(),2);broken=true;frame();frame();assert.strictEqual(beat(),2,'出錯的那一格被算成有在動')},
 async '連畫好幾格又停住：只算看得出來的新畫面'(){for(const[name,gaps,want]of[['順的 60 格',[16.7],[28,31]],['順的 30 格',[33.3],[29,31]],['實測：連畫八格再停 0.13 秒',[17,17,17,17,17,17,17,133],[15,20]]]){
  let q=[],t=0;const w={location:{href:'http://x/s'},performance:{now:()=>t},requestAnimationFrame:f=>q.push(f),document:{readyState:'complete',querySelector:()=>({})},__APEX__:{world:{renderer:{getContext:()=>({isContextLost:()=>false})}}}},f={contentWindow:w};probeGame(f);const loop=()=>w.requestAnimationFrame(loop);loop();
  for(let i=0;t<10000;i++){t+=gaps[i%gaps.length];q.splice(0).forEach(g=>g(t))}const n=w.__seen.shown/10;assert(n>=want[0]&&n<=want[1],name+'：數到每秒 '+n)}},
 async '遊戲先好、人物還沒畫出來：不能開始，硬按也沒用'(){const p=await page();p.game=()=>OK;await p.run(20);
  assert.strictEqual(go(p).disabled,true);assert.strictEqual(go(p).textContent,'主持人載入中…');assert(/準備中/.test(p.el.wait.textContent));assert.strictEqual(p.el.wait.hidden,false);await p.press();assert.strictEqual(p.begun,0);
  p.rig=()=>OK;await p.run(1);assert.strictEqual(go(p).disabled,false);assert.strictEqual(p.el.wait.hidden,true);assert.strictEqual(p.begun,0,'沒按就自己開始了');await p.press();assert.strictEqual(p.begun,1);assert.strictEqual(go(p),null)},
 async '人物先好、遊戲還沒好：也不能開始'(){const p=await page();p.rig=()=>OK;await p.run(1);assert.strictEqual(go(p).disabled,true);assert.strictEqual(go(p).textContent,'遊戲載入中…');p.game=()=>OK;await p.run(.2);assert.strictEqual(go(p).disabled,false)},
 async '都好了之後人物壞掉或變空白：關上開始鈕、換回橘髮'(){for(const r of[BAD,{gone:'空白'}]){const p=await page();await p.good();assert.strictEqual(go(p).disabled,false);
  p.rig=m=>m==='host.psd'?null:r;await p.run(.2);assert.strictEqual(go(p).disabled,true);assert.deepStrictEqual(p.shown,['host.psd']);assert.deepStrictEqual(p.fresh,['host']);assert(/換一位/.test(p.el.wait.textContent));assert.strictEqual(p.peek().look,HAIR.look);
  p.rig=()=>OK;await p.run(.2);assert.strictEqual(go(p).disabled,false)}},
 async '都好了之後遊戲壞掉：關上開始鈕，重載一次，再壞就說明'(){for(const r of[BAD,{gone:'空白'}]){const p=await page();await p.good();p.game=()=>r;await p.run(.1);assert.strictEqual(go(p).disabled,true);assert.deepStrictEqual(p.fresh,['game']);
  p.game=()=>BAD;await p.run(5);assert.deepStrictEqual(p.fresh,['game'],'只能重載一次');assert.strictEqual(go(p).disabled,true);assert.strictEqual(go(p).textContent,'遊戲載入失敗，不能開始');assert(/重新整理/.test(p.el.wait.textContent));assert.strictEqual(p.el.wait.hidden,false)}},
 async '按下的那一刻才壞：不會開始'(){for(const k of['rig','game']){let asked=0;const p=await page({resume:async a=>{asked++;a.state='running'}});await p.good();p[k]=()=>BAD;await p.press();assert.strictEqual(p.begun,0,k);assert.strictEqual(asked,0,'已經壞了還去開聲音');assert.strictEqual(p.peek().started,false);assert.strictEqual(go(p).disabled,true)}},
 async '等聲音的時候壞掉：不會開始，手動和自動都一樣'(){for(const query of['','?autostart=1'])for(const k of['rig','game']){let open;const p=await page({query,resume:a=>new Promise(r=>open=()=>{a.state='running';r()})});
  await p.good();if(!query)await p.press();assert(open,'還沒走到等聲音');p[k]=()=>BAD;open();await tick(6);assert.strictEqual(p.begun,0,query+k);assert.strictEqual(p.peek().started,false);assert.strictEqual(go(p).disabled,true)}},
 async '開局時出錯：不算開始，重載遊戲一次，再錯就停'(){const p=await page({query:'?autostart=1'});p.beginFails=true;await p.good();await p.run(5);assert.strictEqual(p.peek().started,false);assert.deepStrictEqual(p.fresh,['game']);assert.strictEqual(go(p).textContent,'遊戲載入失敗，不能開始')},
 async 'autostart=1 要等兩邊都好才開始，只開一次，不碰 YouTube'(){const p=await page({query:'?autostart=1'});p.game=()=>OK;await p.run(20);assert.strictEqual(p.begun,0);p.rig=()=>OK;await p.run(5);assert.strictEqual(p.begun,1);assert(!p.posts.some(u=>/youtube/.test(u)))},
 async 'autostart 預設關閉，寫別的值也不算'(){for(const query of['','?autostart=0','?autostart','?autostart=true']){const p=await page({query});await p.good();await p.run(5);assert.strictEqual(p.begun,0,query)}},
 async 'autostart 被擋住聲音：不開始，留按鈕讓人按；聲音放行了就自己開始'(){for(const how of['press','later']){let audio;const p=await page({query:'?autostart=1',resume:async a=>{audio=a}});await p.good();await p.run(1);
  assert.strictEqual(p.begun,0);assert.strictEqual(go(p).disabled,false);assert.strictEqual(go(p).textContent,'瀏覽器擋住聲音，按一下開始');
  if(how==='press'){p.resume=async a=>{a.state='running'};await p.press()}else{audio.state='running';await p.run(.2)}assert.strictEqual(p.begun,1,how)}},
 async '聲音打不開（丟例外）：還能再按'(){const p=await page({resume:async()=>{throw Error('no')}});await p.good();await p.press();assert.strictEqual(p.begun,0);assert.strictEqual(go(p).disabled,false);p.resume=async a=>{a.state='running'};await p.press();assert.strictEqual(p.begun,1)},
 async '角色檔壞掉：換回橘髮，描述也換，提示不露技術訊息'(){const p=await page();p.game=()=>OK;await p.poll();assert.strictEqual(p.peek().look,C02.look);
  p.rig=m=>m==='host.psd'?null:{error:'エラー: ../characters/02/character.psd（HTTP 404）'};await p.run(.2);assert.deepStrictEqual(p.shown,['host.psd']);assert.strictEqual(go(p).disabled,true);assert.strictEqual(p.peek().look,HAIR.look);
  p.rig=()=>OK;await p.run(1);assert.strictEqual(go(p).disabled,false);assert.strictEqual(p.el.wait.hidden,false);assert(/代班/.test(p.el.wait.textContent));assert(!/psd|HTTP|エラー|\//.test(p.el.wait.textContent));assert(p.errors.some(m=>/404/.test(m)),'詳細原因要留在主控台');
  await p.press();p.timers.forEach(t=>t.ms===8000&&t.f());assert.strictEqual(p.el.wait.hidden,true,'開始一陣子後提示要收掉')},
 async '時限照實際時間：更新很慢時也是 45 秒，不會拖長'(){for(const step of[.1,1,5]){const p=await page();p.game=()=>OK;p.rig=m=>m==='host.psd'?OK:null;await p.run(44,step>1?4:step);assert.strictEqual(p.shown.length,0,`每 ${step} 秒檢查一次，太早放棄`);await p.run(step>1?4:2,step>1?4:step);assert.deepStrictEqual(p.shown,['host.psd'],`每 ${step} 秒檢查一次，太晚放棄`)}},
 async '背景分頁不計時，切回來的那一次也不會把背景時間算進去'(){const p=await page();p.game=()=>OK;await p.run(40);p.see(false);await p.run(60,1);p.clock+=300;p.see(true);await p.poll();assert.strictEqual(p.shown.length,0,'背景時間被算進去了');
  await p.run(4);assert.strictEqual(p.shown.length,0);await p.run(2);assert.deepStrictEqual(p.shown,['host.psd'],'前景加起來 45 秒要換人');
  let t=0,v=true;const c=new ForegroundClock(()=>t,()=>v);t=10;v=false;assert.strictEqual(c.read(),10,'切走前的時間要算');t=500;v=true;assert.strictEqual(c.read(),10);t=503;assert.strictEqual(c.read(),13)},
 async '超過時限的那一次檢查剛好好了：算好，不換人'(){const p=await page();p.game=()=>OK;await p.run(40);p.rig=()=>OK;p.clock+=20;await p.poll();assert.strictEqual(p.shown.length,0);assert.strictEqual(go(p).disabled,false)},
 async '遊戲一直載不完：時限到重載一次，手動模式再不行就說明，不會自己再試'(){for(const query of['','?autostart=0']){const p=await page({query});p.rig=()=>OK;await p.run(LIMIT-1,1);assert.strictEqual(p.fresh.length,0);await p.run(2,1);assert.deepStrictEqual(p.fresh,['game']);assert.strictEqual(go(p).textContent,'遊戲載入中…');
  await p.run(300,1);assert.deepStrictEqual(p.fresh,['game']);assert.strictEqual(go(p).textContent,'遊戲載入失敗，不能開始');assert(/遊戲現在打不開/.test(p.el.wait.textContent));assert.strictEqual(p.begun,0);
  const q=await page({query});q.rig=()=>OK;await q.run(46,1);q.game=()=>OK;await q.run(.2);assert.strictEqual(go(q).disabled,false,'重載後好了要能開始');
  p.game=()=>OK;await p.run(60,1);assert.strictEqual(go(p).disabled,true,'手動模式照舊，要人重新整理')}},
 async '橘髮也失敗：手動模式清楚說不能開始，不會自己再試'(){for(const query of['','?autostart=0']){const p=await page({query});p.game=()=>OK;p.rig=()=>BAD;await p.run(1);assert.strictEqual(go(p).disabled,true);assert.strictEqual(go(p).textContent,'主持人載入失敗，不能開始');assert(/沒辦法上場.*重新整理/.test(p.el.wait.textContent));
  await p.press();await p.run(600,1);assert.strictEqual(p.begun,0);assert.strictEqual(p.shown.length,1,'橘髮只重試一次')}
  const p=await page({host:HAIR});p.rig=()=>BAD;await p.run(.2);assert.strictEqual(p.shown.length,0,'本來就是橘髮，不用再換')},
 async 'autostart 開演前一直失敗：隔一下自己再試，次數用完就停，寫進紀錄，告訴伺服器'(){for(const k of['rig','game'])for(const bad of[()=>BAD,()=>null]){const p=await page({query:'?autostart=1'}),n=()=>k==='rig'?p.shown.length:p.fresh.length,ask=async()=>{p.urls=[];p.loops.find(l=>l&&l.ms===3000).f();await tick(6);return p.urls.find(u=>/^youtube/.test(u))};
  p.rig=p.game=()=>OK;p[k]=bad;const t0=p.clock;let last=0;const at=[];while(p.clock-t0<900){await p.run(1,1);if(n()>last){last=n();at.push(p.clock-t0)}if(p.gate.stuck&&!p.end)p.end=p.clock-t0;if(p.clock-t0===5)assert.strictEqual(await ask(),'youtube?at=try')}
  assert.strictEqual(at.length,1+WAITS.length,'原本換一次，再加上有上限的幾次');for(let i=1;i<at.length;i++)assert(at[i]-at[i-1]>=WAITS[i-1],'太急 '+at);
  assert(p.end&&p.end<600,'要比看守程式的 10 分鐘早放棄：'+p.end);assert.strictEqual(p.begun,0);assert.strictEqual(await ask(),'youtube?at=stuck');assert(/重新整理/.test(p.el.wait.textContent));
  const e=p.events.map(e=>e.what);assert.deepStrictEqual(e,[k==='rig'?'swap':'reload','retry','retry','retry','stuck']);assert(new RegExp(k==='rig'?'^主持人：再試 3 次都不行':'^遊戲：再試 3 次都不行').test(p.events.at(-1).why),p.events.at(-1).why)}},
 async 'autostart 開演前失敗幾次後好了：自己開演，之後不再報還沒開始'(){for(const k of['rig','game']){const p=await page({query:'?autostart=1'}),n=()=>k==='rig'?p.shown.length:p.fresh.length;p.rig=p.game=()=>OK;p[k]=()=>n()>=3?OK:BAD;await p.run(10,1);
  assert(/不能開始/.test(go(p).textContent)&&/自己再試/.test(p.el.wait.textContent)&&!/重新整理/.test(p.el.wait.textContent),p.el.wait.textContent);await p.run(80,1);assert.strictEqual(p.begun,1,k);assert.strictEqual(n(),3);assert.strictEqual(p.js('live'),true);
  p.urls=[];p.loops.find(l=>l&&l.ms===3000).f();await tick(6);assert(p.urls.includes('youtube'),''+p.urls)}},
 async 'autostart 太慢而失敗，人物或遊戲晚一點自己畫出來：直接用，不重載'(){for(const k of['rig','game'])for(const wait of[1,WAITS[0]-3]){const p=await page({query:'?autostart=1'}),n=()=>k==='rig'?p.shown.length:p.fresh.length;p.rig=p.game=()=>OK;p[k]=()=>null;
  while(!/不能開始/.test(go(p).textContent))await p.run(1,1);assert(p.clock>=2*LIMIT);await p.run(wait,1);assert.strictEqual(n(),1);p[k]=()=>OK;await p.run(1);assert.strictEqual(p.begun,1,k);assert.strictEqual(n(),1,'畫好的被丟掉重載了');assert(p.events.some(e=>e.what==='late'))}},
 async 'autostart 次數用完後才畫出來：還是能用'(){const p=await page({query:'?autostart=1'});p.game=()=>OK;await p.run(500,1);assert.strictEqual(p.gate.stuck,true);p.rig=()=>OK;await p.run(1);assert.strictEqual(p.begun,1);assert.strictEqual(p.gate.stuck,false)},
 async '暫時沒畫面：先關上開始鈕，回來就好，不換人'(){const p=await page();await p.good();p.rig=()=>null;await p.run(10);assert.strictEqual(go(p).disabled,true);assert.strictEqual(p.shown.length,0);p.rig=()=>OK;await p.run(.2);assert.strictEqual(go(p).disabled,false)},
 async '清單讀不到而改用橘髮，也要提示'(){const p=await page({host:{...HAIR,missed:true}});await p.good();assert.strictEqual(p.el.wait.hidden,false);assert(/代班/.test(p.el.wait.textContent))},
 async '角色清單等得夠久，但不會等一輩子'(){let ms;await vm.runInNewContext(read('hosts.js')+';pickHost("02")',{console:{error(){}},AbortSignal:{timeout:n=>{ms=n}},fetch:async()=>({ok:true,json:async()=>list})});assert(ms>=30000&&ms<=LIMIT*1000,'清單時限 '+ms)},
 async '看畫布和圖層：沒畫、是空的、缺臉、子頁不見，都不算就緒'(){
  let layers=0,alpha=0,note='',time=0,bad=[],q=[];const cv={ownerDocument:{createElement:()=>({getContext:()=>({drawImage(){},getImageData:()=>({data:new Uint8ClampedArray(4096).fill(alpha)})})})}};
  const w={location:{href:'http://x/rig'},performance:{now:()=>time},Anime25D:{state:()=>({layers})},requestAnimationFrame:f=>q.push(f),document:{readyState:'complete',querySelectorAll:()=>bad,getElementById:i=>i==='cv'?cv:{get textContent(){return note}}}},f={contentWindow:w};
  const frames=n=>{while(n--){time+=20;q.splice(0).forEach(g=>g(0))}},loop=()=>w.requestAnimationFrame(loop);
  assert.strictEqual(probeRig(f),null);loop();layers=20;assert.strictEqual(probeRig(f),null,'還沒畫就說好了');frames(2);assert.strictEqual(probeRig(f),null,'畫布是空的');alpha=255;frames(2);assert(probeRig(f).ready);
  alpha=0;for(let i=0;i<4;i++){frames(20);probeRig(f)}assert.strictEqual(probeRig(f),null,'後來變空白要發現');alpha=255;frames(4);assert(probeRig(f).ready);
  bad=[{textContent:'顔（face）'}];assert(/face/.test(probeRig(f).error),'缺臉要認得出來');bad=[];
  layers=0;note='エラー: 壊れています';assert.strictEqual(probeRig(f).error,note);delete w.Anime25D;assert(probeRig(f).error);
  w.location.href='about:blank';for(const pr of[probeRig,probeGame])assert(pr(f).gone);const shut={get contentWindow(){return{get location(){throw Error('cross-origin')}}}};for(const pr of[probeRig,probeGame])assert(pr(shut).error)},
 async '遊戲子頁：沒啟動、顯示卡斷線都不算就緒'(){let hud=null,lost=false;const w={location:{href:'http://x/s'},document:{readyState:'loading',querySelector:()=>hud}},f={contentWindow:w};assert.strictEqual(probeGame(f),null);w.document.readyState='complete';assert(probeGame(f).error);
  w.__APEX__={world:{renderer:{getContext:()=>({isContextLost:()=>lost})}}};hud={};assert.strictEqual(probeGame(f).api,w.__APEX__);lost=true;assert.strictEqual(probeGame(f),null)},
 async '每一位都有自己的外表描述，沒有的留空，不能用橘髮的'(){const looks=[HAIR.look,...list.map(c=>H.findHost(list,c.id).look)];
  for(const l of looks)assert(l.length>=20&&l.length<=200,'描述要 20 到 200 字：'+l);assert.strictEqual(new Set(looks).size,looks.length,'有人的描述重複');
  const none=H.findHost([{id:'77',psd:'character.psd'}],'77');assert.strictEqual(none.look,'');const p=await page({host:none});await p.good();assert.strictEqual(p.peek().look,'')},
 async '問 AI 時會帶上目前的外表描述'(){const m=read('live.html').match(/^async function think[\s\S]*?finally\{AI\.busy=false\}\}/m);assert(m);const sent=[];
  const ctx={AI:{look:'測試外表',recent:[]},C:{},now:()=>0,state:()=>'',post:async(u,d)=>{sent.push(d);return{}}};vm.createContext(ctx);await vm.runInContext(m[0]+';think("chat")',ctx);assert.strictEqual(sent[0].look,'測試外表')},
};
(async()=>{let bad=0;for(const[n,f]of Object.entries(T)){try{await f();console.log('ok  ',n)}catch(e){bad++;console.log('FAIL',n,'-',(e.stack||'').split('\n').slice(0,5).join(' '))}}process.exit(bad?1:0)})();
