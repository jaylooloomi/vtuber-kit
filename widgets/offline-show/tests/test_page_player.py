"""播出頁接線的行為（web/player.js）：node 跑 tests/player_scenario.js，用真的 player.js 配假的 DOM 與伺服器。
涵蓋兩頁的表情頻道、失去資格時關閉頻道、開賽指令比遊戲早到、載入完成的判斷、停止狀態的新頁、
字幕排隊（語音還在播時等它播完、清掉就不再出現）、導播交還後要不要露出遊戲、
比賽事件帶的場次編號。"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), '需要 node')
class PlayerScenarioTests(unittest.TestCase):
    def test_player_scenarios_pass(self):
        p = subprocess.run(['node', str(HERE / 'tests' / 'player_scenario.js'), str(HERE / 'web')],
                           capture_output=True, text=True, encoding='utf-8', timeout=120)
        self.assertTrue(p.stdout, p.stderr)
        res = json.loads(p.stdout)
        self.assertEqual({k: v for k, v in res.items() if v != 'ok'}, {})
        self.assertEqual(len(res), 26)
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == '__main__':
    unittest.main()
