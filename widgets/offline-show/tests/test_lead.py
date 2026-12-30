"""領先易主（web/lead.js）的測試：用 node 執行真正的播出頁程式碼。沒有 node 就跳過，並明說跳過。"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
LEAD = HERE / 'web' / 'lead.js'
NODE = shutil.which('node')

SCENARIO = HERE / 'tests' / 'lead_scenario.js'


@unittest.skipUnless(NODE, 'node 不存在，跳過領先易主的 JS 測試')
class LeadJsTests(unittest.TestCase):
    def run_steps(self, steps):
        r = subprocess.run([NODE, str(SCENARIO), str(LEAD), json.dumps(steps)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_first_lead_is_not_a_change(self):
        out = self.run_steps([[0, 0], [2, 0]])
        self.assertIsNone(out[1]['event'])
        self.assertEqual(out[1]['leader'], 0)

    def test_lead_below_threshold_does_not_flip(self):
        out = self.run_steps([[2, 0], [2, 1], [3, 4]])   # 差 1，還沒到 2 分
        self.assertTrue(all(o['event'] is None for o in out))
        self.assertEqual(out[-1]['leader'], 0)

    def test_overtake_fires_once_with_names_in_order(self):
        out = self.run_steps([[2, 0], [2, 4]])           # 小粉反超
        self.assertEqual(out[1]['event'], {'newLeader': 1, 'oldLeader': 0})
        self.assertEqual(out[1]['leader'], 1)

    def test_tie_keeps_previous_leader_no_flicker(self):
        out = self.run_steps([[2, 0], [2, 2], [3, 3], [2, 2], [4, 4]])
        self.assertTrue(all(o['event'] is None for o in out))
        self.assertTrue(all(o['leader'] == 0 for o in out))

    def test_repeated_same_leader_no_event(self):
        out = self.run_steps([[2, 0], [5, 0], [7, 1]])
        self.assertTrue(all(o['event'] is None for o in out))

    def test_overtake_back_fires_again(self):
        out = self.run_steps([[2, 0], [2, 4], [9, 4]])
        self.assertEqual(out[1]['event'], {'newLeader': 1, 'oldLeader': 0})
        self.assertEqual(out[2]['event'], {'newLeader': 0, 'oldLeader': 1})

    def test_null_scores_treated_as_zero(self):
        out = self.run_steps([[None, None], [2, None]])
        self.assertIsNone(out[0]['leader'])
        self.assertEqual(out[1]['leader'], 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
