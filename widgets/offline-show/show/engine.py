"""離線主播的核心狀態機。時鐘可注入，測試用假時鐘加速；不碰 HTTP、不碰畫面。

重點規則：
- 主線依 show_time 播 cue；突發事件發生時主線凍結（held），處理完再接回。
- 同一時間只有一方有控制權：program（程式）或 director（導播，需 lease）。
- 所有 HTTP 或 CLI 指令都先過白名單，產生唯一回執，同 cmd_id 只執行一次。
- 同一事件只喚醒導播一次；喚醒指令以參數陣列執行，不經 shell，參數裡不放觀眾留言。
"""
import json
import os
import random
import re
import secrets
import shlex
import subprocess
import threading
import time
from collections import defaultdict
from pathlib import Path

from . import script as S

REG = S.REGISTRY
WHITELIST = {'take', 'renew', 'release', 'goto_cue', 'say', 'scene', 'reload_game', 'restart_show', 'stop'}
LEASE_CMDS = WHITELIST - {'take', 'stop'}
# 重新載入的時限（秒）：播出頁最長 < 伺服器等待 < 導播指令逾時。Show 建立時檢查腳本的值落在中間（不在就拒絕啟動）。
PAGE_RELOAD_MAX_S = 11       # 播出頁：說話 6 + 清字幕保險 1 + 載入 3 + 畫面順暢 1（web/reloadgate.js 的 LIMITS 加總；測試對照）
RELOAD_WAIT_DEFAULT_S = 14   # 伺服器等播出頁的重開回執（腳本 game_stall.reload_timeout_s 沒寫時用這個）
CMD_TIMEOUT_DEFAULT_S = 30   # 導播指令逾時（仍是 accepted 的指令，最後的保險）
START_WAIT_S = 20            # 等遊戲 game_start 的時限：交還或重開後，播出頁最長 11 秒（含開賽延後）才會開賽，超過才當成卡住
PAGE_LOAD_MAX_S = 30.0       # 換播出頁：舊頁讓位後沒有新頁、或新頁在前景這麼久還沒載入完成，就進入等導播
SAY_NOT_READY = '播出頁還沒載入完成，請稍後再說'
PAGE_GONE = '播出頁已更換'     # 換頁時還沒有回執的重開，用這個原因回報失敗
RELOAD_CAP = 2              # 同一段比賽自動重開的上限；第 3 次卡住停在備援並通知導播（導播 release 或下一段比賽才歸零）
DEFAULT_LINE_S = 4.0
VOICE_GAP_S = 0.25      # 語音播完後留的小間隔，下一句才接
VOICE_TAIL_S = 0.6      # 播出頁是輪詢取得台詞，從伺服器發出到瀏覽器開始播約 0.4～0.5 秒；這段要算進「還在講」，否則下一句會切掉上一句
TICK_HALT_N = 5   # 計時連續失敗這麼多次就進安全畫面
PLACEHOLDER = {'line': '（未設定台詞）', 'mood': 'calm'}   # 腳本漏寫突發事件台詞時才會出現
EVENT_COOLDOWN_S = 8.0
WATCH_STALE_S = 3.0     # 值班的 watch 心跳超過這麼久沒有回報，就視為值班中斷，改用外部喚醒
WATCH_TAKE_S = 20.0      # 值班已通知後，這麼久內沒人 take，就改用外部喚醒
TTL_DEFAULT_S = 60.0    # take 沒帶 --ttl 時的 lease 長度
TTL_MIN_S, TTL_MAX_S = 5.0, 120.0
IDLE_GAP_MIN_S, IDLE_GAP_MAX_S = 3.0, 5.0   # 備援待機台詞：每句語音結束後隔 3～5 秒再播下一句


def default_wake(event_id):
    """讀取環境變數 OFFLINE_SHOW_WAKE_CMD（JSON 陣列）。沒設定就回傳 False，改走備援流程。"""
    raw = os.environ.get('OFFLINE_SHOW_WAKE_CMD', '').strip()
    if not raw:
        return False
    try:
        argv = json.loads(raw)
        assert isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv)
    except (ValueError, AssertionError):
        return False
    env = dict(os.environ, OFFLINE_SHOW_EVENT_ID=event_id)
    try:
        subprocess.Popen(argv, shell=False, stdin=subprocess.DEVNULL, env=env, close_fds=True)
    except OSError:
        return False
    return True


def default_notify(event_id):
    """提醒（不要求接手）：讀取環境變數 OFFLINE_SHOW_NOTIFY_CMD（JSON 陣列）。沒設定就只記錄、回傳 False。
    與喚醒不同：提醒不會讓導播接手，接收的程式只能看、不能 take。"""
    raw = os.environ.get('OFFLINE_SHOW_NOTIFY_CMD', '').strip()
    if not raw:
        return False
    try:
        argv = json.loads(raw)
        assert isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv)
    except (ValueError, AssertionError):
        return False
    env = dict(os.environ, OFFLINE_SHOW_EVENT_ID=event_id)
    try:
        subprocess.Popen(argv, shell=False, stdin=subprocess.DEVNULL, env=env, close_fds=True)
    except OSError:
        return False
    return True


class Show:
    def __init__(self, script, clock=time.monotonic, wake=None, ask=None, log_path=None, notify=None,
                 lease_ttl=TTL_DEFAULT_S, cmd_timeout=CMD_TIMEOUT_DEFAULT_S, wake_timeout=None, voices=None, idle_rng=None):
        self.voices = voices or {}    # 文字 → {'file', 'sec'}：來自 rehearsal-local/voice/manifest.json
        self.s = script
        self.cues = {c['id']: c for c in script['cues']}
        self.order = [c['id'] for c in script['cues']]
        starts = [c['id'] for c in script['cues'] if c.get('start_match')]
        if len(starts) > 1:   # 第二段故障會回到第一個開賽點、計數互相清零；目前只支援一個開賽點，寫明原因擋下
            raise ValueError(f'劇本有 {len(starts)} 個開賽點（{", ".join(starts)}），只能有一個：'
                             '多段故障會回到第一個開賽點，各段的重開次數會被清零')
        self.sud = script.get('sudden', {})
        self.events = script.get('events', {})
        self.clock = clock
        self.wake_fn = wake or default_wake
        self.notify_fn = notify or default_notify
        self.ask = ask
        self.log_path = Path(log_path) if log_path else None
        self.lock = threading.RLock()
        self._file_lock = threading.Lock()   # show.jsonl 只在這裡寫，請求執行緒與引擎執行緒寫入不交錯
        self._tick_errors = 0
        self._game_start_logged = False
        self.lease_ttl = lease_ttl
        self.cmd_timeout = cmd_timeout
        self.reload_wait = float(self.sud.get('game_stall', {}).get('reload_timeout_s', RELOAD_WAIT_DEFAULT_S))
        if not PAGE_RELOAD_MAX_S < self.reload_wait < self.cmd_timeout:
            raise ValueError(f'重新載入時限不一致：播出頁最長 {PAGE_RELOAD_MAX_S} 秒、伺服器等待 {self.reload_wait:g} 秒、'
                             f'導播指令逾時 {self.cmd_timeout:g} 秒，需要 播出頁 < 伺服器 < 導播')
        if not PAGE_RELOAD_MAX_S + 1 < START_WAIT_S < self.cmd_timeout:
            raise ValueError(f'等開賽時限不一致：播出頁重開最長 {PAGE_RELOAD_MAX_S} 秒（另加開賽延後），'
                             f'等開賽 {START_WAIT_S:g} 秒，導播指令逾時 {self.cmd_timeout:g} 秒')
        self.wake_timeout = wake_timeout if wake_timeout is not None else self.sud.get('game_stall', {}).get('wake_timeout_s', 120)
        self.phase = 'ready'          # ready / running / held / waiting_director / director / paused / stopped / ending
        self.controller = 'program'
        self.lease = None             # {'id','holder','expires'}
        self.cursor = 0
        self.show_time = 0.0
        self.last_tick = None
        self.cue_id = None
        self.last_safe = self.order[0]
        self.scene = None
        self.match = {'active': False, 'last_event': 0.0, 'result': None}
        # 播出頁：是否在背景（hidden／since／n）、是否已載入、有沒有登記過、換過幾次
        self.page = {'hidden': False, 'since': None, 'n': 0, 'loaded': False, 'seen': False, 'swaps': 0}
        self.swap = None              # 等播出頁：{'n', 'claimed', 'wait_s'}；None＝沒有在等（見 page_change）
        self.page_match = False       # 目前這一頁上有沒有進行中的比賽（收到 start 才算；結束、重開、換頁後沒有）
        self.match_stage = None       # 這一場節目的比賽：None＝還沒開過、'open'＝開過還沒分出勝負、'over'＝已分出勝負（只給標題卡用）
        self._giveup_noted = None     # 等播出頁期間等導播的期限已到：記過的那個期限（同一個期限只記一筆）
        self.seg_reloads = 0          # 同一段比賽已自動重開的次數（RELOAD_CAP）
        self.seg_cue = None           # 目前這一段比賽的開賽 cue；重開跳回同一個 cue 不算新的一段
        self.held = None
        self.pending_game = None      # 等待中的遊戲觸發事件（例如 tenSeconds），由 on_game 的 cue 取用
        self.resume_cue = None        # goto_cue 設定的接回點；release 沒指定 --to 時用它
        self.budget = {'calls': 0, 'max': 1}
        self.seen_events = set()
        self.woken = set()
        self.disabled_props = set()
        self.prop_fail = defaultdict(int)
        self.line_idx = defaultdict(int)
        self.event_cool = {}
        self.speaking_until = 0.0
        self.speaking_mood = 'calm'
        self.outbox = []
        self.seq = 0
        self.waits = {}
        self.commands = {}
        self.handovers = []
        self.events_log = []
        self.fault = {'game_freeze': False, 'reload_fail': False, 'prop_no_receipt': False}
        self.start_cursor = self._find_start_cursor()
        self._wake_deadline = 0.0
        self.watch = None            # 值班登記：{'state': 'standby'|'notified', 'last': 時間, 'event': 事件 ID}
        self.wake_pending = None     # 已交給值班的喚醒：{'event': ..., 'since': ...}
        self.director_event = None   # 目前等導播的突發事件 ID
        self.stall_n = 0
        # 備援待機台詞（選填）：等導播時輪播；12 句一輪、輪內不重複、跨輪不連續重複
        self.idle_rng = idle_rng or random.Random()
        self._idle_pool = list(self.sud.get('game_stall', {}).get('idle') or [])
        self._idle_order = []
        self._idle_last = None
        self.idle_on = False
        self.idle_next = None

    # ---------- 紀錄 ----------
    def _log(self, ev, **kv):
        now = self.clock()
        rec = {'t': round(now, 3), 'wall': time.strftime('%Y-%m-%dT%H:%M:%S'), 'kind': ev, **kv}
        self.events_log.append(rec)
        if len(self.events_log) > 5000:
            del self.events_log[:1000]
        if self.log_path:
            line = json.dumps(rec, ensure_ascii=False) + '\n'
            with self._file_lock:
                with self.log_path.open('a', encoding='utf-8') as f:
                    f.write(line)
        return rec

    def _find_start_cursor(self):
        for i, cid in enumerate(self.order):
            if self.cues[cid].get('start_match'):
                return i
        return 0

    # ---------- 輸出給播出頁 ----------
    def _send(self, kind, now, timeout=None, on_done=None, on_fail=None, **payload):
        self.seq += 1
        if kind == 'reload_game':
            self.page_match = False
        self.outbox.append({'seq': self.seq, 'kind': kind, **payload})
        if len(self.outbox) > 300:
            del self.outbox[:100]
        if timeout is not None:
            self.waits[self.seq] = {'deadline': now + timeout, 'on_done': on_done, 'on_fail': on_fail, 'kind': kind}
        return self.seq

    def next_directives(self, after):
        with self.lock:
            return [d for d in self.outbox if d['seq'] > after]

    def ack(self, seq, status, reason=''):
        with self.lock:
            now = self.clock()
            w = self.waits.pop(seq, None)
            if w is None:
                return {'ok': False, 'reason': '沒有等待中的回執'}
            if w['kind'] == 'reload_game':
                self.page_match = False   # 重開後是新的遊戲，還沒有比賽
            if status == 'done':
                if w['on_done']: w['on_done'](now)
            else:
                if w['on_fail']: w['on_fail'](reason or status)
            self._log('ack', seq=seq, kind=w['kind'], status=status, reason=reason)
            return {'ok': True}

    # ---------- 主線 ----------
    def start(self):
        with self.lock:
            if self.phase != 'ready':
                return False
            self.phase = 'running'
            self.cursor = 0
            self.show_time = 0.0
            self._page_loaded(self.clock())   # 開始鈕只在載入完成後才出現，能按開始就是已載入
            self._log('start')
            return True

    def _line_of(self, obj):
        text = obj['line']
        v = self.voices.get(text)
        if v:   # 有預先產好的語音：字幕時間 = 語音長度 + 小間隔；語音檔名由文字決定
            return {'text': text, 'mood': obj.get('mood', 'calm'), 'pose': obj.get('pose'),
                    'duration': round(v['sec'] + VOICE_GAP_S, 2), 'voice': v['file']}
        return {'text': text, 'mood': obj.get('mood', 'calm'), 'pose': obj.get('pose'),
                'duration': obj.get('duration') or DEFAULT_LINE_S, 'voice': obj.get('voice')}

    def _subtitle(self, obj, now):
        d = self._line_of(obj)
        self.speaking_until = now + d['duration'] + VOICE_TAIL_S
        self.speaking_mood = d['mood']
        self._send('subtitle', now, text=d['text'], mood=d['mood'], pose=d['pose'], duration=d['duration'],
                   voice=d['voice'])
        self._log('subtitle', text_len=len(d['text']), mood=d['mood'], pose=d['pose'], voice=d['voice'],
                  duration=d['duration'])
        return d

    def _scene(self, name, now):
        if self.scene != name:
            self.scene = name
            self._send('scene', now, scene=name, **self._title())
            self._log('scene', scene=name)

    def _title(self):
        """換過播出頁之後，場景指令一起帶標題卡要寫什麼（新頁不知道之前演到哪裡）：
        'over'＝比賽結束、'paused'＝比賽暫停中。開演前、或沒換過頁就不帶，頁面照舊。"""
        if not self.page['swaps'] or self.phase == 'ready':
            return {}
        settle = max((i for i, c in enumerate(self.order) if self.cues[c].get('needs') == 'match_result'), default=len(self.order))
        if self.phase == 'ending' or self.cursor > settle:
            return {'title': 'over'}
        if self.match_stage is None or self.cursor < self.start_cursor:
            return {}
        return {'title': 'over' if self.match_stage == 'over' and self.cursor > self.start_cursor else 'paused'}

    def _fx(self, obj, now, source):
        """道具與音效。沒有素材就 skipped，不影響台詞。"""
        sfx = obj.get('sfx')
        if sfx:
            reason = REG['sfx'][sfx].get('reason', '無素材')
            if REG['sfx'][sfx].get('file') is None:
                self._log('receipt', item=sfx, status='skipped', reason=reason, source=source)
        prop = obj.get('prop')
        if prop:
            info = REG['props'][prop]
            if prop in self.disabled_props:
                self._log('receipt', item=prop, status='skipped', reason='本場已停用', source=source)
            elif info['status'] == 'unavailable':
                self._log('receipt', item=prop, status='skipped', reason=info['reason'], source=source)
            else:
                self._send_fx(prop, now, source)

    def _send_fx(self, prop, now, source=None):
        timeout = self.sud.get('prop_fail', {}).get('timeout_s', 1.5)
        def fail(reason, p=prop):
            self._prop_failed(p, self.clock())
        if self.fault.get('prop_no_receipt'):
            # 模擬：道具送出但永遠沒有回執（只在 --sim 模式可設定）
            self._send('fx', now, timeout=timeout, on_done=None, on_fail=fail, prop=prop)
            return
        self._send('fx', now, timeout=timeout,
                   on_done=lambda t, p=prop: self._log('receipt', item=p, status='done', source='fx'),
                   on_fail=fail, prop=prop)

    def _emit_cue(self, cid, now):
        cue = self.cues[cid]
        self.cue_id = cid
        if cue.get('safe'):
            self.last_safe = cid
        if cue.get('start_match'):
            # 還沒收到 game_start 前不計沉默時間（交還或重開後，頁面要先載入）；start 才開始算 stall_s
            self.match = {'active': True, 'last_event': now, 'result': None,
                          'started': False, 'began': now}
            self.match_stage = 'open'
            if cid != self.seg_cue:       # 進到下一段比賽：重開次數歸零；重開跳回同一段的開賽點不歸零
                self.seg_cue = cid
                self.seg_reloads = 0
            self._game_start_logged = False   # 新的一場：下一次 start 才記一筆
            self._send('start_match', now)
            self._log('match_start', cue=cid)
        self._scene(cue.get('scene', 'main'), now)
        if cue.get('line') is not None:
            self._subtitle(cue, now)
        self._fx(cue, now, source=f'cue:{cid}')
        if cue.get('end'):
            self.phase = 'ending'
            self._log('ending', cue=cid)

    def _when_ok(self, when, game=None):
        if not when:
            return True
        r = self.match.get('result')
        if 'result' in when:
            if r is None or r['winner'] != when['result']:
                return False
        if 'close' in when:
            if r is None or (r['margin'] <= 25) != bool(when['close']):
                return False
        if 'tie' in when:
            if game is None or bool(game.get('tie')) != when['tie']:
                return False
        return True

    def _emit_due(self, now):
        while self.cursor < len(self.order):
            cid = self.order[self.cursor]
            cue = self.cues[cid]
            if cue['time'] > self.show_time:
                break
            if cue.get('on_game'):
                if not self._emit_on_game(cid, cue, now):
                    break
                if self.phase == 'ending':
                    return
                continue
            if cue.get('needs') == 'match_result' and self.match.get('result') is None:
                break  # 等賽後結果，主線先停著
            if not self._when_ok(cue.get('when')):
                self.cursor += 1
                self._log('cue_skipped', cue=cid, reason='條件不符')
                continue
            if cue.get('line') is not None and now < self.speaking_until:
                break  # 上一句還在播，這句延後（不疊字幕）
            self.cursor += 1
            self._emit_cue(cid, now)
            if self.phase == 'ending':
                return

    def _emit_on_game(self, cid, cue, now):
        """on_game 的 cue 等遊戲事件，不靠時間。回傳 False 代表要繼續等。
        同一時間點的兄弟 cue（例如同分版）只會播一個，其餘跳過。"""
        ev = self.pending_game
        if ev is None or ev['name'] != cue['on_game']:
            if self.show_time > cue['time'] + cue.get('by', S.DEFAULT_BY_S):
                self.cursor += 1
                self._log('cue_skipped', cue=cid, reason='等不到遊戲事件')
                return True
            return False
        if cue.get('line') is not None and now < self.speaking_until:
            return False
        if not self._when_ok(cue.get('when'), ev['data']):
            self.cursor += 1
            self._log('cue_skipped', cue=cid, reason='條件不符')
            return True
        self.pending_game = None
        self.cursor += 1
        self._emit_cue(cid, now)
        while self.cursor < len(self.order):   # 跳過同時間點的其他分支
            sib = self.cues[self.order[self.cursor]]
            if sib.get('on_game') != cue['on_game'] or sib['time'] != cue['time']:
                break
            self.cursor += 1
            self._log('cue_skipped', cue=sib['id'], reason='同組已播出另一版')
        return True

    def _jump(self, cid, now):
        self.cursor = self.order.index(cid)
        self.show_time = self.cues[cid]['time']
        self.speaking_until = 0.0
        self.pending_game = None

    # ---------- 換播出頁 ----------
    def page_change(self, what, hidden=None):
        """換播出頁的唯一入口；規則表見 README「換播出頁的規則」。伺服器在登記鎖內呼叫（鎖的順序：登記鎖 → self.lock）。
        release：舊頁讓位。claim：新頁登記（hidden 是新頁目前是否在背景）。loaded：目前的頁面已載入完成（重複回報沒有作用）。"""
        with self.lock:
            now = self.clock()
            if what == 'release':
                self._swap_begin(now)
            elif what == 'claim':
                if not self.page['seen'] and self.phase == 'ready':   # 開演前的第一頁：不是換頁
                    self.page['seen'] = True
                    if hidden is not None:
                        self._set_page_hidden(bool(hidden), now)
                    return
                if self.swap is None or self.swap['claimed']:         # 舊頁沒有讓位就消失：登記時才進入
                    self._swap_begin(now)
                self._swap_claim(now, hidden)
            elif what == 'loaded':
                self._page_loaded(now)

    def _cancel_waits(self):
        """舊頁不會再回執了：道具直接取消（不算道具失敗）；重開回報失敗，原因寫明換頁。"""
        waits, self.waits = self.waits, {}
        for w in waits.values():
            if w['kind'] != 'fx' and w['on_fail']:
                w['on_fail'](PAGE_GONE)

    def _swap_begin(self, now):
        """進入等播出頁，並把狀態整理成「新頁載入後可以直接接著走」的樣子。之後接手、交還、停止都照平常處理。"""
        self.page.update(seen=True, loaded=False, swaps=self.page['swaps'] + 1)
        self.swap = {'n': self.page['swaps'], 'claimed': False, 'wait_s': 0.0}
        held, self.held = self.held, None         # 提問不再補答；卡住處理到此結束（新頁就是新的遊戲）
        was = {'phase': self.phase, 'held': held['kind'] if held else None, 'match': self.match['active'],
               'at': round(self.show_time, 2)}
        if self.phase == 'held':
            self.phase = 'running'
        in_match = self.match['active'] or (held is not None and held['kind'] == 'stall')
        if in_match:                              # 舊的一場隨舊頁消失
            self.match = {'active': False, 'last_event': now, 'result': None}
            if self.phase == 'running':
                self._jump(self.order[self.start_cursor], now)
        self.pending_game = None
        self.page_match = False
        self.speaking_until = 0.0                 # 被切斷的那句不補講，下一句不必等它
        self._cancel_waits()
        self._log('page_wait', n=self.swap['n'], back_to_start=in_match and self.phase == 'running', **was)

    def _swap_claim(self, now, hidden):
        """新頁登記：舊指令全部清掉，只給目前場景（已停止時加上停止指令）；序號繼續往上。"""
        self.swap.update(claimed=True, wait_s=0.0)
        self._cancel_waits()
        self.outbox.clear()
        if self.phase == 'stopped':
            self._send('stop', now)
        if self.scene is not None:
            self._send('scene', now, scene=self.scene, **self._title())
        if hidden is not None:
            self.page.update(hidden=False, since=None)   # 背景狀態以新頁為準：在背景就是新的一段
            self._set_page_hidden(bool(hidden), now)
        self._log('page_swap', n=self.swap['n'], phase=self.phase, scene=self.scene, at=round(self.show_time, 2),
                  next=self.order[self.cursor] if self.cursor < len(self.order) else None)

    def _page_loaded(self, now):
        self.page['loaded'] = True
        if self.swap is None:
            return
        self._log('page_ready', n=self.swap['n'], wait_s=round(self.swap['wait_s'], 1))
        self.swap = None
        if self.idle_on:
            self.idle_next = now + self._idle_gap()   # 待機台詞接著輪播

    def _tick_page_wait(self, now, dt):
        """等播出頁期間：節目時間停住，什麼都不送。只看新頁有沒有在時限內載入完成。"""
        sw = self.swap
        if self.phase == 'running' and self.controller == 'program':
            if sw['claimed'] and self.page['hidden']:      # 新頁在背景：不算載入時限，照背景的規則
                if now - self.page['since'] > self.wake_timeout:
                    self._page_hidden_timeout(now)
                return
            sw['wait_s'] += dt
            if sw['wait_s'] > PAGE_LOAD_MAX_S:
                self._log('event', kind='page_load_timeout', n=sw['n'], claimed=sw['claimed'])
                self._await_director(now, {'event': f"page-{sw['n']}"})
        elif self.phase == 'waiting_director' and now >= self._wake_deadline and self._giveup_noted != self._wake_deadline:
            self._giveup_noted = self._wake_deadline       # 期限不延長；收尾台詞等新頁載入完成那一刻才送
            self._log('giveup_due', wait_s=self.wake_timeout)

    def _page_hidden_timeout(self, now):
        self._log('event', kind='page_hidden_timeout', hidden_s=round(now - self.page['since'], 1))
        self._await_director(now, {'event': f"hidden-{self.page['n']}"})

    # ---------- 時間推進 ----------
    def tick(self):
        """計時推進。單次例外只留紀錄；連續 TICK_HALT_N 次失敗就進安全畫面、喚醒導播一次，不默默停住。"""
        with self.lock:
            try:
                self._tick_inner(self.clock())
                self._tick_errors = 0
            except Exception as e:
                self._tick_errors += 1
                self._log('tick_error', err=type(e).__name__, n=self._tick_errors)
                if self._tick_errors >= TICK_HALT_N and self.controller == 'program':
                    self._halt_safe(self.clock(), type(e).__name__)

    def _halt_safe(self, now, reason):
        """計時連續失敗：安全畫面、等導播接手，只喚醒一次（同一次失敗不重複喚醒）。"""
        self._log('halt_safe', reason=reason)
        self._idle_stop(now, 'halt')
        self.held = None
        self.phase = 'waiting_director'
        self._scene('safe', now)
        self._wake_deadline = now + self.wake_timeout
        self.director_event = f'halt-{self.stall_n}-{self._tick_errors}'
        self._wake(self.director_event, now)
        self._tick_errors = 0

    def _tick_inner(self, now):
        dt = (now - self.last_tick) if self.last_tick is not None else 0.0
        self.last_tick = now
        self._expire_waits(now)
        self._expire_lease(now)
        if self.swap is not None:
            self._tick_page_wait(now, dt)
            self._tick_watch(now)
            return
        if self.phase == 'running':
            if not (self.page['hidden'] and self.match['active']):
                # 比賽進行中、播出頁在背景：節目時間停住，回前景再繼續（倒數等句子才不會被跳過）。
                # 沒有比賽的段落（開賽前、賽後）照常走；背景逾時仍以牆上時間計
                self.show_time += dt
            self._emit_due(now)
            if self.page['hidden'] and self.phase == 'running' and self.match['active']:
                # 播出頁在背景：不算沉默、不重開；背景超過導播逾時（wake_timeout）才交給導播
                if now - self.page['since'] > self.wake_timeout:
                    self._page_hidden_timeout(now)
            elif self.phase == 'running' and self.match['active']:
                if not self.match.get('started', True):
                    if now - self.match.get('began', now) > START_WAIT_S:
                        self._start_stall(now)
                else:
                    stall_s = self.sud.get('game_stall', {}).get('stall_s', 5)
                    if now - self.match['last_event'] > stall_s:
                        self._start_stall(now)
        if self.held:
            self._tick_held(now)
        if self.phase == 'waiting_director' and self.held is None:
            if now >= self._wake_deadline:
                self._giveup(now)
        self._tick_idle(now)
        self._tick_watch(now)

    def _tick_watch(self, now):
        wp = self.wake_pending
        if wp is None:
            return
        if self.controller == 'director' or self.phase != 'waiting_director':
            self.wake_pending = None   # 導播已接手，或事件已結束
            return
        w = self.watch
        gone = w is None or (w['state'] == 'standby' and now - w['last'] > WATCH_STALE_S)
        if gone or now - wp['since'] >= WATCH_TAKE_S:
            self._external_wake(wp['event'], now)

    # ---------- 突發事件：觀眾提問 ----------
    def viewer_question(self, event_id, text):
        with self.lock:
            now = self.clock()
            if not isinstance(event_id, str) or not 0 < len(event_id) <= 64:
                return self._receipt('viewer_question', 'failed', '事件 ID 格式錯誤')
            if event_id in self.seen_events:
                self._log('question', event_id=event_id, status='skipped', reason='重複事件，不再呼叫模型')
                return self._receipt('viewer_question', 'skipped', '重複事件，不再呼叫模型')
            self.seen_events.add(event_id)
            if self.controller == 'director' or self.phase in ('waiting_director', 'stopped', 'ready', 'ending') or self.held \
                    or self.swap is not None:
                what = '等播出頁' if self.swap is not None else self.phase
                self.seen_events.discard(event_id)
                self._log('question', event_id=event_id, status='skipped', reason=f'目前狀態 {what}')
                return self._receipt('viewer_question', 'skipped', f'目前狀態 {what}，不處理提問')
            q = self.sud.get('viewer_question', {})
            timeout = q.get('timeout_s', 3)
            held = {'kind': 'question', 'event': event_id, 'stage': 'ack', 'until': now + q.get('ack_s', 2.5),
                    'deadline': now + timeout, 'answer': None, 'answer_done': False, 'ref': None}
            self.held = held
            self.phase = 'held'
            ack = q.get('ack', PLACEHOLDER)
            self._subtitle(ack, now)
            held['until'] = max(held['until'], self.speaking_until)   # 接話句要播完才換題
            self._log('question', event_id=event_id, text_len=len(text or ''), status='ack')
            if self.budget['calls'] < self.budget['max'] and self.ask is not None:
                self.budget['calls'] += 1
                self._log('model_call', event_id=event_id, n=self.budget['calls'])
                self._ask_async(held, text or '', timeout)
            else:
                held['answer_done'] = True
                self._log('model_call', event_id=event_id, status='skipped', reason='預算用完或未接模型')
            return self._receipt('viewer_question', 'accepted', '已接受，等待回覆')

    def _ask_async(self, held, text, timeout):
        def run():
            ans = None
            t0 = time.monotonic()
            try:
                ans = self.ask(text, timeout)
            except Exception as e:  # 逾時、斷線、壞掉都走備援
                self._log('model_error', event_id=held['event'], err=type(e).__name__)
            sec = round(time.monotonic() - t0, 2)
            self._log('model_done', event_id=held['event'], sec=sec, ok=ans is not None, limit_s=timeout)
            with self.lock:
                if self.held is held:
                    held['answer'] = ans
                    held['answer_done'] = True
                    held['answer_at'] = self.clock()     # 3 秒限時以「回來的時間」判斷，不是以接話句播完的時間
        threading.Thread(target=run, daemon=True).start()

    def _fallback_line(self, kind, key):
        items = self.sud[kind][key]
        i = self.line_idx[f'{kind}.{key}'] % len(items)
        self.line_idx[f'{kind}.{key}'] += 1
        return items[i]

    # ---------- 突發事件：遊戲卡住 ----------
    def _start_stall(self, now):
        self.stall_n += 1
        event_id = f'stall-{self.stall_n}-{self.cue_id}'
        g = self.sud.get('game_stall', {})
        self._log('event', kind='game_stall', event_id=event_id, reloads_in_segment=self.seg_reloads)
        if self.seg_reloads >= RELOAD_CAP:
            # 同一段已重開到上限：停在備援、通知導播，不再自動重開
            self._log('event', kind='reload_cap', event_id=event_id, cap=RELOAD_CAP)
            self._subtitle(g.get('first', PLACEHOLDER), now)
            self._await_director(now, {'event': event_id, 'reload': None})
            return
        self.held = {'kind': 'stall', 'event': event_id, 'stage': 'f1', 'until': now,
                     'reload': None, 'ref': None}
        self.phase = 'held'
        self._scene('fallback', now)   # 遊戲凍住時換成備援畫面：主持人加字幕
        self._subtitle(g.get('first', PLACEHOLDER), now)
        self.held['until'] = self.speaking_until

    def _tick_held(self, now):
        h = self.held
        if h['kind'] == 'question':
            if h['stage'] == 'ack' and now >= h['until']:
                h['stage'] = 'answer'
            if h['stage'] == 'answer' and (h['answer_done'] or now >= h['deadline']):
                on_time = h['answer_done'] and h.get('answer_at', float('inf')) <= h['deadline']
                ans = h['answer'] if on_time else None
                if ans is None:
                    line = self._fallback_line('viewer_question', 'fallback')
                    self._log('question', event_id=h['event'], status='fallback')
                else:
                    line = {'line': ans, 'mood': 'calm'}
                    self._log('question', event_id=h['event'], status='answered', text_len=len(ans))
                self._subtitle(line, now)
                h['stage'] = 'speak'
                h['until'] = self.speaking_until
                h['answer_done'] = True
            elif h['stage'] == 'speak' and now >= h['until']:
                self._resume(now)
        elif h['kind'] == 'stall':
            if h['stage'] == 'f1' and self.page['hidden']:
                # 還沒送出重開就切到背景：背景期間不送重開，回前景再送；背景超過導播逾時就交給導播
                if now - self.page['since'] > self.wake_timeout:
                    self._page_hidden_timeout(now)
                return
            if h['stage'] == 'f1' and now >= h['until']:
                h['stage'] = 'reload'
                # 先送重開，再送 second 那句：頁面會先暫停說話、換 iframe，second 排在重開之後播（不與重開重疊）
                self._send_reload(now, h)
                sec = self.sud.get('game_stall', {}).get('second')
                if sec:
                    self._subtitle(sec, now)
            elif h['stage'] == 'reload' and h['reload'] is not None:
                if h['reload'] == 'done':
                    self._log('reload', result='done', event_id=h['event'])
                    self.match['last_event'] = now
                    self._subtitle(self.sud.get('game_stall', {}).get('after_reload', PLACEHOLDER), now)
                    after_until = self.speaking_until      # 先記下來：_jump 會清掉 speaking_until
                    self._jump(self.order[self.start_cursor], now)
                    self.match = {'active': False, 'last_event': now, 'result': None}
                    h['stage'] = 'after_reload'
                    h['until'] = after_until
                else:
                    self._log('reload', result='failed', event_id=h['event'])
                    self._await_director(now, h)
            elif h['stage'] == 'after_reload' and now >= h['until']:
                self._resume(now)

    def _send_reload(self, now, h):
        self.seg_reloads += 1
        timeout = self.reload_wait
        def done(t, h=h):
            if self.held is h: h['reload'] = 'done'
        def fail(reason, h=h):
            if self.held is h: h['reload'] = 'failed'
        flag = bool(self.fault.get('reload_fail'))
        self._send('reload_game', now, timeout=timeout, on_done=None if flag else done, on_fail=fail, fail=flag)

    def _await_director(self, now, h):
        """程式處理不了：喚醒導播一次，安全畫面撐著，等 take。"""
        self.held = None
        self.phase = 'waiting_director'
        self._scene('fallback', now)   # 等導播時仍看得到主持人與字幕（F2 不被蓋掉）
        self._idle_start(now)          # F1、F2 播完後才開始輪播待機台詞
        self._wake_deadline = now + self.wake_timeout
        self.director_event = h['event']
        self._wake(h['event'], now)

    # ---------- 備援待機台詞（等導播時輪播） ----------
    def _idle_gap(self):
        return self.idle_rng.uniform(IDLE_GAP_MIN_S, IDLE_GAP_MAX_S)

    def _idle_start(self, now):
        if not self._idle_pool:
            return
        self.idle_on = True
        self.idle_next = max(self.speaking_until, now) + self._idle_gap()
        self._log('idle', status='start', pool=len(self._idle_pool))

    def _idle_pick(self):
        # 每一輪是整個台詞庫的隨機排列，所以一輪之內不會重複；換下一輪時避開上一句
        if not self._idle_order:
            order = list(range(len(self._idle_pool)))
            self.idle_rng.shuffle(order)
            if len(order) > 1 and order[0] == self._idle_last:
                order[0], order[-1] = order[-1], order[0]
            self._idle_order = order
        i = self._idle_order.pop(0)
        self._idle_last = i
        return self._idle_pool[i]

    def _tick_idle(self, now):
        if not self.idle_on:
            return
        if self.phase != 'waiting_director' or self.controller != 'program' or self.held:
            self._idle_stop(now, 'phase')
            return
        if self.idle_next is not None and now >= self.idle_next:
            d = self._subtitle(self._idle_pick(), now)
            # 下一句 = 這句語音結束 + 3～5 秒（字幕 duration 含 VOICE_GAP_S，要扣掉）
            self.idle_next = now + d['duration'] - VOICE_GAP_S + self._idle_gap()

    def _idle_stop(self, now, why):
        """接手、交還、stop、放棄等待、計時失敗時立刻切掉正在播的待機台詞，不等它播完。"""
        if not self.idle_on:
            return
        self.idle_on = False
        self.idle_next = None
        self._send('clear_subtitle', now)
        self._log('idle', status='stop', reason=why)

    def _watch_present(self, now):
        w = self.watch
        return bool(w and w['state'] == 'standby' and now - w['last'] <= WATCH_STALE_S)

    def _wake(self, event_id, now):
        """每個事件最多叫醒一次。有人值班就交給值班（watch 結束＝通知導播）；沒人值班就直接叫外部喚醒。"""
        if event_id in self.woken:
            return
        self.woken.add(event_id)
        if self._watch_present(now):
            self.wake_pending = {'event': event_id, 'since': now}
            self._log('wake', event_id=event_id, sent=True, method='watch',
                      note='值班中，等導播接手；20 秒內沒人接手才叫外部喚醒')
            return
        self._external_wake(event_id, now)

    def _external_wake(self, event_id, now):
        ok = self.wake_fn(event_id)
        self.wake_pending = None
        self._log('wake', event_id=event_id, sent=bool(ok), method='external',
                  note='' if ok else '未設定喚醒指令，照備援流程走')

    def _set_page_hidden(self, hidden, now):
        """播出頁背景狀態的唯一入口（頁面事件與心跳都走這裡）。背景開始：通知導播一次；回到前景：沉默與開賽等待都從零重算。"""
        if hidden and not self.page['hidden']:
            self.page.update(hidden=True, since=now)
            self.page['n'] += 1
            self._log('page_hidden', n=self.page['n'])
            eid = f"background-{self.page['n']}"
            if self.phase == 'stopped':
                self._log('page_hidden_quiet', n=self.page['n'], note='已停止，背景不再提醒導播')
            else:
                # 只提醒、不喚醒：提醒走 notify 指令（沒設定就只記錄），不會讓導播接手；值班從 /api/state 的 page 看到背景
                ok = self.notify_fn(eid)
                self._log('notify', event_id=eid, sent=bool(ok), method='notify',
                          note='播出頁在背景：只提醒，不切場景、不重開、不接手')
        elif not hidden and self.page['hidden']:
            self.page.update(hidden=False, since=None)
            if self.match['active']:
                self.match['last_event'] = now
                self.match['began'] = now      # 等開賽的計時也從回到前景重算
            self._log('page_visible', n=self.page['n'])

    def heartbeat(self, hidden=None):
        """播出頁每秒的心跳帶目前是否在背景：以它為準修正（漏掉事件、重新整理後都會恢復）。"""
        if hidden is None:
            return {'ok': True}
        with self.lock:
            self._set_page_hidden(bool(hidden), self.clock())
            return {'ok': True}

    def watch_report(self, state, event=None):
        """值班 watch 的心跳（standby）與通知（notified）。只登記，不接手。"""
        with self.lock:
            if state not in ('standby', 'notified'):
                return {'ok': False, 'reason': 'state'}
            self.watch = {'state': state, 'last': self.clock(), 'event': event}
            return {'ok': True}

    def _giveup(self, now):
        self._idle_stop(now, 'giveup')
        g = self.sud.get('game_stall', {})
        self._log('giveup', wait_s=self.wake_timeout)
        self._subtitle(g.get('giveup', PLACEHOLDER), now)
        self.phase = 'running'
        self.held = None
        self.match = {'active': False, 'last_event': now, 'result': None}
        target = g.get('giveup_cue', self.order[-1])
        self._jump(target, now)
        self.speaking_until = now + self._line_of(g.get('giveup', PLACEHOLDER))['duration']   # F4 播完才接 E1
        self.scene = None
        self._scene('fallback', now)   # F4 用備援畫面播，不能被結束畫面蓋住

    def _resume(self, now):
        self.held = None
        if self.controller == 'program':
            self.phase = 'running'

    # ---------- 失敗的道具（G1、G2） ----------
    def _prop_failed(self, prop, now):
        self.prop_fail[prop] += 1
        self._log('receipt', item=prop, status='failed', reason='無回執', count=self.prop_fail[prop])
        pf = self.sud.get('prop_fail', {})
        if self.prop_fail[prop] == 1:
            self._subtitle(pf.get('first', PLACEHOLDER), now)
            self._send_fx(prop, now)
        else:
            self.disabled_props.add(prop)
            self._subtitle(pf.get('second', PLACEHOLDER), now)

    # ---------- 等待與逾時 ----------
    def _expire_waits(self, now):
        for seq in [s for s, w in self.waits.items() if now >= w['deadline']]:
            w = self.waits.pop(seq)
            self._log('timeout', seq=seq, kind=w['kind'])
            if w['on_fail']:
                w['on_fail']('逾時')
        for c in self.commands.values():
            if c['status'] == 'accepted' and now - c['_t'] >= self.cmd_timeout:
                c['status'] = 'failed'
                c['reason'] = '逾時'
                self._log('cmd', cmd_id=c['cmd_id'], status='failed', reason='逾時')

    # ---------- 控制權與 lease ----------
    def _expire_lease(self, now, wake=True):
        if self.lease and now >= self.lease['expires']:
            old = self.lease
            self.lease = None
            self.controller = 'program'
            self._handover(old['holder'], 'program', 'lease 過期未續', now)
            self.held = None
            self._scene('fallback', now)   # 備援畫面：遊戲藏起來、主持人與字幕看得到（安全畫面會蓋住字幕）
            self.phase = 'waiting_director'
            self._idle_start(now)          # 等導播期間輪播已核准的待機台詞；接手、交還、stop 會立刻切掉
            self._wake_deadline = now + self.wake_timeout
            if wake:   # 接手的指令會自己處理，這時不必再外部喚醒
                self._wake(f'lease-{old["id"][:6]}', now)

    def _handover(self, frm, to, reason, now, by=None):
        rec = {'t': round(now, 3), 'from': frm, 'to': to, 'reason': reason, 'by': by or frm}
        self.handovers.append(rec)
        self._log('handover', **rec)

    def _receipt(self, cmd, status, reason, cmd_id=None, **extra):
        return {'cmd': cmd, 'cmd_id': cmd_id, 'status': status, 'reason': reason, **extra}

    def command(self, payload):
        """所有控制指令的入口。回傳回執。"""
        with self.lock:
            now = self.clock()
            if not isinstance(payload, dict):
                return self._receipt('?', 'failed', '格式錯誤')
            cmd = payload.get('cmd')
            cmd_id = payload.get('cmd_id')
            if cmd not in WHITELIST:
                self._log('rejected', cmd=str(cmd)[:32], reason='不在白名單')
                return self._receipt(str(cmd)[:32], 'failed', '不在白名單，已拒絕', cmd_id)
            if not isinstance(cmd_id, str) or not 0 < len(cmd_id) <= 64:
                return self._receipt(cmd, 'failed', '缺少 cmd_id', None)
            if cmd_id in self.commands:
                self._log('cmd', cmd_id=cmd_id, cmd=cmd, status='skipped', reason='重複指令')
                return {**self._public(self.commands[cmd_id]), 'status': 'skipped', 'reason': '重複指令'}
            rec = {'cmd_id': cmd_id, 'cmd': cmd, 'status': 'accepted', 'reason': '', '_t': now}
            self.commands[cmd_id] = rec
            if cmd == 'stop':
                self._stop(now, payload.get('by'))
                rec.update(status='done', reason='緊急停止')
                self._log('cmd', cmd_id=cmd_id, cmd=cmd, status='done')
                return self._public(rec)
            if cmd == 'take':
                return self._take(rec, payload, now)
            if cmd in LEASE_CMDS:
                lease = payload.get('lease')
                if self.controller != 'director' or not self.lease or self.lease['id'] != lease or now >= self.lease['expires']:
                    rec.update(status='failed', reason='lease 無效或已過期')
                    self._log('cmd', cmd_id=cmd_id, cmd=cmd, status='failed', reason=rec['reason'])
                    return self._public(rec)
                self.lease['expires'] = now + self.lease['ttl']   # 有效指令一律續期，導播不用每秒 renew
                if cmd == 'release':
                    return self._release(rec, payload, now)
                return self._director_cmd(rec, payload, now)
            rec.update(status='failed', reason='未知指令')
            return self._public(rec)

    def _public(self, rec):
        return {k: v for k, v in rec.items() if not k.startswith('_')}

    def _ttl_of(self, v):
        """take 的 ttl：沒帶用 lease_ttl 預設值；帶了就必須在 5～120 秒之間，否則回 None。"""
        if v is None:
            return float(self.lease_ttl)
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        return x if TTL_MIN_S <= x <= TTL_MAX_S else None

    def _take(self, rec, payload, now):
        # 先驗證，再改狀態：無效的 ttl 不可以清掉 held、也不可以讓舊 lease 過期（那會漏喚醒或卡住）
        ttl = self._ttl_of(payload.get('ttl'))
        if self.phase == 'stopped':
            rec.update(status='failed', reason='已緊急停止')
        elif self.controller == 'director' and self.lease and now < self.lease['expires']:
            rec.update(status='failed', reason='導播已持有控制權')
        elif ttl is None:
            rec.update(status='failed', reason=f'ttl 須為 {TTL_MIN_S:g}～{TTL_MAX_S:g} 秒')
        else:
            self._expire_lease(now, wake=False)   # 先處理到期（留紀錄、切安全畫面），再接手
            prev = self.controller
            if self.held:
                self.held = None
            self.lease = {'id': secrets.token_hex(16), 'holder': str(payload.get('by') or 'director')[:32],
                          'expires': now + ttl, 'ttl': ttl}
            self.controller = 'director'
            self.phase = 'director'
            self._idle_stop(now, 'take')
            self._send('clear_subtitle', now)   # 程式台詞已送到頁面（可能還在排隊）：接手時一併切掉，與緊急停止相同
            self._send('takeover', now)         # 頁面作廢等待中的開賽（web/playstate.js）
            self._handover(prev, 'director', str(payload.get('reason') or '導播接手')[:80], now, by=self.lease['holder'])
            rec.update(status='done', reason='已接手', lease=self.lease['id'], expires_in=ttl, ttl=ttl)
        self._log('cmd', cmd_id=rec['cmd_id'], cmd='take', status=rec['status'], reason=rec['reason'])
        return self._public(rec)

    def _release(self, rec, payload, now):
        to = payload.get('to')
        if to is not None and to not in self.cues:
            rec.update(status='failed', reason='cue 不存在')
            return self._public(rec)
        self._idle_stop(now, 'release')
        self.lease = None
        self.controller = 'program'
        self.seg_reloads = 0          # 導播交還：重開次數歸零
        self._handover('director', 'program', str(payload.get('reason') or '導播交還')[:80], now)
        self.scene = None
        # 接回點：release 指定的 --to；否則是導播最後 goto_cue 的 cue；都沒有就回上一個安全 cue
        target, note = to or self.resume_cue or self.last_safe, ''
        if self._needs_new_match(target):
            note = f'（目前的頁面沒有進行中的比賽，{target} 在開賽點之後、片尾之前，改從開賽點接回）'
            target = self.order[self.start_cursor]
        self._jump(target, now)
        self.resume_cue = None
        self.phase = 'running'
        self.held = None
        self.match = {'active': False, 'last_event': now, 'result': None}
        if self.swap is not None:
            self.swap['wait_s'] = 0.0   # 還在等播出頁：交還後重新計 30 秒，不會立刻又回到等導播
        rec.update(status='done', reason=f'從 {self.order[self.cursor]} 接回{note}')
        self._log('cmd', cmd_id=rec['cmd_id'], cmd='release', status='done', resume=self.order[self.cursor],
                  **({'reason': rec['reason']} if note else {}))
        return self._public(rec)

    def _needs_new_match(self, cid):
        """接回點在開賽點之後、片尾之前（包含要賽果才講的結算台詞），但目前的頁面沒有進行中的比賽
        （換過頁、重開過，或已經分出勝負：交還會清掉賽果）：從那裡接會永遠等不到賽果。"""
        if self.page_match or not self.cues[self.order[self.start_cursor]].get('start_match'):
            return False
        settle = max((i for i, c in enumerate(self.order) if self.cues[c].get('needs') == 'match_result'), default=-1)
        return self.start_cursor < self.order.index(cid) <= settle

    def _director_cmd(self, rec, payload, now):
        cmd = rec['cmd']
        if cmd == 'renew':
            rec.update(status='done', reason='已續期', expires_in=self.lease['ttl'])
        elif cmd == 'goto_cue':
            cid = payload.get('cue')
            if cid not in self.cues:
                rec.update(status='failed', reason='cue 不存在')
            else:
                self._jump(cid, now)
                self.resume_cue = cid   # release 沒指定 --to 時從這裡接回
                rec.update(status='done', reason=f'跳到 {cid}，release 後從此接回')
        elif cmd == 'say':
            text = str(payload.get('text') or '')
            if self.swap is not None:   # 現在送出去沒有頁面會播（新頁登記時會清掉），不可以回「已播出」
                rec.update(status='failed', reason=SAY_NOT_READY)
            elif not 0 < len(text) <= S.MAX_LINE:
                rec.update(status='failed', reason='台詞長度須為 1～60 字')
            else:
                self._subtitle({'line': text, 'mood': payload.get('mood', 'calm') if payload.get('mood') in REG['moods'] else 'calm'}, now)
                rec.update(status='done', reason='已播出')
        elif cmd == 'scene':
            sc = payload.get('scene')
            if sc not in REG['scenes']:
                rec.update(status='failed', reason='未知 scene')
            else:
                self.scene = None
                self._scene(sc, now)
                rec.update(status='done', reason=f'切到 {sc}')
        elif cmd == 'reload_game':
            def done(t, r=rec):
                r.update(status='done', reason='遊戲已重開')
                self._log('cmd', cmd_id=r['cmd_id'], cmd='reload_game', status='done')
            def fail(reason, r=rec):
                r.update(status='failed', reason=f'重開失敗：{reason}')
                self._log('cmd', cmd_id=r['cmd_id'], cmd='reload_game', status='failed', reason=reason)
            # 成功或失敗在這裡決定，並隨指令送給播出頁（fail）；頁面不再用輪詢到的舊故障狀態判斷
            flag = bool(self.fault.get('reload_fail'))
            self._send('reload_game', now, timeout=self.reload_wait, on_done=None if flag else done,
                       on_fail=fail, fail=flag)
            rec['status'] = 'accepted'
            rec['reason'] = '等待播出頁回執'
        elif cmd == 'restart_show':
            self.match = {'active': False, 'last_event': now, 'result': None}
            self.match_stage = None
            self.held = None
            self._jump(self.order[0], now)
            self.resume_cue = None
            self.phase = 'director'
            rec.update(status='done', reason='回到開頭（仍由導播控制，release 後從安全 cue 接回）')
        self._log('cmd', cmd_id=rec['cmd_id'], cmd=cmd, status=rec['status'], reason=rec['reason'])
        return self._public(rec)

    def _stop(self, now, by):
        self._idle_stop(now, 'stop')
        self.phase = 'stopped'
        self.held = None
        self.pending_game = None
        self.resume_cue = None
        self.waits.clear()
        self.page_match = False
        self.lease = None
        self.controller = 'program'
        self.match = {'active': False, 'last_event': now, 'result': None}
        self.scene = None
        self._send('clear_subtitle', now)
        self._send('stop', now)   # 播出頁：遊戲停下，遊戲聲音與主持人語音全部靜音
        self._scene('safe', now)
        self._log('stop', by=str(by or '')[:32])

    # ---------- 遊戲事件 ----------
    GAME_MAP = {
        'eat_streak': 'eat_streak', 'prize': 'prize', 'contested': 'contested',
        'bladeStart': 'blade_start', 'bladeEnd': 'blade_end', 'bladeSlash': 'blade_slash',
        'bladeHeadCut': 'blade_head', 'bladeClash': 'blade_clash',
        'crash:wall': 'crash_wall', 'crash:self': 'crash_self', 'crash:rival': 'crash_rival', 'crash:headOn': 'crash_head_on',
        'leadChange': 'lead_change',   # 播出頁比較分數算出來的（遊戲本身不發這個事件）
    }

    def game_event(self, name, data=None):
        with self.lock:
            now = self.clock()
            data = data or {}
            if self.swap is not None and name not in ('hidden', 'visible', 'reloadGate'):
                return {'ok': True, 'ignored': True}   # 等播出頁期間還沒有比賽，頁面的遊戲事件都不採用
            # 卡住的判斷只看「畫面有前進」（alive，見 web/gameprogress.js）：遊戲的其他事件（吃到、撞牆…）
            # 在畫面凍住、只有更新還在跑時也會出現，不能用來延長沉默時間
            if (self.match['active'] and name == 'alive') or name == 'matchEnd':
                self.match['last_event'] = now
            if name in ('hidden', 'visible'):   # 播出頁切換背景／前景（頁面事件；心跳也會帶同樣的狀態，見 heartbeat）
                self._set_page_hidden(name == 'hidden', now)
                return {'ok': True}
            if name == 'matchEnd':
                w = {0: 'p1', 1: 'p2'}.get(data.get('winner'), data.get('winner'))
                margin = int(data.get('margin') or 0)
                self.match['active'] = False
                self.page_match = False
                self.match_stage = 'over'
                self.match['result'] = {'winner': w if w in ('p1', 'p2', 'draw') else 'draw', 'margin': margin}
                self._log('match_end', winner=self.match['result']['winner'], margin=margin)
                return {'ok': True}
            if name == 'reloadGate':   # 重新載入的說話閘門（頁面回報：speech／loading／settle／release），只記錄，不改流程
                self._log('gate', seq=data.get('seq'), phase=str(data.get('phase') or '')[:16],
                          reason=str(data.get('reason') or '')[:24])
                return {'ok': True}
            if name == 'revealTimeout':   # 露出逾時：遊戲選單沒收掉，照遊戲凍住的備援流程處理（選單不露給觀眾）
                self._log('event', kind='reveal_timeout')
                if self.phase == 'running' and self.match['active'] and self.held is None:
                    self._start_stall(now)
                return {'ok': True, 'fallback': True}
            if name == 'start':
                self.page_match = self.phase != 'stopped'
                if self.match['active']:
                    self.match['started'] = True   # 開賽後才開始算沉默時間
                self.match['last_event'] = now
                if not self._game_start_logged:   # 每場只記一筆（前端可能送兩次）
                    self._game_start_logged = True
                    self._log('game_start', source='browser')
                return {'ok': True}
            if name in S.GAME_TRIGGERS:
                # 觸發事件只記下來，由主線上等著它的 on_game cue 取用（同分與否在 data.tie）
                if any(self.cues[c].get('on_game') == name for c in self.order[self.cursor:]):
                    tie = bool(data.get('tie'))
                    self.pending_game = {'name': name, 'data': {'tie': tie}, 'at': now}
                    self._log('game_trigger', event=name, tie=tie)
                    return {'ok': True, 'trigger': True}
                return {'ok': True, 'ignored': True}
            key = self.GAME_MAP.get(name)
            if not key or key not in self.events:
                return {'ok': True, 'ignored': True}
            if self.phase != 'running' or self.held or now < self.speaking_until:
                self._log('game_line', event=key, status='skipped', reason='主線忙碌')
                return {'ok': True, 'skipped': True}
            if now < self.event_cool.get(key, -1e9):
                return {'ok': True, 'skipped': True, 'reason': '冷卻中'}
            spec = self.events[key]
            items = spec['lines']
            names = {'a': str(data.get('a') or ''), 'b': str(data.get('b') or '')}
            # 挑第一句能填好名字的台詞（{a}、{b} 沒有名字就跳過那句）
            obj = None
            for _ in range(len(items)):
                cand = items[self.line_idx[key] % len(items)]
                self.line_idx[key] += 1
                text = cand['line'].replace('{a}', names['a']).replace('{b}', names['b'])
                if '{' not in text:
                    obj = {**cand, 'line': text}
                    break
            if obj is None:
                return {'ok': True, 'skipped': True, 'reason': '缺少名字'}
            self.event_cool[key] = now + spec.get('cooldown', EVENT_COOLDOWN_S)
            self._subtitle(obj, now)
            self._fx(obj, now, source=f'event:{key}')
            return {'ok': True, 'line': key}

    # ---------- 模擬注入（只給測試與彩排，由 server 的 --sim 旗標開放）----------
    def set_fault(self, **kv):
        with self.lock:
            for k, v in kv.items():
                if k in self.fault:
                    self.fault[k] = bool(v)
            self._log('fault', **{k: bool(v) for k, v in kv.items() if k in self.fault})
            return dict(self.fault)

    # ---------- 狀態 ----------
    def state(self):
        with self.lock:
            now = self.clock()
            return {
                'show_id': self.s['show_id'], 'phase': self.phase, 'controller': self.controller,
                'cue_id': self.cue_id, 'scene': self.scene, 'show_time': round(self.show_time, 2),
                'last_safe': self.last_safe,
                'held': self.held['kind'] if self.held else None,
                'lease': ({'holder': self.lease['holder'], 'expires_in': round(self.lease['expires'] - now, 1)} if self.lease else None),
                'budget': dict(self.budget),
                'match': {'active': self.match['active'], 'result': self.match['result'],
                          'silent_s': round(now - self.match['last_event'], 1) if self.match['active'] else None},
                'disabled_props': sorted(self.disabled_props),
                'fault': dict(self.fault),
                'start_cue': self.order[self.start_cursor],
                'director_event': self.director_event if self.phase == 'waiting_director' else None,
                'wake_pending': self.wake_pending['event'] if self.wake_pending else None,
                'watch': ({'state': self.watch['state'], 'age_s': round(now - self.watch['last'], 1)} if self.watch else None),
                # waiting：在等播出頁（節目時間停住）；loaded：目前的播出頁已載入完成（recover 重試前會看）
                'page': {'hidden': self.page['hidden'], 'n': self.page['n'], 'loaded': self.page['loaded'],
                         'waiting': self.swap is not None, 'swaps': self.page['swaps']},
            }

    def handovers_view(self):
        with self.lock:
            return list(self.handovers)

    def log_view(self, after=0):
        with self.lock:
            return self.events_log[after:]
