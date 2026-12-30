"""換播出頁的規則（show/engine.py 的 page_change 是唯一入口；規則表見 README「換播出頁的規則」）。

EngineTable*：表上每一列至少一項，假時鐘、不開瀏覽器。
Server*：身分檢查與套用在同一把鎖內、可見性事件與心跳更新同一份狀態、被拒代號不累積。用真的本機 HTTP。
"""
import json
import sys
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
sys.path.insert(0, str(HERE))
from test_engine import EXAMPLE, Harness, cmd  # noqa: E402
from test_http import free_port  # noqa: E402
import http.client  # noqa: E402
import server as SRV  # noqa: E402
from show import engine as E  # noqa: E402

L1, L2, L3, L4 = '【合成】這是第一句。', '【合成】這是第二句。', '【合成】準備開打。', '【合成】比賽進行中。'
STALL1, RELOADED, GIVEUP = '【合成】遊戲好像卡住了。', '【合成】重開了。', '【合成】今天到此。'
IDLE = ['【合成】待機一。', '【合成】待機二。', '【合成】待機三。']


class PH(Harness):
    """像真的播出頁：登記、載入、取指令。seen 只收「目前這一頁」真的拿得到的指令。"""

    def __init__(self, idle=False, no_prop=True, **kw):
        d = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        if no_prop:
            for c in d['cues']:
                c.pop('prop', None)
        if idle:
            d['sudden']['game_stall']['idle'] = [{'line': t, 'mood': 'calm'} for t in IDLE]
        super().__init__(script=d, **kw)
        self.show.page_change('claim', hidden=False)
        self.show.page_change('loaded')

    def swap(self, release=True, load_s=2.0, hidden=False):
        """重新整理：舊頁讓位 → 0.3 秒後新頁登記 → load_s 秒後載入完成（None＝不載入）。"""
        if release:
            self.show.page_change('release')
            self.step(0.3)
        self.show.page_change('claim', hidden=hidden)
        self.new_page = list(self.directives())     # 新頁第一次取到的全部指令
        if load_s is not None:
            self.step(load_s)
            self.show.page_change('loaded')

    def kinds(self):
        return [d['kind'] for d in self.directives()]

    def logs(self, kind):
        return [x for x in self.show.events_log if x['kind'] == kind]

    def to_match(self, at=13.0):
        self.show.start()
        self.step(at)
        assert self.show.match['active'] and self.show.match['started'], self.show.match

    def finish_match(self, winner=0):
        self.show.game_event('matchEnd', {'winner': winner, 'margin': 9})


class WaitRulesTests(unittest.TestCase):
    """共通：等播出頁期間停住；新頁只拿到目前場景；載入 30 秒上限。"""

    def test_first_page_is_not_a_swap(self):
        h = PH()
        self.assertEqual(h.logs('page_swap'), [])
        self.assertFalse(h.show.state()['page']['waiting'])

    def test_release_starts_waiting_and_time_stops_until_loaded(self):
        h = PH(); h.show.start(); h.step(2)
        h.show.page_change('release')
        t0 = h.show.show_time
        self.assertTrue(h.show.state()['page']['waiting'])
        self.assertFalse(h.show.state()['page']['loaded'])
        h.step(5)
        self.assertEqual(h.show.show_time, t0, '讓位後節目時間就停住')
        h.show.page_change('claim', hidden=False)
        h.step(8)
        self.assertEqual(h.show.show_time, t0, '新頁登記後、載入前仍停住')
        self.assertEqual(h.kinds(), ['scene'], '等待期間不送新台詞')
        h.show.page_change('loaded')
        st = h.show.state()['page']
        self.assertTrue(st['loaded']); self.assertFalse(st['waiting'])
        h.step(1)
        self.assertAlmostEqual(h.show.show_time, t0 + 1, delta=0.15)

    def test_page_gone_without_release_waits_from_claim(self):
        h = PH(); h.show.start(); h.step(2)
        h.swap(release=False, load_s=None)
        t0 = h.show.show_time
        h.step(4)
        self.assertEqual(h.show.show_time, t0)
        self.assertTrue(h.show.state()['page']['waiting'])

    def test_new_page_gets_only_current_scene_and_seq_keeps_growing(self):
        h = PH(); h.to_match()
        before = max(d['seq'] for d in h.directives())
        h.swap(load_s=None)
        self.assertEqual([(d['kind'], d.get('scene')) for d in h.new_page], [('scene', 'main')], '舊字幕、開賽、重開一律不重播')
        self.assertGreater(h.new_page[0]['seq'], before, '序號繼續往上，不歸零')

    def test_loading_over_thirty_seconds_waits_director_and_wakes_once(self):
        h = PH(); h.to_match()
        h.swap(load_s=None)
        h.step(29)
        self.assertEqual((h.show.phase, h.wakes), ('running', []))
        h.step(2)
        self.assertEqual(h.show.phase, 'waiting_director')
        self.assertEqual(h.wakes, ['page-1'])
        h.step(40)
        self.assertEqual(h.wakes, ['page-1'], '同一次換頁只喚醒一次')
        self.assertEqual(h.show.stall_n, 0, '等播出頁不算卡住')

    def test_background_time_does_not_count_toward_thirty_seconds(self):
        h = PH(); h.to_match()
        h.swap(load_s=None, hidden=True)
        h.step(100)
        self.assertEqual((h.show.phase, h.wakes), ('running', []), '背景不算 30 秒')
        h.step(25)
        self.assertEqual(h.show.phase, 'waiting_director')
        self.assertEqual(h.wakes, ['hidden-1'], '背景照 120 秒的規則')

    def test_foreground_seconds_accumulate_across_a_short_background(self):
        h = PH(); h.to_match()
        h.swap(load_s=None)
        h.step(20); h.show.game_event('hidden'); h.step(50); h.show.game_event('visible'); h.step(8)
        self.assertEqual(h.wakes, [])
        h.step(4)
        self.assertEqual(h.wakes, ['page-1'])

    def test_each_swap_logged_once_and_reload_count_untouched(self):
        h = PH(); h.to_match()
        h.show.seg_reloads = 1
        for _ in range(3):
            h.swap(); h.step(3)
        self.assertEqual([x['n'] for x in h.logs('page_swap')], [1, 2, 3])
        self.assertEqual(h.show.seg_reloads, 1, '不增加也不清除自動重開次數')
        self.assertEqual(h.show.stall_n, 0)

    def test_pending_prop_receipt_is_cancelled_not_failed(self):
        h = PH(no_prop=False)
        with h.show.lock:
            h.show.phase = 'running'
            h.show._send_fx('heart', h.clock())
        self.assertTrue(h.show.waits)
        h.swap(load_s=6)
        h.step(2)
        self.assertEqual(dict(h.show.prop_fail), {}, '不算道具失敗')
        self.assertNotIn('heart', h.show.disabled_props)
        self.assertEqual(h.show.waits, {})

    def test_question_during_wait_is_skipped(self):
        h = PH(); h.show.start(); h.step(2)
        h.show.page_change('release')
        self.assertEqual(h.show.viewer_question('q1', 'hi')['status'], 'skipped')
        self.assertEqual(h.show.phase, 'running')

    def test_late_game_events_during_wait_are_ignored(self):
        h = PH(); h.to_match()
        h.swap(load_s=None)
        n = len(h.directives())
        for name in ('start', 'matchEnd', 'tenSeconds', 'leadChange', 'revealTimeout'):
            h.show.game_event(name, {'winner': 0, 'margin': 3, 'a': 'x', 'b': 'y'})
        self.assertEqual(len(h.directives()), n)
        self.assertIsNone(h.show.match['result'])
        self.assertEqual(h.show.phase, 'running')


class EngineTableTests(unittest.TestCase):
    def test_row_ready_shows_start_button_and_starts_from_top(self):
        h = PH()
        h.swap()
        self.assertEqual(h.show.phase, 'ready')
        self.assertTrue(h.show.start())
        h.step(1)
        self.assertEqual(h.texts(), [L1])

    def test_row_before_match_continues_with_next_line(self):
        h = PH(); h.show.start(); h.step(2)          # S1 講到一半
        t0 = h.show.show_time
        h.swap()
        h.step(12)
        self.assertEqual(h.texts()[:2], [L2, L3], '被切斷的 S1 不補講，也不跳到開賽點')
        self.assertEqual(len(h.logs('match_start')), 1)
        self.assertAlmostEqual(h.show.show_time, t0 + 12, delta=0.2)

    def test_row_after_match_continues_and_does_not_open_new_match(self):
        h = PH(); h.to_match(); h.finish_match(0); h.step(8.5)
        self.assertIn('【合成】結果出爐。', h.texts())
        h.swap(); h.step(15)
        self.assertEqual(len(h.logs('match_start')), 1, '結算後不再開一場')
        self.assertNotIn('【合成】結果出爐。', h.texts())
        self.assertEqual(h.show.phase, 'ending')

    def test_row_match_over_but_result_line_pending(self):
        h = PH(); h.to_match(); h.finish_match(1)     # 已分出勝負，結算台詞還沒講
        h.swap(); h.step(10)
        self.assertEqual(len(h.logs('match_start')), 1)
        self.assertEqual(h.texts().count('【合成】另一種結果。'), 1)

    def test_row_in_match_goes_back_to_start_point_with_one_new_match(self):
        h = PH(); h.to_match(13.0)
        h.swap()
        self.assertEqual(h.show.show_time, 8, '節目時間回到開賽點')
        self.assertIsNone(h.show.match['result'])
        h.step(1)
        self.assertEqual(h.kinds().count('start_match'), 1)
        self.assertEqual(h.texts(), [L3], '從開賽點那句開始')
        h.step(5)
        self.assertEqual(h.texts(), [L3, L4])
        self.assertEqual(len(h.logs('match_start')), 2)
        self.assertEqual((h.show.stall_n, h.show.seg_reloads, h.wakes), (0, 0, []))
        h.finish_match(0); h.step(20)
        self.assertEqual(h.texts().count('【合成】結果出爐。'), 1)
        self.assertEqual(h.show.phase, 'ending')

    def test_loaded_but_match_never_starts_is_a_stall_after_twenty_seconds(self):
        h = PH(); h.to_match()
        h.alive = False
        h.swap()
        h.step(E.START_WAIT_S - 1)
        self.assertEqual(h.show.stall_n, 0, '收到 start 之前不算 5 秒沉默')
        h.step(2)
        self.assertEqual(h.show.stall_n, 1, '20 秒上限仍要判定')

    def test_row_question_before_match(self):
        h = PH(); h.show.start(); h.step(3.8)
        self.assertEqual(h.show.viewer_question('q1', 'hi')['status'], 'accepted')
        h.step(0.5)
        h.swap(); h.step(1)
        self.assertEqual(h.show.phase, 'running')
        self.assertEqual(h.texts(), [L2], '不補答，接著演下一句')
        h.step(10)
        self.assertFalse([t for t in h.texts() if '備援' in t or '留言' in t])

    def test_row_question_in_match_goes_back_to_start(self):
        h = PH(); h.to_match(16.0)
        self.assertEqual(h.show.viewer_question('q1', 'hi')['status'], 'accepted')
        h.swap()
        self.assertEqual((h.show.phase, h.show.show_time), ('running', 8))
        h.step(2)
        self.assertEqual(h.texts(), [L3])

    def _stall(self, stage):
        h = PH(); h.to_match(); h.alive = False
        for _ in range(400):
            h.step(0.1)
            if h.show.held and h.show.held['stage'] == 'reload' and stage == 'after_reload':
                h.ack_all(kind='reload_game')
            if h.show.held and h.show.held['stage'] == stage:
                return h
        self.fail(stage)

    def test_row_stall_in_every_stage_goes_back_to_start(self):
        for stage in ('f1', 'reload', 'after_reload'):
            with self.subTest(stage=stage):
                h = self._stall(stage)
                n = h.show.seg_reloads
                h.alive = True
                h.swap(load_s=1)
                self.assertIsNone(h.show.held)
                self.assertEqual((h.show.phase, h.show.show_time), ('running', 8))
                h.step(20)
                self.assertNotIn(STALL1, h.texts()); self.assertNotIn(RELOADED, h.texts())
                self.assertEqual(h.texts()[:2], [L3, L4])
                self.assertNotIn('reload_game', h.kinds())
                self.assertEqual((h.show.seg_reloads, h.wakes), (n, []))

    def test_row_waiting_director_restores_scene_then_idle_and_keeps_deadline(self):
        h = PH(idle=True, wake_timeout=60); h.to_match()
        with h.show.lock:
            h.show._enter_wait(h.clock(), 'stall', event='stall-x')
        deadline = h.show._wake_deadline
        h.step(10)
        h.swap(load_s=None)
        self.assertEqual([(d['kind'], d.get('scene')) for d in h.new_page], [('scene', 'fallback')])
        h.step(10)
        self.assertEqual(h.texts(), [], '等播出頁期間不送待機台詞')
        h.show.page_change('loaded')
        h.step(8)
        self.assertTrue(h.texts() and set(h.texts()) <= set(IDLE), '載入後待機台詞接著輪播')
        self.assertEqual(h.show.phase, 'waiting_director')
        self.assertEqual((h.wakes, h.show._wake_deadline), (['stall-x'], deadline))
        self.assertNotIn('start_match', h.kinds())
        h.step(40)
        self.assertIn(GIVEUP, h.texts(), '期限照原本的時間到')

    def test_row_director_keeps_control_and_fails_pending_reload(self):
        h = PH(); h.to_match()
        lease = h.show.command(cmd('take', ttl=60))['lease']
        h.show.command(cmd('reload_game', cmd_id='r1', lease=lease))
        h.swap(load_s=None)
        rec = h.show.commands['r1']
        self.assertEqual(rec['status'], 'failed')
        self.assertIn('播出頁已更換', rec['reason'])
        self.assertEqual([d['kind'] for d in h.new_page], ['scene'])
        h.show.page_change('loaded'); h.step(5)
        self.assertEqual((h.show.controller, h.show.phase), ('director', 'director'))
        self.assertEqual(h.kinds(), ['scene'], '不自己開賽')

    def test_row_stopped_new_page_is_stopped_too(self):
        h = PH(); h.to_match()
        h.show.command(cmd('stop'))
        h.swap()
        self.assertEqual({d['kind'] for d in h.new_page}, {'stop', 'scene'})
        self.assertEqual([d['scene'] for d in h.new_page if d['kind'] == 'scene'], ['safe'])
        h.step(40)
        self.assertEqual(h.show.phase, 'stopped')
        self.assertNotIn('start_match', h.kinds()); self.assertEqual(h.texts(), [])

    def test_row_ending_restores_only_ending_scene(self):
        h = PH(); h.to_match(); h.finish_match(0); h.step(25)
        self.assertEqual(h.show.phase, 'ending')
        h.swap(); h.step(40)
        self.assertEqual([(d['kind'], d.get('scene')) for d in h.directives()], [('scene', 'ending')])
        self.assertEqual((h.show.phase, h.wakes), ('ending', []))

    def test_take_and_release_while_waiting_for_page(self):
        """等播出頁期間導播接手再交還：控制權照常，節目仍等新頁載入才走。"""
        h = PH(); h.to_match()
        h.swap(load_s=None)
        lease = h.show.command(cmd('take', ttl=60))['lease']
        h.step(35)
        self.assertEqual(h.wakes, [], '導播控制中不算 30 秒')
        h.show.command(cmd('goto_cue', cue='S3', lease=lease))
        self.assertEqual(h.show.command(cmd('release', lease=lease))['status'], 'done')
        n = len(h.directives()); h.step(5)
        self.assertEqual(len(h.directives()), n)
        h.show.page_change('loaded'); h.step(1)
        self.assertEqual(h.kinds().count('start_match'), 1)


class ApprovedGapTests(unittest.TestCase):
    """規則表的四點補充：沒有新頁、期限在等待期間到、交還時頁面上沒有比賽（第 2 點「載入完成」在 player_scenario.js）。"""

    def test_released_and_nobody_comes_wakes_after_thirty_real_seconds(self):
        for hidden in (False, True):
            with self.subTest(old_page_hidden=hidden):
                h = PH(); h.show.start(); h.step(2)
                if hidden:
                    h.show.game_event('hidden')
                h.show.page_change('release')
                h.step(29)
                self.assertEqual(h.wakes, [])
                h.step(2)
                self.assertEqual((h.show.phase, h.wakes), ('waiting_director', ['page-1']))
                h.show.page_change('claim', hidden=False); h.step(35)
                self.assertEqual(h.wakes, ['page-1'], '已經在等導播，不重複喚醒')

    def test_new_page_gets_its_own_thirty_seconds(self):
        h = PH(); h.show.start(); h.step(2)
        h.show.page_change('release'); h.step(25)
        h.show.page_change('claim', hidden=False); h.step(29)
        self.assertEqual(h.wakes, [])
        h.step(2)
        self.assertEqual(h.wakes, ['page-1'])

    def test_handback_before_page_is_ready_gets_a_fresh_thirty_seconds(self):
        """超過 30 秒由導播接手，頁面還沒好就交還：重新計 30 秒，不可以立刻又回到等導播。"""
        h = PH(); h.to_match(); h.swap(load_s=None); h.step(31)
        self.assertEqual(h.show.phase, 'waiting_director')
        lease = h.show.command(cmd('take', ttl=60))['lease']; h.step(5)
        self.assertEqual(h.show.command(cmd('release', lease=lease))['status'], 'done')
        h.step(20)
        self.assertEqual(h.show.phase, 'running')
        h.show.page_change('loaded'); h.step(1)
        self.assertEqual((h.show.cue_id, h.wakes), ('S3', ['page-1']))

    def test_no_wake_when_ready_stopped_ending_or_director(self):
        def ready(h): pass
        def stopped(h): h.show.start(); h.step(2); h.show.command(cmd('stop'))
        def ending(h): h.to_match(); h.finish_match(0); h.step(25)
        def director(h): h.to_match(); h.show.command(cmd('take', ttl=100))
        for prep in (ready, stopped, ending, director):
            with self.subTest(state=prep.__name__):
                h = PH(); prep(h); phase = h.show.phase
                h.show.page_change('release'); h.step(60)
                self.assertEqual((h.wakes, h.show.phase), ([], phase))

    def _due_while_waiting(self):
        h = PH(wake_timeout=40); h.to_match()
        with h.show.lock:
            h.show._enter_wait(h.clock(), 'stall', event='stall-x')
        h.step(20); h.show.page_change('release'); h.step(60)
        self.assertEqual(h.show.phase, 'waiting_director')
        self.assertNotIn(GIVEUP, h.texts())
        self.assertEqual(len(h.logs('giveup_due')), 1, '期限到先記一筆')
        return h

    def test_deadline_during_wait_plays_closing_line_once_after_load(self):
        h = self._due_while_waiting()
        h.show.page_change('claim', hidden=False); h.step(5)
        self.assertEqual(h.texts(), [])
        h.show.page_change('loaded'); h.step(20)
        self.assertEqual(h.texts().count(GIVEUP), 1)
        self.assertEqual((h.show.phase, len(h.logs('giveup'))), ('ending', 1))

    def test_director_can_still_take_or_stop_after_deadline_without_page(self):
        h = self._due_while_waiting()
        self.assertEqual(h.show.command(cmd('take', ttl=60))['status'], 'done')
        h.swap(release=False); h.step(3)
        self.assertNotIn(GIVEUP, h.texts())
        h = self._due_while_waiting()
        h.show.command(cmd('stop'))
        self.assertEqual(h.show.phase, 'stopped')
        h.swap(release=False); h.step(3)
        self.assertEqual((h.show.phase, h.texts()), ('stopped', []))

    def _release(self, h, lease, **kw):
        r = h.show.command(cmd('release', lease=lease, **kw)); h.step(0.5)
        return r

    def test_release_without_match_on_page_returns_to_start_point(self):
        """接回點在開賽點之後、結算台詞之前，而目前頁面沒有進行中的比賽：改從開賽點接回（安全段落、goto_cue、--to 都一樣）。"""
        def by_swap(h, lease): h.swap()
        def by_reload(h, lease):
            h.show.command(cmd('reload_game', lease=lease)); h.ack_all(kind='reload_game')
        for lose_match in (by_swap, by_reload):
            for how in ('safe', 'goto', 'to'):
                with self.subTest(lose=lose_match.__name__, how=how):
                    h = PH(); h.data['cues'][3]['safe'] = True       # S4：比賽中的安全段落
                    h.show.cues['S4']['safe'] = True
                    h.to_match(14)
                    lease = h.show.command(cmd('take', ttl=100))['lease']
                    lose_match(h, lease)
                    if how == 'goto':
                        h.show.command(cmd('goto_cue', cue='S4', lease=lease))
                    r = self._release(h, lease, **({'to': 'S4'} if how == 'to' else {}))
                    self.assertIn('S3', r['reason']); self.assertIn('沒有進行中的比賽', r['reason'])
                    self.assertEqual(h.show.cue_id, 'S3')
                    self.assertTrue(h.show.match['active'])

    def test_release_with_match_still_running_is_unchanged(self):
        h = PH(); h.show.cues['S4']['safe'] = True; h.to_match(14)
        lease = h.show.command(cmd('take', ttl=100))['lease']; h.step(1)
        r = self._release(h, lease)
        self.assertEqual(r['reason'], '從 S4 接回')
        self.assertEqual((h.show.cue_id, len(h.logs('match_start'))), ('S4', 1))

    def test_release_at_settle_line_without_match_returns_to_start_point(self):
        """接回點就是結算台詞（要賽果才講）：頁面上沒有比賽就不會有賽果，一樣從開賽點接，而且能演到結尾。"""
        for cue in ('S5', 'S6'):
            for how in ('goto', 'to'):
                for over in (False, True):                       # 比賽中換頁；已經分出勝負（賽果保留，不重開）
                    with self.subTest(cue=cue, how=how, over=over):
                        h = PH(); h.to_match(14)
                        if over:
                            h.finish_match(0)
                        lease = h.show.command(cmd('take', ttl=100))['lease']; h.swap()
                        if how == 'goto':
                            h.show.command(cmd('goto_cue', cue=cue, lease=lease))
                        r = self._release(h, lease, **({'to': cue} if how == 'to' else {}))
                        if over:
                            self.assertEqual(r['reason'], f'從 {cue} 接回')
                            h.step(20)
                        else:
                            self.assertIn('從 S3 接回', r['reason']); self.assertIn('沒有進行中的比賽', r['reason'])
                            h.step(6); h.show.game_event('start'); h.finish_match(0); h.step(20)
                        self.assertEqual((h.show.phase, len(h.logs('match_start'))), ('ending', 1 if over else 2))

    def test_release_at_settle_line_with_match_running_is_unchanged(self):
        h = PH(); h.to_match(14); lease = h.show.command(cmd('take', ttl=100))['lease']
        self.assertEqual(self._release(h, lease, to='S5')['reason'], '從 S5 接回')

    def test_release_outside_match_part_is_unchanged(self):
        for to in ('S1', 'S3', 'S7'):
            with self.subTest(to=to):
                h = PH(); h.to_match(14)
                lease = h.show.command(cmd('take', ttl=100))['lease']; h.swap()
                self.assertEqual(self._release(h, lease, to=to)['reason'], f'從 {to} 接回')


class TitleTests(unittest.TestCase):
    """新頁的標題卡由伺服器決定，和目前場景一起給；頁面不自己猜。開演前不帶（頁面照舊寫「比賽即將開始」）。"""

    def title(self, h):
        return [d.get('title') for d in h.new_page if d['kind'] == 'scene']

    def test_before_match_has_no_title(self):
        h = PH(); h.show.start(); h.step(2); h.swap()
        self.assertEqual(self.title(h), [None])
        h.step(12)
        self.assertEqual(h.kinds().count('start_match'), 1)

    def test_in_match_is_paused_until_new_match(self):
        h = PH(); h.to_match(); h.swap()
        self.assertEqual(self.title(h), ['paused'])

    def test_after_match_is_over(self):
        h = PH(); h.to_match(); h.finish_match(0); h.swap()       # 賽果已出，結算台詞還沒講
        self.assertEqual(self.title(h), ['over'])
        h = PH(); h.to_match(); h.finish_match(0); h.step(8.5); h.swap()   # 結算台詞講過
        self.assertEqual(self.title(h), ['over'])
        h.step(15); self.assertEqual(h.show.phase, 'ending')
        h.swap()                                                 # 片尾
        self.assertEqual(self.title(h), ['over'])

    def test_second_match_on_new_page_is_paused_then_over(self):
        h = PH(); h.to_match(); h.finish_match(0); h.step(1)
        lease = h.show.command(cmd('take', ttl=100))['lease']
        h.show.command(cmd('goto_cue', cue='S3', lease=lease)); h.show.command(cmd('release', lease=lease)); h.step(2)
        h.swap()
        self.assertEqual(self.title(h), ['paused'], '重賽中換頁：上一場的賽果不算')
        h.step(5); h.show.game_event('start'); h.finish_match(1); h.swap()
        self.assertEqual(self.title(h), ['over'])

    def test_waiting_director_and_giveup(self):
        h = PH(); h.to_match(); h.swap(load_s=None); h.step(31)
        self.assertEqual(h.show.phase, 'waiting_director')
        h.swap(); self.assertEqual(self.title(h), ['paused'])
        h.step(130)                                              # 沒人接手，收尾
        self.assertEqual(h.show.phase, 'ending')
        h.swap(); self.assertEqual(self.title(h), ['over'], '提早收尾也不寫即將開始')

    def test_handed_back_before_new_page_arrives_still_gets_title(self):
        """交還會清掉目前場景：新頁登記時沒有場景可給（頁面停在安全畫面，看不到標題卡），之後的第一個場景要帶標題。"""
        h = PH(); h.to_match(); h.show.page_change('release')
        lease = h.show.command(cmd('take', ttl=60))['lease']; h.show.command(cmd('release', lease=lease))
        h.swap(release=False); h.step(0.5)
        self.assertEqual([d.get('title') for d in h.directives() if d['kind'] == 'scene'], ['paused'])

    def test_restart_show_goes_back_to_before_match(self):
        h = PH(); h.to_match()
        lease = h.show.command(cmd('take', ttl=60))['lease']; h.show.command(cmd('restart_show', lease=lease))
        h.swap()
        self.assertEqual(self.title(h), ['soon'])

    def test_normal_show_without_swap_never_carries_title(self):
        h = PH(); h.to_match(); h.finish_match(0); h.step(20)
        self.assertEqual(h.show.phase, 'ending')
        self.assertFalse([d for d in h.directives() if 'title' in d])


class SayWhileWaitingTests(unittest.TestCase):
    def test_say_fails_until_page_is_loaded(self):
        h = PH(); h.to_match()
        lease = h.show.command(cmd('take', ttl=60))['lease']
        say = lambda: h.show.command(cmd('say', text='導播說一句', lease=lease))
        h.show.page_change('release')
        for claimed in (False, True):                            # 還沒有新頁、新頁載入中
            with self.subTest(claimed=claimed):
                n = len(h.directives()); r = say()
                self.assertEqual((r['status'], r['reason']), ('failed', '播出頁還沒載入完成，請稍後再說'))
                self.assertEqual(len(h.directives()), n, '不可以送出字幕')
                self.assertEqual(h.logs('cmd')[-1]['status'], 'failed')
            h.show.page_change('claim', hidden=False)
        h.show.page_change('loaded')
        self.assertEqual(say()['status'], 'done')
        self.assertEqual(h.texts()[-1], '導播說一句')


class ServerPageStateTests(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.log = HERE / 'rehearsal-local' / 'logs' / f'test-swap-{self.port}.jsonl'
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.srv, self.httpd = SRV.build(self.port, str(EXAMPLE), str(self.log), sim=True, fake_model=True)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown(); self.httpd.server_close(); self.srv.close(); self.log.unlink(missing_ok=True)

    def req(self, method, path, body=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=8)
        c.request(method, path, body=json.dumps(body).encode() if body is not None else None,
                  headers={'Host': f'127.0.0.1:{self.port}', 'Content-Type': 'application/json', 'X-Show-Control': '1'})
        r = c.getresponse(); raw = json.loads(r.read() or b'{}'); c.close()
        return r.status, raw

    def claim(self, pid, **kw):
        return self.req('POST', '/api/page', {'pid': pid, **kw})[1]

    def test_swap_over_http_reaches_engine(self):
        self.claim('A'); self.req('POST', '/api/heartbeat', {'pid': 'A', 'loaded': True})
        self.req('POST', '/api/start', {'pid': 'A'}); self.srv.show.tick()
        self.assertTrue(self.req('GET', '/api/state')[1]['page']['loaded'])
        self.claim('A', release=True)
        self.assertTrue(self.req('GET', '/api/state')[1]['page']['waiting'])
        self.assertTrue(self.claim('B')['owner'])
        code, ds = self.req('GET', '/api/next?after=0&pid=B')
        self.assertEqual((code, [d['kind'] for d in ds]), (200, ['scene']))
        self.assertFalse(self.req('GET', '/api/state')[1]['page']['loaded'])
        self.req('POST', '/api/heartbeat', {'pid': 'B', 'loaded': True})
        self.assertEqual(self.req('GET', '/api/state')[1]['page']['waiting'], False)

    def test_run_of_late_heartbeats_does_not_keep_a_gone_page_alive(self):
        """頁面已經不在了，卡在路上的舊心跳陸續才到：不算還活著，也不改背景狀態。"""
        self.claim('A'); self.req('POST', '/api/heartbeat', {'pid': 'A', 'n': 50, 'hidden': False})
        with self.srv.page_lock:
            self.srv.page['last'] -= 60
            last = self.srv.page['last']
        for n in (49, 48, 30, 12, 3):
            self.req('POST', '/api/heartbeat', {'pid': 'A', 'n': n, 'hidden': True})
            self.assertEqual((self.srv.page['last'], self.srv.page['n'], self.srv.page['hidden']), (last, 50, False))
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'n': 51, 'hidden': False})
        self.assertGreater(self.srv.page['last'], last, '較新的心跳照常更新')

    def _blocked_while_applying(self, target, call):
        """讓請求停在「身分已通過、正要套用」：這時讓位必須等它套用完，不可以插進來。"""
        self.claim('A')
        inside, go, order = threading.Event(), threading.Event(), []
        orig = getattr(self.srv.show, target)

        def slow(*a, **kw):
            inside.set(); go.wait(5)
            r = orig(*a, **kw); order.append('applied'); return r
        setattr(self.srv.show, target, slow)
        t1 = threading.Thread(target=call); t1.start()
        self.assertTrue(inside.wait(5))
        t2 = threading.Thread(target=lambda: (self.claim('A', release=True), order.append('released'))); t2.start()
        t2.join(0.4)
        waited = t2.is_alive()
        go.set(); t1.join(5); t2.join(5)
        self.assertTrue(waited, '套用到一半時不可以換頁')
        self.assertEqual(order, ['applied', 'released'])

    def test_check_and_apply_share_one_lock_for_events(self):
        self._blocked_while_applying('game_event', lambda: self.req('POST', '/api/game', {'pid': 'A', 'name': 'matchEnd'}))

    def test_check_and_apply_share_one_lock_for_directives(self):
        self._blocked_while_applying('next_directives', lambda: self.req('GET', '/api/next?after=0&pid=A'))

    def test_check_and_apply_share_one_lock_for_ack_and_start(self):
        self._blocked_while_applying('ack', lambda: self.req('POST', '/api/ack', {'pid': 'A', 'seq': 1, 'status': 'done'}))
        self.srv.page = None
        self._blocked_while_applying('start', lambda: self.req('POST', '/api/start', {'pid': 'A'}))

    def test_late_request_from_old_page_cannot_touch_new_match(self):
        self.claim('A'); self.claim('A', release=True); self.claim('B')
        with self.srv.show.lock:
            self.srv.show._set_stage('playing', time.monotonic(), 'test')
        self.assertEqual(self.req('POST', '/api/game', {'pid': 'A', 'name': 'matchEnd', 'data': {'winner': 0}})[0], 409)
        self.assertTrue(self.srv.show.match['active'])

    def test_no_deadlock_under_mixed_load(self):
        self.claim('A')
        stop, errs = threading.Event(), []

        def ticker():
            while not stop.is_set():
                self.srv.show.tick(); time.sleep(0.002)   # 比正式的 0.1 秒密很多，但不獨佔鎖

        def worker(i):
            try:
                for n in range(25):
                    self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': n % 2 == 0, 'loaded': True})
                    self.req('GET', '/api/next?after=0&pid=A'); self.req('GET', '/api/state')
                    if i == 0:
                        self.claim('A', release=True); self.claim('A')
            except Exception as e:  # noqa: BLE001
                errs.append(repr(e))
        tk = threading.Thread(target=ticker, daemon=True); tk.start()
        ws = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(6)]
        for w in ws: w.start()
        for w in ws: w.join(40)
        stop.set()
        self.assertFalse(any(w.is_alive() for w in ws), '有請求卡死')
        self.assertEqual(errs, [])

    def test_hidden_event_before_heartbeat_keeps_background_grace(self):
        self.claim('A'); self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': False, 'loaded': True})
        self.req('POST', '/api/game', {'pid': 'A', 'name': 'hidden'})
        self.assertTrue(self.srv.page['hidden'], '事件要同時更新伺服器登記')
        self.srv.page['last'] -= 6                    # 背景降頻：心跳 6 秒沒來
        self.assertEqual(self.claim('B'), {'owner': False, 'reason': 'wait'}, '背景頁有 75 秒寬限')

    def test_visible_event_restores_foreground_limit(self):
        self.claim('A'); self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': True, 'loaded': True})
        self.req('POST', '/api/game', {'pid': 'A', 'name': 'visible'})
        self.assertFalse(self.srv.page['hidden'])
        self.srv.page['last'] -= 6
        self.assertTrue(self.claim('B')['owner'])

    def test_visibility_event_counts_as_sign_of_life(self):
        self.claim('A'); self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': True, 'loaded': True})
        self.srv.page['last'] -= 70
        self.req('POST', '/api/game', {'pid': 'A', 'name': 'visible'})
        self.assertEqual(self.claim('B')['owner'], False, '剛回到前景的頁面還活著')

    def test_older_heartbeat_arriving_late_does_not_undo_visibility_event(self):
        self.claim('A', n=1)
        self.req('POST', '/api/game', {'pid': 'A', 'name': 'hidden', 'n': 5})
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': False, 'n': 4})     # 比較早送出、比較晚到
        self.assertTrue(self.srv.page['hidden']); self.assertTrue(self.srv.show.state()['page']['hidden'])
        self.req('POST', '/api/heartbeat', {'pid': 'A', 'hidden': False, 'n': 6})
        self.assertFalse(self.srv.page['hidden']); self.assertFalse(self.srv.show.state()['page']['hidden'])

    def test_denied_ids_do_not_pile_up(self):
        self.claim('A')
        for i in range(30):
            self.claim(f'v{i}'); self.req('POST', '/api/heartbeat', {'pid': 'A'})
            self.assertEqual(self.claim(f'v{i}')['reason'], 'preview')
        self.assertEqual(self.srv.page_denied, {}, '已轉成預覽的代號要清掉')
        self.claim('w1')                               # 等待中就關掉的頁面
        for d in self.srv.page_denied.values():
            d['seen'] -= 1000
        self.claim('w2')
        self.assertEqual(list(self.srv.page_denied), ['w2'])


if __name__ == '__main__':
    unittest.main()
