"""錄影的開錄前環境檢查（tools/rehearse.py）：播出頁待機 10 秒，每秒畫面更新至少 55 次才錄；
錄影中平均低於 55 的那場標成 env_degraded（不能當合格證據）；環境不合格的結束碼是 3，不產生影片。"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tools'))
import rehearse as RH  # noqa: E402


def frames(hz, seconds, end_ms=100000.0):
    """從 end_ms 往前，每秒 hz 格、等間隔的毫秒時間戳。"""
    n = int(round(hz * seconds))
    step = 1000.0 / hz
    return [end_ms - (n - 1 - i) * step for i in range(n)]


class HzLastTests(unittest.TestCase):
    def test_60_hz_reads_60(self):
        self.assertAlmostEqual(RH.hz_last(frames(60, 12), 10000), 60.0, delta=0.5)

    def test_slow_page_reads_below_threshold(self):
        hz = RH.hz_last(frames(40, 12), 10000)
        self.assertLess(hz, RH.ENV_MIN_HZ)
        self.assertAlmostEqual(hz, 40.0, delta=0.5)

    def test_only_last_window_counts(self):
        # 前 10 秒很慢（20 次／秒），最後 10 秒快（60 次／秒）：只看最後 10 秒
        ts = frames(20, 10, end_ms=90000.0) + frames(60, 10, end_ms=100000.0)
        self.assertAlmostEqual(RH.hz_last(ts, 10000), 60.0, delta=1.0)

    def test_no_frames_is_none(self):
        self.assertIsNone(RH.hz_last([], 10000))


class ExitCodeTests(unittest.TestCase):
    def test_environment_statuses_use_exit_3(self):
        self.assertEqual(RH.exit_code('env_failed'), 3)
        self.assertEqual(RH.exit_code('env_degraded'), 3)
        self.assertEqual(RH.EXIT_ENV, 3)

    def test_ok_and_failed_unchanged(self):
        self.assertEqual(RH.exit_code('ok'), 0)
        self.assertEqual(RH.exit_code('failed'), 1)


class RunStatusTests(unittest.TestCase):
    def capture_ok(self, **extra):
        r = {'mp4': 'x.mp4', 'env_precheck_ok': True, 'env_in_run_ok': True}
        r.update(extra)
        return r

    def test_good_environment_is_ok(self):
        self.assertEqual(RH.run_status(self.capture_ok(), flow=[], no_capture=False), 'ok')

    def test_precheck_failure_is_env_failed_even_without_mp4(self):
        r = {'env_precheck_ok': False, 'run_error': '環境不合格'}
        self.assertEqual(RH.run_status(r, flow=[], no_capture=False), 'env_failed')

    def test_mid_run_slowdown_is_env_degraded(self):
        r = self.capture_ok(env_in_run_ok=False)
        self.assertEqual(RH.run_status(r, flow=[], no_capture=False), 'env_degraded')

    def test_flow_problem_is_failed_not_env(self):
        r = self.capture_ok(env_in_run_ok=False)
        self.assertEqual(RH.run_status(r, flow=['比賽開始'], no_capture=False), 'failed')

    def test_no_capture_ignores_environment_flags(self):
        r = {'env_precheck_ok': False, 'env_in_run_ok': False}
        self.assertEqual(RH.run_status(r, flow=[], no_capture=True), 'ok')


class WiringTests(unittest.TestCase):
    def setUp(self):
        self.src = (HERE / 'tools' / 'rehearse.py').read_text(encoding='utf-8')

    def test_threshold_and_check_length(self):
        self.assertEqual(RH.ENV_MIN_HZ, 55)
        self.assertEqual(RH.ENV_CHECK_S, 10)

    def test_precheck_happens_before_capture(self):
        pre = self.src.index("result['env_precheck_ok']")
        cap = self.src.index("cap = page.evaluate(CAPTURE_JS")
        self.assertLess(pre, cap)

    def test_empty_webm_removed_on_precheck_failure(self):
        self.assertIn("webm.unlink()   # 環境不合格", self.src)


if __name__ == '__main__':
    unittest.main()
