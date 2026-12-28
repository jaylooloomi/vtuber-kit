"""語音檔裁切（tools/voice_trim.py）：開頭靜音被裁到人聲起點前 PRE_S 秒，原檔不動，秒數跟著更新。
用 ffmpeg 產生合成的 mp3（開頭 0.2 秒靜音），沒有 ffmpeg 時略過。"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import voice_trim as VT  # noqa: E402

HAS_FFMPEG = shutil.which(VT.FFMPEG) is not None


def make_mp3(path, lead_s=0.2, dur_s=1.5, sr=24000):
    n_lead = int(lead_s * sr)
    t = np.arange(int(dur_s * sr)) / sr
    tone = 0.5 * np.sin(2 * np.pi * 220 * t) * np.exp(-t * 1.5)
    pcm = np.concatenate([np.zeros(n_lead), tone]).astype('<f4')
    p = subprocess.run([VT.FFMPEG, '-v', 'error', '-y', '-f', 'f32le', '-ar', str(sr), '-ac', '1', '-i', '-',
                        '-b:a', '48k', str(path)], input=pcm.tobytes(), capture_output=True)
    assert p.returncode == 0, p.stderr


@unittest.skipUnless(HAS_FFMPEG, '需要 ffmpeg')
class TrimTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.src = self.tmp / 'voice'
        self.dst = self.tmp / 'voice-ready'
        self.src.mkdir()
        make_mp3(self.src / 'a.mp3', lead_s=0.2)
        self.manifest = {'台詞A': {'file': 'a.mp3', 'sec': 1.7}}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_onset_is_measured_by_five_percent_of_peak(self):
        x = VT.decode_mono(self.src / 'a.mp3')
        self.assertAlmostEqual(VT.onset_seconds(x), 0.2, delta=0.01)

    def test_trimmed_file_starts_within_pre_seconds_of_onset(self):
        out = VT.trim_dir(self.src, self.dst, self.manifest)
        x = VT.decode_mono(self.dst / 'a.mp3')
        self.assertLess(abs(VT.onset_seconds(x) - VT.PRE_S), 0.01)
        self.assertLess(abs(out['台詞A']['sec'] - 1.5 - VT.PRE_S), 0.05)

    def test_lead_is_60_to_80_ms(self):
        self.assertTrue(0.06 <= VT.PRE_S <= 0.08)

    def test_manifest_records_onset_inside_trimmed_file(self):
        out = VT.trim_dir(self.src, self.dst, self.manifest)
        x = VT.decode_mono(self.dst / 'a.mp3')
        self.assertAlmostEqual(out['台詞A']['onset_s'], VT.onset_seconds(x), delta=0.005)
        self.assertAlmostEqual(out['台詞A']['onset_s'], VT.PRE_S, delta=0.01)

    def test_manifest_seconds_are_updated_to_trimmed_length(self):
        out = VT.trim_dir(self.src, self.dst, self.manifest)
        self.assertLess(out['台詞A']['sec'], 1.7 - 0.1)
        saved = json.loads((self.dst / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['台詞A']['sec'], out['台詞A']['sec'])

    def test_original_file_is_not_touched(self):
        before = (self.src / 'a.mp3').read_bytes()
        VT.trim_dir(self.src, self.dst, self.manifest)
        self.assertEqual((self.src / 'a.mp3').read_bytes(), before)
        self.assertFalse((self.src / 'manifest.json').exists())

    def test_silent_file_is_refused(self):
        silent = self.src / 's.mp3'
        make_mp3(silent, lead_s=0.0, dur_s=0.0)
        with self.assertRaises(RuntimeError):
            VT.trim_file(silent, self.dst / 's.mp3')


if __name__ == '__main__':
    unittest.main()
