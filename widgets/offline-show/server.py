"""離線主播伺服器（只聽 127.0.0.1）：播出頁、控制端點、模擬注入（--sim 才開）。

安全：
- 每個請求都檢查 Host 必須是 127.0.0.1 或 localhost（擋 DNS rebinding）。
- POST 必須帶自訂標頭 X-Show-Control: 1，且 Origin 若存在必須是本機。跨來源網頁無法在不過預檢的情況下加這個標頭。
- 控制指令一律過白名單（見 show/engine.py）。
"""
import argparse
import errno
import json
import os
import signal
import socket
import sys
import tempfile
import threading
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from show import script as S  # noqa: E402
from show.engine import Show  # noqa: E402
from show import model  # noqa: E402

SHARED = (HERE.parent / 'ai-host' / 'web').resolve()   # 只讀引用，不複製、不修改
# 本機語音檔，不進版控。預設是裁掉開頭靜音的 voice-ready/（tools/voice_trim.py）；原檔 voice/ 保留給舊影片量測
VOICE_DIR = Path(os.environ.get('OFFLINE_SHOW_VOICE_DIR') or (HERE / 'rehearsal-local' / 'voice-ready')).resolve()
STATIC = {'/': 'index.html', '/index.html': 'index.html', '/player.js': 'player.js', '/player.css': 'player.css',
          '/lead.js': 'lead.js', '/warmup.js': 'warmup.js', '/subaudio.js': 'subaudio.js', '/reloadgate.js': 'reloadgate.js',
          '/gameprogress.js': 'gameprogress.js', '/playstate.js': 'playstate.js'}
SHARED_FILES = {'/shared/snake.html': 'snake.html'}
MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
        '.json': 'application/json; charset=utf-8', '.psd': 'application/octet-stream', '.png': 'image/png',
        '.svg': 'image/svg+xml', '.mp3': 'audio/mpeg'}


def load_voices():
    """讀語音資料夾（預設 rehearsal-local/voice-ready/）的 manifest.json：文字 → {file, sec}。沒有檔就回空表（全部靜音加字幕）。"""
    f = VOICE_DIR / 'manifest.json'
    if not f.is_file():
        return {}
    data = json.loads(f.read_text(encoding='utf-8'))
    return {k: v for k, v in data.items() if isinstance(v, dict) and S.VOICE_RE.match(str(v.get('file', '')))}


BUSY = 3   # 結束碼：埠已經有人用


class Httpd(ThreadingHTTPServer):
    """一個埠只能開一個。Windows 上標準的寫法會讓第二個也開得起來，播出頁和 control.py 就連到不一定哪一個。"""

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


LOCAL_HOSTS = {'127.0.0.1', '::1', 'localhost'}
# 行程層級的稽核計數（只在 main() 裝上；測試程序不裝，所以不影響單元測試）
AUDIT = {'ext_connect': 0, 'ext_dns': 0, 'child_procs': 0, 'child_names': []}


def _audit(event, args):
    """攔截對外連線、DNS 查詢與子行程啟動。不記錄位址與參數內容，只計數。"""
    if event == 'socket.connect':
        addr = args[1] if len(args) > 1 else None
        if isinstance(addr, tuple) and addr and str(addr[0]) not in LOCAL_HOSTS:
            AUDIT['ext_connect'] += 1
    elif event in ('socket.getaddrinfo', 'socket.gethostbyname', 'socket.gethostbyaddr'):
        host = args[0] if args else None
        if host is not None and str(host) not in LOCAL_HOSTS:
            AUDIT['ext_dns'] += 1
    elif event == 'subprocess.Popen':
        AUDIT['child_procs'] += 1
        # 事件參數是 (executable, args, cwd, env)；executable 可能是 None，這時看 args 陣列的第一個
        cmd = args[1] if len(args) > 1 else None
        if args and args[0] is not None:
            exe_arg = args[0]
        elif isinstance(cmd, (list, tuple)):
            exe_arg = cmd[0] if cmd else ''
        else:   # 字串指令：取第一個詞（可能帶引號）
            s = str(cmd or '').strip()
            exe_arg = s[1:s.find('"', 1)] if s.startswith('"') and '"' in s[1:] else s.split(' ')[0]
        exe = Path(str(exe_arg)).name[:40]
        if len(AUDIT['child_names']) < 20:
            AUDIT['child_names'].append(exe)


PAGE_ROUTES = ('/api/game', '/api/heartbeat', '/api/start', '/api/voice', '/api/ack')
# 這三個期限用引擎的 fair_now() 計時：伺服器自己停住的時間不算（那段時間心跳都卡在外面等）
PAGE_FG_STALE_S = 5.0    # 前景頁（已載入）5 秒沒心跳就視為離開
PAGE_LOADING_FG_S = 30.0 # 載入中的前景頁：人物與遊戲載入時主執行緒會忙碌，寬限 30 秒（載入完成後回到 5 秒）
PAGE_BG_STALE_S = 75.0   # 背景分頁的計時器可能被降到每分鐘一次，所以背景頁寬限 75 秒


PAGE_DENIED_KEEP_S = 180.0  # 等待接手的頁面多久沒再來問就忘掉它（背景分頁最慢每分鐘問一次）
LOG_CLOSE_S = 15.0          # 關伺服器時，最多等紀錄檔寫完這麼久
CONSOLE_CLOSE_S = 4.0       # 關掉主控台視窗時最多等這麼久；系統約 5 秒後就會直接結束程式，留一點時間寫說明檔
REFUSE_DRAIN_BYTES, REFUSE_DRAIN_S = 65536, 1.0   # 拒絕請求後最多再讀掉多少內容、多少秒才關連線


def page_is_owner(srv, d):
    """目前的播出頁代號與請求帶的代號相同才算數。呼叫端需持有 srv.page_lock。"""
    return srv.page is not None and d.get('pid') == srv.page['pid']


def page_claim(srv, d):
    """播出頁登記（先到先得，整段在 srv.page_lock 內完成，引擎的換頁也在同一把鎖內）。
    成功：沒有播出頁、原播出頁已讓位，或它逾時（前景已載入 5 秒、前景載入中 30 秒、背景 75 秒沒心跳）。
    被拒：記下這個新頁被拒的時間。之後若原播出頁送過心跳（代表還活著）回 preview，新頁停止重試；
    原播出頁一直沒有心跳就回 wait，新頁繼續重試到它逾時再接手。release=true 表示舊頁讓位（pagehide）。"""
    pid = str(d.get('pid', ''))[:64]
    if not pid:
        return {'owner': False, 'reason': 'no_pid'}
    with srv.page_lock:
        now = srv.show.fair_now()
        cur = srv.page
        if d.get('release'):
            if cur is not None and cur['pid'] == pid:
                srv.page = None
                srv.show.page_change('release')
            return {'owner': False, 'released': True}
        if cur is not None and cur['pid'] == pid:
            return {'owner': True}
        hidden = bool(d.get('hidden'))
        if cur is not None:
            if cur.get('hidden'):
                limit = PAGE_BG_STALE_S
            else:
                limit = PAGE_FG_STALE_S if cur.get('loaded') else PAGE_LOADING_FG_S
            if now - cur['last'] <= limit:
                return {'owner': False, 'reason': page_denied_reason(srv, pid, cur, now)}
        srv.page_denied.pop(pid, None)
        srv.page = {'pid': pid, 'last': now, 'hidden': hidden, 'loaded': False, 'n': page_no(d)}   # 每次頁面載入（含重新整理）都從載入中開始
        srv.show.page_change('claim', hidden=hidden)   # 換頁規則在引擎；背景狀態以新頁為準
        return {'owner': True}


def page_denied_reason(srv, pid, cur, now):
    """被拒的頁面要繼續等（wait）還是停止重試當預覽（preview）。確定當預覽、或很久沒再來問的代號就清掉，不累積。"""
    for k in [k for k, v in srv.page_denied.items() if now - v['seen'] > PAGE_DENIED_KEEP_S]:
        del srv.page_denied[k]
    denied = srv.page_denied.get(pid)
    if denied is None:
        srv.page_denied[pid] = {'at': now, 'seen': now}
        return 'wait'
    denied['seen'] = now
    if cur['last'] > denied['at']:   # 原播出頁在這頁被拒後還送過心跳：還活著
        del srv.page_denied[pid]
        return 'preview'
    return 'wait'


def page_no(d):
    """頁面送出請求的順序編號（web/player.js 每次送出加一）；沒帶或格式不對就是 None。"""
    n = d.get('n')
    return n if isinstance(n, int) and not isinstance(n, bool) else None


def page_update(srv, d, hidden=None, loaded=False):
    """目前播出頁的狀態只在這裡更新：伺服器登記與引擎一起改（心跳與 hidden／visible 事件都走這裡）。
    呼叫端需持有 srv.page_lock。比較早送出、卻比較晚到的請求不會蓋掉較新的背景狀態，也不算還活著的證明。"""
    page, n = srv.page, page_no(d)
    late = n is not None and page.get('n') is not None and n < page['n']
    if not late:
        page['last'] = srv.show.fair_now()
        if n is not None:
            page['n'] = n
    if hidden is not None and not late:
        page['hidden'] = hidden
        srv.show.heartbeat(hidden=hidden)
    if loaded and not page.get('loaded'):   # 只會從載入中變成已載入，同一次載入不會變回去
        page['loaded'] = True
        srv.show.page_change('loaded')


class Server:
    def __init__(self, port, script_path, log_path, sim=False, fake_model=False, lease_ttl=60.0, wake_timeout=None,
                 model_session=False, voice=False):
        self.port = port
        self.sim = sim
        self.script = S.load(script_path)
        self.session = None
        ask = None
        if fake_model:
            ask = lambda text, timeout: '這是假模型的回答。'
        elif model_session:
            # 只有明確要求觀眾提問時才啟動常駐程序；固定腳本不啟動
            self.session = model.Session()
            ask = self.session.ask
        voices = load_voices() if voice else {}
        if voice and not voices:   # 找不到 manifest 時不可以安靜地全部靜音
            print(f'警告：--voice 但找不到 {VOICE_DIR / "manifest.json"}，所有語音都會靜音（只出字幕）', file=sys.stderr)
        self.voice_count = len(voices)
        self.voice_files = sorted({v['file'] for v in voices.values()})   # 播出頁開演前預先載入的清單
        self.show = Show(self.script, clock=time.monotonic, ask=ask, log_path=log_path,
                         lease_ttl=lease_ttl, wake_timeout=wake_timeout, voices=voices)
        self.last_hb = None
        self.hb_gaps = []
        self.page = None   # 目前的播出頁：{'pid', 'last', 'hidden', 'loaded', 'n'}；只有它的請求會被採用（先到先得）
        # 登記、代號檢查、把請求套用到引擎都在這把鎖內，換頁不會插進「已檢查、還沒套用」的空檔。
        # 順序固定：先 page_lock、再引擎的 show.lock；引擎不會回頭拿 page_lock。網路讀寫一律在鎖外
        self.page_lock = threading.Lock()
        self.page_denied = {}               # 被拒、還在等原播出頁離開的新頁代號 → {'at', 'seen'}
        self.nonlocal_peers = 0   # 來源不是 127.0.0.1 的請求數（應為 0）
        self.stop_flag = threading.Event()

    def tick_loop(self):
        while not self.stop_flag.is_set():
            try:
                self.show.tick()
            except Exception as e:  # 不讓計時執行緒死掉
                self.show._log('tick_error', err=type(e).__name__)
            time.sleep(0.1)

    def close(self, timeout=LOG_CLOSE_S):
        """收尾：停止計時、結束模型程序、把紀錄寫完再關檔。每一步都有時間上限。回傳紀錄檔少了幾筆（還沒寫的加上丟掉的）。"""
        self.stop_flag.set()
        self.show.end_questions('伺服器關閉')
        if self.session is not None:
            self.session.close()
        self.show._log('log_end')            # 正常收尾的記號：下次啟動時沒看到，就表示最後可能少了幾筆
        return self.show.close_log(timeout)


def page_request(srv, p, d):
    """目前播出頁送來的請求（PAGE_ROUTES）：套用到引擎，回傳 (狀態碼, 內容)。呼叫端已在 srv.page_lock 內確認過身分。"""
    sh = srv.show
    if p == '/api/ack':
        try:
            seq = int(d.get('seq', -1))
        except (TypeError, ValueError):
            return 400, {'error': 'seq'}
        return 200, sh.ack(seq, str(d.get('status', '')), str(d.get('reason', ''))[:80])
    if p == '/api/game':
        name = str(d.get('name', ''))[:32]
        if name in ('hidden', 'visible'):   # 可見性事件與心跳更新同一份狀態
            page_update(srv, d, hidden=name == 'hidden')
            return 200, {'ok': True}
        return 200, sh.game_event(name, d.get('data') if isinstance(d.get('data'), dict) else {}, match=d.get('match'))
    if p == '/api/heartbeat':
        now = time.monotonic()
        if srv.last_hb is not None and sh.state()['scene'] == 'safe' and now - srv.last_hb > 1.5:
            srv.hb_gaps.append(round(now - srv.last_hb, 2))
        srv.last_hb = now
        page_update(srv, d, hidden=bool(d.get('hidden')) if 'hidden' in d else None, loaded=bool(d.get('loaded')))
        return 200, {'ok': True}
    if p == '/api/start':
        started = sh.start()
        if started:
            srv.page['loaded'] = True   # 開始鈕只在載入完成後才出現（引擎的 start 也會記成已載入）
        return 200, {'started': started}
    # /api/voice：播出頁回報語音的實際開始、結束與被切掉的時間（瀏覽器時鐘，毫秒）
    name = str(d.get('name', ''))[:80]
    if not S.VOICE_RE.match(name):
        return 400, {'error': 'voice'}
    phase = str(d.get('phase', ''))[:8]
    # play：叫播放；audible：估計實際出聲；sub：字幕出現；paint：字幕真的畫到螢幕的那一格；guard：語音播完的保險時間到（onended 沒來）；start：舊版（已不再送）
    if phase not in ('play', 'audible', 'sub', 'paint', 'start', 'end', 'cut', 'guard', 'error', 'blocked'):
        return 400, {'error': 'phase'}
    try:
        ms = int(d.get('ms') or 0)
    except (TypeError, ValueError):
        return 400, {'error': 'ms'}
    sh._log('voice', name=name, phase=phase, client_ms=ms)
    return 200, {'ok': True}


def make_handler(srv):
    class H(BaseHTTPRequestHandler):
        server_version = 'offline-show'
        protocol_version = 'HTTP/1.1'

        def log_message(self, *a):
            pass

        def _host_ok(self):
            if self.client_address[0] != '127.0.0.1':
                srv.nonlocal_peers += 1
            host = (self.headers.get('Host') or '').lower()
            return host in (f'127.0.0.1:{srv.port}', f'localhost:{srv.port}')

        def _origin_ok(self):
            o = self.headers.get('Origin')
            return o is None or o in (f'http://127.0.0.1:{srv.port}', f'http://localhost:{srv.port}')

        def _refuse(self, code, body):
            """只看標頭就拒絕、內容還沒讀：回應後關連線。內容可能還在路上，直接關會讓 Windows 中止整條連線，
            用戶端連已送出的回應都讀不到；所以先告知不再送，讀掉有限的剩餘內容（大小與時間都有上限）再關。"""
            self.close_connection = True   # 沒讀完的內容不可以被當成下一個請求
            self._send(code, body)
            left, end = REFUSE_DRAIN_BYTES, time.monotonic() + REFUSE_DRAIN_S
            try:
                self.connection.shutdown(socket.SHUT_WR)
                while left > 0 and time.monotonic() < end:
                    self.connection.settimeout(max(0.01, end - time.monotonic()))
                    got = len(self.connection.recv(min(left, 8192)))
                    if not got:
                        break              # 用戶端讀完回應、關了
                    left -= got
            except OSError:
                pass

        def _send(self, code, body, ctype='application/json; charset=utf-8'):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            if self.close_connection:
                self.send_header('Connection', 'close')
            try:
                self.end_headers()
                self.wfile.write(body)
            except ConnectionError:
                pass

        def _file(self, path):
            if not path.is_file():
                return self._send(404, {'error': 'not found'})
            self._send(200, path.read_bytes(), MIME.get(path.suffix.lower(), 'application/octet-stream'))

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {'error': 'host'})
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            p = u.path
            if p in STATIC:
                return self._file(HERE / 'web' / STATIC[p])
            if p in SHARED_FILES:
                return self._file(SHARED / SHARED_FILES[p])
            if p.startswith('/voice/'):
                # 語音檔只從本機語音資料夾（voice-ready/）讀；檔名經過 VOICE_RE 檢查，沒有檔就 404（播出頁會靜音）
                name = p[len('/voice/'):]
                if not S.VOICE_RE.match(name):
                    return self._send(404, {'error': 'not found'})
                return self._file(VOICE_DIR / name)
            if p.startswith('/shared/rig/'):
                target = (SHARED / 'rig' / p[len('/shared/rig/'):]).resolve()
                if SHARED / 'rig' not in target.parents and target != SHARED / 'rig':
                    return self._send(403, {'error': 'path'})
                return self._file(target)
            if p == '/api/state':
                return self._send(200, srv.show.state())
            if p == '/api/voices':
                return self._send(200, srv.voice_files)   # 只列出本機檔名，不連網
            if p == '/api/next':
                after = int(q['after']) if q.get('after', '').isdigit() else 0
                with srv.page_lock:
                    owner = page_is_owner(srv, {'pid': q.get('pid', '')})
                    out = (200, srv.show.next_directives(after)) if owner else (409, {'error': 'not_owner'})   # 不是播出頁不給指令
                return self._send(*out)
            if p == '/api/log':
                after = int(q['after']) if q.get('after', '').isdigit() else 0
                return self._send(200, srv.show.log_view(after))
            if p == '/api/handovers':
                return self._send(200, srv.show.handovers_view())
            if p == '/api/safe_gaps':
                return self._send(200, srv.hb_gaps)
            if p == '/api/counters':
                # nonlocal_peers：連進來的來源不是本機；ext_connect／ext_dns／child_procs：本行程對外與子行程（行程層級）
                return self._send(200, {'nonlocal_peers': srv.nonlocal_peers, 'model_calls': srv.show.budget['calls'],
                                        'model_session': srv.session is not None,
                                        'model_session_calls': srv.session.calls if srv.session else 0,
                                        'ext_connect': AUDIT['ext_connect'], 'ext_dns': AUDIT['ext_dns'],
                                        'child_procs': AUDIT['child_procs'], 'child_names': list(AUDIT['child_names']),
                                        'safe_gaps_over_1_5s': srv.hb_gaps})
            return self._send(404, {'error': 'not found'})

        def do_POST(self):
            if not self._host_ok() or not self._origin_ok() or self.headers.get('X-Show-Control') != '1':
                return self._refuse(403, {'error': 'forbidden'})
            try:
                n = int(self.headers.get('Content-Length') or 0)
            except ValueError:
                return self._refuse(400, {'error': 'body'})
            if not 0 < n <= 8192:
                return self._refuse(400, {'error': 'body'})
            try:
                d = json.loads(self.rfile.read(n).decode('utf-8'))
                assert isinstance(d, dict)
            except Exception:
                return self._send(400, {'error': 'json'})
            p = urlparse(self.path).path
            sh = srv.show
            if p == '/api/page':
                return self._send(200, page_claim(srv, d))
            if p in PAGE_ROUTES:
                with srv.page_lock:   # 檢查身分與套用在同一把鎖內；回應在鎖外送
                    # 不是目前播出頁（預覽頁、舊頁、或沒帶代號）：一律不採用
                    out = page_request(srv, p, d) if page_is_owner(srv, d) else (409, {'error': 'not_owner'})
                return self._send(*out)
            if p == '/api/watch':
                # 值班 watch 的心跳／通知：只登記，不接手
                return self._send(200, sh.watch_report(str(d.get('state', '')), (str(d.get('event') or '')[:64] or None)))
            if p == '/api/control':
                return self._send(200, sh.command(d))
            if srv.sim and p == '/api/sim/question':
                return self._send(200, sh.viewer_question(str(d.get('event_id', '')), str(d.get('text', ''))[:100]))
            if srv.sim and p == '/api/sim/fault':
                allowed = {k: d[k] for k in ('game_freeze', 'reload_fail', 'prop_no_receipt') if k in d}
                return self._send(200, sh.set_fault(**allowed))
            return self._send(404, {'error': 'not found'})
    return H


def build(port, script_path, log_path, sim=False, fake_model=False, wake_timeout=None, lease_ttl=60.0,
          model_session=False, voice=False):
    httpd = Httpd(('127.0.0.1', port), None)   # 先佔到埠，才開紀錄檔和模型；第二個開不起來時不會動到第一個的紀錄
    srv = Server(port, script_path, log_path, sim=sim, fake_model=fake_model,
                 wake_timeout=wake_timeout, lease_ttl=lease_ttl, model_session=model_session, voice=voice)
    httpd.RequestHandlerClass = make_handler(srv)
    return srv, httpd


def _stop_when_stdin_closes(httpd):
    """開這個伺服器的程式關掉它的標準輸入（或自己結束）就收尾離開。Windows 的 terminate() 是直接砍掉，伺服器沒有機會收尾。"""
    try:
        while os.read(0, 1024):      # 不用 sys.stdin：結束時還有執行緒卡在它的緩衝區，直譯器會報錯
            pass
    except OSError:
        pass
    httpd.shutdown()


def note_lost_log(log_path, left):
    """視窗關掉時紀錄來不及寫完：印出來，並在紀錄檔旁邊留一個說明檔（視窗已經沒了，印出來的看不到）。"""
    msg = f'警告：關掉視窗時紀錄還沒寫完，{log_path.name} 最多少了最後 {left} 筆'
    print(msg, file=sys.stderr, flush=True)
    with open(f'{log_path}.lost.txt', 'a', encoding='utf-8') as f:
        f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + msg + '\n')


def unfinished_log(log_path):
    """上一次執行有沒有正常收尾：正常關閉的最後會有一筆 log_end。回傳 True＝檔案裡有紀錄、但最後一筆不是 log_end。"""
    try:
        with open(log_path, 'rb') as f:
            f.seek(max(0, f.seek(0, 2) - 4096))
            rows = f.read().splitlines()
    except OSError:
        return False
    return bool(rows) and b'"kind": "log_end"' not in rows[-1]


def _finish_on_console_close(httpd, done, srv):
    """關掉主控台視窗、登出、關機（Windows）：系統只等處理函式回來就結束程式，所以在這裡等收尾完成（系統上限約 5 秒）。"""
    import ctypes

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def handler(event):
        if event not in (2, 5, 6):       # Ctrl+C、Ctrl+Break 走 Python 的 signal
            return 0
        threading.Thread(target=httpd.shutdown, daemon=True).start()
        if not done.wait(CONSOLE_CLOSE_S):       # 來不及：留下說明再走。說明檔也可能寫得很慢，另開一條執行緒，不佔用剩下的時間
            t = threading.Thread(target=note_lost_log, args=(srv.show.log_path, srv.show.log_missing()), daemon=True)
            t.start()
            t.join(0.6)
        return 1
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, 1)
    return handler                       # 呼叫端要留著，否則會被回收


def main():
    ap = argparse.ArgumentParser(description='離線主播伺服器（只聽 127.0.0.1）')
    ap.add_argument('--port', type=int, default=int(os.environ.get('OFFLINE_SHOW_PORT', '8777')))
    ap.add_argument('--script', default=str(HERE / 'examples' / 'synthetic-script.json'))
    ap.add_argument('--log', default=str(HERE / 'rehearsal-local' / 'logs' / 'show.jsonl'))
    ap.add_argument('--sim', action='store_true', help='開放模擬注入端點（只給彩排與測試）')
    ap.add_argument('--fake-model', action='store_true', help='用假模型（不呼叫 Claude）')
    ap.add_argument('--model-session', action='store_true',
                    help='啟動常駐的真模型程序，供觀眾提問用（不帶這個旗標就不會啟動任何模型程序）')
    ap.add_argument('--wake-timeout', type=float, default=None)
    ap.add_argument('--voice', action='store_true', help='使用 rehearsal-local/voice-ready/manifest.json 的離線語音（字幕時間跟語音長度）')
    ap.add_argument('--stop-on-stdin-close', action='store_true',
                    help='標準輸入被關掉就收尾離開（彩排工具與測試用：先請伺服器把紀錄寫完，再等它結束）')
    a = ap.parse_args()
    # 行程層級稽核：只在伺服器行程裝上，計數對外連線、DNS 與子行程
    sys.addaudithook(_audit)
    Path(a.log).parent.mkdir(parents=True, exist_ok=True)
    cut = unfinished_log(a.log)
    try:
        srv, httpd = build(a.port, a.script, a.log, sim=a.sim, fake_model=a.fake_model, wake_timeout=a.wake_timeout,
                           model_session=a.model_session, voice=a.voice)
    except OSError as e:
        if e.errno not in (errno.EADDRINUSE, errno.EACCES) or e.filename:   # 有檔名的是讀寫檔案出錯，不是埠
            raise
        print(f'{a.port} 埠已經有程式在用，很可能是另一個離線主播伺服器，所以這一個沒有啟動。\n'
              '請先關掉原本那個；要同時開兩個，就用 --port 換一個埠。', file=sys.stderr, flush=True)
        sys.exit(BUSY)
    if cut:
        srv.show._log('log_unfinished', note='上一次執行沒有正常收尾，這之前最後可能少了幾筆')
        print(f'警告：{Path(a.log).name} 上一次沒有正常收尾，最後可能少了幾筆（這次接在後面寫）', file=sys.stderr, flush=True)
    # Ctrl+C 之外，Ctrl+Break、關掉主控台視窗（Windows）與 SIGTERM（其他系統）也走同一套收尾
    done = threading.Event()
    keep = _finish_on_console_close(httpd, done, srv) if sys.platform == 'win32' else None  # noqa: F841
    for name in ('SIGBREAK', 'SIGTERM'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.default_int_handler)
    threading.Thread(target=srv.tick_loop, daemon=True).start()
    if a.stop_on_stdin_close:
        threading.Thread(target=_stop_when_stdin_closes, args=(httpd,), daemon=True).start()
    print(f'http://127.0.0.1:{a.port}/  sim={a.sim} fake_model={a.fake_model} model_session={a.model_session}', flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        left = srv.close()
        if left:
            print(f'警告：紀錄檔少了 {left} 筆（寫檔太慢時丟掉的，加上關閉時 {LOG_CLOSE_S:g} 秒內沒寫完的）', file=sys.stderr, flush=True)
        done.set()


if __name__ == '__main__':
    main()
