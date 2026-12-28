// 把修好的圖層組回 PSD。用法：node pack.cjs neko.json <工作資料夾> <輸出.psd>
const fs = require('fs'), path = require('path');
const g = require('../../widgets/ai-host/web/rig/lib/ag-psd.min.js');
const A = g.readPsd ? g : globalThis.agPsd;
const [cfgFile, work, out] = process.argv.slice(2);
const cfg = JSON.parse(fs.readFileSync(cfgFile, 'utf8'));
const pixels = (width, height, data) => ({ width, height, data });
(g.initializeCanvas || A.initializeCanvas)(() => { throw Error('不需要 canvas') }, (w, h) => pixels(w, h, new Uint8ClampedArray(w * h * 4)));
const psd = A.readPsd(fs.readFileSync(path.join(work, 'host.psd')), { useImageData: true, skipThumbnail: true, skipCompositeImageData: true });
const layer = (name, file, [left, top, right, bottom] = [0, 0, 1024, 1024]) => ({
  name, left, top, right, bottom,
  imageData: pixels(right - left, bottom - top, new Uint8ClampedArray(fs.readFileSync(path.join(work, file + '.rgba')))),
});
const c = psd.children;
const at = n => { const i = c.findIndex(l => l.name === n); if (i < 0) throw Error('找不到圖層 ' + n); return i };
// rig 不認得眼睛圖層的 -l、-r 結尾，眼睛會不動而且不報錯
const eyeName = n => /^(eyewhite|irides|eyelash|eyebrow)-[lr]$/.test(n) ? n.replace(/-r$/, '-1').replace(/-l$/, '-2') : n;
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
if (cfg.layers) {
  // 圖層由角色專用程式（例如 pinkhood.py）重分，cfg.layers 是由後到前的順序檔
  const order = JSON.parse(fs.readFileSync(path.join(work, cfg.layers), 'utf8'));
  c.splice(0, c.length, ...order.map(n => trim(n === 'mouth_open' ? layer(n, n, cfg.mouth_open) : layer(eyeName(n), n))));
} else {
  for (const l of c) l.name = eyeName(l.name);
  c.splice(at('mouth'), 1, layer('mouth_close', 'mouth_close'), layer('mouth_open', 'mouth_open', cfg.mouth_open));
  if (cfg.back_hair) c[at('back hair')] = layer('back hair', 'back_hair');
  if (cfg.eyelids) c.splice(Math.max(at('eyelash-1'), at('eyelash-2')) + 1, 0, layer('eye_close-1', 'eye_close-1'), layer('eye_close-2', 'eye_close-2'));
  if (cfg.clip || cfg.bow_y) c[at('headwear')] = layer('headwear', 'headwear');
  if (cfg.clip) c.push(layer('headwear-2', 'clip'));
}
fs.writeFileSync(out, Buffer.from(A.writePsd(psd, { generateThumbnail: false })));
console.log(c.map(l => l.name).join('、'));
