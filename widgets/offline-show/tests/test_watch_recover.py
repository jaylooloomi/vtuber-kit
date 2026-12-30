"""值班：control.py watch（只觀察）與 recover（接手→重開→goto→release）。

- WatchExitUnit：用假的伺服器回應，逐一驗證 watch 的結束碼與輸出（不啟動伺服器，很快）。
- WatchRecoverE2E：真的伺服器子行程 + 真的 control.py 子行程。不呼叫真模型。
  流程：開演 → 遊戲沉默、重開沒有回執 → watch 結束（通知）→ recover（測試扮演播出頁回執 reload）→ 結束。
  驗證：watch 期間沒有自動 take；值班通知後 recover 接手，沒有外部喚醒。
"""
import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
import urllib.request
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
sys.path.insert(0, str(HERE))
import childproc  # noqa: E402
import control as CTL  # noqa: E402

SERVER = HERE / 'server.py'
CONTROL = HERE / 'control.py'
EXAMPLE = HERE / 'examples' / 'synthetic-script.json'


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


class WatchExitUnit(unittest.TestCase):
    """結束碼與輸出。try_req 與 time.sleep 都換成假的。"""

    def run_watch(self, responses, timeout=60, connect_s=0):
        """responses：依序回給 try_req 的回應（GET /api/state 之外的呼叫用 default）。"""
        calls = []
        state_iter = iter(responses)
        last = {'st': None}

        def fake(method, path, body=None, timeout=5):
            calls.append((method, path, body))
            if path == '/api/state':
                try:
                    last['st'] = next(state_iter)
                except StopIteration:
                    pass
                return last['st']
            if path == '/api/log':
                return [{'kind': 'question', 'event_id': 'q1', 'text': 'SECRET-VIEWER-TEXT', 'status': 'ack'},
                        {'kind': 'wake', 'event_id': 'stall-1', 'method': 'watch', 'sent': True}]
            return {'ok': True}

        buf = io.StringIO()
        with mock.patch.object(CTL, 'try_req', side_effect=fake), \
                mock.patch.object(CTL, 'WATCH_CONNECT_S', connect_s), \
                mock.patch.object(CTL.time, 'sleep', lambda s: None), \
                contextlib.redirect_stdout(buf):
            code = CTL.cmd_watch(timeout)
        return code, buf.getvalue(), calls

    def test_waiting_director_exits_zero_with_summary_and_no_take(self):
        st = {'phase': 'waiting_director', 'director_event': 'stall-1', 'scene': 'fallback', 'cue_id': 'C1',
              'last_safe': 'C1', 'fault': {'game_freeze': False}}
        code, out, calls = self.run_watch([st])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data['result'], 'waiting_director')
        self.assertEqual(data['event_id'], 'stall-1')
        self.assertNotIn('SECRET-VIEWER-TEXT', out)          # 不印觀眾留言原文
        self.assertFalse(any(c[0] == 'POST' and c[1] == '/api/control' for c in calls))   # 沒有自動 take
        notified = [c for c in calls if c[1] == '/api/watch' and c[2] and c[2].get('state') == 'notified']
        self.assertEqual(len(notified), 1)
        self.assertEqual(notified[0][2]['event'], 'stall-1')

    def test_ending_exits_two(self):
        code, out, _ = self.run_watch([{'phase': 'ending'}])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)['result'], 'ended')

    def test_emergency_stop_exits_three(self):
        code, out, _ = self.run_watch([{'phase': 'stopped'}])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(out)['result'], 'stopped')

    def test_timeout_exits_four(self):
        code, out, _ = self.run_watch([{'phase': 'running'}], timeout=0)
        self.assertEqual(code, 4)
        self.assertEqual(json.loads(out)['result'], 'timeout')

    def test_unreachable_exits_five_after_wait(self):
        code, out, _ = self.run_watch([], connect_s=0)   # try_req 一律回 None
        self.assertEqual(code, 5)
        self.assertEqual(json.loads(out)['result'], 'unreachable')

    def test_heartbeat_sent_while_standby(self):
        code, _, calls = self.run_watch([{'phase': 'running'}, {'phase': 'ending'}])
        self.assertEqual(code, 2)
        self.assertTrue(any(c[1] == '/api/watch' and c[2] == {'state': 'standby'} for c in calls))


class WatchRecoverE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='offline-show-watch-'))
        cls.port = free_port()
        cls.lease = cls.tmp / 'lease.json'
        cls.env = dict(os.environ, OFFLINE_SHOW_PORT=str(cls.port), OFFLINE_SHOW_LEASE_FILE=str(cls.lease))
        cls.srv = childproc.spawn([sys.executable, str(SERVER), '--port', str(cls.port), '--script', str(EXAMPLE),
                                    '--log', str(cls.tmp / 'show.jsonl'), '--sim', '--fake-model', '--stop-on-stdin-close'],
                                   cwd=str(HERE), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        cls.addClassCleanup(childproc.stop, cls.srv, cls.tmp)   # 後面任何一步失敗也會關（tearDownClass 不會）
        for _ in range(100):
            try:
                cls.http('GET', '/api/state')
                break
            except OSError:
                time.sleep(0.1)
        cls.pid = 'test-page'
        cls.http('POST', '/api/page', {'pid': cls.pid})   # 播出頁登記（伺服器只採用目前播出頁的請求）

    @classmethod
    def http(cls, method, path, body=None):
        if method == 'POST' and path in ('/api/start', '/api/ack', '/api/game', '/api/heartbeat', '/api/voice') and isinstance(body, dict):
            body = dict(body, pid=cls.pid)
        data = json.dumps(body).encode('utf-8') if body is not None else None
        r = urllib.request.Request(f'http://127.0.0.1:{cls.port}{path}', data=data, method=method)
        r.add_header('X-Show-Control', '1')
        if data is not None:
            r.add_header('Content-Type', 'application/json')
        with urllib.request.urlopen(r, timeout=10) as resp:
            return json.loads(resp.read().decode('utf-8'))

    def test_standby_watch_then_recover_without_external_wake(self):
        # 1) 值班 watch 在背景跑；沉默＋重開沒有回執 → watch 結束（通知）
        # 先讓 watch 登記心跳，才開演：比賽沒有動靜 5 秒後會自動停滯，watch 若晚到就會變成外部喚醒（設計上的備援，不是這個測試要驗的）。
        # 負載高（平行跑多個測試）時 Python 啟動可能超過 5 秒，所以不能先開演再啟動 watch。
        watch = childproc.spawn([sys.executable, str(CONTROL), 'watch', '--timeout', '90'], env=self.env,
                                 cwd=str(HERE), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 encoding='utf-8')
        for _ in range(300):
            w = self.http('GET', '/api/state').get('watch')
            if w and w.get('state') == 'standby':
                break
            time.sleep(0.1)
        else:
            watch.kill()
            self.fail('watch 沒有登記心跳')
        self.http('POST', '/api/start', {})
        out, err = watch.communicate(timeout=90)
        self.assertEqual(watch.returncode, 0, err)
        summary = json.loads(out)
        self.assertEqual(summary['result'], 'waiting_director')
        self.assertTrue(summary['event_id'])
        log = self.http('GET', '/api/log')
        self.assertFalse(any(x.get('kind') == 'cmd' and x.get('cmd') == 'take' for x in log),
                         'watch 不得自動 take')
        wakes = [x for x in log if x.get('kind') == 'wake']
        self.assertEqual([w.get('method') for w in wakes], ['watch'])   # 值班中，沒有外部喚醒

        # 2) recover：接手、重開（測試扮演播出頁回執）、goto、release
        seq0 = max([d['seq'] for d in self.http('GET', f'/api/next?after=0&pid={self.pid}')] + [0])
        rec = childproc.spawn([sys.executable, str(CONTROL), 'recover', '--by', 'director'], env=self.env,
                               cwd=str(HERE), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               encoding='utf-8')
        acked = False
        deadline = time.time() + 40
        while time.time() < deadline and not acked and rec.poll() is None:
            for d in self.http('GET', f'/api/next?after={seq0}&pid={self.pid}'):
                if d.get('kind') == 'reload_game':
                    self.http('POST', '/api/ack', {'seq': d['seq'], 'status': 'done'})
                    acked = True
            time.sleep(0.2)
        out, err = rec.communicate(timeout=60)
        self.assertTrue(acked, 'recover 沒有送出 reload_game')
        self.assertEqual(rec.returncode, 0, out + err)
        # 每步一行紀錄，最後是多行的總結；只解析總結
        result = json.loads(out[out.index('{\n  "ok"'):])
        self.assertTrue(result['ok'])
        self.assertEqual([s['step'] for s in result['steps']], ['take', 'reload_game', 'goto_cue', 'release'])
        log = self.http('GET', '/api/log')
        wakes = [x for x in log if x.get('kind') == 'wake']
        self.assertEqual([w.get('method') for w in wakes], ['watch'])   # 接手後沒有外部喚醒
        self.assertFalse(self.lease.exists())                            # release 後 lease 已清除



class WatchBackgroundTests(unittest.TestCase):
    """值班 watch：播出頁進入背景時回報一次（不結束）；同一段背景不重複；卡住的通知（waiting_director）照常結束。"""

    def _run(self, states):
        import control
        seq = list(states)
        def fake_req(method, path, body=None, timeout=5):
            if path == '/api/state':
                return seq.pop(0) if len(seq) > 1 else seq[0]
            return {'ok': True}
        out = io.StringIO()
        with unittest.mock.patch.object(control, 'try_req', fake_req), \
                unittest.mock.patch.object(control, 'related_records', lambda: []), \
                unittest.mock.patch.object(control.time, 'sleep', lambda s: None), \
                contextlib.redirect_stdout(out):
            rc = control.cmd_watch(60)
        dec, text, lines = json.JSONDecoder(), out.getvalue(), []
        i = 0
        while i < len(text):
            if text[i].isspace():
                i += 1
                continue
            obj, i = dec.raw_decode(text, i)
            lines.append(obj)
        return rc, lines

    def test_background_reported_once_and_watch_keeps_waiting(self):
        fg = {'phase': 'running', 'page': {'hidden': False, 'n': 0}}
        bg = {'phase': 'running', 'page': {'hidden': True, 'n': 1}}
        wait = {'phase': 'waiting_director', 'director_event': 'stall-1', 'page': {'hidden': False, 'n': 1}}
        rc, lines = self._run([fg, bg, bg, bg, wait])
        bgs = [x for x in lines if x.get('result') == 'page_background']
        self.assertEqual(len(bgs), 1, '同一段背景只回報一次')
        self.assertIn('不需要接手', bgs[0]['note'])
        self.assertEqual(lines[-1]['result'], 'waiting_director')
        self.assertEqual(rc, 0)

    def test_second_background_period_reports_again(self):
        bg1 = {'phase': 'running', 'page': {'hidden': True, 'n': 1}}
        fg = {'phase': 'running', 'page': {'hidden': False, 'n': 1}}
        bg2 = {'phase': 'running', 'page': {'hidden': True, 'n': 2}}
        end = {'phase': 'ending', 'page': {'hidden': False, 'n': 2}}
        rc, lines = self._run([bg1, fg, bg2, end])
        self.assertEqual(len([x for x in lines if x.get('result') == 'page_background']), 2)
        self.assertEqual(rc, 2)

    def test_page_gone_reported_once_per_swap_and_watch_keeps_waiting(self):
        up = {'phase': 'running', 'page': {'hidden': False, 'n': 0, 'waiting': False, 'swaps': 0}}
        gone = lambda k, hidden=False: {'phase': 'running', 'page': {'hidden': hidden, 'n': 0, 'waiting': True, 'swaps': k}}
        end = {'phase': 'ending', 'page': {'hidden': False, 'n': 0}}
        rc, lines = self._run([up, gone(1), gone(1), gone(1, True), up, gone(2), end])
        self.assertEqual([(x['result'], x.get('swaps')) for x in lines], [('page_gone', 1), ('page_gone', 2), ('ended', None)])
        self.assertEqual((lines[0]['note'], rc), ('播出頁已離開，等新頁', 2))

    def test_log_write_trouble_is_reported_at_the_start_and_when_it_recovers(self):
        st = lambda ok, dropped=0: {'phase': 'running', 'page': {}, 'log': {'ok': ok, 'error': None if ok else 'OSError', 'queued': 3, 'behind_s': 0, 'dropped': dropped}}
        end = {'phase': 'ending', 'page': {}, 'log': st(True, 9)['log']}
        rc, lines = self._run([st(True), st(False), st(False, 2), st(False, 5), st(True, 5), st(True, 5), st(True, 9), end])
        self.assertEqual([(x['result'], x.get('dropped')) for x in lines], [('log_trouble', 0), ('log_ok', 5), ('log_ok', 9), ('ended', None)])
        self.assertEqual(lines[0]['error'], 'OSError'); self.assertIn('不需要接手', lines[0]['note']); self.assertIn('總共丟了 5 筆', lines[1]['note'])
        wait = {'phase': 'waiting_director', 'director_event': 'stall-1', 'log': st(False)['log']}
        self.assertEqual([x['result'] for x in self._run([wait])[1]], ['log_trouble', 'waiting_director'], '同時需要接手也要講')

    def test_page_gone_is_quiet_when_director_is_needed_or_stopped(self):
        for phase in ('waiting_director', 'stopped', 'ending'):
            rc, lines = self._run([{'phase': phase, 'director_event': 'page-1', 'page': {'waiting': True, 'swaps': 1}}])
            self.assertEqual(len(lines), 1, phase); self.assertNotEqual(lines[0]['result'], 'page_gone')

    def test_hidden_while_waiting_director_or_stopped_never_says_no_takeover(self):
        for phase, code in (('waiting_director', 0), ('stopped', 3)):
            with self.subTest(phase=phase):
                rc, lines = self._run([{'phase': phase, 'director_event': 'hidden-1', 'page': {'hidden': True, 'n': 1}}])
                self.assertEqual([x['result'] for x in lines], [phase], '需要接手或已停止時，不可先印「不需要接手」')
                self.assertEqual(rc, code)


class WatchRetryTests(unittest.TestCase):
    """讀不到狀態時：重試到連續 15 秒（連線被拒 5 秒）才結束；中間恢復就繼續值班，這段時間開始的等待照樣通知。"""

    UP = {'phase': 'running', 'page': {}}
    WAIT = {'phase': 'waiting_director', 'director_event': 'stall-1', 'page': {}}

    def watch(self, at, cost=0.0, refused=lambda t: False, timeout=600):
        """at(t)：第 t 秒讀到的狀態，None＝讀不到。cost：讀不到時每次花幾秒。回傳 (結束碼, 輸出, 結束時是第幾秒)。"""
        now = [1000.0]

        def fake(method, path, body=None, timeout=5):
            if path != '/api/state':
                return {'ok': True}
            t = now[0] - 1000; st = at(t)
            if st is None:
                now[0] += cost; CTL._last_try['refused'] = refused(t)
            return st
        out = io.StringIO()
        with mock.patch.object(CTL, 'try_req', fake), mock.patch.object(CTL, 'related_records', lambda: []), \
                mock.patch.object(CTL.time, 'time', lambda: now[0]), \
                mock.patch.object(CTL.time, 'sleep', lambda s: now.__setitem__(0, now[0] + s)), contextlib.redirect_stdout(out):
            code = CTL.cmd_watch(timeout)
        return code, json.loads(out.getvalue()), now[0] - 1000

    def test_recovers_and_reports_the_wait_that_began_meanwhile(self):
        for cost in (0.0, 5.0):
            code, out, _ = self.watch(lambda t: self.UP if t < 3 else None if t < 14 else self.WAIT, cost)
            self.assertEqual((code, out['event_id']), (0, 'stall-1'), cost)

    def test_gives_up_after_fifteen_seconds_in_a_row(self):
        code, out, t = self.watch(lambda t: self.UP if t < 3 else None, 5.0)
        self.assertEqual((code, out['result']), (5, 'unreachable')); self.assertTrue(18 <= t <= 24, t)

    def test_each_recovery_starts_over(self):
        code, _, t = self.watch(lambda t: (self.UP if t % 14 < 1 else None) if t < 100 else self.WAIT)
        self.assertEqual(code, 0); self.assertGreaterEqual(t, 100)

    def test_refused_connection_ends_sooner(self):
        code, out, t = self.watch(lambda t: self.UP if t < 3 else None, refused=lambda t: True)
        self.assertEqual(code, 5); self.assertIn('被拒', out['reason']); self.assertTrue(8 <= t <= 9, t)
        code, _, _ = self.watch(lambda t: self.UP if t < 3 else None if t < 7 else self.WAIT, refused=lambda t: True)
        self.assertEqual(code, 0, '短短被拒幾秒又恢復，繼續值班')
        code, _, _ = self.watch(lambda t: self.UP if t < 3 else None if t < 14 else self.WAIT, refused=lambda t: int(t) % 4 != 0)
        self.assertEqual(code, 0, '有回應過就不是一直被拒，照 15 秒算')

    def test_overall_timeout_still_applies(self):
        self.assertEqual(self.watch(lambda t: self.UP if t < 3 else None, timeout=10)[0], 4)

    def test_real_server_that_hangs_or_disappears(self):
        """真的連線：一個伺服器 7 秒不回應又恢復，另一個直接關掉。"""
        import http.server
        import threading

        def serve():
            box = {'st': self.UP, 'hang': threading.Event(), 'n': 0}; box['hang'].set()

            class H(http.server.BaseHTTPRequestHandler):
                def log_message(self, *a): pass

                def do_GET(self):
                    box['n'] += 1; box['hang'].wait(30); raw = json.dumps(box['st'] if self.path == '/api/state' else []).encode()
                    try:
                        self.send_response(200); self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)
                    except OSError:
                        pass

                def do_POST(self):
                    self.rfile.read(int(self.headers['Content-Length'])); self.do_GET()
            box['srv'] = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); threading.Thread(target=box['srv'].serve_forever, daemon=True).start()
            box['p'] = childproc.spawn([sys.executable, str(CONTROL), 'watch', '--timeout', '100'], cwd=str(HERE), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, encoding='utf-8', env=dict(os.environ, OFFLINE_SHOW_PORT=str(box['srv'].server_address[1])))
            self.addCleanup(childproc.stop, box['p']); return box
        a, b = serve(), serve(); end = time.time() + 30
        while min(a['n'], b['n']) < 2 and time.time() < end: time.sleep(0.05)
        t = time.time(); a['hang'].clear(); a['st'] = self.WAIT; b['srv'].shutdown(); b['srv'].server_close()
        time.sleep(7); self.assertIsNone(a['p'].poll(), '一次讀不到不可以結束'); a['hang'].set()
        out, err = a['p'].communicate(timeout=20); self.assertEqual((a['p'].returncode, json.loads(out)['event_id']), (0, 'stall-1'), err)
        out, err = b['p'].communicate(timeout=20); self.assertEqual(b['p'].returncode, 5, err); self.assertIn('被拒', json.loads(out)['reason'])
        self.assertLess(time.time() - t, 14, '伺服器不在了，不用等 15 秒'); a['srv'].shutdown(); a['srv'].server_close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
