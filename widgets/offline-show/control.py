"""本機控制 CLI（只打 127.0.0.1）。

例：
  python control.py take --by director --ttl 60  # 接手；ttl 5～120 秒，預設 60；lease 存到 rehearsal-local/lease.json
  python control.py reload_game                 # 需要持有 lease；每個有效指令都會自動續期
  python control.py goto_cue --cue C2           # 之後 release 沒指定 --to 時，從 C2 接回
  python control.py say --text "現在換我講"
  python control.py release --to C1             # 交還，從 C1 接回（沒指定就從 goto_cue 的 cue 接回）
  python control.py stop                        # 任何時候、不論誰有控制權都有效
  python control.py status | log | handovers
值班（導播開演前在背景跑）：
  python control.py watch [--timeout 7000]        # 只觀察、不 take；需要導播時印出摘要並以結束碼 0 結束
  python control.py recover --by director [--to C] # take（已持有就略過）→ reload_game → goto_cue → release；任一步失敗就停下
                                                  # 沒給 --to：從開賽點重打；賽果已出就不指定位置，由引擎接著講結算
模擬（伺服器需 --sim）：
  python control.py sim-question --event q1 --text "主播你是 AI 嗎？"
  python control.py sim-fault --game-freeze --reload-fail     # 清除：sim-fault --clear
"""
import argparse
import http.client
import json
import os
import sys
import time
import uuid
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEASE_FILE = Path(os.environ.get('OFFLINE_SHOW_LEASE_FILE') or (HERE / 'rehearsal-local' / 'lease.json'))
PORT = int(os.environ.get('OFFLINE_SHOW_PORT', '8777'))
BASE = f'http://127.0.0.1:{PORT}'
TTL_DEFAULT = 60
CONTROL_CMDS = ['take', 'renew', 'release', 'goto_cue', 'say', 'scene', 'reload_game', 'restart_show', 'stop']


class ServerDown(Exception):
    """連不上伺服器（沒開、埠號不對、中途斷線）。"""


EXIT_SERVER_DOWN = 5


def req(method, path, body=None, timeout=15):
    data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method)
    r.add_header('X-Show-Control', '1')
    if data is not None:
        r.add_header('Content-Type', 'application/json; charset=utf-8')
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        return {'error': e.code, 'body': e.read().decode('utf-8', 'replace')[:200]}
    except (urllib.error.URLError, OSError) as e:
        raise ServerDown(str(getattr(e, 'reason', e)))


def load_lease():
    """回傳 lease 的 ID 字串（伺服器比對的就是這個字串）；沒有檔就回 None。"""
    try:
        v = json.loads(LEASE_FILE.read_text(encoding='utf-8')).get('lease')
    except (OSError, ValueError, AttributeError):
        return None
    return v if isinstance(v, str) and v else None


def save_lease(lease_id):
    LEASE_FILE.parent.mkdir(parents=True, exist_ok=True)
    if lease_id is None:
        LEASE_FILE.unlink(missing_ok=True)
    else:
        LEASE_FILE.write_text(json.dumps({'lease': lease_id}), encoding='utf-8')


def send(cmd, cmd_id=None, **fields):
    body = {'cmd': cmd, 'cmd_id': cmd_id or uuid.uuid4().hex, **{k: v for k, v in fields.items() if v is not None}}
    if cmd not in ('take', 'stop'):
        body['lease'] = load_lease()
    return req('POST', '/api/control', body)


# ---------- 值班：watch 與 recover ----------
WATCH_EXIT = {'waiting_director': 0, 'ended': 2, 'stopped': 3, 'timeout': 4, 'unreachable': 5}
WATCH_LOST_S = 15.0        # 連上過之後連續讀不到狀態這麼久才結束；中間恢復就繼續值班
WATCH_REFUSED_S = 5.0      # 一直是連線被拒（那個埠沒有程式在聽，伺服器真的不在）就不用等那麼久
WATCH_CONNECT_S = float(os.environ.get('OFFLINE_SHOW_WATCH_CONNECT_S') or 120)   # 伺服器尚未啟動時最多等這麼久（測試可縮短）
RELATED = ('event', 'wake', 'reload', 'reload_game', 'cmd', 'handover', 'giveup', 'question',
           'match_end', 'ending', 'stop', 'scene')
KEEP_FIELDS = ('t', 'kind', 'event_id', 'event', 'status', 'reason', 'cmd', 'result', 'method', 'sent', 'scene', 'cue',
               'kind_detail', 'note', 'count')


_last_try = {'refused': False}   # 最近一次 try_req 失敗是不是連線被拒


def try_req(method, path, body=None, timeout=5):
    """連不上伺服器時回傳 None（不丟例外），給 watch 用。"""
    try:
        data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
        r = urllib.request.Request(BASE + path, data=data, method=method)
        r.add_header('X-Show-Control', '1')
        if data is not None:
            r.add_header('Content-Type', 'application/json; charset=utf-8')
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
        _last_try['refused'] = isinstance(getattr(e, 'reason', e), ConnectionRefusedError)
        return None


def related_records(limit=10):
    """最近幾筆相關紀錄；只留欄位白名單，不含任何留言文字。"""
    log = try_req('GET', '/api/log') or []
    rows = [x for x in log if isinstance(x, dict) and x.get('kind') in RELATED]
    out = []
    for x in rows[-limit:]:
        out.append({k: x[k] for k in KEEP_FIELDS if k in x and k not in ('text',)})
    return out


def cmd_watch(timeout):
    start = time.time()
    seen = False
    bg_n = None   # 已回報過的背景段（page.n）
    gone_n = None   # 已回報過的換頁（page.swaps）
    log_bad, dropped = False, 0   # 紀錄檔正在寫不進去；已回報過的丟棄筆數
    lost_at = refused_at = None   # 從什麼時候開始連續讀不到、連續被拒
    while True:
        t_try = time.time()
        st = try_req('GET', '/api/state')
        now = time.time()
        if st is None:
            if not seen and now - start < WATCH_CONNECT_S:
                time.sleep(0.5); continue
            if not seen:
                return _watch_exit('unreachable', f'伺服器連不上（等了 {WATCH_CONNECT_S:g} 秒仍未啟動）')
            lost_at = t_try if lost_at is None else lost_at
            refused_at = (t_try if refused_at is None else refused_at) if _last_try['refused'] else None
            if refused_at is not None and now - refused_at >= WATCH_REFUSED_S:
                return _watch_exit('unreachable', f'伺服器連不上（已連上過，連線被拒 {now - refused_at:.0f} 秒，程式不在了）')
            if now - lost_at >= WATCH_LOST_S:
                return _watch_exit('unreachable', f'伺服器連不上（已連上過，連續 {now - lost_at:.0f} 秒讀不到狀態）')
            if now - start >= timeout:
                return _watch_exit('timeout', f'逾時（{timeout} 秒內沒有需要導播的事件；最後讀不到狀態）')
            time.sleep(0.5); continue
        seen, lost_at, refused_at = True, None, None
        try_req('POST', '/api/watch', {'state': 'standby'})   # 值班登記（心跳）
        phase = st.get('phase')
        page = st.get('page') or {}
        quiet = phase in ('waiting_director', 'stopped', 'ending')
        if page.get('waiting'):
            if not quiet and page.get('swaps') != gone_n:   # 播出頁關掉或重新整理：每次換頁回報一次，watch 繼續等
                gone_n = page.get('swaps')
                print(json.dumps({'result': 'page_gone', 'swaps': gone_n, 'phase': phase, 'scene': st.get('scene'),
                                  'waited_s': round(now - start, 1), 'at_unix': round(now, 3),
                                  'note': '播出頁已離開，等新頁'}, ensure_ascii=False), flush=True)
        elif page.get('hidden') and page.get('n') != bg_n and not quiet:
            # 播出頁進入背景：只回報一次（同一段背景），不結束、不需要接手；程式不重開、不切場景
            bg_n = page.get('n')
            print(json.dumps({'result': 'page_background', 'page_n': bg_n, 'phase': phase, 'scene': st.get('scene'),
                              'waited_s': round(now - start, 1), 'at_unix': round(now, 3),
                              'note': '播出頁在背景：程式不重開、不切場景，不需要接手；watch 繼續等'},
                             ensure_ascii=False), flush=True)
        lg = st.get('log') or {}
        if lg and (bool(lg.get('ok')) == log_bad or (not log_bad and lg.get('dropped', 0) > dropped)):
            # 紀錄寫不進檔案：開始與恢復各回報一次（中間不洗版）。節目照演，不需要接手，但事後的紀錄可能不完整
            log_bad, dropped = not lg.get('ok'), lg.get('dropped', 0)
            print(json.dumps({'result': 'log_trouble' if log_bad else 'log_ok', **{k: lg.get(k) for k in ('error', 'queued', 'behind_s', 'dropped')},
                              'waited_s': round(now - start, 1), 'at_unix': round(now, 3),
                              'note': '紀錄寫不進檔案，節目照演、不需要接手；請檢查硬碟空間與防毒' if log_bad
                              else f'紀錄恢復寫入，總共丟了 {dropped} 筆' if dropped else '紀錄恢復寫入，沒有少'}, ensure_ascii=False), flush=True)
        if phase == 'waiting_director':
            ev = st.get('director_event')
            try_req('POST', '/api/watch', {'state': 'notified', 'event': ev})   # 通知已送出；之後 20 秒內要有人 take
            out = {'result': 'waiting_director', 'event_id': ev, 'phase': phase, 'scene': st.get('scene'),
                   'cue': st.get('cue_id'), 'last_safe': st.get('last_safe'), 'fault': st.get('fault'),
                   'recent': related_records(), 'waited_s': round(now - start, 1)}
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0
        if phase == 'ending':
            return _watch_exit('ended', '節目正常結束')
        if phase == 'stopped':
            return _watch_exit('stopped', '緊急停止')
        if now - start >= timeout:
            return _watch_exit('timeout', f'逾時（{timeout} 秒內沒有需要導播的事件）')
        time.sleep(0.5)


def _watch_exit(kind, reason):
    print(json.dumps({'result': kind, 'exit': WATCH_EXIT[kind], 'reason': reason}, ensure_ascii=False, indent=2))
    return WATCH_EXIT[kind]


def wait_cmd(cmd_id, timeout=30.0):
    """輪詢 /api/log，等這個 cmd_id 的最終結果（done／failed）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for x in (try_req('GET', '/api/log') or []):
            if isinstance(x, dict) and x.get('kind') == 'cmd' and x.get('cmd_id') == cmd_id \
                    and x.get('status') in ('done', 'failed', 'timeout'):
                return x
        time.sleep(0.25)
    return {'status': 'timeout', 'reason': f'{timeout} 秒內沒有回執'}


PAGE_LOAD_WAIT_S = 30.0   # recover 重試重開前，最多等播出頁載入完成這麼久


def wait_page_loaded(timeout=PAGE_LOAD_WAIT_S):
    """等播出頁載入完成（/api/state 的 page.loaded）。等待期間續期，lease 不會在途中過期。
    回傳 True 已載入、False 時限內沒有載入完成、None 讀不到狀態（不能當成已載入）。"""
    deadline, renew_at = time.time() + timeout, time.time() + 10
    while True:
        st = try_req('GET', '/api/state')
        if st is not None and (st.get('page') or {}).get('loaded', True):
            return True
        if time.time() >= deadline:
            return None if st is None else False
        if time.time() >= renew_at:
            send('renew')
            renew_at = time.time() + 10
        time.sleep(0.25)


STATE_RETRY_S = 5.0   # recover 途中讀不到狀態時，最多再試這麼久


def read_state(timeout=STATE_RETRY_S):
    """讀狀態；一時讀不到就再試幾次。仍讀不到回傳 None，呼叫端不可以當成任何一種狀態。"""
    deadline = time.time() + timeout
    while True:
        st = try_req('GET', '/api/state')
        if st is not None or time.time() >= deadline:
            return st
        time.sleep(0.25)


def cmd_recover(by, to, step_timeout=30.0):
    steps, t_all = [], time.time()

    def record(name, status, t0, **extra):
        row = {'step': name, 'status': status, 'seconds': round(time.time() - t0, 2), **extra}
        steps.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        return status

    def finish(ok, failed_at=None, **extra):
        out = {'ok': ok, 'failed_at': failed_at, 'seconds': round(time.time() - t_all, 2), 'steps': steps,
               'lease_kept': ok is False, **extra}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    st = try_req('GET', '/api/state')
    if st is None:
        return finish(False, 'connect')
    # 0) 預先檢查：recover 只在備援或安全畫面執行（異常時備援已在播）。正常畫面上直接接手，失敗時就沒有備援可保留。
    if st.get('controller') != 'director' and st.get('scene') not in ('fallback', 'safe'):
        record('precheck', 'failed', time.time(), reason=f'目前畫面是 {st.get("scene")}，不是備援或安全畫面，recover 拒絕接手')
        return finish(False, 'precheck')
    # 1) take：已持有有效 lease 就略過，不重複接手
    t0 = time.time()
    if st.get('controller') == 'director' and load_lease():
        record('take', 'skipped', t0, reason='已持有有效 lease')
    else:
        out = send('take', by=by, ttl=TTL_DEFAULT)
        if out.get('status') != 'done' or not out.get('lease'):
            record('take', 'failed', t0, reason=out.get('reason') or out.get('body') or '')
            return finish(False, 'take')
        save_lease(out['lease'])
        record('take', 'done', t0)
    # 2) reload_game：等播出頁回執。失敗時仍持有 lease，最多自動再試一次；再失敗就停下，lease 保留
    for attempt in (1, 2):
        t0 = time.time()
        cid = uuid.uuid4().hex
        out = send('reload_game', cmd_id=cid)
        if out.get('error'):
            status, reason = 'failed', str(out.get('body', ''))[:120]
        else:
            res = wait_cmd(cid, step_timeout)
            status, reason = res.get('status', 'failed'), res.get('reason', '')
        if status == 'done':
            record('reload_game', 'done', t0, attempt=attempt)
            break
        record('reload_game', status, t0, reason=reason, attempt=attempt)
        if attempt == 2:
            return finish(False, 'reload_game')
        cur = read_state()
        if cur is None:   # 不知道頁面好了沒：不用掉最後一次重試
            record('read_state', 'failed', time.time(), reason='讀不到伺服器狀態，不重試重開')
            return finish(False, 'read_state')
        if cur.get('controller') != 'director':   # 已不持有控制權就不再試，讓人處理
            return finish(False, 'reload_game')
        # 重新整理過播出頁時，重開會以「播出頁已更換」失敗：等新頁載入完成再重試
        if not ((cur.get('page') or {}).get('loaded', True)):
            t0 = time.time()
            ok = wait_page_loaded()
            if ok is None:
                record('wait_page', 'failed', t0, reason='讀不到伺服器狀態，不重試重開')
                return finish(False, 'wait_page')
            record('wait_page', 'done' if ok else 'timeout', t0, reason='' if ok else f'播出頁 {PAGE_LOAD_WAIT_S:g} 秒內沒有載入完成，照樣重試一次')
    # 3) goto_cue：沒給 --to 就用比賽開始的 cue；賽果已出就不指定，由引擎從還沒播過的結算句接回（不重打一場）
    t0 = time.time()
    cur = {} if to else read_state()
    if cur is None:
        record('goto_cue', 'failed', t0, reason='讀不到伺服器狀態，不知道要接回哪裡')
        return finish(False, 'goto_cue')
    if not to and (cur.get('match') or {}).get('result'):
        record('goto_cue', 'skipped', t0, reason='賽果已出，由引擎接著講結算')
    else:
        cue = to or cur.get('start_cue')
        if not cue:
            record('goto_cue', 'failed', t0, reason='找不到比賽開始的 cue')
            return finish(False, 'goto_cue')
        out = send('goto_cue', cue=cue)
        if out.get('status') != 'done':
            record('goto_cue', out.get('status', 'failed'), t0, reason=out.get('reason', ''))
            return finish(False, 'goto_cue')
        record('goto_cue', 'done', t0, cue=cue)
    # 4) release：交還，從 goto 的 cue 接回
    t0 = time.time()
    out = send('release')
    if out.get('status') != 'done':
        record('release', out.get('status', 'failed'), t0, reason=out.get('reason', ''))
        return finish(False, 'release')
    save_lease(None)
    record('release', 'done', t0, resume=out.get('resume'), reason=out.get('reason', ''))
    return finish(True, resume=out.get('resume'), resume_note=out.get('reason', ''))


def main(argv=None):
    try:   # Windows 管線預設可能是 cp950，中文會亂碼；輸出一律 UTF-8
        sys.stdout.reconfigure(encoding='utf-8')
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description='離線主播控制 CLI')
    sub = ap.add_subparsers(dest='op', required=True)
    t = sub.add_parser('take'); t.add_argument('--by', default='director'); t.add_argument('--reason', default=None)
    t.add_argument('--ttl', type=float, default=TTL_DEFAULT, help='lease 秒數，5～120，預設 60')
    sub.add_parser('renew'); sub.add_parser('stop'); sub.add_parser('reload_game'); sub.add_parser('restart_show')
    r = sub.add_parser('release'); r.add_argument('--to', default=None)
    g = sub.add_parser('goto_cue'); g.add_argument('--cue', required=True)
    s = sub.add_parser('say'); s.add_argument('--text', required=True); s.add_argument('--mood', default=None)
    sc = sub.add_parser('scene'); sc.add_argument('--scene', required=True)
    sub.add_parser('status'); sub.add_parser('log'); sub.add_parser('handovers')
    w = sub.add_parser('watch'); w.add_argument('--timeout', type=float, default=7000, help='秒，預設 7000')
    rc = sub.add_parser('recover'); rc.add_argument('--by', default='director'); rc.add_argument('--to', default=None)
    q = sub.add_parser('sim-question'); q.add_argument('--event', required=True); q.add_argument('--text', required=True)
    f = sub.add_parser('sim-fault'); f.add_argument('--game-freeze', action='store_true'); f.add_argument('--reload-fail', action='store_true')
    f.add_argument('--prop-no-receipt', action='store_true'); f.add_argument('--clear', action='store_true')
    a = ap.parse_args(argv)
    try:
        return _dispatch(a)
    except ServerDown as e:
        print(f'無法連上伺服器 {BASE}（{e}）。確認伺服器已啟動，且 OFFLINE_SHOW_PORT 是 {PORT}。', file=sys.stderr)
        return EXIT_SERVER_DOWN


def _dispatch(a):
    if a.op == 'watch':
        return cmd_watch(a.timeout)
    if a.op == 'recover':
        return cmd_recover(a.by, a.to)

    if a.op == 'status':
        out = req('GET', '/api/state')
    elif a.op == 'log':
        out = req('GET', '/api/log')
    elif a.op == 'handovers':
        out = req('GET', '/api/handovers')
    elif a.op == 'sim-question':
        out = req('POST', '/api/sim/question', {'event_id': a.event, 'text': a.text})
    elif a.op == 'sim-fault':
        flags = {'game_freeze': False, 'reload_fail': False, 'prop_no_receipt': False} if a.clear else \
            {'game_freeze': a.game_freeze, 'reload_fail': a.reload_fail, 'prop_no_receipt': a.prop_no_receipt}
        out = req('POST', '/api/sim/fault', flags)
    elif a.op == 'take':
        out = send('take', by=a.by, reason=a.reason, ttl=a.ttl)
        if out.get('status') == 'done' and out.get('lease'):
            save_lease(out['lease'])
    elif a.op == 'release':
        out = send('release', to=a.to)
        if out.get('status') == 'done':
            save_lease(None)
    elif a.op == 'stop':
        out = send('stop')
    elif a.op == 'goto_cue':
        out = send('goto_cue', cue=a.cue)
    elif a.op == 'say':
        out = send('say', text=a.text, mood=a.mood)
    elif a.op == 'scene':
        out = send('scene', scene=a.scene)
    else:
        out = send(a.op)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
