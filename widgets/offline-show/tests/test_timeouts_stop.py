"""重新載入的時限一致（播出頁最長 < 伺服器等待 < 導播指令逾時），以及緊急停止會送 stop 給播出頁。
時限的數字由三處共同決定：web/reloadgate.js（播出頁）、show/engine.py（伺服器與導播指令）、examples/synthetic-script.json（範例腳本）。
假時鐘，不啟動瀏覽器。"""
import copy
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from show import engine as E  # noqa: E402
from show import script as S  # noqa: E402
from show.engine import Show  # noqa: E402

EXAMPLE = HERE / 'examples' / 'synthetic-script.json'


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def page_limits():
    p = subprocess.run(['node', '-e',
                        'global.window={};require(process.argv[1]);process.stdout.write(JSON.stringify(window.OfflineReloadGate.LIMITS))',
                        str(HERE / 'web' / 'reloadgate.js')], capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def page_worst_case_s(L):
    # 說話最長 + 清字幕的保險上限 + 載入上限 + 畫面順暢上限
    return L['SPEECH_MAX_S'] + L['CLEAR_MAX_S'] + L['LOAD_MAX_S'] + L['SETTLE_MAX_S']


class ReloadTimeoutOrderTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_page_worst_case_below_server_wait_below_director_timeout(self):
        page = page_worst_case_s(page_limits())
        self.assertLess(page, E.RELOAD_WAIT_DEFAULT_S, f'播出頁最長 {page} 秒，伺服器等待 {E.RELOAD_WAIT_DEFAULT_S} 秒')
        self.assertLess(E.RELOAD_WAIT_DEFAULT_S, E.CMD_TIMEOUT_DEFAULT_S)

    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_example_script_wait_is_inside_the_window(self):
        page = page_worst_case_s(page_limits())
        v = json.loads(EXAMPLE.read_text(encoding='utf-8'))['sudden']['game_stall']['reload_timeout_s']
        self.assertGreater(v, page)
        self.assertLess(v, E.CMD_TIMEOUT_DEFAULT_S)

    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_engine_refuses_script_outside_the_window(self):
        page = page_worst_case_s(page_limits())
        data = copy.deepcopy(json.loads(EXAMPLE.read_text(encoding='utf-8')))
        data['sudden']['game_stall']['reload_timeout_s'] = page - 1          # 比播出頁還短：會誤報重開失敗
        with self.assertRaises(ValueError):
            Show(data, clock=Clock(), cmd_timeout=E.CMD_TIMEOUT_DEFAULT_S)

    def test_readme_lists_the_three_limits(self):
        txt = (HERE / 'README.md').read_text(encoding='utf-8')
        self.assertIn('重新載入時限', txt)
        self.assertIn(f'| {E.RELOAD_WAIT_DEFAULT_S:g} 秒', txt)
        self.assertIn(f'| {E.CMD_TIMEOUT_DEFAULT_S:g} 秒', txt)


class DirectorReloadWaitTests(unittest.TestCase):
    def test_director_reload_fails_at_server_wait_not_at_director_timeout(self):
        clock = Clock()
        data = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        show = Show(data, clock=clock, cmd_timeout=E.CMD_TIMEOUT_DEFAULT_S)
        take = show.command({'cmd': 'take', 'cmd_id': 't1', 'by': 'dir', 'ttl': 60})
        self.assertEqual(take['status'], 'done')
        r = show.command({'cmd': 'reload_game', 'cmd_id': 'r1', 'lease': take['lease']})
        self.assertEqual(r['status'], 'accepted')
        wait = data['sudden']['game_stall']['reload_timeout_s']
        clock.t += wait - 0.5
        show.tick()
        self.assertEqual(show.commands['r1']['status'], 'accepted', '伺服器等待還沒到，指令不可提早失敗')
        clock.t += 1.0
        show.tick()
        self.assertEqual(show.commands['r1']['status'], 'failed', '伺服器等待到了就失敗，不等到導播指令逾時')


class StopDirectiveTests(unittest.TestCase):
    def test_emergency_stop_tells_the_page_to_stop_game_and_voice(self):
        data = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        show = Show(data, clock=Clock(), cmd_timeout=E.CMD_TIMEOUT_DEFAULT_S)
        r = show.command({'cmd': 'stop', 'cmd_id': 's1', 'by': 'dir'})
        self.assertEqual(r['status'], 'done')
        kinds = [d['kind'] for d in show.next_directives(0)]
        self.assertIn('stop', kinds, kinds)
        self.assertIn('scene', kinds)
        self.assertLess(kinds.index('stop'), kinds.index('scene') if 'scene' in kinds else 999)


if __name__ == '__main__':
    unittest.main()
