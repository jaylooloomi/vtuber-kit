// 由 tests/test_lead.py 呼叫：node lead_scenario.js <lead.js 路徑> <步驟 JSON>
const L = require(process.argv[2]);
const steps = JSON.parse(process.argv[3]);
let st = { leader: null };
const out = [];
for (const [a, b] of steps) {
  const r = L.leadStep(st, a, b);
  st = r.state;
  out.push({ event: r.event, leader: st.leader });
}
console.log(JSON.stringify(out));
