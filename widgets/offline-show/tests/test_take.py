"""take 的 ttl 驗證：無效的 ttl 必須在改任何狀態之前就拒絕（不清掉 held、不讓舊 lease 過期、不改 phase／controller）。"""
import copy
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
sys.path.insert(0, str(HERE))
from test_engine import Harness, cmd  # noqa: E402


def snapshot(show):
    return {'phase': show.phase, 'controller': show.controller, 'lease': copy.deepcopy(show.lease),
            'held': copy.deepcopy(show.held), 'scene': show.scene, 'idle_on': show.idle_on}


class TakeTtlTests(unittest.TestCase):
    def test_invalid_ttl_on_fresh_show_changes_nothing(self):
        h = Harness()
        h.show.start()
        h.show.held = {'kind': 'question', 'event': 'q-1', 'stage': 'ack', 'until': 9e9}
        before = snapshot(h.show)
        for bad in (1, 500, 'abc', -3):
            res = h.show.command(cmd('take', by='director', ttl=bad))
            self.assertEqual(res['status'], 'failed', bad)
            self.assertEqual(snapshot(h.show), before, bad)           # held 保留、其他狀態不變

    def test_invalid_ttl_does_not_expire_an_old_lease(self):
        h = Harness()
        h.show.start()
        ok = h.show.command(cmd('take', by='director', ttl=5))
        self.assertEqual(ok['status'], 'done')
        h.clock.t += 10                                       # 舊 lease 已到期（但還沒有人處理到期）
        before = snapshot(h.show)
        res = h.show.command(cmd('take', by='director', ttl=999))
        self.assertEqual(res['status'], 'failed')
        self.assertEqual(snapshot(h.show), before)               # 舊 lease 不可以被這次無效請求改掉

    def test_valid_take_after_expiry_still_works(self):
        h = Harness()
        h.show.start()
        h.show.command(cmd('take', by='director', ttl=5))
        h.clock.t += 10
        res = h.show.command(cmd('take', by='director', ttl=30))
        self.assertEqual(res['status'], 'done')
        self.assertEqual(h.show.controller, 'director')




class TakeClearsQueuedSpeechTests(unittest.TestCase):
    """接手時，程式已送給播出頁、還在排隊或未播完的台詞要立刻切掉（與緊急停止相同）；否則接手後還會播出程式台詞。"""

    def test_take_clears_program_subtitles_already_sent(self):
        h = Harness()
        h.show.start()
        before = h.show.seq
        h.show._subtitle({'line': '程式台詞', 'mood': 'calm'}, h.clock())   # 程式已送出的字幕（頁面可能還在排隊）
        res = h.show.command(cmd('take', by='director', ttl=30))
        self.assertEqual(res['status'], 'done')
        kinds = [d['kind'] for d in h.show.next_directives(before)]
        self.assertIn('clear_subtitle', kinds)
        self.assertGreater(kinds.index('clear_subtitle'), kinds.index('subtitle'))


if __name__ == '__main__':
    unittest.main()


if __name__ == '__main__':
    unittest.main()
