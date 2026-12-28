"""多段一致定位（tools/av_sync.py 的 locate_voice）：合成語音與合成遊戲聲音，已知偏移。
正例要判可信且位置準確；反例（錯的語音、缺段、靜音、只有遊戲聲、兩段位置不一致）都必須判不可信。
門檻 NCC 0.9、0.12 秒維持不變（這裡也檢查數字沒有被改）。"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import av_sync as AS  # noqa: E402

SR = AS.SR


def synth_voice(seed, dur=4.0):
    """合成「語音」：每 0.25 秒換一個音高的諧波音，帶起伏的音量包絡，每段都不同，位置才能分辨。"""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    out = np.zeros(n)
    t = np.arange(n) / SR
    seg = int(0.25 * SR)
    for i in range(0, n, seg):
        f0 = rng.uniform(120, 260)
        tt = t[i:i + seg]
        tone = sum(np.sin(2 * np.pi * f0 * k * tt) / k for k in range(1, 8))
        out[i:i + seg] = tone[: out[i:i + seg].size]
    env = 0.5 + 0.5 * np.sin(2 * np.pi * t / 0.9)
    return (out * env * 0.2).astype(np.float32)


def synth_game(seed, dur=20.0):
    """合成「遊戲聲音」：低頻持續音（像環境音）加一個短促的 640 Hz 音效。"""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    g = 0.05 * (np.sin(2 * np.pi * 55 * t) + np.sin(2 * np.pi * 82.4 * t) + np.sin(2 * np.pi * 110 * t))
    g += 0.02 * rng.normal(size=n)
    blip = np.exp(-np.arange(int(0.07 * SR)) / (0.02 * SR)) * np.sin(2 * np.pi * 640 * np.arange(int(0.07 * SR)) / SR)
    g[int(3.2 * SR):int(3.2 * SR) + blip.size] += 0.3 * blip
    return g.astype(np.float32)


def mix(voice, game, D, total, game_db=-9.0):
    cap = np.zeros(total, np.float32)
    s = int(round(D * SR))
    n = min(voice.size, total - s)
    cap[s:s + n] += voice[:n]
    gg = game[:total] * (np.sqrt(np.mean(voice ** 2)) * 10 ** (game_db / 20) / np.sqrt(np.mean(game[:total] ** 2)))
    cap[:gg.size] += gg.astype(np.float32)
    return cap


class VoiceLocatorTests(unittest.TestCase):
    def setUp(self):
        self.voice = synth_voice(1)
        self.game = synth_game(2)
        self.D = 6.0
        self.total = int((self.D + 4.0 + 3.0) * SR)
        self.guess = int(round((self.D + 0.2) * SR))

    def test_thresholds_unchanged(self):
        self.assertEqual(AS.NCC_MIN, 0.9)
        self.assertEqual(AS.PASS_S, 0.12)

    def test_clean_voice_with_game_sound_is_located_and_trusted(self):
        cap = mix(self.voice, self.game, self.D, self.total)
        pos, info = AS.locate_voice(cap, self.voice, self.guess)
        self.assertIsNotNone(pos, info)
        self.assertLess(abs(pos / SR - self.D), 0.002)
        self.assertGreaterEqual(info['passed'], 3)

    def test_wrong_voice_is_untrusted(self):
        other = synth_voice(99)
        cap = mix(other, self.game, self.D, self.total)
        pos, info = AS.locate_voice(cap, self.voice, self.guess)
        self.assertIsNone(pos, info)

    def test_missing_segments_are_untrusted(self):
        v = self.voice.copy()
        seg = int(0.25 * SR)
        for off in range(0, v.size - seg + 1, int(0.5 * SR))[::2]:   # 約一半的段被靜音
            v[off:off + seg] = 0
        cap = mix(v, self.game, self.D, self.total)
        pos, info = AS.locate_voice(cap, self.voice, self.guess)
        self.assertIsNone(pos, info)

    def test_silence_is_untrusted(self):
        cap = np.zeros(self.total, np.float32)
        pos, info = AS.locate_voice(cap, self.voice, self.guess)
        self.assertIsNone(pos)

    def test_game_sound_only_is_untrusted(self):
        cap = np.zeros(self.total, np.float32)
        cap[:self.game.size] += self.game[:self.total] * 0.5
        pos, info = AS.locate_voice(cap, self.voice, self.guess)
        self.assertIsNone(pos, info)

    def test_positions_disagreeing_between_segments_are_untrusted(self):
        half = self.voice.size // 2
        cap = np.zeros(self.total, np.float32)
        s = int(round(self.D * SR))
        cap[s:s + half] += self.voice[:half]
        s2 = s + half + int(0.1 * SR)                # 後半段晚 0.1 秒
        cap[s2:s2 + self.voice.size - half] += self.voice[half:]
        cap += 0.001 * self.game[:self.total]
        pos, info = AS.locate_voice(cap, self.voice, self.guess)
        self.assertIsNone(pos, info)
        self.assertIn(info['reason'], ('segment_positions_disagree', 'too_few_passed_segments', 'too_many_segments_missing'))

    def test_empty_reference_is_untrusted(self):
        pos, info = AS.locate_voice(np.zeros(self.total, np.float32), np.zeros(0, np.float32), self.guess)
        self.assertIsNone(pos)


if __name__ == '__main__':
    unittest.main()
