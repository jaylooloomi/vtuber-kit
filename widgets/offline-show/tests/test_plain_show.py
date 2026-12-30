"""沒有導播接手的演出，送給播出頁的指令（內容、順序、時刻）不可以改變。
plain_show_expected.json 是用提交 cf9725c 的引擎跑出來的（每組：指令筆數、內容雜湊）；
種子 4、8、26、31、48、52 在倒數優先之後重新產生：提問或遊戲事件撞上剩十秒，倒數提前、其他句子讓位；其餘 54 組（含完全順利的）沒有變。之後開賽指令多帶場次編號（match）、倒數那句多帶第幾場的倒數（countdown），比對前拿掉並另外檢查。
要刻意改變演出時才重新產生，並在提交訊息寫清楚改了什麼；逐筆找不同用 plain_show.py 兩版各跑一次。"""
import hashlib
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
sys.path.insert(0, str(HERE))
import plain_show  # noqa: E402
from show import engine as E  # noqa: E402


class PlainShowTests(unittest.TestCase):
    def test_directives_are_identical_without_a_director(self):
        want = json.loads((HERE / 'tests' / 'plain_show_expected.json').read_text(encoding='utf-8'))
        self.assertEqual(len(want), 60)
        for k, v in want.items():
            got = plain_show.play(E, int(k))['got']
            nos = [d.pop('match') for _, d in got if d['kind'] == 'start_match']     # 多出來的欄位：第幾場
            cd = [(d['text'][4:-1], d.pop('countdown')) for _, d in got if 'countdown' in d]   # 多出來的欄位：這是第幾場的倒數
            self.assertTrue(all(c in ('T1', 'T2') and 1 <= n <= len(nos) for c, n in cd), (k, cd))
            self.assertEqual(nos, list(range(1, len(nos) + 1)), f'種子 {k}')
            sha = hashlib.sha256(json.dumps(got, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
            self.assertEqual([len(got), sha], v, f'種子 {k}')
            self.assertTrue(all(not {'game', 'title'} & set(d) for _, d in got), '沒接手就不帶標題與露出遊戲')


if __name__ == '__main__':
    unittest.main()
