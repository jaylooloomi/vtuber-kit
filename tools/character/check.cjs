// 擺固定姿勢各截一張圖。先在 widgets/ai-host/web 執行 python -m http.server 8765 --bind 127.0.0.1
// 用法：node check.cjs 10 <輸出資料夾> [埠，預設 8765]（需要 playwright-core 和 Chrome）
const path = require('path');
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright-core');
const [host = '10', out = '.', port = '8765'] = process.argv.slice(2);
const still = { ax: 0, ay: 0, az: 0, ex: 0, eL: 1, eR: 1, mic: 0, micw: 0, mf: 0, br: 0 };
const poses = { idle: {}, closed: { eL: 0, eR: 0 }, half: { eL: .45, eR: .45 }, gaze: { ex: .9 }, talk: { mic: .9 }, left: { ax: -.8, az: -.4 }, right: { ax: .8, az: .4 } };
(async () => {
  const b = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const p = await b.newPage({ viewport: { width: 1280, height: 720 } });
    await p.goto(`http://127.0.0.1:${port}/character.html?${host.endsWith('.psd') ? 'model' : 'host'}=${host}`);
    const f = await (await p.$('#f')).contentFrame();
    await f.waitForFunction(() => window.Anime25D && Anime25D.state().layers > 0, null, { timeout: 45000 });
    await p.addStyleTag({ content: '#b{display:none}' });
    const shots = {};
    for (const k in poses) {
      await p.evaluate(v => { window.force = v }, { ...still, ...poses[k] });
      await p.waitForTimeout(1300);
      shots[k] = await p.screenshot({ path: path.join(out, k + '.png') });
    }
    const fps = await f.evaluate(() => new Promise(r => { let n = 0; const t = performance.now(); (function k() { n++; performance.now() - t > 3000 ? r(n / 3) : requestAnimationFrame(k) })() }));
    console.log('fps', Math.round(fps), '已截圖：' + Object.keys(shots).join('、'), '（請逐張看過）');
  } finally { await b.close() }
})().catch(e => { console.error(e.message); process.exit(1) });
