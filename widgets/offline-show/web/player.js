// 離線主播播出頁：只照伺服器送來的指令演出。不碰模型、不連外網。
// 遊戲與主持人沿用 ai-host 的檔案（以 /shared/ 引用，未修改）。
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const now = () => performance.now() / 1000;
  const FAULT = { game_freeze: false, reload_fail: false, prop_no_receipt: false };
  window.__FAULT = FAULT;
  let seq = 0, capTimer = 0, talkUntil = 0, mood = 'calm', moodAt = 0, hb = 0, pendingReload = null;
  let G = null, W = null, matchOn = false, hookedFor = null;

  async function getJSON(p) { const r = await fetch(p, { cache: 'no-store' }); return r.json(); }
  function post(p, body) {
    return fetch(p, { method: 'POST', headers: { 'X-Show-Control': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify(body) }).then((r) => r.json()).catch(() => ({}));
  }
  const ack = (s, status, reason = '') => post('/api/ack', { seq: s, status, reason });

  // ---- 場景 ----
  let everStarted = false;
  function setTitleSub() { $('tsub').textContent = everStarted ? '比賽暫停中，請稍候' : '比賽即將開始'; }
  function setScene(name) {
    document.body.dataset.scene = name;
    // 備援畫面：遊戲藏起來，露出標題底圖與主持人，字幕照常
    if (name === 'fallback') document.body.classList.remove('game-on');
    setTitleSub();
  }
  // 主持人載入完成（rig 的 state 有模型圖層）才算準備好，開始按鈕才出現
  function hostReady() {
    try { const w = $('host').contentWindow; return !!(w && w.Anime25D && w.Anime25D.state().layers > 0); }
    catch (e) { return false; }
  }

  // ---- 字幕（嘴型依字幕時間動） ----
  function caption(text, m, dur) {
    const c = $('cap');
    c.textContent = text;
    c.classList.add('on');
    mood = m || 'calm'; moodAt = now();
    talkUntil = now() + (dur || 4);
    clearTimeout(capTimer);
    capTimer = setTimeout(() => { if (now() >= talkUntil - 0.05) c.classList.remove('on'); }, (dur || 4) * 1000 + 50);
  }

  // ---- 語音：有本機檔就播，沒有就靜音（只看字幕） ----
  let voiceEl = null, voiceName = null;
  const voiceCache = {};   // 檔名 → 預先載入好的 Audio 元素
  let voicesReady = false;
  // 開演前把所有本機語音載入（只讀本機 /voice/，不連網）；全部就緒或逾時才露出「開始演出」
  async function preloadVoices() {
    try {
      const list = await getJSON('/api/voices');
      await Promise.all(list.map((name) => new Promise((resolve) => {
        const a = new Audio();
        a.preload = 'auto';
        const done = () => resolve();
        a.oncanplaythrough = done; a.onerror = done;
        setTimeout(done, 15000);
        voiceCache[name] = a;
        a.src = '/voice/' + name;
        a.load();
      })));
    } catch (e) { /* 沒有語音清單就照常（全部靜音加字幕） */ }
    voicesReady = true;
  }
  // 語音的實際開始、結束、被切掉，用瀏覽器時鐘回報給伺服器（紀錄裡的 client_ms）
  const logVoice = (name, phase) => post('/api/voice', { name, phase, ms: Date.now() });
  function playVoice(name) {
    if (voiceEl) { const old = voiceEl; voiceEl = null; old.pause(); logVoice(voiceName, 'cut'); }
    if (!name) return;
    // 開演前已預先載入（preloadVoices），直接用同一個元素從頭播，避免第一次播放時才解碼而晚到
    let a = voiceCache[name];
    if (a && a.readyState >= 2) { a.currentTime = 0; } else { a = new Audio('/voice/' + name); voiceCache[name] = a; }
    voiceName = name;
    logVoice(name, 'sub');   // 字幕送出的時間（JS 改 DOM 的時刻）
    requestAnimationFrame(() => logVoice(name, 'paint'));   // 字幕真的畫到螢幕的那一格（診斷用）
    a.onplay = () => logVoice(name, 'start');
    a.onended = () => { if (voiceEl === a) voiceEl = null; logVoice(name, 'end'); drainSubs(); };
    a.onerror = () => { if (voiceEl === a) voiceEl = null; logVoice(name, 'error'); drainSubs(); };
    a.play().catch(() => { if (voiceEl === a) voiceEl = null; logVoice(name, 'blocked'); drainSubs(); });
    voiceEl = a;
  }

  // 字幕排隊：上一句的語音還在播時，新字幕等它播完才顯示並開始播放（不切掉語音、不重疊）
  let subQueue = [];
  function showSub(d) { caption(d.text, d.mood, d.duration); playVoice(d.voice); }
  function drainSubs() { while (subQueue.length && !voiceEl) showSub(subQueue.shift()); }
  function queueSub(d) { subQueue.push(d); if (subQueue.length > 3) subQueue.shift(); drainSubs(); }

  // ---- 遊戲（沿用 ai-host 的做法：電腦對電腦，小青由 bot0 控制） ----
  function slowHost() {
    const w = $('host').contentWindow;
    if (!w || !w.Anime25D) return setTimeout(slowHost, 150);
    const raf = w.requestAnimationFrame.bind(w);
    w.requestAnimationFrame = (cb) => raf(() => raf(cb));
  }
  slowHost();

  function setupGame() {
    W = $('game').contentWindow;
    const A = W.__APEX__;
    if (!A || !W.document.querySelector('#hud')) return setTimeout(setupGame, 150);
    if (hookedFor === A) return;          // 同一個遊戲文件只掛一次 hook
    hookedFor = A;
    G = A; const g = A.game;
    A.bot0 = new g.bot.constructor(0, 'medium');
    const up = g.bot.update.bind(g.bot);
    g.bot.update = (x, dt) => { up(x, dt); A.bot0.update(x, dt); };
    const gu = g.update.bind(g);
    let gl = 0;
    g.update = () => {
      if (FAULT.game_freeze) { gl = 0; return; }   // 模擬卡住：遊戲真的不動
      const t = now(); let d = Math.min(0.3, gl ? t - gl : 0.016); gl = t;
      while (d > 1e-4) { const h = Math.min(0.05, d); gu(h); d -= h; }
    };
    g.pause = () => {};
    const ev = g.onEvent;
    g.onEvent = (t, d) => { ev(t, d || {}); try { forward(t, d || {}); } catch (e) { console.error(e); } };
    A.lite = (on) => { const w = A.world; w._r ??= w.render.bind(w); w.render = on ? () => w.renderer.render(w.scene, A.cameraRig.camera) : w._r; };
    A.lite(true);
    warmShaders();                    // 重開遊戲＝新文件：備援畫面蓋著時也要暖機
    A.ui.showPause = () => {};
    for (let i = 0; i < 4 && A.cameraRig.mode !== 'tactical'; i++) A.ui.h.onCameraToggle();
    if (pendingReload) {
      const pr = pendingReload; pendingReload = null;
      const s = pr.seq;
      const failNow = typeof pr.fail === 'boolean' ? pr.fail : FAULT.reload_fail;
      if (failNow) { ack(s, 'failed', '模擬：重開失敗'); return; }
      // 重開成功只代表遊戲載入好了，不開始比賽：畫面留在備援，由 B4 的 start_match 開始唯一一次比賽
      ack(s, 'done');
    }
  }

  // ---- 著色器預先編譯（只在遊戲蓋著的等待時段做，不畫出來、不發事件、不改狀態） ----
  // 比賽中會第一次出現的三種程式變體（已用快取鍵量到）：
  //  (1) InstancedMesh 第一次有個別顏色（instanceColor）：開賽前是 null；
  //  (2) 物理材質第一次有清漆（clearcoat > 0）：開賽前是 0；
  //  (3) 物件第一次可見、或其材質第一次被畫到。
  // 做法：暫時把 (1)(2)(3) 的狀態設成比賽中的樣子，呼叫 renderer.compile 建立程式，
  // 再逐格呼叫 program.getUniforms() 讓連結等待發生在蓋著的期間，最後全部還原。
  // 有時間上限 WARM_MAX_S，超時或出錯就停下，照常開賽。
  const WARM_MAX_S = 15;
  let warmedFor = null;
  let warmDummy = null;     // 保留參照，避免被回收（不 dispose）
  function warmShaders() {
    if (!G || warmedFor === G) return;
    warmedFor = G;
    const w = G.world, cam = G.cameraRig && G.cameraRig.camera;
    if (!w || !w.renderer || !w.scene || !cam) return;
    const r = w.renderer, undo = [], deadline = now() + WARM_MAX_S;
    try {
      w.scene.traverse((o) => {
        if (o.isInstancedMesh && !o.instanceColor && o.material && o.material.color) {
          const C = o.material.color.constructor;
          o.setColorAt(0, new C(1, 1, 1));              // 只為了建立 instanceColor，預設值本來就是白色
          undo.push(() => { o.instanceColor = null; });
        }
        const ms = Array.isArray(o.material) ? o.material : [o.material];
        for (const m of ms) {
          if (m && m.isMeshPhysicalMaterial && !m.clearcoat) {
            m.clearcoat = 1e-6;                          // 讓程式取得清漆變體；值極小，不會改變畫面，還原為 0
            undo.push(() => { m.clearcoat = 0; });
          }
        }
        if (!o.visible) { o.visible = true; undo.push(() => { o.visible = false; }); }
      });
      // 比賽中才第一次出現的清漆材質：用同一種材質類別做一個暫時物件（形狀取場景裡任一個網格），只為了編譯，編完就移除。
      // 材質不 dispose（dispose 會把剛編好的程式丟掉）。
      let phys = null, geo = null;
      w.scene.traverse((o) => {
        if (!phys && o.material && !Array.isArray(o.material) && o.material.isMeshPhysicalMaterial) phys = o.material.constructor;
        if (!geo && o.isMesh && o.geometry && !o.isInstancedMesh) geo = { g: o.geometry, M: o.constructor };
      });
      const dums = [];
      if (phys && geo) {
        for (const flat of [false, true]) {          // 平面著色（flatShading）是另一個變體，兩種都編
          const dm = new phys({ clearcoat: 1e-6, flatShading: flat });
          const dd = new geo.M(geo.g, dm);
          w.scene.add(dd);
          dums.push(dd);
          warmDummy = dm;
        }
      }
      const prevT = r.getRenderTarget();
      r.setRenderTarget(null);
      try { r.compile(w.scene, cam); }
      finally {
        r.setRenderTarget(prevT);
        for (const dd of dums) w.scene.remove(dd);
        for (const f of undo.reverse()) f();
      }
    } catch (e) {
      for (const f of undo.reverse()) { try { f(); } catch (_) { /* 還原失敗也不能卡住節目 */ } }
      console.warn('shader warm-up stopped', e);
      return;
    }
    // 逐格做連結等待：每格一個程式，超時就停（剩下的開賽時照常編譯）
    const list = (r.info.programs || []).slice();
    const step = () => {
      if (now() > deadline || !list.length) return;
      const pr = list.shift();
      try { if (pr && pr.getUniforms) pr.getUniforms(); } catch (e) { list.length = 0; return; }
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function begin() {
    const u = G.ui;
    u.store.players = 'bot'; u.players = 'bot';
    u.botDiff = Math.random() < 0.5 ? 'medium' : 'hard';
    u.h.onStart(u.mode, 'standard', true, u.botDiff);
    G.bot0.reset(u.botDiff);
    matchOn = true;
    everStarted = true; setTitleSub();
    document.body.classList.add('game-on');   // 比賽開始才露出遊戲畫面，之前是黑底
    leadState = { leader: null };
    post('/api/game', { name: 'start', data: {} });
  }

  // 領先易主：遊戲不發事件，這裡比較雙方分數（遲滯見 web/lead.js）
  let leadState = { leader: null };
  setInterval(() => {
    if (!matchOn || !G || !G.game || !window.LeadChange) return;
    const p = G.game.players;
    if (!p || !p[0] || !p[1]) return;
    const r = window.LeadChange.leadStep(leadState, p[0].score, p[1].score);
    leadState = r.state;
    if (r.event) {
      const N = ['小青', '小粉'];
      post('/api/game', { name: 'leadChange', data: { a: N[r.event.newLeader], b: N[r.event.oldLeader] } });
    }
  }, 250);

  function reloadGame(s, failAt) {
    // failAt 是伺服器送指令當下的故障狀態；頁面的輪詢狀態可能還是舊的，只在沒有這個欄位時才用它
    pendingReload = { seq: s, fail: failAt }; matchOn = false;
    document.body.classList.remove('game-on');
    $('game').src = '/shared/snake.html?r=' + Date.now();
  }

  function forward(t, d) {
    if (FAULT.game_freeze) return;
    if (t === 'tenSeconds') {   // 比賽剩最後十秒：同分與否由這裡判斷，送給伺服器決定用哪一句
      const p = G.game.players;
      return post('/api/game', { name: 'tenSeconds', data: { tie: (p[0].score || 0) === (p[1].score || 0) } });
    }
    if (t === 'matchEnd') {
      matchOn = false;
      const p = G.game.players;
      const winner = d.winner === 0 ? 'p1' : d.winner === 1 ? 'p2' : 'draw';
      const margin = Math.abs((p[0].score || 0) - (p[1].score || 0));
      return post('/api/game', { name: 'matchEnd', data: { winner, margin } });
    }
    const N = ['小青', '小粉'], nm = (i) => N[i] || '';
    let name = t, names = {};
    if (t === 'eat') {
      if (d.contested) name = 'contested';
      else if (d.food && d.food.type === 'prism') name = 'prize';
      else if ((d.combo || 0) >= 4) name = 'eat_streak';
      else return;
      names = { a: nm(d.playerId), b: nm(1 - d.playerId) };
    } else if (t === 'crash') {
      const m = { wall: 'wall', self: 'self', rival: 'rival', headOn: 'headOn' };
      name = 'crash:' + (m[d.cause] || 'wall');
      names = { a: nm(d.playerId), b: nm(1 - d.playerId) };
    } else if (t === 'bladeSlash' || t === 'bladeHeadCut') {
      names = { a: nm(d.attackerId), b: nm(d.victimId) };
    } else if (t === 'bladeStart' || t === 'bladeEnd') {
      names = { a: nm(d.playerId), b: nm(1 - d.playerId) };
    } else if (!['start', 'bladeClash'].includes(t)) {
      return;
    }
    post('/api/game', { name, data: names });
  }

  // 每秒送一次「還活著」：遊戲卡住時，伺服器會看到沉默超過 5 秒
  setInterval(() => { if (matchOn && G && !FAULT.game_freeze) post('/api/game', { name: 'alive', data: {} }); }, 1000);

  // ---- 主持人表情與嘴型 ----
  const CH = new BroadcastChannel('anime25d-camera');
  setInterval(() => {
    const t = now(), talk = t < talkUntil ? 1 : 0;
    const e = Math.max(0, 1 - (t - moodAt) / 3.5);
    const wow = mood === 'wow' ? e : 0, oops = mood === 'oops' ? e : 0, joy = mood === 'joy' ? e : 0;
    const mic = talk ? Math.abs(Math.sin(t * 11) * 0.8 + Math.sin(t * 7) * 0.2) : 0;
    const look = talk && Math.sin(t * 0.7) > -0.2 ? 0 : -0.55;
    CH.postMessage({ type: 'face', at: Date.now(), cam: { live: true, ax: look * 0.75 + Math.sin(t * 0.9) * 0.08,
      ay: Math.sin(t * 1.3) * 0.07 + mic * 0.16 - oops * 0.25, az: Math.sin(t * 0.6) * 0.12 + wow * 0.22 * Math.sin(t * 5) + oops * 0.22,
      eL: 1 - joy * 0.25, eR: 1 - joy * 0.25, mo: 0, ex: look * 0.9, ey: 0, br: wow * 0.9 + joy * 0.4 - oops * 0.35,
      mf: joy * 0.7 + 0.15 - oops * 0.4, mic, micw: Math.sin(t * 9) * 0.3 * mic } });
  }, 40);

  // ---- 指令輪詢與回執 ----
  async function handle(d) {
    switch (d.kind) {
      case 'scene': setScene(d.scene); break;
      case 'subtitle': queueSub(d); break;
      case 'clear_subtitle': {
        subQueue = [];
        $('cap').classList.remove('on'); talkUntil = 0;
        if (voiceEl) { const old = voiceEl; voiceEl = null; old.pause(); logVoice(voiceName, 'cut'); }
        break;
      }
      // 延後 0.7 秒才開始比賽：讓 B4 的台詞先開口，避免遊戲開場的重負載拖慢語音起播
      case 'start_match': setTimeout(begin, 700); break;
      case 'reload_game': reloadGame(d.seq, d.fail); break;
      case 'fx': {
        if (FAULT.prop_no_receipt) break;   // 模擬：道具沒有回執
        $('fx').textContent = '✦'; setTimeout(() => { $('fx').textContent = ''; }, 900);
        ack(d.seq, 'done');
        break;
      }
      default: break;
    }
  }
  async function pump() {
    window.__pumps = (window.__pumps || 0) + 1;
    try {
      const list = await getJSON('/api/next?after=' + seq);
      for (const d of list) {
        seq = Math.max(seq, d.seq);
        try { await handle(d); } catch (e) { console.error('directive ' + d.kind + ' failed: ' + (e && e.message)); }
      }
    } catch (e) { /* 伺服器暫時連不上就下一輪再試 */ }
    setTimeout(pump, 200);
  }
  async function pollState() {
    try {
      const s = await getJSON('/api/state');
      Object.assign(FAULT, s.fault || {});
      // 只有主持人與遊戲都載入完成，且還沒開演，才露出「開始演出」
      $('start').hidden = !(s.phase === 'ready' && G && hostReady() && voicesReady);
      if (!$('start').hidden) warmShaders();   // 開始按鈕露出時（等待畫面蓋著）先預編
    } catch (e) { /* 忽略 */ }
    setTimeout(pollState, 500);
  }

  // ---- 安全畫面：純 DOM 計時，不依賴遊戲或模型 ----
  setInterval(() => {
    const d = new Date(), p = (n, w = 2) => String(n).padStart(w, '0');
    $('clock').textContent = `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${Math.floor(d.getMilliseconds() / 100)}`;
  }, 100);
  setInterval(() => { hb++; $('hbn').textContent = hb; post('/api/heartbeat', { scene: document.body.dataset.scene }); }, 1000);

  // 錄影同步標記（只給彩排錄影呼叫）：左上角亮一塊洋紅色方塊 400 毫秒，回傳瀏覽器時鐘（Date.now，毫秒）。
  // 錄影工具在影片裡找到這塊顏色的第一格，就能把瀏覽器時間換成影片時間，不用猜錄影的起點。
  // 同步標記（錄影驗證用）：至少留在畫面上 400 毫秒、而且至少被畫過 12 個動畫影格才移除。
  // 只用計時器移除會在主執行緒忙碌時「加上又移掉」，從來沒有被畫出來。
  window.__mark = () => {
    const m = document.createElement('div');
    m.id = 'mk';
    m.style.cssText = 'position:fixed;left:0;top:0;width:120px;height:120px;background:#ff00ff;z-index:99999;pointer-events:none';
    document.body.appendChild(m);
    const t = Date.now();
    const t0 = performance.now();
    let frames = 0;
    const done = () => {
      frames += 1;
      if (performance.now() - t0 >= 400 && frames >= 12) m.remove();
      else requestAnimationFrame(done);
    };
    requestAnimationFrame(done);
    return t;
  };

  $('start').onclick = async () => {
    $('start').hidden = true;
    await post('/api/start', {});
  };
  $('game').addEventListener('load', setupGame);
  setupGame();
  pump();
  pollState();
  preloadVoices();
})();
