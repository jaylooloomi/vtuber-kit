// ?host= 切換、角色清單、清單和資料夾有沒有對上。不用瀏覽器：node characters.test.js
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert');
const WEB=path.join(__dirname,'..','web'),DIR=path.join(WEB,'characters'),read=f=>fs.readFileSync(path.join(WEB,f),'utf8');
const list=JSON.parse(read('characters/list.json')),HAIR={model:'host.psd',fit:''},STILL='still-chest.json';
// 照瀏覽器的順序跑 live.html 裡選角色的程式，回傳 iframe 最後的樣子
async function open(query,answer=async()=>({ok:true,json:async()=>JSON.parse(read('characters/list.json'))})){
 const html=read('live.html'),i=html.indexOf('<iframe id="host"'),m=html.slice(i).match(/^<iframe id="host"[^>]*><\/iframe><script src="hosts\.js"><\/script><script>([\s\S]*?)<\/script>/);
 assert(m,'live.html 找不到選角色的程式');assert(!/\ssrc=/.test(m[0].split('</iframe>')[0]),'iframe 不能先寫死 src，不然會先載入橘髮');
 const e={},asked=[],ctx={location:{search:query},URLSearchParams,console:{error(){}},document:{getElementById:x=>x==='host'?e:null},fetch:async u=>{asked.push(u);return answer()}};
 vm.createContext(ctx);vm.runInContext(read('hosts.js')+'\n'+m[1],ctx);for(let k=0;k<9;k++)await new Promise(r=>setImmediate(r));
 const u=new URL(e.src,'http://x/');assert.strictEqual(u.pathname,'/rig/index.html');assert.strictEqual(u.searchParams.get('obs'),'1');
 return {model:u.searchParams.get('model'),fit:e.className,settings:u.searchParams.get('settings'),asked}}
const same=async(q,want,a)=>{const {model,fit,settings}=await open(q,a);assert.deepStrictEqual({model,fit},want,q);assert.strictEqual(settings,want===HAIR?null:STILL,q+' 的胸口設定不對')};
const C02={model:'../characters/02/character.psd',fit:'wide'},C10={model:'../characters/10/character.psd',fit:'xwide'};
const C01={model:'../characters/01/character.psd',fit:'xxwide'},C03={model:'../characters/03/character.psd',fit:'wide'};
const C04={model:'../characters/04/character.psd',fit:'xxwide'},C05={model:'../characters/05/character.psd',fit:'wide'};
const C06={model:'../characters/06/character.psd',fit:'xxwide'},C07={model:'../characters/07/character.psd',fit:'xxwide'};
const T={
 async '編號：01 到 07、10'(){await same('?host=01',C01);await same('?host=03',C03);await same('?host=04',C04);await same('?host=05',C05);await same('?host=06',C06);await same('?host=07',C07);await same('?host=02',C02);await same('?host=10',C10);await same('?obs=1&host=02',C02)},
 async '舊名稱 pinkhood、neko 指到同一份檔案'(){await same('?host=pinkhood',C02);await same('?host=neko',C10)},
 async '沒指定就是橘髮，而且不用讀清單'(){await same('',HAIR);await same('?host=',HAIR);assert.strictEqual((await open('')).asked.length,0)},
 async '不在清單的名稱用橘髮'(){for(const h of ['99','2','nobody','PINKHOOD','../characters/02/character.psd','constructor','__proto__'])await same('?host='+encodeURIComponent(h),HAIR)},
 async '清單讀不到或壞掉時用橘髮'(){await same('?host=02',HAIR,async()=>{throw Error('net')});await same('?host=02',HAIR,async()=>({ok:false,status:404}));await same('?host=02',HAIR,async()=>({ok:true,json:async()=>JSON.parse('[壞')}))},
 async '清單多一行就能用，不必改網頁'(){const more=[...list,{id:'77',name:'新角色',psd:'character.psd'}];await same('?host=77',{model:'../characters/77/character.psd',fit:''},async()=>({ok:true,json:async()=>more}))},
 async '清單每一行都寫對，檔案都在，沒有多的檔案'(){const names=[];
  for(const c of list){assert(/^\d\d$/.test(c.id),'編號要兩位數：'+c.id);assert(c.name,c.id+' 沒有名稱');assert(['wide','xwide','xxwide'].includes(c.fit),c.id+' 要寫 fit：wide（預設）、xwide 或 xxwide');assert(read('live.html').includes(`#host.${c.fit}{`),'live.html 沒有這種 fit 的樣式：'+c.fit);names.push(c.id,...(c.alias||[]));
   const want=['psd','art','idle','talk'].map(k=>{assert(/^[\w-]+\.\w+$/.test(c[k]||''),`${c.id} 的 ${k} 沒寫或檔名不對`);return c[k]});
   assert(c.psd.endsWith('.psd'));assert.deepStrictEqual(fs.readdirSync(path.join(DIR,c.id)).sort(),want.sort(),c.id+' 資料夾的檔案和清單不同')}
  assert.strictEqual(new Set(names).size,names.length,'編號或舊名稱重複');
  assert.deepStrictEqual(fs.readdirSync(DIR,{withFileTypes:true}).filter(d=>d.isDirectory()).map(d=>d.name).sort(),list.map(c=>c.id).sort(),'資料夾和清單對不上')},
 async '胸口擺動：清單裡每一位和之後加的都關掉，橘髮不變'(){
  for(const c of [...list,{id:'77',name:'新角色',psd:'character.psd'}])assert.strictEqual((await open('?host='+c.id,async()=>({ok:true,json:async()=>[...list,{id:'77',psd:'character.psd'}]}))).settings,STILL,c.id);
  for(const q of ['','?host=99'])assert.strictEqual((await open(q)).settings,null,q);
  // 用 rig 自己的程式讀這份設定：只改胸口，其他都等於預設值
  const RT=require(path.join(WEB,'rig/lib/runtime.js'));assert.strictEqual(RT.safeRelativePath(STILL,'.json'),STILL);
  const D={bust:2.5,physAmp:2,wind:1},out=RT.settings(JSON.parse(read('rig/'+STILL)),'任何角色',{bust:[0,4],physAmp:[0,5],wind:[0,3]},['a'],D,{anyModel:true});
  assert.deepStrictEqual(out.params,{...D,bust:0});assert.deepStrictEqual([out.auto,out.anchors],[{},{}]);assert(/[,{]bust:2\.5,/.test(read('rig/lib/app.js')),'rig 的預設值被改了')},
 async 'rig 只多放行 characters 的 psd'(){const m=read('rig/lib/app.js').match(/path=(\/\^.*?\$\/)\.test\(model\)/);assert(m,'rig 的路徑判斷不見了');const re=vm.runInNewContext(m[1]);
  assert(re.test(C02.model));for(const p of ['../server.py','../characters/../host.psd','../../x/y.psd','../characters/02/a.psd?x','http://x/characters/02/a.psd'])assert(!re.test(p),p)},
};
(async()=>{let bad=0;for(const[n,f]of Object.entries(T)){try{await f();console.log('ok  ',n)}catch(e){bad++;console.log('FAIL',n,'-',e.message.split('\n').slice(0,6).join(' '))}}process.exit(bad?1:0)})();
