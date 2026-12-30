"""比賽事件帶場次編號（show/engine.py 的 game_event）：不是目前這一場的倒數、賽果、開賽都不採用，並留紀錄。
頁面那一邊（每個比賽事件都帶發生當時那一場的編號）在 player_scenario.js。假時鐘、假播出頁。"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
sys.path.insert(0, str(HERE))
from fakepage import Stage  # noqa: E402
from show import engine as E  # noqa: E402


def near_end(left=11.0, **kw):
    """演到第一場剩 left 秒。"""
    s = Stage(E, **kw).start()
    s.until(lambda: s.page.match and s.page.match['t'] >= s.page.length - left)
    return s


def replay(s):
    s.cmd('take'); r = s.cmd('release', to='M0')
    assert r['status'] == 'done', r


class MatchNumberTests(unittest.TestCase):
    def test_every_start_gets_a_new_number(self):
        s = near_end(); replay(s); s.step(3); s.cmd('take'); s.cmd('restart_show'); s.cmd('release')
        s.until(lambda: s.show.phase == 'ending')
        self.assertEqual([d['match'] for d in s.got('start_match')], [1, 2, 3])
        self.assertEqual([x['match'] for x in s.logs('match_start')], [1, 2, 3])

    def test_old_countdown_during_the_new_start_is_not_taken(self):
        """舊的一場剩 10.5 秒時重打：新的開賽指令已送出、頁面還在等 0.7 秒，舊的一場送出倒數。"""
        s = near_end(10.5); replay(s)
        s.until(lambda: 'tenSeconds' in [n for _, n in s.page.sent])
        self.assertEqual((s.show.stage, s.page.starts), ('starting', 1), '測試前提：新的一場還沒開始')
        self.assertIsNone(s.show.pending_game)
        self.assertEqual([(x['event'], x['match'], x['now']) for x in s.logs('game_ignored')], [('tenSeconds', 1, 2)])
        t = s.clock.t; s.until(lambda: s.show.phase == 'ending')
        ten = [t2 for t2, n in s.page.sent if n == 'tenSeconds'][1]
        said = [t2 for t2, d in s.page.got if t2 >= t and d.get('text', '')[4:-1] == 'T1']
        self.assertEqual(len(said), 1); self.assertGreaterEqual(said[0], ten, '倒數在新的一場的最後十秒才講')

    def test_old_result_arriving_in_the_new_match_is_not_taken(self):
        """新的一場已經在跑，舊的一場的賽果才到：勝方、分差都不可以用舊的。"""
        s = near_end(0.6, winner=1, margin=80); s.page.late_s = 3.0
        s.page.pick = lambda: (0, 5)
        s.until(lambda: s.page.mail); s.page.match = {'t': 36.0, 'ten': True, 'no': 1}      # 賽果在路上
        s.page.match = None; replay(s)
        s.until(lambda: not s.page.mail)
        self.assertEqual((s.show.stage, s.show.result), ('playing', None))
        self.assertEqual([(x['event'], x['match']) for x in s.logs('game_ignored')], [('matchEnd', 1)])
        s.until(lambda: s.show.phase == 'ending')
        self.assertEqual(s.logs('match_end')[-1]['winner'], 'p1')
        self.assertEqual([x for x in s.said() if x[0] == 'R'], ['R1a', 'R1c', 'R1b', 'RR'])

    def test_old_start_alive_and_items_do_not_touch_the_new_match(self):
        s = near_end(); replay(s); s.step(0.2); self.assertEqual(s.show.stage, 'starting')
        self.assertTrue(s.show.game_event('start', {}, match=1)['ignored']); self.assertEqual(s.show.stage, 'starting')
        s.until(lambda: s.show.stage == 'playing'); s.page.frozen = True; s.step(1)
        last = s.show.last_event
        for name in ('alive', 'eat_streak', 'leadChange', 'revealTimeout', 'crash:wall'):
            self.assertTrue(s.show.game_event(name, {'a': '甲', 'b': '乙'}, match=1).get('ignored'), name)
        self.assertEqual((s.show.last_event, s.show.stage, s.show.phase), (last, 'playing', 'running'))
        for _ in range(5):
            s.show.game_event('alive', {}, match=1)
        self.assertEqual([x['event'] for x in s.logs('game_ignored')].count('alive'), 1, '同一場同一種只留一筆紀錄')

    def test_page_events_are_not_match_events(self):
        s = near_end()
        for name, key in (('hidden', True), ('visible', False)):
            s.show.game_event(name, {}, match=99); self.assertEqual(s.show.page['hidden'], key)
        s.show.game_event('reloadGate', {'seq': 1, 'phase': 'speech'}, match=99)
        self.assertEqual(len(s.logs('gate')), 1); self.assertEqual(s.logs('game_ignored'), [])

    def test_late_start_at_takeover_still_counts(self):
        s = Stage(E).start(); s.until(lambda: s.page.start_at is not None); s.cmd('take')
        self.assertEqual(s.show.stage, 'lost')
        self.assertEqual(s.show.game_event('start', {}, match=1), {'ok': True}); self.assertEqual(s.show.stage, 'playing')

    def test_only_a_real_integer_is_a_match_number(self):
        """true 和 1.0 在程式裡都「等於」1：不可以當成第 1 場。"""
        s = near_end()
        for bad in (True, 1.0):
            for name in ('alive', 'tenSeconds', 'matchEnd', 'matchEnd'):
                last = s.show.last_event; self.assertTrue(s.show.game_event(name, {'winner': 1, 'margin': 80, 'left': 5}, match=bad).get('ignored'), (name, bad))
                self.assertEqual((s.show.stage, s.show.last_event, s.show.pending_game), ('playing', last, None), (name, bad))
        self.assertEqual([(x['event'], x['match'], x['reason']) for x in s.logs('game_ignored')],
                         [(n, None, '場次編號不是整數') for n in ('alive', 'tenSeconds', 'matchEnd')], '同一種只留一筆')
        s.show.game_event('matchEnd', {'winner': 1, 'margin': 3}, match=1); self.assertEqual(s.show.stage, 'over')

    def test_bad_number_is_refused_and_missing_number_follows_the_stage(self):
        s = near_end()
        for bad in ('1', [1], 1.5, 0, -1, {}):
            s.show.game_event('matchEnd', {'winner': 1}, match=bad); self.assertEqual(s.show.stage, 'playing', repr(bad))
        s.show.game_event('matchEnd', {'winner': 1, 'margin': 3}); self.assertEqual(s.show.stage, 'over')


if __name__ == '__main__':
    unittest.main()
