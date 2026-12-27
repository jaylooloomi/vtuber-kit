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
import urllib.request
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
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
        cls.srv = subprocess.Popen([sys.executable, str(SERVER), '--port', str(cls.port), '--script', str(EXAMPLE),
                                    '--log', str(cls.tmp / 'show.jsonl'), '--sim', '--fake-model'],
                                   cwd=str(HERE), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        for _ in range(100):
            try:
                cls.http('GET', '/api/state')
                break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.srv.terminate()
        try:
            cls.srv.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.srv.kill()
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def http(cls, method, path, body=None):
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
        watch = subprocess.Popen([sys.executable, str(CONTROL), 'watch', '--timeout', '90'], env=self.env,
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
        seq0 = max([d['seq'] for d in self.http('GET', '/api/next?after=0')] + [0])
        rec = subprocess.Popen([sys.executable, str(CONTROL), 'recover', '--by', 'director'], env=self.env,
                               cwd=str(HERE), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               encoding='utf-8')
        acked = False
        deadline = time.time() + 40
        while time.time() < deadline and not acked and rec.poll() is None:
            for d in self.http('GET', f'/api/next?after={seq0}'):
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


if __name__ == '__main__':
    unittest.main(verbosity=2)
