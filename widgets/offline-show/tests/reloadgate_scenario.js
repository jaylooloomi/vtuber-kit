// 重新載入說話閘門的行為測試（由 tests/test_reloadgate.py 呼叫：node reloadgate_scenario.js <reloadgate.js 路徑>）。
// 假的時鐘、計時器與 rAF（rAF 時間戳以毫秒計）。輸出每個情境的結果（ok 或失敗原因）。
const path = require('path');
const assert = require('assert');
global.window = {};
require(path.resolve(process.argv[2]));
const G = global.window.OfflineReloadGate;

function world() {
  let clock = 100;           // 秒
  let id = 0;
  let timers = [];
  let frames = [];           // rAF 回呼
  let speakingOn = false;
  const log = [];
  const deps = {
    now: () => clock,
    raf: (cb) => frames.push(cb),
    later: (fn, ms) => { const t = { id: ++id, at: clock + ms / 1000, fn }; timers.push(t); return t.id; },
    clear: (tid) => { timers = timers.filter((t) => t.id !== tid); },
    speaking: () => speakingOn,
    clearCaption: () => log.push(['clearCaption', clock]),
    swap: (seq, fail) => log.push(['swap', clock, seq, !!fail]),
    onPhase: (seq, p) => log.push(['phase', clock, seq, p]),
    onRelease: (seq, reason) => log.push(['release', clock, seq, reason]),
  };
  const gate = G.create(deps);
  // 把時間推進 s 秒：依序觸發計時器
  const advance = (s) => {
    const end = clock + s;
    for (;;) {
      timers.sort((a, b) => a.at - b.at);
      const t = timers[0];
      if (!t || t.at > end) break;
      timers.shift();
      clock = t.at;
      t.fn();
    }
    clock = end;
  };
  // 推進一格 rAF（ts 毫秒）：呼叫目前排隊的 rAF 回呼
  const frame = (tsMs) => {
    const q = frames; frames = [];
    q.forEach((cb) => cb(tsMs));
  };
  // 每 16 毫秒送一格 rAF 地推進（清字幕後的等待需要畫格）
  const pump = (s) => {
    const end = clock + s;
    while (clock + 0.016 <= end) { advance(0.016); frame(clock * 1000); }
    advance(end - clock);
  };
  return { gate, log, advance, pump, frame, setSpeaking: (v) => { speakingOn = v; }, clock: () => clock, deps };
}
const names = (log) => log.map((x) => x[0] + (x[3] ? ':' + x[3] : ''));
const cases = {};

// 1. 還在說話：等講完才換 iframe；換前先收字幕
cases.waits_for_speech_then_swaps = () => {
  const w = world();
  w.setSpeaking(true);
  w.gate.start(7, false);
  assert.ok(w.gate.holding());
  w.advance(2);
  assert.deepStrictEqual(w.log.filter((x) => x[0] === 'swap'), []);
  w.setSpeaking(false);
  w.pump(0.3);
  const sw = w.log.find((x) => x[0] === 'swap');
  assert.ok(sw, 'swap after speech');
  const cc = w.log.find((x) => x[0] === 'clearCaption');
  assert.ok(cc && cc[1] <= sw[1], 'caption cleared before swap');
  assert.ok(sw[1] - 102 < 0.35, 'swap soon after speech ends (clear wait included)');
  return 'ok';
};

// 1b. 清字幕後先等畫面真的畫掉：不到 3 格或不到 150 毫秒都不換 iframe
cases.swap_waits_for_caption_paint = () => {
  const w = world();
  w.gate.start(5, false);          // 不在說話：馬上進入清字幕
  w.advance(0.05);
  assert.ok(!w.log.some((x) => x[0] === 'swap'), 'no swap before paint');
  w.frame(1000); w.frame(1016);    // 只有 2 格
  w.advance(0.2);
  assert.ok(!w.log.some((x) => x[0] === 'swap'), 'no swap with only 2 frames');
  w.frame(1032);                    // 第 3 格，而且已超過 150 毫秒
  const sw = w.log.find((x) => x[0] === 'swap');
  assert.ok(sw, 'swap after 3 frames and 150 ms');
  const cc = w.log.find((x) => x[0] === 'clearCaption');
  assert.ok(sw[1] - cc[1] >= 0.15 - 1e-9, 'at least 150 ms after caption clear');
  return 'ok';
};

// 2. 一直在說話：最多等 6 秒就換
cases.speech_wait_capped_at_6s = () => {
  const w = world();
  w.setSpeaking(true);
  w.gate.start(8, false);
  w.pump(6.5);
  const sw = w.log.find((x) => x[0] === 'swap');
  assert.ok(sw, 'swap after cap');
  assert.ok(sw[1] - 100 <= 6.4 && sw[1] - 100 >= 5.9, 'swap near 6s (+clear wait): ' + (sw[1] - 100));
  return 'ok';
};

// 3. 載入成功、畫面順暢：連續 3 格 <50 毫秒後放行
cases.smooth_after_load_releases = () => {
  const w = world();
  w.gate.start(9, false);
  w.pump(0.3);
  assert.ok(w.log.some((x) => x[0] === 'swap'));
  w.advance(1);                          // 載入中
  assert.ok(w.gate.holding());
  w.gate.loaded(9);
  w.frame(1000);                         // 基準
  w.frame(1016);
  w.frame(1032);
  w.frame(1048);
  assert.ok(!w.gate.holding(), 'released after 3 smooth gaps');
  const rel = w.log.find((x) => x[0] === 'release');
  assert.strictEqual(rel[3], 'smooth');
  return 'ok';
};

// 4. 載入後又有 172 毫秒卡頓：卡頓後要再連續 3 格順暢才放行（不能一收到回執就放行）
cases.hiccup_after_load_delays_release = () => {
  const w = world();
  w.gate.start(10, false);
  w.pump(0.3);
  w.gate.loaded(10);
  w.frame(1000);
  w.frame(1016);
  w.frame(1188);                         // 172 毫秒
  assert.ok(w.gate.holding(), 'still holding after hiccup');
  w.frame(1204); w.frame(1220);
  assert.ok(w.gate.holding(), 'two smooth gaps not enough');
  w.frame(1236);
  assert.ok(!w.gate.holding(), 'released after 3 smooth gaps post hiccup');
  return 'ok';
};

// 5. 載入後一直卡：最多再等 1 秒就放行
cases.settle_capped_at_1s = () => {
  const w = world();
  w.gate.start(11, false);
  w.pump(0.3);
  w.gate.loaded(11);
  let t = 1000;
  for (let i = 0; i < 20; i++) { w.frame(t); t += 200; w.advance(0.2); }
  assert.ok(!w.gate.holding(), 'released by settle cap');
  const rel = w.log.find((x) => x[0] === 'release');
  assert.strictEqual(rel[3], 'settle_timeout');
  return 'ok';
};

// 6. 載入一直沒有回應：換 iframe 後 3 秒就放行，主持人可以說話
cases.no_load_response_releases_at_3s = () => {
  const w = world();
  w.gate.start(12, false);
  w.pump(0.3);
  const swapAt = w.log.find((x) => x[0] === 'swap')[1];
  w.advance(2.4);
  assert.ok(w.gate.holding(), 'still holding at 2.5s');
  w.advance(0.7);
  assert.ok(!w.gate.holding(), 'released after 3s');
  const rel = w.log.find((x) => x[0] === 'release');
  assert.strictEqual(rel[3], 'load_timeout');
  assert.ok(rel[1] - swapAt <= 3.05 && rel[1] - swapAt >= 2.95);
  return 'ok';
};

// 7. 接手或停止：cancel 立刻放行，不等語音，不留暫停狀態
cases.cancel_releases_immediately_even_while_speaking = () => {
  const w = world();
  w.setSpeaking(true);
  w.gate.start(13, false);
  w.advance(1);
  assert.ok(w.gate.holding());
  assert.ok(w.gate.cancel('take'));
  assert.ok(!w.gate.holding());
  w.setSpeaking(false);
  w.advance(10);
  assert.deepStrictEqual(w.log.filter((x) => x[0] === 'swap'), [], 'no swap after cancel');
  assert.ok(!w.gate.cancel('again'), 'second cancel is a no-op');
  return 'ok';
};

// 8. 連續重開兩次：舊的計時器與回執全部失效，只有新的一次會放行
cases.double_reload_uses_latest_only = () => {
  const w = world();
  w.setSpeaking(true);
  w.gate.start(20, false);
  w.advance(1);
  w.gate.start(21, true);                // 第二次取代第一次
  w.setSpeaking(false);
  w.pump(0.3);
  const swaps = w.log.filter((x) => x[0] === 'swap');
  assert.strictEqual(swaps.length, 1, 'one swap only');
  assert.strictEqual(swaps[0][2], 21);
  assert.strictEqual(swaps[0][3], true, 'fail flag carried');
  assert.strictEqual(w.gate.loaded(20), false, 'old seq ignored');
  assert.ok(w.gate.holding());
  assert.strictEqual(w.gate.loaded(21), true);
  w.frame(1000); w.frame(1016); w.frame(1032); w.frame(1048);
  assert.ok(!w.gate.holding());
  // 舊的計時器不會再放行或再換
  w.advance(10);
  assert.strictEqual(w.log.filter((x) => x[0] === 'swap').length, 1);
  assert.strictEqual(w.log.filter((x) => x[0] === 'release').length, 1, 'released exactly once');
  return 'ok';
};

// 9. 放行後沒有殘留：之後的 loaded、cancel 都是 no-op，也不會再有 swap
cases.no_residue_after_release = () => {
  const w = world();
  w.gate.start(30, false);
  w.pump(0.3);
  w.gate.loaded(30);
  w.frame(1000); w.frame(1016); w.frame(1032); w.frame(1048);
  assert.ok(!w.gate.holding());
  assert.strictEqual(w.gate.loaded(30), false);
  assert.strictEqual(w.gate.cancel('x'), false);
  assert.strictEqual(w.gate.current(), null);
  return 'ok';
};

// 10. 每次閘門的階段順序：speech → loading → settle → release
cases.phase_order = () => {
  const w = world();
  w.gate.start(40, false);
  w.pump(0.3);
  w.gate.loaded(40);
  w.frame(1000); w.frame(1016); w.frame(1032); w.frame(1048);
  const ph = w.log.filter((x) => x[0] === 'phase' || x[0] === 'release').map((x) => (x[0] === 'release' ? 'release' : x[3]));
  assert.deepStrictEqual(ph, ['speech', 'clear', 'loading', 'settle', 'release']);
  return 'ok';
};

const out = {};
for (const [k, f] of Object.entries(cases)) {
  try { out[k] = f(); } catch (e) { out[k] = 'FAIL: ' + e.message; }
}
process.stdout.write(JSON.stringify(out));
process.exit(Object.values(out).every((v) => v === 'ok') ? 0 : 1);
