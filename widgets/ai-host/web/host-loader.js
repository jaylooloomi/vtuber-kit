// 等主持人真的畫出來才算準備好；載不到就換回預設主持人，預設的也載不到就停在 failed。
(function(root){
const LIMIT=45;   // 秒。電腦忙的時候實測載過 18 秒，留兩倍以上
class HostLoader{
 /** place(主持人) 換上去、probe() 回 {ready} 或 {error} 或 null（還在載）、log(原因) 只進主控台 */
 constructor({fallback,place,probe,log,limit=LIMIT}){Object.assign(this,{fallback,place,probe,log,limit});this.state='loading';this.host=null;this.swapped=false;this.waited=0}
 /** 頁面選好主持人、開始載入時呼叫 */
 begin(host){this.host=host;this.swapped=!!host.missed;this.waited=0}
 /** 定時呼叫；dt 是這段時間裡頁面看得到的秒數（背景分頁不會畫，不算在內） */
 step(dt){
  if(this.state!=='loading'||!this.host)return;
  this.waited+=dt;const r=this.probe();
  if(r&&r.ready){this.state='ready';return}
  const why=r&&r.error||(this.waited>=this.limit?`超過 ${this.limit} 秒沒載完`:'');
  if(!why)return;
  this.log(`主持人載入失敗（${this.host.model}）：${why}`);
  if(this.host.model===this.fallback.model){this.state='failed';return}
  this.host=this.fallback;this.swapped=true;this.waited=0;this.place(this.host)}
}
/** 看 iframe 裡的 rig 載到哪。順便把它降到 30 fps，把顯示卡留給遊戲。 */
function probeRig(frame){
 let w;try{w=frame.contentWindow;if(!w||w.location.href==='about:blank')return null}catch{return {error:'角色頁打不開'}}
 const d=w.document,note=d.getElementById('dropStatus')?.textContent||'';
 if(!w.Anime25D)return d.readyState==='complete'?{error:note||'角色程式沒有啟動'}:null;
 if(!w.__seen){const seen=w.__seen={drawn:false},raf=w.requestAnimationFrame.bind(w);
  // 一定要在剛畫完的那一刻看，晚一點畫布就被清掉了
  w.requestAnimationFrame=cb=>raf(()=>raf(t=>{cb(t);if(!seen.drawn&&w.Anime25D.state().layers>0)seen.drawn=drawn(d.getElementById('cv'))}))}
 if(w.__seen.drawn)return {ready:true};
 return w.Anime25D.state().layers===0&&note.startsWith('エラー')?{error:note}:null}
/** 畫布上有沒有人：縮成 32×32，至少 5% 的格子不透明 */
function drawn(cv){const c=cv.ownerDocument.createElement('canvas');c.width=c.height=32;const x=c.getContext('2d',{willReadFrequently:true});x.drawImage(cv,0,0,32,32);
 const a=x.getImageData(0,0,32,32).data;let n=0;for(let i=3;i<a.length;i+=4)if(a[i]>128)n++;return n>51}
const api={HostLoader,probeRig,drawn};
if(typeof module==='object'&&module.exports)module.exports=api;else Object.assign(root,api);
})(typeof self!=='undefined'?self:globalThis);
