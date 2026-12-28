// 清掉眼白圖層裡的虹膜舊輪廓；不清的話，眼睛看旁邊時眼白上會有一條細虛線。
// 用法：node cleanwhite.cjs <角色.psd> <輸出.psd>
const path = require('path');
const { read, write, main } = require('./psd.cjs');
main(() => {
  const [src, out] = process.argv.slice(2);
  if (!out) throw Error('用法：node cleanwhite.cjs <角色.psd> <輸出.psd>');
  if (path.resolve(src) === path.resolve(out)) throw Error('輸出要另存成不同的檔案');
  const psd = read(src), whites = psd.children.filter(l => /^eyewhite/.test(l.name)), R = 6;
  if (!whites.length) throw Error('找不到 eyewhite 圖層');
  for (const l of whites) {
    const { width: w, height: h, data: d } = l.imageData; let n = 0;
    for (let round = 0; round < 2; round++) {
      const s = new Uint8ClampedArray(d), lum = i => (s[i] + s[i + 1] + s[i + 2]) / 3, bad = new Uint8Array(w * h), ref = new Map();
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        const i = (y * w + x) * 4; if (s[i + 3] < 128) continue;
        const v = [];
        for (let b = -R; b <= R; b += 2) for (let a = -R; a <= R; a += 2) {
          const X = x + a, Y = y + b, k = (Y * w + X) * 4;
          if (X >= 0 && Y >= 0 && X < w && Y < h && s[k + 3] >= 128) v.push(k);
        }
        v.sort((p, q) => lum(p) - lum(q));
        const m = v[Math.floor(v.length * .6)]; ref.set(y * w + x, m);
        if (lum(m) - lum(i) > 12) bad[y * w + x] = 1;   // 比附近的眼白暗，是舊輪廓
      }
      for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) {
        const p = y * w + x; if (!ref.has(p)) continue;
        if (bad[p] || bad[p - 1] || bad[p + 1] || bad[p - w] || bad[p + w]) { const m = ref.get(p); for (let c = 0; c < 3; c++) d[p * 4 + c] = s[m + c]; n++ }
      }
    }
    console.log(l.name, '改了', n, '像素');
  }
  write(out, psd);
});
