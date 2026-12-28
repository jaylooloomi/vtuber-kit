// pack.cjs、cleanwhite.cjs、shrink.cjs 共用：讀寫 PSD、裁掉圖層空白、用 rig 自己的程式比對兩份角色檔
const fs = require('fs'), path = require('path');
const LIB = path.join(__dirname, '../../widgets/ai-host/web/rig/lib');
const g = require(path.join(LIB, 'ag-psd.min.js'));
const A = g.readPsd ? g : globalThis.agPsd;
const pixels = (width, height, data) => ({ width, height, data });
A.initializeCanvas(() => { throw Error('不需要 canvas') }, (w, h) => pixels(w, h, new Uint8ClampedArray(w * h * 4)));
const read = f => A.readPsd(fs.readFileSync(f), { useImageData: true, skipThumbnail: true, skipCompositeImageData: true });
const write = (f, psd) => fs.writeFileSync(f, Buffer.from(A.writePsd(psd, { generateThumbnail: false })));

// 裁到有內容的範圍、清掉透明處看不見的顏色：畫面一樣，檔案小很多
function trim(l) {
  const { width: w, height: h, data: d } = l.imageData;
  let x0 = w, y0 = h, x1 = 0, y1 = 0;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (d[(y * w + x) * 4 + 3]) { x0 = Math.min(x0, x); x1 = Math.max(x1, x + 1); y0 = Math.min(y0, y); y1 = Math.max(y1, y + 1) }
  if (x1 <= x0) throw Error('圖層是空的 ' + l.name);
  const o = new Uint8ClampedArray((x1 - x0) * (y1 - y0) * 4);
  for (let y = y0, i = 0; y < y1; y++) for (let x = x0; x < x1; x++, i += 4) { const k = (y * w + x) * 4; if (d[k + 3]) o.set(d.subarray(k, k + 4), i) }
  return { name: l.name, left: l.left + x0, top: l.top + y0, right: l.left + x1, bottom: l.top + y1, imageData: pixels(x1 - x0, y1 - y0, o) };
}

// 跟直播頁一樣的步驟（rig/lib/psd-worker.js）算出貼圖和骨架。
// renderer.js 上傳貼圖時會先乘上透明度，完全透明處的顏色不會進到畫面，比對前先歸零。
function rigOf(f) {
  const R = require(path.join(LIB, 'rigger.js')), psd = read(f), pre = R.cleanPsdLayers(psd);
  const rig = R.buildRig(psd, {});
  for (const { img: { data: d } } of rig.layers) for (let i = 0; i < d.length; i += 4) if (!d[i + 3]) d[i] = d[i + 1] = d[i + 2] = 0;
  return { pre, rig };
}
// 回傳第一個不同的位置；完全相同回傳 null
function diff(a, b, at = '') {
  if (Object.is(a, b)) return null;
  if (typeof a !== 'object' || typeof b !== 'object' || !a || !b) return at + '：' + String(a).slice(0, 40) + ' / ' + String(b).slice(0, 40);
  if (ArrayBuffer.isView(a)) return a.constructor === b.constructor && !Buffer.compare(Buffer.from(a.buffer, a.byteOffset, a.byteLength), Buffer.from(b.buffer, b.byteOffset, b.byteLength)) ? null : at;
  const k = Object.keys(a); if (k.join() !== Object.keys(b).join()) return at + ' 欄位不同';
  for (const x of k) { const r = diff(a[x], b[x], at + '/' + x); if (r) return r }
  return null;
}
// 指令列工具用：錯誤只印一行看得懂的話，不印程式堆疊
const main = f => { try { f() } catch (e) { console.error('錯誤：' + e.message); process.exitCode = 1 } };
module.exports = { pixels, read, write, trim, rigOf, diff, main };
