"""磁碟或外部程式再慢，節目都不能停：紀錄由背景執行緒寫（show/logfile.py）、喚醒與提醒指令在鎖外啟動、
程式自己停住的時間不算成對方沒有動靜；關伺服器時紀錄要寫完。"""
import contextlib
import http.client
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
sys.path.insert(0, str(HERE))
import childproc  # noqa: E402
import server as SRV  # noqa: E402
from fakepage import FakePage, Stage, script  # noqa: E402
from show import engine as E  # noqa: E402
from show.logfile import LogWriter  # noqa: E402
from slowfiles import SlowLog  # noqa: E402

SLOW_S = 8.0


def wait_for(ok, sec=10.0):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        if ok():
            return True
        time.sleep(0.01)
    return bool(ok())


def kinds(lines):
    return [json.loads(x)['kind'] for x in lines]


def quick_script():
    """約 1 秒就開賽的合成腳本；台詞都很短。"""
    d = script()
    for c in d['cues']:
        if c.get('duration'):
            c['duration'] = 0.2
        if c['id'] in ('A2', 'M0'):
            c['time'] = {'A2': 0.4, 'M0': 0.9}[c['id']]
    return d


class LogWriterTests(unittest.TestCase):
    def writer(self, f, **kw):
        w = LogWriter(f, **{'retry_s': 0.02, **kw}); self.addCleanup(w.close, 1); return w

    def test_file_stays_open_and_each_batch_is_readable_at_once(self):
        d = Path(tempfile.mkdtemp()); p = d / 'show.jsonl'; p.write_bytes(b'{"kind": "old"}\n')
        w = self.writer(p)
        for i in range(3):                               # 邊寫邊讀：不用關檔就讀得到；接在原有內容後面
            w.put(json.dumps({'kind': f'k{i}'}))
            self.assertTrue(wait_for(lambda: len(p.read_text(encoding='utf-8').splitlines()) == i + 2))
        self.assertEqual(kinds(p.read_text(encoding='utf-8').splitlines()), ['old', 'k0', 'k1', 'k2'])
        self.assertEqual(w.close(5), 0); p.unlink(); d.rmdir()
        f = SlowLog(); w = self.writer(f)
        for i in range(5):
            w.put(str(i)); self.assertTrue(wait_for(lambda: len(f.lines()) == i + 1))
        self.assertEqual((f.opens, f.closed), (1, 0), '檔案保持開著')
        self.assertEqual(w.close(5), 0); self.assertEqual((f.opens, f.closed), (1, 1))

    def test_partial_writes_and_failures_never_repeat_or_break_a_line(self):
        f = SlowLog(); f.chunk, f.break_every = 7, 9; w = self.writer(f, retry_s=0.001)
        for i in range(40):
            w.put(json.dumps({'kind': f'甲{i}'}, ensure_ascii=False))
            if i % 10 == 5:
                f.fail = {'write'}; time.sleep(0.03); f.fail = set()
        self.assertEqual(w.close(10), 0); self.assertGreater(f.opens, 5, '測試前提：重試過很多次')
        self.assertEqual(kinds(f.lines()), [f'甲{i}' for i in range(40)])

    def test_open_failure_is_retried_and_shown(self):
        f = SlowLog(); f.fail = {'open'}; w = self.writer(f); w.put('a')
        self.assertTrue(wait_for(lambda: w.status()['error']))
        s = w.status(); self.assertEqual((s['ok'], s['error'], s['queued']), (False, 'OSError', 1))
        w.put('b'); f.fail = set()
        self.assertTrue(wait_for(lambda: f.lines() == ['a', 'b']))
        self.assertTrue(wait_for(lambda: w.status()['ok'])); self.assertIsNone(w.status()['error'])

    def test_close_waits_no_longer_than_the_limit(self):
        f = SlowLog({'write': 2.0}); f.arm(); w = self.writer(f); w.put('a'); w.put('b'); t = time.monotonic()
        self.assertGreater(w.close(0.3), 0); self.assertLess(time.monotonic() - t, 1.0)

    def test_close_counts_everything_the_file_is_missing(self):
        """佇列滿過：關的時候要連丟掉的一起算。沒寫完、寫完了、恢復過再寫完，三種都要對。"""
        f = SlowLog({'write': 3.0}); f.arm(); w = self.writer(f, limit=5)
        self.assertEqual([w.put(str(i)) for i in range(12)].count(False), 7)
        self.assertEqual(w.close(0.2), 12, '5 筆還在排隊、7 筆丟掉')
        f = SlowLog({'write': 0.3}); f.arm(); w = self.writer(f, limit=5)
        for i in range(12): w.put(str(i))
        self.assertEqual((w.close(5), len(f.lines())), (7, 5), '排隊的都寫完了，丟掉的還是少')
        s = E.Show(script(), wake=lambda e: True); f = SlowLog({'write': 0.3}); f.arm(); s.log_path = f; s._log_file.limit = 20
        for i in range(50): s._log('x', i=i)
        self.assertEqual(s.close_log(5), len(s.events_log) - len(f.lines())); self.assertEqual(json.loads(f.lines()[-1])['n'], 30)

    def test_writing_after_close_opens_the_file_again(self):
        f = SlowLog(); w = self.writer(f); w.put('a'); w.close(5); w.put('b'); self.assertEqual(w.close(5), 0)
        self.assertEqual((f.lines(), f.opens), (['a', 'b'], 2))

    def test_half_line_left_by_the_last_run_does_not_break_the_next_record(self):
        d = Path(tempfile.mkdtemp()); p = d / 'show.jsonl'; p.write_bytes(b'{"kind": "old"}\n{"kind": "ha')
        w = self.writer(p); w.put('{"kind": "a"}'); w.put('{"kind": "b"}'); self.assertEqual(w.close(5), 0)
        rows = p.read_text(encoding='utf-8').splitlines(); p.unlink(); d.rmdir()
        self.assertEqual(rows, ['{"kind": "old"}', '{"kind": "ha', '{"kind": "a"}', '{"kind": "b"}'], '只壞上次那一行')
        f = SlowLog(); f.data, f.break_every, f.chunk = b'half', 2, 3; w = self.writer(f, retry_s=0.001)      # 補換行之後才失敗：不會再補一次
        w.put('one'); w.put('two'); self.assertEqual(w.close(5), 0); self.assertEqual(f.lines(), ['half', 'one', 'two'])

    def test_slow_write_is_shown_as_behind(self):
        f = SlowLog({'write': 0.6}); f.arm(); w = self.writer(f)
        with mock.patch('show.logfile.BEHIND_S', 0.2):
            w.put('a'); self.assertTrue(wait_for(lambda: not w.status()['ok'], 0.5))
            self.assertTrue(wait_for(lambda: w.status()['ok'], 3))


class LogOrderTests(unittest.TestCase):
    def show(self, f, **kw):
        s = E.Show(script(), wake=lambda e: True, notify=lambda e: True, **kw); s.log_path = f
        self.addCleanup(s.close_log, 1)
        return s

    def test_many_threads_same_order_in_file_and_memory(self):
        f = SlowLog(); f.chunk = 5000; s = self.show(f)

        def many(tag):
            for i in range(300):
                s._log('stress', tag=tag, i=i, pad='字' * 200)
        ts = [threading.Thread(target=many, args=(k,)) for k in range(8)]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(s.close_log(30), 0)
        self.assertEqual([json.loads(x) for x in f.lines()], s.events_log); self.assertEqual(len(f.lines()), 2400)
        self.assertEqual([x['t'] for x in s.events_log], sorted(x['t'] for x in s.events_log), '時刻的先後和順序一致')

    def test_no_lock_is_held_while_touching_the_file(self):
        f = SlowLog(); s = self.show(f); bad = []

        def check(what, orig=f._do):
            for name in ('lock', '_log_lock'):
                lk = getattr(s, name)
                if lk.acquire(blocking=False):
                    lk.release()
                else:
                    bad.append((what, name))
            orig(what)
        f._do = check
        for i in range(5):
            s._log('x', i=i); self.assertTrue(wait_for(lambda: len(f.lines()) == i + 1))
        self.assertEqual((s.close_log(5), bad), (0, []))

    def test_full_queue_drops_new_records_and_says_how_many(self):
        f = SlowLog({'write': 0.5}); f.arm(); s = self.show(f); s._log_file.limit = 20
        s._log('first'); self.assertTrue(wait_for(lambda: f.hits))
        for i in range(100):
            s._log('x', i=i)
        st = s.state()['log']; self.assertEqual((st['ok'], st['dropped']), (False, 81))
        self.assertTrue(wait_for(lambda: f.lines() and kinds(f.lines())[-1] == 'log_dropped'), '之後沒有新紀錄也要補上')
        self.assertTrue(wait_for(lambda: s.state()['log']['ok'])); s._log('later'); s.close_log(5)
        self.assertEqual(kinds(f.lines()), ['first'] + ['x'] * 19 + ['log_dropped', 'later'])
        self.assertEqual(json.loads(f.lines()[20])['n'], 81)
        self.assertEqual(len(s.events_log), 103, '記憶體裡的紀錄不丟')


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


class LiveShow:
    """真的時鐘：伺服器、計時、播出頁、值班 watch 都在跑，紀錄檔用 SlowLog。每 0.05 秒讀一次 /api/state 量最久等多久。"""

    def __init__(self, slow, **kw):
        self.tmp = Path(tempfile.mkdtemp(prefix='offline-show-slow-')); self.port = free_port()
        (self.tmp / 's.json').write_text(json.dumps(quick_script(), ensure_ascii=False), encoding='utf-8')
        self.srv, self.httpd = SRV.build(self.port, str(self.tmp / 's.json'), None, sim=True, fake_model=True)
        self.show, self.log = self.srv.show, SlowLog(slow)
        self.show.log_path = self.log
        self.show.wake_fn = self.show.notify_fn = kw.get('wake') or (lambda e: True)
        self.page = FakePage(self.show, time.monotonic); self.page.open()
        self.stop, self.worst, self.ticks = threading.Event(), 0.0, []
        self.err = []
        tick = self.show.tick
        self.show.tick = lambda: (tick(), self.ticks.append(time.monotonic()))
        self.watch = childproc.spawn([sys.executable, str(HERE / 'control.py'), 'watch', '--timeout', '120'], cwd=str(HERE),
                                     env=dict(os.environ, OFFLINE_SHOW_PORT=str(self.port)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        for f in (self.httpd.serve_forever, self.srv.tick_loop, self._pages, self._reads):
            threading.Thread(target=f, daemon=True).start()

    def _pages(self):
        p = time.monotonic()
        while not self.stop.is_set():
            time.sleep(0.05); n = time.monotonic(); self.page.step(min(n - p, 0.2)); p = n

    def _reads(self):
        while not self.stop.is_set():
            t = time.monotonic()
            try:
                c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30); c.request('GET', '/api/state'); c.getresponse().read(); c.close()
            except OSError as e:
                self.err.append(repr(e))
            self.worst = max(self.worst, time.monotonic() - t); time.sleep(0.05)

    def close(self):
        self.stop.set(); self.srv.stop_flag.set(); childproc.stop(self.watch, self.tmp)
        self.httpd.shutdown(); self.httpd.server_close(); return self.srv.close()

    def gap(self):
        return max(b - a for a, b in zip(self.ticks, self.ticks[1:]))


class SlowDiskShowTests(unittest.TestCase):
    def test_show_goes_on_while_open_write_or_flush_takes_eight_seconds(self):
        """三種慢法同時各跑一場：開檔（第一次開檔就慢）、比賽中寫入、比賽中 flush。"""
        shows = {k: LiveShow({k: SLOW_S}) for k in ('open', 'write', 'flush')}
        try:
            for k, s in shows.items():
                self.assertTrue(wait_for(lambda: s.show.watch, 30), 'watch 沒有登記')
                if k == 'open':                              # 換一個還沒開過的檔：之後第一筆就會開檔
                    s.show.close_log(5); s.log.arm()
                s.show.start()
            self.assertTrue(wait_for(lambda: all(s.show.stage == 'playing' for s in shows.values()), 15))
            time.sleep(1)
            for s in shows.values():
                s.log.arm(); s.show._log('arm')
            self.assertTrue(wait_for(lambda: all(s.log.hits for s in shows.values()), 3))
            time.sleep(4); behind = {k: s.show.state()['log'] for k, s in shows.items() if k != 'open'}      # 開檔那一場這時可能已經寫完
            time.sleep(SLOW_S - 1)
            for k, s in shows.items():
                with self.subTest(slow=k):
                    self.assertEqual([w for w, _ in s.log.hits], [k])
                    self.assertLess(s.worst, 0.5, 'state 要馬上回應'); self.assertLess(s.gap(), 0.8, '計時照跑'); self.assertEqual(s.err, [])
                    log = [x['kind'] for x in s.show.events_log]
                    self.assertFalse({'game_stall', 'reload_game', 'pause'} & set(log), log)
                    self.assertEqual((s.page.starts, s.show.match_n, s.show.stage), (1, 1, 'playing'))
                    self.assertIsNone(s.watch.poll(), 'watch 不可以結束')
            for k, b in behind.items():
                self.assertFalse(b['ok'], k); self.assertGreater(b['behind_s'], 2, k); self.assertTrue(shows[k].show.state()['log']['ok'], k)
        finally:
            left = {k: s.close() for k, s in shows.items()}
        for k, s in shows.items():
            self.assertEqual(left[k], 0)
            self.assertEqual([json.loads(x) for x in s.log.lines()], s.show.events_log, k)

    def test_show_reaches_the_end_when_the_log_can_never_be_written(self):
        for what in ('open', 'write'):
            with self.subTest(fail=what):
                s = Stage(E); f = SlowLog(); f.fail = {what}; s.show.log_path = f; s.show._log_file.retry_s = 0.02
                s.start(5); self.assertTrue(wait_for(lambda: s.show.state()['log']['error']))
                self.assertEqual((s.show.state()['log']['ok'], s.show.state()['log']['error']), (False, 'OSError'))
                s.until(lambda: s.show.phase == 'ending')
                self.assertEqual((s.page.starts, s.logs('halt_safe'), s.logs('tick_error'), s.wakes), (1, [], [], []))
                f.fail = set(); self.assertEqual(s.show.close_log(10), 0)      # 恢復後補齊，一筆不少
                self.assertEqual([json.loads(x) for x in f.lines()], s.show.events_log)


class ExternalCommandTests(unittest.TestCase):
    """喚醒、提醒指令啟動很慢（防毒掃描、磁碟忙）時，不可以佔住節目的鎖。"""

    def test_slow_wake_command_does_not_hold_the_show(self):
        calls = []

        class SlowPopen:
            def __init__(self, argv, **kw):
                calls.append((kw['env']['OFFLINE_SHOW_EVENT_ID'], threading.current_thread())); time.sleep(1.5)
        with mock.patch.dict(os.environ, {'OFFLINE_SHOW_WAKE_CMD': '["wake"]', 'OFFLINE_SHOW_NOTIFY_CMD': '["note"]'}), \
                mock.patch.object(E.subprocess, 'Popen', SlowPopen):
            s = Stage(E); s.show.wake_fn, s.show.notify_fn = E.default_wake, E.default_notify; s.start(5)
            t = time.monotonic(); s.page.set_hidden(True); a = time.monotonic() - t
            s.page.set_hidden(False); s.page.swap(load_s=None)
            t = time.monotonic(); s.step(31); b = time.monotonic() - t
            self.assertEqual(s.show.phase, 'waiting_director')
            self.assertLess(a, 0.5); self.assertLess(b, 1.0)
            self.assertEqual(s.logs('wake') + s.logs('notify'), [], '還沒有結果就不寫成已送出')
            self.assertEqual(len(s.logs('launch_slow')), 2)
            s.step(10)
            self.assertTrue(wait_for(lambda: s.logs('wake') and s.logs('notify'), 5))
            s.step(10)
        self.assertEqual(sorted(e for e, _ in calls), ['background-1', 'page-1'], '每次只叫一次')
        self.assertEqual([(x['event_id'], x['sent'], x['method'], x['note']) for x in s.logs('wake')], [('page-1', True, 'external', '')])
        self.assertEqual([(x['event_id'], x['sent']) for x in s.logs('notify')], [('background-1', True)])

    def test_slow_reminder_does_not_hold_the_page_lock(self):
        srv, httpd = SRV.build(free_port(), str(HERE / 'examples' / 'synthetic-script.json'), None, sim=True, fake_model=True)
        httpd.server_close(); srv.show.notify_fn = lambda e: time.sleep(1.5) or True
        SRV.page_claim(srv, {'pid': 'A'}); t = time.monotonic()
        with srv.page_lock:
            SRV.page_request(srv, '/api/heartbeat', {'pid': 'A', 'hidden': True})
        self.assertLess(time.monotonic() - t, 0.5)

    def test_quick_result_is_logged_before_anything_else(self):
        s = Stage(E).start(1); s.page.swap(load_s=None); s.step(31)
        log = [x['kind'] for x in s.show.events_log]; i = log.index('wake')
        self.assertEqual((s.wakes, log.count('wake'), log.count('launch_slow')), (['page-1'], 1, 0))
        self.assertEqual(s.show.events_log[i]['sent'], True)

    def test_not_configured_or_failing_command_follows_the_fallback(self):
        def boom(e):
            raise RuntimeError('壞了')
        with mock.patch.dict(os.environ, {'OFFLINE_SHOW_WAKE_CMD': ''}):
            for fn, errs in ((E.default_wake, 0), (boom, 1)):
                s = Stage(E); s.show.wake_fn = fn; s.start(1); s.page.swap(load_s=None); s.step(31)
                self.assertEqual([(x['sent'], x['note']) for x in s.logs('wake')], [(False, '未設定喚醒指令，照備援流程走')])
                self.assertEqual((len(s.logs('launch_error')), s.logs('tick_error'), s.show.phase), (errs, [], 'waiting_director'))
                s.page.swap(load_s=1); s.step(119); self.assertEqual((s.show.phase, s.logs('giveup')), ('waiting_director', []))
                s.step(2); self.assertEqual((s.show.phase, len(s.logs('giveup'))), ('running', 1))


class PauseTests(unittest.TestCase):
    """程式自己停住（整個程式不動，或計時執行緒排不到）：頁面與值班的回報卡在外面，不能算成對方沒有動靜。"""

    def playing(self, at=16.0):
        s = Stage(E).start(at); self.assertEqual(s.show.stage, 'playing'); return s

    def test_silence_is_not_counted_and_tick_may_come_first(self):
        for sec in (3, 8, 21):
            for first in (True, False):
                with self.subTest(sec=sec, tick_first=first):
                    s = self.playing(12); s.tick_first = lambda: first; s.stop_world(sec); s.step(3)
                    self.assertEqual((s.show.stage, s.show.stall_n, s.page.starts), ('playing', 0, 1))
                    self.assertEqual([x['gap_s'] for x in s.logs('pause')], [round(sec + 0.1, 1)])
                    s.until(lambda: s.show.phase == 'ending'); self.assertEqual(s.page.starts, 1)

    def test_real_freeze_is_still_found_after_a_pause(self):
        s = self.playing(); s.page.frozen = True; s.stop_world(8); t = s.clock.t
        s.until(lambda: s.show.stall_n == 1, 10); self.assertLessEqual(s.clock.t - t, 5.2)

    def test_small_pauses_count_in_full(self):
        s = self.playing(); s.page.frozen = True; t = s.clock.t
        while s.show.stall_n == 0 and s.clock.t - t < 30:
            s.stop_world(0.8); s.step(0.1)
        self.assertLessEqual(s.clock.t - t, 7)

    def test_endless_pauses_cannot_hide_a_freeze(self):
        s = self.playing(); s.page.frozen = True; n = 0
        while s.show.stall_n == 0 and n < 50:
            s.stop_world(8); s.step(0.1); n += 1
        self.assertLessEqual(n, 6, '每次停頓仍算 1 秒，最多 6 次就偵測到')

    def test_endless_pauses_do_not_blame_a_healthy_game(self):
        s = self.playing(12)
        for _ in range(3):
            s.stop_world(8); s.step(0.1)
        self.assertEqual((s.show.stall_n, s.page.starts), (0, 1))

    def test_waiting_for_the_start(self):
        s = Stage(E).start(); s.until(lambda: s.page.start_at is not None); s.page.start_at += 21     # 頁面在停住的期間才開賽，回報卡在外面
        s.stop_world(23); s.step(3); self.assertEqual((s.show.stall_n, s.show.stage), (0, 'playing'))
        s = Stage(E).start(); s.until(lambda: s.page.start_at is not None); s.page.start_at = None
        s.stop_world(30); self.assertEqual(s.show.stall_n, 0); t = s.clock.t
        s.until(lambda: s.show.stall_n == 1, 30); self.assertLessEqual(s.clock.t - t, 20)

    def test_reload_receipt_waiting_outside_is_not_a_failure(self):
        s = self.playing(); s.page.reload_s = 6; s.page.frozen = True
        s.until(lambda: s.page.reload); s.page.frozen = False; s.stop_world(18); s.step(3)
        self.assertEqual((s.logs('timeout'), s.wakes), ([], [])); self.assertEqual(s.logs('reload')[-1]['result'], 'done')
        s = self.playing(); s.page.reload_ack = False; s.page.frozen = True; s.until(lambda: s.page.reload)
        s.stop_world(18); t = s.clock.t; s.until(lambda: s.wakes, 20); self.assertLessEqual(s.clock.t - t, 14)

    def test_director_command_receipt(self):
        s = self.playing(); s.cmd('take', ttl=120); s.page.reload_s = 6; r = s.cmd('reload_game'); s.step(1); s.stop_world(35); s.step(1)
        self.assertEqual(s.show.commands[r['cmd_id']]['status'], 'done'); self.assertEqual([x for x in s.logs('cmd') if x['status'] == 'failed'], [])

    def test_countdown_waiting_outside_is_still_said(self):
        s = self.playing(33); s.stop_world(35); s.step(0.5)
        self.assertEqual([x for x in s.logs('cue_skipped') if x['reason'] == '等不到遊戲事件'], [])
        self.assertEqual(len(s.logs('game_trigger')), 1)

    def test_new_page_loading_limit(self):
        s = self.playing(); s.page.swap(load_s=20); s.stop_world(40); s.step(1)
        self.assertEqual((s.wakes, s.show.state()['page']['loaded']), ([], True))
        s = self.playing(); s.page.swap(load_s=None); s.stop_world(40); s.step(1); self.assertEqual(s.wakes, [])
        s.step(30); self.assertEqual(s.wakes, ['page-1'])

    def test_background_limit(self):
        s = self.playing(); s.page.set_hidden(True); s.step(110); s.stop_world(15); self.assertEqual(s.wakes, []); s.step(1)
        self.assertEqual(s.wakes, []); s.step(9); self.assertEqual(s.wakes, ['hidden-1'])

    def test_watch_heartbeat_and_takeover(self):
        s = self.playing(); w = s.show.watch_report; s.page.swap(load_s=None)
        for _ in range(29): w('standby'); s.step(1)
        w('standby'); s.stop_world(8); s.step(0.1); w('standby')
        s.until(lambda: s.show.phase == 'waiting_director', 30) if s.show.phase != 'waiting_director' else None
        self.assertEqual([x['method'] for x in s.logs('wake')], ['watch'], '值班的心跳卡在外面，不可以當成沒人值班')
        w('notified', 'page-1'); s.step(5); s.stop_world(16); s.step(0.1)
        self.assertEqual(s.wakes, [], '停住的時間不算導播沒接手')
        s.step(20); self.assertEqual(s.wakes, ['page-1'], '真的沒人接手還是要叫')

    def shaky(self, s, ok, sec=8, limit=400):
        """伺服器反覆停住 sec 秒、只醒 0.5 秒，直到 ok()；回傳實際過了幾秒。"""
        t = s.clock.t
        while not ok() and s.clock.t - t < limit:
            s.stop_world(sec); s.step(0.5)
        return s.clock.t - t

    def test_endless_pauses_cannot_put_off_the_director_forever(self):
        """補償有上限（60 秒，加上用完前的最後一次停頓）：背景 120 秒該叫導播，最晚約 120＋60＋24＋一次停頓。"""
        for sec in (4, 8, 25):
            with self.subTest(sec=sec):
                s = self.playing(); s.page.set_hidden(True); s.step(0.2)
                self.assertLessEqual(self.shaky(s, lambda: s.wakes, sec), 120 + E.PAUSE_CREDIT_S * 1.4 + 2 * sec)
                self.assertEqual(s.wakes, ['hidden-1'])

    def test_nobody_takes_over_during_pauses_still_wakes_the_director_before_the_end(self):
        for sec in (4, 8, 25, 130):                           # 130：整段等待都停住，一醒來就到期限
            with self.subTest(sec=sec):
                s = self.playing(); w = s.show.watch_report; w('standby'); s.show._enter_wait(s.clock.t, 'page'); w('notified', 'page-1'); t0 = s.clock.t
                self.assertEqual([x['method'] for x in s.logs('wake')], ['watch'], '測試前提：值班已通知')
                self.shaky(s, lambda: s.logs('giveup'), sec); self.assertEqual(s.wakes, ['page-1'])
                at = {k: [x['t'] for x in s.logs(k)][-1] for k in ('wake', 'giveup')}
                self.assertLessEqual(at['wake'], at['giveup'])
                if sec < 30: self.assertLessEqual(at['wake'] - t0, 60 + sec + 1, '實際時間過半就要叫，導播才有時間接手')

    def test_pause_credit_comes_back_while_running_normally(self):
        s = self.playing(12); s.show.pause_credit = 0.0; s.stop_world(3); s.step(0.2)
        self.assertEqual((s.show.paused_s, s.logs('pause')[-1]['note'][:4]), (0.0, '停頓太多'))
        s.step(8); s.stop_world(8); s.step(0.5); self.assertEqual((s.show.stall_n, round(s.show.paused_s)), (0, 7), '還有額度的那一次整段都補')
        self.assertLess(s.show.pause_credit, -4, '超出的先欠著')

    def test_lease_and_total_limits_use_real_time(self):
        s = self.playing(); s.cmd('take', ttl=10); s.stop_world(12); s.step(0.1)
        self.assertEqual((s.show.controller, s.wakes), ('program', ['lease-1']))
        d = s.show._wake_deadline; s.stop_world(119); s.step(1.5); self.assertGreaterEqual(s.clock.t, d); self.assertEqual(len(s.logs('giveup')), 1)

    def test_failing_ticks_are_not_a_pause(self):
        s = self.playing(); real = s.show._tick_inner; s.show._tick_inner = mock.Mock(side_effect=RuntimeError); s.step(3)
        s.show._tick_inner = real; s.step(1); self.assertEqual((s.logs('pause'), s.show.paused_s), ([], 0.0))

    def test_page_heartbeat_waiting_outside_does_not_lose_the_page(self):
        srv, httpd = SRV.build(free_port(), str(HERE / 'examples' / 'synthetic-script.json'), None, sim=True, fake_model=True)
        httpd.server_close(); t = [1000.0]; srv.show.clock = lambda: t[0]
        beat = lambda: SRV.page_request(srv, '/api/heartbeat', {'pid': 'A', 'hidden': False, 'loaded': True})
        SRV.page_claim(srv, {'pid': 'A'}); beat(); srv.show.tick()
        SRV.page_claim(srv, {'pid': 'B'})
        t[0] += 12                                            # 停 12 秒：新頁的登記比舊頁的心跳先處理到
        self.assertFalse(SRV.page_claim(srv, {'pid': 'B'})['owner']); beat(); srv.show.tick()
        for _ in range(45):                                   # 真的沒有心跳：照樣 5 秒後可以接手
            t[0] += 0.1; srv.show.tick()
        self.assertFalse(SRV.page_claim(srv, {'pid': 'B'})['owner']); t[0] += 0.7; srv.show.tick()
        self.assertTrue(SRV.page_claim(srv, {'pid': 'B'})['owner'])


class ShutdownTests(unittest.TestCase):
    """關伺服器時佇列要寫完。紀錄檔每次寫入慢 1 秒，關的時候一定還有沒寫的。"""

    def run_server(self, stop, slow='1', **kw):
        tmp, port = Path(tempfile.mkdtemp(prefix='offline-show-stop-')), free_port(); log = tmp / 'show.jsonl'
        p = childproc.spawn([sys.executable, '-X', 'utf8', str(HERE / 'tests' / 'slow_server.py'), slow, '--port', str(port), '--script',
                             str(HERE / 'examples' / 'synthetic-script.json'), '--log', str(log), '--sim', '--fake-model', '--stop-on-stdin-close'],
                            cwd=str(HERE), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **kw)
        self.addCleanup(childproc.stop, p, tmp)

        def http_(method, path, body=None):
            c = http.client.HTTPConnection('127.0.0.1', port, timeout=8)
            c.request(method, path, json.dumps(body) if body is not None else None, {'X-Show-Control': '1', 'Content-Type': 'application/json'})
            r = json.loads(c.getresponse().read()); c.close(); return r

        def up():
            try: return bool(http_('GET', '/api/state'))
            except OSError: return False
        self.assertTrue(wait_for(up, 30))
        http_('POST', '/api/page', {'pid': 'A'}); http_('POST', '/api/start', {'pid': 'A'}); time.sleep(0.5)
        http_('POST', '/api/control', {'cmd': 'stop', 'cmd_id': 'c1'})          # 緊急停止的紀錄也要留下
        seen = http_('GET', '/api/log'); t = time.monotonic(); stop(p); p.wait(20)
        got = [json.loads(x) for x in log.read_text(encoding='utf-8').splitlines()]
        return p, seen, got, time.monotonic() - t

    def test_closing_stdin_finishes_the_log(self):
        p, seen, got, sec = self.run_server(lambda p: p.stdin.close())
        self.assertEqual(p.returncode, 0, p.stderr.read()); self.assertEqual(got[:len(seen)], seen)
        self.assertIn('stop', [x['kind'] for x in got]); self.assertGreater(sec, 0.5, '測試前提：關的時候還沒寫完')

    @unittest.skipUnless(sys.platform == 'win32', 'Ctrl+Break 只有 Windows 有')
    def test_ctrl_break_finishes_the_log(self):
        p, seen, got, _ = self.run_server(lambda p: os.kill(p.pid, signal.CTRL_BREAK_EVENT), creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        self.assertEqual(p.returncode, 0, p.stderr.read()); self.assertEqual(got[:len(seen)], seen)

    @unittest.skipUnless(sys.platform == 'win32', '關主控台視窗只有 Windows 有')
    def test_closing_the_console_window_leaves_a_note_when_records_are_lost(self):
        import ctypes
        d = Path(tempfile.mkdtemp()); p = d / 'show.jsonl'; note = d / 'show.jsonl.lost.txt'; done = threading.Event()
        httpd = mock.Mock(); srv = mock.Mock(); srv.show.log_path = p; srv.show.log_missing.return_value = 37
        h = SRV._finish_on_console_close(httpd, done, srv); self.addCleanup(ctypes.windll.kernel32.SetConsoleCtrlHandler, h, 0)
        with mock.patch.object(SRV, 'CONSOLE_CLOSE_S', 0.2), contextlib.redirect_stderr(io.StringIO()) as err:
            t = time.monotonic(); self.assertEqual(h(2), 1); self.assertLess(time.monotonic() - t, 1.5)
            self.assertIn('最多少了最後 37 筆', note.read_text(encoding='utf-8')); self.assertIn('37 筆', err.getvalue()); note.unlink()
            done.set(); self.assertEqual(h(2), 1); self.assertFalse(note.exists(), '來得及寫完就不留'); self.assertEqual(h(0), 0, 'Ctrl+C 不歸這裡管')
        self.assertLessEqual(SRV.CONSOLE_CLOSE_S + 0.6, 4.7, '系統約 5 秒後就直接結束程式'); d.rmdir()

    def test_next_start_says_when_the_last_run_did_not_finish(self):
        d = Path(tempfile.mkdtemp()); p = d / 'show.jsonl'; p.write_bytes(b'{"kind": "start"}\n{"kind": "ha'); out = []
        for _ in range(2):
            r = childproc.spawn([sys.executable, '-X', 'utf8', str(HERE / 'server.py'), '--port', str(free_port()), '--script',
                                 str(HERE / 'examples' / 'synthetic-script.json'), '--log', str(p), '--fake-model', '--stop-on-stdin-close'],
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            out.append(r.communicate(timeout=30)[1].decode('utf-8')); self.assertEqual(r.returncode, 0, out[-1])
        rows = p.read_text(encoding='utf-8').splitlines(); shutil.rmtree(d)
        self.assertIn('上一次沒有正常收尾', out[0]); self.assertEqual(out[1], '', '這次有正常收尾，下一次就不提醒')
        self.assertEqual(kinds(rows[2:]), ['log_unfinished', 'log_end', 'log_end'])

    def test_rehearse_and_tests_ask_the_server_to_finish(self):
        """Windows 的 terminate() 是直接砍掉：彩排工具要先關標準輸入，等伺服器自己結束。"""
        s = (HERE / 'tools' / 'rehearse.py').read_text(encoding='utf-8')
        self.assertIn("'--stop-on-stdin-close'", s); self.assertNotIn('srv.terminate()', s)
        self.assertLess(s.index('srv.stdin.close()'), s.index('srv.wait(timeout=SERVER_STOP_S)'))
        self.assertGreater(int(s.split('SERVER_STOP_S = ')[1].split()[0]), SRV.LOG_CLOSE_S)

    def test_restart_appends_to_the_same_file(self):
        d = Path(tempfile.mkdtemp()); p = d / 'show.jsonl'
        for _ in range(2):
            s = E.Show(script(), log_path=str(p)); s.start(); self.assertEqual(s.close_log(5), 0)
        self.assertEqual(kinds(p.read_text(encoding='utf-8').splitlines()), ['start', 'start']); p.unlink(); d.rmdir()


if __name__ == '__main__':
    unittest.main()
