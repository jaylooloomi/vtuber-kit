"""測試入口的接線：直接執行的測試檔要把它內部所有測試類別都跑到。
1. 每個測試檔的 `if __name__ == '__main__'` 都必須是檔尾最後的區塊（後面不能再有測試類別，否則被提早的 unittest.main() 擋住）。
2. 直接執行 test_take.py 與 test_tree_monitor.py，要看到它們各自的測試類別。"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
MAIN = "if __name__ == '__main__':"


def late_main_problems(text):
    """回傳在 __main__ 區塊後面還有測試定義（class／def）的行號清單。"""
    lines = text.splitlines()
    idx = [i for i, l in enumerate(lines) if l.strip() == MAIN]
    if not idx:
        return []
    first = idx[0]
    return [i + 1 for i in range(first + 1, len(lines)) if re.match(r'(class |def |if __name__)', lines[i])]


class RunnerWiringTests(unittest.TestCase):
    def test_no_test_file_has_tests_after_main(self):
        bad = {}
        for f in sorted((HERE / 'tests').glob('test_*.py')):
            probs = late_main_problems(f.read_text(encoding='utf-8'))
            if probs:
                bad[f.name] = probs
        self.assertEqual(bad, {}, 'unittest.main() 之後還有測試，直接執行時跑不到')

    def test_main_block_appears_once_per_file(self):
        bad = {}
        for f in sorted((HERE / 'tests').glob('test_*.py')):
            n = sum(1 for l in f.read_text(encoding='utf-8').splitlines() if l.strip() == MAIN)
            if n > 1:
                bad[f.name] = n
        self.assertEqual(bad, {})


class DirectRunTests(unittest.TestCase):
    def _run(self, name, expect):
        p = subprocess.run([sys.executable, str(HERE / 'tests' / name), '-v'],
                           capture_output=True, text=True, encoding='utf-8', timeout=180)
        out = p.stdout + p.stderr
        for e in expect:
            self.assertIn(e, out, out[-800:])
        self.assertEqual(p.returncode, 0, out[-800:])

    def test_python_tests_take_runs_every_class(self):
        self._run('test_take.py', ['TakeClearsQueuedSpeechTests'])

    def test_python_tests_tree_monitor_runs_every_class(self):
        self._run('test_tree_monitor.py', ['RootPickTests'])


if __name__ == '__main__':
    unittest.main()
