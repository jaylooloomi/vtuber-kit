"""c_timeline 的三個接手秒數：發現異常 → take、通知 → take、take → release。

用固定的假紀錄，直接以子行程執行 tools/c_timeline.py，確認輸出數字。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / 'tools' / 'c_timeline.py'

# 固定時間（秒）：遊戲沉默 100.00；通知 105.50；take 111.90；release 115.50
RECORDS = [
    {'t': 100.00, 'wall': '10:00:00', 'kind': 'game_stall'},
    {'t': 100.50, 'wall': '10:00:01', 'kind': 'scene', 'scene': 'fallback'},
    {'t': 105.35, 'wall': '10:00:06', 'kind': 'reload', 'result': 'failed'},
    {'t': 105.50, 'wall': '10:00:06', 'kind': 'wake', 'sent': True, 'method': 'watch'},
    {'t': 111.90, 'wall': '10:00:12', 'kind': 'handover', 'to': 'director'},
    {'t': 112.50, 'wall': '10:00:13', 'kind': 'cmd', 'cmd': 'reload_game', 'status': 'done'},
    {'t': 112.80, 'wall': '10:00:13', 'kind': 'cmd', 'cmd': 'goto_cue', 'status': 'done'},
    {'t': 115.50, 'wall': '10:00:16', 'kind': 'handover', 'to': 'program'},
    {'t': 116.00, 'wall': '10:00:16', 'kind': 'match_start'},
    {'t': 200.00, 'wall': '10:01:40', 'kind': 'ending'},
]


class CTimelineSecondsTests(unittest.TestCase):
    def run_tool(self, records):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, 'show.jsonl')
            with open(log, 'w', encoding='utf-8') as f:
                for r in records:
                    f.write(json.dumps(r, ensure_ascii=False) + '\n')
            env = dict(os.environ, PYTHONIOENCODING='utf-8')
            p = subprocess.run([sys.executable, str(TOOL), log], capture_output=True,
                               env=env, timeout=30)
        return p.returncode, p.stdout.decode('utf-8')

    def test_three_intervals_from_fixed_log(self):
        code, out = self.run_tool(RECORDS)
        self.assertEqual(code, 0, out)
        # 發現異常（100.00）→ take（111.90）＝11.90 秒
        self.assertIn('發現異常 → take：11.90 秒（喚醒方式：watch）', out)
        # 通知（105.50）→ take（111.90）＝6.40 秒
        self.assertIn('通知 → take：6.40 秒（喚醒方式：watch）', out)
        # take（111.90）→ release（115.50）＝3.60 秒
        self.assertIn('take → release：3.60 秒', out)
        self.assertIn('順序檢查：通過', out)
        # 舊的「異常 → take」從重開失敗算起，已移除
        self.assertNotIn('\n異常 → take', '\n' + out.replace('\r\n', '\n'))

    def test_no_wake_reports_none_and_skips_notify_line(self):
        records = [r for r in RECORDS if r['kind'] != 'wake']
        code, out = self.run_tool(records)
        self.assertIn('發現異常 → take：11.90 秒（喚醒方式：無）', out)
        self.assertNotIn('通知 → take', out)
        self.assertIn('take → release：3.60 秒', out)


if __name__ == '__main__':
    unittest.main()
