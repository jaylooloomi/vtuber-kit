// 字幕與語音同步（Web Audio）：語音解碼後排定時間播放，字幕在「人聲真正出聲」的時刻才出現。
// 出聲時刻 = 排程的起點 + 人聲起點（onset，5% 峰值定義，與 tools/voice_trim.py 相同）換算到瀏覽器時鐘，
// 並用音訊輸出時鐘（getOutputTimestamp）扣掉輸出延遲。
// 沒有語音、解碼失敗、音訊沒啟動：字幕立刻照常出現（不等語音），不留任何延後的計時器。
// 只給 player.js 用；純邏輯，tests/subaudio_scenario.js 用假的音訊環境測。
(function () {
  'use strict';
  const LEAD_S = 0.03;       // 排程時預留的緩衝（秒），讓 start() 來得及
  const MAX_WAIT_S = 0.5;    // 字幕等待出聲的上限（秒）；估計值再晚也最多等這麼久
  // 字幕比估計的出聲時刻提早這麼多排程：頁面實測「字幕改 DOM → 畫面畫出」中位數 17 毫秒（約一格），讓字幕正好在出聲那一格畫出來
  const PAINT_LEAD_S = 0.017;
  const ONSET_RATIO = 0.05;  // 人聲起點：第一個達到峰值 5% 的取樣

  // 解碼後的 AudioBuffer → 人聲起點（秒）；完全沒有聲音回 null
  function onsetOf(buf) {
    let pk = 0;
    const chans = [];
    for (let c = 0; c < buf.numberOfChannels; c++) {
      const d = buf.getChannelData(c);
      chans.push(d);
      for (let i = 0; i < d.length; i++) { const a = Math.abs(d[i]); if (a > pk) pk = a; }
    }
    if (pk === 0) return null;
    const thr = ONSET_RATIO * pk;
    let first = Infinity;
    for (const d of chans) {
      for (let i = 0; i < d.length && i < first; i++) { if (Math.abs(d[i]) >= thr) { first = i; break; } }
    }
    return first === Infinity ? null : first / buf.sampleRate;
  }

  // 音訊輸出時鐘：取樣 t（音訊時鐘）實際送到喇叭的瀏覽器時間（秒）
  function audibleAt(ctx, t, now) {
    const ts = typeof ctx.getOutputTimestamp === 'function' ? ctx.getOutputTimestamp() : null;
    if (ts && ts.performanceTime > 0 && ts.contextTime > 0) return ts.performanceTime / 1000 + (t - ts.contextTime);
    return now() + (t - ctx.currentTime) + (ctx.outputLatency || ctx.baseLatency || 0);
  }

  // deps：now()（秒，瀏覽器時鐘）、later(fn, ms)→id、clear(id)、getCtx()→AudioContext 或 null、
  //       log(name, phase, ms?)（紀錄；只有有語音檔的句子才記）
  function create(deps) {
    const { now, later, clear, getCtx, log } = deps;
    const bufs = {};   // 檔名 → { buf, onset }

    // 預先載入（開演前）：fetchBuf(name) 回傳 ArrayBuffer；失敗的檔就不放進來（之後走退路）
    async function load(name, fetchBuf) {
      const ctx = getCtx();
      if (!ctx || !ctx.decodeAudioData) return false;
      try {
        const ab = await fetchBuf(name);
        const buf = await ctx.decodeAudioData(ab);
        bufs[name] = { buf, onset: onsetOf(buf) };
        return true;
      } catch (e) {
        return false;
      }
    }
    function has(name) { return !!(name && bufs[name]); }

    // 播一句。cb.onCaption：字幕該出現的時刻；cb.onEnd：這句結束（佇列可以接下一句）。
    // 回傳 handle，交給 cancel() 取消（取消後字幕不會再出現，onEnd 也不會再呼叫）。
    function play(name, cb) {
      const h = { name: name || null, done: false, timer: null, src: null };
      if (!name) {                       // 這句沒有語音：字幕立刻出現，不排佇列
        h.timer = later(() => { h.timer = null; if (h.done) return; h.done = true; cb.onCaption(); cb.onEnd(); }, 0);
        return h;
      }
      const ctx = getCtx();
      const e = bufs[name];
      if (!e || e.onset === null || !ctx || ctx.state !== 'running') {
        // 退路：沒有語音、解碼失敗、或音訊沒啟動 → 字幕照常出現，不等語音
        log(name, !e || e.onset === null ? 'error' : 'blocked');
        h.timer = later(() => { h.timer = null; if (h.done) return; h.done = true; log(name, 'sub'); cb.onCaption(); cb.onEnd(); }, 0);
        return h;
      }
      const src = ctx.createBufferSource();
      src.buffer = e.buf;
      src.connect(ctx.destination);
      const startAt = ctx.currentTime + LEAD_S;
      src.onended = () => { if (h.done) return; h.done = true; log(name, 'end'); cb.onEnd(); };
      src.start(startAt);
      h.src = src;
      log(name, 'play');                 // 叫播放的時刻（瀏覽器時鐘，毫秒）
      const t = now();
      const audibleS = audibleAt(ctx, startAt + e.onset, now);   // 估計的實際出聲時刻（瀏覽器時鐘，秒）
      log(name, 'audible', Date.now() + Math.round((audibleS - t) * 1000));
      const wait = Math.min(Math.max(audibleS - PAINT_LEAD_S - t, 0), MAX_WAIT_S);
      h.timer = later(() => { h.timer = null; if (h.done) return; log(name, 'sub'); cb.onCaption(); }, wait * 1000);
      return h;
    }

    // 取消：字幕等待中就不出現；正在播的就停下（紀錄 cut）
    function cancel(h) {
      if (!h || h.done) return;
      h.done = true;
      if (h.timer != null) { clear(h.timer); h.timer = null; }
      if (h.src) {
        h.src.onended = null;
        try { h.src.stop(); } catch (e) { /* 已經結束 */ }
        log(h.name, 'cut');
      }
    }

    return { load, has, play, cancel, _audibleAt: audibleAt, _onsetOf: onsetOf };
  }

  window.OfflineSubAudio = { create, LEAD_S, MAX_WAIT_S, PAINT_LEAD_S, ONSET_RATIO, onsetOf, audibleAt };
})();
