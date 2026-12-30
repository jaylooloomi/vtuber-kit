// 依 characters/list.json 決定要載入哪個角色。直播頁和預覽頁共用。
// 可以用編號（02）或清單裡的舊名稱（pinkhood）；沒指定、不在清單、清單讀不到，都用原本的橘髮。
// look 是給 AI 看的外表描述，跟著實際出場的角色走。橘髮的寫在這裡，其他人的寫在清單。
const DEFAULT_HOST={model:'host.psd',fit:'',settings:'',look:'橘色短髮，有幾撮白色挑染，頭頂翹一根呆毛；金黃色眼睛；戴橘白配色的貓耳耳機；深藍色連帽外套，內裡是橘色，袖子有白線；裡面穿米白色上衣，胸前有橘色貓掌圖案。'};
// 清單裡的角色都套用這份 rig 設定：胸口不另外擺動，只跟著身體呼吸，和影片一致。橘髮照舊。
const LISTED_SETTINGS='still-chest.json';
// 清單沒寫 look 就留空，不能拿橘髮的來用
function findHost(list,h){
 const c=list.find(c=>c.id===h||(c.alias||[]).includes(h));
 return c?{model:`../characters/${c.id}/${c.psd}`,fit:c.fit||'',settings:LISTED_SETTINGS,look:c.look||''}:DEFAULT_HOST}
const rigUrl=c=>'model='+encodeURIComponent(c.model)+(c.settings?'&settings='+encodeURIComponent(c.settings):'');
// missed：清單讀不到（或 40 秒沒回應；電腦忙的時候頁面會卡十幾秒，太短會誤判），被迫改用橘髮
async function pickHost(h){
 if(!h)return DEFAULT_HOST;
 try{const r=await fetch('characters/list.json',{signal:globalThis.AbortSignal?.timeout?.(40000)});if(!r.ok)throw Error('HTTP '+r.status);return findHost(await r.json(),h)}
 catch(e){console.error('角色清單讀不到，改用預設角色',e);return {...DEFAULT_HOST,missed:true}}}
function showHost(c){const e=document.getElementById('host');e.className=c.fit;e.src='rig/index.html?obs=1&'+rigUrl(c)}
