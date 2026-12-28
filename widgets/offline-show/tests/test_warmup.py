"""著色器暖機（web/warmup.js）：用 node 跑假場景的行為測試（還原、失敗路徑、時限、說話中延後、指令穿插、取消），
並檢查頁面有載入這個模組、開賽時會取消。"""
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
WARM = HERE / 'web' / 'warmup.js'


class WarmupBehaviourTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_behaviour_scenarios_pass(self):
        p = subprocess.run(['node', str(HERE / 'tests' / 'warmup_scenario.js'), str(WARM)],
                           capture_output=True, text=True, encoding='utf-8', timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        import json
        res = json.loads(p.stdout)
        failed = {k: v for k, v in res.items() if v != 'ok'}
        self.assertEqual(failed, {}, failed)
        self.assertEqual(len(res), 7)


class WarmupWiringTests(unittest.TestCase):
    def test_page_loads_module_before_player(self):
        html = (HERE / 'web' / 'index.html').read_text(encoding='utf-8')
        self.assertLess(html.index('warmup.js'), html.index('player.js'))

    def test_server_serves_module(self):
        self.assertIn("'/warmup.js': 'warmup.js'", (HERE / 'server.py').read_text(encoding='utf-8'))

    def test_player_uses_module_and_cancels_on_begin(self):
        js = (HERE / 'web' / 'player.js').read_text(encoding='utf-8')
        self.assertIn('window.OfflineWarmup.warm(G,', js)
        self.assertIn('if (warmCtl) warmCtl.cancel();', js)


if __name__ == '__main__':
    unittest.main()
