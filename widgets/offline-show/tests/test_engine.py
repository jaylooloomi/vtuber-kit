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
from show.engine import Show, CMD_TIMEOUT_DEFAULT_S  # noqa: E402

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
        self.notices = []          # 背景提醒（notify）另外記，不算喚醒
        self.show = Show(self.data, clock=self.clock, ask=ask,
                         wake=lambda eid: (self.wakes.append(eid), True)[1],
                         notify=lambda eid: (self.notices.append(eid), True)[1],
                         wake_timeout=wake_timeout, lease_ttl=lease_ttl, cmd_timeout=CMD_TIMEOUT_DEFAULT_S)

    def step(self, seconds):
        n = int(round(seconds / 0.1))
        for _ in range(n):
            self.clock.t += 0.1
            if self.alive and self.show.match['active'] and not self.show.match.get('started', True):
                self.show.game_event('start')   # 播出頁開賽後會送 start；沒有開賽就不算沉默時間（見 engine._tick_inner）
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
        # 接回點用比賽段落外的 S2：S4 在開賽點之後，頁面沒有比賽時會改從開賽點接回（test_page_swap.py）
        rel = h.show.command(cmd('release', lease=lease, to='S2'))
        self.assertEqual(rel['status'], 'done')
        self.assertEqual(h.show.state()['controller'], 'program')
        self.assertEqual(h.show.order[h.show.cursor], 'S2')
        hos = h.show.handovers_view()
        self.assertEqual([(x['from'], x['to']) for x in hos], [('program', 'director'), ('director', 'program')])

    def test_lease_expiry_reclaims_and_shows_fallback_with_subtitles(self):
        h = Harness(lease_ttl=3.0, wake_timeout=50)
        h.show.start()
        t = h.show.command(cmd('take', by='director'))
        h.step(3.5)
        st = h.show.state()
        self.assertEqual(st['controller'], 'program')
        self.assertEqual(st['scene'], 'fallback')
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
        h.step(13)   # 重開的等待是伺服器時限（腳本 reload_timeout_s，預設 14 秒），還沒到不可失敗
        self.assertEqual(h.show.commands['rl']['status'], 'accepted')
        h.step(2)
        self.assertEqual(h.show.commands['rl']['status'], 'failed')
        self.assertIn('逾時', h.show.commands['rl']['reason'])


class ReloadDecisionTests(unittest.TestCase):
    """c-dry6 重現：故障已清除，重開指令送出時，頁面不可再用舊的故障狀態判斷。"""

    def test_reload_directive_carries_fault_state_at_send_time(self):
        h = Harness()
        h.show.start()
        lease = h.show.command(cmd('take', by='director'))['lease']
        h.show.set_fault(reload_fail=True)
        h.show.command(cmd('reload_game', lease=lease, cmd_id='a'))
        d = [x for x in h.directives() if x['kind'] == 'reload_game'][-1]
        self.assertIs(d.get('fail'), True)
        h.show.ack(d['seq'], 'failed', 'sim')
        self.assertEqual(h.show.commands['a']['status'], 'failed')
        h.show.set_fault(reload_fail=False)          # 故障已清除；頁面的輪詢狀態可能還是舊的
        h.show.command(cmd('reload_game', lease=lease, cmd_id='b'))
        d2 = [x for x in h.directives() if x['kind'] == 'reload_game'][-1]
        self.assertIs(d2.get('fail'), False)
        h.show.ack(d2['seq'], 'done')
        self.assertEqual(h.show.commands['b']['status'], 'done')

    def test_page_uses_directive_flag_not_polled_fault(self):
        src = (HERE / 'web' / 'player.js').read_text(encoding='utf-8')
        self.assertIn('reloadGame(d.seq, d.fail)', src)
        self.assertIn("typeof pr.fail === 'boolean' ? pr.fail : FAULT.reload_fail", src)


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
        self.assertEqual(h.show.command(cmd('goto_cue', cue='S2', lease=t['lease']))['status'], 'done')
        rel = h.show.command(cmd('release', lease=t['lease']))
        self.assertEqual(rel['status'], 'done')
        self.assertEqual(h.show.order[h.show.cursor], 'S2')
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


class LeadChangeTests(unittest.TestCase):
    """領先易主：播出頁比較分數後送 leadChange，伺服器用 {a}＝新領先者、{b}＝被反超者 套台詞。"""

    def _harness(self):
        data = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        data['events']['lead_change'] = {'cooldown': 8, 'lines': [
            {'line': '【合成】欸，{a}追上來了。', 'mood': 'wow'},
            {'line': '【合成】{b}被超前了。', 'mood': 'wow'}]}
        h = Harness(script=data)
        h.show.start()
        while h.show.stage not in ('starting', 'playing'):   # 走到開賽：沒有比賽時不替遊戲講話
            h.step(0.25)
        h.show.game_event('start', {})
        while h.show.speaking_until > h.clock():   # 等前面的台詞播完，才輪到事件台詞
            h.step(0.25)
        return h

    def test_lead_change_names_new_leader_and_overtaken(self):
        h = self._harness()
        r = h.show.game_event('leadChange', {'a': '小粉', 'b': '小青'})
        self.assertEqual(r.get('line'), 'lead_change')
        self.assertIn('【合成】欸，小粉追上來了。', h.texts())

    def test_lead_change_cooldown_skips_repeat(self):
        h = self._harness()
        r1 = h.show.game_event('leadChange', {'a': '小粉', 'b': '小青'})
        self.assertEqual(r1.get('line'), 'lead_change')
        self.assertGreater(h.show.event_cool['lead_change'], h.clock())   # 冷卻已設定
        r2 = h.show.game_event('leadChange', {'a': '小青', 'b': '小粉'})   # 剛播完一句，立刻再來
        self.assertTrue(r2.get('skipped'))
        self.assertNotIn('line', r2)

    def test_lead_change_respects_busy_mainline(self):
        h = self._harness()
        h.show.game_event('leadChange', {'a': '小粉', 'b': '小青'})   # 這句還在播
        r = h.show.game_event('leadChange', {'a': '小青', 'b': '小粉'})
        self.assertTrue(r.get('skipped'))
        self.assertNotIn('【合成】欸，小青追上來了。', h.texts())


def _stall_to_waiting(h, beat=None, beat_steps=40):
    """從開演走到「重開失敗、等導播」（共 20 秒：前 9 秒正常，之後遊戲沉默、重開失敗）。
    beat 若有給，前 beat_steps 個半秒送一次值班心跳；之後不再送（模擬值班中斷）。"""
    h.show.start()
    for i in range(40):
        if i == 18:
            h.alive = False
        if beat and i < beat_steps:
            beat()
        h.step(0.5)
    h.ack_all('failed', kind='reload_game')
    h.step(0.2)
    assert h.show.state()['phase'] == 'waiting_director', h.show.state()['phase']


class WatchWakeTests(unittest.TestCase):
    """值班：有人值班就交給 watch（不叫外部）；值班中斷超過 3 秒或通知後 20 秒沒人接手，才叫外部一次。"""

    def _wake_methods(self, h):
        return [e.get('method') for e in h.show.log_view() if e.get('kind') == 'wake']

    def test_watcher_present_defers_then_external_after_20s(self):
        h = Harness()
        beat = lambda: h.show.watch_report('standby')
        _stall_to_waiting(h, beat=beat, beat_steps=40)
        self.assertEqual(h.wakes, [])                       # 值班中：不叫外部
        self.assertEqual(self._wake_methods(h), ['watch'])
        st = h.show.state()
        self.assertEqual(st['wake_pending'], st['director_event'])
        self.assertEqual(st['watch']['state'], 'standby')
        h.show.watch_report('notified', st['director_event'])   # watch 已通知後結束
        h.step(19)
        self.assertEqual(h.wakes, [])                       # 還沒滿 20 秒
        h.step(2)
        self.assertEqual(len(h.wakes), 1)                   # 20 秒內沒人接手 → 外部喚醒一次
        self.assertEqual(self._wake_methods(h), ['watch', 'external'])
        h.step(20)
        self.assertEqual(len(h.wakes), 1)                   # 同一事件不重複

    def test_stale_watch_heartbeat_falls_back_at_once(self):
        h = Harness()
        _stall_to_waiting(h, beat=lambda: h.show.watch_report('standby'), beat_steps=4)   # 心跳在開頭就停了
        self.assertEqual(len(h.wakes), 1)
        self.assertEqual(self._wake_methods(h), ['external'])

    def test_no_watch_at_all_is_external_immediately(self):
        h = Harness()
        _stall_to_waiting(h)
        self.assertEqual(len(h.wakes), 1)
        self.assertEqual(self._wake_methods(h), ['external'])

    def test_take_cancels_pending_watch_wake(self):
        h = Harness()
        beat = lambda: h.show.watch_report('standby')
        _stall_to_waiting(h, beat=beat, beat_steps=40)
        self.assertEqual(h.show.state()['wake_pending'] is not None, True)
        t = h.show.command(cmd('take', by='director', cmd_id='tk-watch'))
        self.assertEqual(t['status'], 'done')
        h.step(25)
        self.assertEqual(h.wakes, [])                       # 導播已接手，不再叫外部
        self.assertIsNone(h.show.state()['wake_pending'])

    def test_watch_report_rejects_unknown_state(self):
        h = Harness()
        self.assertEqual(h.show.watch_report('bogus'), {'ok': False, 'reason': 'state'})


class QaFixTests(unittest.TestCase):
    """驗收必修：備援內容缺漏要擋、tick 連續失敗要留紀錄並進安全畫面、控制權到期要先處理、每場只記一筆 game_start。"""

    def _data(self):
        return json.loads(EXAMPLE.read_text(encoding='utf-8'))

    def test_missing_fallback_is_rejected_with_field_name(self):
        d = self._data()
        del d['sudden']['viewer_question']['fallback']
        errs = S.validate(d)
        self.assertTrue(any('viewer_question' in e and 'fallback' in e for e in errs), errs)

    def test_empty_fallback_list_is_rejected(self):
        d = self._data()
        d['sudden']['viewer_question']['fallback'] = []
        errs = S.validate(d)
        self.assertTrue(any('viewer_question' in e and 'fallback' in e for e in errs), errs)

    def test_missing_required_sudden_lines_are_rejected(self):
        for kind, key in [('viewer_question', 'ack'), ('game_stall', 'first'), ('game_stall', 'after_reload'),
                          ('game_stall', 'giveup'), ('prop_fail', 'first'), ('prop_fail', 'second')]:
            d = self._data()
            del d['sudden'][kind][key]
            errs = S.validate(d)
            self.assertTrue(any(kind in e and key in e for e in errs), (kind, key, errs))

    def test_fallback_line_must_be_a_valid_line_object(self):
        d = self._data()
        d['sudden']['viewer_question']['fallback'] = ['不是物件']
        errs = S.validate(d)
        self.assertTrue(any('fallback' in e for e in errs), errs)

    def test_single_line_fields_reject_lists_and_empty_values(self):
        # 引擎直接讀 obj['line']：陣列、空陣列、null 都會在演出中拋 TypeError，必須在載入時擋下並指出欄位
        for kind, key in [('viewer_question', 'ack'), ('game_stall', 'first'), ('game_stall', 'after_reload'),
                          ('game_stall', 'giveup'), ('prop_fail', 'first'), ('prop_fail', 'second')]:
            for bad in ([], [{'line': '沒有用的陣列'}], None):
                d = self._data()
                d['sudden'][kind][key] = bad
                errs = S.validate(d)
                self.assertTrue(any(f'sudden.{kind}.{key}' in e for e in errs), (kind, key, bad, errs))
                with self.assertRaises(S.ScriptError):
                    S.load(d)

    def test_tick_failures_halt_to_safe_screen_and_wake_director(self):
        h = Harness()
        h.show.start()
        real = h.show._tick_inner

        def boom(now):
            raise RuntimeError('壞掉的備援')
        h.show._tick_inner = boom
        for _ in range(12):
            h.clock.t += 0.1
            h.show.tick()        # 不得拋出例外，也不能默默停住
        self.assertEqual(h.show.phase, 'waiting_director')
        self.assertEqual(h.show.scene, 'safe')
        self.assertEqual(len(h.wakes), 1)                     # 只喚醒一次
        logs = [x['kind'] for x in h.show.log_view(0)]
        self.assertIn('tick_error', logs)
        self.assertIn('halt_safe', logs)
        h.show._tick_inner = real

    def test_single_tick_failure_does_not_halt(self):
        h = Harness()
        h.show.start()
        real = h.show._tick_inner
        calls = {'n': 0}

        def once(now):
            calls['n'] += 1
            if calls['n'] == 1:
                raise RuntimeError('一次就好')
            return real(now)
        h.show._tick_inner = once
        h.step(1)
        self.assertNotEqual(h.show.phase, 'waiting_director')
        self.assertEqual(h.wakes, [])

    def test_take_after_expiry_records_expiry_first_and_switches_fallback(self):
        h = Harness(lease_ttl=30.0)
        h.show.start()
        h.show.command(cmd('take', by='director', ttl=5))
        h.clock.t += 5.05              # 到期了，但還沒有 tick
        t = h.show.command(cmd('take', by='rival', ttl=30))
        self.assertEqual(t['status'], 'done')
        reasons = [x['reason'] for x in h.show.handovers]
        self.assertIn('lease 過期未續', reasons)
        self.assertLess(reasons.index('lease 過期未續'), len(reasons) - 1)   # 過期紀錄排在新接手之前
        scenes = [d['scene'] for d in h.directives() if d['kind'] == 'scene']
        self.assertIn('fallback', scenes)
        self.assertEqual(h.wakes, [])                   # 導播接手後不再外部喚醒

    def test_game_start_logged_once_per_match(self):
        h = Harness()
        h.show.start()
        while h.show.stage not in ('starting', 'playing'):
            h.step(0.25)
        h.show.game_event('start', {})
        h.show.game_event('start', {})                  # 同一場的第二次送來（前端重複送出）
        n = sum(1 for x in h.show.log_view(0) if x['kind'] == 'game_start')
        self.assertEqual(n, 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
