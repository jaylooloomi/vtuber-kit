// 由 tests/test_sub_timing.py 呼叫：node sub_scenario.js <player.js 路徑>
// 取出 player.js 的字幕與語音段落，用假時鐘、假 Audio 跑幾種情境，輸出 JSON。
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('  // ---- 字幕'), b = src.indexOf('  // ---- 遊戲');
const block = src.slice(a, b);

function world() {
  let t = 0; const timers = [];
  const cap = { textContent: '', on: false, classList: { add() { cap.on = true; }, remove() { cap.on = false; } } };
  const log = [];
  class FakeAudio {
    constructor() { this.readyState = 4; this.currentTime = 0; this.paused = true; W.audios.push(this); }
    play() { this.paused = false; return W.playResult(this); }
    pause() { this.paused = true; }
    load() {}
    fire(ev) { if (this['on' + ev]) this['on' + ev](); }
  }
  const W = {
    audios: [], log, cap, playResult: () => Promise.resolve(),
    now: () => t,
    advance(ms) { const end = t + ms; for (;;) { timers.sort((x, y) => x.at - y.at); const n = timers[0];
      if (!n || n.at > end) break; timers.shift(); t = n.at; n.fn(); } t = end; },
  };
  const ctx = {
    document: {}, performance: { now: () => t }, console,
    $: (id) => (id === 'cap' ? cap : { textContent: '' }),
    now: () => t / 1000,
    setTimeout: (fn, ms) => { const h = { at: t + (ms || 0), fn }; timers.push(h); return h; },
    clearTimeout: (h) => { const i = timers.indexOf(h); if (i >= 0) timers.splice(i, 1); },
    requestAnimationFrame: (fn) => ctx.setTimeout(fn, 16),
    getJSON: async () => [], post: (p, body) => { log.push({ t, ...body }); return Promise.resolve({}); },
    Audio: FakeAudio, Promise,
  };
  ctx.capTimer = 0; ctx.talkUntil = 0; ctx.mood = 'calm'; ctx.moodAt = 0;
  vm.createContext(ctx);
  vm.runInContext('var capTimer=0,talkUntil=0,mood="calm",moodAt=0;' + block +
    ';this.queueSub=queueSub;this.stopVoice=stopVoice;this.voiceCache=voiceCache;', ctx);
  W.ctx = ctx; return W;
}
const tick = () => new Promise((r) => setImmediate(r));
const phases = (W, name) => W.log.filter((x) => x.name === name).map((x) => [x.phase, x.t]);

(async () => {
  const out = {};
  { // 1. 聲音 400 ms 後才開始：字幕等到 playing 才出現
    const W = world(); W.ctx.queueSub({ text: '一', voice: 'a.mp3' }); await tick();
    W.advance(399); const before = W.cap.on;
    W.audios[0].fire('playing'); const after = W.cap.on;
    out.delayed = { before, after, text: W.cap.textContent, phases: phases(W, 'a.mp3') };
  }
  { // 2. play() 被擋：字幕立刻出現
    const W = world(); W.playResult = () => Promise.reject(new Error('blocked'));
    W.ctx.queueSub({ text: '二', voice: 'b.mp3' }); await tick(); await tick();
    out.blocked = { on: W.cap.on, phases: phases(W, 'b.mp3') };
  }
  { // 3. 沒有語音檔：字幕立刻出現
    const W = world(); W.ctx.queueSub({ text: '三' });
    out.novoice = { on: W.cap.on, text: W.cap.textContent };
  }
  { // 4. playing 一直沒來：1.5 秒後照樣顯示字幕
    const W = world(); W.ctx.queueSub({ text: '四', voice: 'd.mp3' }); await tick();
    W.advance(1499); const before = W.cap.on; W.advance(2); out.timeout = { before, after: W.cap.on };
  }
  { // 5. 等聲音時被清掉：之後不會冒出字幕
    const W = world(); W.ctx.queueSub({ text: '五', voice: 'e.mp3' }); await tick();
    W.advance(200); W.ctx.stopVoice(); W.advance(3000);
    W.audios[0].fire('playing'); out.cleared = { on: W.cap.on };
  }
  { // 6. 第二句排隊：第一句播完才換字幕
    const W = world(); W.ctx.queueSub({ text: 'A', voice: 'x.mp3' }); W.ctx.queueSub({ text: 'B', voice: 'y.mp3' }); await tick();
    W.audios[0].fire('playing'); const first = W.cap.textContent;
    W.audios[0].fire('ended'); await tick(); const mid = W.cap.textContent;
    W.audios[W.audios.length - 1].fire('playing'); out.queue = { first, mid, last: W.cap.textContent };
  }
  console.log(JSON.stringify(out));
})();
