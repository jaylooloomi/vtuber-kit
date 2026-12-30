"""隨機操作測試的本體。`python random_ops.py <offline-show 資料夾> <起始種子> <幾組>` 可指定任何一版引擎；
test_random_ops.py 跑固定的一批。每一組：固定種子、隨機混合導播指令與播出頁的各種狀況，每一步檢查恆真條件；
操作停下後再走 10 分鐘，必須到片尾、停止，或在等導播而且這一次等待有喚醒過。
也混入：寫紀錄檔變慢、伺服器整個停住一段時間、同一頁重打時上一場的倒數或賽果晚到、比賽中多次提問、剩十秒之前停住、剩十秒前後事件不斷。
倒數一律看假播出頁真的出聲的時刻：剩十秒之後 3 秒內、同一場還在進行才可以；沒有講就要有取消的紀錄。每一場的勝方與分差各自隨機。"""
import json
import random
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakepage import Stage, script  # noqa: E402
from slowfiles import SlowLog  # noqa: E402

DATA = script()
IDS = [c['id'] for c in DATA['cues']]
START = IDS.index('M0')
SETTLE = [c['id'] for c in DATA['cues'] if c.get('needs')]
LAST_SETTLE = IDS.index(SETTLE[-1])


def show_ok(s):
    return s.show.controller == 'director' and s.show.phase == 'director'


class Broken(Exception):
    pass


class Run:
    def __init__(self, engine, seed):
        r = self.r = random.Random(seed)
        self.s = Stage(engine, DATA, dt=0.25, winner=r.choice([0, 1, 2]), margin=r.choice([5, 60]), tie=r.random() < 0.3)
        self.s.show.idle_rng = random.Random(seed)
        self.s.page.pick = lambda: (r.choice([0, 1, 2]), r.choice([5, 60]))
        self.s.tick_first = lambda: r.random() < 0.5
        self.log = self.s.show.log_path = SlowLog(sleep=self.slept)
        self.stalls = 0
        self.trace, self.boom, self.phase = [], 0, 'ready'
        self.nwait, self.stage = 0, 'none'
        self.over_open = False          # 賽果已出，之後沒有導播明確要重打
        self.goto = None                # 還沒用掉的 goto_cue：交還沒指定位置時從這裡接回
        self.emitted = set()            # 這一場引擎播出過的結算句（剛送出就換頁，頁面收不到，也算播過、不補講）
        self.handed = False             # 這一場進行中時交還過：台詞要跟上比賽（沒接手的演出照節目時間，不檢查）
        self.settled = {}               # 這一場每一句結算播了幾次
        self.exempt = {}                # 導播明確指定重播的結算句：多給一次
        self.jumped = False             # 導播跳過或放棄過：片尾前不要求結算講齊
        self.i = self.h = 0
        self.asked = []                 # 接受過的提問：最後都要有回答，或留下沒回答的紀錄
        inner = self.s.show._tick_inner
        def maybe(now):
            if self.boom > 0:
                self.boom -= 1
                raise RuntimeError('隨機測試')
            inner(now)
        self.s.show._tick_inner = maybe

    def slept(self, sec):
        """紀錄檔的某個動作要花 sec 秒：卡住的是哪一條執行緒，就是誰停住。節目自己在寫就是整個伺服器停住；背景執行緒在寫，節目照走。"""
        if threading.current_thread() is threading.main_thread():
            self.s.stop_world(sec)
        else:
            time.sleep(0.001)

    def note(self, *a):
        self.trace.append((round(self.s.clock.t - 1000, 2),) + a)

    def fail(self, what):
        raise Broken(what)

    # ---- 恆真條件 ----
    def check(self):
        s, show = self.s, self.s.show
        stage = getattr(show, 'stage', None)
        if show.cue_id == 'M0':
            self.emitted = set()
        elif show.cue_id in SETTLE:
            self.emitted.add(show.cue_id)
        if show.phase != self.phase:
            if show.phase == 'waiting_director':
                self.nwait += 1
            self.note('phase', show.phase, show.cue_id)
            self.phase = show.phase
        if show.phase == 'waiting_director' and len(s.wakes) < self.nwait:
            self.fail(f'第 {self.nwait} 次等導播沒有喚醒（代號 {s.wakes}）')
        if len(s.wakes) > self.nwait:
            self.fail(f'等了 {self.nwait} 次，喚醒 {len(s.wakes)} 次：{s.wakes}')
        if len(set(s.wakes)) != len(s.wakes):
            self.fail(f'喚醒代號重複：{s.wakes}')
        if stage is not None and show.controller == 'program' and show.phase == 'running' \
                and START < show.cursor <= LAST_SETTLE and stage not in ('starting', 'playing', 'over'):
            self.fail(f'在比賽段落但比賽狀態是 {stage}')
        n = sum(1 for x in show.events_log if x['kind'] == 'game_stall')
        if n > self.stalls and s.page.match and s.page.ok_s > 2:      # 遊戲正常前進超過 2 秒（扣掉伺服器停住的時間）
            self.fail('比賽好好的，卻判定卡住')
        self.stalls = n
        heard, self.h = s.page.heard[self.h:], len(s.page.heard)
        for t, cid, d in heard:
            if cid in ('T1', 'T2'):
                m = s.page.match
                if not m or not m['ten']:
                    self.fail('倒數出聲時比賽已經結束，或還沒到最後十秒')
                if s.page.left() < s.page.ten_left - 3 - s.dt:
                    self.fail(f'倒數太晚：剩 {s.page.left():.1f} 秒才出聲')
        got, self.i = s.page.got[self.i:], len(s.page.got)
        for t, d in got:
            if d['kind'] == 'start_match':
                if self.over_open:
                    self.fail('賽果已出，沒有人要求重打，卻又開一場')
                self.settled, self.exempt, self.handed = {}, {}, False
            elif d['kind'] == 'subtitle':
                cid = d['text'][4:-1]
                if cid in SETTLE:
                    self.settled[cid] = self.settled.get(cid, 0) + 1
                    if self.settled[cid] > 1 + self.exempt.get(cid, 0):
                        self.fail(f'結算句 {cid} 這一場播了 {self.settled[cid]} 次')
                    if cid not in self.expected():
                        self.fail(f'賽果是 {s.page.winner}/{s.page.margin}，卻講了 {cid}')
                    if s.page.match and not s.page.reload:
                        self.fail(f'比賽還在進行就講結算 {cid}')
                if cid in ('T1', 'T2') and s.page.match and not s.page.match['ten']:
                    self.fail('這一場還沒到最後十秒就講倒數')
                if cid in ('T1', 'T2') and self.over_open and self.handed:
                    self.fail('比賽已結束才講倒數')
            elif d['kind'] == 'scene' and d.get('game') == 'live' and 'playing' not in (stage, self.stage):   # 送出當時或收到時
                self.fail(f'比賽狀態 {stage} 卻要求露出比賽')
        self.stage = stage

    def expected(self):
        w = {0: '1', 1: '2'}.get(self.s.page.winner, '0')
        close = self.s.page.margin <= 25
        return {c for c in SETTLE if c == 'RR' or (c[1] == w and (c[2] != 'c' or close))}

    def step(self, seconds):
        def each():
            n = sum(1 for _, e in self.s.page.sent[-3:] if e == 'matchEnd')
            if n and self.s.show.match['result'] is not None:
                self.over_open = True
            self.check()
        self.s.step(seconds, each)

    # ---- 隨機操作 ----
    def explicit(self, cid):
        """導播明確指定接回點。"""
        if IDS.index(cid) <= START:
            self.over_open = self.jumped = False      # 明確要重打
        else:
            self.jumped = True
        if cid in SETTLE:
            self.exempt[cid] = self.exempt.get(cid, 0) + 1

    def ask(self):
        qid = f'q{len(self.asked)}-{len(self.trace)}-{len(self.s.show.events_log)}'
        ok = self.s.show.viewer_question(qid, '隨機')['status']
        if ok == 'accepted':
            self.asked.append(qid)
        return ok

    def near(self, before):
        """走到剩十秒之前 before 秒。"""
        s = self.s; m = s.page.match
        while m and s.page.match is m and s.page.left() > s.page.ten_left + before and not s.page.frozen and not s.page.hidden:
            self.step(0.25)

    def records(self):
        """收到剩十秒的每一場：倒數有出聲，或有取消的紀錄（送到頁面之後才換頁的例外：頁面沒了，看 page_wait）。接受過的提問都有下文。"""
        s = self.s
        done = {x['match'] for x in s.logs('countdown_cancelled')} | s.page.said_no
        n = 0
        for i, x in enumerate(s.show.events_log):
            if x['kind'] == 'match_start':
                n = x.get('match', n + 1)
            elif x['kind'] == 'game_trigger' and n not in done and not any(y['kind'] in ('page_wait', 'stop') for y in s.show.events_log[i:i + 60]):
                self.fail(f'第 {n} 場收到剩十秒，倒數沒講也沒有取消的紀錄')
        end = {x.get('event_id') for x in s.logs('question') if x['status'] in ('answered', 'fallback', 'unanswered')}
        if set(self.asked) - end:
            self.fail(f'提問沒有下文：{sorted(set(self.asked) - end)}')

    def op(self):
        r, s = self.r, self.s
        director = s.show.controller == 'director'
        acts = ['page', 'nopage', 'hide', 'freeze', 'question', 'boom', 'eat', 'badreload', 'slowlog', 'slowlog', 'pause', 'pause'] + ['calm'] * 3
        acts += ['ask_many', 'ask_many', 'ten_pause', 'ten_pause', 'ten_busy', 'ten_ask'] if s.page.match and not s.page.reload and not director else []
        acts += ['replay'] * 3 if s.page.match and not s.page.reload else []
        acts += (['release'] * 6 + ['goto', 'reload', 'scene', 'say', 'restart', 'expire']) if director else ['take'] * 7
        if r.random() < 0.01:
            acts = ['stop']
        a = r.choice(acts)
        if a == 'take':
            ttl = r.choice([5, 20, 60, 120]); self.note(a, ttl, s.cmd('take', by='t', ttl=ttl)['status'])
        elif a == 'release':
            to = r.choice([None] * len(IDS) + IDS)
            if to or self.goto:
                self.explicit(to or self.goto)
            self.goto = None
            self.note(a, to, s.cmd('release', **({'to': to} if to else {}))['reason'])
            self.handed = s.page.match is not None and s.show.cursor > START
        elif a == 'goto':
            cid = self.goto = r.choice(IDS); self.note(a, cid, s.cmd('goto_cue', cue=cid)['status'])
        elif a == 'restart':
            self.note(a, s.cmd('restart_show')['status'])
            self.over_open, self.jumped, self.goto = False, False, None
        elif a == 'reload':
            self.note(a, s.cmd('reload_game')['status'])
        elif a == 'scene':
            sc = r.choice(['main', 'fallback', 'safe']); self.note(a, sc, s.cmd('scene', scene=sc)['status'])
        elif a == 'say':
            s.cmd('say', text='隨機')
        elif a == 'expire':
            self.note(a); self.step(125)
        elif a == 'stop':
            self.note(a); s.cmd('stop')
        elif a == 'page':
            kw = {'release': r.random() < 0.7, 'load_s': r.choice([1, 3, 12, 29]), 'hidden': r.random() < 0.1}
            self.note(a, kw); s.page.swap(**kw)
        elif a == 'nopage':
            self.note(a); s.page.swap(load_s=None)
        elif a == 'hide':
            self.note(a, not s.page.hidden); s.page.set_hidden(not s.page.hidden)
        elif a == 'freeze':
            s.page.frozen = not s.page.frozen; self.note(a, s.page.frozen)
        elif a == 'question':
            self.note(a, self.ask())
        elif a == 'ask_many':                        # 比賽中連續提問 3～6 次，每次等上一題講完
            n = r.randint(3, 6); self.note(a, n)
            for _ in range(n):
                self.ask(); self.step(r.choice([8.5, 9, 10]))
        elif a in ('ten_pause', 'ten_busy', 'ten_ask'):
            before = r.choice([0.5, 1, 2, 3, 5, 8]); self.near(before); self.note(a, before)
            if a == 'ten_pause':
                s.stop_world(r.choice([2, 4, 8, 20, 30]))
            elif a == 'ten_ask':
                self.ask(); self.step(r.choice([0, 1])); self.ask()
            for _ in range(48 if a == 'ten_busy' else 0):
                s.show.game_event('eat_streak', {'a': 'x', 'b': 'y'}); self.step(0.25)
        elif a == 'boom':
            self.boom = r.choice([1, 3, 5, 9, 40]); self.note(a, self.boom)
        elif a == 'slowlog':
            self.log.slow = {r.choice(['open', 'write', 'flush']): r.choice([1.5, 4, 8, 20])}; self.note(a, dict(self.log.slow)); self.log.arm()
        elif a == 'pause':
            sec = r.choice([0.75, 1.5, 4, 8, 20]); self.note(a, sec); s.stop_world(sec)
        elif a == 'replay':                          # 同一頁重打：舊的一場快到最後十秒或快結束，它的事件可能晚到
            if not director:
                s.cmd('take', by='t', ttl=120)
            left = r.choice([10.5, 11, 0.5, 1]); m = s.page.match
            while m and s.page.match is m and m['t'] < s.page.length - left and not s.page.frozen and not s.page.hidden and show_ok(s):
                self.step(0.25)
            s.page.late_s = r.choice([0, 0, 1.5, 3]); self.step(r.choice([0, 0.25, 1]))
            self.explicit('M0'); self.goto = None; self.note(a, left, s.page.late_s, s.cmd('release', to='M0')['reason'])
            self.handed = False
        elif a == 'eat':
            s.show.game_event('eat_streak', {'a': 'x', 'b': 'y'})
        elif a == 'badreload':
            s.page.reload_ok, s.page.reload_ack = r.random() < 0.5, r.random() < 0.8
            s.page.reload_s = r.choice([1, 4, 10]); self.note(a, s.page.reload_ok, s.page.reload_ack)

    def run(self):
        r, s, show = self.r, self.s, self.s.show
        show.start()
        self.step(r.uniform(0, 50))
        for _ in range(r.randint(3, 14)):
            if show.phase in ('stopped', 'ending'):
                break
            self.op(); self.check()
            self.step(r.choice([0.25, 1, 3, 8, 20, 35]))
        self.note('操作結束', show.phase, show.cue_id)
        t0 = s.clock.t
        while s.clock.t - t0 < 600 and show.phase not in ('stopped', 'ending'):
            self.step(5)
        if show.phase not in ('stopped', 'ending', 'waiting_director'):
            self.fail(f'10 分鐘後還停在 {show.phase}，cue {show.cue_id}')
        if show.phase == 'ending' and self.over_open and not self.jumped and not self.s.logs('giveup'):
            miss = self.expected() - self.emitted
            if miss:
                self.fail(f'漏講結算句 {sorted(miss)}')
        self.step(6 if show.phase == 'ending' else 0.5)
        self.records()
        if hasattr(show, 'close_log') and show.close_log(10):
            self.fail('紀錄沒有寫完')
        if [json.loads(x) for x in self.log.lines()] != show.events_log:
            self.fail('紀錄檔和記憶體裡的順序或內容不同')
        return show.phase


def batch(engine, seeds):
    """回傳 (各種結局的組數, [(種子, 哪裡不對, 經過)])。"""
    ends, bad = {}, []
    for n in seeds:
        x = Run(engine, n)
        try:
            e = x.run()
        except Broken as err:
            bad.append((n, str(err), x.trace)); e = '不合格'
        ends[e] = ends.get(e, 0) + 1
    return ends, bad


if __name__ == '__main__':
    root, a, n = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    sys.path.insert(0, str(Path(root).resolve()))
    from show import engine as E
    t = time.time(); ends, bad = batch(E, range(a, a + n))
    print(json.dumps({'ends': ends, 'bad': bad, 'sec': round(time.time() - t, 1)}, ensure_ascii=False))
