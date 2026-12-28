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
for (const l of c) if (/^(eyewhite|irides|eyelash|eyebrow)-[lr]$/.test(l.name)) l.name = l.name.replace(/-r$/, '-1').replace(/-l$/, '-2');
c.splice(at('mouth'), 1, layer('mouth_close', 'mouth_close'), layer('mouth_open', 'mouth_open', cfg.mouth_open));
if (cfg.back_hair) c[at('back hair')] = layer('back hair', 'back_hair');
if (cfg.eyelids) c.splice(Math.max(at('eyelash-1'), at('eyelash-2')) + 1, 0, layer('eye_close-1', 'eye_close-1'), layer('eye_close-2', 'eye_close-2'));
if (cfg.clip || cfg.bow_y) c[at('headwear')] = layer('headwear', 'headwear');
if (cfg.clip) c.push(layer('headwear-2', 'clip'));
fs.writeFileSync(out, Buffer.from(A.writePsd(psd, { generateThumbnail: false })));
console.log(c.map(l => l.name).join('、'));
