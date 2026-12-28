// 著色器暖機（只在遊戲被備援畫面蓋著時執行）。
// 比賽中第一次出現的三種程式變體（用快取鍵量到）：(1) InstancedMesh 第一次有個別顏色 (instanceColor)；
// (2) 物理材質第一次有清漆 (clearcoat 0→1)；(3) 平面著色的物理材質變體。
// 做法：暫時把場景設成比賽中的狀態、呼叫 renderer.compile 建立程式，再逐格呼叫 program.getUniforms() 完成連結等待，最後全部還原。
// 原則：不發遊戲事件、不改遊戲狀態、不 dispose 材質、不動 snake.html；每格只做一小段；有時限；失敗一律還原並停止，照常開賽。
(function (root) {
  const WARM_MAX_S = 15;     // 總時限（秒）
  const RETRY_MS = 200;      // 主持人說話時，暖機延後再試的間隔

  // env: { now() 秒, raf(fn), later(fn, 毫秒), speaking() 布林, log(訊息, 錯誤) }
  // 回傳控制物件 { state, cancel() }；G 沒有可用的渲染器時回傳 null。
  function warm(G, env) {
    const w = G && G.world, cam = G && G.cameraRig && G.cameraRig.camera;
    if (!w || !w.renderer || !w.scene || !cam) return null;
    const r = w.renderer, scene = w.scene;
    const deadline = env.now() + WARM_MAX_S;
    const state = { stopped: false, reason: null, compiled: false, linked: 0, list: [] };

    function stop(reason) {
      if (state.stopped) return;
      state.stopped = true; state.reason = reason; state.list = [];
    }

    // 階段一：同步建立程式（一次完成，中間不讓出）
    function compileStage() {
      const undo = [], dums = [];
      let ok = false;
      try {
        scene.traverse((o) => {
          if (o.isInstancedMesh && !o.instanceColor && o.material && o.material.color) {
            const C = o.material.color.constructor;
            o.setColorAt(0, new C(1, 1, 1));           // 只為了建立 instanceColor；預設值本來就是白色
            undo.push(() => { o.instanceColor = null; });
          }
          const ms = Array.isArray(o.material) ? o.material : [o.material];
          for (const m of ms) {
            if (m && m.isMeshPhysicalMaterial && !m.clearcoat) {
              m.clearcoat = 1e-6;                      // 取得清漆變體；值極小，還原為 0
              undo.push(() => { m.clearcoat = 0; });
            }
          }
          if (!o.visible) { o.visible = true; undo.push(() => { o.visible = false; }); }
        });
        // 暫時物件：同類的物理材質，平面著色與否各一個；只為了編譯，編完即移除；材質不 dispose（會丟掉程式）
        let phys = null, geo = null;
        scene.traverse((o) => {
          if (!phys && o.material && !Array.isArray(o.material) && o.material.isMeshPhysicalMaterial) phys = o.material.constructor;
          if (!geo && o.isMesh && o.geometry && !o.isInstancedMesh) geo = { g: o.geometry, M: o.constructor };
        });
        if (phys && geo) {
          for (const flat of [false, true]) {
            const dd = new geo.M(geo.g, new phys({ clearcoat: 1e-6, flatShading: flat }));
            dums.push(dd);
            scene.add(dd);                             // 加入後一定進 finally 移除
          }
        }
        const prevT = r.getRenderTarget();
        r.setRenderTarget(null);                       // 程式快取鍵含輸出目標，與實際畫面一致
        try { r.compile(scene, cam); }
        finally { r.setRenderTarget(prevT); }
        ok = true;
      } catch (e) {
        env.log('shader warm-up: compile failed', e);
      } finally {
        for (const dd of dums) { try { scene.remove(dd); } catch (_) { /* 移除失敗不能卡住節目 */ } }
        for (const f of undo.reverse()) { try { f(); } catch (_) { /* 還原失敗不能卡住節目 */ } }
      }
      if (!ok) { stop('compile'); return; }
      state.compiled = true;
      state.list = (r.info.programs || []).slice();
      env.raf(linkStep);
    }

    // 階段二：逐格連結等待，每格一個程式
    function linkStep() {
      if (state.stopped) return;
      if (env.now() > deadline) { stop('timeout'); return; }
      if (env.speaking()) { env.later(linkStep, RETRY_MS); return; }
      const pr = state.list.shift();
      if (!pr) { stop('done'); return; }
      try {
        if (pr.getUniforms) pr.getUniforms();
        state.linked++;
      } catch (e) {
        env.log('shader warm-up: link failed', e);
        stop('link');
        return;
      }
      env.raf(linkStep);
    }

    function start() {
      if (state.stopped) return;
      if (env.now() > deadline) { stop('timeout'); return; }
      if (env.speaking()) { env.later(start, RETRY_MS); return; }
      compileStage();
    }
    env.raf(start);
    return { state, cancel() { stop('cancel'); } };
  }

  root.OfflineWarmup = { warm, WARM_MAX_S, RETRY_MS };
})(typeof window !== 'undefined' ? window : globalThis);
