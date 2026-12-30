// 開賽等待與作廢（web/playstate.js）的行為測試（由 tests/test_playstate.py 呼叫：node playstate_scenario.js <playstate.js 路徑>）。
// 假的計時器與開關：輸出每個情境的結果（ok 或失敗原因）。
const path = require('path');
const assert = require('assert');
global.window = {};
require(path.resolve(process.argv[2]));
const P = global.window.OfflinePlayState;

function world() {
  let timers = [];
  let id = 0;
  let begins = 0;
  let blocked = false;
  const deps = {
    setTimer: (fn, ms) => { const t = { id: ++id, fn, ms }; timers.push(t); return t.id; },
    clearTimer: (tid) => { timers = timers.filter((t) => t.id !== tid); },
    begin: () => { begins += 1; },
    blocked: () => blocked,
  };
  const ps = P.create(deps);
  return {
    ps,
    begins: () => begins,
    pending: () => timers.length,
    // 模擬 700 毫秒到：觸發所有計時器
    fire: () => { const ts = timers; timers = []; ts.forEach((t) => t.fn()); },
    setBlocked: (b) => { blocked = b; },
  };
}

const cases = {
  '沒有重開時，開賽在 700 毫秒後開始一次': () => {
    const w = world();
    w.ps.request();
    assert.strictEqual(w.begins(), 0);
    w.fire();
    assert.strictEqual(w.begins(), 1);
  },
  '重開還沒完成時先等，放行後才開賽': () => {
    const w = world();
    w.setBlocked(true);
    w.ps.request();
    assert.strictEqual(w.pending(), 0);
    w.setBlocked(false);
    w.ps.ready();
    w.fire();
    assert.strictEqual(w.begins(), 1);
  },
  '已排好 700 毫秒時遇到新的重開：begin 不執行，放行後才開': () => {
    const w = world();
    w.ps.request();
    w.setBlocked(true);
    w.fire();
    assert.strictEqual(w.begins(), 0);
    w.setBlocked(false);
    w.ps.ready();
    w.fire();
    assert.strictEqual(w.begins(), 1);
  },
  '新的 reload_game 作廢等待中的開賽': () => {
    const w = world();
    w.setBlocked(true);
    w.ps.request();
    w.ps.newReload();
    w.setBlocked(false);
    w.ps.ready();
    w.fire();
    assert.strictEqual(w.begins(), 0);
  },
  '已排好的 begin 會被新的 reload_game 作廢': () => {
    const w = world();
    w.ps.request();
    w.ps.newReload();
    w.fire();
    assert.strictEqual(w.begins(), 0);
  },
  '緊急停止作廢等待與已排好的 begin，之後不再開賽': () => {
    const w = world();
    w.setBlocked(true);
    w.ps.request();
    w.ps.close();
    w.setBlocked(false);
    w.ps.ready();
    w.ps.request();
    w.fire();
    assert.strictEqual(w.begins(), 0);
  },
  '已排好 700 毫秒時緊急停止：不開賽': () => {
    const w = world();
    w.ps.request();
    w.ps.close();
    w.fire();
    assert.strictEqual(w.begins(), 0);
  },
  '切到備援或安全畫面（cancel）作廢等待中的開賽': () => {
    const w = world();
    w.setBlocked(true);
    w.ps.request();
    w.ps.cancel();
    w.setBlocked(false);
    w.ps.ready();
    w.fire();
    assert.strictEqual(w.begins(), 0);
  },
  '已排好的 begin 被備援或安全畫面作廢': () => {
    const w = world();
    w.ps.request();
    w.ps.cancel();
    w.fire();
    assert.strictEqual(w.begins(), 0);
  },
  '導播接手（cancel）作廢等待中的開賽': () => {
    const w = world();
    w.setBlocked(true);
    w.ps.request();
    w.ps.cancel();
    w.setBlocked(false);
    w.ps.ready();
    w.fire();
    assert.strictEqual(w.begins(), 0);
  },
  '重開失敗後，晚到的載入不開賽；新的 reload_game 才解除': () => {
    const w = world();
    w.setBlocked(true);
    w.ps.request();
    w.ps.failed();
    w.setBlocked(false);
    w.ps.ready();
    w.ps.request();              // 失敗後的 start_match 也不開
    w.fire();
    assert.strictEqual(w.begins(), 0);
    w.ps.newReload();
    w.ps.request();
    w.fire();
    assert.strictEqual(w.begins(), 1);
  },
  '沒有等待中的開賽時，放行不會開賽': () => {
    const w = world();
    w.ps.ready();
    w.fire();
    assert.strictEqual(w.begins(), 0);
  },
  '開賽只觸發一次：同一個等待放行兩次不重複開': () => {
    const w = world();
    w.setBlocked(true);
    w.ps.request();
    w.setBlocked(false);
    w.ps.ready();
    w.ps.ready();
    w.fire();
    assert.strictEqual(w.begins(), 1);
  },
};

const res = {};
for (const [name, fn] of Object.entries(cases)) {
  try { fn(); res[name] = 'ok'; } catch (e) { res[name] = String(e && e.message || e); }
}
process.stdout.write(JSON.stringify(res));
process.exitCode = Object.values(res).every((v) => v === 'ok') ? 0 : 1;
