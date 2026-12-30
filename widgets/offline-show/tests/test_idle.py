"""備援待機台詞輪播測試：假時鐘、假導播、合成台詞。不啟動瀏覽器、不呼叫真模型。

規則：F1、F2 之後（等導播時）才輪播；12 句都播過一輪前不重複；每句語音結束後隔 3～5 秒；
take／release／stop 要立刻切掉正在播的待機台詞；腳本沒有這個欄位時行為不變；欄位錯誤要擋下並指出欄位名稱。
"""
import copy
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from show import script as S  # noqa: E402
from show.engine import VOICE_GAP_S  # noqa: E402
from test_engine import Harness, cmd, EXAMPLE  # noqa: E402

POOL = [{'line': f'合成待機{i}', 'mood': 'calm'} for i in range(12)]


def with_idle(pool=POOL):
    d = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    d['sudden']['game_stall']['idle'] = copy.deepcopy(pool)
    return d


class IdleRunner:
    """把 Harness 包成「看見新字幕就記下來」的工具。"""

    def __init__(self, script):
        self.h = Harness(script=script, wake_timeout=10000)   # 放寬放棄等待，才能測多輪輪播
        self.h.show.start()
        self.h.show._enter_wait(self.h.clock(), 'stall', event='test-stall')
        self.after = 0
        self.seen = []          # (時間, 文字, idle_next, speaking_until)

    def run(self, seconds):
        n = int(round(seconds / 0.1))
        for _ in range(n):
            self.h.step(0.1)
            for d in self.h.show.next_directives(self.after):
                self.after = max(self.after, d['seq'])
                if d['kind'] == 'subtitle':
                    self.seen.append((self.h.clock(), d['text'], d['duration'], self.h.show.idle_next))

    def idle_texts(self):
        return [t for (_, t, _, _) in self.seen]

    def kinds_after(self, seq):
        return [d['kind'] for d in self.h.show.next_directives(seq)]


def idle_count(r):
    """待機台詞（候選池）已播出的句數；接手後節目自己的字幕不算。"""
    pool = {p['line'] for p in POOL}
    return sum(1 for t in r.idle_texts() if t in pool)


class IdleRotationTests(unittest.TestCase):
    def test_rotation_plays_every_line_once_per_cycle_and_never_repeats_back_to_back(self):
        r = IdleRunner(with_idle())
        r.run(230)                            # 每句約 8 秒，230 秒約 28 句，跨過第一輪並進入第二輪
        texts = r.idle_texts()
        self.assertGreaterEqual(len(texts), 24)
        pool = {p['line'] for p in POOL}
        self.assertEqual(set(texts[:12]), pool)                  # 第一輪 12 句各一次
        self.assertEqual(set(texts[12:24]), pool)                # 第二輪也是 12 句各一次
        for a, b in zip(texts, texts[1:]):
            self.assertNotEqual(a, b)                            # 不連續重複（含跨輪）

    def test_idle_only_starts_after_waiting_for_director_not_before(self):
        d = with_idle()
        h = Harness(script=d)
        h.show.start()
        h.step(2)
        self.assertEqual(h.show.idle_on, False)
        self.assertEqual([t for t in h.texts() if t.startswith('合成待機')], [])

    def test_gap_between_idle_lines_is_3_to_5_seconds(self):
        r = IdleRunner(with_idle())
        r.run(90)
        self.assertGreaterEqual(len(r.seen), 4)
        for (t_prev, _, dur_prev, next_at), (t_next, _, _, _) in zip(r.seen, r.seen[1:]):
            # 下一句的時間 − 上一句語音結束的時間（字幕 duration 含 VOICE_GAP_S）
            audio_end = t_prev + dur_prev - VOICE_GAP_S
            gap = t_next - audio_end
            self.assertGreaterEqual(gap, 3.0 - 0.15, gap)   # 允許一格（0.1 秒）的取樣誤差
            self.assertLessEqual(gap, 5.0 + 0.15, gap)

    def test_take_cuts_idle_line_immediately_and_nothing_follows(self):
        r = IdleRunner(with_idle())
        r.run(10)
        self.assertTrue(r.seen)
        seq_before = r.after
        res = r.h.show.command(cmd('take', by='director', ttl=60))
        self.assertEqual(res['status'], 'done')                  # 接手不被待機台詞拖慢
        kinds = r.kinds_after(seq_before)
        self.assertIn('clear_subtitle', kinds)                   # 立刻切掉正在播的台詞
        n_at_take = len(r.seen)
        r.run(15)
        self.assertEqual(len(r.seen), n_at_take)                 # 接手後不再有待機台詞
        self.assertFalse(r.h.show.idle_on)

    def test_stop_during_rotation_clears_subtitle_immediately(self):
        # 待機輪播進行中（等導播時）直接 stop：stop 不需要 lease，回傳 done、字幕立刻清除、之後不再有待機台詞
        r = IdleRunner(with_idle())
        r.run(12)                                            # 每句之間隔 3～5 秒，這時輪播一定在進行
        self.assertTrue(r.h.show.idle_on, '測試前輪播應該正在進行')
        seq_before = r.after
        n_before = idle_count(r)
        res = r.h.show.command(cmd('stop', by='director'))
        self.assertEqual(res['status'], 'done', f'stop 回傳：{res}')
        self.assertIn('clear_subtitle', r.kinds_after(seq_before), 'stop 沒有立刻清除字幕')
        self.assertFalse(r.h.show.idle_on)
        r.run(15)
        self.assertEqual(idle_count(r), n_before)

    def test_release_after_take_never_brings_idle_lines_back(self):
        # 接手時輪播已停；release（需要 lease）回傳 done，之後也不會再出現待機台詞
        r = IdleRunner(with_idle())
        r.run(8)
        took = r.h.show.command(cmd('take', by='director', ttl=60))
        self.assertEqual(took['status'], 'done')
        self.assertFalse(r.h.show.idle_on)
        n_before = idle_count(r)
        res = r.h.show.command(cmd('release', lease=took['lease']))
        self.assertEqual(res['status'], 'done', f'release 回傳：{res}')
        self.assertFalse(r.h.show.idle_on)
        r.run(15)
        self.assertEqual(idle_count(r), n_before)

    def test_without_idle_field_the_fallback_screen_stays_quiet(self):
        d = json.loads(EXAMPLE.read_text(encoding='utf-8'))      # 原有腳本，沒有 idle
        r = IdleRunner(d)
        r.run(60)
        self.assertEqual(r.seen, [])
        self.assertFalse(r.h.show.idle_on)


class IdleValidationTests(unittest.TestCase):
    def _errs(self, pool):
        d = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        d['sudden']['game_stall']['idle'] = pool
        return S.validate(d)

    def test_example_without_idle_is_still_valid(self):
        self.assertEqual(S.validate(json.loads(EXAMPLE.read_text(encoding='utf-8'))), [])

    def test_valid_pool_passes(self):
        self.assertEqual(self._errs(copy.deepcopy(POOL)), [])

    def test_empty_idle_list_is_rejected_with_field_name(self):
        errs = self._errs([])
        self.assertTrue(any('game_stall' in e and 'idle' in e for e in errs), errs)

    def test_idle_must_be_a_list(self):
        errs = self._errs('合成待機0')
        self.assertTrue(any('game_stall' in e and 'idle' in e for e in errs), errs)

    def test_idle_item_must_be_a_valid_line_object(self):
        errs = self._errs(['不是物件'])
        self.assertTrue(any('idle' in e for e in errs), errs)
        errs = self._errs([{'line': ''}])
        self.assertTrue(any('idle' in e for e in errs), errs)



class LeaseExpiryIdleTests(unittest.TestCase):
    """lease 過期後等導播的那段時間，要和備援畫面一樣輪播已核准的待機台詞；接手或 stop 要立刻切掉。"""

    def _pool_texts(self, h, after_seq):
        pool = {p['line'] for p in POOL}
        return [d['text'] for d in h.show.next_directives(after_seq) if d['kind'] == 'subtitle' and d['text'] in pool]

    def test_expiry_wait_plays_idle_on_fallback_and_take_stops_it(self):
        h = Harness(script=with_idle(), lease_ttl=3.0, wake_timeout=50)
        h.show.start()
        self.assertEqual(h.show.command(cmd('take', by='director'))['status'], 'done')
        h.step(3.5)
        st = h.show.state()
        self.assertEqual((st['controller'], st['scene'], st['phase']), ('program', 'fallback', 'waiting_director'))
        self.assertTrue(h.show.idle_on)
        seq = max([d['seq'] for d in h.directives()] or [0])
        h.step(20)
        self.assertGreaterEqual(len(self._pool_texts(h, seq)), 2)
        self.assertEqual(h.show.command(cmd('take', by='director', ttl=60, cmd_id='tk2'))['status'], 'done')
        self.assertFalse(h.show.idle_on)
        seq2 = max(d['seq'] for d in h.directives())
        h.step(15)
        self.assertEqual(self._pool_texts(h, seq2), [])

    def test_expiry_wait_then_stop_clears_idle_immediately(self):
        h = Harness(script=with_idle(), lease_ttl=3.0, wake_timeout=50)
        h.show.start()
        h.show.command(cmd('take', by='director'))
        h.step(3.5)
        h.step(8)
        seq = max(d['seq'] for d in h.directives())
        h.show.command(cmd('stop', by='director'))
        self.assertFalse(h.show.idle_on)
        h.step(15)
        self.assertEqual(self._pool_texts(h, seq), [])

if __name__ == '__main__':
    unittest.main(verbosity=2)
