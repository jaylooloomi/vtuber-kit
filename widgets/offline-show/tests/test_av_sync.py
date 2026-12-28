"""音字同步量測（tools/av_sync.py）的通過規則與聲音定位防護：
未配對一律判未過、超出 0.12 秒判未過、低於 NCC 門檻的定位不採用、零能量不做定位。不需要影片。"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import av_sync as AS  # noqa: E402


def ok_item(i, err=0.02, ncc=0.99):
    return {'name': f'{i}.mp3', 'start_s': float(i), 'A': 1.0, 'S': 1.0 + err, 'err': err, 'ncc': ncc,
            'match_frames_in_window': 3, 'status': 'ok'}


class SummarizeTests(unittest.TestCase):
    def test_all_within_and_matched_passes(self):
        s = AS.summarize([ok_item(i) for i in range(10)])
        self.assertTrue(s['pass'])
        self.assertEqual(s['unmatched'], 0)

    def test_one_over_limit_fails(self):
        items = [ok_item(i) for i in range(10)]
        items[3]['err'] = 0.13
        s = AS.summarize(items)
        self.assertFalse(s['pass'])
        self.assertEqual(s['over_0_12s'], 1)

    def test_any_unmatched_fails_and_is_listed(self):
        items = [ok_item(i) for i in range(10)]
        items.append({'name': 'x.mp3', 'status': 'no_subtitle_frame'})
        items.append({'name': 'y.mp3', 'status': 'voice_failed', 'phase': 'no_end'})
        s = AS.summarize(items)
        self.assertFalse(s['pass'])
        self.assertEqual(s['unmatched'], 2)
        self.assertEqual(s['unmatched_reasons'], {'no_subtitle_frame': 1, 'voice_failed': 1})

    def test_low_confidence_counts_as_unmatched(self):
        items = [ok_item(i) for i in range(10)]
        items.append({'name': 'z.mp3', 'status': 'low_audio_confidence', 'ncc': 0.5})
        self.assertFalse(AS.summarize(items)['pass'])

    def test_too_few_sentences_fails(self):
        self.assertFalse(AS.summarize([ok_item(i) for i in range(5)])['pass'])

    def test_excluded_cut_is_reported_not_counted(self):
        s = AS.summarize([ok_item(i) for i in range(10)], excluded_cut=2)
        self.assertTrue(s['pass'])
        self.assertEqual(s['excluded_cut'], 2)
        self.assertEqual(s['expected'], 10)


class LocateTests(unittest.TestCase):
    def test_zero_energy_segment_is_not_located(self):
        audio = np.random.default_rng(0).normal(0, 0.1, 16000 * 5).astype(np.float32)
        idx, ncc = AS.locate_audio(audio, np.zeros(8000, np.float32), 16000)
        self.assertIsNone(idx)

    def test_silent_window_gives_zero_not_nan(self):
        seg = np.sin(np.linspace(0, 40, 8000)).astype(np.float32)
        audio = np.zeros(16000 * 5, np.float32)
        idx, ncc = AS.locate_audio(audio, seg, 16000)
        self.assertEqual(ncc, 0.0)
        self.assertFalse(np.isnan(ncc))

    def test_empty_segment_is_not_located_and_gives_no_nan(self):
        audio = np.random.default_rng(2).normal(0, 0.1, 16000 * 5).astype(np.float32)
        idx, ncc = AS.locate_audio(audio, np.zeros(0, np.float32), 16000)
        self.assertIsNone(idx)
        self.assertEqual(ncc, 0.0)

    def test_ffmpeg_wait_timeout_is_reported_not_hung(self):
        import io
        from unittest import mock

        class FakeProc:
            stdout = io.BytesIO(b'')
            killed = False

            def wait(self, timeout=None):
                if timeout is not None:
                    raise AS.subprocess.TimeoutExpired('ffmpeg', timeout)
                return -9

            def kill(self):
                self.killed = True

        fake = FakeProc()
        with mock.patch.object(AS.subprocess, 'Popen', return_value=fake):
            with self.assertRaises(RuntimeError) as cm:
                AS.box_frames(Path('x.mp4'))
        self.assertIn('逾時', str(cm.exception))
        self.assertTrue(fake.killed)

    def test_planted_segment_is_found_with_high_ncc(self):
        rng = np.random.default_rng(1)
        audio = rng.normal(0, 0.05, 16000 * 5).astype(np.float32)
        seg = np.sin(np.linspace(0, 60, 8000)).astype(np.float32) * 0.5
        audio[30000:30000 + seg.size] += seg
        idx, ncc = AS.locate_audio(audio, seg, 30000)
        self.assertEqual(idx, 30000)
        self.assertGreaterEqual(ncc, AS.NCC_MIN)


if __name__ == '__main__':
    unittest.main()
