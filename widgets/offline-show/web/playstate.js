// 開賽等待的狀態（純邏輯；player.js 接上計時器與實際的開賽函式）。
// 開賽指令（start_match）可能遇到重開還沒完成：先記成「等待中」，閘門放行、新遊戲載入好後才開始。
// 下列情況都會作廢等待中的開賽，以及已經排好、還沒觸發的 700 毫秒計時：
//   新的 reload_game、緊急停止、切到備援或安全畫面、導播接手、重開失敗。
// 作廢後，之後才到的載入（舊的重開）不會開賽；要再開賽必須有新的 start_match。
(function () {
  'use strict';

  // deps.setTimer(f, ms) → id；deps.clearTimer(id)；deps.begin(no)：真正開賽，no 是那次開賽指令帶的場次編號；deps.blocked()：重開或閘門還擋著
  function create(deps) {
    let wanted = false;     // 等待中的開賽
    let timer = null;       // 已排好的 700 毫秒計時
    let no;                 // 最近一次開賽指令的場次編號
    let epoch = 0;          // 每次作廢就加一；計時器只認自己排好時的那一代
    let closed = false;     // 緊急停止後不再開賽（只有重新開頁才解除，頁面本身不會重新開）
    let dead = false;       // 重開失敗（伺服器回報或頁面模擬失敗）：在下一次 reload_game 之前不開賽；重開逾時伺服器不通知頁面，由等待中的開賽與 takeover 處理

    function clear() {
      if (timer !== null) { deps.clearTimer(timer); timer = null; }
    }
    function schedule() {
      clear();
      const my = epoch;
      timer = deps.setTimer(() => {
        timer = null;
        if (my !== epoch || closed) return;   // 已經作廢
        if (deps.blocked()) { wanted = true; return; }   // 重開又開始了：等放行再說
        wanted = false;
        deps.begin(no);
      }, 700);
    }
    function usable() { return !closed && !dead; }

    return {
      // 收到 start_match
      request(n) {
        if (!usable()) return;
        no = n;
        if (deps.blocked()) { wanted = true; return; }
        schedule();
      },
      // 重開閘門放行、新遊戲載入好後呼叫：有等待中的開賽才排程
      ready() {
        if (!wanted || !usable() || deps.blocked()) return;
        wanted = false;
        schedule();
      },
      // 新的 reload_game：作廢舊的等待，並允許之後的重開
      newReload() {
        epoch += 1; wanted = false; clear(); dead = false;
      },
      // 作廢：緊急停止、備援或安全畫面、導播接手
      cancel() {
        epoch += 1; wanted = false; clear();
      },
      // 重開失敗或逾時：作廢，並且之後的載入不會開賽
      failed() {
        epoch += 1; wanted = false; clear(); dead = true;
      },
      // 緊急停止：作廢，之後不再開賽
      close() {
        epoch += 1; wanted = false; clear(); closed = true;
      },
      state() { return { wanted, scheduled: timer !== null, closed, dead, epoch }; },
    };
  }

  window.OfflinePlayState = { create };
})();
