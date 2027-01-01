// 戰況 → 台詞。純邏輯，不碰畫面，方便測試。
(function(root){
const N=['小青','小粉'];
const L={
 start:['好，來了來了，小青對小粉，九十秒。','新的一局。這次我押小粉，不要問我為什麼。','欸開始了開始了，你們押好了沒？','這局我押小青。如果輸了，當我沒講。','又見面了兩位。這次可以撐久一點嗎？','來，坐好，要開打囉。'],
 go:['衝啊！','開打！','走走走！','好，上！'],
 combo:['{a}你吃慢一點啦，沒人跟你搶。','欸，{a}連吃{n}顆耶。','{a}現在手感很好喔。','等一下，{a}連{n}顆了？','{a}是餓多久了啦。','可以可以，{a}這段很順。','一直吃一直吃，{a}是來吃到飽的吧。'],
 prism:['啊，稜鏡被{a}拿走了。','{a}撿到好東西了喔。','欸那顆很貴耶，{a}賺到。','{a}加速了，快跑快跑。','稜鏡！{a}眼睛很尖喔。'],
 contested:['蛤，同時咬到？','欸欸欸，兩個一起吃到，這也可以？','這顆算誰的啊？喔，平分。','好啦，一人一半，感情不會散。'],
 blade:['{a}亮刀了！{b}快跑！','等一下，{a}有刀！','完了完了，{b}你後面！','欸，{a}開刀光了，認真了喔。','{b}你先不要回頭，跑就對了。'],
 bladeEnd:['啊，刀光沒了。{a}砍了個寂寞。','{a}剛剛那是在揮空氣嗎？','沒砍到。好，當沒發生過。','刀收起來了，{a}超糗。','好可惜喔，{a}就差一點。'],
 slash:['哇靠，{a}砍下去了！{b}少{n}節！','斷了斷了！{b}的尾巴！','{n}節！{a}你下手也太重了吧！','好痛！{b}整個短一截！','漂亮，{a}這刀有練過喔！'],
 headCut:['正面砍？{a}你是認真的嗎！','哇！{b}直接沒了！','太扯了吧，{a}一刀正中！','等一下，{b}人呢？人呢！'],
 clash:['雙刀對撞！欸，兩個都沒事？','鏘的一聲！嚇到我！','哇，這什麼武俠片。'],
 wall:['{a}，牆壁一直都在那裡喔。','撞牆了。{a}你在看哪裡啦。','啊！{a}撞牆，我看了都痛。','{a}自己撞的，不能怪別人。','欸不是，{a}，那個是牆啊。','好的，{a}跟牆壁打招呼。','我剛剛是不是有說要小心？喔，沒說。'],
 self:['{a}咬到自己了，笑死。','{a}，那是你自己的尾巴！','自己人啊{a}！','{a}把自己繞死了，這個我真的不行。','欸，{a}是不是忘記自己有多長。'],
 rival:['{a}撞到{b}身上了，好痛。','{a}你往人家身上撞幹嘛啦。','{b}什麼都沒做，{a}就自己沒了。','碰瓷嗎？{a}這是碰瓷吧。'],
 hazard:['水晶那麼大一顆耶，{a}。','{a}撞水晶了，那個不能吃啦。','啊，{a}沒看到水晶。好，現在看到了。','{a}，亮亮的東西不要亂碰。'],
 headOn:['對撞！兩個都不讓！','欸欸欸，頭對頭！好痛！','有沒有人要讓一下？喔，都沒有。'],
 lead:['欸，{a}超車了。','等等，現在是{a}領先？','{b}你被追過去了喔。','換{a}在前面了，我就說吧。','翻盤了翻盤了，{a}在前面！','{a}什麼時候追上來的？我剛剛沒看到。'],
 ten:['最後十秒！{b}快點啊！','剩十秒，{b}你現在不衝要等什麼時候！','十秒十秒！不要眨眼！','倒數了，{b}還有機會，大概啦。'],
 tenTie:['剩十秒，同分！我心臟不好耶！','同分！十秒！不要這樣對我！'],
 win:['時間到！{a}贏了{n}分。','好，結束。{a}拿下，多{n}分。','{a}贏了！我就說會是{a}，有沒有？沒有喔，好。','收工，{a}贏{n}分，沒什麼好說的。'],
 winClose:['蛤，{a}只贏{n}分？也太近了吧！','時間到！{a}贏了，就差{n}分，好險！','{n}分！差{n}分而已！{b}現在一定很嘔。'],
 draw:['平手？打了半天平手？','同分！好，等於沒打。'],
 again:['喝口水，等等下一局。','我緩一下，馬上再來。','好，下一局。這次我不亂押了。','先不要走，還有一局。'],
 idleClose:['分數好近，我都不敢亂講話。','這個差距，一顆就翻過去了。','嗯，咬得很緊。','現在誰贏都不奇怪。'],
 idleLead:['{b}，你落後{n}分了，知道嗎？','{a}現在有點舒服喔。','{b}加油好不好，我押你耶。','{a}多{n}分，還不能放心啦。'],
 idleLong:['{a}有{n}節了，轉彎的時候不會打結嗎？','{a}好長喔，看得我眼睛好花。','{n}節耶，{a}你要不要先瘦一下。'],
 idleBlade:['{a}的刀還沒用，我有點怕。','{b}你小心，{a}手上還有刀。','{a}那把刀是要留到過年嗎？'],
 idleHalf:['欸，已經過一半了喔。','時間過好快，剩一半了。'],
 heard:['有看到留言，等我一下喔。','留言我有看到，先讓我看完這段。','等等回你，現在有點緊張。'],
};
// p=優先度，ttl=多久沒講就作廢（秒），cd=同類型冷卻（秒），m=表情
const R={start:[5,3,0,'joy'],go:[3,1.2,0,'joy'],combo:[2,1.8,9,'joy'],prism:[2,1.8,9,'joy'],contested:[3,2,6,'wow'],blade:[4,1.5,2,'wow'],bladeEnd:[2,1.5,6,'oops'],
 slash:[7,3,0,'wow'],headCut:[7,3,0,'wow'],clash:[7,3,0,'wow'],crash:[5,2.2,3,'oops'],lead:[4,2.5,7,'wow'],ten:[8,2.5,0,'wow'],end:[9,9,0,'joy'],again:[1,9,0,'joy'],idle:[1,1,0,'calm'],heard:[2,4,25,'joy']};
const KIND={wall:'crash',self:'crash',rival:'crash',hazard:'crash',headOn:'crash',tenTie:'ten',win:'end',winClose:'end',draw:'end',idleClose:'idle',idleLead:'idle',idleLong:'idle',idleBlade:'idle',idleHalf:'idle'};
class Commentator{
 constructor(rand=Math.random){this.rand=rand;this.bag={};this.last={};this.q=null;this.leader=null;this.half=false}
 line(k,v={}){let b=this.bag[k];if(!b||!b.length){b=L[k].map((_,i)=>i);for(let i=b.length-1;i>0;i--){const j=Math.floor(this.rand()*(i+1));[b[i],b[j]]=[b[j],b[i]]}this.bag[k]=b}
  return L[k][b.pop()].replace(/\{(\w)\}/g,(_,x)=>x==='n'?big(v.n):v[x])}
 put(kind,key,v,now){const [p,ttl,cd,mood]=R[kind];if(cd&&now-(this.last[kind]??-99)<cd)return;
  if(this.q&&this.q.p>p&&now<this.q.until)return;this.last[kind]=now;this.q={p,mood,kind,text:this.line(key,v),at:now,until:now+ttl}}
 event(type,d,g,now){const id=d&&d.playerId,a=N[id],b=N[1-id],s=g.players.map(p=>p.score);
  switch(type){
  case'start':this.q=null;this.last={};this.leader=null;this.half=false;this.put('start','start',{},now);break;
  case'go':this.put('go','go',{},now);break;
  case'eat':if(d.contested)this.put('contested','contested',{},now);else if(d.food.type==='prism')this.put('prism','prism',{a},now);else if(d.combo>=4)this.put('combo','combo',{a,n:d.combo},now);this.check(s,now);break;
  case'bladeStart':this.put('blade','blade',{a,b},now);break;
  case'bladeEnd':if(d.reason==='expired')this.put('bladeEnd','bladeEnd',{a},now);break;
  case'bladeSlash':this.put('slash','slash',{a:N[d.attackerId],b:N[d.victimId],n:d.cutCount},now);this.check(s,now,true);break;
  case'bladeHeadCut':this.put('headCut','headCut',{a:N[d.attackerId],b:N[d.victimId]},now);break;
  case'bladeClash':this.put('clash','clash',{},now);break;
  case'crash':if(L[d.cause])this.put('crash',d.cause,{a,b},now);this.check(s,now,true);break;
  case'tenSeconds':{const t=s[0]===s[1];this.put('ten',t?'tenTie':'ten',{b:N[s[0]<s[1]?0:1]},now);break}
  case'matchEnd':{const n=Math.abs(s[0]-s[1]);this.q=null;if(d.winner==='draw')this.put('end','draw',{},now);else this.put('end',n<=close(s)?'winClose':'win',{a:N[d.winner],b:N[1-d.winner],n},now)}
  }}
 check(s,now,quiet){if(s[0]===s[1])return;const l=s[0]>s[1]?0:1,old=this.leader;if(old===l)return;if(old===null||Math.abs(s[0]-s[1])>=8){this.leader=l;if(old!==null&&!quiet)this.put('lead','lead',{a:N[l],b:N[1-l]},now)}}
 idle(g,now){const s=g.players.map(p=>p.score),n=Math.abs(s[0]-s[1]),l=s[0]>s[1]?0:1,o=[];
  if(!this.half&&g.remaining<=45){this.half=true;this.put('idle','idleHalf',{},now);return}
  if(n<=close(s))o.push(['idleClose',{}]);else o.push(['idleLead',{a:N[l],b:N[1-l],n}]);
  g.players.forEach((p,i)=>{if(p.alive&&p.cells.length>=14)o.push(['idleLong',{a:N[i],n:p.cells.length}]);if(p.bladeCharges>0&&g.remaining<60)o.push(['idleBlade',{a:N[i],b:N[1-i]}])});
  const c=o.filter(x=>x[0]!==this.lastIdle),x=(c.length?c:o)[Math.floor(this.rand()*(c.length||o.length))];this.lastIdle=x[0];this.put('idle',x[0],x[1],now)}
 // 正在講話時，只有明顯更重要的事才插話
 take(now,playing){if(this.q&&now>this.q.until)this.q=null;if(!this.q||(playing&&this.q.p<playing.p+3))return null;const q=this.q;this.q=null;return q}
 // 固定台詞可以先產生語音，讓反應更快
 static warm(){const all=[];for(const [k,ls] of Object.entries(L)){const out=[];for(const t of ls){if(/\{n\}/.test(t)){if(k==='slash')for(let n=3;n<=8;n++)for(const i of[0,1])out.push(f(t,i,n));else if(k==='combo')for(let n=4;n<=7;n++)for(const i of[0,1])out.push(f(t,i,n))}else if(/\{[ab]\}/.test(t))for(const i of[0,1])out.push(f(t,i));else out.push(t)}const m=(R[k]||R[KIND[k]])[3];for(const t of out)all.push({t,m})}return all}
}
// 大數字講成「1萬8千多」，不要一個一個報
const big=n=>n<1000?n:(n>=10000?Math.floor(n/10000)+'萬':'')+(Math.floor(n/1000)%10?Math.floor(n/1000)%10+'千':'')+'多';
const close=s=>Math.max(25,Math.max(...s)*.06);
const f=(t,i,n)=>t.replace(/\{a\}/g,N[i]).replace(/\{b\}/g,N[1-i]).replace(/\{n\}/g,n);
Commentator.SEEN=L.heard[1];   // 留言最後沒有回的時候說：三句裡只有這句沒有答應等等會回
if(typeof module==='object'&&module.exports)module.exports=Commentator;else root.Commentator=Commentator;
})(typeof self!=='undefined'?self:globalThis);
