// 開始前的門檻、換人、外表描述跟著走。假時鐘、假畫面，不用瀏覽器：node host-ready.test.js
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert');
const WEB=path.join(__dirname,'..','web'),read=f=>fs.readFileSync(path.join(WEB,f),'utf8');
const Gate=require(path.join(WEB,'start-gate.js')),{ForegroundClock,Loader,StartGate,probeRig,probeGame,LIMIT}=Gate,list=JSON.parse(read('characters/list.json'));
const H=vm.runInNewContext(read('hosts.js')+';({DEFAULT_HOST,findHost})'),HAIR=H.DEFAULT_HOST,C02=H.findHost(list,'02');
const tick=async(n=1)=>{while(n--)await new Promise(r=>setImmediate(r))},OK={ready:true},BAD={error:'壞了'};
/** live.html 的主程式整段拿來跑：DOM、聲音、遊戲是假的，人物和遊戲的狀態由 p.rig、p.game 決定 */
async function page({query='',host=C02,resume=async a=>{a.state='running'}}={}){
 const code=read('live.html').match(/<script>([^<]|<(?!\/script>))*<\/script>/g).at(-1).replace(/^<script>|<\/script>$/g,'');
 const p={el:{},clock:0,visible:true,rig:()=>null,game:()=>null,shown:[],fresh:[],setups:0,begun:0,posts:[],errors:[],timers:[],loops:[],on:{},resume};
 const node=id=>({id,style:{},classList:{add(){},contains:()=>false},disabled:id==='go',textContent:'',hidden:false,contentWindow:{},addEventListener(){},setAttribute(){},removeAttribute(){},replaceChildren(){},append(){},focus(){},remove(){p.el[id]=null},cloneNode:()=>node(id),replaceWith(n){p.fresh.push(id);p.el[id]=n}});
 const api=()=>p.api??={game:{bot:{constructor:class{update(){}reset(){}},update(){}},onEvent(){},update(){},status:'playing',remaining:60,players:[]},world:{render(){}},cameraRig:{mode:'tactical'},ui:{store:{},applyPlayerMode(){},h:{onStart(){if(p.beginFails)throw Error('開不了');p.begun++}}}};
 const ctx={URLSearchParams,console:{error:m=>p.errors.push(String(m))},performance:{now:()=>p.clock*1000},location:{search:query},BroadcastChannel:class{postMessage(){}},Commentator:class{static warm(){return[]}take(){return null}idle(){}event(){}},
  document:{getElementById:i=>i in p.el?p.el[i]:p.el[i]=node(i),querySelectorAll:()=>[],body:{classList:{add(){}}},get visibilityState(){return p.visible?'visible':'hidden'},addEventListener:(t,f)=>p.on[t]=f},
  ...Gate,probeRig:()=>p.rig(p.shown.at(-1)),probeGame:()=>{const r=p.game();return r&&r.ready?{ready:true,api:api()}:r},DEFAULT_HOST:HAIR,showHost:c=>p.shown.push(c.model),hostPick:Promise.resolve(host),
  setInterval:(f,ms)=>{p.loops.push({f,ms});return p.loops.length-1},clearInterval:i=>p.loops[i]=null,setTimeout:(f,ms)=>p.timers.push({f,ms}),
  AudioContext:class{constructor(){this.state='suspended'}resume(){return p.resume(this)}createAnalyser(){return{connect(){}}}},Float32Array,
  fetch:async(u,o)=>{if(o)p.posts.push(u);return{ok:true,json:async()=>[]}}};ctx.window=ctx;
 vm.createContext(ctx);vm.runInContext(code+'\nthis.peek=()=>({started,look:AI.look})',ctx);p.gate=ctx.startGate;p.peek=ctx.peek;await tick(2);
 p.poll=async()=>{for(const l of p.loops)if(l&&l.ms===100)l.f();await tick(6)};
 p.run=async(sec,step=.1)=>{for(let t=0;t<sec-1e-9;t+=step){p.clock+=step;await p.poll()}};
 p.see=v=>{p.visible=v;p.on.visibilitychange()};p.press=async()=>{p.el.go&&p.el.go.onclick();await tick(6)};
 p.good=async()=>{p.rig=p.game=()=>OK;await p.run(.2)};
 return p}
const go=p=>p.el.go,T={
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
 async '遊戲一直載不完：時限到重載一次，再不行就說明，autostart 也不會動'(){for(const query of['','?autostart=1']){const p=await page({query});p.rig=()=>OK;await p.run(LIMIT-1,1);assert.strictEqual(p.fresh.length,0);await p.run(2,1);assert.deepStrictEqual(p.fresh,['game']);assert.strictEqual(go(p).textContent,'遊戲載入中…');
  await p.run(300,1);assert.deepStrictEqual(p.fresh,['game']);assert.strictEqual(go(p).textContent,'遊戲載入失敗，不能開始');assert(/遊戲現在打不開/.test(p.el.wait.textContent));assert.strictEqual(p.begun,0);
  const q=await page({query});q.rig=()=>OK;await q.run(46,1);q.game=()=>OK;await q.run(.2);assert.strictEqual(q.begun,query?1:0,'重載後好了要能開始')}},
 async '橘髮也失敗：清楚說不能開始，自動開始也不會動'(){for(const query of['','?autostart=1']){const p=await page({query});p.game=()=>OK;p.rig=()=>BAD;await p.run(1);assert.strictEqual(go(p).disabled,true);assert.strictEqual(go(p).textContent,'主持人載入失敗，不能開始');assert(/沒辦法上場/.test(p.el.wait.textContent));
  await p.press();await p.run(60,1);assert.strictEqual(p.begun,0);assert.strictEqual(p.shown.length,1,'橘髮只重試一次')}
  const p=await page({host:HAIR});p.rig=()=>BAD;await p.run(.2);assert.strictEqual(p.shown.length,0,'本來就是橘髮，不用再換')},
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
