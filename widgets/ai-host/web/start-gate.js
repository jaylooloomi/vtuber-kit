// 開始直播前的門檻：人物真的畫出來、遊戲也載好，才能開始。開始前、開始後都一直確認兩邊還在、還在動。
(function(root){
const LIMIT=45;   // 秒。電腦忙的時候實測載過 20 秒，留兩倍以上
const STALL=12;   // 秒。好了之後畫面停住或不見多久算壞掉。照 PaintClock 算，不是實際時間
/** 前景經過的秒數：照實際時間算，背景分頁的時間不算。visibilitychange 時也要呼叫，切換的那一刻才算得準。 */
class ForegroundClock{
 constructor(now,visible){this.now=now;this.visible=visible;this.at=now();this.was=visible();this.total=0}
 read(){const t=this.now();if(this.was)this.total+=t-this.at;this.at=t;this.was=this.visible();return this.total}
}
// autostart=1（沒人在旁邊）開演前失敗了，隔這麼多秒自己再載一次，載完這幾次為止；最後一次再多等 LAST 秒，還是不行就算開不了
const WAITS=[20,30,45],LAST=45;
/** 瀏覽器真的有在畫的秒數：這一頁自己每畫一格加一次，一格最多算 .25 秒。
 *  切到背景、最小化、整頁卡住時這一頁也沒在畫，秒數不會增加；所以只有「這頁有在畫、子頁沒動」才算子頁停住。 */
class PaintClock{
 constructor(raf,now){this.total=0;let at=now();const step=()=>{const t=now();this.total+=Math.min(.25,t-at);at=t;raf(step)};raf(step)}
 read(){return this.total}
}
/** 載入一個子頁並一直看著它。
 *  probe() 回 {ready,beat}（beat 是畫到第幾格，不會動就是停住）、{error}、{gone}（空白頁）或 null（還在載）；retry() 換一份再試，沒得換就回 false；onReady 丟例外也算壞掉。
 *  again() 只有 autostart 才給：失敗後隔一下再載一份，次數見 WAITS。因為太慢而失敗的，等的時候自己畫出來了就直接用。tell(事件,原因) 留紀錄。
 *  同一次檢查裡已經好了就算好，不管有沒有超過時限：人都畫出來了，沒必要換掉。 */
class Loader{
 constructor({name,probe,retry,clock,log,painted=()=>0,onReady=()=>{},limit=LIMIT,again=null,tell=()=>{}}){Object.assign(this,{name,probe,retry,clock,log,painted,onReady,limit,again,tell});this.state='waiting';this.shown=this.slow=this.spent=false;this.tried=0}
 begin(){this.state='loading';this.shown=false;this.since=this.clock()}
 check(){
  const late=this.state==='failed';if(this.state==='waiting'||late&&!this.again)return;
  let r=this.probe();const now=this.clock(),drew=this.painted();
  if(!this.shown||r&&r.ready&&(r.beat===undefined||r.beat!==this.beat)){this.beat=r&&r.beat;this.moved=drew}
  else if(drew-this.moved>=STALL&&!(r&&(r.error||r.gone)))r={error:`畫面停住或不見 ${STALL} 秒`};
  if(late&&!(this.slow&&r&&r.ready))return this.later(now);
  if(r&&r.ready){try{this.onReady(r);if(late)this.tell('late','比較慢，但畫出來了，直接用');this.state='ready';this.shown=true;this.spent=false;return}catch(e){r={error:'準備時出錯：'+e}}}
  if(this.state==='ready'&&!(r&&(r.error||r.gone))){this.state='loading';this.since=now;return}   // 還在，只是暫時沒畫面，重新計時
  const why=r&&(r.error||this.shown&&r.gone)||(now-this.since>=this.limit?`超過 ${this.limit} 秒沒載完`:'');
  if(why)this.fail(why,!(r&&(r.error||r.gone)))}
 fail(why,slow=false){this.why=why;this.slow=slow;this.log(`${this.name}出問題：${why}`);if(this.retry())this.begin();else{this.state='failed';this.failedAt=this.clock()}}
 later(now){
  if(this.spent||now-this.failedAt<(WAITS[this.tried]??LAST))return;
  if(this.tried<WAITS.length){this.tell('retry',`第 ${++this.tried} 次，最多 ${WAITS.length} 次。${this.why}`);this.again();this.begin()}
  else{this.spent=true;this.tell('stuck',`再試 ${WAITS.length} 次都不行。${this.why}`)}}
}
/** host、game 是 Loader；audio 是 {resume():能不能出聲, running()}；air 是開始後的 {off():是不是停著, up(), dead()}；run() 真的開始；paint(畫面該長怎樣) */
class StartGate{
 constructor({host,game,audio,air,run,paint,log,auto=false,swapped=()=>false}){Object.assign(this,{host,game,audio,air,run,paint,log,auto,swapped});this.starting=this.started=this.tried=this.blocked=this.dead=false}
 /** 沒人在旁邊、自己再試的次數也用完了 */
 get stuck(){return !this.started&&[this.host,this.game].some(l=>l.state==='failed'&&l.spent)}
 get ready(){return this.host.state==='ready'&&this.game.state==='ready'}
 look(){this.host.check();this.game.check();return this.ready}
 /** 定時呼叫，開始之後也要。開始後壞了會先停說話（live.html 的 down），兩邊都救回來叫 up() 接著演，救不回來叫 dead() */
 check(){if(this.dead)return;const ok=this.look();
  if(this.started){
   if(this.host.state==='failed'||this.game.state==='failed'){this.dead=true;return this.air.dead()}
   if(ok&&this.air.off())try{this.air.up()}catch(e){this.game.fail('開局失敗：'+e)}
   return this.paint(this.view())}
  this.paint(this.view());
  if(ok&&this.auto&&!this.starting&&(!this.tried||this.audio.running())){this.tried=true;return this.start()}}
 async start(){
  if(this.started||this.starting)return;
  if(!this.look())return this.paint(this.view());
  this.starting=true;
  try{this.blocked=!await this.audio.resume();
   if(!this.blocked&&this.look()){   // 等聲音的時候可能又壞了，開始的前一刻再看一次
    try{this.run();this.started=true}catch(e){this.game.fail('開局失敗：'+e)}}}
  catch(e){this.blocked=true;this.log('聲音打不開：'+e)}
  finally{this.starting=false;if(!this.started)this.paint(this.view())}}
 view(){const sub=this.swapped(),can=this.ready,next=this.auto&&!this.stuck?'，等一下會自己再試。':'。請重新整理頁面再試一次。',
   now=l=>this.started&&l.state==='loading'&&l.shown?'ready':l.state,h=now(this.host),g=now(this.game);   // 開始後只是暫時沒畫面，先不在觀眾面前寫字
  return {can,go:h==='failed'?'主持人載入失敗，不能開始':g==='failed'?'遊戲載入失敗，不能開始':h!=='ready'?'主持人載入中…':g!=='ready'?'遊戲載入中…':this.blocked?'瀏覽器擋住聲音，按一下開始':'開始直播測試',
   side:h==='failed'?'':h==='ready'?'note':'busy',
   say:h==='failed'?'主持人現在沒辦法上場'+next:h!=='ready'?(sub?'換一位主持人上場，請稍等…':'主持人準備中，請稍等…'):g==='failed'?'遊戲現在打不開'+next:this.started&&g!=='ready'?'遊戲重新載入中，請稍等…':sub?'原本的主持人暫時不能上場，先由橘髮主持人代班。':'',brief:h==='ready'&&g==='ready'}}
}
function open(frame){try{const w=frame.contentWindow;return !w||w.location.href==='about:blank'?{r:{gone:'變成空白頁'}}:{w,d:w.document}}catch{return {r:{error:'子頁打不開'}}}}
/** 又畫了一格。beat 是全部；shown 是看得出來的新畫面：離上一張不到 25 毫秒的不算。
 *  觀眾看的是每秒 30 格，顯示卡被搶走時會連畫好幾格再停 0.1 秒，只數次數會以為很順。實測 shown 和錄影裡的新畫面對得上 */
const GAP=25;
function beat(seen,t){seen.beat++;if(!(t-seen.last<GAP)){seen.last=t;seen.shown++}}
/** 看主持人 iframe 載到哪、現在還有沒有畫面。順便把它降到 30 fps，把顯示卡留給遊戲。 */
function probeRig(frame){
 const {w,d,r}=open(frame);if(r)return r;
 const note=d.getElementById('dropStatus')?.textContent||'';
 if(!w.Anime25D)return d.readyState==='complete'?{error:note||'角色程式沒有啟動'}:null;
 const time=()=>w.performance.now();
 if(!w.__seen){const seen=w.__seen={drawn:false,at:0,beat:0,shown:0},raf=w.requestAnimationFrame.bind(w);
  // 一定要在剛畫完的那一刻看，晚一點畫布就被清掉了。畫出來以後每秒看一次
  w.requestAnimationFrame=cb=>raf(()=>raf(t=>{cb(t);const n=time();beat(seen,n);if((!seen.drawn||n-seen.at>1000)&&w.Anime25D.state().layers>0){seen.at=n;const cv=d.getElementById('cv');seen.drawn=!!cv&&drawn(cv)}}))}
 if(w.Anime25D.state().layers===0)return note.startsWith('エラー')?{error:note}:null;
 // rig 自己的檢查表：臉、眼白、瞳孔、張嘴的圖層整個不見會標成 bad
 const bad=[...d.querySelectorAll('#diagnostics .bad')].map(e=>e.textContent);if(bad.length)return {error:'缺少必要圖層：'+bad.join('、')};
 return w.__seen.drawn?{ready:true,beat:w.__seen.beat}:null}
/** 畫布上有沒有東西：縮成 32×32，至少 5% 的格子不透明 */
function drawn(cv){const c=cv.ownerDocument.createElement('canvas');c.width=c.height=32;const x=c.getContext('2d',{willReadFrequently:true});x.drawImage(cv,0,0,32,32);
 const a=x.getImageData(0,0,32,32).data;let n=0;for(let i=3;i<a.length;i+=4)if(a[i]>128)n++;return n>51}
function probeGame(frame){
 const {w,d,r}=open(frame);if(r)return r;const api=w.__APEX__;
 if(!api||!d.querySelector('#hud'))return d.readyState==='complete'?{error:'遊戲程式沒有啟動'}:null;
 // 數它畫了幾格；那一格中途出錯就不算，畫面其實已經停了
 if(!w.__seen&&w.requestAnimationFrame){const seen=w.__seen={beat:0,shown:0},raf=w.requestAnimationFrame.bind(w);w.requestAnimationFrame=cb=>raf(t=>{cb(t);beat(seen,w.performance.now())})}
 return api.world.renderer.getContext().isContextLost()?null:{ready:true,api,beat:w.__seen?.beat}}
const all={LIMIT,STALL,WAITS,LAST,ForegroundClock,PaintClock,Loader,StartGate,probeRig,probeGame,drawn};
if(typeof module==='object'&&module.exports)module.exports=all;else Object.assign(root,all);
})(typeof self!=='undefined'?self:globalThis);
