"""假導播（只給 (c-dry) 與測試）。

兩種模式：
- 預設（外部喚醒）：伺服器以 OFFLINE_SHOW_WAKE_CMD 啟動它，每個事件只會被喚醒一次。
  依序：take → 清除故障（sim-fault --clear）→ reload_game（等播出頁回報）→ goto_cue B4 → release。
- --standby（值班）：先跑 control.py watch（只觀察）；它一結束（代表需要導播）就清除故障、跑 control.py recover。
只透過本機 control.py 與 127.0.0.1 操作，不連外。紀錄寫到 OFFLINE_SHOW_DIRECTOR_LOG（預設 rehearsal-local/fake-director.log）。
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
CTL = HERE / 'control.py'
LOG = Path(os.environ.get('OFFLINE_SHOW_DIRECTOR_LOG') or (HERE / 'rehearsal-local' / 'fake-director.log'))
PORT = os.environ.get('OFFLINE_SHOW_PORT', '8777')
RESUME_CUE = os.environ.get('OFFLINE_SHOW_RESUME_CUE', 'B4')


def log(msg):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a', encoding='utf-8') as f:
        f.write(f'{time.strftime("%H:%M:%S")} {msg}\n')


def ctl(*args):
    p = subprocess.run([sys.executable, str(CTL), *args], capture_output=True, text=True, encoding='utf-8', timeout=40)
    try:
        out = json.loads(p.stdout)
    except ValueError:
        out = {'status': 'error', 'detail': p.stderr[-200:]}
    log(f'ctl {" ".join(args)} -> {out.get("status")} {out.get("reason", "")}')
    return out


def api(path):
    with urllib.request.urlopen(f'http://127.0.0.1:{PORT}{path}', timeout=10) as r:
        return json.loads(r.read().decode('utf-8'))


def standby():
    """值班模式：watch 通知 → 假導播清除故障並 recover。"""
    log('值班開始（watch）')
    w = subprocess.run([sys.executable, str(CTL), 'watch', '--timeout', os.environ.get('OFFLINE_SHOW_WATCH_TIMEOUT', '7000')],
                       capture_output=True, text=True, encoding='utf-8', timeout=7300)
    log(f'watch 結束碼 {w.returncode}')
    if w.returncode != 0:
        return w.returncode
    # 錄影用：通知後故意慢一點才接手，讓備援畫面停留（預設 0 秒，不影響既有錄影）
    hold = float(os.environ.get('OFFLINE_SHOW_STANDBY_HOLD_S', '0') or 0)
    if hold > 0:
        log(f'值班延後 {hold:g} 秒才接手（備援畫面停留）')
        time.sleep(hold)
    if os.environ.get('OFFLINE_SHOW_KEEP_FAULT') != '1':   # 只給「重開兩次都失敗」的對照：保留故障，不清除
        ctl('sim-fault', '--clear')
    p = subprocess.run([sys.executable, str(CTL), 'recover', '--by', 'fake-director'],
                       capture_output=True, text=True, encoding='utf-8', timeout=300)
    log(f'recover 結束碼 {p.returncode}')
    log(p.stdout[-800:])
    return p.returncode


def main():
    if '--standby' in sys.argv:
        return standby()
    eid = os.environ.get('OFFLINE_SHOW_EVENT_ID', '?')
    log(f'喚醒 event={eid}')
    if eid.startswith('background-'):   # 背景提醒只記錄，不接手（防線：即使誤設成喚醒指令也不 take）
        log('背景提醒，只記錄，不接手')
        return 0
    time.sleep(3)   # 導播看一眼畫面的時間
    t = ctl('take', '--by', 'fake-director', '--ttl', '60')
    if t.get('status') != 'done':
        log('take 失敗，結束')
        return 1
    ctl('sim-fault', '--clear')
    ctl('reload_game')
    for _ in range(40):   # 等播出頁回報（伺服器端 10 秒逾時）
        if any(x.get('kind') == 'cmd' and x.get('cmd') == 'reload_game' and x.get('status') in ('done', 'failed')
               for x in api('/api/log')):
            break
        time.sleep(0.5)
    ctl('goto_cue', '--cue', RESUME_CUE)
    ctl('release')
    log('完成')
    return 0


if __name__ == '__main__':
    sys.exit(main())
