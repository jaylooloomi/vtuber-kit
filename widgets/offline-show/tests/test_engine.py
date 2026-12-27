"""流程邏輯測試：假時鐘、假模型、假導播。不啟動瀏覽器、不呼叫真模型。"""
import copy
import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from show import script as S  # noqa: E402
from show.engine import Show  # noqa: E402

EXAMPLE = HERE / 'examples' / 'synthetic-script.json'


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Harness:
    """包一層：step() 以 0.1 秒為單位推進時鐘並 tick。"""

    def __init__(self, script=None, ask=None, wake_calls=None, wake_timeout=120, lease_ttl=30.0):
        self.alive = True          # 模擬遊戲有在送事件；設 False 就是遊戲卡住
        self._last_alive = 0.0
        self.clock = Clock()
        self.data = copy.deepcopy(script or json.loads(EXAMPLE.read_text(encoding='utf-8')))
        self.wakes = wake_calls if wake_calls is not None else []
        self.show = Show(self.data, clock=self.clock, ask=ask,
                         wake=lambda eid: (self.wakes.append(eid), True)[1],
                         wake_timeout=wake_timeout, lease_ttl=lease_ttl, cmd_timeout=10.0)

    def step(self, seconds):
        n = int(round(seconds / 0.1))
        for _ in range(n):
            self.clock.t += 0.1
            if self.alive and self.show.match['active'] and self.clock() - self._last_alive >= 1.0:
                self.show.game_event('alive')
                self._last_alive = self.clock()
            self.show.tick()

    def directives(self):
        return self.show.next_directives(0)

    def texts(self):
        return [d['text'] for d in self.directives() if d['kind'] == 'subtitle']

    def ack_all(self, status='done', kind=None):
        for d in self.directives():
            if kind and d['kind'] != kind:
                continue
            if d['seq'] in self.show.waits:
                self.show.ack(d['seq'], status, '' if status == 'done' else 'sim')


def cmd(name, **kw):
    return {'cmd': name, 'cmd_id': kw.pop('cmd_id', f'{name}-{time.perf_counter_ns()}'), **kw}


class ScriptTests(unittest.TestCase):
    def test_example_is_valid(self):
        self.assertEqual(S.validate(json.loads(EXAMPLE.read_text(encoding='utf-8'))), [])

    def test_unknown_ids_rejected(self):
        d = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        d['cues'][0]['mood'] = 'angry'
        d['cues'][1]['prop'] = 'not_registered'
        d['cues'][2]['sfx'] = 'sfx_unknown'
        d['cues'][3]['pose'] = 'backflip'
        d['cues'][4]['scene'] = 'backstage'
        errs = S.validate(d)
        self.assertEqual(len(errs), 5, errs)

    def test_bad_structure_rejected(self):
        d = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        d['cues'][1]['id'] = 'S1'                 # 重複
        d['cues'][0]['extra'] = 1                 # 未知欄位
        d['cues'][0]['line'] = 'x' * 61           # 太長
        d['cues'][2]['fallback'] = 'NOPE'         # 指向不存在的 cue
        d['cues'][3]['time'] = 0                  # 時間倒退
        errs = S.validate(d)
        self.assertTrue(any('重複' in e for e in errs))
        self.assertTrue(any('未知欄位' in e for e in errs))
        self.assertTrue(any('60' in e or '字' in e for e in errs))
        self.assertTrue(any('fallback' in e for e in errs))
        self.assertTrue(any('遞增' in e for e in errs))


class VoiceTests(unittest.TestCase):
    def test_voice_name_must_be_plain_local_file(self):
        d = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        d['cues'][0]['voice'] = 'a01.mp3'
        self.assertEqual(S.validate(d), [])
        for bad in ['../x.mp3', 'a b.mp3', 'http://x/a.mp3', 'a.exe', 'C:/a.mp3']:
            d['cues'][0]['voice'] = bad
            self.assertTrue(S.validate(d), bad)

    def test_voice_reaches_subtitle_and_missing_file_is_silent_in_page(self):
        d = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        d['cues'][0]['voice'] = 'a01.mp3'
        h = Harness(script=d)
        h.show.start()
        h.step(0.2)
        sub = [x for x in h.directives() if x['kind'] == 'subtitle'][0]
        self.assertEqual(sub['voice'], 'a01.mp3')
        # 沒有語音的句子：voice 為 None，播出頁不播
        h.step(4)
        sub2 = [x for x in h.directives() if x['kind'] == 'subtitle'][1]
        self.assertIsNone(sub2['voice'])


class TimelineTests(unittest.TestCase):
    def test_cues_emit_on_time_and_start_match(self):
        h = Harness()
        h.show.start()
        h.step(0.2)
        self.assertEqual(h.texts(), ['【合成】這是第一句。'])
        h.step(4)
        self.assertIn('【合成】這是第二句。', h.texts())
        h.step(4.2)
        types = [d['kind'] for d in h.directives()]
        self.assertIn('start_match', types)
        self.assertGreaterEqual(h.show.state()['show_time'], 4.0)

    def test_subtitle_pose_is_passed_but_not_drawn(self):
        h = Harness()
        h.show.start()
        h.step(4.1)
        sub = [d for d in h.directives() if d['kind'] == 'subtitle' and d['text'] == '【合成】這是第二句。'][0]
        self.assertEqual(sub['pose'], 'wave')

    def test_missing_resources_are_skipped_with_reason(self):
        h = Harness()
        h.show.start()
        h.step(4.1)
        logs = h.show.log_view(0)
        receipts = [r for r in logs if r['kind'] == 'receipt']
        items = {r['item']: r for r in receipts}
        self.assertEqual(items['sfx_pop']['status'], 'skipped')
        self.assertEqual(items['sfx_pop']['reason'], '無素材')
        self.assertEqual(items['heart']['status'], 'skipped')
        self.assertIn('特效', items['heart']['reason'])

    def test_result_branch_waits_then_picks_one(self):
        h = Harness()
        h.show.start()
        h.step(21)  # 過了 S5 時間，但還沒有結果，主線應該停在 S5 之前
        self.assertNotIn('【合成】結果出爐。', h.texts())
        h.show.game_event('matchEnd', {'winner': 'p2', 'margin': 40})
        h.step(0.2)
        self.assertIn('【合成】另一種結果。', h.texts())
        self.assertNotIn('【合成】結果出爐。', h.texts())

    def test_game_events_map_to_lines_with_cooldown(self):
        h = Harness()
        h.show.start()
        h.step(10)
        h.step(7)  # 讓字幕播完
        h.show.game_event('bladeSlash', {})
        self.assertIn('【合成】砍斷。', h.texts())
        r = h.show.game_event('bladeSlash', {})
        self.assertTrue(r.get('skipped'))  # 冷卻或主線忙碌


class ControlTests(unittest.TestCase):
    def test_whitelist_rejects_and_logs(self):
        h = Harness()
        r = h.show.command({'cmd': 'shell_exec', 'cmd_id': 'x1'})
        self.assertEqual(r['status'], 'failed')
        self.assertIn('白名單', r['reason'])
        self.assertTrue(any(l['kind'] == 'rejected' for l in h.show.log_view(0)))

    def test_duplicate_cmd_id_runs_once(self):
        h = Harness()
        h.show.start()
        r1 = h.show.command(cmd('take', cmd_id='same', by='d'))
        r2 = h.show.command(cmd('take', cmd_id='same', by='d'))
        self.assertEqual(r1['status'], 'done')
        self.assertEqual(r2['status'], 'skipped')
        self.assertEqual(len(h.show.handovers_view()), 1)

    def test_take_release_and_lease_required(self):
        h = Harness()
        h.show.start()
        h.step(4.2)
        r = h.show.command(cmd('say', text='沒有 lease'))
        self.assertEqual(r['status'], 'failed')
        t = h.show.command(cmd('take', by='director'))
        self.assertEqual(t['status'], 'done')
        lease = t['lease']
        self.assertEqual(h.show.command(cmd('say', text='有 lease', lease='bad'))['status'], 'failed')
        self.assertEqual(h.show.command(cmd('say', text='有 lease', lease=lease))['status'], 'done')
        second = h.show.command(cmd('take', by='other'))
        self.assertEqual(second['status'], 'failed')
        rel = h.show.command(cmd('release', lease=lease, to='S4'))
        self.assertEqual(rel['status'], 'done')
        self.assertEqual(h.show.state()['controller'], 'program')
        self.assertEqual(h.show.order[h.show.cursor], 'S4')
        hos = h.show.handovers_view()
        self.assertEqual([(x['from'], x['to']) for x in hos], [('program', 'director'), ('director', 'program')])

    def test_lease_expiry_reclaims_and_keeps_safe_screen(self):
        h = Harness(lease_ttl=3.0, wake_timeout=50)
        h.show.start()
        t = h.show.command(cmd('take', by='director'))
        h.step(3.5)
        st = h.show.state()
        self.assertEqual(st['controller'], 'program')
        self.assertEqual(st['scene'], 'safe')
        self.assertEqual(st['phase'], 'waiting_director')
        self.assertEqual(len(h.wakes), 1)

    def test_renew_keeps_lease(self):
        h = Harness(lease_ttl=3.0)
        h.show.start()
        t = h.show.command(cmd('take', by='director'))
        for _ in range(4):
            h.step(2)
            self.assertEqual(h.show.command(cmd('renew', lease=t['lease']))['status'], 'done')
        self.assertEqual(h.show.state()['controller'], 'director')

    def test_stop_works_anytime_even_with_director(self):
        h = Harness()
        h.show.start()
        h.show.command(cmd('take', by='director'))
        r = h.show.command(cmd('stop'))
        self.assertEqual(r['status'], 'done')
        st = h.show.state()
        self.assertEqual(st['phase'], 'stopped')
        self.assertEqual(st['controller'], 'program')
        h.step(30)
        self.assertEqual(h.show.state()['phase'], 'stopped')
        self.assertEqual(h.show.command(cmd('take', by='x'))['status'], 'failed')

    def test_say_length_limit(self):
        h = Harness()
        h.show.start()
        h.show.command(cmd('take', by='d', cmd_id='t'))
        lease = h.show.commands['t']['lease']
        self.assertEqual(h.show.command(cmd('say', text='字' * 61, lease=lease))['status'], 'failed')

    def test_command_timeout(self):
        h = Harness()
        h.show.start()
        t = h.show.command(cmd('take', by='d'))
        r = h.show.command(cmd('reload_game', lease=t['lease'], cmd_id='rl'))
        self.assertEqual(r['status'], 'accepted')
        h.step(11)
        self.assertEqual(h.show.commands['rl']['status'], 'failed')
        self.assertIn('逾時', h.show.commands['rl']['reason'])


class SuddenEventTests(unittest.TestCase):
    def test_viewer_question_calls_model_once_and_dedupes(self):
        calls = []

        def ask(text, timeout):
            calls.append(text)
            return '這是假模型的回答。'
        h = Harness(ask=ask)
        h.show.start()
        h.step(4.1)
        r = h.show.viewer_question('q1', '主播你是 AI 嗎？')
        self.assertEqual(r['status'], 'accepted')
        time.sleep(0.05)
        h.step(3)
        self.assertIn('【合成】接到留言。', h.texts())
        self.assertIn('這是假模型的回答。', h.texts())
        self.assertEqual(h.show.viewer_question('q1', '主播你是 AI 嗎？')['status'], 'skipped')
        h.step(8)
        r2 = h.show.viewer_question('q2', '第二則')
        self.assertEqual(r2['status'], 'accepted')   # 預算已用完，不呼叫模型，直接備援
        time.sleep(0.05)
        h.step(8)
        self.assertEqual(len(calls), 1)
        self.assertEqual(h.show.state()['budget']['calls'], 1)
        self.assertTrue(any(t.startswith('【合成】備援') for t in h.texts()))

    def test_question_timeout_uses_fallback_within_three_seconds(self):
        gate = threading.Event()

        def slow(text, timeout):
            gate.wait(5)
            return '太晚了'
        h = Harness(ask=slow)
        h.show.start()
        h.step(4.1)
        h.show.viewer_question('q1', 'hi')
        h.step(3.2)  # 超過 3 秒限時
        self.assertTrue(any(t.startswith('【合成】備援') for t in h.texts()), h.texts())
        gate.set()

    def test_question_without_model_uses_fallback(self):
        def bad(text, timeout):
            raise TimeoutError('模型逾時')
        h = Harness(ask=bad)
        h.show.start()
        h.step(4.1)
        h.show.viewer_question('q1', 'hi')
        time.sleep(0.05)
        h.step(4)
        self.assertTrue(any(t.startswith('【合成】備援') for t in h.texts()))

    def test_stall_reload_ok_restarts_match(self):
        h = Harness()
        h.show.start()
        h.step(9)  # 過了 S3（start_match）
        h.alive = False
        h.step(5.5)  # 沉默超過 5 秒
        self.assertEqual(h.show.state()['held'], 'stall')
        self.assertEqual(h.wakes, [])
        h.step(4.2)  # F1 播完，送出重開
        rl = [d for d in h.directives() if d['kind'] == 'reload_game']
        self.assertTrue(rl)
        h.ack_all('done', kind='reload_game')
        h.alive = True
        h.step(0.2)
        self.assertEqual(h.show.state()['held'], 'stall')
        h.step(4.5)
        self.assertIsNone(h.show.state()['held'])
        self.assertEqual(h.wakes, [])
        self.assertIn('【合成】重開了。', h.texts())
        h.step(0.5)
        self.assertEqual(len([d for d in h.directives() if d['kind'] == 'start_match']), 2)

    def test_stall_reload_fails_wakes_once_then_director_recovers(self):
        h = Harness()
        h.show.start()
        h.step(9)
        h.alive = False
        h.step(11)
        h.ack_all('failed', kind='reload_game')
        h.step(0.2)
        st = h.show.state()
        self.assertEqual(st['phase'], 'waiting_director')
        self.assertEqual(st['scene'], 'safe')
        self.assertEqual(len(h.wakes), 1)
        h.step(20)
        self.assertEqual(len(h.wakes), 1)  # 同一事件只喚醒一次
        t = h.show.command(cmd('take', by='director', cmd_id='tk'))
        self.assertEqual(t['status'], 'done')
        lease = t['lease']
        rl = h.show.command(cmd('reload_game', lease=lease, cmd_id='rl2'))
        self.assertEqual(rl['status'], 'accepted')
        h.show.ack(max(d['seq'] for d in h.directives() if d['kind'] == 'reload_game'), 'done')
        self.assertEqual(h.show.commands['rl2']['status'], 'done')
        self.assertEqual(h.show.command(cmd('release', lease=lease, to='S4'))['status'], 'done')
        h.step(0.2)
        self.assertEqual(h.show.state()['controller'], 'program')

    def test_stall_no_director_gives_up_to_ending(self):
        h = Harness(wake_timeout=5)
        h.show.start()
        h.step(9)
        h.alive = False
        h.step(11)
        h.ack_all('failed', kind='reload_game')
        h.step(6)
        self.assertIn('【合成】今天到此。', h.texts())
        h.step(2)
        self.assertEqual(h.show.state()['scene'], 'ending')

    def test_stop_during_director_control(self):
        h = Harness(wake_timeout=5)
        h.show.start()
        h.step(9)
        h.alive = False
        h.step(11)
        h.ack_all('failed', kind='reload_game')
        h.step(0.2)
        t = h.show.command(cmd('take', by='director'))
        self.assertEqual(h.show.command(cmd('stop'))['status'], 'done')
        h.step(20)
        self.assertNotIn('【合成】今天到此。', h.texts())
        self.assertEqual(h.show.state()['phase'], 'stopped')

    def test_prop_no_receipt_plays_g1_then_g2_and_disables(self):
        script = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        script['cues'][1]['prop'] = 'sim_prop'
        h = Harness(script=script)
        h.show.fault['prop_no_receipt'] = True
        h.show.start()
        h.step(4.1)
        h.step(2)       # 第一次逾時 → G1 並重試
        self.assertIn('【合成】道具沒反應一。', h.texts())
        h.step(2)       # 重試也逾時 → G2，停用
        self.assertIn('【合成】道具沒反應二。', h.texts())
        self.assertIn('sim_prop', h.show.state()['disabled_props'])
        self.assertEqual(h.show.state()['held'], None)
        self.assertEqual(len(h.wakes), 0)
        self.assertEqual(h.show.state()['budget']['calls'], 0)

    def test_wake_command_not_run_without_env(self):
        old = os.environ.pop('OFFLINE_SHOW_WAKE_CMD', None)
        try:
            from show.engine import default_wake
            self.assertFalse(default_wake('e1'))
        finally:
            if old is not None:
                os.environ['OFFLINE_SHOW_WAKE_CMD'] = old

    def test_wake_command_is_argv_without_shell(self):
        from show.engine import default_wake
        old = os.environ.get('OFFLINE_SHOW_WAKE_CMD')
        out = HERE / 'rehearsal-local' / 'wake-test.txt'
        out.parent.mkdir(parents=True, exist_ok=True)
        code = ('import os,sys;open(sys.argv[1],"w",encoding="utf-8").write(os.environ["OFFLINE_SHOW_EVENT_ID"])')
        os.environ['OFFLINE_SHOW_WAKE_CMD'] = json.dumps([sys.executable, '-c', code, str(out)])
        try:
            self.assertTrue(default_wake('evt-42'))
            for _ in range(50):
                if out.exists() and out.read_text(encoding='utf-8') == 'evt-42':
                    break
                time.sleep(0.1)
            self.assertEqual(out.read_text(encoding='utf-8'), 'evt-42')
        finally:
            out.unlink(missing_ok=True)
            if old is None:
                os.environ.pop('OFFLINE_SHOW_WAKE_CMD', None)
            else:
                os.environ['OFFLINE_SHOW_WAKE_CMD'] = old


if __name__ == '__main__':
    unittest.main(verbosity=2)
