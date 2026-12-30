"""開賽作廢與遊戲前進計數（web/playstate.js、web/gameprogress.js、web/player.js、show/engine.py）：
1. 行為：node 跑 tests/playstate_scenario.js（假計時器）與 tests/gameprogress_scenario.js（假的主迴圈）。
   前者：重開中的開賽、700 毫秒計時、reload_game／緊急停止／備援或安全畫面／接手／重開失敗都會作廢。
   後者：update 丟例外、render 丟例外、WebGL context 遺失都不前進；倒數、結算、凍住與恢復的計數正確。
2. 接線：模組在頁面與伺服器靜態表中；player.js 把 render 包進計數、reload_game 與 takeover 會作廢開賽、
   停止後字幕不出現；engine 接手時送出 takeover 指令。
3. 真實故障的操作（update 丟例外、render 丟例外、context 遺失）另由 rehearsal-local 的 ops 腳本執行，不在這裡。"""
import json
import re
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


def run_node(scenario, module):
    p = subprocess.run(['node', str(HERE / 'tests' / scenario), str(HERE / 'web' / module)],
                       capture_output=True, text=True, encoding='utf-8', timeout=120)
    return p, json.loads(p.stdout)


@unittest.skipUnless(shutil.which('node'), '需要 node')
class ScenarioTests(unittest.TestCase):
    def test_playstate_scenarios_pass(self):
        p, res = run_node('playstate_scenario.js', 'playstate.js')
        failed = {k: v for k, v in res.items() if v != 'ok'}
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(failed, {}, failed)
        self.assertEqual(len(res), 13)

    def test_gameprogress_scenarios_pass(self):
        p, res = run_node('gameprogress_scenario.js', 'gameprogress.js')
        failed = {k: v for k, v in res.items() if v != 'ok'}
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(failed, {}, failed)
        self.assertEqual(len(res), 11)


class WiringTests(unittest.TestCase):
    def setUp(self):
        self.js = (HERE / 'web' / 'player.js').read_text(encoding='utf-8')
        self.html = (HERE / 'web' / 'index.html').read_text(encoding='utf-8')
        self.server = (HERE / 'server.py').read_text(encoding='utf-8')
        self.engine = (HERE / 'show' / 'engine.py').read_text(encoding='utf-8')

    def test_modules_loaded_before_player_and_served(self):
        for mod in ('gameprogress.js', 'playstate.js'):
            self.assertLess(self.html.index(mod), self.html.index('player.js'))
            self.assertIn(f"'/{mod}': '{mod}'", self.server)

    def test_progress_wraps_update_and_render(self):
        self.assertIn('PROG.wrapUpdate', self.js)
        self.assertIn('PROG.wrapRender(A.world.render)', self.js)
        body = block(self.js, '    g.update = (PROG')
        self.assertIn('return false', body)     # 凍住或停止時這一格不算
        self.assertIn('return true', body)
        self.assertNotIn('upd += 1', self.js)   # 舊的計數已移除

    def test_context_loss_checked(self):
        self.assertIn('isContextLost', self.js)
        self.assertIn('ctxLost(A)', self.js)

    def test_alive_uses_progress(self):
        block_alive = block(self.js, '  let aliveSent')
        self.assertIn('progress()', block_alive)
        # 畫面不前進就不送 alive（改回固定每秒送，就會把凍住的遊戲當成沒卡住）
        self.assertIn('progress() === aliveSent', block_alive)
        self.assertIn('stopped', block_alive)

    def test_stop_freezes_game_progress(self):
        body = block(self.js, '    g.update = (PROG')
        self.assertIn('FAULT.game_freeze || stopped', body)   # 緊急停止後遊戲不前進（不只是靜音）

    def test_stop_mutes_voice_and_game(self):
        sync = block(self.js, '  function syncAudio')
        self.assertIn('SubAudio.setMuted(stopped)', sync)     # 停止後語音靜音（拿掉這行就會出聲）

    def test_background_reported_to_engine(self):
        self.assertIn("document.addEventListener('visibilitychange', reportVisibility)", self.js)
        self.assertIn("name: document.hidden ? 'hidden' : 'visible'", self.js)
        self.assertIn('reportVisibility();\n', self.js)                   # 每次載入都回報目前狀態（不只在背景時）
        self.assertIn("window.addEventListener('beforeunload'", self.js)   # 卸載中不回報 hidden
        self.assertIn("hidden: document.hidden && !unloading", self.js)     # 心跳帶背景狀態，伺服器以它為準

    def test_page_identity_claim_preview_and_release_are_wired(self):
        self.assertIn('const PID = ', self.js)                             # 每頁一個代號
        self.assertIn("if (!OWNER) return Promise.resolve({});", self.js)   # 預覽頁不送事件
        self.assertIn("if (r && r.error === 'not_owner') lose();", self.js)  # 被換掉就停下
        self.assertIn("'/api/next?after=' + seq + '&pid=' + encodeURIComponent(PID)", self.js)
        self.assertIn("Object.assign({ pid: PID, n: ++sendNo }, body)", self.js)        # 每個請求都帶代號
        self.assertIn("postRaw('/api/page'", self.js)                      # 開頁登記
        self.assertIn('loaded: LOADED', self.js)                           # 心跳帶上已載入（寬限 30 秒→5 秒）
        self.assertIn("if (!LOADED && G && hostReady() && voicesReady) { LOADED = true; beat(); }", self.js)   # 已載入只看三者就緒：不看 phase，也不看場景（備援畫面不算）
        self.assertIn('function showPreview()', self.js)                   # 預覽頁只顯示說明
        self.assertIn("if (r.reason === 'preview') return false;", self.js)   # 原播出頁還活著才停止重試
        self.assertIn('function lose()', self.js)
        self.assertIn("const ov = $('preview');", self.js)   # 成為播出頁時拿掉等待說明（否則蓋住播出畫面）
        self.assertIn('if (ov) ov.remove();', self.js)
        self.assertIn('doStop();   // 與緊急停止同一套', self.js)   # 失去資格與緊急停止走同一套停止
        self.assertIn('claimPage().then((ok) => { OWNER = ok; if (ok) startPlayer(); else showPreview(); });', self.js)
        self.assertIn("window.addEventListener('pagehide'", self.js)       # 關頁或重新整理時讓位
        self.assertIn('release: true', self.js)
        html = open(HERE / 'web' / 'index.html', encoding='utf-8').read()
        self.assertNotIn('src="/shared/snake.html"', html, '預覽頁不可在 HTML 就載入遊戲')

    def test_resume_at_start_is_time_limited(self):
        i = self.js.index("  $('start').onclick")
        start = self.js[i:i + 500]
        self.assertIn('RESUME_MAX_S', start)
        self.assertIn('Promise.race', start)
        import re
        m = re.search(r'const RESUME_MAX_S = ([0-9.]+);', self.js)
        self.assertIsNotNone(m)
        self.assertLessEqual(float(m.group(1)), 5, 'resume 最多等 5 秒（超過就會拖住開演）')

    def test_instant_captions_hold_their_length(self):
        self.assertIn('onEnd: (instant) =>', self.js)
        self.assertIn('instant === true', self.js)
        self.assertIn('setTimeout(() => finish(h), left * 1000)', self.js)   # 立即字幕照原本長度顯示完才換下一句
        sub = open(HERE / 'web' / 'subaudio.js', encoding='utf-8').read()
        self.assertGreaterEqual(sub.count('cb.onEnd(true)'), 2)

    def test_start_handled_by_playstate(self):
        self.assertNotIn('startWanted', self.js)
        self.assertNotIn('maybeStart', self.js)
        self.assertIn('PS.request(no)', self.js)
        self.assertIn('PS.ready()', self.js)

    def test_cancel_points_wired(self):
        self.assertIn('PS.newReload()', self.js)     # reload_game
        self.assertIn('PS.close()', self.js)         # 緊急停止
        self.assertIn('PS.failed()', self.js)        # 重開失敗
        self.assertIn("case 'takeover': if (PS) PS.cancel()", self.js)   # 導播接手
        self.assertIn("(name === 'fallback' || name === 'safe') && PS) PS.cancel()", self.js)

    def test_no_caption_after_stop(self):
        self.assertIn('function showCaption(d) {\n    if (stopped) return;', self.js)
        self.assertIn('function showSub(d) {\n    if (stopped) return;', self.js)

    def test_engine_sends_takeover_on_take(self):
        i = self.engine.index('    def _take(self, rec, payload, now):')
        take = self.engine[i:self.engine.index('    def _release(', i)]
        self.assertIn("self._send('takeover', now)", take)


class EngineLivenessTests(unittest.TestCase):
    def test_only_alive_refreshes_match_liveness(self):
        # 畫面凍住、只有遊戲更新還在跑時，遊戲事件仍會送來；它們不能讓沉默計時歸零
        h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        h.show.start()
        with h.show.lock:
            h.show._set_stage('playing', h.clock(), 'test')
            h.show.last_event = -100.0
        h.show.game_event('crash:wall', {'a': 'x', 'b': 'y'})
        h.show.game_event('eat', {'a': 'x'})
        self.assertEqual(h.show.match['last_event'], -100.0)
        h.show.game_event('alive')
        self.assertNotEqual(h.show.match['last_event'], -100.0)


class EngineTakeoverTests(unittest.TestCase):
    def test_take_sends_takeover_directive(self):
        from test_engine import cmd
        h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        h.show.start()
        h.step(2)
        t = h.show.command(cmd('take', by='director', ttl=30))
        self.assertEqual(t['status'], 'done', t)
        kinds = [d['kind'] for d in h.directives()]
        self.assertIn('takeover', kinds)


if __name__ == '__main__':
    unittest.main()
