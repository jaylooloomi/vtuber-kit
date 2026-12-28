"""影音校正的接線：標記只在彩排工具裡（播出頁沒有）；校正後的 mp4 真的把畫面對回聲音。"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tools'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import av_calib as AC  # noqa: E402
import rehearse as RH  # noqa: E402
from test_av_calib import synth, PRE, END, FPS, SR  # noqa: E402


class MarkerWiringTests(unittest.TestCase):
    def test_marker_is_only_in_recorder_not_in_show_page(self):
        for f in (HERE / 'web').glob('*'):
            if f.is_file():
                self.assertNotIn('MARK_JS', f.read_text(encoding='utf-8', errors='ignore'), f.name)
                self.assertNotIn('fixed;inset:0;background:#fff', f.read_text(encoding='utf-8', errors='ignore'), f.name)
        self.assertIn('MARK_JS', (HERE / 'tools' / 'rehearse.py').read_text(encoding='utf-8'))

    def test_marker_schedules_beep_without_extra_delay(self):
        self.assertIn('o.start(base + k * 0.4)', RH.MARK_JS)
        self.assertIn('ac.currentTime - base', RH.MARK_JS)   # 閃光跟著音訊時鐘
        self.assertNotIn('currentTime + 0.02', RH.MARK_JS)
        self.assertIn('const base = ac.currentTime;', RH.MARK_JS)


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), '需要 ffmpeg')
class ShiftDirectionTests(unittest.TestCase):
    """做一支畫面比聲音晚 0.15 秒的 webm，用 make_mp4 的校正（-0.15）轉成 mp4，再量：應該回到 0。"""

    def test_shift_brings_video_back_to_audio(self):
        d = 0.15
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            luma, ft, x = synth(d, PRE, END, dur=47.0)
            vid = np.broadcast_to(luma[:, None, None], (luma.size, AC.H, AC.W)).astype(np.uint8).tobytes()
            (td / 'v.raw').write_bytes(vid)
            (td / 'a.f32').write_bytes(x.astype(np.float32).tobytes())
            webm = td / 'rec.webm'
            r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{AC.W}x{AC.H}',
                                '-r', str(int(FPS)), '-i', str(td / 'v.raw'), '-f', 'f32le', '-ar', str(SR), '-ac', '1',
                                '-i', str(td / 'a.f32'), '-c:v', 'libvpx', '-b:v', '1M', '-c:a', 'libopus', '-shortest', str(webm)],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stderr)
            before = AC.measure_webm(webm, PRE, END, np.arange(int(47.0 * FPS)) / FPS)
            self.assertLess(abs(before['applied_shift_s'] - d), 0.02, before)
            mp4 = td / 'out.mp4'
            RH.make_mp4(webm, mp4, 0.0, 40.0, video_shift_s=-d)
            # 量成品 mp4 本身：閃光（畫面）與短音（聲音）都在 mp4 的時間軸上，預期偏差回到 0（容許半格 ≈ 0.01 秒，mp4 是 50 格/秒）
            luma = AC.decode_luma(mp4)
            ft_mp4 = np.arange(luma.size) / 50.0
            fl = AC.flash_onsets(luma, ft_mp4)
            env, env_t = AC.decode_audio_env(mp4)
            offs = AC.marker_offsets(PRE, fl, env, env_t)
            self.assertTrue(all(o is not None for o in offs), offs)
            for o in offs:
                self.assertLess(abs(o), 0.03, offs)   # 成品是 50 格/秒，閃光的量化誤差約 ±10 毫秒
            # 對照：沒有校正的 mp4，同樣的量法會得到約 0.15
            RH.make_mp4(webm, td / 'raw.mp4', 0.0, 40.0)
            luma0 = AC.decode_luma(td / 'raw.mp4')
            fl0 = AC.flash_onsets(luma0, np.arange(luma0.size) / 50.0)
            env0, env_t0 = AC.decode_audio_env(td / 'raw.mp4')
            offs0 = AC.marker_offsets(PRE, fl0, env0, env_t0)
            self.assertTrue(all(o is not None and abs(o - d) < 0.03 for o in offs0), offs0)

if __name__ == '__main__':
    unittest.main()
