// 開始直播前的門檻：人物真的畫出來、遊戲也載好，才能開始；開始前一直確認兩邊都還在。
(function(root){
const LIMIT=45;   // 秒。電腦忙的時候實測載過 20 秒，留兩倍以上
/** 前景經過的秒數：照實際時間算，背景分頁的時間不算。visibilitychange 時也要呼叫，切換的那一刻才算得準。 */
class ForegroundClock{
 constructor(now,visible){this.now=now;this.visible=visible;this.at=now();this.was=visible();this.total=0}
 read(){const t=this.now();if(this.was)this.total+=t-this.at;this.at=t;this.was=this.visible();return this.total}
}
/** 載入一個子頁並一直看著它。
 *  probe() 回 {ready}、{error}、{gone}（空白頁）或 null（還在載）；retry() 換一份再試，沒得換就回 false；onReady 丟例外也算壞掉。
 *  同一次檢查裡已經好了就算好，不管有沒有超過時限：人都畫出來了，沒必要換掉。 */
class Loader{
 constructor({name,probe,retry,clock,log,onReady=()=>{},limit=LIMIT}){Object.assign(this,{name,probe,retry,clock,log,onReady,limit});this.state='waiting';this.shown=false}
 begin(){this.state='loading';this.shown=false;this.since=this.clock()}
 check(){
  if(this.state==='waiting'||this.state==='failed')return;
  let r=this.probe();const now=this.clock();
  if(r&&r.ready){try{this.onReady(r);this.state='ready';this.shown=true;return}catch(e){r={error:'準備時出錯：'+e}}}
  if(this.state==='ready'&&!(r&&(r.error||r.gone))){this.state='loading';this.since=now;return}   // 還在，只是暫時沒畫面，重新計時
  const why=r&&(r.error||this.shown&&r.gone)||(now-this.since>=this.limit?`超過 ${this.limit} 秒沒載完`:'');
  if(why)this.fail(why)}
 fail(why){this.log(`${this.name}載入失敗：${why}`);if(this.retry())this.begin();else this.state='failed'}
}
/** host、game 是 Loader；audio 是 {resume():能不能出聲, running()}；run() 真的開始；paint(畫面該長怎樣) */
class StartGate{
 constructor({host,game,audio,run,paint,log,auto=false,swapped=()=>false}){Object.assign(this,{host,game,audio,run,paint,log,auto,swapped});this.starting=this.started=this.tried=this.blocked=false}
 get ready(){return this.host.state==='ready'&&this.game.state==='ready'}
 look(){this.host.check();this.game.check();return this.ready}
 /** 定時呼叫，開始之後就不用了 */
 check(){if(this.started)return;const ok=this.look();this.paint(this.view());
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
 view(){const h=this.host.state,g=this.game.state,sub=this.swapped(),can=this.ready;
  return {can,go:h==='failed'?'主持人載入失敗，不能開始':g==='failed'?'遊戲載入失敗，不能開始':h!=='ready'?'主持人載入中…':g!=='ready'?'遊戲載入中…':this.blocked?'瀏覽器擋住聲音，按一下開始':'開始直播測試',
   side:h==='failed'?'':h==='ready'?'note':'busy',
   say:h==='failed'?'主持人現在沒辦法上場。請重新整理頁面再試一次。':h!=='ready'?(sub?'換一位主持人上場，請稍等…':'主持人準備中，請稍等…'):g==='failed'?'遊戲現在打不開。請重新整理頁面再試一次。':sub?'原本的主持人暫時不能上場，先由橘髮主持人代班。':''}}
}
function open(frame){try{const w=frame.contentWindow;return !w||w.location.href==='about:blank'?{r:{gone:'變成空白頁'}}:{w,d:w.document}}catch{return {r:{error:'子頁打不開'}}}}
/** 看主持人 iframe 載到哪、現在還有沒有畫面。順便把它降到 30 fps，把顯示卡留給遊戲。 */
function probeRig(frame){
 const {w,d,r}=open(frame);if(r)return r;
 const note=d.getElementById('dropStatus')?.textContent||'';
 if(!w.Anime25D)return d.readyState==='complete'?{error:note||'角色程式沒有啟動'}:null;
 const time=()=>w.performance.now();
 if(!w.__seen){const seen=w.__seen={drawn:false,at:0},raf=w.requestAnimationFrame.bind(w);
  // 一定要在剛畫完的那一刻看，晚一點畫布就被清掉了。畫出來以後每秒看一次；沒人在問（已經開始）就不看
  w.requestAnimationFrame=cb=>raf(()=>raf(t=>{cb(t);const n=time();if(n-seen.asked<2000&&(!seen.drawn||n-seen.at>1000)&&w.Anime25D.state().layers>0){seen.at=n;seen.drawn=drawn(d.getElementById('cv'))}}))}
 w.__seen.asked=time();
 if(w.Anime25D.state().layers===0)return note.startsWith('エラー')?{error:note}:null;
 // rig 自己的檢查表：臉、眼白、瞳孔、張嘴的圖層整個不見會標成 bad
 const bad=[...d.querySelectorAll('#diagnostics .bad')].map(e=>e.textContent);if(bad.length)return {error:'缺少必要圖層：'+bad.join('、')};
 return w.__seen.drawn?{ready:true}:null}
/** 畫布上有沒有東西：縮成 32×32，至少 5% 的格子不透明 */
function drawn(cv){const c=cv.ownerDocument.createElement('canvas');c.width=c.height=32;const x=c.getContext('2d',{willReadFrequently:true});x.drawImage(cv,0,0,32,32);
 const a=x.getImageData(0,0,32,32).data;let n=0;for(let i=3;i<a.length;i+=4)if(a[i]>128)n++;return n>51}
function probeGame(frame){
 const {w,d,r}=open(frame);if(r)return r;const api=w.__APEX__;
 if(!api||!d.querySelector('#hud'))return d.readyState==='complete'?{error:'遊戲程式沒有啟動'}:null;
 return api.world.renderer.getContext().isContextLost()?null:{ready:true,api}}
const all={LIMIT,ForegroundClock,Loader,StartGate,probeRig,probeGame,drawn};
if(typeof module==='object'&&module.exports)module.exports=all;else Object.assign(root,all);
})(typeof self!=='undefined'?self:globalThis);
