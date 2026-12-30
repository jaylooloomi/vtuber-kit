"""隨機操作測試（固定的一批種子）。大量種子與舊版對照用 random_ops.py 直接跑（見該檔開頭）。"""
import subprocess
import sys
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
# 在舊版上會失敗的種子（加入比賽中多次提問、剩十秒前停住之後重新挑過；400 以下的本來就在固定那批裡）。
# 214d94d：倒數太晚、賽後才講、沒講也沒紀錄、提問沒有下文。d62b4f0：好好的比賽被判卡住、上一場的倒數或賽果算到新的一場。
# cf9725c：交還後沒人看顧、重複或漏掉喚醒、賽後重打、賽後講倒數
KNOWN = ([8, 10, 12, 18, 19, 28, 53] + [76, 108, 111, 140, 493, 501, 505, 676, 681, 715, 1115, 1163, 1271, 1355, 1369]
         + [3, 6, 29, 98, 99, 222, 454, 502, 556, 612, 723, 954])
PARTS = 4
EACH = 100


class RandomOpsTests(unittest.TestCase):
    def test_fixed_seeds_keep_every_rule(self):
        jobs = [(i * EACH, EACH) for i in range(PARTS)] + [(s, 1) for s in KNOWN if s >= PARTS * EACH]
        ps = [subprocess.Popen([sys.executable, '-X', 'utf8', str(HERE / 'tests' / 'random_ops.py'), str(HERE), str(a), str(n)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8') for a, n in jobs]
        total, bad = 0, []
        for p in ps:
            out, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err[-2000:])
            d = json.loads(out)
            total += sum(d['ends'].values()); bad += d['bad']
        self.assertEqual(bad[:3], [], f'{len(bad)} 組不合格')
        self.assertEqual(total, sum(n for _, n in jobs))


if __name__ == '__main__':
    unittest.main()
