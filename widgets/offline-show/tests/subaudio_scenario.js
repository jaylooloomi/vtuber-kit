// 字幕與語音同步模組的行為測試（由 tests/test_subaudio.py 呼叫：node subaudio_scenario.js <subaudio.js 路徑>）。
// 假的時鐘與計時器、假的 AudioContext（可設輸出延遲）。輸出每個情境的結果（ok 或失敗原因）。
const path = require('path');
const assert = require('assert');
global.window = {};
require(path.resolve(process.argv[2]));
const S = global.window.OfflineSubAudio;

// 模擬時鐘：clock 是瀏覽器時間（秒）；計時器只在 advance() 時觸發
function makeWorld({ latency = 0, state = 'running', decodeFail = false } = {}) {
  let clock = 100;
  let id = 0;
  let timers = [];
  const now = () => clock;
  const later = (fn, ms) => { const t = { id: ++id, at: clock + ms / 1000, fn }; timers.push(t); return t.id; };
  const clear = (tid) => { timers = timers.filter((t) => t.id !== tid); };
  const advance = (s) => {
    const end = clock + s;
    for (;;) {
      timers.sort((a, b) => a.at - b.at);
      const t = timers[0];
      if (!t || t.at > end) break;
      timers.shift();
      clock = Math.max(clock, t.at);
      t.fn();
    }
    clock = end;
  };
  const logs = [];
  const ctx = {
    state, ctxStart: 0, latency,
    get currentTime() { return clock - this.ctxStart; },
    outputLatency: latency, baseLatency: 0,
    decodeAudioData: async (ab) => {
      if (decodeFail) throw new Error('decode');
      return ab;
    },
    resumeCalls: 0,
    resume() { ctx.resumeCalls += 1; return Promise.resolve(); },   // 不改 state：救不救得回來由測試決定
    sources: [],
    createGain() { return { gain: { value: 1 }, connect() {} }; },
    createBufferSource() {
      const src = { buffer: null, started: null, stopped: false, onended: null, dest: null,
        connect(d) { this.dest = d; }, start(at) { this.started = at; },
        stop() { this.stopped = true; } };
      ctx.lastSrc = src;
      ctx.sources.push(src);
      return src;
    },
    destination: {},
  };
  // 輸出時鐘：取樣時間 c 在瀏覽器時間 (c + ctxStart + latency)
  ctx.getOutputTimestamp = function () {
    return { contextTime: this.currentTime - latency, performanceTime: (clock) * 1000 };
  };
  const api = S.create({ now, later, clear, getCtx: () => ctx, log: (n, p, ms) => logs.push([n, p]) });
  return { api, ctx, advance, logs, now, set clock(v) { clock = v; }, get clock() { return clock; }, timers: () => timers };
}

// 一段假的 AudioBuffer：onset 秒之前是 0，之後是 1
function fakeBuf(onset, dur = 2, sr = 1000) {
  const n = dur * sr;
  const d = new Float32Array(n);
  for (let i = Math.round(onset * sr); i < n; i++) d[i] = 1;
  return { numberOfChannels: 1, sampleRate: sr, getChannelData: () => d, length: n, duration: dur };
}

async function loaded(w, name, onset) {
  // 直接放進快取：decodeAudioData 回傳的就是假的 buffer
  w.ctx.decodeAudioData = async () => fakeBuf(onset);
  await w.api.load(name, async () => new ArrayBuffer(8));
}

const cases = {};
async function run(name, fn) {
  try { await fn(); cases[name] = 'ok'; } catch (e) { cases[name] = 'FAIL: ' + (e && e.message); }
}

(async () => {
  await run('caption_follows_audible_time_with_output_delay', async () => {
    const at = {};
    for (const lat of [0, 0.2]) {
      const w = makeWorld({ latency: lat });
      await loaded(w, 'a.mp3', 0.1);
      let capAt = null;
      w.api.play('a.mp3', { onCaption: () => { capAt = w.now(); }, onEnd: () => {} });
      w.advance(3);
      assert.ok(capAt !== null, 'caption never shown');
      at[lat] = capAt;
    }
    // 同一段語音，輸出延遲多 0.2 秒 → 字幕也晚 0.2 秒（容許 1 毫秒誤差）
    assert.ok(Math.abs((at[0.2] - at[0]) - 0.2) < 0.002, JSON.stringify(at));
    // 字幕跟著的是人聲起點（排程起點 + 0.1 秒 onset）+ 輸出延遲的對應時間：不是叫播放的時刻
    assert.ok(at[0] > 100 + 0.1, 'caption must not be at play-call time');
    // 字幕比估計出聲時刻提早 PAINT_LEAD_S（實測的繪製延遲）：無延遲時，出聲 = 起點 0.03 + 人聲起點 0.1
    assert.ok(Math.abs(at[0] - (100 + 0.03 + 0.1 - S.PAINT_LEAD_S)) < 0.002, 'paint lead: ' + at[0]);
  });

  await run('no_caption_when_cancelled_while_waiting', async () => {
    const w = makeWorld({ latency: 0.3 });
    await loaded(w, 'a.mp3', 0.1);
    let capped = false, ended = false;
    const h = w.api.play('a.mp3', { onCaption: () => { capped = true; }, onEnd: () => { ended = true; } });
    w.advance(0.05);            // 還在等出聲
    w.api.cancel(h);
    w.advance(5);
    assert.strictEqual(capped, false);
    assert.strictEqual(ended, false);
    assert.ok(w.ctx.lastSrc.stopped, 'source must be stopped');
    assert.strictEqual(w.timers().length, 0, 'no pending timers left');
  });

  await run('cancel_while_playing_stops_source_and_logs_cut', async () => {
    const w = makeWorld();
    await loaded(w, 'a.mp3', 0.1);
    let ended = false;
    const h = w.api.play('a.mp3', { onCaption: () => {}, onEnd: () => { ended = true; } });
    w.advance(0.5);
    w.api.cancel(h);
    assert.ok(w.ctx.lastSrc.stopped);
    assert.deepStrictEqual(w.logs.slice(-1)[0], ['a.mp3', 'cut']);
    w.ctx.lastSrc.onended && w.ctx.lastSrc.onended();   // 即使停止事件晚到，也不再回呼
    assert.strictEqual(ended, false);
  });

  await run('natural_end_calls_onend_once', async () => {
    const w = makeWorld();
    await loaded(w, 'a.mp3', 0.1);
    let n = 0;
    w.api.play('a.mp3', { onCaption: () => {}, onEnd: () => { n += 1; } });
    w.advance(0.2);
    w.ctx.lastSrc.onended();
    w.ctx.lastSrc.onended();
    assert.strictEqual(n, 1);
  });

  await run('no_voice_file_shows_caption_at_once', async () => {
    const w = makeWorld();
    let capped = false, ended = false;
    w.api.play(null, { onCaption: () => { capped = true; }, onEnd: () => { ended = true; } });
    w.advance(0.01);
    assert.ok(capped && ended, 'fallback must show caption and end at once');
  });

  await run('decode_failure_falls_back_to_caption', async () => {
    const w = makeWorld({ decodeFail: true });
    const okLoad = await w.api.load('bad.mp3', async () => new ArrayBuffer(8));
    assert.strictEqual(okLoad, false);
    let capped = false;
    w.api.play('bad.mp3', { onCaption: () => { capped = true; }, onEnd: () => {} });
    w.advance(0.01);
    assert.ok(capped, 'caption must show when decode failed');
    assert.ok(w.logs.some((x) => x[1] === 'error'), 'error must be logged');
  });

  await run('audio_not_started_falls_back_to_caption', async () => {
    const w = makeWorld({ state: 'suspended' });
    await loaded(w, 'a.mp3', 0.1);
    let capped = false;
    w.api.play('a.mp3', { onCaption: () => { capped = true; }, onEnd: () => {} });
    w.advance(0.01);
    assert.ok(capped, 'caption must show when audio is not running');
    assert.ok(w.logs.some((x) => x[1] === 'blocked'));
    assert.strictEqual(w.ctx.lastSrc, undefined, 'no source may be created while suspended');
  });

  await run('wait_is_capped_so_caption_is_never_late_by_more_than_limit', async () => {
    const w = makeWorld({ latency: 2 });      // 輸出延遲異常大
    await loaded(w, 'a.mp3', 0.1);
    let capAt = null;
    const t0 = w.now();
    w.api.play('a.mp3', { onCaption: () => { capAt = w.now(); }, onEnd: () => {} });
    w.advance(5);
    assert.ok(capAt !== null);
    assert.ok(capAt - t0 <= S.MAX_WAIT_S + 0.001, 'caption waited ' + (capAt - t0));
  });

  await run('audible_and_play_are_logged_separately', async () => {
    const w = makeWorld({ latency: 0.2 });
    await loaded(w, 'a.mp3', 0.1);
    w.api.play('a.mp3', { onCaption: () => {}, onEnd: () => {} });
    const phases = w.logs.map((x) => x[1]);
    assert.ok(phases.includes('play') && phases.includes('audible'), JSON.stringify(phases));
    w.advance(2);
    assert.ok(w.logs.some((x) => x[1] === 'sub'));
  });

  await run('onset_is_five_percent_of_peak', async () => {
    assert.ok(Math.abs(S.onsetOf(fakeBuf(0.1)) - 0.1) < 0.002);
    assert.strictEqual(S.onsetOf({ numberOfChannels: 1, sampleRate: 1000, getChannelData: () => new Float32Array(10) }), null);
  });

  await run('guard_ends_line_when_onended_never_comes', async () => {
    const w = makeWorld();
    await loaded(w, 'a.mp3', 0.1);      // 語音 2 秒
    let n = 0;
    w.api.play('a.mp3', { onCaption: () => {}, onEnd: () => { n += 1; } });
    w.advance(2.5);
    assert.strictEqual(n, 0, 'must not end before the audio should have finished');
    w.advance(1.5);                      // 排程 0.03 + 語音 2 秒 + 保險 1 秒 = 3.03 秒後結束
    assert.strictEqual(n, 1, 'guard must end the line once');
    assert.ok(w.ctx.lastSrc.stopped, 'the stuck source must be stopped');
    w.advance(10);
    assert.strictEqual(n, 1, 'and never twice');
  });

  await run('suspend_midway_ends_line_once_and_nothing_replays', async () => {
    const w = makeWorld();
    await loaded(w, 'a.mp3', 0.1);
    let n = 0;
    w.api.play('a.mp3', { onCaption: () => {}, onEnd: () => { n += 1; } });
    w.advance(0.5);
    w.ctx.state = 'suspended';           // 播到一半音訊被系統中斷
    w.advance(3.5);
    assert.strictEqual(n, 1, 'line must end by its guard when audio stops');
    assert.ok(w.ctx.resumeCalls >= 1, 'must try resume()');
    assert.ok(w.ctx.lastSrc.stopped, 'stopped source must not come back later');
    w.ctx.state = 'running';             // 之後音訊恢復
    w.advance(5);
    assert.strictEqual(n, 1);
    assert.strictEqual(w.ctx.sources.length, 1, 'old line must not be replayed');
    let m = 0;
    w.api.play('a.mp3', { onCaption: () => {}, onEnd: () => { m += 1; } });
    w.advance(0.2);
    assert.strictEqual(w.ctx.sources.length, 2, 'a new line after recovery plays');
    w.ctx.lastSrc.onended();
    assert.strictEqual(m, 1);
  });

  await run('play_while_suspended_tries_resume_then_caption_only', async () => {
    const w = makeWorld({ state: 'suspended' });
    await loaded(w, 'a.mp3', 0.1);
    let capped = false;
    w.api.play('a.mp3', { onCaption: () => { capped = true; }, onEnd: () => {} });
    w.advance(0.01);
    assert.ok(capped, 'caption must show');
    assert.ok(w.ctx.resumeCalls >= 1, 'must try resume() when not running');
  });

  await run('mute_sets_voice_gain_to_zero_then_back', async () => {
    const w = makeWorld();
    await loaded(w, 'a.mp3', 0.1);
    w.api.setMuted(true);
    w.api.play('a.mp3', { onCaption: () => {}, onEnd: () => {} });
    w.advance(0.05);
    assert.ok(!w.ctx.lastSrc, 'muted voice must not create a source (stopped or lost)');
    w.api.setMuted(false);
    w.api.play('a.mp3', { onCaption: () => {}, onEnd: () => {} });
    w.advance(0.05);
    assert.strictEqual(w.ctx.lastSrc.dest.gain.value, 1, 'unmuted voice must be audible');
  });

  await run('instant_fallback_end_is_marked', async () => {
    const w = makeWorld();
    let flag = 'unset';
    w.api.play(null, { onCaption: () => {}, onEnd: (instant) => { flag = instant; } });
    w.advance(0.01);
    assert.strictEqual(flag, true, 'no-voice fallback must tell the caller it ended instantly');
    let flag2 = 'unset';
    w.api.play('bad.mp3', { onCaption: () => {}, onEnd: (instant) => { flag2 = instant; } });
    w.advance(0.01);
    assert.strictEqual(flag2, true, 'missing-audio fallback must tell the caller it ended instantly');
  });

  await run('muted_after_stop_never_resumes_or_creates_source', async () => {
    const w = makeWorld({ state: 'suspended' });   // 音訊沒在跑：沒有靜音時這裡會 resume
    w.api.setMuted(true);                           // 緊急停止／失去播出資格
    const before = w.ctx.resumeCalls, lastBefore = w.ctx.lastSrc;
    let ends = [];
    for (const n of ['a.mp3', 'b.mp3', 'c.mp3']) w.api.play(n, { onCaption: () => { throw new Error('no caption after stop'); }, onEnd: (i) => ends.push(i) });
    w.advance(5);
    assert.strictEqual(w.ctx.resumeCalls, before, 'muted play must not call resume()');
    assert.strictEqual(w.ctx.lastSrc, lastBefore, 'muted play must not create a voice source');
    assert.strictEqual(ends.length, 3, 'each muted line still ends so the queue cannot hang');
  });

  const bad = Object.entries(cases).filter(([, v]) => v !== 'ok');
  process.stdout.write(JSON.stringify(cases));
  process.exit(bad.length ? 1 : 0);
})();
