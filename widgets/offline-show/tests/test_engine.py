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


def step_until(h, pred, limit=12.0):
    """每次前進 0.25 秒，直到條件成立（接話句要等播完＋0.6 秒緩衝，固定秒數會太脆弱）。"""
    t = 0.0
    while not pred() and t < limit:
        h.step(0.25)
        t += 0.25
    return pred()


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
        self.assertTrue(step_until(h, lambda: '這是假模型的回答。' in h.texts()))   # 接話句播完後，模型的回答已在 3 秒內回來
        self.assertIn('【合成】接到留言。', h.texts())
        self.assertEqual(h.show.viewer_question('q1', '主播你是 AI 嗎？')['status'], 'skipped')
        h.step(8)
        r2 = h.show.viewer_question('q2', '第二則')
        self.assertEqual(r2['status'], 'accepted')   # 預算已用完，不呼叫模型，直接備援
        time.sleep(0.05)
        self.assertTrue(step_until(h, lambda: any(t.startswith('【合成】備援') for t in h.texts())))
        self.assertEqual(len(calls), 1)
        self.assertEqual(h.show.state()['budget']['calls'], 1)

    def test_question_timeout_uses_fallback_within_three_seconds(self):
        gate = threading.Event()

        def slow(text, timeout):
            gate.wait(5)
            return '太晚了'
        h = Harness(ask=slow)
        h.show.start()
        h.step(4.1)
        h.show.viewer_question('q1', 'hi')
        # 3 秒限時已過；接話句播完（＋緩衝）後換成備援句
        self.assertTrue(step_until(h, lambda: any(t.startswith('【合成】備援') for t in h.texts())), h.texts())
        self.assertNotIn('太晚了', h.texts())    # 晚到的回覆不採用
        gate.set()

    def test_question_without_model_uses_fallback(self):
        def bad(text, timeout):
            raise TimeoutError('模型逾時')
        h = Harness(ask=bad)
        h.show.start()
        h.step(4.1)
        h.show.viewer_question('q1', 'hi')
        time.sleep(0.05)
        self.assertTrue(step_until(h, lambda: any(t.startswith('【合成】備援') for t in h.texts())))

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
        self.assertEqual(st['scene'], 'fallback')   # 等導播時仍是備援畫面（主持人與字幕）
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
        self.assertEqual(h.show.state()['scene'], 'fallback')   # F4 不被結束畫面蓋住
        h.step(40)
        self.assertEqual(h.show.state()['scene'], 'ending')      # 接到結尾 cue 才進結束畫面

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


def script_with_game_cues():
    """在 S5（20 秒）前放兩個 on_game 分支：同分版與分勝負版，時間都是 18 秒。"""
    d = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    i = [c['id'] for c in d['cues']].index('S5')
    d['cues'][i:i] = [
        {'id': 'G-tie', 'time': 18, 'on_game': 'tenSeconds', 'when': {'tie': True}, 'line': '【合成】同分。', 'mood': 'wow'},
        {'id': 'G-win', 'time': 18, 'on_game': 'tenSeconds', 'when': {'tie': False}, 'line': '【合成】分出勝負。', 'mood': 'wow'},
    ]
    return d


class GameTriggerTests(unittest.TestCase):
    def test_on_game_cue_waits_for_event_and_picks_non_tie_branch(self):
        h = Harness(script=script_with_game_cues())
        h.show.start()
        h.step(17)
        self.assertNotIn('【合成】分出勝負。', h.texts())   # 沒有事件就不播
        h.show.game_event('tenSeconds', {'tie': False})
        h.step(2)
        self.assertIn('【合成】分出勝負。', h.texts())
        self.assertNotIn('【合成】同分。', h.texts())
        self.assertIsNone(h.show.pending_game)

    def test_on_game_cue_picks_tie_branch_when_tied(self):
        h = Harness(script=script_with_game_cues())
        h.show.start()
        h.step(17)
        h.show.game_event('tenSeconds', {'tie': True})
        h.step(2)
        self.assertIn('【合成】同分。', h.texts())
        self.assertNotIn('【合成】分出勝負。', h.texts())

    def test_on_game_cue_without_event_is_skipped_and_timeline_goes_on(self):
        h = Harness(script=script_with_game_cues())
        h.show.start()
        h.step(50)   # 18 + by(30) 之後仍沒有事件
        skipped = [x for x in h.show.log_view() if x['kind'] == 'cue_skipped' and x.get('reason') == '等不到遊戲事件']
        self.assertTrue(skipped)
        self.assertEqual(h.show.order[h.show.cursor], 'S5')   # 主線跳過兩個分支後，接到 S5（S5 仍等賽後結果）

    def test_tens_seconds_event_is_only_kept_when_some_cue_needs_it(self):
        h = Harness()   # 範例腳本沒有 on_game 的 cue
        h.show.start()
        r = h.show.game_event('tenSeconds', {'tie': True})
        self.assertEqual(r.get('ignored'), True)
        self.assertIsNone(h.show.pending_game)

    def test_game_trigger_validation_rejects_unknown_name(self):
        d = script_with_game_cues()
        d['cues'][0]['on_game'] = 'lastTenPlease'
        self.assertTrue(any('on_game' in e for e in S.validate(d)))
        d = script_with_game_cues()
        d['cues'][1]['by'] = 5          # by 只能和 on_game 併用
        self.assertTrue(any('by' in e for e in S.validate(d)))


class ControlFixTests(unittest.TestCase):
    def test_pause_and_resume_are_not_whitelisted(self):
        h = Harness()
        h.show.start()
        for name in ('pause', 'resume'):
            r = h.show.command(cmd(name))
            self.assertEqual(r['status'], 'failed')
            self.assertIn('白名單', r['reason'])

    def test_take_ttl_range_and_default(self):
        h = Harness()
        h.show.start()
        self.assertEqual(h.show.command(cmd('take', by='d', ttl=200))['status'], 'failed')
        self.assertEqual(h.show.command(cmd('take', by='d', ttl=4))['status'], 'failed')
        self.assertEqual(h.show.controller, 'program')
        t = h.show.command(cmd('take', by='d', ttl=90))
        self.assertEqual(t['status'], 'done')
        self.assertEqual(t['expires_in'], 90)
        self.assertEqual(h.show.lease['ttl'], 90)

    def test_every_valid_director_command_renews_the_lease(self):
        h = Harness(lease_ttl=60.0)
        h.show.start()
        t = h.show.command(cmd('take', by='d', ttl=5))
        for _ in range(6):                       # 共 24 秒，遠超過 5 秒 ttl
            h.step(4)
            r = h.show.command(cmd('say', text='還在', lease=t['lease']))
            self.assertEqual(r['status'], 'done')
        self.assertEqual(h.show.state()['controller'], 'director')

    def test_goto_cue_is_where_release_resumes(self):
        h = Harness()
        h.show.start()
        t = h.show.command(cmd('take', by='d'))
        self.assertEqual(h.show.command(cmd('goto_cue', cue='S5', lease=t['lease']))['status'], 'done')
        rel = h.show.command(cmd('release', lease=t['lease']))
        self.assertEqual(rel['status'], 'done')
        self.assertEqual(h.show.order[h.show.cursor], 'S5')
        self.assertIsNone(h.show.resume_cue)

    def test_release_without_goto_falls_back_to_last_safe(self):
        h = Harness()
        h.show.start()
        t = h.show.command(cmd('take', by='d'))
        h.show.command(cmd('release', lease=t['lease']))
        self.assertEqual(h.show.order[h.show.cursor], h.show.last_safe)

    def test_stall_switches_to_fallback_scene_at_detection(self):
        h = Harness()
        h.show.start()
        h.step(9)
        h.alive = False
        h.step(5.5)
        st = h.show.state()
        self.assertEqual(st['held'], 'stall')
        self.assertEqual(st['scene'], 'fallback')


if __name__ == '__main__':
    unittest.main(verbosity=2)
