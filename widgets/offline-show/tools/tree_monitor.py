"""行程與連線監看：要先於錄影啟動。找到 rehearse.py 的根行程（命令列含 --match 字串），之後持續監看整棵子行程樹。

做法（Windows 上逐一讀行程名稱很慢，所以避開）：
  - 每 0.5 秒用 psutil.net_connections（系統一次列出，約 0.02 秒）取得所有 TCP 連線；
    連線的行程若屬於根行程的子樹（沿父行程往上找到根）就記錄。
  - 每 3 秒用 CIM 取一次行程表（約 3 秒），只用來算伺服器（server.py）的子行程數與樹的大小。
記錄：伺服器的子行程數、伺服器的非本機連線、整棵樹的非本機連線（去重，寫出 IP:埠 與行程名稱）、樹裡出現過的行程名稱。
根行程結束後寫出 summary.json。

限制：連線取樣每 0.5 秒一次，比這更短的連線會漏掉；子行程數在兩次行程表之間可能落後最多 3 秒。

用法：python tools/tree_monitor.py --match "rehearse.py --run a3" --out rehearsal-local/runs/a3/monitor
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import psutil

LOCAL = {'127.0.0.1', '::1', '0.0.0.0', '::', ''}
SNAP_EVERY_S = 3.0   # 行程表更新間隔（取得一次約 3～5 秒，在背景執行）


def cim_snapshot():
    """行程表：{pid: (ppid, name, cmdline)}。用 PowerShell 的 CIM 一次取得。"""
    ps = ("Get-CimInstance Win32_Process | ForEach-Object { '{0}|{1}|{2}|{3}' -f $_.ProcessId, "
          "$_.ParentProcessId, $_.Name, ($_.CommandLine -replace '[\\r\\n|]', ' ') }")
    out = subprocess.run(['powershell', '-NoProfile', '-Command', ps], capture_output=True, text=True, timeout=60)
    table = {}
    for line in out.stdout.splitlines():
        parts = line.split('|', 3)
        if len(parts) == 4 and parts[0].isdigit():
            table[int(parts[0])] = (int(parts[1]) if parts[1].isdigit() else 0, parts[2], parts[3])
    return table


def descendants(table, root):
    kids = {}
    for pid, (ppid, _n, _c) in table.items():
        kids.setdefault(ppid, []).append(pid)
    out, todo = set(), [root]
    while todo:
        p = todo.pop()
        for k in kids.get(p, []):
            if k not in out:
                out.add(k); todo.append(k)
    return out


def main(argv):
    import threading
    ap = argparse.ArgumentParser()
    ap.add_argument('--match', required=True, help='根行程命令列裡的字串，例如 "rehearse.py --run a3"')
    ap.add_argument('--out', required=True)
    ap.add_argument('--interval', type=float, default=0.5)
    ap.add_argument('--wait-s', type=float, default=900, help='最多等根行程出現這麼久')
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    me = psutil.Process().pid
    t_wait = time.time()
    root = None
    while root is None:
        table = cim_snapshot()
        cands = [pid for pid, (_pp, name, cl) in table.items()
                 if pid != me and name.lower().startswith('python') and match_ok(a.match, cl)]
        if cands:
            root = min(cands)
            break
        if time.time() - t_wait > a.wait_s:
            print('找不到根行程', file=sys.stderr)
            return 2
        time.sleep(0.5)
    # 行程表在背景執行緒每 SNAP_EVERY_S 秒更新一次（約 3～5 秒），不擋住連線取樣
    shared = {'table': table, 'desc': {root}, 'server': set(), 'children_max': 0, 'tree_max': 1}
    lock = threading.Lock()
    stop = threading.Event()

    def refresh():
        while not stop.is_set():
            try:
                t = cim_snapshot()
            except (subprocess.SubprocessError, OSError):
                t = None
            if t is not None and root in t:
                d = descendants(t, root)
                srv = {p for p in d if 'server.py' in t.get(p, (0, '', ''))[2]}
                kids = sum(1 for p in d if t.get(p, (0,))[0] in srv)
                with lock:
                    shared.update(table=t, desc=d | {root}, server=srv, children_max=max(shared['children_max'], kids),
                                  tree_max=max(shared['tree_max'], len(d) + 1))
            elif t is not None and root not in t:
                stop.set()
                break
            stop.wait(SNAP_EVERY_S)

    th = threading.Thread(target=refresh, daemon=True)
    th.start()
    t_start = time.time()
    names_seen = {}
    seen_ep = {}            # (pid, name, ip, port) → 第一次看到的時間（秒）
    samples = 0
    cpu_vals = []           # 整機 CPU 使用率（每個取樣一筆，寫入 cpu.jsonl）
    psutil.cpu_percent(interval=None)   # 第一次呼叫回傳無意義的 0，先丟掉
    try:
        with (out / 'monitor.jsonl').open('w', encoding='utf-8') as log, (out / 'cpu.jsonl').open('w', encoding='utf-8') as cpu_log:
            while not stop.is_set() and psutil.pid_exists(root):
                samples += 1
                try:
                    conns = psutil.net_connections(kind='inet')
                except (psutil.AccessDenied, OSError):
                    conns = []
                cpu = psutil.cpu_percent(interval=None)
                cpu_vals.append(cpu)
                cpu_log.write(json.dumps({'t': round(time.time() - t_start, 2), 'wall': round(time.time(), 3), 'cpu': cpu}) + '\n')
                with lock:
                    desc, table, srv = shared['desc'], shared['table'], shared['server']
                for c in conns:
                    if not c.raddr or c.status != psutil.CONN_ESTABLISHED or not c.pid or c.pid not in desc:
                        continue
                    ip, port = c.raddr.ip, c.raddr.port
                    if ip in LOCAL:
                        continue
                    name = table.get(c.pid, (0, '?', ''))[1]
                    names_seen[name] = names_seen.get(name, 0) + 1
                    key = (c.pid, name, ip, port)
                    if key not in seen_ep:
                        seen_ep[key] = round(time.time() - t_start, 2)
                        log.write(json.dumps({'t': seen_ep[key], 'pid': c.pid, 'name': name,
                                              'remote': f'{ip}:{port}', 'server': c.pid in srv},
                                             ensure_ascii=False) + '\n')
                        log.flush()
                time.sleep(a.interval)
    finally:
        stop.set()
    with lock:
        for pid in shared['desc']:
            if pid in shared['table']:
                names_seen.setdefault(shared['table'][pid][1], 0)
        srv_now = set(shared['server'])
        kids_max, tree_max = shared['children_max'], shared['tree_max']
    ext = sorted({(name, ip, port) for (_pid, name, ip, port) in seen_ep})
    server_ext = sorted({(ip, port) for (pid, _n, ip, port) in seen_ep if pid in srv_now})
    summary = {
        'samples': samples, 'duration_s': round(time.time() - t_start, 1),
        'tree_max_processes': tree_max,
        'process_names_seen': sorted(names_seen),
        'server_children_max': kids_max,
        'server_external_endpoints': len(server_ext),
        'external_endpoints_total': len(ext),
        'external_by_process': sorted({name for name, _ip, _port in ext}),
        'claude_seen': any('claude' in n.lower() for n in names_seen),
        'cpu_percent_mean': round(sum(cpu_vals) / len(cpu_vals), 1) if cpu_vals else None,
        'cpu_percent_max': max(cpu_vals) if cpu_vals else None,
        'cpu_file': 'cpu.jsonl',
        'note': '連線每 %.1f 秒取樣一次（僅限根行程的子樹）；行程表每約 %.0f 秒更新一次，子行程數以此為準。'
                '比取樣間隔更短的連線會漏掉。' % (a.interval, SNAP_EVERY_S),
    }
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def match_ok(needle, cmdline):
    return needle in (cmdline or '')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
