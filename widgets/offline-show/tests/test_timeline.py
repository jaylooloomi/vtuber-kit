"""錄影時間軸測試：純計算，合成時鐘，不啟動瀏覽器、不呼叫真模型。

重點：時鐘不是線性的時候（錄影的影格時間與頁面時間有非線性偏移），
舊做法（開頭與結尾兩點線性對應）會錯；改用每格的擷取時間就對。
"""
import math
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tools'))
import timeline as T  # noqa: E402


def warped(t):
    """非線性的錄影時鐘：與頁面時鐘差 0.3 秒，而且隨時間起伏（不是固定偏移，也不是固定速度）。"""
    return t + 0.3 * math.sin(t / 40.0)


class NonlinearClockTests(unittest.TestCase):
    def test_two_marker_linear_mapping_fails_on_nonlinear_clock(self):
        # 舊做法：開頭與結尾兩個標記決定一條直線
        m0, m1 = 0.0, 200.0
        f0, f1 = warped(m0), warped(m1)
        c = 60.0
        linear = f0 + (c - m0) * (f1 - f0) / (m1 - m0)
        err = abs(warped(c) - linear)
        self.assertGreater(err, 0.12)        # 舊做法超過門檻：這正是 a4、c-dry4 的情形

    def test_frame_timestamps_ignore_nonlinear_arrival_delays(self):
        # 新做法：每格的擷取時間就是它在頁面時鐘上的時間（已用探針證實同一時鐘，差約 5 毫秒）。
        # 畫面「送到」錄影程式的時間可以非線性地晚，但擷取時間不受影響，所以對應不需要任何擬合。
        frames = []
        for k in range(25 * 200):                      # 200 秒，25 fps（擷取時間）
            cap = k / 25.0
            arrive = cap + 0.3 * abs(math.sin(cap / 40.0))   # 到達時間非線性、忽晚忽早（只用來說明，不參與對應）
            frames.append((cap, arrive))
        ts = [f[0] for f in T.dedupe_frames([(c, a) for c, a in frames])]
        origin = ts[0]
        max_step = max(y - x for x, y in zip(ts, ts[1:]))
        for c_s in (5.0, 60.0, 133.37, 199.0):          # 頁面送出字幕的時刻（頁面時鐘，秒）
            video_t = T.to_video(c_s * 1000, origin)
            shown = max(x for x in ts if (x - origin) <= video_t + 1e-9)   # 影片在 video_t 顯示的最後一格
            self.assertLessEqual(abs(shown - c_s), max_step + 1e-9)      # 最多差一格（0.04 秒）


class FrameTimelineTests(unittest.TestCase):
    def test_dedupe_keeps_last_frame_for_same_timestamp(self):
        out = T.dedupe_frames([(1.0, 'a'), (1.0, 'b'), (1.04, 'c')])
        self.assertEqual(out, [(1.0, 'b'), (1.04, 'c')])

    def test_concat_durations_follow_next_frame_and_last_uses_one_frame(self):
        d = T.concat_durations([0.0, 0.1, 0.3])
        self.assertEqual(len(d), 3)
        self.assertAlmostEqual(d[0], 0.1)
        self.assertAlmostEqual(d[1], 0.2)
        self.assertAlmostEqual(d[2], 1.0 / T.FPS)

    def test_no_frames_is_an_error(self):
        with self.assertRaises(T.TimelineError):
            T.concat_durations([])

    def test_non_increasing_timestamps_are_an_error(self):
        with self.assertRaises(T.TimelineError):
            T.concat_durations([1.0, 1.0, 2.0])

    def test_marker_runs_finds_only_long_enough_runs(self):
        flags = [(0.0, False), (0.04, True), (0.08, True), (0.12, True), (0.16, True), (0.2, True), (0.24, True), (0.28, True), (0.32, False),
                 (1.0, True), (1.04, False),                 # 太短（一格），不算
                 (5.0, True), (5.2, True), (5.4, True), (5.6, True), (5.8, False)]
        runs = T.marker_runs(flags)
        self.assertEqual(runs, [0.04, 5.0])

    def test_frame_gaps_only_reports(self):
        g = T.frame_gaps([0.0, 0.04, 3.0])
        self.assertEqual(g['frames'], 3)
        self.assertAlmostEqual(g['max_gap_s'], 2.96, places=2)


class MarkerGateTests(unittest.TestCase):
    def test_consistent_markers_pass(self):
        marks = [1000.0, 21000.0, 41000.0, 61000.0]
        found = [m / 1000 + 0.02 + 0.001 * i for i, m in enumerate(marks)]
        r = T.check_markers(marks, found)
        self.assertEqual(r['markers'], 4)
        self.assertLess(r['resid_spread_s'], 0.1)

    def test_count_mismatch_fails(self):
        with self.assertRaises(T.TimelineError) as cm:
            T.check_markers([1000.0, 21000.0, 41000.0], [1.02, 21.02])
        self.assertIn('數量不符', str(cm.exception))

    def test_missing_end_marker_is_not_silently_accepted(self):
        with self.assertRaises(T.TimelineError):
            T.check_markers([1000.0], [1.02])

    def test_spread_beyond_tolerance_fails(self):
        marks = [1000.0, 21000.0, 41000.0]
        found = [1.02, 21.02 + 0.2, 41.02]          # 中間那個晚了 0.2 秒
        with self.assertRaises(T.TimelineError) as cm:
            T.check_markers(marks, found)
        self.assertIn('不可信', str(cm.exception))

    def test_median_outside_range_fails(self):
        marks = [1000.0, 21000.0, 41000.0]
        found = [0.5, 20.5, 40.5]                    # 整體早了 0.5 秒（影格比頁面早，不合理）
        with self.assertRaises(T.TimelineError):
            T.check_markers(marks, found)


if __name__ == '__main__':
    unittest.main(verbosity=2)
