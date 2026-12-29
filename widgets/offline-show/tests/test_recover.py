"""recover 的各失敗點：預先檢查畫面、take／reload_game／goto_cue／release 失敗時的行為。

以替身取代 control.py 的網路與 lease 檔，不啟動伺服器。每個失敗點都要：停下、回傳非零、不 release、保留 lease 與備援畫面。
"""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import control as C  # noqa: E402


class Fake:
    """記錄送出的指令，並依 plan 回傳每個指令的結果。"""

    def __init__(self, state, plan=None, wait_status='done'):
        self.state = state
        self.plan = plan or {}
        self.wait_status = wait_status
        self.sent = []
        self.saved = []

    def try_req(self, method, path, body=None, timeout=5):
        if self.state is None:
            return None
        return dict(self.state)

    def send(self, cmd, cmd_id=None, **fields):
        self.sent.append(cmd)
        if cmd in self.plan:
            return dict(self.plan[cmd])
        if cmd == 'take':
            return {'status': 'done', 'lease': 'L1'}
        if cmd == 'goto_cue':
            return {'status': 'done'}
        if cmd == 'release':
            return {'status': 'done', 'resume': 'B4'}
        return {'status': 'accepted'}

    def wait_cmd(self, cid, timeout=30.0):
        if isinstance(self.wait_status, list):      # 每次 reload_game 依序給不同結果
            return {'status': self.wait_status.pop(0)}
        return {'status': self.wait_status}


def run_recover(fake, lease_held=False):
    saved = []
    patches = [
        mock.patch.object(C, 'try_req', side_effect=fake.try_req),
        mock.patch.object(C, 'send', side_effect=fake.send),
        mock.patch.object(C, 'wait_cmd', side_effect=fake.wait_cmd),
        mock.patch.object(C, 'load_lease', return_value=('L0' if lease_held else None)),
        mock.patch.object(C, 'save_lease', side_effect=lambda v: saved.append(v)),
    ]
    buf = io.StringIO()
    for p in patches:
        p.start()
    try:
        with contextlib.redirect_stdout(buf):
            rc = C.cmd_recover('director', None)
    finally:
        for p in patches:
            p.stop()
    return rc, buf.getvalue(), saved


FALLBACK = {'controller': 'program', 'scene': 'fallback', 'start_cue': 'B4', 'phase': 'waiting_director'}


class RecoverTests(unittest.TestCase):
    def test_refuses_from_normal_screen_without_taking(self):
        f = Fake({**FALLBACK, 'scene': 'main'})
        rc, out, saved = run_recover(f)
        self.assertNotEqual(rc, 0)
        self.assertEqual(f.sent, [])                 # 沒有 take，不會在正常畫面接手
        self.assertIn('precheck', out)

    def test_success_order_and_lease_released_last(self):
        f = Fake(dict(FALLBACK))
        rc, out, saved = run_recover(f)
        self.assertEqual(rc, 0, out)
        self.assertEqual(f.sent, ['take', 'reload_game', 'goto_cue', 'release'])
        self.assertEqual(saved[-1], None)

    def test_reload_failure_keeps_fallback_lease_and_does_not_release(self):
        f = Fake(dict(FALLBACK), wait_status='failed')
        rc, out, saved = run_recover(f)
        self.assertNotEqual(rc, 0)
        self.assertIn('"failed_at": "reload_game"', out)
        self.assertNotIn('release', f.sent)
        self.assertNotIn(None, saved)                # lease 檔保留

    def test_goto_failure_does_not_release(self):
        f = Fake(dict(FALLBACK), plan={'goto_cue': {'status': 'failed', 'reason': 'cue 不存在'}})
        rc, out, saved = run_recover(f)
        self.assertNotEqual(rc, 0)
        self.assertIn('"failed_at": "goto_cue"', out)
        self.assertNotIn('release', f.sent)
        self.assertNotIn(None, saved)

    def test_release_failure_keeps_lease(self):
        f = Fake(dict(FALLBACK), plan={'release': {'status': 'failed', 'reason': 'lease 無效或已過期'}})
        rc, out, saved = run_recover(f)
        self.assertNotEqual(rc, 0)
        self.assertIn('"failed_at": "release"', out)
        self.assertNotIn(None, saved)

    def test_take_refused_stops_before_reload(self):
        f = Fake(dict(FALLBACK), plan={'take': {'status': 'failed', 'reason': '導播已持有控制權'}})
        rc, out, saved = run_recover(f)
        self.assertNotEqual(rc, 0)
        self.assertIn('"failed_at": "take"', out)
        self.assertNotIn('reload_game', f.sent)

    def test_existing_valid_lease_skips_take(self):
        f = Fake({**FALLBACK, 'controller': 'director'})
        rc, out, saved = run_recover(f, lease_held=True)
        self.assertEqual(rc, 0, out)
        self.assertNotIn('take', f.sent)
        self.assertIn('"status": "skipped"', out)

    def test_server_down_is_connect_failure(self):
        f = Fake(None)
        rc, out, saved = run_recover(f)
        self.assertNotEqual(rc, 0)
        self.assertIn('"failed_at": "connect"', out)
        self.assertEqual(f.sent, [])


class ReloadRetryTests(unittest.TestCase):
    """reload_game 失敗時仍持有 lease：最多自動再試一次；仍失敗就停下，lease 保留。"""

    def test_failed_reload_retried_once_while_lease_held(self):
        f = Fake({**FALLBACK, 'controller': 'director'}, wait_status=['failed', 'done'])
        rc, out, saved = run_recover(f)
        self.assertEqual(rc, 0, out)
        self.assertEqual(f.sent.count('reload_game'), 2)
        self.assertIn('release', f.sent)
        self.assertEqual(saved[-1], None)

    def test_second_reload_failure_stops_and_keeps_lease(self):
        f = Fake({**FALLBACK, 'controller': 'director'}, wait_status=['failed', 'failed'])
        rc, out, saved = run_recover(f)
        self.assertNotEqual(rc, 0)
        self.assertIn('"failed_at": "reload_game"', out)
        self.assertEqual(f.sent.count('reload_game'), 2)
        self.assertNotIn('release', f.sent)
        self.assertNotIn(None, saved)

    def test_no_retry_when_director_no_longer_holds_control(self):
        f = Fake(dict(FALLBACK), wait_status=['failed', 'done'])     # controller 仍是 program
        rc, out, saved = run_recover(f)
        self.assertNotEqual(rc, 0)
        self.assertEqual(f.sent.count('reload_game'), 1)


class WaitPageBeforeRetryTests(unittest.TestCase):
    """重開失敗是因為播出頁重新整理：重試前先等 /api/state 的 page.loaded（最多 30 秒），等待期間續期。"""

    def _run(self, loaded_after, wait_status):
        t = {'v': 0.0}
        f = Fake({**FALLBACK, 'controller': 'director'}, wait_status=wait_status)
        base = f.try_req

        def try_req(method, path, body=None, timeout=5):
            return {**base(method, path), 'page': {'loaded': t['v'] >= loaded_after}}
        f.try_req = try_req
        reload_at = []
        send = f.send
        f.send = lambda c, cmd_id=None, **kw: (reload_at.append(t['v']) if c == 'reload_game' else None, send(c, cmd_id, **kw))[1]
        with mock.patch.object(C.time, 'time', lambda: t['v']), \
                mock.patch.object(C.time, 'sleep', lambda s: t.__setitem__('v', t['v'] + s)):
            rc, out, saved = run_recover(f, lease_held=True)
        return rc, out, f, reload_at

    def test_retry_waits_until_page_loaded(self):
        rc, out, f, at = self._run(12, ['failed', 'done'])
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(at), 2)
        self.assertGreaterEqual(at[1], 12, '新頁載入完成前不可以重試')
        self.assertIn('renew', f.sent, '等待期間要續期')
        self.assertIn('"wait_page"', out)

    def test_wait_is_limited_to_thirty_seconds(self):
        rc, out, f, at = self._run(1e9, ['failed', 'failed'])
        self.assertEqual(rc, 1)
        self.assertAlmostEqual(at[1], 30, delta=1)

    def test_no_wait_when_page_already_loaded(self):
        rc, out, f, at = self._run(0, ['failed', 'done'])
        self.assertEqual((rc, at), (0, [0.0, 0.0]))
        self.assertNotIn('wait_page', out)


if __name__ == '__main__':
    unittest.main(verbosity=2)
