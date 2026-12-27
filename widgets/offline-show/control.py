"""本機控制 CLI（只打 127.0.0.1）。

例：
  python control.py take --by director --ttl 60  # 接手；ttl 5～120 秒，預設 60；lease 存到 rehearsal-local/lease.json
  python control.py reload_game                 # 需要持有 lease；每個有效指令都會自動續期
  python control.py goto_cue --cue C2           # 之後 release 沒指定 --to 時，從 C2 接回
  python control.py say --text "現在換我講"
  python control.py release --to C1             # 交還，從 C1 接回（沒指定就從 goto_cue 的 cue 接回）
  python control.py stop                        # 任何時候、不論誰有控制權都有效
  python control.py status | log | handovers
模擬（伺服器需 --sim）：
  python control.py sim-question --event q1 --text "主播你是 AI 嗎？"
  python control.py sim-fault --game-freeze --reload-fail     # 清除：sim-fault --clear
"""
import argparse
import json
import os
import sys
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


def send(cmd, **fields):
    body = {'cmd': cmd, 'cmd_id': uuid.uuid4().hex, **{k: v for k, v in fields.items() if v is not None}}
    if cmd not in ('take', 'stop'):
        body['lease'] = load_lease()
    return req('POST', '/api/control', body)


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
    q = sub.add_parser('sim-question'); q.add_argument('--event', required=True); q.add_argument('--text', required=True)
    f = sub.add_parser('sim-fault'); f.add_argument('--game-freeze', action='store_true'); f.add_argument('--reload-fail', action='store_true')
    f.add_argument('--prop-no-receipt', action='store_true'); f.add_argument('--clear', action='store_true')
    a = ap.parse_args(argv)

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
