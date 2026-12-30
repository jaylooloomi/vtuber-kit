"""隨機操作測試（固定的一批種子）。大量種子與舊版對照用 random_ops.py 直接跑（見該檔開頭）。"""
import subprocess
import sys
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
# 在 cf9725c（這套規則之前的版本）上會失敗的種子：交還後壞掉沒人發現、第二次等待沒喚醒、賽後講倒數、賽後重打、重複喚醒；
# 以及開發途中抓到的：舊的重開回執把新的一場作廢
KNOWN = [28, 152, 204, 78, 183, 350, 163, 317, 5, 14, 56, 66, 585, 847, 1550, 3102, 4561]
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
