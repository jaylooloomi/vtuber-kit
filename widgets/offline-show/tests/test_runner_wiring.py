"""測試入口的接線：直接執行的測試檔要把它內部所有測試類別都跑到（不能被提早的 unittest.main() 擋住）。"""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


class TakeRunnerTests(unittest.TestCase):
    def test_python_tests_take_runs_every_class(self):
        p = subprocess.run([sys.executable, str(HERE / 'tests' / 'test_take.py'), '-v'],
                           capture_output=True, text=True, encoding='utf-8', timeout=120)
        out = p.stdout + p.stderr
        self.assertIn('TakeClearsQueuedSpeechTests', out, out[-800:])
        self.assertEqual(p.returncode, 0, out[-800:])


if __name__ == '__main__':
    unittest.main()
