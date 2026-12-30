"""假播出頁：照 web/player.js 與 web/playstate.js 的行為收指令、開賽、送遊戲事件，配假時鐘，不開瀏覽器。
給規則表測試（test_handback.py）與隨機操作測試（test_random_ops.py）共用。只用引擎對外的介面，所以舊版引擎也能跑。"""
import copy
import itertools

LINE = {'mood': 'calm', 'duration': 3}


def script():
    """合成腳本：段落與正式節目相同（開場、開賽、比賽中、倒數、依賽果的結算、片尾），時間縮短。"""
    def c(cid, t, **kw):
        d = {'id': cid, 'time': t, 'line': f'【合成】{cid}。', **LINE, **kw}
        if kw.get('scene'):
            d.pop('line'); d.pop('duration'); d.pop('mood')
        return d
    need = lambda **w: {'needs': 'match_result', **({'when': w} if w else {})}
    say = lambda t: {'line': f'【合成】{t}。', 'mood': 'calm', 'duration': 2}
    return copy.deepcopy({
        'show_id': 'synthetic-handback', 'version': 1, 'cues': [
            c('A1', 0, safe=True), c('A2', 4), c('M0', 8, start_match=True), c('M1', 12, safe=True), c('M2', 20), c('M3', 28),
            c('T1', 34, on_game='tenSeconds', when={'tie': False}, by=30), c('T2', 34, on_game='tenSeconds', when={'tie': True}, by=30),
            c('R1a', 48, **need(result='p1')), c('R2a', 48, **need(result='p2')), c('R0a', 48, **need(result='draw')),
            c('R1c', 52, **need(result='p1', close=True)), c('R2c', 52, **need(result='p2', close=True)),
            c('R1b', 56, **need(result='p1')), c('R2b', 56, **need(result='p2')), c('RR', 60, **need()),
            c('E1', 64, safe=True), c('E2', 68), c('E3', 72, scene='ending', end=True)],
        'sudden': {
            'viewer_question': {'ack': say('接到'), 'fallback': [say('備援一'), say('備援二')], 'timeout_s': 3, 'ack_s': 2.5},
            'game_stall': {'stall_s': 5, 'first': say('卡住'), 'after_reload': say('重開了'), 'giveup': say('放棄'), 'giveup_cue': 'E1',
                           'reload_timeout_s': 14, 'wake_timeout_s': 120, 'idle': [say('待機一'), say('待機二'), say('待機三')]},
            'prop_fail': {'timeout_s': 1.5, 'first': say('道具一'), 'second': say('道具二')}},
        'events': {'eat_streak': {'cooldown': 8, 'lines': [say('連吃')]}}})


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakePage:
    """目前的播出頁。match：這份遊戲文件正在跑的比賽 {'t', 'ten'}；None＝沒有。shown：觀眾看得到遊戲畫面。"""

    def __init__(self, show, clock, length=36.0, ten_left=10.0, winner=0, margin=9, tie=False):
        self.show, self.clock = show, clock
        self.length, self.ten_left, self.winner, self.margin, self.tie = length, ten_left, winner, margin, tie
        self.got, self.sent = [], []            # 收到的指令、送出的遊戲事件（時刻, 內容）
        self.frozen = self.hidden = False
        self.reload_ok, self.reload_s, self.reload_ack = True, 2.0, True
        self.starts = 0
        self.blocked, self.waiting = False, []  # blocked：伺服器停住，頁面送出的請求都卡在外面（waiting），也收不到指令
        self.late_s, self.mail = 0.0, []        # late_s：倒數與賽果晚這麼多秒才到伺服器（mail：還在路上的）
        self.pick = None                        # 每一場開始時決定勝方與分差；None＝每場都用上面給的
        self.heard = []                         # 真的開始出聲的台詞：(時刻, 內容, 指令)；頁面一次只講一句，其他的排隊
        self.said_no = set()                    # 哪幾場的倒數真的出聲了
        self.counts = []                        # 每一場到了剩十秒的比賽：{'no', 'ten', 'end'}
        self.ok_s = 0.0                         # 這一場正常前進了多久（凍住、背景、新的一場都從零重算）
        self._fresh()

    def _call(self, fn, *a, **kw):
        if self.blocked:
            self.waiting.append((fn, a, kw))
        else:
            fn(*a, **kw)

    def deliver(self):
        """伺服器恢復了：卡在外面的請求依序送達。"""
        q, self.waiting = self.waiting, []
        for fn, a, kw in q:
            fn(*a, **kw)

    def _fresh(self):
        self.after, self.loaded, self.load_at, self.stopped = 0, True, None, False
        self.match, self.begun, self.shown, self.scene, self.title = None, False, False, 'safe', None
        self.start_at, self.wanted, self.reload, self.alive_at = None, False, None, 0.0
        self.no = None                          # 最近一次開賽指令帶的場次編號（舊版沒有這個欄位）
        self.queue, self.talk_until = [], 0.0   # 排隊等著講的句子、正在講的那句到什麼時候
        self.mail, self.waiting = [], []        # 舊頁的請求不會再被採用

    def open(self):
        self.show.page_change('claim', hidden=False); self.show.page_change('loaded')

    # ---- 頁面自己的事 ----
    def swap(self, release=True, load_s=2.0, hidden=False):
        """重新整理：舊頁讓位（或直接消失）、新頁登記；load_s 秒後載入完成（None＝一直載入不完）。"""
        if release:
            self.show.page_change('release')
        self._fresh()
        self.hidden, self.loaded = hidden, False
        self.load_at = None if load_s is None else self.clock() + load_s
        self.show.page_change('claim', hidden=hidden)

    def set_hidden(self, on):
        self.hidden = on
        self.show.game_event('hidden' if on else 'visible')

    def _event(self, name, data=None):
        no = (self.match or {}).get('no')
        self.sent.append((self.clock(), name))
        a, kw = (name, data or {}), ({} if no is None else {'match': no})
        if self.late_s and name in ('tenSeconds', 'matchEnd'):
            self.mail.append((self.clock() + self.late_s, a, kw)); self.late_s = 0.0
        else:
            self._call(self.show.game_event, *a, **kw)

    def _begin(self):
        if self.pick:
            self.winner, self.margin = self.pick()
        self.ok_s = 0.0
        self.match, self.begun, self.shown, self.title = {'t': 0.0, 'ten': False, 'no': self.no}, True, self.scene != 'fallback', None
        self.starts += 1
        self._event('start')

    def _handle(self, d):
        k, now = d['kind'], self.clock()
        self.got.append((now, d))
        if k == 'scene':
            self.scene, self.title = d['scene'], d.get('title')
            if d['scene'] in ('fallback', 'safe'):
                self.start_at, self.wanted = None, False
            if d['scene'] == 'fallback' or d.get('game') == 'off':
                self.shown = False
            elif d.get('game') and d['scene'] == 'main' and self.begun:
                self.shown = True
        elif k == 'subtitle' and not self.stopped:       # 照 player.js 的 queueSub：倒數排到最前面
            self.queue.insert(0 if d.get('countdown') else len(self.queue), d)
            if len(self.queue) > 3:
                self.queue.pop(1 if self.queue[0].get('countdown') else 0)
        elif k == 'clear_subtitle':
            self._cut()
        elif k == 'start_match' and not self.stopped:
            self.no = d.get('match')
            if self.reload or not self.loaded:
                self.wanted = True
            else:
                self.start_at = now + 0.7
        elif k == 'reload_game' and not self.stopped:
            self.start_at, self.wanted = None, False
            self.reload = {'seq': d['seq'], 'at': now + self.reload_s, 'ok': self.reload_ok and not d.get('fail'), 'ack': self.reload_ack}
        elif k == 'takeover':
            self.start_at, self.wanted = None, False
        elif k == 'stop':
            self.stopped, self.start_at, self.wanted = True, None, False
            self._cut()
        elif k == 'fx':
            self._call(self.show.ack, d['seq'], 'done')

    def _cut(self):
        q, self.queue, self.talk_until = self.queue, [], 0.0
        for d in q:
            if d.get('countdown'):
                self._drop(d, 'cut')

    def _drop(self, d, why):
        self._call(self.show.game_event, 'countdownDropped', {'match': d['countdown'], 'why': why})

    def left(self):
        return self.length - self.match['t'] if self.match else 0.0

    def _speak(self, now):
        """照 player.js 的 drainSubs：上一句講完才講下一句；倒數輪到時才判斷來不來得及。"""
        while self.queue and now >= self.talk_until:
            d = self.queue.pop(0)
            if d.get('countdown') and (not self.match or self.match['no'] != d['countdown'] or self.left() < self.ten_left - 2.8):
                self._drop(d, 'late' if self.match and self.match['no'] == d['countdown'] else 'over')
                continue
            self.talk_until = now + d['duration']
            self.heard.append((now, d['text'][4:-1], d))
            if d['text'][4:-1] in ('T1', 'T2') and self.match:
                self.said_no.add(self.match['no'])

    def step(self, dt):
        now = self.clock()
        if self.load_at is not None and now >= self.load_at:
            self.loaded, self.load_at = True, None
            self._call(self.show.page_change, 'loaded')
        for x in [x for x in self.mail if now >= x[0]]:
            self.mail.remove(x); self._call(self.show.game_event, *x[1], **x[2])
        for d in [] if self.blocked else self.show.next_directives(self.after):
            self.after = max(self.after, d['seq'])
            self._handle(d)
        if self.reload and now >= self.reload['at']:
            r, self.reload = self.reload, None
            self.match, self.begun, self.shown = None, False, False       # 換了一份新的遊戲文件
            if r['ack']:
                self._call(self.show.ack, r['seq'], 'done' if r['ok'] else 'failed', '' if r['ok'] else '模擬')
            if self.wanted and r['ok']:
                self.wanted, self.start_at = False, now + 0.7
        if self.loaded and self.wanted and not self.reload:
            self.wanted, self.start_at = False, now + 0.7
        if self.start_at is not None and now >= self.start_at:
            self.start_at = None
            self._begin()
        self._speak(now)
        m = self.match
        if not m or self.frozen or self.hidden or self.stopped:
            self.ok_s = 0.0
        else:
            m['t'] += dt
            self.ok_s += 0 if self.blocked else dt
            if not m['ten'] and m['t'] >= self.length - self.ten_left:
                m['ten'] = True
                self.counts.append({'no': m['no'], 'ten': now, 'end': None})
                self._event('tenSeconds', {'tie': self.tie})
            if m['t'] >= self.length:
                self.counts[-1]['end'] = now
                self._event('matchEnd', {'winner': self.winner, 'margin': self.margin})
                self.match = None
            elif now - self.alive_at >= 1.0:
                self.alive_at = now
                self._call(self.show.game_event, 'alive', {'left': self.left()}, **({} if m['no'] is None else {'match': m['no']}))


class Stage:
    """節目＋假播出頁＋假時鐘。wakes 收喚醒代號；cmd() 送導播指令並記住 lease。"""

    def __init__(self, engine, data=None, dt=0.1, **page):
        self.clock, self.dt = Clock(), dt
        self.wakes, self.notices, self.data = [], [], data or script()
        self.show = engine.Show(copy.deepcopy(self.data), clock=self.clock, wake=lambda e: (self.wakes.append(e), True)[1],
                                notify=lambda e: (self.notices.append(e), True)[1])
        self.page = FakePage(self.show, self.clock, **page)
        self.lease, self._n = None, itertools.count()
        self.tick_first = lambda: True          # 停住之後，計時和卡在外面的請求誰先處理
        self.page.open()

    def cmd(self, name, **kw):
        if name not in ('take', 'stop'):
            kw.setdefault('lease', self.lease)
        r = self.show.command({'cmd': name, 'cmd_id': f'c{next(self._n)}', **kw})
        if r.get('lease'):
            self.lease = r['lease']
        return r

    def step(self, seconds, each=None):
        for _ in range(int(round(seconds / self.dt))):
            self.clock.t += self.dt
            if self.page.blocked:                # 剛從停住恢復
                self.page.blocked = False
                if self.tick_first():
                    self.show.tick()
                self.page.deliver()
            self.page.step(self.dt)
            self.show.tick()
            if each:
                each()

    def stop_world(self, seconds):
        """伺服器整個停住 seconds 秒：不計時、不收請求；瀏覽器照常往前走。下一次 step 才恢復。"""
        self.page.blocked = True
        for _ in range(int(round(seconds / self.dt))):
            self.clock.t += self.dt
            self.page.step(self.dt)

    def until(self, ok, limit=300):
        t0 = self.clock.t
        while not ok():
            if self.clock.t - t0 > limit:
                raise AssertionError(f'{limit} 秒內沒有等到；{self.show.state()}')
            self.step(self.dt)
        return round(self.clock.t - t0, 1)

    def start(self, at=0.0):
        self.show.start()
        self.step(at)
        return self

    def logs(self, kind):
        return [x for x in self.show.events_log if x['kind'] == kind]

    def said(self, since=0):
        """播出頁收到的台詞（去掉「【合成】」與句點），依序。"""
        return [d['text'][4:-1] for t, d in self.page.got if d['kind'] == 'subtitle' and t >= since]

    def got(self, kind, since=0):
        return [d for t, d in self.page.got if d['kind'] == kind and t >= since]
