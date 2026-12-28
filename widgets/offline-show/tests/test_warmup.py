"""著色器暖機（web/player.js）的靜態檢查：暖機只在遊戲蓋著時做、有時間上限、失敗不卡住節目、
狀態一定會還原、不發出遊戲事件、不碰 snake.html。行為本身由 rehearse 量測驗證。"""
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
PLAYER = (HERE / 'web' / 'player.js').read_text(encoding='utf-8')
BLOCK_START = PLAYER.index('const WARM_MAX_S')
BLOCK_END = PLAYER.index('  function begin() {')
WARM = PLAYER[BLOCK_START:BLOCK_END]


class WarmupTests(unittest.TestCase):
    def test_time_limit_is_bounded(self):
        self.assertRegex(WARM, r'const WARM_MAX_S = \d+;')
        self.assertIn('now() > deadline', WARM)          # 逐格連結等待每格都檢查時限

    def test_failure_is_caught_and_still_restores_state(self):
        self.assertIn('catch (e)', WARM)
        self.assertIn('for (const f of undo.reverse()) f();', WARM)   # 正常與失敗路徑都還原
        self.assertIn('finally', WARM)

    def test_restores_instance_color_clearcoat_and_visibility(self):
        self.assertIn('o.instanceColor = null', WARM)
        self.assertIn('m.clearcoat = 0', WARM)
        self.assertIn('o.visible = false', WARM)

    def test_dummy_material_is_removed_and_never_disposed(self):
        self.assertIn('w.scene.remove(dd)', WARM)
        self.assertNotIn('.dispose()', WARM)            # dispose 會丟掉剛編好的程式

    def test_covers_flat_shading_variant(self):
        self.assertIn('[false, true]', WARM)

    def test_no_game_events_or_state_changes(self):
        for bad in ('onEvent', 'forward(', 'g.update', 'setMode', 'triggerPulse', 'send(', 'ack('):
            self.assertNotIn(bad, WARM, bad)

    def test_called_when_hidden_and_on_reload(self):
        self.assertIn('if (!$(\'start\').hidden) warmShaders();', PLAYER)
        self.assertRegex(PLAYER, r'A\.lite\(true\);\s*\n\s*warmShaders\(\);')

    def test_snake_html_is_not_part_of_this_repo(self):
        self.assertFalse((HERE / 'web' / 'snake.html').exists())


if __name__ == '__main__':
    unittest.main()
