// 看直播頁實際每秒有幾張新畫面，是人物還是遊戲慢。只讀 start-gate.js 數好的數字，不碰畫面，不會讓它變慢。
(function(root){
const LOW=22;    // 張。平常兩個都約 29；觀眾看到的是每秒 30 格，少於 22 就是每四格至少有一格重複，看得出頓
const SLOW=30;   // 秒。最近這麼久裡有八成的時間都低於 LOW 才算慢。換局、載入、卡一兩秒都不到
const FINE=60;   // 秒。恢復要看久一點：旁邊的程式停一下又繼續時，不會一下恢復一下變慢
const MOST=.8;
class FrameRate{
 constructor(now){this.now=now;this.list=[];this.slow=null;this.top=0;this.old=null}   // slow：null 還不知道、false 正常、true 慢
 /** 中間斷掉（切到背景、重新載入）：這一段不算，之前量到的留著 */
 cut(){this.old=null}
 /** n 是 {host,game} 各有過幾張新畫面，all 是遊戲一共畫了幾格（看來源每秒幾格）。大約每秒叫一次 */
 read(n){const t=this.now(),old=this.old,sec=old?t-old.t:0;
  if(old&&sec<.5)return;
  this.old={t,...n};
  if(!old||sec>5||['host','game','all'].some(k=>!(n[k]>=old[k])))return;   // 隔太久是電腦睡著；格數變少或沒有是換了一份
  const r={sec,host:(n.host-old.host)/sec,game:(n.game-old.game)/sec};this.top=Math.max(this.top,(n.all-old.all)/sec);
  r.low=['host','game'].filter(k=>r[k]<this.limit(k));this.list.push(r);
  let all=this.list.reduce((n,x)=>n+x.sec,0);while(all-this.list[0].sec>=FINE)all-=this.list.shift().sec;
  const bad=this.part(SLOW,x=>x.low.length);
  if(!this.slow&&all>=SLOW){this.slow=bad>=MOST}
  else if(this.slow&&all>=FINE&&this.part(FINE,x=>!x.low.length)>=MOST)this.slow=false}
 /** 人物本來就每兩格畫一次。來源只有每秒 30 格時（OBS 沒有自訂 60），人物正常就是 15，門檻跟著減半 */
 limit(k){return k==='host'&&this.top<45?LOW/2:LOW}
 last(sec){const l=[];let n=0;for(let i=this.list.length-1;i>=0&&n<sec-.5;i--){l.push(this.list[i]);n+=this.list[i].sec}return l}
 part(sec,f){const l=this.last(sec),n=a=>a.reduce((n,x)=>n+x.sec,0);return n(l.filter(f))/n(l)}
 /** 接在網址後面。host、game 是最近五秒平均；slow 是哪個慢，正常是 none，還不知道就不給。剛切走時沒有最新的數字 */
 report(){const l=this.old?this.last(5):[],n=l.reduce((a,x)=>a+x.sec,0),avg=k=>Math.round(l.reduce((a,x)=>a+x[k]*x.sec,0)/n);
  return (l.length?`&host=${avg('host')}&game=${avg('game')}`:'')+(this.slow===null?'':'&slow='+(this.slow?['host','game'].filter(k=>this.part(SLOW,x=>x.low.includes(k))>=.5).join(' ')||'host game':'none'))}
}
Object.assign(FrameRate,{LOW,SLOW,FINE});
if(typeof module==='object'&&module.exports)module.exports=FrameRate;else root.FrameRate=FrameRate;
})(typeof self!=='undefined'?self:globalThis);
