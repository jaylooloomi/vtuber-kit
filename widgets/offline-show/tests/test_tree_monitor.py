"""行程與連線監看（tools/tree_monitor.py）的累積記錄：伺服器早退後仍保留紀錄、UDP 的偵測限制寫明。
不啟動任何行程，只用合成的行程表與連線快照。"""
import socket
import subprocess
import sys
import unittest
from collections import namedtuple
from unittest import mock
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import tree_monitor as TM  # noqa: E402

Addr = namedtuple('Addr', 'ip port')
Conn = namedtuple('Conn', 'pid type raddr status')

ROOT, SERVER, FFMPEG, CHROME = 10, 11, 12, 13
TCP, UDP = socket.SOCK_STREAM, socket.SOCK_DGRAM


def table(*rows):
    """rows：(pid, ppid, 名稱, 命令列)"""
    return {pid: (ppid, name, cl) for pid, ppid, name, cl in rows}


FULL = table(
    (ROOT, 1, 'python.exe', 'python tools/rehearse.py --run x'),
    (SERVER, ROOT, 'python.exe', 'python server.py --port 1'),
    (FFMPEG, ROOT, 'ffmpeg.exe', 'ffmpeg -i x'),
    (CHROME, ROOT, 'chrome.exe', 'chrome --type=renderer'),
)
# 伺服器與 ffmpeg 已結束，只剩根行程與 Chrome
LATE = table(
    (ROOT, 1, 'python.exe', 'python tools/rehearse.py --run x'),
    (CHROME, ROOT, 'chrome.exe', 'chrome --type=renderer'),
)


class TrackerTests(unittest.TestCase):
    def test_server_external_endpoint_survives_early_exit(self):
        t = TM.Tracker(ROOT)
        t.update_table(FULL, 0.0)
        t.record_conns([Conn(SERVER, TCP, Addr('203.0.113.5', 443), psutil.CONN_ESTABLISHED)], 1.0)
        t.update_table(LATE, 5.0)                     # 伺服器已結束
        t.record_conns([], 6.0)
        s = t.summary()
        self.assertEqual(s['server_external_endpoints'], 1)          # 不再是 0
        self.assertEqual(s['server_external_list'], ['203.0.113.5:443'])
        self.assertEqual(s['server_pids_seen'], 1)

    def test_early_exited_process_names_are_kept(self):
        t = TM.Tracker(ROOT)
        t.update_table(FULL, 0.0)
        t.update_table(LATE, 5.0)
        s = t.summary()
        self.assertIn('ffmpeg.exe', s['process_names_seen'])         # 早退的 ffmpeg 也列出
        self.assertIn('python.exe', s['process_names_seen'])

    def test_connections_of_early_exited_process_are_recorded_when_seen(self):
        t = TM.Tracker(ROOT)
        t.update_table(FULL, 0.0)
        t.record_conns([Conn(FFMPEG, TCP, Addr('198.51.100.7', 80), psutil.CONN_SYN_SENT)], 1.0)
        t.update_table(LATE, 5.0)
        s = t.summary()
        self.assertEqual(s['tcp_external_endpoints'], 1)              # 非 ESTABLISHED 的 SYN_SENT 也記
        self.assertIn('ffmpeg.exe', s['tcp_external_by_process'])

    def test_udp_without_remote_is_not_claimed_as_no_connection(self):
        t = TM.Tracker(ROOT)
        t.update_table(FULL, 0.0)
        t.record_conns([Conn(CHROME, UDP, None, psutil.CONN_NONE)], 1.0)
        s = t.summary()
        self.assertEqual(s['udp_external_endpoints'], 0)
        self.assertEqual(s['udp_sockets_without_remote_seen'], 1)
        self.assertTrue(any('不等於沒有 UDP 外連' in x for x in s['detection_limits']))

    def test_udp_with_remote_is_counted(self):
        t = TM.Tracker(ROOT)
        t.update_table(FULL, 0.0)
        t.record_conns([Conn(CHROME, UDP, Addr('142.250.0.1', 443), psutil.CONN_NONE)], 1.0)
        s = t.summary()
        self.assertEqual(s['udp_external_endpoints'], 1)
        self.assertEqual(s['udp_external_by_process'], ['chrome.exe'])

    def test_local_and_foreign_pids_are_ignored(self):
        t = TM.Tracker(ROOT)
        t.update_table(FULL, 0.0)
        t.record_conns([Conn(CHROME, TCP, Addr('127.0.0.1', 8000), psutil.CONN_ESTABLISHED),
                        Conn(999, TCP, Addr('203.0.113.9', 443), psutil.CONN_ESTABLISHED)], 1.0)
        s = t.summary()
        self.assertEqual(s['tcp_external_endpoints'], 0)
        self.assertEqual(s['local_skipped'], 1)

    def test_root_gone_is_reported(self):
        t = TM.Tracker(ROOT)
        self.assertFalse(t.update_table(table((11, 1, 'other.exe', 'x')), 0.0))


class CimQueryTests(unittest.TestCase):
    """行程表查詢失敗不能被當成「根行程已結束」（QA 第 2 項）。"""

    def _run_returning(self, rc, stdout=''):
        return mock.patch.object(TM.subprocess, 'run',
                                 return_value=subprocess.CompletedProcess(['powershell'], rc, stdout, 'boom'))

    def test_nonzero_return_code_raises_instead_of_empty_table(self):
        with self._run_returning(1):
            with self.assertRaises(RuntimeError):
                TM.cim_snapshot()

    def test_empty_output_with_zero_return_code_raises(self):
        with self._run_returning(0, '   \n'):
            with self.assertRaises(RuntimeError):
                TM.cim_snapshot()

    def test_safe_snapshot_returns_none_on_failure_so_tracker_is_not_updated(self):
        t = TM.Tracker(ROOT)
        self.assertTrue(t.update_table(table((ROOT, 1, 'python.exe', 'rehearse.py --run a3')), 0.0))
        with self._run_returning(1):
            snap = TM.safe_snapshot()
        self.assertIsNone(snap)
        self.assertIn(ROOT, t.desc_seen)   # 查詢失敗不會把根行程當成已結束

    def test_successful_query_is_parsed(self):
        with self._run_returning(0, '10|1|python.exe|rehearse.py --run a3\n11|10|node.exe|x\n'):
            snap = TM.cim_snapshot()
        self.assertEqual(snap[10][1], 'python.exe')
        self.assertEqual(snap[11][0], 10)



class RootPickTests(unittest.TestCase):
    """Windows 的 venv 會多一層啟動器（父行程），它的命令列也含 --match；監看自己與父行程都不能當根。"""

    def test_monitor_never_targets_itself_or_its_launcher(self):
        tb = table(
            (5, 1, 'python.exe', 'venv\\Scripts\\python.exe tools/tree_monitor.py --match rehearse.py --run a'),
            (7, 5, 'python.exe', 'C:\\Python\\python.exe tools/tree_monitor.py --match rehearse.py --run a'),
            (9, 1, 'python.exe', 'python tools/rehearse.py --run a'),
        )
        self.assertEqual(TM.pick_root(tb, 'rehearse.py --run a', me=7, ancestors={5, 1}), 9)

    def test_no_candidate_returns_none(self):
        tb = table((7, 5, 'python.exe', 'python tools/tree_monitor.py --match x'))
        self.assertIsNone(TM.pick_root(tb, 'x', me=7, ancestors={5}))


if __name__ == '__main__':
    unittest.main()
