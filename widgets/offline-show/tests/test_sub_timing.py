"""播出頁的字幕要等聲音真的開始（playing）才出現；沒聲音、被擋、逾時都要照樣顯示。需要 Node.js。"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which('node'), '需要 Node.js')
class SubAfterVoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(['node', str(HERE / 'tests' / 'sub_scenario.js'), str(HERE / 'web' / 'player.js')],
                           capture_output=True, text=True, encoding='utf-8', timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.r = json.loads(r.stdout)

    def test_caption_waits_for_playing(self):
        d = self.r['delayed']
        self.assertFalse(d['before'])
        self.assertTrue(d['after'])
        self.assertEqual(d['text'], '一')
        sub = [t for p, t in d['phases'] if p == 'sub']
        start = [t for p, t in d['phases'] if p == 'start']
        self.assertEqual(sub, start)          # 字幕和聲音開始記在同一刻
        self.assertGreaterEqual(sub[0], 399)

    def test_blocked_voice_still_shows_caption(self):
        self.assertTrue(self.r['blocked']['on'])
        self.assertIn('blocked', [p for p, _ in self.r['blocked']['phases']])

    def test_no_voice_shows_caption_at_once(self):
        self.assertTrue(self.r['novoice']['on'])
        self.assertEqual(self.r['novoice']['text'], '三')

    def test_caption_shown_after_wait_limit(self):
        self.assertFalse(self.r['timeout']['before'])
        self.assertTrue(self.r['timeout']['after'])

    def test_cleared_line_never_appears(self):
        self.assertFalse(self.r['cleared']['on'])

    def test_queued_line_waits_for_previous_voice(self):
        q = self.r['queue']
        self.assertEqual((q['first'], q['mid'], q['last']), ('A', 'A', 'B'))


if __name__ == '__main__':
    unittest.main()
