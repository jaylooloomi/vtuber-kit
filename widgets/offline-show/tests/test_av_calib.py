"""錄影的影音校正（tools/av_calib.py）：用合成的閃光與短音（每次標記是連續 3 組），已知偏差 0、0.07、0.15 秒都要量對；
沒有標記、只有部分標記、各次不一致、開頭與結尾漂移，都要判不合格。另有真的 webm 版本（同一支檔裡畫面與聲音）。"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import av_calib as AC  # noqa: E402

FPS = 30.0
SR = AC.SR
NP = AC.PAIRS_PER_MARKER
PRE = [1.0 + 1.3 * i for i in range(5)]   # 每次標記第一組的預期時間（間隔 1.3 秒）
END = [40.0 + 1.3 * i for i in range(5)]


def synth(offset_s, pre_t, end_t, dur=None, drop_groups=(), drop_pairs=(), loud_at=None):
    """影片：每秒 FPS 格；每次標記 NP 組閃光（白，0.2 秒）與短音（1 千赫、80 毫秒），組間隔 0.4 秒。
    offset_s：畫面比聲音晚多少（閃光時間 = 短音時間 + offset_s）。
    drop_groups：整次標記不產生（索引，pre+end 串接）；drop_pairs：(標記索引, 組索引) 只少一組。
    loud_at：在這個時間放一段很大的聲音（測試每次視窗自己的門檻）。"""
    markers = list(pre_t) + list(end_t)
    dur = dur or (max(markers) + 1.5)
    n_f = int(dur * FPS)
    ft = np.arange(n_f) / FPS
    luma = np.full(n_f, 30.0)
    x = np.zeros(int(dur * SR))
    tt = np.arange(int(0.08 * SR)) / SR
    tone = 0.8 * np.sin(2 * np.pi * 1000 * tt)
    for k, m0 in enumerate(markers):
        if k in drop_groups:
            continue
        for j in range(NP):
            if (k, j) in drop_pairs:
                continue
            b = m0 + 0.4 * j
            f = b + offset_s
            luma[(ft >= f) & (ft < f + 6 / FPS)] = 255.0
            i = int(b * SR)
            x[i:i + tone.size] += tone
    if loud_at is not None:
        i = int(loud_at * SR)
        x[i:i + int(0.5 * SR)] += 0.9 * np.sin(2 * np.pi * 300 * np.arange(int(0.5 * SR)) / SR)
    return luma, ft, x


def run_judge(luma, ft, x, pre_t, end_t):
    fl = AC.flash_onsets(luma, ft)
    env = AC.envelope(x)
    env_t = np.arange(x.size) / SR
    pre = AC.marker_offsets(pre_t, fl, env, env_t)
    end = AC.marker_offsets(end_t, fl, env, env_t)
    return AC.judge(pre, end)


class CalibrationMeasureTests(unittest.TestCase):
    # 畫面格率 30：閃光時間量到的是格子的中點，誤差最多半格（約 17 毫秒）；3 組取中位數後容許 0.02 秒
    TOL = 0.02

    def check_offset(self, d):
        luma, ft, x = synth(d, PRE, END)
        r = run_judge(luma, ft, x, PRE, END)
        self.assertTrue(r['ok'], r)
        self.assertLess(abs(r['applied_shift_s'] - d), self.TOL, r)
        self.assertLess(abs(r['end_median_s'] - d), self.TOL, r)
        self.assertEqual(len(r['pre_s']), 5)
        self.assertEqual(len(r['end_s']), 5)

    def test_zero_offset_is_measured(self):
        self.check_offset(0.0)

    def test_seventy_ms_offset_is_measured(self):
        self.check_offset(0.07)

    def test_150_ms_offset_is_measured(self):
        self.check_offset(0.15)

    def test_loud_sound_elsewhere_does_not_hide_beeps(self):
        luma, ft, x = synth(0.07, PRE, END, loud_at=20.0)
        r = run_judge(luma, ft, x, PRE, END)
        self.assertTrue(r['ok'], r)
        self.assertLess(abs(r['applied_shift_s'] - 0.07), self.TOL)

    def test_missing_whole_marker_is_not_ok(self):
        luma, ft, x = synth(0.07, PRE, END, drop_groups=(2,))
        r = run_judge(luma, ft, x, PRE, END)
        self.assertFalse(r['ok'])
        self.assertIn('marker_missing', r['reasons'])
        self.assertIsNone(r['applied_shift_s'])

    def test_one_missing_pair_makes_marker_missing(self):
        luma, ft, x = synth(0.07, PRE, END, drop_pairs=((1, 1),))
        r = run_judge(luma, ft, x, PRE, END)
        self.assertFalse(r['ok'])
        self.assertIn('marker_missing', r['reasons'])

    def test_no_markers_at_all_is_not_ok(self):
        luma, ft, x = synth(0.07, PRE, END, drop_groups=tuple(range(10)))
        r = run_judge(luma, ft, x, PRE, END)
        self.assertFalse(r['ok'])
        self.assertIn('marker_missing', r['reasons'])

    def test_only_start_markers_is_not_ok(self):
        luma, ft, x = synth(0.07, PRE, END, drop_groups=tuple(range(5, 10)))
        r = run_judge(luma, ft, x, PRE, END)
        self.assertFalse(r['ok'])
        self.assertIn('marker_missing', r['reasons'])

    def test_wrong_count_is_not_ok(self):
        r = AC.judge([0.07] * 4, [0.07] * 5)
        self.assertFalse(r['ok'])
        self.assertIn('marker_count', r['reasons'])

    def test_spread_over_limit_is_not_ok(self):
        r = AC.judge([0.07, 0.07, 0.07, 0.07, 0.07 + 0.05], [0.07] * 5)
        self.assertFalse(r['ok'])
        self.assertIn('spread', r['reasons'])

    def test_drift_over_limit_is_not_ok(self):
        r = AC.judge([0.07] * 5, [0.07 + 0.06] * 5)
        self.assertFalse(r['ok'])
        self.assertIn('drift', r['reasons'])

    def test_result_lists_every_value(self):
        luma, ft, x = synth(0.07, PRE, END)
        r = run_judge(luma, ft, x, PRE, END)
        self.assertEqual(len(r['pre_s']) + len(r['end_s']), 10)
        self.assertIsNotNone(r['spread_s'])


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), '需要 ffmpeg')
class CalibrationWebmTests(unittest.TestCase):
    """真的 webm：畫面與聲音寫進同一個檔（VP8＋Opus），用錄影工具同一段解碼程式量。"""

    def mux(self, d, dst, dur=47.0):
        luma, ft, x = synth(d, PRE, END, dur=dur)
        vid = np.broadcast_to(luma[:, None, None], (luma.size, AC.H, AC.W)).astype(np.uint8).tobytes()
        raw = Path(dst).with_suffix('.raw')
        raw.write_bytes(vid)
        apath = Path(dst).with_suffix('.f32')
        apath.write_bytes(x.astype(np.float32).tobytes())
        cmd = ['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{AC.W}x{AC.H}',
               '-r', str(int(FPS)), '-i', str(raw), '-f', 'f32le', '-ar', str(SR), '-ac', '1', '-i', str(apath),
               '-c:v', 'libvpx', '-b:v', '1M', '-c:a', 'libopus', '-shortest', str(dst)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr)

    def check(self, d):
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / 'cal.webm'
            self.mux(d, dst)
            ft = np.arange(int(47.0 * FPS)) / FPS
            r = AC.measure_webm(dst, PRE, END, ft)
            self.assertTrue(r['ok'], r)
            self.assertLess(abs(r['applied_shift_s'] - d), 0.03, r)

    def test_webm_zero_offset(self):
        self.check(0.0)

    def test_webm_seventy_ms(self):
        self.check(0.07)

    def test_webm_150_ms(self):
        self.check(0.15)


if __name__ == '__main__':
    unittest.main()
