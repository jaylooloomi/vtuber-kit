// 領先易主判斷（純函式，播出頁與 node 測試共用）。
// 遊戲不發「領先易主」事件，所以由播出頁比較雙方分數。
// 遲滯：領先要超過 LEAD_MIN 分才算數；分數接近或同分時維持原本的領先者，不反覆觸發。
// 第一次分出高下不算易主（沒有「原本的領先者」）。
(function (root) {
  const LEAD_MIN = 2;

  function leaderOf(s0, s1) {
    const d = (s0 || 0) - (s1 || 0);
    if (d >= LEAD_MIN) return 0;
    if (d <= -LEAD_MIN) return 1;
    return null;   // 差距不夠大，視為沒有領先者（維持原狀）
  }

  // state = { leader: 0 | 1 | null }；回傳 { state, event }，event 為 null 或 { newLeader, oldLeader }
  function leadStep(state, s0, s1) {
    const cur = leaderOf(s0, s1);
    if (cur === null || cur === state.leader) return { state, event: null };
    const old = state.leader;
    const next = { leader: cur };
    if (old === null) return { state: next, event: null };
    return { state: next, event: { newLeader: cur, oldLeader: old } };
  }

  const api = { LEAD_MIN, leaderOf, leadStep };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.LeadChange = api;
})(typeof window !== 'undefined' ? window : globalThis);
