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


def synth_noise_voice(seed, dur=8.0):
    """合成「語音」（平坦音量的寬頻噪音）：只在真正的位置相關，每段都能穩定定位，用來測多段規則的正反例。"""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    return (rng.normal(size=n) * 0.2).astype(np.float32)   # 音量平坦：遊戲聲是依平均音量放的，不會在安靜段蓋過語音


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
        other = synth_noise_voice(99, dur=8.0)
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


class SentenceRuleTests(unittest.TestCase):
    """可信規則：開頭法過 → onset_ok；開頭法未過但多段一致且完整性通過 → multiseg_ok；其餘 → unlocated。用替身定位結果檢查。"""

    def _run(self, onset, voice, integrity=(True, None, {})):
        saved = (AS.locate_onset, AS.locate_voice, AS.voice_integrity)
        AS.locate_onset = lambda a, r, g: (onset, 0.95 if onset is not None else 0.2)
        AS.locate_voice = lambda a, r, g: (voice, {'voiced': 5, 'passed': 4, 'reason': None if voice is not None else 'too_few_passed_segments'})
        AS.voice_integrity = lambda a, r, st: integrity
        try:
            return AS.locate_sentence(np.zeros(10, np.float32), np.zeros(10, np.float32), 0)
        finally:
            AS.locate_onset, AS.locate_voice, AS.voice_integrity = saved

    def test_onset_ok_is_trusted_even_if_multiseg_disagrees(self):
        pos, case, info = self._run(1000, 1000 + int(0.5 * SR))
        self.assertEqual((pos, case), (1000, 'onset_ok'))
        self.assertEqual(info['voice_check']['methods_diff_s'], 0.5)

    def test_onset_failed_but_multiseg_consistent_and_clean_is_trusted(self):
        pos, case, _ = self._run(None, 777)
        self.assertEqual((pos, case), (777, 'multiseg_ok'))

    def test_onset_failed_and_multiseg_conflict_is_unlocated(self):
        pos, case, _ = self._run(None, 777, integrity=(False, 'voice_conflict', {'conflicts': 2}))
        self.assertIsNone(pos)
        self.assertEqual(case, 'unlocated')

    def test_onset_failed_and_missing_segments_is_unlocated(self):
        pos, case, _ = self._run(None, 777, integrity=(False, 'voice_missing', {'missing': 2}))
        self.assertEqual((pos, case), (None, 'unlocated'))

    def test_onset_failed_and_multiseg_failed_is_unlocated(self):
        pos, case, _ = self._run(None, None)
        self.assertEqual((pos, case), (None, 'unlocated'))

    def test_integrity_failure_is_flagged_for_qa_not_decided(self):
        pos, case, info = self._run(1000, 1000, integrity=(False, 'voice_conflict', {'conflicts': 2}))
        self.assertEqual((pos, case), (1000, 'onset_ok'))
        self.assertFalse(info['voice_check']['integrity_ok'])

    def test_no_method_option_or_old_path_left(self):
        self.assertFalse(hasattr(AS, 'locate_audio_onset_only'))
        self.assertNotIn('method', AS.measure.__code__.co_varnames)


class SentenceNegativeTests(unittest.TestCase):
    """用合成聲音檢查：開頭缺一段、放成另一句 → 不可判可信；整句延後 → 位置跟著延後（同步誤差由 summarize 判不通過）。"""

    def setUp(self):
        self.voice = synth_noise_voice(1, dur=8.0)   # 噪音型語音：每段只在真正位置相關，段數多、不卡在 60% 門檻上
        self.D = 6.0
        self.total = int((self.D + 8.0 + 3.0) * SR)
        self.guess = int(round((self.D + 0.2) * SR))
        self.game = synth_game(2)

    def test_opening_missing_is_not_trusted(self):
        v = self.voice.copy()
        v[:int(1.0 * SR)] = 0            # 開頭 1 秒沒有出現在錄影裡
        cap = mix(v, self.game, self.D, self.total)
        pos, case, _ = AS.locate_sentence(cap, self.voice, self.guess)
        self.assertEqual(case, 'unlocated')
        self.assertIsNone(pos)

    def test_different_sentence_is_not_trusted(self):
        other = synth_noise_voice(99, dur=8.0)
        cap = mix(other, self.game, self.D, self.total)
        pos, case, _ = AS.locate_sentence(cap, self.voice, self.guess)
        self.assertEqual(case, 'unlocated')

    def test_opening_overlapped_by_loud_sound_is_trusted_at_true_position(self):
        cap = mix(self.voice, self.game, self.D, self.total)
        rng = np.random.default_rng(5)
        s = int(round(self.D * SR))
        burst = rng.normal(size=int(0.5 * SR)).astype(np.float32) * float(np.sqrt(np.mean(self.voice ** 2))) * 2
        cap[s:s + burst.size] += burst
        pos, case, _ = AS.locate_sentence(cap, self.voice, self.guess)
        self.assertEqual(case, 'multiseg_ok')
        self.assertLess(abs(pos - s), int(0.005 * SR))

    def test_whole_sentence_delayed_is_located_late(self):
        cap = mix(self.voice, self.game, self.D + 0.3, self.total)
        pos, case, _ = AS.locate_sentence(cap, self.voice, self.guess)
        self.assertIn(case, ('onset_ok', 'multiseg_ok'))
        self.assertLess(abs(pos - int(round((self.D + 0.3) * SR))), int(0.005 * SR))


class IntegrityTests(unittest.TestCase):
    """語音完整性：錯位（有段 NCC≥0.9 但位置差 >20 ms）與缺段（有聲段能量低於該句音量推算的一半）。"""

    def setUp(self):
        self.voice = synth_voice(1)
        self.game = synth_game(2)
        self.D = 6.0
        self.total = int((self.D + 4.0 + 3.0) * SR)
        self.s = int(round(self.D * SR))

    def test_clean_passes(self):
        cap = mix(self.voice, self.game, self.D, self.total)
        ok, why, _ = AS.voice_integrity(cap, self.voice, self.s)
        self.assertTrue(ok, why)

    def test_second_half_shifted_is_conflict(self):
        half = self.voice.size // 2
        cap = np.zeros(self.total, np.float32)
        cap[self.s:self.s + half] += self.voice[:half]
        s2 = self.s + half + int(0.1 * SR)
        cap[s2:s2 + self.voice.size - half] += self.voice[half:]
        ok, why, _ = AS.voice_integrity(cap, self.voice, self.s)
        self.assertFalse(ok)
        self.assertEqual(why, 'voice_conflict')

    def test_zeroed_segments_are_missing(self):
        v = self.voice.copy()
        seg = int(0.25 * SR)
        for off in range(0, v.size - seg + 1, int(0.5 * SR))[::2]:
            v[off:off + seg] = 0
        cap = mix(v, self.game, self.D, self.total)
        ok, why, _ = AS.voice_integrity(cap, self.voice, self.s)
        self.assertFalse(ok)
        self.assertEqual(why, 'voice_missing')

    def test_volume_wobble_is_not_missing(self):
        t = np.arange(self.voice.size) / SR
        wobbled = (self.voice * 10 ** ((-0.5 + 3.5 * np.sin(2 * np.pi * t / 3.0)) / 20)).astype(np.float32)
        cap = mix(wobbled, self.game, self.D, self.total)
        ok, why, _ = AS.voice_integrity(cap, self.voice, self.s)
        self.assertTrue(ok, why)


if __name__ == '__main__':
    unittest.main()
