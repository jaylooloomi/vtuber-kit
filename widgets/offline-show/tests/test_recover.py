"""recover 的各失敗點：預先檢查畫面、take／reload_game／goto_cue／release 失敗時的行為。

以替身取代 control.py 的網路與 lease 檔，不啟動伺服器。每個失敗點都要：停下、回傳非零、不 release、保留 lease 與備援畫面。
"""
import contextlib
import io
import json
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


def run_recover(fake, lease_held=False, to=None):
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
            rc = C.cmd_recover('director', to)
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


class ResumePointTests(unittest.TestCase):
    """接回哪裡：賽果已出就不指定位置（引擎接著講結算）；摘要寫實際接回的地方。"""

    def run_it(self, to=None, match=None, release=None):
        f = Fake({**FALLBACK, 'match': match or {'stage': 'lost', 'result': None}}, plan={'release': release} if release else None)
        cues, send = [], f.send
        f.send = lambda c, cmd_id=None, **kw: (cues.append(kw.get('cue')) if c == 'goto_cue' else None, send(c, cmd_id, **kw))[1]
        rc, out, saved = run_recover(f, to=to)
        return rc, cues, json.loads(out[out.index('{\n'):])

    def test_result_known_does_not_replay_the_match(self):
        rel = {'status': 'done', 'resume': 'D2', 'reason': '從 D2 接回（賽果已出，不重開比賽，從還沒播過的結算句接回）'}
        rc, cues, d = self.run_it(match={'stage': 'over', 'result': {'winner': 'p1', 'margin': 3}}, release=rel)
        self.assertEqual((rc, cues, d['resume'], d['resume_note']), (0, [], 'D2', rel['reason']))
        self.assertIn(('goto_cue', 'skipped'), [(s['step'], s['status']) for s in d['steps']])

    def test_no_result_starts_from_the_start_point(self):
        rc, cues, d = self.run_it()
        self.assertEqual((rc, cues, d['resume']), (0, ['B4'], 'B4'))

    def test_named_position_wins_even_with_a_result(self):
        rc, cues, d = self.run_it(to='B4', match={'stage': 'over', 'result': {'winner': 'p1', 'margin': 3}})
        self.assertEqual((rc, cues), (0, ['B4']))

    def test_summary_tells_where_it_really_resumed(self):
        rc, cues, d = self.run_it(to='C3', release={'status': 'done', 'resume': 'B4', 'reason': '從 B4 接回（…）'})
        self.assertEqual((cues, d['resume'], d['resume_note']), (['C3'], 'B4', '從 B4 接回（…）'))


class StateUnreadableTests(unittest.TestCase):
    """讀不到狀態：不可以當成已載入，也不可以用掉最後一次重試。"""

    def run_it(self, dead_from, dead_to, wait_status, state=None):
        t, sent = {'v': 0.0}, {'v': False}
        f = Fake({**FALLBACK, 'controller': 'director', **(state or {})}, wait_status=wait_status)
        base, wait = f.try_req, f.wait_cmd
        f.try_req = lambda *a, **k: None if sent['v'] and dead_from <= t['v'] < dead_to else base(*a, **k)
        f.wait_cmd = lambda *a, **k: (sent.update(v=True), wait(*a, **k))[1]      # 重開送出之後才開始讀不到
        with mock.patch.object(C.time, 'time', lambda: t['v']), mock.patch.object(C.time, 'sleep', lambda s: t.__setitem__('v', t['v'] + s)):
            rc, out, saved = run_recover(f, lease_held=True)
        return rc, out, f, saved

    def test_never_readable_keeps_the_last_retry(self):
        rc, out, f, saved = self.run_it(0, 1e9, ['failed', 'done'])
        self.assertEqual((rc, f.sent.count('reload_game')), (1, 1))
        self.assertIn('"failed_at": "read_state"', out); self.assertNotIn(None, saved)

    def test_readable_again_soon_goes_on(self):
        rc, out, f, saved = self.run_it(0, 2, ['failed', 'done'])
        self.assertEqual((rc, f.sent.count('reload_game')), (0, 2), out)

    def test_lost_while_waiting_for_the_page_is_not_loaded(self):
        rc, out, f, saved = self.run_it(3, 1e9, ['failed', 'done'], state={'page': {'loaded': False}})
        self.assertEqual((rc, f.sent.count('reload_game')), (1, 1))
        self.assertIn('"failed_at": "wait_page"', out)

    def test_unreadable_before_goto_does_not_guess(self):
        rc, out, f, saved = self.run_it(0, 1e9, ['done'])
        self.assertEqual(rc, 1); self.assertIn('"failed_at": "goto_cue"', out); self.assertNotIn('release', f.sent)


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
