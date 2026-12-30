"""同一個埠只能開一個伺服器：第二個開不起來、用中文說明、不動到第一個的紀錄；第一個被砍掉後馬上能再開。真的子行程。"""
import json
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
import childproc  # noqa: E402
from test_control_cli import free_port  # noqa: E402


class OnePortTests(unittest.TestCase):
    def boot(self, port, stderr=subprocess.DEVNULL):
        p = childproc.spawn([sys.executable, str(HERE / 'server.py'), '--port', str(port), '--log', str(self.log), '--fake-model',
                             '--stop-on-stdin-close'], cwd=str(HERE), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=stderr)
        self.addCleanup(childproc.stop, p)
        return p

    def ready(self, port, p):
        for _ in range(300):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/state', timeout=5) as f:
                    return json.load(f)
            except OSError:
                self.assertIsNone(p.poll(), '伺服器沒有開起來')
                time.sleep(0.1)
        self.fail('等太久')

    def test_second_server_is_refused(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / 'show.jsonl'
        port = free_port()
        a = self.boot(port)
        self.ready(port, a)
        before = self.log.read_bytes() if self.log.exists() else b''
        b = self.boot(port, stderr=subprocess.PIPE)
        try:
            code = b.wait(30)
        except subprocess.TimeoutExpired:
            self.fail('同一個埠開了兩個伺服器')
        err = b.stderr.read().decode('utf-8', 'replace')
        self.assertEqual(code, 3, err)
        self.assertIn(f'{port} 埠已經有程式在用', err)
        self.assertNotIn('Traceback', err)
        self.assertEqual(self.log.read_bytes() if self.log.exists() else b'', before, '第二個不可以寫進第一個的紀錄')
        self.assertIsNone(a.poll())
        self.ready(port, a)
        a.kill()
        a.wait(10)
        self.ready(port, self.boot(port))


if __name__ == '__main__':
    unittest.main()
