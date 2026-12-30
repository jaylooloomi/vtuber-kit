// 主持人就緒才准開始、載不到換橘髮、外表描述跟著走。假時鐘、假畫面，不用瀏覽器：node host-ready.test.js
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert');
const WEB=path.join(__dirname,'..','web'),read=f=>fs.readFileSync(path.join(WEB,f),'utf8').replace(/\r\n/g,'\n');
const {HostLoader,probeRig}=require(path.join(WEB,'host-loader.js')),html=read('live.html'),list=JSON.parse(read('characters/list.json'));
const H=vm.runInNewContext(read('hosts.js')+';({DEFAULT_HOST,findHost})'),HAIR=H.DEFAULT_HOST,C02=H.findHost(list,'02');
const tick=()=>new Promise(r=>setImmediate(r));
// 拿 live.html 裡真的門檻程式來跑：按鈕、提示、開始都是假的 DOM
function page({query='',host=C02,sound='running'}={}){
 const code=html.slice(html.indexOf('// 主持人畫出來、遊戲也載好'),html.indexOf('function setup(){')),click=html.match(/^\$\('go'\)\.onclick=.*$/m);
 assert(code.includes('async function start('),'live.html 找不到開始的門檻');assert(click,'live.html 找不到開始鈕');
 const el={go:{disabled:true,textContent:'',remove(){el.go=null}},wait:{},host:{cloneNode:()=>({removeAttribute(){}}),replaceWith(n){p.replaced++;el.host=n}}};
 const p={el,clock:0,probe:null,replaced:0,shown:[],begun:0,errors:[],timers:[],visible:true};
 const ctx={URLSearchParams,location:{search:query},document:{get visibilityState(){return p.visible?'visible':'hidden'}},window:{},console:{error:m=>p.errors.push(m)},now:()=>p.clock,$:i=>el[i],
  HostLoader,DEFAULT_HOST:HAIR,probeRig:()=>p.probe&&p.probe(p.loader.host),showHost:c=>p.shown.push(c.model),hostPick:Promise.resolve(host),
  setInterval:f=>{p.step=f;return 1},clearInterval(){p.step=null},setTimeout:f=>{p.timers.push(f)},
  AudioContext:class{constructor(){this.state=sound}async resume(){}createAnalyser(){return{connect(){}}}},Float32Array,
  begin(){p.begun++},warm(){},poll(){},fetch:async()=>({json:async()=>[]})};
 vm.createContext(ctx);vm.runInContext('let ctx,an,buf,started=false,last=0;const AI={look:""};'+code+'\n'+click[0]+'\nthis.AI=AI;this.api={gate,start,game(){gameReady=true;gate()},get started(){return started}}',ctx);
 p.loader=ctx.window.hostLoader;p.AI=ctx.AI;p.api=ctx.api;
 p.run=async sec=>{for(let i=0;i<sec*10;i++){p.clock+=.1;p.step&&p.step();}await tick()};
 return p}
const T={
 async '遊戲先好、人物還沒畫出來：不能開始，硬按也沒用'(){const p=page();await tick();p.api.game();await p.run(20);
  assert.strictEqual(p.el.go.disabled,true);assert(/主持人載入中/.test(p.el.go.textContent));assert(/準備中/.test(p.el.wait.textContent));assert.strictEqual(p.el.wait.hidden,false);
  p.el.go.onclick();await tick();assert.strictEqual(p.begun,0);
  p.probe=()=>({ready:true});await p.run(1);assert.strictEqual(p.el.go.disabled,false);assert.strictEqual(p.el.wait.hidden,true);
  assert.strictEqual(p.begun,0,'沒按就自己開始了');p.el.go.onclick();await tick();assert.strictEqual(p.begun,1)},
 async '人物先好、遊戲還沒好：也不能開始'(){const p=page();await tick();p.probe=()=>({ready:true});await p.run(1);assert.strictEqual(p.el.go.disabled,true);p.api.game();assert.strictEqual(p.el.go.disabled,false)},
 async 'autostart=1 要等人物畫出來才開始，而且只開一次'(){const p=page({query:'?autostart=1'});await tick();p.api.game();await p.run(20);assert.strictEqual(p.begun,0);
  p.probe=()=>({ready:true});await p.run(1);assert.strictEqual(p.begun,1);p.api.gate();await tick();assert.strictEqual(p.begun,1)},
 async 'autostart 預設關閉，寫別的值也不算'(){for(const query of['','?autostart=0','?autostart']){const p=page({query});await tick();p.api.game();p.probe=()=>({ready:true});await p.run(5);assert.strictEqual(p.begun,0,query)}},
 async 'autostart 不會接 YouTube'(){const s=html.slice(html.indexOf('async function start('),html.indexOf('function setup(){'));assert(!/youtube|\byt\(/i.test(s))},
 async 'autostart 被瀏覽器擋住聲音：不開始，留按鈕讓人按'(){const p=page({query:'?autostart=1',sound:'suspended'});await tick();p.api.game();p.probe=()=>({ready:true});await p.run(1);for(let i=0;i<5;i++)await tick();
  assert.strictEqual(p.begun,0);assert.strictEqual(p.el.go.disabled,false);assert(/擋住聲音/.test(p.el.go.textContent))},
 async '角色檔壞掉：換回橘髮，描述也換，提示不露技術訊息'(){const p=page();await tick();p.api.game();assert.strictEqual(p.loader.host.look,C02.look);
  p.probe=h=>h.model===HAIR.model?null:{error:'エラー: ../characters/02/character.psd（HTTP 404）'};await p.run(.2);
  assert.deepStrictEqual(p.shown,['host.psd']);assert.strictEqual(p.replaced,1,'舊的 iframe 要換掉');assert.strictEqual(p.el.go.disabled,true);assert.strictEqual(p.AI.look,HAIR.look);
  p.probe=()=>({ready:true});await p.run(1);assert.strictEqual(p.el.go.disabled,false);assert.strictEqual(p.el.wait.hidden,false);assert(/代班/.test(p.el.wait.textContent));
  assert(!/psd|HTTP|エラー|\//.test(p.el.wait.textContent));assert(p.errors.some(m=>/404/.test(m)),'詳細原因要留在主控台');
  p.el.go.onclick();await tick();p.timers.forEach(f=>f());assert.strictEqual(p.el.wait.hidden,true,'開始一陣子後提示要收掉')},
 async '太久沒載完也換；背景分頁的時間不算'(){const p=page();await tick();p.visible=false;await p.run(300);assert.strictEqual(p.loader.swapped,false);
  p.visible=true;await p.run(30);assert.strictEqual(p.loader.swapped,false,'30 秒就放棄太早');await p.run(20);assert.strictEqual(p.loader.swapped,true);assert.strictEqual(p.loader.host.model,HAIR.model)},
 async '橘髮也失敗：清楚說不能開始，自動開始也不會動'(){for(const query of['','?autostart=1']){const p=page({query});await tick();p.api.game();p.probe=()=>({error:'x'});await p.run(1);
  assert.strictEqual(p.loader.state,'failed');assert.strictEqual(p.el.go.disabled,true);assert(/不能開始/.test(p.el.go.textContent));assert(/沒辦法上場/.test(p.el.wait.textContent));assert.strictEqual(p.el.wait.hidden,false);
  p.el.go.onclick();await p.run(60);assert.strictEqual(p.begun,0);assert.strictEqual(p.shown.length,1,'橘髮只重試一次')}},
 async '本來就用橘髮時失敗，直接報錯'(){const p=page({host:HAIR});await tick();p.probe=()=>({error:'x'});await p.run(1);assert.strictEqual(p.loader.state,'failed');assert.strictEqual(p.shown.length,0)},
 async '清單讀不到而改用橘髮，也要提示'(){const c={...HAIR,missed:true},p=page({host:c});await tick();p.api.game();p.probe=()=>({ready:true});await p.run(1);assert.strictEqual(p.el.wait.hidden,false);assert(/代班/.test(p.el.wait.textContent))},
 async '真的看畫布：圖層好了但還沒畫、或畫出來是空的，都不算就緒'(){
  let layers=0,alpha=0,note='',q=[];const cv={ownerDocument:{createElement:()=>({getContext:()=>({drawImage(){},getImageData:()=>({data:new Uint8ClampedArray(4096).fill(alpha)})})})}};
  const w={location:{href:'http://x/rig'},Anime25D:{state:()=>({layers})},requestAnimationFrame:f=>q.push(f),document:{readyState:'complete',getElementById:i=>i==='cv'?cv:{get textContent(){return note}}}},f={contentWindow:w};
  const frames=n=>{while(n--)q.splice(0).forEach(g=>g(0))},loop=()=>w.requestAnimationFrame(loop);
  assert.strictEqual(probeRig(f),null);loop();layers=20;assert.strictEqual(probeRig(f),null,'還沒畫就說好了');frames(2);assert.strictEqual(probeRig(f),null,'畫布是空的');alpha=255;frames(2);assert(probeRig(f).ready);
  layers=0;delete w.__seen;note='エラー: 壊れています';assert.strictEqual(probeRig(f).error,note);
  delete w.Anime25D;assert(probeRig(f).error);w.location.href='about:blank';assert.strictEqual(probeRig(f),null)},
 async '每一位都有自己的外表描述，沒有的留空，不能用橘髮的'(){const looks=[HAIR.look,...list.map(c=>H.findHost(list,c.id).look)];
  for(const l of looks)assert(l.length>=20&&l.length<=200,'描述要 20 到 200 字：'+l);assert.strictEqual(new Set(looks).size,looks.length,'有人的描述重複');
  assert.strictEqual(H.findHost([{id:'77',psd:'character.psd'}],'77').look,'');
  const p=page({host:H.findHost([{id:'77',psd:'character.psd'}],'77')});await tick();p.probe=()=>({ready:true});await p.run(1);assert.strictEqual(p.AI.look,'')},
 async '問 AI 時會帶上目前的外表描述'(){const m=html.match(/^async function think[\s\S]*?finally\{AI\.busy=false\}\}/m);assert(m);const sent=[];
  const ctx={AI:{look:'測試外表',recent:[]},C:{},now:()=>0,state:()=>'',post:async(u,d)=>{sent.push(d);return{}}};vm.createContext(ctx);await vm.runInContext(m[0]+';think("chat")',ctx);assert.strictEqual(sent[0].look,'測試外表')},
};
(async()=>{let bad=0;for(const[n,f]of Object.entries(T)){try{await f();console.log('ok  ',n)}catch(e){bad++;console.log('FAIL',n,'-',e.message.split('\n').slice(0,4).join(' '))}}process.exit(bad?1:0)})();
