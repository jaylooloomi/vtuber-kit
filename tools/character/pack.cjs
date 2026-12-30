// 把修好的圖層組回 PSD。用法：node pack.cjs neko.json <工作資料夾> <輸出.psd>
const fs = require('fs'), path = require('path');
const { pixels, read, write, trim, main } = require('./psd.cjs');
const N = 1024;
// rig 不認得眼睛圖層的 -l、-r 結尾，眼睛會不動而且不報錯
const eyeName = n => /^(eyewhite|irides|eyelash|eyebrow)-[lr]$/.test(n) ? n.replace(/-r$/, '-1').replace(/-l$/, '-2') : n;

function json(file, what) {
  if (!fs.existsSync(file)) throw Error(`找不到${what} ${file}`);
  try { return JSON.parse(fs.readFileSync(file, 'utf8')) } catch (e) { throw Error(`${what} ${file} 不是正確的 JSON：${e.message}`) }
}

main(() => {
  const [cfgFile, work, out] = process.argv.slice(2);
  if (!out) throw Error('用法：node pack.cjs <設定.json> <工作資料夾> <輸出.psd>');
  const cfg = json(cfgFile, '設定檔');
  const orderHere = fs.existsSync(path.join(work, 'order.json'));
  if (!('layers' in cfg)) throw Error(`設定檔 ${cfgFile} 漏了 layers：有角色專用程式就寫它輸出的順序檔（例如 "order.json"），沒有就寫 null`);
  if (cfg.layers === null && orderHere) throw Error(`工作資料夾有 order.json，但設定檔 ${cfgFile} 的 layers 是 null。要用就改成 "order.json"，不用就把那個檔移走`);
  if (cfg.layers !== null && (typeof cfg.layers !== 'string' || !cfg.layers)) throw Error('設定檔的 layers 要是順序檔的檔名或 null');

  function layer(name, file, box = [0, 0, N, N]) {
    if (!Array.isArray(box) || box.length !== 4 || !box.every(Number.isInteger) || box[0] < 0 || box[1] < 0 || box[2] > N || box[3] > N || box[2] <= box[0] || box[3] <= box[1]) throw Error(`圖層 ${name} 的範圍不對：${JSON.stringify(box)}，要是 [左, 上, 右, 下]，在 0 到 ${N} 之間`);
    const [left, top, right, bottom] = box, f = path.join(work, file + '.rgba');
    if (!fs.existsSync(f)) throw Error(`圖層 ${name} 的檔案不存在：${f}`);
    const data = new Uint8ClampedArray(fs.readFileSync(f)), want = (right - left) * (bottom - top) * 4;
    if (data.length !== want) throw Error(`圖層 ${name} 的大小不符：設定是 ${right - left}×${bottom - top}，要 ${want} 位元組，${f} 有 ${data.length}`);
    return { name, left, top, right, bottom, imageData: pixels(right - left, bottom - top, data) };
  }

  if (!fs.existsSync(path.join(work, 'host.psd'))) throw Error(`工作資料夾少了 host.psd（拆好的圖層）：${work}`);
  const psd = read(path.join(work, 'host.psd')), c = psd.children;
  const at = n => { const i = c.findIndex(l => l.name === n); if (i < 0) throw Error('host.psd 找不到圖層 ' + n); return i };
  if (cfg.layers) {
    // 圖層由角色專用程式（例如 pinkhood.py）重分，cfg.layers 是由後到前的順序檔
    const f = path.join(work, cfg.layers), order = json(f, '順序檔');
    if (!Array.isArray(order) || !order.length || !order.every(n => typeof n === 'string' && n)) throw Error(`順序檔 ${f} 要是圖層名稱的清單，例如 ["back hair", "face"]`);
    const twice = order.filter((n, i) => order.findIndex(m => eyeName(m) === eyeName(n)) !== i);
    if (twice.length) throw Error(`順序檔 ${f} 有重複的圖層：${twice.join('、')}`);
    c.splice(0, c.length, ...order.map(n => trim(n === 'mouth_open' ? layer(n, n, cfg.mouth_open) : layer(eyeName(n), n))));
  } else {
    for (const l of c) l.name = eyeName(l.name);
    c.splice(at('mouth'), 1, layer('mouth_close', 'mouth_close'), layer('mouth_open', 'mouth_open', cfg.mouth_open));
    if (cfg.back_hair) c[at('back hair')] = layer('back hair', 'back_hair');
    if (cfg.eyelids) c.splice(Math.max(at('eyelash-1'), at('eyelash-2')) + 1, 0, layer('eye_close-1', 'eye_close-1'), layer('eye_close-2', 'eye_close-2'));
    if (cfg.clip || cfg.bow_y) c[at('headwear')] = layer('headwear', 'headwear');
    if (cfg.clip) c.push(layer('headwear-2', 'clip'));
  }
  // 存檔後讀回來核對名稱、位置、大小
  const sig = l => [l.name, l.left, l.top, l.right, l.bottom].join();
  const want = c.map(sig);
  write(out, psd);
  const got = read(out).children.map(sig), bad = want.findIndex((s, i) => s !== got[i]);
  if (bad >= 0 || got.length !== want.length) throw Error(`存檔後讀回來不一樣：${want[bad] || want.length + ' 層'} / ${got[bad] || got.length + ' 層'}`);
  console.log(`${c.length} 層：${c.map(l => l.name).join('、')}`);
});
