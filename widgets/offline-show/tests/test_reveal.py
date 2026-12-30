"""開賽後遊戲畫面的露出（web/player.js、web/player.css、show/engine.py）：
遊戲平常藏起來不畫；開始鍵出現時暖機一下再藏；開賽（start_match → begin）後等選單收掉，最多 3 秒；
超時不露出選單，送 revealTimeout，伺服器照遊戲凍住的備援流程處理。重開、停止、接手或暖機未完成時都不露出。"""
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
sys.path.insert(0, str(HERE))
from test_engine import Harness  # noqa: E402


def block(js, start_marker):
    i = js.index(start_marker)
    j = js.index('\n  }\n', i)
    return js[i:j]


class RevealWiringTests(unittest.TestCase):
    def setUp(self):
        self.js = (HERE / 'web' / 'player.js').read_text(encoding='utf-8')
        self.css = (HERE / 'web' / 'player.css').read_text(encoding='utf-8')

    def test_begin_does_not_reveal_directly(self):
        begin = block(self.js, '  function begin(no) {')
        self.assertNotIn("classList.add('game-on')", begin)
        self.assertIn('revealWhenPainted();', begin)

    def test_reveal_waits_for_menu_then_frames_then_title_goes(self):
        body = block(self.js, 'function revealWhenPainted')
        self.assertIn('gameMenuGone()', body)
        self.assertIn('REVEAL_FRAMES', body)
        self.assertIn("classList.add('game-on')", body)
        menu = block(self.js, 'function gameMenuGone')
        self.assertIn("classList.contains('hidden')", menu)

    def test_timeout_posts_event_and_never_reveals_menu(self):
        body = block(self.js, 'function revealWhenPainted')
        self.assertIn("postMatch('revealTimeout'", body)
        self.assertIn('MENU_WAIT_MAX_S', body)
        timeout = body[body.index('MENU_WAIT_MAX_S'):]
        timeout = timeout[:timeout.index('requestAnimationFrame(wait)')]
        self.assertIn('return;', timeout)
        self.assertNotIn('game-on', timeout)

    def test_stale_waits_and_fallback_do_not_reveal(self):
        body = block(self.js, 'function revealWhenPainted')
        self.assertIn('my !== revealSeq', body)
        self.assertIn("dataset.scene === 'fallback'", body)
        reload_ = block(self.js, '  function reloadGame(')
        self.assertIn('revealSeq += 1', reload_)

    def test_calm_style_is_injected_on_every_game_load(self):
        self.assertIn('backdrop-filter:none!important', self.js)
        self.assertIn('animation:none!important', self.js)
        self.assertIn('transition:none!important', self.js)
        self.assertIn('#menu,#menu *', self.js)            # 只針對選單與它裡面的元素
        calm = block(self.js, 'function calmMenu')
        self.assertIn("getElementById('offline-calm')", calm)   # 同一份文件只加一次
        setup = block(self.js, '  function setupGame() {')
        self.assertIn('calmMenu(W);', setup)
        self.assertIn("addEventListener('load', setupGame)", self.js)   # 重開換 src 後會再次觸發

    def test_game_is_never_hidden(self):
        self.assertNotIn('opacity:0', block_css(self.css, '#game{'))
        self.assertNotIn('visibility:hidden', block_css(self.css, '#game{'))
        self.assertNotIn('game-under', self.js)
        self.assertNotIn('warmGame', self.js)

    def test_every_clear_of_game_on_is_still_bounded(self):
        self.assertIn("classList.remove('game-on')", self.js)


def block_css(css, marker):
    i = css.index(marker)
    return css[i:css.index('}', i) + 1]


class RevealTimeoutEngineTests(unittest.TestCase):
    def test_timeout_during_match_starts_fallback_like_a_stall(self):
        h = Harness()
        h.show.start()
        h.step(9)                                  # 第一次 start_match 之後比賽才算進行中
        self.assertTrue(h.show.match['active'])
        h.show.game_event('start')
        h.step(1)
        h.show.game_event('revealTimeout')
        st = h.show.state()
        self.assertEqual(st['held'], 'stall')
        self.assertEqual(st['scene'], 'fallback')
        self.assertTrue(any(e.get('kind') == 'reveal_timeout' for e in h.show.events_log))

    def test_timeout_without_active_match_only_logs(self):
        h = Harness()
        h.show.start()
        h.show.game_event('revealTimeout')
        st = h.show.state()
        self.assertIsNone(st['held'])
        self.assertTrue(any(e.get('kind') == 'reveal_timeout' for e in h.show.events_log))


if __name__ == '__main__':
    unittest.main()
