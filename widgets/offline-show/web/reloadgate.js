// 重新載入遊戲時的說話閘門（純邏輯，不碰 DOM；由 player.js 接上實際的語音、字幕與 iframe）。
// 規則：
//   1. 收到 reload_game：先暫停之後的字幕與語音（排隊照收，不丟）。
//   2. 還在說話就等這句講完再動手，最多等 SPEECH_MAX_S 秒；接手或停止（cancel）時不用等。
//   3. 動手前把字幕收掉（clearCaption），再換 iframe（swap）。
//   4. 等載入結果（loaded）；成功或失敗後，連續 SETTLE_FRAMES 格的間隔都小於 GAP_MS 毫秒才放行，最多再等 SETTLE_MAX_S 秒。
//   5. 載入一直沒有回應：換 iframe 後 LOAD_MAX_S 秒就放行，主持人可以繼續說話（備援卡仍顯示）。
//   6. 同一時間只有一個閘門；新的 reload_game 會取代舊的（舊的計時器全部失效）。
//   7. cancel() 立刻放行，不留暫停狀態。
(function () {
  const SPEECH_MAX_S = 6, LOAD_MAX_S = 3, SETTLE_MAX_S = 1, SETTLE_FRAMES = 3, GAP_MS = 50, POLL_S = 0.05,
    CLEAR_FRAMES = 3, CLEAR_MS = 150, CLEAR_MAX_S = 1;

  function create(deps) {
    // deps: now()（秒）、raf(cb)（cb 收到 rAF 時間戳，毫秒）、later(fn, ms)、clear(id)、
    //       speaking()（目前有語音在播）、clearCaption()、swap(seq, fail)、onRelease(seq, reason)、onPhase(seq, phase)
    let gate = null;   // 目前這一個閘門
    let seqNo = 0;

    function timer(g, ms, fn) {
      const id = deps.later(() => { if (gate === g) fn(); }, ms);
      g.timers.push(id);
    }
    function clearTimers(g) {
      g.timers.forEach((id) => deps.clear(id));
      g.timers = [];
    }
    function release(g, reason) {
      if (gate !== g) return;
      clearTimers(g);
      g.state = 'released';
      gate = null;
      if (deps.onRelease) deps.onRelease(g.seq, reason);
    }
    function phase(g, p) {
      g.state = p;
      if (deps.onPhase) deps.onPhase(g.seq, p);
    }

    function pollSpeech(g) {
      const t = deps.now();
      if (!deps.speaking() || t - g.startAt >= SPEECH_MAX_S) return clearThenSwap(g);
      timer(g, POLL_S * 1000, () => pollSpeech(g));
    }
    // 先收掉字幕，等畫面真的畫掉（至少 CLEAR_FRAMES 格 rAF 且至少 CLEAR_MS 毫秒）才換 iframe；
    // 不然字幕框還在畫面上，換 iframe 的卡住會蓋住它的消失。
    function clearThenSwap(g) {
      deps.clearCaption();
      phase(g, 'clear');
      g.clearAt = deps.now();
      g.clearFrames = 0; g.clearLast = null;
      timer(g, CLEAR_MAX_S * 1000, () => { if (g.state === 'clear') swapNow(g); });   // 安全上限：畫面凍住時也不能一直等
      const step = (ts) => {
        if (gate !== g || g.state !== 'clear') return;
        g.clearFrames += 1;
        if (g.clearFrames >= CLEAR_FRAMES && (deps.now() - g.clearAt) * 1000 >= CLEAR_MS) return swapNow(g);
        deps.raf(step);
      };
      deps.raf(step);
    }
    function swapNow(g) {
      phase(g, 'loading');
      deps.swap(g.seq, g.fail);
      timer(g, LOAD_MAX_S * 1000, () => release(g, 'load_timeout'));
    }

    function start(seq, fail) {
      if (gate) { clearTimers(gate); gate = null; }        // 新的取代舊的
      const g = { seq, fail: !!fail, state: 'speech', startAt: deps.now(), timers: [], frames: 0, last: null };
      gate = g;
      if (deps.onPhase) deps.onPhase(seq, 'speech');
      pollSpeech(g);
      return g;
    }

    // 載入結果已經回來（成功或失敗都一樣）：等畫面順暢再放行
    function loaded(seq) {
      const g = gate;
      if (!g || g.seq !== seq || g.state !== 'loading') return false;
      clearTimers(g);
      phase(g, 'settle');
      g.frames = 0; g.last = null;
      timer(g, SETTLE_MAX_S * 1000, () => release(g, 'settle_timeout'));
      const step = (ts) => {
        if (gate !== g || g.state !== 'settle') return;
        if (g.last !== null && ts - g.last < GAP_MS) g.frames += 1; else if (g.last !== null) g.frames = 0;
        // 第一格只拿來當基準，不算數
        g.last = ts;
        if (g.frames >= SETTLE_FRAMES) return release(g, 'smooth');
        deps.raf(step);
      };
      deps.raf(step);
      return true;
    }

    // 接手或停止：不等語音，立刻放行
    function cancel(reason) {
      if (!gate) return false;
      release(gate, reason || 'cancel');
      return true;
    }

    function holding() { return !!gate; }
    function current() { return gate ? { seq: gate.seq, state: gate.state } : null; }

    return { start, loaded, cancel, holding, current, _id: () => ++seqNo };
  }

  // LIMITS：播出頁每一段的上限（秒）。最長總時間 = 加總，tests/test_timeouts_stop.py 用它對照伺服器與導播的時限。
  window.OfflineReloadGate = {
    create,
    SPEECH_MAX_S, LOAD_MAX_S, SETTLE_MAX_S, SETTLE_FRAMES, GAP_MS, CLEAR_FRAMES, CLEAR_MS, CLEAR_MAX_S,
    LIMITS: { SPEECH_MAX_S, CLEAR_MAX_S, LOAD_MAX_S, SETTLE_MAX_S },
  };
})();
