"""開賽後露出遊戲畫面的時機（web/player.js）：不再於 begin() 直接加上 game-on，
而是等遊戲的選單收掉、又畫過幾格才露出；有最長等待上限，且重開或停止後不露出。"""
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


class RevealWiringTests(unittest.TestCase):
    def setUp(self):
        self.js = (HERE / 'web' / 'player.js').read_text(encoding='utf-8')

    def test_begin_does_not_reveal_directly(self):
        begin = self.js[self.js.index('  function begin() {'):]
        begin = begin[:begin.index('\n  }\n')]
        self.assertNotIn("classList.add('game-on')", begin)
        self.assertIn('revealWhenPainted();', begin)

    def test_reveal_waits_for_menu_and_frames_with_cap(self):
        body = self.js[self.js.index('function revealWhenPainted'):]
        body = body[:body.index('\n  }\n')]
        self.assertIn("classList.contains('hidden')", body)
        self.assertIn('REVEAL_FRAMES', body)
        self.assertIn('REVEAL_MAX_S', body)
        self.assertIn('if (!matchOn) return;', body)

    def test_reveal_constants_are_bounded(self):
        m = re.search(r'REVEAL_FRAMES = (\d+), REVEAL_MAX_S = ([\d.]+);', self.js)
        self.assertIsNotNone(m)
        self.assertLessEqual(float(m.group(2)), 2.0)


if __name__ == '__main__':
    unittest.main()
