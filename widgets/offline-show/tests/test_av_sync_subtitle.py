"""字幕第一次出現的判定（tools/av_sync.py 的 subtitle_frame）與通過規則（summarize）。
只用合成的字幕框影格，不讀影片。以人聲真正開始 H 為錨點。
反例：字幕提早或延後 0.2 秒必須判不通過；舊字幕還在畫面上時不可以認成新字幕。"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import av_sync as AS  # noqa: E402

FPS = 30.0
H_TRUE = 10.0          # 人聲真正開始的時間（合成影片裡）
H_BOX = (24, 40)       # 合成字幕框的高、寬（縮小版，判定只看遮罩）


def text_pattern(seed, dark=0.3):
    rng = np.random.default_rng(seed)
    return np.where(rng.random(H_BOX) < dark, 30.0, 250.0).astype(np.float32)


def build(new_pat, new_from, old_pat=None, old_until=None, noise=0.0, end=14.0, seed=7):
    """影格：old_pat 到 old_until 為止（None 表示沒有舊字幕，空框），new_pat 從 new_from 起。
    noise：新字幕影格上隨機翻轉的像素比例（模擬壓縮與抖動）。"""
    times = np.arange(0, end, 1 / FPS)
    blank = np.full(H_BOX, 250.0, np.float32)
    rng = np.random.default_rng(seed)
    F = np.empty((times.size,) + H_BOX, np.float32)
    for i, t in enumerate(times):
        if t >= new_from:
            f = new_pat.copy()
            if noise:
                flip = rng.random(H_BOX) < noise
                f[flip] = 250.0 - f[flip]
        elif old_pat is not None and (old_until is None or t < old_until):
            f = old_pat.copy()
        else:
            f = blank.copy()
        F[i] = f
    return F, times


class SubtitleDetectionTests(unittest.TestCase):
    def setUp(self):
        self.new = text_pattern(1)
        self.old = text_pattern(2)

    def test_detects_first_full_frame_on_blank_box(self):
        F, t = build(self.new, new_from=9.80)
        S, _ = AS.subtitle_frame(F, t, H_TRUE)
        self.assertAlmostEqual(S, 9.80, delta=1 / FPS)

    def test_early_subtitle_is_reported_early_not_hidden(self):
        """字幕比人聲早 0.2 秒：偵測到的時間必須是早的（之後判定才會判不通過）。"""
        F, t = build(self.new, new_from=H_TRUE - 0.2)
        S, _ = AS.subtitle_frame(F, t, H_TRUE)
        self.assertLess(S - H_TRUE, -0.15)

    def test_late_subtitle_is_reported_late(self):
        F, t = build(self.new, new_from=H_TRUE + 0.2)
        S, _ = AS.subtitle_frame(F, t, H_TRUE)
        self.assertGreater(S - H_TRUE, 0.15)

    def test_old_subtitle_still_on_screen_is_not_taken_as_new(self):
        """上一句字幕還在畫面上（與這句不同字），在這句真正出現前不可以被認成新字幕。"""
        F, t = build(self.new, new_from=9.95, old_pat=self.old, old_until=9.95)
        S, _ = AS.subtitle_frame(F, t, H_TRUE)
        self.assertAlmostEqual(S, 9.95, delta=1 / FPS)

    def test_old_subtitle_without_new_one_gives_no_detection(self):
        F, t = build(self.new, new_from=99.0, old_pat=self.old, old_until=None)
        S, _ = AS.subtitle_frame(F, t, H_TRUE)
        self.assertIsNone(S)

    def test_two_percent_pixel_noise_still_detected_at_right_frame(self):
        """c7 的情況：新字幕首格約 1.9% 不同（舊的 1.5% 門檻會漏掉），相對比較仍要判在正確的一格。"""
        F, t = build(self.new, new_from=9.80, noise=0.02)
        S, _ = AS.subtitle_frame(F, t, H_TRUE)
        self.assertAlmostEqual(S, 9.80, delta=1 / FPS)


class PassRuleTests(unittest.TestCase):
    """通過條件以人聲起點為準：每句的 err（字幕 − 人聲起點）都要在 0.12 秒內，且全部可信。"""

    def _items(self, errs):
        return [{'name': f'v{i}.mp3', 'status': 'ok', 'case': 'onset_ok', 'err': e, 'err_file0': e - 0.18}
                for i, e in enumerate(errs)]

    def test_all_within_limit_passes(self):
        s = AS.summarize(self._items([0.02, -0.05, 0.1, -0.11, 0.0, 0.03, -0.02, 0.01]))
        self.assertTrue(s['pass'])

    def test_early_subtitle_by_0_2_seconds_fails(self):
        s = AS.summarize(self._items([-0.2] * 8))
        self.assertFalse(s['pass'])
        self.assertEqual(s['over_0_12s'], 8)

    def test_late_subtitle_by_0_2_seconds_fails(self):
        s = AS.summarize(self._items([0.2] * 8))
        self.assertFalse(s['pass'])

    def test_one_bad_sentence_fails_the_run(self):
        errs = [0.0] * 7 + [-0.2]
        self.assertFalse(AS.summarize(self._items(errs))['pass'])

    def test_file_start_error_is_not_used_for_pass(self):
        """以檔案開頭計算的誤差很大，但以人聲起點計算合格：仍判通過（檔案開頭數字只供參考）。"""
        items = self._items([0.01] * 8)
        for x in items:
            x['err_file0'] = -0.3
        self.assertTrue(AS.summarize(items)['pass'])


if __name__ == '__main__':
    unittest.main()
