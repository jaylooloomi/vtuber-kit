"""行程與連線監看：要先於錄影啟動。找到 rehearse.py 的根行程（命令列含 --match 字串），之後持續監看整棵子行程樹。

做法（Windows 上逐一讀行程名稱很慢，所以避開）：
  - 每 0.5 秒用 psutil.net_connections（系統一次列出，約 0.02 秒）取得所有 TCP 與 UDP 套接字；
    屬於根行程子樹的才記錄。
  - 每 3 秒用 CIM 取一次行程表（約 3 秒），用來找伺服器（server.py）的子行程、樹的大小與行程名稱。
  - 所有紀錄都是累積的：行程結束後，它之前出現過的行程名稱、伺服器連線、外部端點都保留（不會因為早退而消失）。

記錄與限制（summary.json 會寫明）：
  - TCP：只記錄取樣那一刻看得到的連線（每 0.5 秒一次），比取樣間隔更短的連線會漏掉；狀態不限 ESTABLISHED，全部記下來。
  - UDP：沒有連線狀態。只有 psutil 給出遠端位址的 UDP 才能判斷對象（例如 QUIC 或綁定過遠端的套接字）；
    沒有遠端位址的 UDP（例如 DNS 查詢用的未連線套接字）無法判斷對象。所以「沒有看到 UDP 外連」不等於「沒有 UDP 外連」。
  - 子行程數在兩次行程表之間可能落後最多 3 秒。
  - 本機位址（127.0.0.1、::1 等）不算外部。

用法：python tools/tree_monitor.py --match "rehearse.py --run a3" --out rehearsal-local/runs/a3.monitor
（輸出放在 runs/<名稱> 外面：錄影同名重跑會把 runs/<名稱> 改名，監看不能寫在裡面）
"""
import argparse
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

LOCAL = {'127.0.0.1', '::1', '0.0.0.0', '::', ''}
SNAP_EVERY_S = 3.0   # 行程表更新間隔（取得一次約 3～5 秒，在背景執行）
UDP_LIMIT = ('UDP 沒有連線狀態：沒有遠端位址的 UDP 套接字（例如未連線的 DNS 查詢）無法判斷對象，'
             '因此「沒有看到 UDP 外連」不等於沒有 UDP 外連；只能說有遠端位址的部分沒有外部端點。')
TCP_LIMIT = '只記錄取樣時看得到的 TCP 連線（每 0.5 秒一次），比這更短的連線會漏掉。'


def cim_snapshot():
    """行程表：{pid: (ppid, name, cmdline)}。用 PowerShell 的 CIM 一次取得。"""
    ps = ("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
          "Get-CimInstance Win32_Process | ForEach-Object { '{0}|{1}|{2}|{3}' -f $_.ProcessId, "
          "$_.ParentProcessId, $_.Name, ($_.CommandLine -replace '[\\r\\n|]', ' ') }")
    # 明確用 UTF-8 解碼並容錯：命令列含中文時不依系統代碼頁，也不因解碼失敗當掉
    out = subprocess.run(['powershell', '-NoProfile', '-Command', ps], capture_output=True,
                         encoding='utf-8', errors='replace', timeout=60)
    text = out.stdout or ''
    # 查詢失敗（返回碼非 0 或沒有輸出）不能當成「行程表是空的」：空表會讓追蹤器以為根行程已結束
    if out.returncode != 0 or not text.strip():
        raise RuntimeError(f'CIM 行程表查詢失敗（返回碼 {out.returncode}）')
    table = {}
    for line in text.splitlines():
        parts = line.split('|', 3)
        if len(parts) == 4 and parts[0].isdigit():
            table[int(parts[0])] = (int(parts[1]) if parts[1].isdigit() else 0, parts[2], parts[3])
    return table


def safe_snapshot():
    """cim_snapshot，但查詢失敗回傳 None（呼叫端跳過這一次，不更新追蹤器）。"""
    try:
        return cim_snapshot()
    except (subprocess.SubprocessError, OSError, RuntimeError):
        return None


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


class Tracker:
    """累積式記錄：只增不減。table 是行程表快照，conns 是連線快照（psutil 的 sconn 形式）。"""

    def __init__(self, root):
        self.root = root
        self.desc_seen = {root}      # 樹裡出現過的所有行程
        self.names = {}              # pid → 行程名稱（看到時記下，之後行程結束仍可查）
        self.names_seen = set()
        self.server_seen = set()     # 出現過的 server.py 行程
        self.kids_max = 0
        self.tree_max = 1
        self.tcp_ext = {}            # (name, ip, port, status, server?) → 第一次看到的時間
        self.server_ext = set()      # (ip, port)：伺服器行程的外部 TCP 端點（累積）
        self.udp_remote = set()      # (name, ip, port)：有遠端位址的 UDP
        self.udp_no_remote = 0       # 沒有遠端位址的 UDP 套接字（看到的次數上限，僅供參考）
        self.local_skipped = 0
        self.log = []                # 第一次看到的端點紀錄（寫入 monitor.jsonl）

    def update_table(self, table, t_rel):
        if self.root not in table:
            return False
        d = descendants(table, self.root)
        self.desc_seen |= d | {self.root}
        for pid in self.desc_seen:
            if pid in table:
                self.names[pid] = table[pid][1]
                self.names_seen.add(table[pid][1])
        srv = {p for p in d if 'server.py' in table.get(p, (0, '', ''))[2]}
        self.server_seen |= srv
        kids = sum(1 for p in d if table.get(p, (0,))[0] in srv)
        self.kids_max = max(self.kids_max, kids)
        self.tree_max = max(self.tree_max, len(d) + 1)
        return True

    def record_conns(self, conns, t_rel):
        for c in conns:
            if c.pid not in self.desc_seen:
                continue
            name = self.names.get(c.pid, '?')
            is_server = c.pid in self.server_seen
            if c.type == socket.SOCK_DGRAM:   # UDP
                if not c.raddr:
                    self.udp_no_remote += 1
                    continue
                ip, port = c.raddr.ip, c.raddr.port
                if ip in LOCAL:
                    self.local_skipped += 1; continue
                key = (name, ip, port)
                if key not in self.udp_remote:
                    self.udp_remote.add(key)
                    self.log.append({'t': t_rel, 'proto': 'udp', 'pid': c.pid, 'name': name,
                                     'remote': f'{ip}:{port}', 'server': is_server})
                continue
            # TCP：只要有遠端位址就記（不限 ESTABLISHED）
            if not c.raddr or c.status == psutil.CONN_LISTEN:
                continue
            ip, port = c.raddr.ip, c.raddr.port
            if ip in LOCAL:
                self.local_skipped += 1; continue
            key = (name, ip, port, c.status, is_server)
            if key not in self.tcp_ext:
                self.tcp_ext[key] = t_rel
                self.log.append({'t': t_rel, 'proto': 'tcp', 'pid': c.pid, 'name': name, 'remote': f'{ip}:{port}',
                                 'status': c.status, 'server': is_server})
            if is_server:
                self.server_ext.add((ip, port))

    def summary(self):
        ext = {(n, ip, port) for (n, ip, port, _s, _v) in self.tcp_ext}
        return {
            'tree_max_processes': self.tree_max,
            'process_names_seen': sorted(self.names_seen),
            'server_children_max': self.kids_max,
            'server_pids_seen': len(self.server_seen),
            'server_external_endpoints': len(self.server_ext),       # 伺服器行程的外部 TCP 端點（累積，早退也保留）
            'server_external_list': sorted(f'{ip}:{port}' for ip, port in self.server_ext),
            'tcp_external_endpoints': len(ext),                      # 整棵樹的外部 TCP 端點（不限狀態，累積）
            'tcp_external_by_process': sorted({n for n, _ip, _port in ext}),
            'udp_external_endpoints': len(self.udp_remote),          # 只有有遠端位址的 UDP
            'udp_external_by_process': sorted({n for n, _ip, _port in self.udp_remote}),
            'udp_sockets_without_remote_seen': self.udp_no_remote,
            'detection_limits': [TCP_LIMIT, UDP_LIMIT],
            'local_skipped': self.local_skipped,
        }


def pick_root(table, needle, me, ancestors):
    """根行程：命令列含 needle 的 python 行程。排除監看自己、它的祖先（venv 啟動器）與任何 tree_monitor 行程。沒有就回傳 None。"""
    skip = {me} | set(ancestors)
    cands = [pid for pid, (_pp, name, cl) in table.items()
             if pid not in skip and name.lower().startswith('python') and 'tree_monitor' not in cl and match_ok(needle, cl)]
    return min(cands) if cands else None


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('--match', required=True, help='根行程命令列裡的字串，例如 "rehearse.py --run a3"')
    ap.add_argument('--out', required=True)
    ap.add_argument('--interval', type=float, default=0.5)
    ap.add_argument('--wait-s', type=float, default=900, help='最多等根行程出現這麼久')
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    me = psutil.Process().pid
    ancestors = {p.pid for p in psutil.Process().parents()}   # Windows 的 venv 啟動器也是 python，它的命令列同樣含 --match
    t_wait = time.time()
    root = None
    while root is None:
        table = safe_snapshot()
        if table is None:                    # 查詢失敗：等下一輪再找，不當成找不到根行程
            if time.time() - t_wait > a.wait_s:
                print('找不到根行程（行程表查詢持續失敗）', file=sys.stderr)
                return 2
            time.sleep(0.5)
            continue
        root = pick_root(table, a.match, me, ancestors)
        if root is not None:
            break
        if time.time() - t_wait > a.wait_s:
            print('找不到根行程', file=sys.stderr)
            return 2
        time.sleep(0.5)
    t_start = time.time()
    tracker = Tracker(root)
    lock = threading.Lock()
    stop = threading.Event()
    tracker.update_table(table, 0.0)

    def refresh():
        while not stop.is_set():
            t = safe_snapshot()
            if t is not None:
                with lock:
                    if not tracker.update_table(t, round(time.time() - t_start, 2)):
                        stop.set()
                        break
            stop.wait(SNAP_EVERY_S)

    th = threading.Thread(target=refresh, daemon=True)
    th.start()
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
                t_rel = round(time.time() - t_start, 2)
                cpu_log.write(json.dumps({'t': t_rel, 'wall': round(time.time(), 3), 'cpu': cpu}) + '\n')
                with lock:
                    before = len(tracker.log)
                    tracker.record_conns(conns, t_rel)
                    for entry in tracker.log[before:]:
                        log.write(json.dumps(entry, ensure_ascii=False) + '\n')
                    log.flush()
                time.sleep(a.interval)
    finally:
        stop.set()
    with lock:
        summary = tracker.summary()
    summary.update({
        'samples': samples, 'duration_s': round(time.time() - t_start, 1),
        'claude_seen': any('claude' in n.lower() for n in summary['process_names_seen']),
        'cpu_percent_mean': round(sum(cpu_vals) / len(cpu_vals), 1) if cpu_vals else None,
        'cpu_percent_max': max(cpu_vals) if cpu_vals else None,
        'cpu_file': 'cpu.jsonl',
        'note': '連線每 %.1f 秒取樣一次（僅限根行程的子樹）；行程表每約 %.0f 秒更新一次，子行程數以此為準。' % (a.interval, SNAP_EVERY_S),
    })
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def match_ok(needle, cmdline):
    return needle in (cmdline or '')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
