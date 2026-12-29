// 遊戲前進計數（web/gameprogress.js）的行為測試（由 tests/test_gameprogress.py 呼叫：node gameprogress_scenario.js <gameprogress.js 路徑>）。
// 用假的遊戲主迴圈：每格依序 update → render，與 snake.html 的 Fh 相同順序。輸出每個情境的結果（ok 或失敗原因）。
const path = require('path');
const assert = require('assert');
global.window = {};
require(path.resolve(process.argv[2]));
const GP = global.window.OfflineGameProgress;

// 一格：update 丟例外就不會跑 render（與真的迴圈相同，例外會中止這一格的 rAF 回呼）
function makeLoop(opts) {
  const o = Object.assign({ lost: false, updateThrows: false, renderThrows: false, updateRet: true }, opts || {});
  const prog = GP.create({ contextLost: () => o.lost });
  const game = {
    update() { if (o.updateThrows) throw new Error('boom: update'); return o.updateRet; },
    render() { if (o.renderThrows) throw new Error('boom: render'); },
  };
  game.update = prog.wrapUpdate(game.update);
  game.render = prog.wrapRender(game.render);
  const frame = () => {
    const r = game.update();    // 丟例外時這裡就離開，不會跑 render
    game.render();
    return r;
  };
  return { prog, frame, opts: o };
}
function runFrames(loop, n) {
  let thrown = 0;
  for (let i = 0; i < n; i++) {
    try { loop.frame(); } catch (e) { thrown += 1; }
  }
  return thrown;
}

const cases = {
  '正常一格：update 與 render 都跑完才前進一次': () => {
    const L = makeLoop();
    runFrames(L, 10);
    assert.strictEqual(L.prog.count(), 10);
  },
  'update 丟例外：不前進，且 render 不會替它計數': () => {
    const L = makeLoop({ updateThrows: true });
    const thrown = runFrames(L, 5);
    assert.strictEqual(thrown, 5);
    assert.strictEqual(L.prog.count(), 0);
  },
  'render 丟例外：這一格不前進': () => {
    const L = makeLoop({ renderThrows: true });
    const thrown = runFrames(L, 5);
    assert.strictEqual(thrown, 5);
    assert.strictEqual(L.prog.count(), 0);
  },
  'WebGL context 遺失：update 與 render 都跑完也不前進': () => {
    const L = makeLoop({ lost: true });
    runFrames(L, 5);
    assert.strictEqual(L.prog.count(), 0);
  },
  'context 恢復後才重新前進': () => {
    const L = makeLoop({ lost: true });
    runFrames(L, 3);
    L.opts.lost = false;
    runFrames(L, 4);
    assert.strictEqual(L.prog.count(), 4);
  },
  '倒數與結算：update 照跑、render 照跑，計數照常前進（不誤判成卡住）': () => {
    const L = makeLoop();
    runFrames(L, 90);            // 例如倒數三秒（約 90 格）
    assert.strictEqual(L.prog.count(), 90);
  },
  '暫停或凍住：update 回傳 false（這格沒跑），render 不算前進': () => {
    const L = makeLoop({ updateRet: false });
    runFrames(L, 6);
    assert.strictEqual(L.prog.count(), 0);
  },
  '凍住後恢復：只有真的跑過的格才前進': () => {
    const L = makeLoop({ updateRet: false });
    runFrames(L, 4);
    L.opts.updateRet = true;
    runFrames(L, 3);
    assert.strictEqual(L.prog.count(), 3);
  },
  'render 沒有跟著 update 執行（例如另一個 render）：不替它計數': () => {
    const prog = GP.create({ contextLost: () => false });
    const render = prog.wrapRender(() => {});
    render();                    // 沒有先 update：不算
    assert.strictEqual(prog.count(), 0);
  },
  'update 之後 render 只計一次：同一格重複呼叫 render 不重複計數': () => {
    const prog = GP.create({ contextLost: () => false });
    const upd = prog.wrapUpdate(() => true);
    const render = prog.wrapRender(() => {});
    upd(); render(); render();
    assert.strictEqual(prog.count(), 1);
  },
  '未知的 context 狀態（deps 沒有 contextLost）：照常前進': () => {
    const prog = GP.create({});
    const upd = prog.wrapUpdate(() => true);
    const render = prog.wrapRender(() => {});
    upd(); render();
    assert.strictEqual(prog.count(), 1);
  },
};

const res = {};
for (const [name, fn] of Object.entries(cases)) {
  try { fn(); res[name] = 'ok'; } catch (e) { res[name] = String(e && e.message || e); }
}
process.stdout.write(JSON.stringify(res));
process.exitCode = Object.values(res).every((v) => v === 'ok') ? 0 : 1;
