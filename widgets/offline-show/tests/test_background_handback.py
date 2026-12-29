"""背景分頁、重開次數上限、交還後的開賽時限、show.jsonl 寫入鎖（show/engine.py）。

每一項先寫失敗的測試再改程式：
1. 播出頁在背景：不算沉默、不重開、場景不動、通知導播一次；回前景後沉默從零重算；背景超過 wake_timeout 就等導播。
2. 自動重開同一段比賽最多 2 次，第 3 次卡住停在備援並通知導播；導播 release 或下一段比賽才歸零。
3. 交還後的 5 秒要等 game_start 才開始算；等開賽另有時限 START_WAIT_S，超過才算卡住。
5. show.jsonl 寫入同一把鎖（多執行緒寫不會壞行）。
"""
import json
import sys
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'tools'))
from test_engine import EXAMPLE, Harness  # noqa: E402
from show import engine as E  # noqa: E402


def in_match(h, last_offset=0.0, started=True):
    """直接把比賽設成進行中；cue 游標移到最後，節目腳本不會再發出 start_match 蓋掉這裡的設定。"""
    with h.show.lock:
        h.show.cursor = len(h.show.order)
        h.show.match = {'active': True, 'last_event': h.clock() + last_offset, 'result': None,
                        'started': started, 'began': h.clock(), 'hidden': False, 'hidden_since': None}


def reloads(h):
    return [d for d in h.directives() if d['kind'] == 'reload_game']


class NotifyVsWakeTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        self.h.show.start()
        self.h.alive = False
        in_match(self.h)

    def test_stopped_show_does_not_notify_on_background(self):
        with self.h.show.lock:
            self.h.show.phase = 'stopped'
        self.h.show.game_event('hidden')
        self.assertEqual(self.h.notices, [], '停止後切背景不提醒導播')
        self.assertEqual(self.h.wakes, [])

    def test_background_under_timeout_never_wakes_and_keeps_control(self):
        self.h.show.game_event('hidden')
        self.h.step(30)   # 未超過 120 秒：只提醒，不喚醒
        self.assertEqual(self.h.wakes, [], '背景未超過導播逾時，不呼叫喚醒，控制權不變')
        self.assertEqual(self.h.show.phase, 'running')

    def test_background_over_timeout_waits_director_and_wakes_once_with_real_event_id(self):
        self.h.show.game_event('hidden')
        self.h.step(130)   # 超過 120 秒：進入等導播，喚醒剛好一次
        self.assertEqual(self.h.show.phase, 'waiting_director')
        self.assertEqual(len(self.h.wakes), 1, '超過逾時只喚醒一次')
        self.assertFalse(self.h.wakes[0].startswith('background-'), '代號不可是 background-，否則假導播會忽略真的接手')
        self.assertEqual(self.h.wakes[0], 'hidden-1')


class TwoStartPointsTests(unittest.TestCase):
    def test_script_with_two_start_points_is_refused_with_reason(self):
        import copy
        data = copy.deepcopy(json.loads(EXAMPLE.read_text(encoding='utf-8')))
        starts = [c for c in data['cues'] if c.get('start_match')]
        if len(starts) == 1:
            other = copy.deepcopy(starts[0]); other['id'] = 'extra-start'
            data['cues'].append(other)
        with self.assertRaises(ValueError) as cm:
            E.Show(data, clock=lambda: 0.0)
        self.assertIn('開賽點', str(cm.exception))


class FreezeOnlyDuringMatchTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        self.h.show.start()
        self.h.alive = False

    def test_before_match_in_background_show_time_keeps_running(self):
        self.h.show.game_event('hidden')
        t0 = self.h.show.show_time
        self.h.step(6)              # 腳本的開賽 cue 在 8 秒；8 秒前都還沒開賽
        self.assertAlmostEqual(self.h.show.show_time - t0, 6.0, delta=0.15, msg='開賽前在背景，節目照走')
        self.assertFalse(self.h.show.match['active'])

    def test_background_started_during_match_freezes_then_timeout_wakes_once(self):
        self.h.show.game_event('hidden')          # 先在背景
        in_match(self.h)                          # 之後才開賽
        t0 = self.h.show.show_time
        self.h.step(10)
        self.assertAlmostEqual(self.h.show.show_time, t0, places=3, msg='比賽中在背景，節目時間停住')
        self.h.step(120)
        self.assertEqual(self.h.show.phase, 'waiting_director', '背景超過 120 秒（從切到背景算）就等導播')
        self.assertEqual(len(self.h.wakes), 1)
        self.assertEqual(self.h.wakes[0], 'hidden-1')

    def test_after_match_ends_in_background_show_time_runs_to_ending(self):
        in_match(self.h)
        self.h.show.game_event('hidden')
        with self.h.show.lock:
            self.h.show.match = {'active': False, 'last_event': self.h.clock(), 'result': None}
        t0 = self.h.show.show_time
        self.h.step(20)
        self.assertGreater(self.h.show.show_time, t0 + 15, '比賽結束後在背景，節目照走到收尾')


class FrozenClockAndDeferredReloadTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        self.h.show.start()
        self.h.alive = False
        in_match(self.h)

    def test_show_time_stops_while_hidden_and_resumes_on_front(self):
        self.h.step(1)
        t0 = self.h.show.show_time
        self.h.show.game_event('hidden')
        self.h.step(30)
        self.assertAlmostEqual(self.h.show.show_time, t0, places=3, msg='背景期間節目時間停住')
        self.h.show.game_event('visible')
        self.h.step(2)
        self.assertGreater(self.h.show.show_time, t0, '回前景後節目時間繼續')

    def test_background_timeout_still_uses_wall_clock(self):
        self.h.show.game_event('hidden')
        self.h.step(130)
        self.assertEqual(self.h.show.phase, 'waiting_director', '節目時間停住，逾時仍以牆上時間計')

    def test_stall_not_yet_reloaded_waits_while_hidden_and_reloads_on_front(self):
        with self.h.show.lock:
            self.h.show._start_stall(self.h.clock())
        self.assertEqual(self.h.show.phase, 'held')
        self.h.show.game_event('hidden')
        self.h.step(30)
        self.assertEqual(reloads(self.h), [], '背景期間不送重開')
        self.assertEqual(self.h.show.phase, 'held')
        self.h.show.game_event('visible')
        self.h.step(20)
        self.assertTrue(reloads(self.h), '回前景後才送重開')

    def test_stall_not_yet_reloaded_goes_to_director_after_background_timeout(self):
        with self.h.show.lock:
            self.h.show._start_stall(self.h.clock())
        self.h.show.game_event('hidden')
        self.h.step(130)
        self.assertEqual(reloads(self.h), [], '超過 120 秒背景仍不送重開')
        self.assertEqual(self.h.show.phase, 'waiting_director')
        self.assertEqual(self.h.wakes, ['hidden-1'])


class LateReceiptTests(unittest.TestCase):
    def test_late_done_for_timed_out_reload_does_not_complete_new_reload(self):
        h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        h.show.start()
        calls = []
        with h.show.lock:
            s1 = h.show._send('reload_game', h.clock(), timeout=5,
                              on_done=lambda t: calls.append(('old', 'done')), on_fail=lambda r: calls.append(('old', 'fail')))
        h.step(6)                                   # 第一次重開逾時：等待被移除，記為失敗
        self.assertIn(('old', 'fail'), calls)
        with h.show.lock:
            s2 = h.show._send('reload_game', h.clock(), timeout=20,
                              on_done=lambda t: calls.append(('new', 'done')), on_fail=lambda r: calls.append(('new', 'fail')))
        late = h.show.ack(s1, 'done')                # 舊的回執晚到
        self.assertFalse(late['ok'], '晚到的舊回執不可接受')
        self.assertNotIn(('new', 'done'), calls, '舊回執不可讓新的重開被當成完成')
        self.assertTrue(h.show.ack(s2, 'done')['ok'])
        self.assertIn(('new', 'done'), calls)


class FakeDirectorGuardTests(unittest.TestCase):
    def test_background_event_is_logged_and_never_taken_over(self):
        import os
        import fake_director as fd
        calls = []
        old_ctl, old_env = fd.ctl, os.environ.get('OFFLINE_SHOW_EVENT_ID')
        fd.ctl = lambda *a, **k: calls.append(a) or {'status': 'done'}
        os.environ['OFFLINE_SHOW_EVENT_ID'] = 'background-1'
        try:
            rc = fd.main()
        finally:
            fd.ctl = old_ctl
            if old_env is None:
                os.environ.pop('OFFLINE_SHOW_EVENT_ID', None)
            else:
                os.environ['OFFLINE_SHOW_EVENT_ID'] = old_env
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [], '背景提醒不 take、不 reload_game')


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        self.h.show.start()
        self.h.alive = False          # 模擬背景：播出頁不送 alive
        in_match(self.h)

    def test_hidden_page_does_not_stall_or_reload(self):
        self.h.show.game_event('hidden')
        self.h.step(75)               # 背景 75 秒，比賽 5 秒沉默時限早就過了
        self.assertEqual(self.h.show.stall_n, 0)
        self.assertEqual(reloads(self.h), [])
        self.assertEqual(self.h.show.phase, 'running')
        self.assertEqual(len(self.h.notices), 1, '背景要提醒導播一次')
        self.assertEqual(self.h.wakes, [], '背景提醒不呼叫喚醒')

    def test_background_notice_reaches_director_even_with_standby_watch(self):
        # 有值班（watch）時，背景通知仍要送到外部喚醒（值班只在 waiting_director 才會醒）
        self.h.show.watch = {'state': 'standby', 'last': self.h.clock(), 'event': None}
        self.h.show.game_event('hidden')
        self.assertEqual(len(self.h.notices), 1, '背景提醒要直接送出')
        self.assertEqual(self.h.wakes, [], '背景提醒不呼叫喚醒')
        self.assertIsNone(self.h.show.wake_pending)

    def test_background_notifies_director_once(self):
        self.h.show.game_event('hidden')
        self.h.step(30)
        self.h.show.game_event('hidden')   # 重複回報不再通知
        self.h.step(30)
        self.assertEqual(len(self.h.notices), 1)

    def test_scene_unchanged_while_hidden(self):
        calls = []
        orig = self.h.show._scene
        self.h.show._scene = lambda name, now: (calls.append(name), orig(name, now))[1]
        self.h.show.game_event('hidden')
        self.h.step(20)
        self.assertEqual(calls, [], '背景期間不切場景（不換備援、不換安全畫面）')

    def test_visible_restarts_silence_from_zero(self):
        self.h.show.game_event('hidden')
        self.h.step(75)
        self.h.show.game_event('visible')
        self.h.step(3)                 # 回前景後才 3 秒：還沒到 5 秒，不能立刻判卡住
        self.assertEqual(self.h.show.stall_n, 0)
        self.h.step(4)                 # 共 7 秒沒有 alive：這時才算卡住
        self.assertEqual(self.h.show.stall_n, 1)

    def test_visible_without_takeover_keeps_program_running(self):
        self.h.show.game_event('hidden')
        self.h.step(10)
        self.h.show.game_event('visible')
        self.assertEqual(self.h.show.phase, 'running')
        logged = [x for x in self.h.show.events_log if x.get('kind') == 'page_visible']
        self.assertEqual(len(logged), 1)

    def test_hidden_longer_than_wake_timeout_waits_for_director(self):
        self.h.show.game_event('hidden')
        self.h.step(125)               # 超過導播逾時（wake_timeout 120 秒）
        self.assertEqual(self.h.show.phase, 'waiting_director')
        self.assertEqual(reloads(self.h), [], '背景逾時只等導播，不重開')


class ReloadCapTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        self.h.show.start()
        in_match(self.h)

    def test_third_stall_in_segment_stops_on_fallback_and_notifies(self):
        s = self.h.show
        s._send_reload(self.h.clock(), {'event': 'x', 'reload': None})
        s._send_reload(self.h.clock(), {'event': 'y', 'reload': None})
        self.assertEqual(s.seg_reloads, 2)
        n_before = len(reloads(self.h))
        s._start_stall(self.h.clock())
        self.assertEqual(len(reloads(self.h)), n_before, '第 3 次不再重開')
        self.assertEqual(s.phase, 'waiting_director')
        self.assertEqual(s.scene, 'fallback')
        self.assertTrue(self.h.wakes, '要通知導播')

    def test_release_resets_reload_count(self):
        from test_engine import cmd
        s = self.h.show
        s.seg_reloads = 2
        t = s.command(cmd('take', by='director', ttl=30))
        r = s.command(cmd('release', lease=t['lease'], to=s.order[0]))
        self.assertEqual(r['status'], 'done', r)
        self.assertEqual(s.seg_reloads, 0)

    def test_next_match_segment_resets_reload_count(self):
        s = self.h.show
        s.seg_reloads = 2
        s.seg_cue = None              # 上一段不是這一個開賽點
        start_cues = [c for c in s.order if s.cues[c].get('start_match')]
        self.assertTrue(start_cues, '範例腳本要有 start_match 的 cue')
        s._emit_cue(start_cues[0], self.h.clock())   # 一般進到下一段比賽
        self.assertEqual(s.seg_reloads, 0)

    def test_reload_from_reload_jump_does_not_reset_count(self):
        s = self.h.show
        start_cues = [c for c in s.order if s.cues[c].get('start_match')]
        s.seg_cue = start_cues[0]     # 目前已在這一段
        s.seg_reloads = 1
        s._emit_cue(start_cues[0], self.h.clock())   # 重開完成後跳回同一個開賽點
        self.assertEqual(s.seg_reloads, 1, '重開完成後跳回開賽點，不算新的一段')


class StartWaitTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        self.h.show.start()

    def test_handback_waits_for_game_start_before_counting(self):
        in_match(self.h, started=False)
        # 等開賽的時限內（不到 START_WAIT_S）不算卡住，即使沒有 alive
        self.h.alive = False
        self.h.step(E.START_WAIT_S - 2)
        self.assertEqual(self.h.show.stall_n, 0)

    def test_no_game_start_past_start_wait_is_a_stall(self):
        in_match(self.h, started=False)
        self.h.alive = False
        self.h.step(E.START_WAIT_S + 1)
        self.assertEqual(self.h.show.stall_n, 1)

    def test_five_seconds_count_from_game_start(self):
        in_match(self.h, started=False)
        self.h.alive = False
        self.h.step(2)
        self.h.show.game_event('start')           # 開賽：從這裡開始算 5 秒
        self.assertTrue(self.h.show.match['started'])
        self.h.step(4)
        self.assertEqual(self.h.show.stall_n, 0)
        self.h.step(2)
        self.assertEqual(self.h.show.stall_n, 1)

    def test_start_wait_longer_than_page_reload(self):
        self.assertGreater(E.START_WAIT_S, E.PAGE_RELOAD_MAX_S + 1)
        self.assertLess(E.START_WAIT_S, E.CMD_TIMEOUT_DEFAULT_S)


class LogLockTests(unittest.TestCase):
    def test_log_writes_hold_one_lock(self):
        import tempfile
        d = tempfile.mkdtemp()
        h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        h.show.log_path = Path(d) / 'show.jsonl'
        self.assertTrue(hasattr(h.show, '_file_lock'), '寫檔要有自己的鎖')
        self.assertIsInstance(h.show._file_lock, type(threading.Lock()))

    def test_concurrent_writes_produce_no_bad_lines(self):
        import tempfile
        d = tempfile.mkdtemp()
        h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        h.show.log_path = Path(d) / 'show.jsonl'
        big = 'x' * 4000   # 長行：不加鎖時兩條執行緒的寫入會交錯

        def writer(tag):
            for i in range(200):
                h.show._log('stress', tag=tag, i=i, pad=big)

        ts = [threading.Thread(target=writer, args=(t,)) for t in ('a', 'b', 'c')]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        lines = h.show.log_path.read_text(encoding='utf-8').splitlines()
        bad = 0
        for line in lines:
            try:
                json.loads(line)
            except json.JSONDecodeError:
                bad += 1
        self.assertEqual(bad, 0)
        self.assertEqual(len(lines), 600)


class PageStateSyncTests(unittest.TestCase):
    """頁面狀態以心跳為準：重新整理、漏掉一次事件都會自己恢復；開賽等待的計時也要在回到前景時重算。"""

    def setUp(self):
        self.h = Harness(script=json.loads(EXAMPLE.read_text(encoding='utf-8')))
        self.h.show.start()
        self.h.alive = False
        in_match(self.h, started=False)

    def test_heartbeat_hidden_starts_background_once(self):
        self.h.show.heartbeat(hidden=True)
        self.h.show.heartbeat(hidden=True)
        self.assertTrue(self.h.show.page['hidden'])
        self.assertEqual(len(self.h.notices), 1, '同一段背景只提醒一次')

    def test_heartbeat_visible_recovers_missed_visible_event(self):
        self.h.show.game_event('hidden')
        self.h.step(10)
        self.h.show.heartbeat(hidden=False)   # 漏掉 visible 事件：心跳帶的是前景，要自己恢復
        self.assertFalse(self.h.show.page['hidden'])
        self.assertEqual(len([x for x in self.h.show.events_log if x.get('kind') == 'page_visible']), 1)

    def test_fresh_page_reports_foreground_clears_stale_background(self):
        # 舊頁面關閉時送出 hidden，新頁面在前景：不可以一直以為在背景
        self.h.show.game_event('hidden')
        self.h.show.heartbeat(hidden=False)
        self.h.alive = True
        self.h.step(8)
        self.assertEqual(self.h.show.stall_n, 0, '前景、遊戲有在送 alive 時不能判卡住')
        self.assertFalse(self.h.show.page['hidden'])

    def test_visible_restarts_start_wait_too(self):
        # 背景久了回來，還在等 game_start：等開賽的計時也要從回到前景重算，不能立刻判卡住
        self.h.show.game_event('hidden')
        self.h.step(60)
        self.h.show.game_event('visible')
        self.h.step(E.START_WAIT_S - 2)
        self.assertEqual(self.h.show.stall_n, 0)

    def test_state_exposes_page_background(self):
        self.h.show.game_event('hidden')
        st = self.h.show.state()
        self.assertTrue(st['page']['hidden'])
        self.assertEqual(st['page']['n'], 1)


if __name__ == '__main__':
    unittest.main()
