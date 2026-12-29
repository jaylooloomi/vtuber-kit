"""字幕與語音同步（web/subaudio.js + web/player.js）：用 node 跑假音訊環境的行為測試，
並檢查頁面載入順序、清除指令會取消等待中的字幕與語音、紀錄的 play／audible 分開。"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


class SubAudioBehaviourTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_behaviour_scenarios_pass(self):
        p = subprocess.run(['node', str(HERE / 'tests' / 'subaudio_scenario.js'), str(HERE / 'web' / 'subaudio.js')],
                           capture_output=True, text=True, encoding='utf-8', timeout=120)
        res = json.loads(p.stdout)
        failed = {k: v for k, v in res.items() if v != 'ok'}
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(failed, {}, failed)
        self.assertEqual(len(res), 15)


class SubAudioWiringTests(unittest.TestCase):
    def test_page_loads_module_before_player(self):
        html = (HERE / 'web' / 'index.html').read_text(encoding='utf-8')
        self.assertLess(html.index('subaudio.js'), html.index('player.js'))

    def test_server_serves_module(self):
        self.assertIn("'/subaudio.js': 'subaudio.js'", (HERE / 'server.py').read_text(encoding='utf-8'))

    def test_clear_subtitle_cancels_waiting_and_playing_speech(self):
        js = (HERE / 'web' / 'player.js').read_text(encoding='utf-8')
        i = js.index("case 'clear_subtitle'")
        self.assertIn('cutSpeech();', js[i:i + 200])
        self.assertIn('if (curVoice) { const h = curVoice; curVoice = null; if (SubAudio) SubAudio.cancel(h); }', js)

    def test_no_html_audio_path_left(self):
        js = (HERE / 'web' / 'player.js').read_text(encoding='utf-8')
        self.assertNotIn("new Audio(", js)
        self.assertNotIn("a.onplay", js)   # 舊的「onplay＝出聲」已移除

    def test_server_accepts_new_voice_phases(self):
        srv = (HERE / 'server.py').read_text(encoding='utf-8')
        self.assertIn("'play', 'audible'", srv)


if __name__ == '__main__':
    unittest.main()
