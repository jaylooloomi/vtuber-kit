"""錄影的聲音設定（tools/rehearse.py）：回音消除、降噪、自動增益必須明確關閉，實際值不符就不算通過。
不啟動瀏覽器、不錄影，只測判斷函式與擷取腳本的內容。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import rehearse as RH  # noqa: E402

OFF = {'echoCancellation': False, 'noiseSuppression': False, 'autoGainControl': False}


class AudioSettingsTests(unittest.TestCase):
    def test_all_three_false_passes(self):
        self.assertIsNone(RH.audio_settings_problem(dict(OFF, channelCount=1, sampleRate=48000)))

    def test_any_true_fails_and_names_the_setting(self):
        for key in RH.AUDIO_OFF_KEYS:
            s = dict(OFF, **{key: True})
            msg = RH.audio_settings_problem(s)
            self.assertIsNotNone(msg, key)
            self.assertIn(key, msg)

    def test_missing_value_fails_not_passes(self):
        s = dict(OFF)
        del s['autoGainControl']
        self.assertIsNotNone(RH.audio_settings_problem(s))

    def test_none_value_fails(self):
        self.assertIsNotNone(RH.audio_settings_problem(dict(OFF, noiseSuppression=None)))

    def test_no_settings_object_fails(self):
        self.assertIsNotNone(RH.audio_settings_problem(None))
        self.assertIsNotNone(RH.audio_settings_problem('x'))

    def test_constraints_request_all_three_off(self):
        self.assertEqual(RH.AUDIO_CONSTRAINTS, OFF)

    def test_capture_script_requests_constraints_and_reads_settings_after_start(self):
        js = RH.CAPTURE_JS
        self.assertIn('audio: o.audio', js)   # 約束由 Python 傳入（瀏覽器裡沒有 AUDIO_CONSTRAINTS 這個名字）
        self.assertIn('suppressLocalAudioPlayback: true', js)
        self.assertIn('displaySurface', js)
        start = js.index('rec.start(1000)')
        read = js.index('getAudioTracks()[0].getSettings()')
        self.assertGreater(read, start, '聲音設定要在錄影開始後才讀')


if __name__ == '__main__':
    unittest.main()
