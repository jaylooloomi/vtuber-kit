"""導播交還控制權（規則表見 README「比賽狀態與交還」）：表上每一格至少一項；交還後再壞掉、換頁、逾時；
台詞跟上比賽；結算依保留的賽果接回；場景指令要不要露出遊戲。假時鐘、假播出頁（fakepage.py），不開瀏覽器。"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
sys.path.insert(0, str(HERE))
from fakepage import Stage, script  # noqa: E402
from show import engine as E  # noqa: E402
from show import script as S  # noqa: E402


def new(at=0.0, **kw):
    return Stage(E, **kw).start(at)


def playing(at=16.0, **kw):
    """演到比賽進行中（合成腳本 8 秒開賽、比賽 36 秒：約 35 秒最後十秒、45 秒分出勝負）。"""
    s = new(at, **kw)
    assert s.show.stage == 'playing', s.show.stage
    return s


def over(**kw):
    """分出勝負，結算第一句還沒講。"""
    s = playing(**kw)
    s.until(lambda: s.show.stage == 'over')
    return s


def starting():
    s = new()
    s.until(lambda: s.page.start_at is not None)      # 頁面已收到開賽，0.7 秒後才開
    return s


def lost():
    s = playing(); s.cmd('take'); s.cmd('reload_game'); s.step(4)
    assert s.show.stage == 'lost'
    return s


def start_count(s):
    return len(s.got('start_match'))


class ScriptOk(unittest.TestCase):
    def test_synthetic_script_is_valid(self):
        self.assertEqual(S.validate(script()), [])

    def test_lines_that_wait_for_the_match_must_come_after_the_start_point(self):
        """開賽點之前（含開賽那句自己）等賽果或比賽事件：比賽還沒開始，永遠等不到。訊息要說是哪一句。"""
        for i, key, val, what in ((1, 'needs', 'match_result', '賽果'), (2, 'needs', 'match_result', '賽果'),
                                  (0, 'on_game', 'tenSeconds', '比賽事件'), (2, 'on_game', 'tenSeconds', '比賽事件')):
            with self.subTest(i=i, key=key):
                d = script(); d['cues'][i][key] = val; cid = d['cues'][i]['id']
                bad = [e for e in S.validate(d) if '開賽點 M0 之後' in e]
                self.assertEqual(len(bad), 1, S.validate(d)); self.assertIn(f'cue {cid}: 等{what}', bad[0])
        for f in (HERE / 'examples').glob('*.json'):
            self.assertEqual(S.validate(json.loads(f.read_text(encoding='utf-8'))), [], f.name)

    def test_result_lines_need_a_start_point(self):
        d = script()
        for c in d['cues']:
            c.pop('start_match', None)
        self.assertTrue(any('沒有開賽點' in e for e in S.validate(d)), S.validate(d))
        for c in d['cues']:
            if c.pop('needs', None):
                c.pop('when', None)
        self.assertEqual(S.validate(d), [], '沒有比賽、也不需要賽果的腳本照樣可以用')


class StageTable(unittest.TestCase):
    """比賽狀態：none／starting／playing／over／lost。"""

    def test_start_match_then_start_event(self):
        s = new(); self.assertEqual(s.show.stage, 'none')
        s.until(lambda: s.show.stage == 'starting')
        s.until(lambda: s.show.stage == 'playing', 3)
        self.assertEqual([(x['frm'], x['to']) for x in s.logs('match_stage')], [('none', 'starting'), ('starting', 'playing')])

    def test_start_event_is_ignored_when_no_match_was_asked_for(self):
        for name, s in (('none', new(1)), ('over', over()), ('lost', lost())):
            with self.subTest(stage=name):
                s.show.game_event('start')
                self.assertEqual(s.show.stage, name)
                self.assertEqual(s.logs('game_ignored')[-1]['event'], 'start')

    def test_start_event_is_ignored_after_stop(self):
        s = starting(); s.cmd('stop'); s.show.game_event('start')
        self.assertEqual(s.show.stage, 'lost')

    def test_match_end_only_counts_while_playing(self):
        s = playing(); s.show.game_event('matchEnd', {'winner': 1, 'margin': 3})
        self.assertEqual((s.show.stage, s.show.result), ('over', {'winner': 'p2', 'margin': 3}))
        for name, s in (('none', new(1)), ('starting', starting()), ('over', over()), ('lost', lost())):
            with self.subTest(stage=name):
                before = s.show.result
                s.show.game_event('matchEnd', {'winner': 1, 'margin': 3})
                self.assertEqual((s.show.stage, s.show.result), (name, before))
                self.assertEqual(s.logs('game_ignored')[-1], {**s.logs('game_ignored')[-1], 'event': 'matchEnd', 'stage': name})

    def test_take(self):
        for name, s, want in (('none', new(1), 'none'), ('starting', starting(), 'lost'), ('playing', playing(), 'playing'), ('over', over(), 'over')):
            with self.subTest(stage=name):
                s.cmd('take')
                self.assertEqual(s.show.stage, want)

    def test_start_sent_just_before_take_still_counts(self):
        s = starting(); s.cmd('take'); s.show.game_event('start')
        self.assertEqual(s.show.stage, 'playing', '接手當下已經開賽，只是通知晚到')

    def test_late_start_does_not_count_after_the_match_was_given_up(self):
        for what in ('reload', 'release', 'swap', 'restart'):
            with self.subTest(what=what):
                s = starting(); s.cmd('take')
                if what == 'reload': s.cmd('reload_game')
                elif what == 'release': s.cmd('release', to='A2')
                elif what == 'swap': s.page.swap()
                else: s.cmd('restart_show')
                s.show.game_event('start')
                self.assertIn(s.show.stage, ('lost', 'none'))

    def test_late_start_never_revives_a_later_match(self):
        s = starting(); s.cmd('take'); s.cmd('release', to='M0')
        s.until(lambda: s.show.stage == 'starting'); s.page.swap(load_s=None)        # 接手時那一場的 start 一直沒到；新的一場也作廢了
        self.assertEqual(s.show.stage, 'lost'); s.show.page_change('loaded')
        s.show.game_event('start'); self.assertEqual(s.show.stage, 'lost')

    def test_reload_game(self):
        for name, s, want in (('starting', starting(), 'lost'), ('playing', playing(), 'lost'), ('over', over(), 'over')):
            with self.subTest(stage=name):
                s.cmd('take'); r = s.show.result
                s.cmd('reload_game')
                self.assertEqual((s.show.stage, s.show.result), (want, r))
                s.step(5)
                self.assertEqual(s.logs('reload_game')[-1]['status'], 'done')   # 回執的紀錄
                self.assertEqual((s.show.stage, s.show.result), (want, r), '回執也不改')

    def test_old_reload_receipt_does_not_cancel_the_new_match(self):
        s = playing(); s.page.reload_s = 6
        s.cmd('take'); s.cmd('reload_game'); s.step(0.5); s.cmd('release', to='M0')
        s.step(12)
        self.assertEqual((s.show.stage, s.page.starts), ('playing', 2))

    def test_stall_gives_up_the_match(self):
        s = playing(); s.page.frozen = True
        s.until(lambda: s.show.phase == 'held', 8)
        self.assertEqual(s.show.stage, 'lost')

    def test_page_swap(self):
        for name, s, want in (('none', new(1), 'none'), ('starting', starting(), 'lost'), ('playing', playing(), 'lost'), ('over', over(), 'over')):
            with self.subTest(stage=name):
                s.page.swap()
                self.assertEqual(s.show.stage, want)
                self.assertEqual(s.show.cursor == s.show.start_cursor, want == 'lost', '作廢才回開賽點')

    def test_stop_giveup_restart(self):
        s = playing(); s.cmd('stop'); self.assertEqual(s.show.stage, 'lost')
        s = playing(); s.cmd('take'); s.cmd('restart_show'); self.assertEqual(s.show.stage, 'none')
        s = over(); s.cmd('take'); s.cmd('restart_show'); self.assertEqual((s.show.stage, s.show.result), ('none', None))
        s = playing(); s.page.set_hidden(True)
        s.until(lambda: s.show.phase == 'waiting_director', 125); self.assertEqual(s.show.stage, 'playing')
        s.until(lambda: s.logs('giveup'), 125)
        self.assertEqual(s.show.stage, 'lost')


class ReleaseTable(unittest.TestCase):
    """交還：接回點 × 比賽狀態。"""

    def release(self, s, to=None):
        r = s.cmd('release', **({'to': to} if to else {}))
        self.assertEqual(r['status'], 'done', r)
        return r

    def test_into_running_match_keeps_it(self):
        for to in (None, 'M1', 'M2', 'T1', 'R1a', 'RR'):
            with self.subTest(to=to):
                s = playing(); s.cmd('take'); s.step(3)
                r = self.release(s, to)
                self.assertEqual((r['reason'], r['resume']), (f'從 {to or "M1"} 接回', to or 'M1'))
                self.assertEqual((s.show.stage, s.show.last_event), ('playing', s.clock.t), '沉默從交還重算')
                s.until(lambda: s.show.phase == 'ending')
                self.assertEqual((start_count(s), s.page.starts), (1, 1))

    def test_into_match_part_without_a_match_goes_to_start_point(self):
        for to in ('M1', 'M2', 'T1', 'R1a', 'RR'):
            for name, make in (('none', lambda: new(1)), ('starting', starting), ('lost', lost)):
                with self.subTest(to=to, stage=name):
                    s = make(); s.cmd('take') if s.show.controller != 'director' else None
                    n = start_count(s)
                    r = self.release(s, to)
                    self.assertEqual(r['resume'], 'M0'); self.assertIn('改從開賽點接回', r['reason'])
                    s.until(lambda: s.show.phase == 'ending')
                    self.assertEqual(start_count(s), n + 1)

    def test_to_start_point_or_before_gives_up_the_match_and_starts_a_new_one(self):
        for to in ('A1', 'A2', 'M0'):
            for name, make in (('none', lambda: new(1)), ('playing', playing), ('over', over), ('lost', lost)):
                with self.subTest(to=to, stage=name):
                    s = make(); s.cmd('take') if s.show.controller != 'director' else None
                    n = start_count(s); t = s.clock.t
                    note = {'playing': '（這一場會放棄，從 M0 重新開賽）', 'over': '（這一場會放棄，賽果作廢，從 M0 重新開賽）'}.get(name, '')
                    self.assertEqual(self.release(s, to)['reason'], f'從 {to} 接回{note}')
                    self.assertEqual((s.show.stage, s.show.result), ('none' if name == 'none' else 'lost', None))
                    s.until(lambda: s.show.phase == 'ending')
                    self.assertEqual(start_count(s), n + 1)
                    self.assertEqual(s.said(t).count('RR'), 1)

    def test_receipt_says_the_match_is_given_up_when_the_safe_line_is_before_the_start(self):
        """比賽已在進行，但安全句還在開賽前：沒指定位置交還也會重打，回執要說。"""
        s = playing(10); self.assertEqual(s.show.last_safe, 'A1'); s.cmd('take'); s.step(1)
        self.assertEqual(self.release(s)['reason'], '從 A1 接回（這一場會放棄，從 M0 重新開賽）')
        self.assertEqual(s.logs('cmd')[-1]['reason'], '從 A1 接回（這一場會放棄，從 M0 重新開賽）')
        s.until(lambda: s.show.phase == 'ending'); self.assertEqual(start_count(s), 2)

    def test_receipt_when_taken_right_at_the_start(self):
        s = starting(); s.cmd('take')
        self.assertEqual(self.release(s, 'A2')['reason'], '從 A2 接回（這一場會放棄，從 M0 重新開賽）')

    def test_replayed_match_tells_its_settlement_again(self):
        s = over(); s.until(lambda: 'R1b' in s.said()); s.cmd('take'); t = s.clock.t + 0.01; self.release(s, 'M0')
        s.until(lambda: s.show.phase == 'ending')
        self.assertEqual([x for x in s.said(t) if x[0] == 'R'], ['R1a', 'R1c', 'R1b', 'RR'])

    def test_to_ending_gives_up_a_running_match(self):
        s = playing(); s.cmd('take'); self.release(s, 'E1')
        self.assertEqual(s.show.stage, 'lost')
        s.until(lambda: s.show.phase == 'ending'); self.assertEqual(start_count(s), 1)

    def test_not_started_yet_stays_none(self):
        s = new(1); s.cmd('take'); self.release(s)
        self.assertEqual(s.show.stage, 'none')

    def test_restart_show_hides_the_old_match_at_once(self):
        """不等交還：馬上收起舊比賽畫面、關掉遊戲聲（頁面收到 game='off'）。"""
        for name, make in (('playing', playing), ('over', over)):
            with self.subTest(stage=name):
                s = make(); s.cmd('take'); s.cmd('scene', scene='main'); s.step(1); self.assertTrue(s.page.shown)
                t = s.clock.t; s.cmd('restart_show'); s.step(0.2)
                self.assertFalse(s.page.shown); self.assertEqual(s.show.controller, 'director')
                self.assertEqual([(d['scene'], d['game'], d['title']) for d in s.got('scene', t)], [('main', 'off', 'soon')])
                s.step(20); self.assertFalse(s.page.shown, '交還前也不會再露出')
                self.release(s); s.until(lambda: s.show.phase == 'ending'); self.assertEqual(start_count(s), 2)

    def test_restart_show_begins_from_the_first_line(self):
        s = over(); s.step(6); s.cmd('take'); s.show.seg_reloads = 2
        r = s.cmd('restart_show'); self.assertIn('A1', r['reason'])
        self.assertEqual((s.show.played, s.show.seg_reloads, s.show.result), (set(), 0, None))
        t = s.clock.t
        self.assertEqual(self.release(s)['resume'], 'A1')
        s.until(lambda: s.show.phase == 'ending')
        said = s.said(t)
        self.assertEqual((said[0], said.count('R1a'), start_count(s)), ('A1', 1, 2))

    def test_clocks_restart_at_release(self):
        s = playing(); s.cmd('take', ttl=120); s.page.set_hidden(True); s.step(100)
        self.release(s); s.step(100)
        self.assertEqual((s.show.phase, s.wakes), ('running', []), '背景 120 秒從交還重算')
        s.step(25); self.assertEqual(s.show.phase, 'waiting_director')
        s = playing(); s.page.swap(load_s=None); s.step(20); s.cmd('take'); s.step(20); self.release(s); s.step(25)
        self.assertEqual((s.show.phase, s.wakes), ('running', []), '等新頁 30 秒從交還重算')
        s.step(8); self.assertEqual(s.show.phase, 'waiting_director')


class AfterResultTests(unittest.TestCase):
    """賽果已出之後交還：不重打、不丟賽果；結算照保留的賽果挑，每句最多一次。"""

    def test_every_branch_continues_with_first_unplayed_line(self):
        for winner, margin, lines in ((0, 9, ['R1a', 'R1c', 'R1b', 'RR']), (0, 60, ['R1a', 'R1b', 'RR']), (1, 9, ['R2a', 'R2c', 'R2b', 'RR']),
                                      (1, 60, ['R2a', 'R2b', 'RR']), (2, 0, ['R0a', 'RR'])):
            for heard in range(len(lines) + 1):
                for to in (None, 'M2', 'T1'):
                    with self.subTest(winner=winner, margin=margin, heard=heard, to=to):
                        s = over(winner=winner, margin=margin)
                        if heard:
                            s.until(lambda: lines[heard - 1] in s.said())
                        s.cmd('take'); s.step(2); r = s.cmd('release', **({'to': to} if to else {}))
                        self.assertEqual(r['resume'], lines[heard] if heard < len(lines) else 'E1')
                        self.assertIn('賽果已出', r['reason'])
                        s.until(lambda: s.show.phase == 'ending')
                        said = s.said()
                        self.assertEqual([x for x in said if x.startswith('R')], lines)
                        self.assertEqual((said.count('E1'), start_count(s)), (1, 1))

    def test_result_arriving_while_director_holds_control(self):
        s = playing(40); s.cmd('take', ttl=60); s.step(10); self.assertEqual(s.show.stage, 'over')
        t = s.clock.t; self.assertEqual(s.cmd('release')['resume'], 'R1a')
        s.until(lambda: s.show.phase == 'ending')
        self.assertEqual((s.said(t)[:2], start_count(s)), (['R1a', 'R1c'], 1))

    def test_named_settle_line_may_be_heard_again_but_later_ones_only_once(self):
        s = over(); s.until(lambda: 'R1b' in s.said()); s.cmd('take'); t = s.clock.t + 0.01
        self.assertEqual(s.cmd('release', to='R1a')['reason'], '從 R1a 接回')
        s.until(lambda: s.show.phase == 'ending')
        self.assertEqual([x for x in s.said(t) if x.startswith('R')], ['R1a', 'RR'])

    def test_goto_cue_counts_as_named(self):
        s = over(); s.cmd('take'); s.cmd('goto_cue', cue='M0')
        self.assertEqual(s.cmd('release')['resume'], 'M0')
        self.assertEqual(s.show.stage, 'lost')

    def test_page_swap_after_result_keeps_it(self):
        s = over(); s.cmd('take'); s.page.swap(); s.step(3); s.cmd('release')
        s.until(lambda: s.show.phase == 'ending')
        self.assertEqual((start_count(s), [x for x in s.said() if x[0] == 'R']), (1, ['R1a', 'R1c', 'R1b', 'RR']))


class KeepWatchingTests(unittest.TestCase):
    """必修 1：交還到比賽進行中之後，遊戲再壞掉、換頁都要照平常發現。"""

    def test_freeze_after_release_is_found_in_normal_time_and_recovers(self):
        for to in (None, 'M2', 'T1'):
            with self.subTest(to=to):
                s = playing(); s.cmd('take'); s.step(2); s.cmd('release', **({'to': to} if to else {})); s.step(2)
                s.page.frozen = True
                self.assertLessEqual(s.until(lambda: s.show.phase == 'held', 10), 6.5)
                s.until(lambda: s.got('reload_game'), 20); s.page.frozen = False
                s.until(lambda: s.show.phase == 'ending')
                self.assertEqual((s.page.starts, s.wakes), (2, []))

    def test_swap_after_release_goes_back_to_start_point(self):
        for to in (None, 'M2', 'T1'):
            with self.subTest(to=to):
                s = playing(); s.cmd('take'); s.cmd('release', **({'to': to} if to else {})); s.step(2)
                s.page.swap(); s.step(3)
                s.until(lambda: s.show.phase == 'ending')
                self.assertEqual((s.page.starts, start_count(s), s.wakes), (2, 2, []))

    def test_dead_game_at_release_is_found(self):
        s = playing(); s.cmd('take'); s.page.frozen = True; s.step(20); s.cmd('release', to='M2')
        self.assertLessEqual(s.until(lambda: s.show.phase == 'held', 10), 6)


class WakeEveryWaitTests(unittest.TestCase):
    """必修 2：每一次等導播都喚醒一次，代號不重複、看得出原因。"""

    def twice(self, s, cause, again):
        self.assertEqual(s.show.phase, 'waiting_director')
        self.assertEqual(len(s.wakes), 1)
        s.step(20); self.assertEqual(len(s.wakes), 1, '同一次等待只喚醒一次')
        s.cmd('take'); self.assertIsNone(s.show.state()['director_event']); s.cmd('release')
        again()
        self.assertEqual((s.show.phase, len(s.wakes), len(set(s.wakes))), ('waiting_director', 2, 2), s.wakes)
        for w in s.wakes:
            self.assertTrue(w.startswith(cause + '-'), w)
        self.assertEqual(s.show.state()['director_event'], s.wakes[-1])

    def test_page_never_loads(self):
        s = playing(); s.page.swap(load_s=None); s.step(31)
        self.twice(s, 'page', lambda: s.step(31))

    def test_page_stays_hidden(self):
        s = playing(); s.page.set_hidden(True); s.step(121)
        self.twice(s, 'hidden', lambda: s.step(121))

    def test_hidden_new_page(self):
        s = playing(); s.page.swap(load_s=None, hidden=True); s.step(121)
        self.twice(s, 'hidden', lambda: s.step(121))

    def boom(self, s, on):
        if on:
            s.show._emit_due = lambda now: 1 / 0
        else:
            del s.show._emit_due

    def test_tick_keeps_failing(self):
        s = new(2); self.boom(s, True); s.step(1)
        self.assertEqual(s.show.scene, 'safe')
        self.twice(s, 'halt', lambda: s.step(1))

    def test_lease_expires_twice(self):
        s = playing(); s.cmd('take', ttl=5); s.step(6)
        def again():
            s.cmd('take', ttl=5); s.step(6)
        self.twice(s, 'lease', again)

    def test_reload_fails_twice(self):
        s = playing(); s.page.frozen, s.page.reload_ok = True, False
        s.until(lambda: s.show.phase == 'waiting_director', 60)
        self.twice(s, 'stall', lambda: s.until(lambda: s.show.phase == 'waiting_director', 90))

    def test_failures_are_counted_again_after_release(self):
        s = new(2); s.show._tick_watch = lambda now: 1 / 0          # 等導播期間也一直失敗
        s.step(1); s.cmd('take'); s.cmd('release')
        s.step(0.3); self.assertEqual((s.show.phase, len(s.wakes)), ('running', 1), '交還後重新累計，不會一次失敗就又等導播')
        del s.show._tick_watch; s.step(5); self.assertEqual(s.show.phase, 'running')

    def test_tick_failures_while_waiting_do_not_wake_again(self):
        s = playing(); s.page.swap(load_s=None); s.step(31); d = s.show._wake_deadline
        s.show._tick_page_wait = lambda now, dt: 1 / 0
        s.step(2)
        self.assertEqual((len(s.wakes), s.show.scene, s.show._wake_deadline), (1, 'safe', d))

    def test_failures_after_stop_or_ending_only_leave_a_short_record(self):
        for end in ('stop', 'ending'):
            with self.subTest(end=end):
                s = playing()
                s.cmd('stop') if end == 'stop' else s.until(lambda: s.show.phase == 'ending')
                phase = s.show.phase
                s.show._tick_watch = lambda now: 1 / 0
                s.step(60)
                self.assertEqual((s.show.phase, s.wakes), (phase, []))
                self.assertEqual([x['n'] for x in s.logs('tick_error')], [1, E.TICK_HALT_N], '同樣的錯誤不要每次都寫')

    def test_endless_page_swaps_wake_once_and_do_not_use_up_reloads(self):
        s = playing()
        for _ in range(9):
            s.page.swap(load_s=None); s.step(15)
        self.assertEqual((s.show.phase, len(s.wakes), s.show.seg_reloads), ('waiting_director', 1, 0))
        self.assertTrue(s.wakes[0].startswith('page-'))


class FollowMatchTests(unittest.TestCase):
    """交還到進行中的比賽：台詞跟上比賽進度。"""

    def test_countdown_and_settle_follow_the_match(self):
        s = playing(32); s.cmd('take'); s.step(1); s.cmd('release')          # 接回 M1（節目時間 12 秒），比賽已經 24 秒
        t10 = s.until(lambda: 'tenSeconds' in [n for _, n in s.page.sent], 20)
        s.until(lambda: 'T1' in s.said(), 6)
        self.assertEqual(s.show.stage, 'playing', '倒數在比賽結束前講')
        s.until(lambda: s.show.stage == 'over', 20); s.until(lambda: 'R1a' in s.said(), 1)
        skipped = [x['cue'] for x in s.logs('cue_skipped') if '比賽進度' in x['reason']]
        self.assertLess(t10, 2.5, '測試前提：交還時離剩十秒很近，M1 講不完')
        self.assertEqual(skipped, ['M1', 'M2', 'M3'], 'M1 會壓到倒數，不開始講')
        s.until(lambda: s.show.phase == 'ending')
        self.assertEqual((s.said().count('T1'), start_count(s)), (1, 1))
        self.assertLessEqual(self.count_at(s), 0.3)

    def test_line_that_fits_before_the_countdown_is_still_told(self):
        """早 1.5 秒交還：M1 來得及講完，就不可以為了倒數跳過。"""
        s = playing(30.5); s.cmd('take'); s.step(1); s.cmd('release')
        s.until(lambda: s.show.phase == 'ending')
        self.assertEqual([x['cue'] for x in s.logs('cue_skipped') if '比賽進度' in x['reason']], ['M2', 'M3'])
        self.assertEqual((s.said().count('M1'), s.said().count('T1')), (2, 1)); self.assertLessEqual(self.count_at(s), 3)

    def count_at(self, s):
        """剩十秒之後幾秒出聲。"""
        return next(t for t, cid, _ in s.page.heard if cid == 'T1') - next(t for t, n in s.page.sent if n == 'tenSeconds')

    def test_countdown_already_passed_is_never_told_after_the_match(self):
        s = playing(33); s.cmd('take'); s.step(5); s.cmd('release')           # 最後十秒在接手期間
        s.until(lambda: s.show.stage == 'over', 20); s.until(lambda: 'R1a' in s.said(), 5)      # 最多等前一句講完
        s.until(lambda: s.show.phase == 'ending')
        self.assertNotIn('T1', s.said())
        self.assertIn('T1', [x['cue'] for x in s.logs('cue_skipped')])
        self.assertEqual([x for x in s.said() if x[0] == 'R'], ['R1a', 'R1c', 'R1b', 'RR'])

    def test_early_release_waits_for_the_match_instead_of_skipping_countdown(self):
        s = Stage(E, length=80.0).start(16); s.cmd('take'); s.cmd('release', to='T1')
        s.step(45); self.assertEqual(s.show.cursor, s.show.order.index('T1'), '交還後以比賽為準，不會等 30 秒就跳過')
        s.until(lambda: s.show.phase == 'ending'); self.assertEqual(s.said().count('T1'), 1)

    def test_without_handback_countdown_is_still_skipped_after_thirty_seconds(self):
        s = Stage(E, length=80.0).start(70)
        self.assertEqual([x['reason'] for x in s.logs('cue_skipped') if x['cue'] == 'T1'], ['等不到遊戲事件'])

    def test_new_match_after_handback_is_a_normal_show(self):
        s = playing(); s.cmd('take'); s.cmd('release', to='M2'); self.assertTrue(s.show.follow)
        s.page.swap(); s.step(8); self.assertFalse(s.show.follow)


class RevealTests(unittest.TestCase):
    """接手過之後，場景指令帶要不要露出遊戲。"""

    def last(self, s):
        s.step(0.3); d = s.got('scene')[-1]
        return d['scene'], d.get('title'), d.get('game')

    def test_running_match_is_shown_again_after_fallback(self):
        s = playing(); s.cmd('take'); s.cmd('scene', scene='fallback'); self.assertEqual(self.last(s), ('fallback', 'paused', 'off'))
        self.assertFalse(s.page.shown)
        s.cmd('release'); self.assertEqual(self.last(s), ('main', 'paused', 'live')); self.assertTrue(s.page.shown)

    def test_scene_comes_back_at_once_even_when_the_next_line_has_to_wait(self):
        s = playing(); s.cmd('take'); s.cmd('scene', scene='fallback'); s.step(0.3); s.cmd('release', to='R1a')
        self.assertEqual(self.last(s), ('main', 'paused', 'live')); self.assertNotIn('R1a', s.said())

    def test_old_match_is_hidden_until_the_new_one_starts(self):
        s = playing(); s.cmd('take'); s.cmd('release', to='A1')
        self.assertEqual(self.last(s), ('main', 'soon', 'off'))
        self.assertFalse(s.page.shown); self.assertIsNotNone(s.page.match, '舊的一場還在頁面裡跑，但不露出')
        s.until(lambda: s.page.starts == 2, 20); self.assertTrue(s.page.shown)

    def test_after_result(self):
        s = over(); s.cmd('take'); s.cmd('release'); self.assertEqual(self.last(s), ('main', 'over', 'result'))

    def test_not_started_or_lost(self):
        s = new(1); s.cmd('take'); s.cmd('release'); self.assertEqual(self.last(s), ('main', 'soon', 'off'))
        s = lost(); s.cmd('release', to='M2'); self.assertEqual(self.last(s), ('main', 'paused', 'off'))

    def test_nothing_extra_without_a_director(self):
        s = new(); s.until(lambda: s.show.phase == 'ending')
        self.assertTrue(all(set(d) == {'seq', 'kind', 'scene'} for d in s.got('scene')))


if __name__ == '__main__':
    unittest.main()
