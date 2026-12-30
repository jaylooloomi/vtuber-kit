// 依 characters/list.json 決定要載入哪個角色。直播頁和預覽頁共用。
// 可以用編號（02）或清單裡的舊名稱（pinkhood）；沒指定、不在清單、清單讀不到，都用原本的橘髮。
const DEFAULT_HOST={model:'host.psd',fit:'',settings:''};
// 清單裡的角色都套用這份 rig 設定：胸口不另外擺動，只跟著身體呼吸，和影片一致。橘髮照舊。
const LISTED_SETTINGS='still-chest.json';
function findHost(list,h){
 const c=list.find(c=>c.id===h||(c.alias||[]).includes(h));
 return c?{model:`../characters/${c.id}/${c.psd}`,fit:c.fit||'',settings:LISTED_SETTINGS}:DEFAULT_HOST}
const rigUrl=c=>'model='+encodeURIComponent(c.model)+(c.settings?'&settings='+encodeURIComponent(c.settings):'');
async function pickHost(h){
 if(!h)return DEFAULT_HOST;
 try{const r=await fetch('characters/list.json');if(!r.ok)throw Error('HTTP '+r.status);return findHost(await r.json(),h)}
 catch(e){console.error('角色清單讀不到，改用預設角色',e);return DEFAULT_HOST}}
