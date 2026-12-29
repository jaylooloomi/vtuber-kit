// 播出頁接線的行為測試（由 tests/test_page_player.py 呼叫：node player_scenario.js <web 資料夾>）。
// 用 vm 跑真的 web/*.js 與 player.js，配假的 DOM、時鐘、伺服器與頻道；不開瀏覽器。輸出每個情境的結果（ok 或失敗原因）。
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');
const WEB = path.resolve(process.argv[2]);
const MODS = ['lead.js', 'warmup.js', 'subaudio.js', 'reloadgate.js', 'gameprogress.js', 'playstate.js', 'player.js'];

const flush = async () => { for (let i = 0; i < 40; i++) await Promise.resolve(); };

// 一台假電腦：同一個時鐘、同一個伺服器、同一個表情頻道，可以開好幾頁
function world() {
  const w = { t: 0, timers: [], id: 0, owner: null, directives: [], posts: [], face: [], channels: 0, voices: [], phase: 'running' };
  w.later = (f, ms, every) => { const x = { id: ++w.id, f, at: w.t + (ms || 0), every: every ? ms : 0 }; w.timers.push(x); return x.id; };
  w.clear = (id) => { w.timers = w.timers.filter((x) => x.id !== id); };
  w.run = async (ms) => {
    const end = w.t + ms;
    for (;;) {
      const x = w.timers.filter((y) => y.at <= end).sort((a, b) => a.at - b.at || a.id - b.id)[0];
      if (!x) break;
      w.t = Math.max(w.t, x.at);
      if (x.every) x.at = w.t + x.every; else w.clear(x.id);
      x.f();
      await flush();
    }
    w.t = end;
  };
  w.serve = (url, opt) => {
    const u = new URL(url, 'http://x');
    const b = opt && opt.body ? JSON.parse(opt.body) : null;
    const pid = b ? b.pid : u.searchParams.get('pid');
    if (u.pathname === '/api/state') return { phase: w.phase, fault: {} };
    if (u.pathname === '/api/voices') return w.voices;
    if (u.pathname === '/api/page') {
      if (b.release) { if (w.owner === pid) w.owner = null; return { owner: false }; }
      if (w.owner === null || w.owner === pid) { w.owner = pid; return { owner: true }; }
      return { owner: false, reason: 'preview' };
    }
    if (pid !== w.owner) return { error: 'not_owner' };
    if (u.pathname === '/api/next') return w.directives.filter((d) => d.seq > Number(u.searchParams.get('after')));
    w.posts.push({ path: u.pathname, t: w.t, ...b });
    return { ok: true };
  };
  w.send = (kind, extra) => { w.directives.push({ seq: w.directives.length + 1, kind, ...extra }); };
  return w;
}

function el(id) {
  const cls = new Set();
  return { id, style: {}, dataset: {}, hidden: false, textContent: '', listeners: {}, src: '',
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) },
    addEventListener(n, f) { this.listeners[n] = f; }, appendChild() {}, remove() {} };
}

function openPage(w) {
  const els = {};
  const pg = { els, begun: 0 };
  const get = (id) => (els[id] = els[id] || el(id));
  ['game', 'host', 'cap', 'start', 'clock', 'hbn', 'tsub', 'fx'].forEach(get);
  // iframe：載入前是空白文件；gameLoad／hostLoad 模擬載入完成
  const blankWin = () => ({ document: { querySelector: () => null, getElementById: () => null, head: null }, requestAnimationFrame: () => 0 });
  els.game.contentWindow = blankWin(); els.host.contentWindow = blankWin();
  const body = el('body'); body.dataset.scene = 'safe';
  const doc = { hidden: false, body, getElementById: (id) => (id === 'preview' ? els.preview || null : get(id)),
    createElement: () => { const e = el(''); return new Proxy(e, { set(o, k, v) { o[k] = v; if (k === 'id' && v === 'preview') { els.preview = e; e.remove = () => { delete els.preview; }; } return true; } }); },
    querySelectorAll: () => [], addEventListener: (n, f) => { pg['doc_' + n] = f; } };
  class BC {
    constructor() { this.open = true; w.channels += 1; }
    postMessage(m) { assert(this.open, '頻道關閉後還在送'); w.face.push({ page: pg, t: w.t, mic: m.cam.mic }); }
    close() { this.open = false; w.channels -= 1; }
  }
  const win = { addEventListener: (n, f) => { pg['win_' + n] = f; } };
  const ctx = { window: win, document: doc, console: { log() {}, warn() {}, error(m) { (pg.errors = pg.errors || []).push(String(m)); } },
    performance: { now: () => w.t }, BroadcastChannel: BC, URL, Math, Date, JSON, Object, Promise, String, Number, encodeURIComponent,
    setTimeout: (f, ms) => w.later(f, ms), clearTimeout: w.clear, clearInterval: w.clear,
    setInterval: (f, ms) => w.later(f, ms, true), requestAnimationFrame: (f) => w.later(() => f(w.t), 16),
    fetch: async (u, o) => { const r = w.serve(u, o); return { json: async () => JSON.parse(JSON.stringify(r)), arrayBuffer: async () => { throw new Error('404'); } }; } };
  vm.createContext(ctx);
  for (const m of MODS) vm.runInContext(fs.readFileSync(path.join(WEB, m), 'utf8'), ctx, { filename: m });
  // sameDoc：同一份文件的腳本剛跑完（還沒有 load 事件）；否則是換了一份新文件並觸發 load
  pg.gameLoad = (sameDoc) => {
    const players = [{ score: 0 }, { score: 0 }];
    class Bot { constructor() {} update() {} reset() {} }
    const A = { game: { bot: new Bot(), update() {}, onEvent() {}, players }, world: { render() {}, renderer: { render() {} }, scene: {} },
      cameraRig: { mode: 'tactical', camera: {} },
      ui: { store: {}, mode: 'm', h: { onStart: () => { pg.begun += 1; pg.begunAt = w.t; }, onCameraToggle() {} } } };
    const d = sameDoc ? els.game.contentWindow.document : {};
    Object.assign(d, { head: { appendChild() {} }, createElement: () => ({}), querySelector: () => ({}),
      getElementById: (id) => (id === 'menu' ? { classList: { contains: () => true } } : null) });
    els.game.contentWindow = { __APEX__: A, requestAnimationFrame: () => 0, document: d };
    if (!sameDoc) els.game.listeners.load();
  };
  pg.hostLoad = () => { els.host.contentWindow = { Anime25D: { state: () => ({ layers: 9 }) }, requestAnimationFrame: () => 0 }; };
  pg.loadedAt = () => { const p = w.posts.find((x) => x.path === '/api/heartbeat' && x.loaded); return p ? p.t : null; };
  return pg;
}

const cases = {
  '兩頁都開著：表情頻道只有播出頁在送，預覽頁完全不送': async () => {
    const w = world();
    const a = openPage(w); await flush(); await w.run(300);
    const b = openPage(w); await flush();
    w.face = [];
    await w.run(2000);
    assert.strictEqual(w.face.filter((f) => f.page === b).length, 0, '預覽頁送了表情');
    const n = w.face.filter((f) => f.page === a).length;
    assert(n >= 45 && n <= 55, '播出頁每 40 毫秒一次，實際 ' + n);
    assert.strictEqual(w.channels, 1, '預覽頁不可以開頻道');
  },
  '失去資格：表情計時器停止、頻道關閉': async () => {
    const w = world();
    const a = openPage(w); await flush(); await w.run(500);
    assert.strictEqual(w.channels, 1);
    w.owner = 'someone-else';
    await w.run(1500);
    assert.strictEqual(w.channels, 0, '頻道沒有關閉');
    w.face = [];
    await w.run(1000);
    assert.strictEqual(w.face.filter((f) => f.page === a).length, 0);
  },
  '開賽指令比遊戲早到：先記著，遊戲可用後開賽一次': async () => {
    const w = world();
    const a = openPage(w); await flush();
    w.send('scene', { scene: 'main' }); w.send('start_match');
    await w.run(5000);
    assert.strictEqual(a.begun, 0);
    assert.deepStrictEqual(a.errors || [], [], '遊戲還不能用時不可以出錯');
    a.gameLoad();
    await w.run(3000);
    assert.strictEqual(a.begun, 1, '遊戲可用後要補開，而且只開一次');
    assert.strictEqual(w.posts.filter((p) => p.name === 'start').length, 1);
  },
  '遊戲已可用：開賽時間照舊是收到指令後 700 毫秒': async () => {
    const w = world();
    const a = openPage(w); await flush(); a.gameLoad(); a.hostLoad(); await w.run(1000);
    const from = w.t; w.send('scene', { scene: 'main' }); w.send('start_match');
    await w.run(2000);
    assert.strictEqual(a.begun, 1);
    assert(a.begunAt - from >= 700 && a.begunAt - from <= 910, '延遲 ' + (a.begunAt - from));
  },
  '載入完成要遊戲、人物、語音都就緒；備援畫面不算': async () => {
    const w = world();
    const a = openPage(w); await flush();
    w.send('scene', { scene: 'fallback' });
    await w.run(3000);
    assert.strictEqual(a.loadedAt(), null, '備援畫面不可以直接算載入完成');
    a.gameLoad(); await w.run(2000);
    assert.strictEqual(a.loadedAt(), null, '人物還沒好');
    a.hostLoad(); const t = w.t; await w.run(2000);
    assert(a.loadedAt() !== null && a.loadedAt() - t <= 600, '就緒後要馬上回報');
  },
  '語音缺檔仍算處理完，不會永遠載入不完': async () => {
    const w = world(); w.voices = ['v1.mp3', 'v2.mp3'];
    const a = openPage(w); await flush(); a.gameLoad(); a.hostLoad();
    await w.run(17000);
    assert(a.loadedAt() !== null);
  },
  '重開指令比第一次載入早到：不拿舊文件回報重開完成': async () => {
    const w = world();
    const a = openPage(w); await flush(); await w.run(300);
    w.send('reload_game', { fail: false });
    await w.run(600);
    assert(a.els.game.src.includes('?r='), '這時已經換 iframe');
    a.gameLoad(true); await w.run(400);              // 舊文件的腳本剛好跑完，新文件還沒來
    assert.strictEqual(w.posts.filter((p) => p.path === '/api/ack').length, 0, '舊文件不算重開完成');
    a.gameLoad(); await w.run(500);
    assert.strictEqual(w.posts.filter((p) => p.path === '/api/ack' && p.status === 'done').length, 1);
  },
  '停止狀態的新頁：收到停止後不開賽、不送事件': async () => {
    const w = world(); w.phase = 'stopped';
    const a = openPage(w); await flush(); w.send('stop'); w.send('scene', { scene: 'safe' });
    await w.run(500); a.gameLoad(); a.hostLoad(); w.send('start_match'); w.send('subtitle', { text: 'x', duration: 2 });
    await w.run(4000);
    assert.strictEqual(a.begun, 0);
    assert.strictEqual(a.els.cap.textContent, '');
  },
  '標題卡：新頁照伺服器說的寫，沒說就照舊': async () => {
    const w = world();
    const a = openPage(w); await flush();
    const sub = async (kind, d) => { w.send(kind, d); await w.run(400); return a.els.tsub.textContent; };
    assert.strictEqual(await sub('scene', { scene: 'main' }), '比賽即將開始');
    assert.strictEqual(await sub('scene', { scene: 'main', title: 'paused' }), '比賽暫停中，請稍候');
    assert.strictEqual(await sub('scene', { scene: 'ending', title: 'over' }), '比賽結束');
  },
  '標題卡：新頁開賽後，之前的標題作廢': async () => {
    const w = world();
    const a = openPage(w); await flush(); a.gameLoad(); a.hostLoad(); await w.run(1000);
    w.send('scene', { scene: 'main', title: 'over' }); await w.run(400);
    w.send('start_match'); await w.run(2000);
    assert.strictEqual(a.begun, 1);
    assert.strictEqual(a.els.tsub.textContent, '比賽暫停中，請稍候');
  },
  '每個請求都帶遞增的順序編號': async () => {
    const w = world();
    openPage(w); await flush(); await w.run(3000);
    const ns = w.posts.map((p) => p.n);
    assert(ns.length > 2 && ns.every((n, i) => Number.isInteger(n) && (i === 0 || n > ns[i - 1])), JSON.stringify(ns));
  },
};

(async () => {
  const res = {};
  for (const [name, fn] of Object.entries(cases)) {
    try { await fn(); res[name] = 'ok'; } catch (e) { res[name] = String((e && e.message) || e); }
  }
  process.stdout.write(JSON.stringify(res));
  process.exitCode = Object.values(res).every((v) => v === 'ok') ? 0 : 1;
})();
