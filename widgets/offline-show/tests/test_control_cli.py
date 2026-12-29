"""端到端：伺服器與 control.py 都是真的子行程。
流程：take → renew → scene → say → reload_game（由測試扮演播出頁回執）→ release；另跑 take → stop。
lease 檔放在暫存資料夾，不碰 rehearsal-local/。不呼叫真模型。
"""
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

HERE = Path(__file__).resolve().parents[1]
SERVER = HERE / 'server.py'
CONTROL = HERE / 'control.py'
EXAMPLE = HERE / 'examples' / 'synthetic-script.json'


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


class ControlCliEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='offline-show-e2e-'))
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
        cls.pid = 'test-page'
        cls.http('POST', '/api/page', {'pid': cls.pid})   # 播出頁登記（伺服器只採用目前播出頁的請求）
        cls.http('POST', '/api/start', {})

    @classmethod
    def tearDownClass(cls):
        cls.srv.terminate()
        try:
            cls.srv.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.srv.kill()
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)   # 只刪這次測試自己建的暫存資料夾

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

    def ctl(self, *args):
        p = subprocess.run([sys.executable, str(CONTROL), *args], env=self.env, cwd=str(HERE),
                           capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_full_director_sequence_then_stop(self):
        # take 寫下 lease（只存 ID 字串）
        t = self.ctl('take', '--by', 'director', '--ttl', '60')
        self.assertEqual(t['status'], 'done', t)
        saved = json.loads(self.lease.read_text(encoding='utf-8'))
        self.assertEqual(saved['lease'], t['lease'])
        self.assertIsInstance(saved['lease'], str)

        self.assertEqual(self.ctl('renew')['status'], 'done')
        self.assertEqual(self.ctl('scene', '--scene', 'main')['status'], 'done')
        self.assertEqual(self.ctl('say', '--text', '【測試】導播說話')['status'], 'done')

        # reload_game 要等播出頁回執：先收到指令，再由測試扮演播出頁回 done
        rl = self.ctl('reload_game')
        self.assertEqual(rl['status'], 'accepted', rl)
        seq = max(d['seq'] for d in self.http('GET', f'/api/next?after=0&pid={self.pid}') if d['kind'] == 'reload_game')
        self.http('POST', '/api/ack', {'seq': seq, 'status': 'done'})
        done = [x for x in self.http('GET', '/api/log') if x['kind'] == 'cmd' and x.get('cmd') == 'reload_game']
        self.assertEqual(done[-1]['status'], 'done')

        rel = self.ctl('release')
        self.assertEqual(rel['status'], 'done', rel)
        self.assertFalse(self.lease.exists())
        self.assertEqual(self.http('GET', '/api/state')['controller'], 'program')

        # 再接手一次，然後緊急停止（任何時候都有效）
        t2 = self.ctl('take', '--by', 'director')
        self.assertEqual(t2['status'], 'done')
        st = self.ctl('stop')
        self.assertEqual(st['status'], 'done')
        self.assertEqual(self.http('GET', '/api/state')['phase'], 'stopped')

    def test_control_without_lease_is_refused(self):
        self.lease.unlink(missing_ok=True)
        r = self.ctl('say', '--text', '沒有 lease')
        self.assertEqual(r['status'], 'failed')


class ServerDownTests(unittest.TestCase):
    """驗收：伺服器沒開時 control.py status 要給一行看得懂的錯誤，並以非 0 結束，不可印 traceback。"""

    def test_status_with_server_down_is_one_line_and_nonzero(self):
        s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()   # 這個埠沒有人聽
        env = dict(os.environ, OFFLINE_SHOW_PORT=str(port), PYTHONIOENCODING='utf-8')
        p = subprocess.run([sys.executable, str(HERE / 'control.py'), 'status'], capture_output=True,
                           env=env, timeout=30)
        err = p.stderr.decode('utf-8', 'replace')
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn('Traceback', err)
        self.assertEqual(len([l for l in err.splitlines() if l.strip()]), 1, err)
        self.assertIn('伺服器', err)


if __name__ == '__main__':
    unittest.main(verbosity=2)
