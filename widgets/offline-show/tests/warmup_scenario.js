// 暖機模組的行為測試（由 tests/test_warmup.py 呼叫：node warmup_scenario.js <warmup.js 路徑>）。
// 用假的場景、假的渲染器與假時鐘：檢查還原、失敗路徑、時限、說話中延後、指令穿插與取消。
const path = require('path');
const assert = require('assert');
global.window = {};
require(path.resolve(process.argv[2]));
const W = global.window.OfflineWarmup;

class Color { constructor(r = 0, g = 0, b = 0) { this.r = r; this.g = g; this.b = b; } }
class Phys {
  constructor(o = {}) { this.isMeshPhysicalMaterial = true; this.clearcoat = o.clearcoat || 0; this.flatShading = !!o.flatShading; this.color = new Color(); this.disposed = false; }
  dispose() { this.disposed = true; }
}
class Basic { constructor() { this.color = new Color(); this.disposed = false; } dispose() { this.disposed = true; } }
class Mesh { constructor(g, m) { this.isMesh = true; this.geometry = g; this.material = m; this.visible = true; } }
class Inst {
  constructor(m) { this.isInstancedMesh = true; this.material = m; this.instanceColor = null; this.visible = true; }
  setColorAt() { this.instanceColor = { set: true }; }
}
class Scene {
  constructor() { this.children = []; }
  add(o) { this.children.push(o); }
  remove(o) { this.children = this.children.filter((x) => x !== o); }
  traverse(fn) { for (const c of this.children.slice()) fn(c); }
}

// 假的排程：每個影格先跑到期的計時器，再跑影格回呼，之後加上該格的「卡頓時間」。
function makeSched() {
  let now = 0, cost = 0, tick = 0;
  let frames = [], timers = [];
  return {
    now: () => now,
    tick: () => tick,
    raf(fn) { frames.push(fn); },
    later(fn, ms) { timers.push({ at: now + ms / 1000, fn }); },
    cost(s) { cost += s; },
    run(maxTicks, hook) {
      while ((frames.length || timers.length) && tick < maxTicks) {
        tick++; now += 0.016;
        const due = timers.filter((t) => t.at <= now); timers = timers.filter((t) => t.at > now);
        for (const t of due) t.fn();
        if (hook) hook(tick);
        const cur = frames; frames = [];
        for (const fn of cur) fn();
        now += cost; cost = 0;
      }
    },
  };
}

function world(opts = {}) {
  const scene = new Scene();
  const phys = new Phys();
  const hidden = new Mesh({}, new Basic()); hidden.visible = false;
  const inst = new Inst(new Basic());
  scene.add(new Mesh({ tag: 'geo' }, phys));
  scene.add(hidden); scene.add(inst);
  const renderer = {
    info: { programs: [] }, rt: 'screen', compiles: 0, keysAtCompile: [], linkCalls: 0, linkPerTick: {},
    failCompile: !!opts.failCompile, failLinkAt: opts.failLinkAt || -1, linkCost: opts.linkCost || 0, sched: opts.sched,
    getRenderTarget() { return this.rt; }, setRenderTarget(t) { this.rt = t; },
    compile(sc) {
      if (this.failCompile) throw new Error('compile boom');
      this.compiles++;
      for (const o of sc.children) {
        if (!o.visible) continue;
        const parts = [];
        if (o.isInstancedMesh && o.instanceColor) parts.push('inst');
        const m = o.material;
        if (m && m.isMeshPhysicalMaterial) { parts.push('phys'); if (m.clearcoat > 0) parts.push('cc'); if (m.flatShading) parts.push('flat'); }
        if (parts.length === 0) parts.push('basic');
        const key = parts.join('+');
        this.keysAtCompile.push(key);
        if (!this.info.programs.some((p) => p.key === key)) {
          const self = this;
          this.info.programs.push({ key, getUniforms() {
            self.linkCalls++;
            self.linkPerTick[self.sched.tick()] = (self.linkPerTick[self.sched.tick()] || 0) + 1;
            if (self.failLinkAt === self.linkCalls) throw new Error('link boom');
            if (self.linkCost) self.sched.cost(self.linkCost);
          } });
        }
      }
    },
  };
  return { G: { world: { renderer, scene }, cameraRig: { camera: {} } }, scene, phys, hidden, inst, renderer };
}

function snapshot(w) {
  return {
    instanceColor: w.inst.instanceColor, clearcoat: w.phys.clearcoat, hiddenVisible: w.hidden.visible,
    children: w.scene.children.length, disposed: w.phys.disposed || w.inst.material.disposed,
  };
}
function expectRestored(w) {
  const s = snapshot(w);
  assert.strictEqual(s.instanceColor, null, 'instanceColor 未還原');
  assert.strictEqual(s.clearcoat, 0, 'clearcoat 未還原');
  assert.strictEqual(s.hiddenVisible, false, '可見狀態未還原');
  assert.strictEqual(s.children, 3, '暫時物件未移除');
  assert.strictEqual(s.disposed, false, '不應 dispose');
}
function env(sched, speakingUntil = 0) {
  return { now: sched.now, raf: sched.raf, later: sched.later, speaking: () => sched.now() < speakingUntil, log: () => {} };
}

const results = {};
function scenario(name, fn) {
  try { fn(); results[name] = 'ok'; } catch (e) { results[name] = 'FAIL: ' + e.message; process.exitCode = 1; }
}

scenario('normal run compiles all variants and restores everything', () => {
  const sched = makeSched();
  const w = world({ sched });
  const c = W.warm(w.G, env(sched));
  sched.run(500);
  assert.strictEqual(c.state.reason, 'done');
  for (const k of ['inst', 'phys+cc', 'phys+cc+flat', 'basic']) assert.ok(w.renderer.keysAtCompile.includes(k), '缺少變體 ' + k);
  assert.strictEqual(c.state.linked, w.renderer.info.programs.length);
  expectRestored(w);
});

scenario('compile failure removes temporary objects and restores state, no link', () => {
  const sched = makeSched();
  const w = world({ sched, failCompile: true });
  const c = W.warm(w.G, env(sched));
  sched.run(500);
  assert.strictEqual(c.state.reason, 'compile');
  assert.strictEqual(w.renderer.linkCalls, 0);
  expectRestored(w);
});

scenario('link failure stops at that program and restores state', () => {
  const sched = makeSched();
  const w = world({ sched, failLinkAt: 2 });
  const c = W.warm(w.G, env(sched));
  sched.run(500);
  assert.strictEqual(c.state.reason, 'link');
  assert.strictEqual(w.renderer.linkCalls, 2);
  expectRestored(w);
});

scenario('time limit stops link waits and restores state', () => {
  const sched = makeSched();
  const w = world({ sched, linkCost: 6 });
  const c = W.warm(w.G, env(sched));
  sched.run(2000);
  assert.strictEqual(c.state.reason, 'timeout');
  assert.ok(w.renderer.linkCalls < w.renderer.info.programs.length + 1);
  assert.ok(sched.now() <= W.WARM_MAX_S + 7, '超過時限太多：' + sched.now());
  expectRestored(w);
});

scenario('speaking delays compile until speech ends', () => {
  const sched = makeSched();
  const w = world({ sched });
  let compileAt = null;
  const orig = w.renderer.compile.bind(w.renderer);
  w.renderer.compile = (sc, cam) => { compileAt = compileAt ?? sched.now(); return orig(sc, cam); };
  const c = W.warm(w.G, env(sched, 1.0));
  sched.run(500);
  assert.strictEqual(c.state.reason, 'done');
  assert.ok(compileAt >= 1.0, '說話中就編譯了：' + compileAt);
  expectRestored(w);
});

scenario('directives run between warm steps; at most one link per frame; cancel stops', () => {
  const sched = makeSched();
  const w = world({ sched, linkCost: 0.05 });
  const c = W.warm(w.G, env(sched));
  const seen = [];
  sched.run(500, (tick) => {
    if (tick === 2) seen.push({ cmd: 'stop', linkedBefore: c.state.linked });
    if (tick === 3) seen.push({ cmd: 'take', linkedBefore: c.state.linked });
    if (tick === 3) c.cancel();
  });
  assert.strictEqual(seen.length, 2);
  for (const x of Object.values(w.renderer.linkPerTick)) assert.ok(x <= 1, '同一格連結超過一個程式');
  assert.strictEqual(c.state.reason, 'cancel');
  assert.ok(c.state.linked < w.renderer.info.programs.length, '取消後仍繼續連結');
  expectRestored(w);
});

scenario('no renderer means no work and no errors', () => {
  const sched = makeSched();
  assert.strictEqual(W.warm({ world: {} }, env(sched)), null);
});

console.log(JSON.stringify(results));
