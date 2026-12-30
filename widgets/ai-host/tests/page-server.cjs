// 測試用的假直播伺服器：網頁檔照給，語音、AI、留言、YouTube 都是假的，不連外面。
const http=require('http'),fs=require('fs'),path=require('path');
const WEB=path.join(__dirname,'..','web'),TYPE={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.json':'application/json','.png':'image/png','.webm':'video/webm'};
// 忽大忽小的單音，嘴巴才有得動
function tone(sec=2.4,rate=16000){const n=sec*rate|0,b=Buffer.alloc(44+n*2);b.write('RIFF',0);b.writeUInt32LE(36+n*2,4);b.write('WAVEfmt ',8);b.writeUInt32LE(16,16);b.writeUInt16LE(1,20);b.writeUInt16LE(1,22);b.writeUInt32LE(rate,24);b.writeUInt32LE(rate*2,28);b.writeUInt16LE(2,32);b.writeUInt16LE(16,34);b.write('data',36);b.writeUInt32LE(n*2,40);
 for(let i=0;i<n;i++)b.writeInt16LE(Math.sin(i/rate*2*Math.PI*220)*Math.max(0,Math.sin(i/rate*2*Math.PI*2.5))*11000|0,44+i*2);return b}
/** 真的角色檔，只拿掉指定的圖層；解析得開，但人是缺的 */
function without(buf,names){const A=require('../web/rig/lib/ag-psd.min.js');A.initializeCanvas(()=>{throw Error('no canvas')},(w,h)=>({width:w,height:h,data:new Uint8ClampedArray(w*h*4)}));
 const d=A.readPsd(buf.buffer.slice(buf.byteOffset,buf.byteOffset+buf.length),{useImageData:true,skipThumbnail:true}),n=d.children.length;
 d.children=d.children.filter(l=>!names.test(l.name));if(d.children.length===n)throw Error('沒有拿掉任何圖層');return Buffer.from(A.writePsd(d))}
/** fault(路徑)：回 'missing'、'broken'、'hang'，或 Buffer（改給這份）可以讓那個檔壞掉。thinks、says 記下網頁送來的東西。 */
function serve({fault=()=>null,answer=()=>({say:'好喔。',mood:'joy',to:''})}={}){
 const wav=tone(),log={thinks:[],says:[],youtube:0,comments:[],events:[]};
 const s=http.createServer((q,r)=>{const u=new URL(q.url,'http://x'),p=decodeURIComponent(u.pathname);
  const json=d=>{r.setHeader('Content-Type','application/json');r.end(JSON.stringify(d))};
  if(p==='/say'){log.says.push(u.searchParams.get('t'));r.setHeader('Content-Type','audio/wav');return r.end(wav)}
  if(p==='/comments')return json(log.comments.filter(c=>c.id>+u.searchParams.get('after')));
  if(q.method==='POST'){let b='';q.on('data',x=>b+=x);return q.on('end',()=>{if(p==='/think'){const d=JSON.parse(b);log.thinks.push(d);return json(answer(d))}if(p==='/event'){log.events.push(...JSON.parse(b).list.map(e=>e.what));return json({ok:true})}if(p==='/youtube')log.youtube++;json({text:'',on:false,got:0})})}
  if(p==='/youtube')return json({text:'',on:false,got:0});
  const f=path.join(WEB,p),bad=fault(p);if(bad==='hang')return;
  if(bad==='missing'||!f.startsWith(WEB+path.sep)||!fs.existsSync(f)||!fs.statSync(f).isFile()){r.statusCode=404;return r.end()}
  r.setHeader('Content-Type',TYPE[path.extname(f)]||'application/octet-stream');r.setHeader('Cache-Control','no-store');
  const b=Buffer.isBuffer(bad)?bad:fs.readFileSync(f);r.end(bad==='broken'?b.subarray(0,b.length>>2):b)});
 return new Promise(ok=>s.listen(0,'127.0.0.1',()=>ok({url:`http://127.0.0.1:${s.address().port}/`,log,close:()=>{s.closeAllConnections();s.close()}})))}
module.exports={serve,without,WEB};
