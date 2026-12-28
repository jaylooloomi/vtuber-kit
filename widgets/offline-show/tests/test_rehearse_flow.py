"""錄影的流程檢查（tools/rehearse.py 的 flow_problems）：每場先確認流程走對，缺一項就標成失敗。
只用合成的事件紀錄，不啟動瀏覽器、不錄影。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import rehearse as RH  # noqa: E402

COMMON = [{'kind': 'match_start'}, {'kind': 'game_start'}, {'kind': 'match_end'}, {'kind': 'ending'}]
B_EXTRA = [{'kind': 'game_stall'}, {'kind': 'reload', 'result': 'done'},
           {'kind': 'receipt', 'status': 'failed'}, {'kind': 'question', 'status': 'answered'}]
C_RECOVER = [{'kind': 'cmd', 'cmd': 'take', 'status': 'done'},
             {'kind': 'cmd', 'cmd': 'reload_game', 'status': 'done'},
             {'kind': 'cmd', 'cmd': 'release', 'status': 'done'},
             {'kind': 'match_start'}, {'kind': 'match_end'}, {'kind': 'ending'}]


class FlowTests(unittest.TestCase):
    def test_plan_a_complete_passes(self):
        self.assertEqual(RH.flow_problems('a', COMMON), [])

    def test_plan_a_missing_ending_is_reported(self):
        missing = RH.flow_problems('a', [e for e in COMMON if e['kind'] != 'ending'])
        self.assertEqual(len(missing), 1)
        self.assertIn('收尾', missing[0])

    def test_plan_b_needs_its_events(self):
        self.assertEqual(RH.flow_problems('b', COMMON + B_EXTRA), [])
        missing = RH.flow_problems('b', COMMON)
        self.assertEqual(len(missing), 4)

    def test_plan_c_full_recovery_passes(self):
        self.assertEqual(RH.flow_problems('c', [{'kind': 'match_start'}, {'kind': 'game_start'}] + C_RECOVER), [])

    def test_plan_c_failed_reload_like_c_dry6_is_failed(self):
        ev = [{'kind': 'match_start'}, {'kind': 'game_start'},
              {'kind': 'cmd', 'cmd': 'take', 'status': 'done'},
              {'kind': 'cmd', 'cmd': 'reload_game', 'status': 'failed'},
              {'kind': 'handover'}, {'kind': 'giveup'}, {'kind': 'ending'}]
        missing = RH.flow_problems('c', ev)
        self.assertTrue(any('reload_game done' in m for m in missing), missing)
        self.assertTrue(any('release' in m for m in missing), missing)

    def test_plan_c_release_before_take_is_not_accepted(self):
        ev = [{'kind': 'match_start'}, {'kind': 'game_start'}, {'kind': 'cmd', 'cmd': 'release', 'status': 'done'}] + C_RECOVER[:2]
        missing = RH.flow_problems('c', ev)
        self.assertTrue(missing)

    def test_plan_c_needs_match_start_after_release(self):
        ev = [{'kind': 'match_start'}, {'kind': 'game_start'}] + C_RECOVER[:3] + [{'kind': 'match_end'}, {'kind': 'ending'}]
        missing = RH.flow_problems('c', ev)
        self.assertTrue(any('B4' in m for m in missing), missing)


if __name__ == '__main__':
    unittest.main()
