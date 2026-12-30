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
  const body = els.body = el('body'); body.dataset.scene = 'safe';
  const doc = { hidden: false, body, getElementById: (id) => (id === 'preview' ? els.preview || null : get(id)),
    createElement: () => { const e = el(''); return new Proxy(e, { set(o, k, v) { o[k] = v; if (k === 'id' && v === 'preview') { els.preview = e; e.remove = () => { delete els.preview; }; } return true; } }); },
    querySelectorAll: () => [], addEventListener: (n, f) => { pg['doc_' + n] = f; } };
  class BC {
    constructor() { this.open = true; w.channels += 1; }
    postMessage(m) { assert(this.open, '頻道關閉後還在送'); w.face.push({ page: pg, t: w.t, mic: m.cam.mic }); }
    close() { this.open = false; w.channels -= 1; }
  }
  const win = { addEventListener: (n, f) => { pg['win_' + n] = f; } };
  // 假的音訊：w.sound = { 檔名: 秒數 }；有設定才有 AudioContext，播完時觸發 onended
  if (w.sound) {
    win.AudioContext = class {
      constructor() { this.state = 'running'; this.destination = {}; }
      get currentTime() { return w.t / 1000; }
      async decodeAudioData(sec) { return { duration: sec, sampleRate: 100, numberOfChannels: 1, getChannelData: () => [1, 1] }; }
      createGain() { return { gain: { value: 1 }, connect() {} }; }
      createBufferSource() {
        const s = { connect() {}, start: (at) => { s.id = w.later(() => s.onended && s.onended(), at * 1000 - w.t + s.buffer.duration * 1000); }, stop: () => w.clear(s.id) };
        return s;
      }
    };
  }
  const ctx = { window: win, document: doc, console: { log() {}, warn() {}, error(m) { (pg.errors = pg.errors || []).push(String(m)); } },
    performance: { now: () => w.t }, BroadcastChannel: BC, URL, Math, Date, JSON, Object, Promise, String, Number, encodeURIComponent,
    setTimeout: (f, ms) => w.later(f, ms), clearTimeout: w.clear, clearInterval: w.clear,
    setInterval: (f, ms) => w.later(f, ms, true), requestAnimationFrame: (f) => w.later(() => f(w.t), 16),
    fetch: async (u, o) => { const r = w.serve(u, o); return { json: async () => JSON.parse(JSON.stringify(r)), arrayBuffer: async () => { const n = String(u).split('/voice/')[1]; if (w.sound && w.sound[n]) return w.sound[n]; throw new Error('404'); } }; } };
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
  pg.audio = () => win.__audioState();
  pg.finish = () => els.game.contentWindow.__APEX__.game.onEvent('matchEnd', { winner: 0 });
  pg.hostLoad = () => { els.host.contentWindow = { Anime25D: { state: () => ({ layers: 9 }) }, requestAnimationFrame: () => 0 }; };
  pg.loadedAt = () => { const p = w.posts.find((x) => x.path === '/api/heartbeat' && x.loaded); return p ? p.t : null; };
  return pg;
}

// 開好一頁並開賽；ms：送出開賽後先走多久
async function inMatch(w, ms) {
  const a = openPage(w); await flush(); a.gameLoad(); a.hostLoad(); await w.run(1000);
  w.send('scene', { scene: 'main' }); w.send('start_match'); await w.run(ms || 2000);
  const on = () => a.els.body.classList.contains('game-on');
  if (!ms) assert(on(), '開賽後要露出遊戲');
  return { a, on, scene: async (d) => { w.send('scene', d); await w.run(500); } };
}

// 第 5 場比賽進行中、剩 10 秒，每句語音 2 秒
async function counting() {
  const w = world(); const names = { 甲: 'a.mp3', 乙: 'b.mp3', 丙: 'c.mp3', 丁: 'd.mp3', 倒: 'e.mp3' };
  w.sound = Object.fromEntries(Object.values(names).map((n) => [n, 2])); w.voices = Object.values(names);
  const a = openPage(w); await flush(); a.gameLoad(); a.hostLoad(); await w.run(1000);
  w.send('scene', { scene: 'main' }); w.send('start_match', { match: 5 }); await w.run(2000);
  const g = a.els.game.contentWindow.__APEX__.game; g.remaining = 10;
  const v = (phase) => w.posts.filter((p) => p.path === '/api/voice' && p.phase === phase).map((p) => Object.keys(names).find((k) => names[k] === p.name));
  return { w, a, g, order: () => v('play'), cut: () => v('cut').length, dropped: () => w.posts.filter((p) => p.name === 'countdownDropped').map((p) => p.data),
    say: (t, extra) => w.send('subtitle', { text: t, duration: 2.2, voice: names[t], ...extra }) };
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
  '字幕排隊：第一句語音還在播時收到第二句，第二句等第一句播完才出現': async () => {
    const w = world(); w.sound = { 'a.mp3': 3, 'b.mp3': 2 }; w.voices = ['a.mp3', 'b.mp3'];
    const a = openPage(w); await flush(); a.gameLoad(); a.hostLoad(); await w.run(1000);
    const cap = () => (a.els.cap.classList.contains('on') ? a.els.cap.textContent : '');
    w.send('subtitle', { text: '一', duration: 3.2, voice: 'a.mp3' }); await w.run(500);
    assert.strictEqual(cap(), '一');
    w.send('subtitle', { text: '二', duration: 2.2, voice: 'b.mp3' });
    await w.run(2300);
    assert.strictEqual(cap(), '一', '第一句還在播，不可以換成第二句');
    await w.run(700);
    assert.strictEqual(cap(), '二', '第一句播完就換第二句');
    const at = (name, phase) => w.posts.filter((p) => p.path === '/api/voice' && p.name === name && p.phase === phase).map((p) => p.t);
    assert.strictEqual(at('a.mp3', 'cut').length, 0, '第一句不可以被切斷');
    assert(at('b.mp3', 'sub')[0] >= at('a.mp3', 'end')[0], '第二句的字幕在第一句播完之後');
  },
  '字幕排隊：排隊中的字幕被清掉後，不會再冒出來': async () => {
    const w = world(); w.sound = { 'a.mp3': 3, 'b.mp3': 2, 'c.mp3': 2 }; w.voices = Object.keys(w.sound);
    const a = openPage(w); await flush(); a.gameLoad(); a.hostLoad(); await w.run(1000);
    const seen = []; let last = '';
    w.later(() => { const t = a.els.cap.classList.contains('on') ? a.els.cap.textContent : ''; if (t && t !== last) seen.push(t); last = t; }, 20, true);
    w.send('subtitle', { text: '一', duration: 3.2, voice: 'a.mp3' }); w.send('subtitle', { text: '二', duration: 2.2, voice: 'b.mp3' });
    await w.run(800);
    w.send('clear_subtitle'); await w.run(4000);
    assert.deepStrictEqual(seen, ['一']);
    w.send('subtitle', { text: '三', duration: 2.2, voice: 'c.mp3' }); await w.run(4000);
    assert.deepStrictEqual(seen, ['一', '三'], '清掉的那句不可以跟著下一句出來');
  },
  '露出遊戲：切過備援畫面，伺服器說比賽還在進行就重新露出': async () => {
    const w = world(); const { a, on, scene } = await inMatch(w);
    await scene({ scene: 'fallback', title: 'paused', game: 'off' }); assert(!on(), '備援畫面藏起遊戲');
    await scene({ scene: 'main', title: 'paused', game: 'live' }); assert(on(), '同一場比賽要回來');
    assert.strictEqual(a.begun, 1, '沒有重新開賽');
  },
  '露出遊戲：交還到開賽點之前，舊的一場不露出也不出聲，開新的一場才露出': async () => {
    const w = world(); const { a, on, scene } = await inMatch(w);
    await scene({ scene: 'main', title: 'soon', game: 'off' });
    assert(!on()); assert.strictEqual(a.audio().gameAudible, false); assert.strictEqual(a.els.tsub.textContent, '比賽即將開始');
    await w.run(5000); assert(!on(), '沒有新的開賽就一直不露出');
    w.send('start_match'); await w.run(2000);
    assert.strictEqual(a.begun, 2); assert(on()); assert.strictEqual(a.audio().gameAudible, true);
  },
  '露出遊戲：剛開賽、還在等露出時收到不露出，就不會再露出': async () => {
    const w = world(); const { a, on, scene } = await inMatch(w, 800);
    assert(!on(), '還在等選單收掉、畫過幾格');
    await scene({ scene: 'main', game: 'off' }); assert(!on());
    assert.strictEqual(a.begun, 1);
  },
  '露出遊戲：賽後畫面照樣露出；重開過、沒有比賽的遊戲不露出': async () => {
    const w = world(); const { a, on, scene } = await inMatch(w);
    a.finish(); await scene({ scene: 'fallback', title: 'over', game: 'off' });
    await scene({ scene: 'main', title: 'over', game: 'result' }); assert(on());
    w.send('reload_game', { fail: false }); await w.run(600); a.gameLoad(); await w.run(1500); assert(!on());
    await scene({ scene: 'main', title: 'over', game: 'result' }); assert(!on(), '新的遊戲文件只有選單');
    assert.strictEqual(a.els.tsub.textContent, '比賽結束');
  },
  '場次編號：同一頁重打，換場前後的比賽事件各帶自己那一場的編號': async () => {
    const w = world(); const a = openPage(w); await flush(); a.gameLoad(); a.hostLoad(); await w.run(1000);
    const G = () => a.els.game.contentWindow.__APEX__, P = () => G().game.players;
    const play = w.later(() => { G().game.update(0, 0.05); G().world.render(); }, 50, true);
    const sent = (from) => w.posts.filter((p) => p.path === '/api/game' && p.t >= from && !['hidden', 'visible', 'reloadGate'].includes(p.name));
    const all = () => { G().game.onEvent('tenSeconds', {}); G().game.onEvent('eat', { playerId: 0, combo: 9 }); };
    w.send('scene', { scene: 'main' }); w.send('start_match', { match: 7 }); await w.run(2500); all();
    P()[0].score = 500; await w.run(1200); P()[1].score = 2000; await w.run(1200);
    const first = sent(0);
    for (const n of ['start', 'alive', 'tenSeconds', 'eat_streak', 'leadChange']) assert(first.some((p) => p.name === n), '沒有送 ' + n);
    assert(first.every((p) => p.match === 7), JSON.stringify(first.map((p) => [p.name, p.match])));
    // 重打：新的開賽指令已到、還在等 700 毫秒，舊的一場還在跑
    w.send('start_match', { match: 8 }); await w.run(400); assert.strictEqual(a.begun, 1);
    const t = w.t; all(); G().game.onEvent('matchEnd', { winner: 0 }); await flush();
    assert.deepStrictEqual(sent(t).filter((p) => p.name !== 'alive').map((p) => [p.name, p.match]), [['tenSeconds', 7], ['eat_streak', 7], ['matchEnd', 7]]);
    await w.run(600); assert.strictEqual(a.begun, 2);
    const t2 = a.begunAt; await w.run(1500); all(); G().game.onEvent('matchEnd', { winner: 1 }); await flush();
    const second = sent(t2); assert(second.some((p) => p.name === 'alive') && second.some((p) => p.name === 'matchEnd'));
    assert(second.every((p) => p.match === 8), JSON.stringify(second.map((p) => [p.name, p.match])));
    w.clear(play);
  },
  '場次編號：重開等待中的開賽、露出逾時都帶新的一場；換了遊戲文件、還沒開賽是 0': async () => {
    const w = world(); const { a } = await inMatch(w);
    w.send('reload_game', { fail: false }); w.send('start_match', { match: 3 }); await w.run(600);
    const t = w.t; a.gameLoad(); a.els.game.contentWindow.__APEX__.game.onEvent('tenSeconds', {}); await flush();
    assert.deepStrictEqual(w.posts.filter((p) => p.t >= t && p.name === 'tenSeconds').map((p) => p.match), [0]);
    a.els.game.contentWindow.document.getElementById = (id) => (id === 'menu' ? { classList: { contains: () => false } } : null);
    await w.run(6000);
    assert.deepStrictEqual(w.posts.filter((p) => p.t >= t && ['start', 'revealTimeout'].includes(p.name)).map((p) => [p.name, p.match]), [['start', 3], ['revealTimeout', 3]]);
  },
  '從頭開始：伺服器說不露出，舊比賽馬上收起、遊戲沒有聲音': async () => {
    const w = world(); const { a, on, scene } = await inMatch(w);
    assert.strictEqual(a.audio().gameAudible, true);
    await scene({ scene: 'main', title: 'soon', game: 'off' });
    assert(!on()); assert.strictEqual(a.audio().gameAudible, false); assert.strictEqual(a.els.tsub.textContent, '比賽即將開始');
  },
  '倒數：正在講的那句不切斷，講完先講倒數，再講其他排隊的': async () => {
    const { w, say, order, cut, dropped } = await counting();
    say('甲'); await w.run(500); say('乙'); say('丙'); await w.run(300); say('倒', { countdown: 5 });
    await w.run(9000);
    assert.deepStrictEqual(order(), ['甲', '倒', '乙', '丙']); assert.strictEqual(cut(), 0); assert.deepStrictEqual(dropped(), []);
  },
  '倒數：排隊滿了丟別的句子，不丟倒數': async () => {
    const { w, say, order } = await counting();
    say('甲'); await w.run(500); ['乙', '丙', '丁'].forEach((t) => say(t)); say('倒', { countdown: 5 }); await w.run(12000);
    assert.deepStrictEqual(order(), ['甲', '倒', '丙', '丁']);
  },
  '倒數：輪到它時比賽已結束、換了一場、或晚太多，就不講並回報；後面的照講': async () => {
    for (const [why, act, no] of [['over', (a) => a.finish(), 5], ['over', () => {}, 4], ['late', (a, g) => { g.remaining = 7; }, 5]]) {
      const { w, a, g, say, order, dropped } = await counting();
      say('甲'); await w.run(500); say('倒', { countdown: no }); say('乙'); await w.run(300); act(a, g); await w.run(6000);
      assert.deepStrictEqual(order(), ['甲', '乙'], why); assert.deepStrictEqual(dropped(), [{ match: no, why }]);
    }
    const { w, g, say, order } = await counting(); g.remaining = 7.3; say('倒', { countdown: 5 }); await w.run(1000);
    assert.deepStrictEqual(order(), ['倒'], '還來得及就要講');
  },
  '倒數：還在排隊就被清掉，回報一次': async () => {
    const { w, say, order, dropped } = await counting();
    say('甲'); await w.run(500); say('倒', { countdown: 5 }); await w.run(300); w.send('clear_subtitle'); await w.run(4000);
    assert.deepStrictEqual(order(), ['甲']); assert.deepStrictEqual(dropped(), [{ match: 5, why: 'cut' }]);
  },
  '重開閘門開著時：排隊的字幕全部留著不出聲，放行後照順序講完，超過 3 句也不丟': async () => {
    const { w, a, say, order } = await counting();
    say('甲'); await w.run(500); w.send('reload_game', { fail: false }); await w.run(300);
    ['乙', '丙', '丁', '倒', '乙'].forEach((t) => say(t)); await w.run(2600);
    const gate = () => w.posts.filter((p) => p.name === 'reloadGate').map((p) => p.data.phase);
    assert(gate().includes('loading') && !gate().includes('release'), '測試前提：甲講完了、閘門還開著 ' + gate());
    assert.deepStrictEqual(order(), ['甲'], '閘門開著不可以出聲');
    a.gameLoad(); await w.run(15000);
    assert(gate().includes('release')); assert.deepStrictEqual(order(), ['甲', '乙', '丙', '丁', '倒', '乙']);
  },
  '每秒的 alive 帶著比賽剩幾秒': async () => {
    const { w, a, g } = await counting(); g.remaining = 42.5;
    const G = a.els.game.contentWindow.__APEX__; w.later(() => { G.game.update(0, 0.05); G.world.render(); }, 50, true);
    await w.run(1500);
    assert(w.posts.some((p) => p.name === 'alive' && p.data.left === 42.5 && p.match === 5));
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
