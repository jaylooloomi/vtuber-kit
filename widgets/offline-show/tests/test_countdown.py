"""倒數（剩十秒那句）的規則：剩十秒之後 3 秒內開口，來不及就取消並留紀錄；不切斷正在講的句子；觀眾提問不會無聲無息地消失。
量的是假播出頁「真的開始出聲」的時刻（頁面一次講一句、其他排隊），不是伺服器送出的時刻。台詞全部是合成的。"""
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tests'))
sys.path.insert(0, str(HERE))
from fakepage import Stage, script  # noqa: E402
from show import engine as E  # noqa: E402

TEN = 80.0        # 開賽後幾秒剩十秒（和正式節目一樣是 90 秒的比賽）
KINDS = ['eat_streak', 'prize', 'blade_start', 'crash_wall']
SENT = ['eat_streak', 'prize', 'bladeStart', 'crash:wall']      # 播出頁送的事件名稱，對應上面四種台詞


def data():
    """時間拉長到和正式節目相近：比賽 90 秒、事件有四種、句子 4～5 秒。"""
    d = script()
    at = {'M1': 15, 'M2': 40, 'M3': 70, 'T1': 80, 'T2': 80, 'R1a': 100, 'R2a': 100, 'R0a': 100, 'R1c': 104, 'R2c': 104, 'R1b': 108, 'R2b': 108,
          'RR': 112, 'E1': 116, 'E2': 120, 'E3': 124}
    for c in d['cues']:
        c['time'] = at.get(c['id'], c['time'])
        if c['id'] in ('T1', 'T2', 'M3'):
            c['duration'] = 4.9
    q = d['sudden']['viewer_question']
    for x in [q['ack']] + q['fallback'] + [d['sudden']['prop_fail']['first']]:
        x['duration'] = 3.8
    d['events'] = {k: {'cooldown': 8, 'lines': [{'line': f'【合成】{k}。', 'mood': 'calm', 'duration': 4.5}]} for k in KINDS}
    return d


class Base(unittest.TestCase):
    def match(self, at=0.0, **kw):
        s = Stage(E, data(), length=TEN + 10, **kw).start()
        s.until(lambda: s.page.match)
        s.t0 = s.clock.t
        self.go(s, at)
        return s

    def go(self, s, at):
        """走到開賽後第 at 秒。"""
        s.step(max(0.0, at - (s.clock.t - s.t0)))

    def finish(self, s):
        s.until(lambda: s.show.phase == 'ending')
        s.step(8)
        return s

    def late(self, s, n=0):
        """第 n 場的倒數，真的出聲在剩十秒之後幾秒（沒講就是空的）。"""
        c = s.page.counts[n]
        return [round(t - c['ten'], 1) for t, name, _ in s.page.heard if name in ('T1', 'T2') and t >= c['ten'] - 0.001
                and (n + 1 >= len(s.page.counts) or t < s.page.counts[n + 1]['ten'])]

    def on_time(self, s, limit=E.COUNT_LATE_S):
        x = self.late(s)
        self.assertEqual(len(x), 1, (x, s.logs('countdown_cancelled')))
        self.assertLessEqual(x[0], limit)
        self.assertEqual(s.logs('countdown_cancelled'), [])

    def cancelled(self, s, where, *words):
        self.assertEqual(self.late(s), [])
        x = s.logs('countdown_cancelled')
        self.assertEqual([(c['where'], c['match']) for c in x], [(where, 1)], x)
        for w in words:
            self.assertIn(w, x[0]['reason'])

    def asked(self, s, qid):
        return [x['status'] for x in s.logs('question') if x['event_id'] == qid]


class LatenessTests(Base):
    def test_many_questions_do_not_delay_the_countdown(self):
        """原因一：提問會讓節目時間停下來。以前 3 次晚 8 秒以上，4 次就到賽後才講。"""
        for n in range(8):
            with self.subTest(n=n):
                s = self.match(2)
                for i in range(n):
                    self.go(s, 3 + i * 9.5)
                    self.assertEqual(s.show.viewer_question(f'q{i}', '合成提問')['status'], 'accepted')
                self.finish(s)
                self.on_time(s, 1.5)
                for i in range(n):
                    self.assertEqual(self.asked(s, f'q{i}')[-1], 'fallback', f'第 {i} 題要回答到')
                end = s.page.counts[0]['end']
                said = [(name, t) for t, name, _ in s.page.heard]
                self.assertEqual([c for c, _ in said if c[0] in 'RE'], ['R1a', 'R1c', 'R1b', 'RR', 'E1', 'E2'])
                self.assertFalse([c for c, t in said if c[0] == 'M' and t > end], '比賽中的台詞不可以在賽後才講')
                if n >= 2:
                    self.assertLess(dict(said)['R1a'] - end, 6, '節目落後時，賽畢就接結算，不留一大段空白')

    def test_question_at_any_moment_near_the_countdown(self):
        """剩十秒前後每 0.5 秒試一次：倒數都準時，那一題也都有回答。"""
        for k in range(-20, 21):
            with self.subTest(at=k / 2):
                s = self.match(TEN + k / 2)
                self.assertEqual(s.show.viewer_question('q', '合成提問')['status'], 'accepted')
                self.finish(s)
                self.on_time(s, 1.5)
                self.assertEqual(self.asked(s, 'q')[-2:], ['ack', 'fallback'])

    def test_slow_model_answer_waits_for_the_countdown(self):
        """模型的回答在倒數前一刻才回來：先講倒數，回答排在後面，不會丟掉。"""
        s = self.match(TEN - 5.5)
        s.show.viewer_question('q', '合成提問')
        h = s.show.held; h['answer_done'] = False
        self.go(s, TEN - 3)
        h.update(answer='合成回答很短。', answer_done=True, answer_at=s.show._fair(s.clock.t))
        self.finish(s)
        self.on_time(s, 1.5)
        said = [d['text'] for _, _, d in s.page.heard]
        self.assertGreater(said.index('合成回答很短。'), next(i for i, t in enumerate(said) if t[4:6] in ('T1', 'T2')))
        self.assertEqual(self.asked(s, 'q'), ['ack', 'answered'])

    def test_game_lines_cannot_jump_the_queue(self):
        """原因二：遊戲事件搶在倒數前面。每一格都有事件，而且比計時更早送到（最容易搶贏的順序）。"""
        for start in (TEN - 40, TEN - 12, TEN - 4, TEN - 0.3, TEN):
            with self.subTest(start=start):
                s = self.match(start)
                step, n = s.page.step, [0]
                def busy(dt):
                    step(dt)
                    if s.page.match:
                        for _ in KINDS:
                            n[0] += 1; s.show.game_event(SENT[n[0] % 4], {'a': '甲', 'b': '乙'}, match=1)
                s.page.step = busy
                self.finish(s)
                self.on_time(s, 1.5)

    def test_game_lines_that_fit_are_still_spoken(self):
        """留位置給倒數，不是整段都不講：講得完的照講；留白只在最後幾秒。"""
        s = self.match(TEN - 6)
        self.assertEqual(s.show.game_event('prize', {}, match=1).get('line'), 'prize')
        s = self.match(TEN - 3)
        self.assertTrue(s.show.game_event('prize', {}, match=1).get('skipped'))
        self.assertEqual(s.logs('game_line')[-1]['reason'], '留給倒數')
        s = self.match(TEN + 6)
        self.assertEqual(s.show.game_event('prize', {}, match=1).get('line'), 'prize', '倒數講完之後照常')

    def test_script_and_prop_lines_leave_room_too(self):
        s = self.match(TEN - 3)
        s.show.cursor, s.show.show_time = s.show.order.index('M3'), 70.0       # 節目落後，正好輪到比賽中的一句
        t = s.clock.t; s.step(1)
        self.assertEqual([n for at, n, _ in s.page.heard if at > t], [])
        s.show._prop_failed('prop_x', s.clock.t)
        self.assertEqual(s.logs('prop_line')[-1]['reason'], '留給倒數')
        self.finish(s)
        self.on_time(s, 1.5)
        self.assertIn(('M3', '倒數優先，這句已過時'), [(x['cue'], x['reason']) for x in s.logs('cue_skipped')])

    def test_the_line_being_spoken_is_not_cut(self):
        """不知道比賽剩幾秒的舊頁面：句子可能剛好講到一半。不切斷，但倒數排在其他還沒開始的句子前面。"""
        s = self.match(TEN - 0.6)
        s.show.ten_at = None
        s.page.alive_at = s.clock.t + 5
        s.show.game_event('prize', {}, match=1)
        s.show.viewer_question('q', '合成提問')              # 接話句在頁面排隊
        s.step(0.3); self.assertEqual(s.page.heard[-1][1], 'prize')
        s.page.ten_left = 10.0
        s.step(12)
        names = [n for _, n, _ in s.page.heard]
        i = names.index('prize')
        self.assertEqual(s.got('clear_subtitle'), [])
        c = s.logs('countdown_cancelled')
        self.assertEqual(names[i + 1], '接到')
        self.assertEqual([x['where'] for x in c], ['page'], '那句講完已經超過 3 秒：不講，留紀錄')

    def talking(self, at):
        """伺服器還不知道比賽剩幾秒：開賽後第 at 秒開始講一句 4.5 秒的，倒數會排在它後面。"""
        s = self.match(at); s.show.ten_at = None
        self.assertEqual(s.show.game_event('prize', {}, match=1).get('line'), 'prize'); return s

    def test_next_line_waits_until_a_queued_countdown_is_finished(self):
        s = self.talking(TEN - 3)
        while s.page.match and s.page.left() > 0.5:
            for k in ('eat_streak', 'bladeStart'): s.show.game_event(k, {'a': '甲', 'b': '乙'}, match=1)
            s.step(0.1)
        at, _, d = next(x for x in s.page.heard if x[1] == 'T1')
        sent = next(t for t, x in s.page.got if 'countdown' in x); nxt = [t for t, x in s.page.got if t > sent and x['kind'] == 'subtitle']
        self.assertGreater(at, sent + 1, '測試前提：倒數有排隊'); self.assertTrue(nxt, '倒數之後還講得下一句'); self.assertGreaterEqual(nxt[0], at + d['duration'])

    def test_a_countdown_the_page_did_not_say_frees_the_time(self):
        s = self.talking(TEN - 0.6); s.until(lambda: s.logs('countdown_cancelled'), 8)
        self.assertEqual(s.logs('countdown_cancelled')[0]['where'], 'page')
        self.assertEqual(s.show.game_event('bladeStart', {'a': '甲', 'b': '乙'}, match=1).get('line'), 'blade_start', '沒有講倒數，不用空等它的長度')

    def test_a_skipped_game_line_is_not_used_up(self):
        s = self.match(TEN - 3); s.show.events['prize'] = {'cooldown': 0, 'lines': [{'line': f'【合成】第{i}句。', 'mood': 'calm', 'duration': 4.5} for i in '一二三']}
        for _ in range(4): self.assertTrue(s.show.game_event('prize', {}, match=1).get('skipped'))
        s.step(9); s.show.game_event('prize', {}, match=1); s.step(0.2)
        self.assertEqual(s.page.heard[-1][2]['text'], '【合成】第一句。')

    def test_reserve_ends_when_the_countdown_never_comes(self):
        """以為剩十秒快到了，但事件一直沒來：最多留到估計時刻之後 3 秒，不會一直不講話。"""
        s = self.match(30)
        s.page.alive_at = s.clock.t + 99
        s.show.ten_at = s.clock.t + 1
        self.assertFalse(s.show._fits({'line': 'x', 'duration': 4}, s.clock.t))
        s.clock.t += 1 + E.COUNT_LATE_S + 0.1
        self.assertTrue(s.show._fits({'line': 'x', 'duration': 4}, s.clock.t))

    def test_bad_remaining_time_is_ignored(self):
        s = self.match(20)
        t = s.show.ten_at
        for bad in (None, 'x', True, float('nan'), float('inf'), -1, 99999, [3]):
            s.show.game_event('alive', {'left': bad}, match=1)
            self.assertEqual(s.show.ten_at, t, bad)


class PausedServerTests(Base):
    def test_pause_around_the_countdown(self):
        """原因三：伺服器停住。恢復時還來得及就講，來不及就取消；絕不在賽後補講。"""
        for before in (0.5, 1, 4, 8, 15):
            for sec in (2, 4, 8, 20, 30):
                with self.subTest(before=before, sec=sec):
                    s = self.match(TEN - before)
                    s.stop_world(sec)
                    self.finish(s)
                    x, c = self.late(s), s.logs('countdown_cancelled')
                    self.assertEqual(len(x) + len(c), 1, (x, c))
                    self.assertTrue(all(v <= E.COUNT_LATE_S for v in x), x)
                    if sec - before <= 2:
                        self.assertEqual(len(x), 1, '來得及就要講')
                    self.assertEqual(len([n for _, n, _ in s.page.heard if n == 'R1a']), 1)


class CancelTests(Base):
    def both(self, s):
        """剩十秒和賽果卡在一起送到，中間沒有計時。"""
        s.show.game_event('tenSeconds', {'tie': False}, match=1)
        s.page.match['ten'] = True; s.page.counts.append({'no': 1, 'ten': s.clock.t, 'end': s.clock.t})

    def test_match_end_cancels(self):
        s = self.match(50); self.both(s)
        s.page.match = None
        s.show.game_event('matchEnd', {'winner': 0, 'margin': 9}, match=1)
        self.finish(s)
        self.cancelled(s, 'server', '比賽已結束')

    def test_match_end_without_ten_seconds_goes_straight_to_the_result(self):
        s = self.match(50); s.page.match = None
        s.show.game_event('matchEnd', {'winner': 0, 'margin': 9}, match=1)
        s.step(4)
        self.assertEqual(s.page.heard[-1][1], 'R1a')
        self.assertIn('沒有收到剩十秒', s.logs('countdown_cancelled')[0]['reason'])

    def test_giving_up_the_match_cancels(self):
        for name, act, why in (('stop', lambda s: s.cmd('stop'), '停止'), ('page', lambda s: s.page.swap(), '放棄'),
                               ('stall', lambda s: s.show.game_event('revealTimeout', {}, match=1), '放棄'),
                               ('goto', lambda s: (s.cmd('take'), s.cmd('goto_cue', cue='M1')), '別的段落'),
                               ('restart', lambda s: (s.cmd('take'), s.cmd('restart_show')), '放棄')):
            with self.subTest(name):
                s = self.match(50); s.show.game_event('tenSeconds', {}, match=1)
                act(s)
                x = s.logs('countdown_cancelled')
                self.assertEqual(len(x), 1, x); self.assertIn(why, x[0]['reason'])
                self.assertIsNone(s.show.pending_game)
                s.step(3); self.assertFalse([n for _, n, _ in s.page.heard if n in ('T1', 'T2')])

    def test_new_match_cancels(self):
        s = self.match(50); s.show.game_event('tenSeconds', {}, match=1)
        s.show._set_stage('starting', s.clock.t, 'start_match')
        self.assertEqual([x['reason'] for x in s.logs('countdown_cancelled')], ['換了一場'])

    def test_page_drops_a_countdown_of_a_finished_match(self):
        """倒數已經送到頁面、還在排隊，比賽就結束：頁面不講並回報；伺服器不用等它講完。"""
        s = self.match(TEN - 0.6)
        s.show.ten_at = None; s.page.alive_at = s.clock.t + 99
        s.page.queue.append({'text': '【合成】很長的一句。', 'duration': 15})
        s.step(17)
        self.cancelled(s, 'page', '已結束')
        self.assertLessEqual(s.show.speaking_until, s.clock.t)

    def test_countdown_waiting_on_the_page_when_the_director_takes_over(self):
        s = self.match(TEN - 0.6)
        s.show.ten_at = None; s.page.alive_at = s.clock.t + 99
        s.page.queue.append({'text': '【合成】很長的一句。', 'duration': 15})
        s.step(2); s.cmd('take'); s.step(1)
        self.cancelled(s, 'page', '切掉')

    def test_same_match_is_noted_once(self):
        s = self.match(50); s.show.game_event('tenSeconds', {}, match=1)
        s.cmd('take'); s.cmd('goto_cue', cue='M1'); s.cmd('release', to='M1')
        s.show.game_event('matchEnd', {'winner': 0, 'margin': 9}, match=1)
        self.assertEqual(len(s.logs('countdown_cancelled')), 1)


class QuestionRecordTests(Base):
    def test_second_question_while_one_waits_is_refused_with_a_record(self):
        s = self.match(TEN - 2)
        self.assertIn('講完倒數', s.show.viewer_question('a', '合成提問')['reason'])
        r = s.show.viewer_question('b', '合成提問')
        self.assertEqual(r['status'], 'skipped'); self.assertIn('在等倒數', s.logs('question')[-1]['reason'])
        s.step(20)
        self.assertEqual(self.asked(s, 'a'), ['deferred', 'ack', 'fallback'])
        self.assertEqual(s.show.viewer_question('b', '合成提問')['status'], 'accepted', '被拒的那題可以再送一次')

    def test_question_never_disappears_without_a_record(self):
        """等倒數的、接了還沒回答的：不管節目怎麼中斷，都留一筆 unanswered。"""
        def halt(s):
            def boom(now): raise RuntimeError('合成')
            s.show._tick_inner = boom
        acts = {'take': lambda s: s.cmd('take'), 'stop': lambda s: s.cmd('stop'), 'page': lambda s: s.page.swap(),
                'close': lambda s: s.show.end_questions('伺服器關閉')}
        for name, act in acts.items():
            for at, first in ((TEN - 2, 'deferred'), (20, 'ack')):
                with self.subTest(name=name, first=first):
                    s = self.match(at); s.show.viewer_question('q', '合成提問')
                    act(s); s.step(1)
                    self.assertEqual(self.asked(s, 'q'), [first, 'unanswered'])
        s = self.match(20); s.show.viewer_question('q', '合成提問'); halt(s); s.step(2)
        self.assertEqual(self.asked(s, 'q'), ['ack', 'unanswered'])


    def test_closing_the_server_records_unanswered_questions(self):
        import server
        srv, httpd = server.build(0, str(HERE / 'examples' / 'synthetic-script.json'), None, sim=True, fake_model=True); httpd.server_close()
        srv.show.start(); self.assertEqual(srv.show.viewer_question('q', '合成提問')['status'], 'accepted'); srv.close()
        self.assertEqual([(x['status'], x.get('reason')) for x in srv.show.events_log if x['kind'] == 'question'][-1], ('unanswered', '伺服器關閉'))


class NumberTests(unittest.TestCase):
    def test_page_server_and_readme_agree(self):
        js = (HERE / 'web' / 'player.js').read_text(encoding='utf-8')
        page = float(re.search(r'const COUNT_LATE_S = ([\d.]+);', js).group(1))
        self.assertLess(page, E.COUNT_LATE_S); self.assertGreaterEqual(page, E.COUNT_LATE_S - 0.3)
        self.assertLess(E.COUNT_OVER_S + E.VOICE_TAIL_S, page, '照規則留的位置，頁面不可以自己又嫌晚')
        self.assertIn(f'剩十秒之後 {E.COUNT_LATE_S:g} 秒內', (HERE / 'README.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
