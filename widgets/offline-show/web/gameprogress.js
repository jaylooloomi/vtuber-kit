// 遊戲「一格有前進」的判斷（純邏輯，不碰 DOM；player.js 把它接到遊戲的 update 與 world.render 上）。
// snake.html 的主迴圈每格依序做：requestAnimationFrame → game.update → 其他 update → world.render。
// 一格算前進，只有同時符合：
//   1. game.update 這一格跑完（沒有丟錯，也沒有被凍住或停止而跳過）
//   2. 同一格的 world.render 也跑完（沒有丟錯）
//   3. WebGL context 沒有遺失
// 所以 update 之後任何一步丟錯、render 丟錯、context 遺失，計數都不會前進；倒數、暫停、結算、暖機、重開時兩者都照常跑，不會誤判。
(function () {
  'use strict';

  // deps.contextLost()：目前 WebGL context 是否已遺失（true 表示不算前進）
  function create(deps) {
    let count = 0;
    let pending = false;   // 這一格的 update 已經跑完、還在等 render
    return {
      // fn 回傳 false 表示這一格沒有真的跑（例如凍住、緊急停止）；丟錯就不會設定 pending
      wrapUpdate(fn) {
        return function () {
          pending = false;
          const ran = fn.apply(this, arguments);
          pending = ran !== false;
          return ran;
        };
      },
      wrapRender(fn) {
        return function () {
          const r = fn.apply(this, arguments);   // render 丟錯就離開，不計數
          if (pending) {
            pending = false;
            if (!(deps.contextLost && deps.contextLost())) count += 1;
          }
          return r;
        };
      },
      count() { return count; },
    };
  }

  window.OfflineGameProgress = { create };
})();
