// 縮小角色 psd：裁掉每層空白、清掉透明處看不見的顏色，再用 rig 自己的程式確認縮小前後的貼圖和骨架完全相同。
// 用法：node shrink.cjs <角色.psd> <輸出.psd>
const fs = require('fs'), path = require('path');
const { read, write, trim, rigOf, diff, main } = require('./psd.cjs');
main(() => {
  const [src, out] = process.argv.slice(2);
  if (!out) throw Error('用法：node shrink.cjs <角色.psd> <輸出.psd>');
  if (path.resolve(src) === path.resolve(out)) throw Error('輸出要另存成不同的檔案');
  const psd = read(src);
  psd.children = psd.children.map(trim);
  write(out, psd);
  const a = rigOf(src), b = rigOf(out), d = diff(a, b);
  if (d) { fs.unlinkSync(out); throw Error('縮小後 rig 讀到的內容不同，沒有存檔：' + d) }
  const mb = f => (fs.statSync(f).size / 1e6).toFixed(2) + ' MB';
  console.log(`${b.rig.layers.length} 層，貼圖和骨架完全相同；${mb(src)} → ${mb(out)}`);
});
