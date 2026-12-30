"""彩排工具的修正（tools/rehearse.py、tools/showlog.py）：
1. 語音缺檔（只記 error、從來沒有 audible）要進 voice_lines_failed；全部缺檔就失敗（結束碼 1），只缺幾句要列出檔名。
2. show.jsonl 有壞行時跳過，數量寫進結果，不整場失敗。
"""
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import rehearse as RH  # noqa: E402
from showlog import read_show_log  # noqa: E402

OK_FLOW = []


def v(name, phase, ms):
    return {'kind': 'voice', 'name': name, 'phase': phase, 'client_ms': ms}


class VoiceMissingTests(unittest.TestCase):
    def test_missing_file_only_logs_error_and_is_reported_failed(self):
        # 缺檔的句子：伺服器只記到 error（不會有 play、audible），不可以被略過
        logs = [v('a.mp3', 'error', 1000), v('b.mp3', 'error', 2000)]
        rows, failed = RH.voice_timeline(logs, lambda ms: ms / 1000, 0.0)
        self.assertEqual(rows, [])
        self.assertEqual([f['name'] for f in failed], ['a.mp3', 'b.mp3'])

    def test_partial_missing_lists_the_names(self):
        logs = [v('a.mp3', 'error', 1000),
                v('b.mp3', 'audible', 2000), v('b.mp3', 'cut', 2500),
                v('c.mp3', 'blocked', 3000)]
        rows, failed = RH.voice_timeline(logs, lambda ms: ms / 1000, 0.0)
        self.assertEqual([r['name'] for r in rows], ['b.mp3'])
        self.assertEqual({f['name'] for f in failed}, {'a.mp3', 'c.mp3'})

    def subs(self, logs):
        with unittest.mock.patch.object(RH, 'mp3_seconds', lambda p: 1.5):
            rows, _ = RH.voice_timeline(logs, lambda ms: ms / 1000, 0.0)
        return [(r['start_s'], r['sub_s'], r['gap_s']) for r in rows]

    def test_caption_time_is_found_after_audible(self):
        # 新版播出頁：play → audible → sub → end
        self.assertEqual(self.subs([v('a.mp3', 'play', 1000), v('a.mp3', 'audible', 1050), v('b.mp3', 'sub', 1040), v('a.mp3', 'sub', 1033),
                                    v('a.mp3', 'end', 2600)]), [(1.05, 1.033, 0.017)])

    def test_caption_time_before_start_in_old_records(self):
        self.assertEqual(self.subs([v('a.mp3', 'sub', 600), v('a.mp3', 'start', 1000), v('a.mp3', 'end', 2500)]), [(1.0, 0.6, 0.4)])

    def test_same_file_twice_never_takes_the_other_ones_caption(self):
        one = lambda t, sub: [v('a.mp3', 'audible', t)] + ([v('a.mp3', 'sub', t - 10)] if sub else []) + [v('a.mp3', 'end', t + 1500)]
        self.assertEqual([x[1] for x in self.subs(one(1000, True) + one(5000, True))], [0.99, 4.99])
        self.assertEqual([x[1] for x in self.subs(one(1000, True) + one(5000, False))], [0.99, None])
        self.assertEqual([x[1] for x in self.subs(one(1000, False) + one(5000, True))], [None, 4.99])
        old = lambda t, sub: ([v('a.mp3', 'sub', t - 10)] if sub else []) + [v('a.mp3', 'start', t), v('a.mp3', 'cut', t + 900)]
        self.assertEqual([x[1] for x in self.subs(old(1000, False) + old(5000, True))], [None, 4.99])
        self.assertEqual([x[1] for x in self.subs(old(1000, True) + old(5000, False))], [0.99, None])

    def test_all_missing_is_failed_run_status(self):
        res = {'mp4': 'x.mp4', 'voice_lines_played': 0,
               'voice_lines_failed': [{'name': 'a.mp3', 'phase': 'error'}]}
        self.assertEqual(RH.run_status(res, OK_FLOW, no_capture=False), 'failed')
        self.assertEqual(RH.exit_code('failed'), 1)

    def test_partial_missing_stays_ok_but_listed(self):
        res = {'mp4': 'x.mp4', 'voice_lines_played': 2,
               'voice_lines_failed': [{'name': 'a.mp3', 'phase': 'error'}]}
        self.assertEqual(RH.run_status(res, OK_FLOW, no_capture=False), 'ok')


class ShowLogTests(unittest.TestCase):
    def test_bad_lines_are_skipped_and_counted(self):
        d = Path(tempfile.mkdtemp())
        p = d / 'show.jsonl'
        p.write_text('{"kind":"a","t":1}\n{"kind":"b",\n\n{"kind":"c","t":3}\nnot json\n', encoding='utf-8')
        recs, bad = read_show_log(p)
        self.assertEqual([r['kind'] for r in recs], ['a', 'c'])
        self.assertEqual(bad, 2)

    def test_non_object_lines_count_as_bad(self):
        d = Path(tempfile.mkdtemp())
        p = d / 'show.jsonl'
        p.write_text('null\n{}\n5\n[1,2]\n{"kind":"ok","t":1}\n', encoding='utf-8')
        recs, bad = read_show_log(p)
        self.assertEqual([r['kind'] for r in recs], ['ok'])   # {} 缺少 kind，也算壞行（收尾會用 x['kind']）
        self.assertEqual(bad, 4)

    def test_clean_log_has_zero_bad_lines(self):
        d = Path(tempfile.mkdtemp())
        p = d / 'show.jsonl'
        p.write_text(json.dumps({'kind': 'x'}) + '\n', encoding='utf-8')
        recs, bad = read_show_log(p)
        self.assertEqual(len(recs), 1)
        self.assertEqual(bad, 0)


if __name__ == '__main__':
    unittest.main()
