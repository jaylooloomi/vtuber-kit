"""重新載入時不說話（web/reloadgate.js、web/player.js、show/engine.py）：
1. 行為：node 跑 tests/reloadgate_scenario.js（假時鐘）：等講完才換、6 秒上限、連續 3 格順暢才放行、卡頓後重算、
   1 秒上限、3 秒沒載入就放行（主持人可以說話）、接手或停止立刻放行、連續重開只認最新一次、放行後不殘留。
2. 接線：頁面載入順序、reload_game 走閘門、clear_subtitle 取消閘門、載入回執一定通知閘門、閘門開著時字幕不丟不播。
3. 伺服器：第一句講完後先送 reload_game，second 那句字幕排在後面；reloadGate 回報只記錄，不改流程。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
sys.path.insert(0, str(HERE))
from test_engine import EXAMPLE, Harness  # noqa: E402


def block(js, start_marker):
    i = js.index(start_marker)
    j = js.index('\n  }\n', i)
    return js[i:j]


class ReloadGateBehaviourTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_gate_scenarios_pass(self):
        p = subprocess.run(['node', str(HERE / 'tests' / 'reloadgate_scenario.js'), str(HERE / 'web' / 'reloadgate.js')],
                           capture_output=True, text=True, encoding='utf-8', timeout=120)
        res = json.loads(p.stdout)
        failed = {k: v for k, v in res.items() if v != 'ok'}
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(failed, {}, failed)
        self.assertEqual(len(res), 11)


class ReloadGateWiringTests(unittest.TestCase):
    def setUp(self):
        self.js = (HERE / 'web' / 'player.js').read_text(encoding='utf-8')
        self.html = (HERE / 'web' / 'index.html').read_text(encoding='utf-8')
        self.server = (HERE / 'server.py').read_text(encoding='utf-8')

    def test_module_loaded_before_player_and_served(self):
        self.assertLess(self.html.index('reloadgate.js'), self.html.index('player.js'))
        self.assertIn("'/reloadgate.js': 'reloadgate.js'", self.server)

    def test_reload_directive_goes_through_gate(self):
        self.assertIn('RG.start(d.seq, d.fail)', self.js)
        self.assertIn("swap: (s, fail) => reloadGame(s, fail)", self.js)

    def test_clear_subtitle_cancels_gate(self):
        body = block(self.js, "      case 'clear_subtitle': {")
        self.assertIn('RG.cancel(', body)

    def test_load_result_always_notifies_gate(self):
        body = block(self.js, '  async function setupGame') if 'async function setupGame' in self.js else block(self.js, '  function setupGame')
        self.assertGreaterEqual(body.count('RG.loaded(s)'), 2)   # 失敗與成功兩條路都要通知

    def test_subtitles_held_not_dropped_while_gate_open(self):
        self.assertIn('!holding()', self.js)
        body = lambda name: self.js.split(f'  function {name}(')[1].split('\n  }\n')[0]      # 到這個函式結束為止
        self.assertIn('if (subQueue.length > 3 && !holding()) subQueue.splice(', body('queueSub'))
        self.assertEqual(body('queueSub').count('subQueue.splice('), 1, '只有這一處會丟掉排隊的字幕')
        self.assertIn('while (subQueue.length && !curVoice && !holding())', body('drainSubs'))

    def test_gate_logs_phases_to_server(self):
        self.assertIn("name: 'reloadGate'", self.js)


class ReloadGateEngineTests(unittest.TestCase):
    def _stall_until_reload(self):
        data = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        data.setdefault('sudden', {}).setdefault('game_stall', {})['second'] = {'line': '第二句：我先講。', 'mood': 'oops'}
        h = Harness(script=data)
        h.show.start()
        h.step(9)
        h.alive = False
        h.step(5.5)
        h.step(4.2)   # F1 播完，送出重開
        return h

    def test_reload_sent_before_second_line(self):
        h = self._stall_until_reload()
        ds = sorted(h.directives(), key=lambda d: d['seq'])
        rl = [d for d in ds if d['kind'] == 'reload_game']
        self.assertTrue(rl)
        sec = h.show.sud.get('game_stall', {}).get('second')
        self.assertTrue(sec, 'scenario has a second line')
        second = [d for d in ds if d['kind'] == 'subtitle' and d['text'] == sec['line']]
        self.assertTrue(second, 'second line is sent')
        self.assertLess(rl[-1]['seq'], second[-1]['seq'])

    def test_gate_report_is_logged_and_changes_nothing(self):
        h = self._stall_until_reload()
        before = h.show.state()
        r = h.show.game_event('reloadGate', {'seq': 1, 'phase': 'loading'})
        self.assertEqual(r, {'ok': True})
        self.assertEqual(h.show.state()['held'], before['held'])
        self.assertTrue(any(e.get('kind') == 'gate' and e.get('phase') == 'loading' for e in h.show.events_log))


if __name__ == '__main__':
    unittest.main()
