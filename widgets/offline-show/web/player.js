// 離線主播播出頁：只照伺服器送來的指令演出。不碰模型、不連外網。
// 遊戲與主持人沿用 ai-host 的檔案（以 /shared/ 引用，未修改）。
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const now = () => performance.now() / 1000;
  const RESUME_MAX_S = 3;       // 開始演出時音訊恢復最多等這麼久（秒）；resume() 沒回應就只出字幕
  const FAULT = { game_freeze: false, reload_fail: false, prop_no_receipt: false };
  window.__FAULT = FAULT;
  let seq = 0, capTimer = 0, talkUntil = 0, mood = 'calm', moodAt = 0, hb = 0, pendingReload = null;
  let PROG = null;              // 遊戲前進計數（web/gameprogress.js，見 setupGame）
  const progress = () => (PROG ? PROG.count() : 0);
  // WebGL context 是否遺失（遺失時畫面不會再更新，這一格不算前進）
  function ctxLost(A) {
    try { const gl = A.world.renderer.getContext(); return !!(gl && gl.isContextLost && gl.isContextLost()); }
    catch (e) { return false; }
  }
  let G = null, W = null, matchOn = false, hookedFor = null;
  let matchNo = 0;     // 這份遊戲文件正在跑第幾場（開賽指令帶來的編號）；還沒開賽是 0。每個比賽事件都帶上發生當時的編號
  let begun = false;   // 目前這個遊戲文件開過賽（賽後仍是 true；重開就是 false）
  let stopped = false;          // 緊急停止：遊戲不再前進、所有聲音靜音；只有重新開頁才會解除
  // 遊戲可以開賽了嗎（目前這份遊戲文件已載入並接好，見 setupGame）
  const gameReady = () => !!(G && G.ui && G.bot0 && hookedFor === G);
  // 開賽等待與作廢（web/playstate.js）：遊戲還沒載入好、或重開還沒完成時先記下開賽，可用了才開；作廢規則見該檔
  const PS = window.OfflinePlayState ? window.OfflinePlayState.create({
    setTimer: (f, ms) => setTimeout(f, ms), clearTimer: (id) => clearTimeout(id),
    begin: (no) => begin(no),
    blocked: () => !gameReady() || !!pendingReload || holding(),
  }) : null;

  async function getJSON(p) { const r = await fetch(p, { cache: 'no-store' }); return r.json(); }
  // 每個頁面載入時產生一個代號；伺服器只採用目前播出頁帶來的代號（預覽頁與舊頁的請求會被拒絕）
  const PID = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : (Math.random().toString(36).slice(2) + Date.now().toString(36));
  let OWNER = false;   // 只有播出頁才送事件、收指令；預覽頁不送
  let LOADED = false;  // 本次頁面載入是否已完成（遊戲、人物、語音都就緒）；心跳帶上它
  let sendNo = 0;      // 送出的順序：請求可能晚到，伺服器用它分辨哪一個背景狀態比較新
  function postRaw(p, body) {
    return fetch(p, { method: 'POST', headers: { 'X-Show-Control': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify(Object.assign({ pid: PID, n: ++sendNo }, body)) }).then((r) => r.json()).catch(() => ({}));
  }
  let LOST = false;      // 播出頁失去資格（伺服器回 not_owner）後停止所有動作
  function post(p, body) {
    if (!OWNER) return Promise.resolve({});
    return postRaw(p, body).then((r) => { if (r && r.error === 'not_owner') lose(); return r; });
  }
  const ack = (s, status, reason = '') => post('/api/ack', { seq: s, status, reason });

  // ---- 場景 ----
  let everStarted = false;
  // 換過頁或導播接手過：標題由伺服器隨場景一起給（show/engine.py 的 _scene_extra）；沒給就照這一頁自己有沒有開過賽
  const TITLES = { paused: '比賽暫停中，請稍候', over: '比賽結束', soon: '比賽即將開始' };
  let title = null;
  function setTitleSub() { $('tsub').textContent = TITLES[title] || (everStarted ? TITLES.paused : TITLES.soon); }
  function setScene(name, t, game) {
    title = t || null;
    document.body.dataset.scene = name;
    // 備援畫面：遊戲藏起來，露出標題底圖與主持人，字幕照常
    if (name === 'fallback') document.body.classList.remove('game-on');
    if ((name === 'fallback' || name === 'safe') && PS) PS.cancel();   // 切到備援或安全畫面：等待中的開賽作廢
    setTitleSub();
    if (game) showGame(name, game);
    syncAudio();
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

  // ---- 語音與字幕：語音用 Web Audio 排程播放（web/subaudio.js），字幕在人聲真正出聲時才出現 ----
  const AC = window.AudioContext || window.webkitAudioContext;
  let audioCtx = null;
  function getCtx() {
    if (!audioCtx && AC) { try { audioCtx = new AC(); } catch (e) { audioCtx = null; } }
    return audioCtx;
  }
  let voicesReady = false;
  const SubAudio = window.OfflineSubAudio ? window.OfflineSubAudio.create({
    now, later: (f, ms) => setTimeout(f, ms), clear: (id) => clearTimeout(id), getCtx,
    log: (name, phase, ms) => logVoice(name, phase, ms),
  }) : null;
  // 開演前把所有本機語音解碼好（只讀本機 /voice/，不連網）；全部就緒或逾時才露出「開始演出」
  async function preloadVoices() {
    try {
      const list = await getJSON('/api/voices');
      await Promise.all(list.map((name) => Promise.race([
        SubAudio ? SubAudio.load(name, (n) => fetch('/voice/' + n).then((r) => r.arrayBuffer())) : false,
        new Promise((resolve) => setTimeout(() => resolve(false), 15000)),
      ])));
    } catch (e) { /* 沒有語音清單就照常（全部靜音加字幕） */ }
    voicesReady = true;
  }
  // 語音的紀錄（瀏覽器時鐘，毫秒）：play＝叫播放；audible＝估計的實際出聲；sub＝字幕出現；end／cut／error／blocked
  function logVoice(name, phase, ms) {
    if (!name) return Promise.resolve({});
    return post('/api/voice', { name, phase, ms: ms || Date.now() });
  }

  // 字幕排隊：上一句的語音還在播時，新字幕等它播完才開始（不切掉語音、不重疊）
  let subQueue = [];
  let curVoice = null;      // 目前這句的 handle（SubAudio.play 回傳）
  let capAt = 0, capDur = 0;   // 目前字幕開始的時刻與長度（秒）：立刻出現的字幕要照原本長度顯示
  function showCaption(d) {
    if (stopped) return;   // 緊急停止後不再出現字幕（遲到的語音起播回呼也一樣）
    capAt = now(); capDur = d.duration || 4;
    caption(d.text, d.mood, d.duration);
    requestAnimationFrame(() => logVoice(d.voice, 'paint'));
  }
  function showSub(d) {
    if (stopped) return;
    const finish = (h) => { if (curVoice === h) curVoice = null; drainSubs(); };
    const h = SubAudio ? SubAudio.play(d.voice || null, {
      onCaption: () => showCaption(d),
      // instant：字幕是立刻出現的（沒有語音或音訊不通）。等它照原本長度顯示完才換下一句，不能一閃而過
      onEnd: (instant) => {
        if (instant === true) { const left = capAt + capDur - now(); if (left > 0) { setTimeout(() => finish(h), left * 1000); return; } }
        finish(h);
      },
    }) : null;
    if (!h) { showCaption(d); return; }
    curVoice = h;
  }
  // 重新載入閘門（web/reloadgate.js）：閘門開著時字幕照收、不播、不丟
  function holding() { return !!(RG && RG.holding()); }
  // 倒數（指令帶 countdown＝第幾場）：輪到它的那一刻才判斷來不來得及，比賽結束、換了一場、或剩十秒已過太久就不講，回報伺服器留紀錄
  const COUNT_LATE_S = 2.8;   // 伺服器承諾 3 秒內開口（show/engine.py 的 COUNT_LATE_S）；從這裡到真的出聲約 0.1～0.2 秒
  function countBad(d) {
    if (!matchOn || matchNo !== d.countdown) return 'over';
    return G && G.game && G.game.remaining < 10 - COUNT_LATE_S ? 'late' : null;
  }
  function dropCount(d, why) { post('/api/game', { name: 'countdownDropped', data: { match: d.countdown, why } }); }
  function drainSubs() {
    while (subQueue.length && !curVoice && !holding()) {
      const d = subQueue.shift(), why = d.countdown ? countBad(d) : null;
      if (why) dropCount(d, why); else showSub(d);
    }
  }
  // 倒數排到最前面：正在講的那句講完就輪到它，其他還沒開始的往後
  function queueSub(d) {
    if (stopped) return;
    if (d.countdown) subQueue.unshift(d); else subQueue.push(d);
    if (subQueue.length > 3 && !holding()) subQueue.splice(subQueue[0].countdown ? 1 : 0, 1);
    drainSubs();
  }
  // 重新載入閘門：還在說話就等講完（最多 6 秒）→ 收掉字幕 → 換 iframe → 等載入與畫面順暢 → 放行排隊的字幕
  const RG = window.OfflineReloadGate ? window.OfflineReloadGate.create({
    now, raf: (f) => requestAnimationFrame(f), later: (f, ms) => setTimeout(f, ms), clear: (id) => clearTimeout(id),
    speaking: () => !!curVoice || now() < talkUntil,   // 沒有語音的字幕也算在說，不提早清掉
    clearCaption: () => { clearTimeout(capTimer); $('cap').classList.remove('on'); talkUntil = 0; },
    swap: (s, fail) => reloadGame(s, fail),
    onPhase: (s, p) => post('/api/game', { name: 'reloadGate', data: { seq: s, phase: p } }),
    onRelease: (s, reason) => { post('/api/game', { name: 'reloadGate', data: { seq: s, phase: 'release', reason } }); drainSubs(); if (PS) PS.ready(); },
  }) : null;
  // 緊急停止：遊戲停下、語音與字幕全部停掉，之後不再有新聲音
  function doStop() {
    stopped = true;
    if (PS) PS.close();
    cutSpeech();
    if (RG) RG.cancel('stop');
    clearTimeout(capTimer); $('cap').classList.remove('on'); talkUntil = 0;
    syncAudio();
  }
  // 立刻停：清掉排隊、取消等待中的字幕、停掉正在播的語音
  function cutSpeech() {
    subQueue.filter((d) => d.countdown).forEach((d) => dropCount(d, 'cut'));
    subQueue = [];
    if (curVoice) { const h = curVoice; curVoice = null; if (SubAudio) SubAudio.cancel(h); }
  }

  // ---- 遊戲（沿用 ai-host 的做法：電腦對電腦，小青由 bot0 控制） ----
  function slowHost() {
    if (LOST) return;
    const w = $('host').contentWindow;
    if (!w || !w.Anime25D) return setTimeout(slowHost, 150);
    const raf = w.requestAnimationFrame.bind(w);
    w.requestAnimationFrame = (cb) => raf(() => raf(cb));
  }

  // 遊戲聲音：遊戲的 __vol 調整 iframe 裡每個 AudioContext 的總音量（ai-host 的 snake.html）。
  // 遊戲只在看得到時才出聲：備援、安全畫面與緊急停止時靜音；新的 AudioContext 在連接時立刻套用（包裝 connect）。
  const GAME_VOL = 0.45;        // snake.html 預設的總音量
  let gameGains = [];
  function gameAudible() { return !stopped && document.body.dataset.scene === 'main' && document.body.classList.contains('game-on'); }
  function guardGameAudio(w) {
    const P = w && w.AudioNode && w.AudioNode.prototype;
    if (!P || P.__offlineMute) return;
    const oc = P.connect;
    P.connect = function (d, ...r) {
      const res = oc.call(this, d, ...r);
      if (w.AudioDestinationNode && d instanceof w.AudioDestinationNode && res && res.gain) {
        if (!gameGains.includes(res)) gameGains.push(res);   // 同一個 AudioContext 只有一個增益節點
        if (!gameAudible()) res.gain.value = 0;
      }
      return res;
    };
    P.__offlineMute = true;
  }
  function syncAudio() {
    const on = gameAudible();
    try { if (W && typeof W.__vol === 'function') W.__vol(on ? GAME_VOL : 0); } catch (e) { /* 遊戲還沒好就下一次再說 */ }
    if (SubAudio) SubAudio.setMuted(stopped);
  }
  // 量測與測試用（只讀）：遊戲聲音的增益、是否緊急停止
  window.__audioState = () => ({ stopped, gameAudible: gameAudible(), scene: document.body.dataset.scene,
    gameGains: gameGains.map((n) => n.gain.value), voiceGain: SubAudio ? SubAudio.gainValue() : null, updates: progress() });

  function setupGame() {
    if (LOST) return;
    W = $('game').contentWindow;
    if (pendingReload && pendingReload.oldDoc && W && W.document === pendingReload.oldDoc) return setTimeout(setupGame, 150);   // 重開：新文件還沒來，不拿舊的回報完成
    calmMenu(W);                            // 每次載入（含重開換 src）都要重新加上
    guardGameAudio(W);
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
    // 一格前進 = update 跑完 + 同一格 world.render 跑完 + WebGL context 沒有遺失（web/gameprogress.js）
    PROG = window.OfflineGameProgress ? window.OfflineGameProgress.create({ contextLost: () => ctxLost(A) }) : null;
    g.update = (PROG ? PROG.wrapUpdate : (f) => f)(() => {
      if (FAULT.game_freeze || stopped) { gl = 0; return false; }   // 模擬卡住／緊急停止：遊戲不動，這格不算
      const t = now(); let d = Math.min(0.3, gl ? t - gl : 0.016); gl = t;
      while (d > 1e-4) { const h = Math.min(0.05, d); gu(h); d -= h; }
      return true;   // 整格跑完；丟例外時不會執行到這裡
    });
    g.pause = () => {};
    const ev = g.onEvent;
    g.onEvent = (t, d) => { ev(t, d || {}); try { forward(t, d || {}); } catch (e) { console.error(e); } };
    A.lite = (on) => { const w = A.world; w._r ??= w.render.bind(w); w.render = on ? () => w.renderer.render(w.scene, A.cameraRig.camera) : w._r; };
    A.lite(true);
    if (PROG) A.world.render = PROG.wrapRender(A.world.render);   // 同一格的 render 跑完才算前進
    warmShaders();                    // 重開遊戲＝新文件：備援畫面蓋著時也要暖機
    A.ui.showPause = () => {};
    for (let i = 0; i < 4 && A.cameraRig.mode !== 'tactical'; i++) A.ui.h.onCameraToggle();
    if (pendingReload) {
      const pr = pendingReload; pendingReload = null;
      const s = pr.seq;
      const failNow = typeof pr.fail === 'boolean' ? pr.fail : FAULT.reload_fail;
      if (failNow) { ack(s, 'failed', '模擬：重開失敗'); if (PS) PS.failed(); if (RG) RG.loaded(s); return; }
      // 重開成功只代表遊戲載入好了，不開始比賽：畫面留在備援，由 B4 的 start_match 開始唯一一次比賽
      ack(s, 'done');
      if (RG) RG.loaded(s);
    }
    syncAudio();
    if (PS) PS.ready();
  }

  // ---- 著色器暖機：實作在 warmup.js（只在遊戲被備援畫面蓋著時執行；開賽時取消） ----
  let warmedFor = null, warmCtl = null, warmStarts = 0;
  // 只讀的觀察點（測試用）：暖機啟動次數與目前狀態；不影響暖機本身
  window.__warmState = () => (warmCtl ? { starts: warmStarts, ...(warmCtl.state || {}) } : null);
  function warmShaders() {
    if (!G || warmedFor === G || !window.OfflineWarmup) return;
    warmedFor = G;
    warmStarts += 1;
    warmCtl = window.OfflineWarmup.warm(G, {
      now, raf: (f) => requestAnimationFrame(f), later: (f, ms) => setTimeout(f, ms),
      speaking: () => now() < talkUntil,
      log: (m, e) => console.warn(m, e),
    });
  }

  // 遊戲畫面一直在標題底下畫（f25df5b 的做法，沒有「第一次變成可見」的停頓）。
  // 選單只在開賽前蓋著、之後才收掉；選單有很重的模糊與動畫，蓋著時會拖慢頁面，所以在遊戲文件裡把它們關掉。
  // 只針對選單與它裡面的元素；比賽中看得到的 HUD 不碰。不改共用的 snake.html。
  const CALM_CSS = '#menu,#menu *{backdrop-filter:none!important;-webkit-backdrop-filter:none!important;animation:none!important;transition:none!important}';
  function calmMenu(w) {
    const d = w && w.document;
    if (!d || !d.head || d.getElementById('offline-calm')) return;
    const st = d.createElement('style');
    st.id = 'offline-calm';
    st.textContent = CALM_CSS;
    d.head.appendChild(st);
  }
  // 露出遊戲畫面的時機：開賽（begin，即 show 的 start_match）後，等遊戲的選單收掉，
  // 又在標題底下畫過 REVEAL_FRAMES 格才拿掉標題；最多等 MENU_WAIT_MAX_S 秒，超時不露出選單，
  // 記一筆 revealTimeout 事件，由伺服器照備援畫面流程處理。重開與停止會取消這一輪等待（接手則是切場景後由場景檢查）。
  const REVEAL_FRAMES = 8, MENU_WAIT_MAX_S = 3;
  let revealSeq = 0;
  function gameMenuGone() {
    const W2 = $('game').contentWindow;
    const menu = W2 && W2.document && W2.document.getElementById('menu');
    return !menu || menu.classList.contains('hidden');
  }
  function revealWhenPainted() {
    const my = ++revealSeq;
    const t0 = now();
    let frames = 0;
    const wait = () => {
      if (my !== revealSeq || !matchOn || stopped) return;            // 重開、停止：這一輪不露出
      if (document.body.dataset.scene === 'fallback') return;
      if (gameMenuGone()) {
        frames += 1;
        if (frames >= REVEAL_FRAMES) {
          if (my === revealSeq && matchOn && document.body.dataset.scene !== 'fallback') {
            window.__revealAt = performance.now();   // 量測用：露出時刻（與 rAF 同一時鐘）
            document.body.classList.add('game-on');
            syncAudio();
          }
          return;
        }
      } else if (now() - t0 > MENU_WAIT_MAX_S) {
        postMatch('revealTimeout', {});
        return;
      }
      requestAnimationFrame(wait);
    };
    requestAnimationFrame(wait);
  }

  // 導播接手過之後，場景指令會帶要不要露出遊戲（沒接手的演出不帶，照開賽流程露出）。
  // live：進行中的比賽，切過備援畫面後要重新露出；result：賽後畫面；off：那一場已經放棄，藏起來也不出聲，等下一次開賽再露出
  function showGame(name, game) {
    const c = document.body.classList;
    if (game === 'off') { revealSeq += 1; c.remove('game-on'); return; }
    if (name !== 'main' || !begun || stopped || c.contains('game-on')) return;
    if (matchOn) revealWhenPainted();
    else { c.add('game-on'); syncAudio(); }
  }

  // 開賽：重開還沒完成時先記下來，等新遊戲載入、閘門放行後才開（不在舊遊戲上開始）
  function requestStart(no) {
    if (stopped) return;
    if (PS) PS.request(no);   // 重開或閘門還擋著就等；作廢規則在 web/playstate.js
  }
  // 比賽事件：帶上發生當時是第幾場，伺服器只採用目前這一場的（同一頁重打時，上一場的倒數或賽果可能晚到）
  function postMatch(name, data) { return post('/api/game', { name, data, match: matchNo }); }
  function begin(no) {
    if (stopped) return;
    matchNo = no;
    if (warmCtl) warmCtl.cancel();   // 開賽後不再暖機
    const u = G.ui;
    u.store.players = 'bot'; u.players = 'bot';
    u.botDiff = Math.random() < 0.5 ? 'medium' : 'hard';
    u.h.onStart(u.mode, 'standard', true, u.botDiff);
    G.bot0.reset(u.botDiff);
    matchOn = begun = true;
    everStarted = true; title = null; setTitleSub();
    revealWhenPainted();                      // 比賽開始後才露出遊戲畫面（先在等待畫面底下開始）
    leadState = { leader: null };
    postMatch('start', {});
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
      postMatch('leadChange', { a: N[r.event.newLeader], b: N[r.event.oldLeader] });
    }
  }, 250);

  function reloadGame(s, failAt) {
    // failAt 是伺服器送指令當下的故障狀態；頁面的輪詢狀態可能還是舊的，只在沒有這個欄位時才用它
    const cur = $('game').contentWindow;
    pendingReload = { seq: s, fail: failAt, oldDoc: cur && cur.document }; matchOn = begun = false; matchNo = 0; revealSeq += 1;
    document.body.classList.remove('game-on');
    syncAudio();
    $('game').src = '/shared/snake.html?r=' + Date.now();
  }

  function forward(t, d) {
    if (FAULT.game_freeze) return;
    if (t === 'tenSeconds') {   // 比賽剩最後十秒：同分與否由這裡判斷，送給伺服器決定用哪一句
      const p = G.game.players;
      return postMatch('tenSeconds', { tie: (p[0].score || 0) === (p[1].score || 0) });
    }
    if (t === 'matchEnd') {
      matchOn = false;
      const p = G.game.players;
      const winner = d.winner === 0 ? 'p1' : d.winner === 1 ? 'p2' : 'draw';
      const margin = Math.abs((p[0].score || 0) - (p[1].score || 0));
      return postMatch('matchEnd', { winner, margin });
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
    postMatch(name, names);
  }

  // 每秒送一次「還活著」，但只在遊戲更新有前進時送：遊戲丟例外或凍住時，伺服器會看到沉默超過 5 秒。
  // 倒數、暫停、結算、暖機、重開時遊戲的更新照跑，所以不會誤判。
  // 播出頁在背景（分頁切走）：背景期間瀏覽器不再排畫面，比賽沒有前進，回報給引擎（不算沉默、不重開，只通知導播）
  // 頁面正在關閉或重新整理時不回報 hidden（舊頁面的背景不該算到新頁面上）；新頁面載入時一律回報目前狀態
  let unloading = false;
  window.addEventListener('beforeunload', () => { unloading = true; });
  const reportVisibility = () => { if (!(unloading && document.hidden)) post('/api/game', { name: document.hidden ? 'hidden' : 'visible', data: {} }); };
  document.addEventListener('visibilitychange', reportVisibility);
  let aliveSent = -1;
  setInterval(() => {
    if (!matchOn || !G || stopped || progress() === aliveSent) return;
    aliveSent = progress();
    postMatch('alive', { left: G.game.remaining });   // left：比賽剩幾秒，伺服器用來把剩十秒前的位置留給倒數
  }, 1000);

  // ---- 主持人表情與嘴型 ----
  // 頻道是同一個瀏覽器裡所有頁面共用的：只有播出頁啟動（startPlayer），失去資格就停止並關閉（lose）；預覽頁完全不送
  let CH = null, faceTimer = null;
  function startFace() {
    if (faceTimer || LOST) return;
    CH = new BroadcastChannel('anime25d-camera');
    faceTimer = setInterval(sendFace, 40);
  }
  function stopFace() {
    if (faceTimer) { clearInterval(faceTimer); faceTimer = null; }
    if (CH) { CH.close(); CH = null; }
  }
  // 眨眼：照 ai-host（live.html）的節奏，每 2 到 5.5 秒閉眼 0.13 秒；說話、待機、備援都一樣
  let blinkAt = -9, nextBlink = 0;
  function sendFace() {
    const t = now(), talk = t < talkUntil ? 1 : 0;
    if (t > nextBlink) { blinkAt = t; nextBlink = t + 2 + Math.random() * 3.5; }
    const bl = t - blinkAt < 0.13 ? 0 : 1;
    const e = Math.max(0, 1 - (t - moodAt) / 3.5);
    const wow = mood === 'wow' ? e : 0, oops = mood === 'oops' ? e : 0, joy = mood === 'joy' ? e : 0;
    const mic = talk ? Math.abs(Math.sin(t * 11) * 0.8 + Math.sin(t * 7) * 0.2) : 0;
    const look = talk && Math.sin(t * 0.7) > -0.2 ? 0 : -0.55;
    CH.postMessage({ type: 'face', at: Date.now(), cam: { live: true, ax: look * 0.75 + Math.sin(t * 0.9) * 0.08,
      ay: Math.sin(t * 1.3) * 0.07 + mic * 0.16 - oops * 0.25, az: Math.sin(t * 0.6) * 0.12 + wow * 0.22 * Math.sin(t * 5) + oops * 0.22,
      eL: bl * (1 - joy * 0.25), eR: bl * (1 - joy * 0.25), mo: 0, ex: look * 0.9, ey: 0, br: wow * 0.9 + joy * 0.4 - oops * 0.35,
      mf: joy * 0.7 + 0.15 - oops * 0.4, mic, micw: Math.sin(t * 9) * 0.3 * mic } });
  }

  // ---- 指令輪詢與回執 ----
  async function handle(d) {
    switch (d.kind) {
      case 'scene': setScene(d.scene, d.title, d.game); break;
      case 'subtitle': queueSub(d); break;
      case 'clear_subtitle': {
        cutSpeech();
        if (RG) RG.cancel('clear');   // 接手或停止：閘門立刻放行，不留暫停狀態
        clearTimeout(capTimer);
        $('cap').classList.remove('on'); talkUntil = 0;
        break;
      }
      // 延後 0.7 秒才開始比賽：讓 B4 的台詞先開口，避免遊戲開場的重負載拖慢語音起播
      case 'start_match': requestStart(d.match); break;
      case 'reload_game': if (stopped) break; if (PS) PS.newReload(); if (RG) RG.start(d.seq, d.fail); else reloadGame(d.seq, d.fail); break;
      case 'stop': doStop(); break;
      case 'takeover': if (PS) PS.cancel(); break;   // 導播接手：等待中的開賽作廢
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
      if (LOST) return;
      const list = await getJSON('/api/next?after=' + seq + '&pid=' + encodeURIComponent(PID));
      if (list && list.error === 'not_owner') { lose(); return; }
      for (const d of list) {
        seq = Math.max(seq, d.seq);
        try { await handle(d); } catch (e) { console.error('directive ' + d.kind + ' failed: ' + (e && e.message)); }
      }
    } catch (e) { /* 伺服器暫時連不上就下一輪再試 */ }
    if (!LOST) setTimeout(pump, 200);
  }
  async function pollState() {
    try {
      const s = await getJSON('/api/state');
      Object.assign(FAULT, s.fault || {});
      // 只有主持人與遊戲都載入完成，且還沒開演，才露出「開始演出」
      $('start').hidden = !(s.phase === 'ready' && G && hostReady() && voicesReady);
      // 載入完成＝遊戲、人物、語音都就緒（語音缺檔也算處理完，見 preloadVoices）；只看真的就緒，不看場景。
      // 一就緒馬上回報，之後每次心跳都帶上，只會從假變真：伺服器的寬限回到前景 5 秒；換頁時節目從這一刻接著走
      if (!LOADED && G && hostReady() && voicesReady) { LOADED = true; beat(); }
      if (!$('start').hidden) warmShaders();   // 開始按鈕露出時（等待畫面蓋著）先預編
    } catch (e) { /* 忽略 */ }
    if (!LOST) setTimeout(pollState, 500);
  }

  // ---- 安全畫面：純 DOM 計時，不依賴遊戲或模型 ----
  setInterval(() => {
    const d = new Date(), p = (n, w = 2) => String(n).padStart(w, '0');
    $('clock').textContent = `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${Math.floor(d.getMilliseconds() / 100)}`;
  }, 100);
  // 心跳每秒帶上目前是否在背景：伺服器以它為準修正（漏掉一次 visible／hidden 事件也會自己恢復）
  let beatTimer = null;
  const beat = () => { hb++; $('hbn').textContent = hb; post('/api/heartbeat', { scene: document.body.dataset.scene, hidden: document.hidden && !unloading, loaded: LOADED }); };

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
    const c = getCtx();
    // 音訊恢復最多等 RESUME_MAX_S 秒：resume() 永不回應也不能擋住開演（之後只出字幕）
    if (c && c.state !== 'running') {
      try { await Promise.race([c.resume(), new Promise((r) => setTimeout(r, RESUME_MAX_S * 1000))]); } catch (e) { /* 沒有音訊就走退路（字幕照常） */ }
    }
    await post('/api/start', {});
  };
  $('game').addEventListener('load', setupGame);

  // 開頁時登記為播出頁：成功就開演；被拒時顯示「等待原播出頁離開」並重試，直到伺服器說原播出頁還活著（preview）或原播出頁逾時後接手
  // 被拒的第一次就顯示「等待原播出頁離開」；伺服器說 preview（原播出頁還活著）就停止重試，變成預覽頁
  async function claimPage() {
    for (;;) {
      const r = await postRaw('/api/page', { hidden: document.hidden });
      if (r.owner) return true;
      if (r.reason === 'preview') return false;
      setOverlay('等待原播出頁離開……');
      await new Promise((res) => setTimeout(res, 1000));
    }
  }
  function startPlayer() {
    const ov = $('preview');   // 等待說明（登記前顯示）：成為播出頁後一定要拿掉，否則會蓋住播出畫面
    if (ov) ov.remove();
    $('game').src = '/shared/snake.html';
    $('host').src = '/shared/rig/index.html?obs=1&model=host.psd';
    slowHost();
    startFace();
    reportVisibility();
    beat();
    beatTimer = setInterval(beat, 1000);
    setupGame();
    pump();
    pollState();
    preloadVoices();
  }
  // 說明畫面：等待原播出頁離開、確定是預覽頁、或播出已換到另一頁（同一個元素，只換文字）
  function setOverlay(text) {
    let d = $('preview');
    if (!d) {
      d = document.createElement('div');
      d.id = 'preview';
      d.style.cssText = 'position:fixed;inset:0;background:#111;color:#fff;display:flex;align-items:center;justify-content:center;font-size:28px;z-index:99999;text-align:center;padding:24px';
      document.body.appendChild(d);
    }
    d.textContent = text;
  }
  function showPreview() { setOverlay('已有另一個播出頁，這一頁不播出'); }
  // 播出頁失去資格（被另一頁接手，或伺服器重啟後這頁沒有重新整理）：立刻停下，不再送事件、不再收指令、不再出聲
  function lose() {
    if (LOST) return;
    LOST = true;
    OWNER = false;
    if (beatTimer) clearInterval(beatTimer);
    stopFace();
    doStop();   // 與緊急停止同一套：stopped、清掉排隊、切掉目前語音、語音增益設為 0（之後不再 resume、不再建立語音來源）
    try { const c = getCtx(); if (c && c.suspend) c.suspend(); } catch (e) { /* 忽略 */ }
    document.querySelectorAll('audio, video').forEach((el) => { try { el.pause(); } catch (e) { /* 忽略 */ } });
    try { $('game').src = 'about:blank'; $('host').src = 'about:blank'; } catch (e) { /* 忽略 */ }
    setOverlay('播出已換到另一頁，請重新整理');
  }
  // 舊頁關閉或重新整理時讓位（keepalive，頁面卸載時也能送出）；通知遺失時伺服器用心跳逾時判斷
  window.addEventListener('pagehide', () => {
    if (!OWNER) return;
    fetch('/api/page', { method: 'POST', keepalive: true,
      headers: { 'X-Show-Control': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify({ pid: PID, release: true }) }).catch(() => {});
  });
  claimPage().then((ok) => { OWNER = ok; if (ok) startPlayer(); else showPreview(); });
})();
