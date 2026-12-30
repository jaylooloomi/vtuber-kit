// 效能探針（只給卡頓分析，OFFLINE_SHOW_PERF_PROBE 設定時才注入）：記錄超過 30 毫秒的影格、
// 影格內的 WebGL 同步呼叫（編譯、連結、貼圖上傳、緩衝上傳）與畫布尺寸改變（畫質切換會改尺寸）。
// 只包裝瀏覽器的 API，不改遊戲程式。資料存在最上層頁面的 __probe。
(function(){
  const P = (window.top.__probe ||= {frames: [], gl: [], canvas: [], programs: 0, frameCount: 0});
  const now = () => performance.now();
  const raf0 = window.requestAnimationFrame;
  window.requestAnimationFrame = function(cb){
    return raf0.call(window, function(t){
      const s = now(); P.frameCount++;
      try { return cb(t); } finally {
        const d = now() - s;
        if (d >= 30) P.frames.push({s: Math.round(s), d: Math.round(d * 10) / 10});
      }
    });
  };
  const names = ['getProgramInfoLog','compileShader','linkProgram','getProgramParameter','getShaderParameter','texImage2D','texSubImage2D',
                 'compressedTexImage2D','generateMipmap','bufferData','bufferSubData','readPixels','createProgram','useProgram','drawArrays','drawElements','drawArraysInstanced','drawElementsInstanced','clear'];
  for (const C of [window.WebGLRenderingContext, window.WebGL2RenderingContext]) {
    if (!C) continue;
    for (const n of names) {
      const o = C.prototype[n];
      if (typeof o !== 'function') continue;
      C.prototype[n] = function(...a){
        const s = now();
        try { return o.apply(this, a); } finally {
          const d = now() - s;
          if (n === 'createProgram') P.programs++;
          if (n === 'getProgramInfoLog' && d >= 50) {
            const sh = this.getAttachedShaders(a[0]) || [];
            P.slowPrograms = (P.slowPrograms || []).concat([{s: Math.round(s), d: Math.round(d), src: sh.map(x => (this.getShaderSource(x) || '').replace(/\s+/g, ' ').slice(0, 4000))}]);
          }
          if (n === 'useProgram') this.__p = a[0] ? (a[0].__id ||= ++P.progIds || (P.progIds = 1)) : null;
          if (d >= 1) P.gl.push({t: n, s: Math.round(s), d: Math.round(d * 100) / 100});
          if (/^draw/.test(n) && d >= 3) P.draws = (P.draws || []).concat([{t: n, s: Math.round(s), d: Math.round(d * 100) / 100, prog: this.__p || null}]);
        }
      };
    }
  }
  for (const k of ['width', 'height']) {
    const desc = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, k);
    Object.defineProperty(HTMLCanvasElement.prototype, k, {
      configurable: true, enumerable: desc.enumerable,
      get(){ return desc.get.call(this); },
      set(v){ P.canvas.push({s: Math.round(now()), what: k, v: v, old: desc.get.call(this), at: (new Error().stack || '').split('\n').slice(2, 5).map(x => x.trim().slice(0, 140))}); desc.set.call(this, v); }
    });
  }
})();
// 程式快取紀錄（只讀）：每 20 毫秒看一次遊戲渲染器的程式清單，新出現的程式記下時間與 cacheKey。
(function(){
  const P = window.top.__probe;
  const seen = new Set();
  setInterval(() => {
    const A = window.__APEX__;
    const info = A && A.world && A.world.renderer && A.world.renderer.info;
    if (!info || !info.programs) return;
    for (const p of info.programs) {
      if (seen.has(p)) continue;
      seen.add(p);
      const r = A.world.renderer;
      (P.programKeys ||= []).push({t: Math.round(performance.now()), key: String(p.cacheKey || ''), ocs: r.outputColorSpace, rt: r.getRenderTarget() ? 'rt' : 'screen', toneMap: r.toneMapping});
    }
  }, 20);
})();
// 個別顏色（InstancedMesh.instanceColor）從 null 變成有值的時間（只讀，每 100 毫秒檢查一次）。
(function(){
  const P = window.top.__probe;
  const done = new WeakSet();
  setInterval(() => {
    const A = window.__APEX__;
    const sc = A && A.world && A.world.scene;
    if (!sc) return;
    sc.traverse((o) => {
      if (!o.isInstancedMesh || done.has(o)) return;
      if (o.instanceColor) {
        done.add(o);
        (P.instanceColor ||= []).push({t: Math.round(performance.now()), uuid: o.uuid.slice(0, 8), count: o.count, name: o.name || ''});
      }
    });
  }, 100);
})();
// 材質的 clearcoat 從 0 變成大於 0 的時間（只讀，每 100 毫秒檢查一次；用來對照 PHYSICAL＋CLEARCOAT 的程式）。
(function(){
  const P = window.top.__probe;
  const last = new WeakMap();
  setInterval(() => {
    const A = window.__APEX__;
    const sc = A && A.world && A.world.scene;
    if (!sc) return;
    sc.traverse((o) => {
      const ms = Array.isArray(o.material) ? o.material : [o.material];
      for (const m of ms) {
        if (!m || !m.isMeshPhysicalMaterial) continue;
        const prev = last.has(m) ? last.get(m) : 0;
        const cur = m.clearcoat || 0;
        if (prev === 0 && cur > 0) (P.clearcoatOn ||= []).push({t: Math.round(performance.now()), obj: o.name || o.type, uuid: m.uuid.slice(0, 8), value: cur});
        last.set(m, cur);
      }
    });
  }, 100);
})();
