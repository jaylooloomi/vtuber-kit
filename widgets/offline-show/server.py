"""離線主播伺服器（只聽 127.0.0.1）：播出頁、控制端點、模擬注入（--sim 才開）。

安全：
- 每個請求都檢查 Host 必須是 127.0.0.1 或 localhost（擋 DNS rebinding）。
- POST 必須帶自訂標頭 X-Show-Control: 1，且 Origin 若存在必須是本機。跨來源網頁無法在不過預檢的情況下加這個標頭。
- 控制指令一律過白名單（見 show/engine.py）。
"""
import argparse
import json
import os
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
PAGE_FG_STALE_S = 5.0    # 前景頁（已載入）5 秒沒心跳就視為離開
PAGE_LOADING_FG_S = 30.0 # 載入中的前景頁：人物與遊戲載入時主執行緒會忙碌，寬限 30 秒（載入完成後回到 5 秒）
PAGE_BG_STALE_S = 75.0   # 背景分頁的計時器可能被降到每分鐘一次，所以背景頁寬限 75 秒


def page_is_owner(srv, d):
    """目前的播出頁代號與請求帶的代號相同才算數。呼叫端需持有 srv.page_lock。"""
    return srv.page is not None and d.get('pid') == srv.page['pid']


def page_claim(srv, d):
    """播出頁登記（先到先得，整段在 srv.page_lock 內完成）。
    成功：沒有播出頁、原播出頁已讓位，或它逾時（前景已載入 5 秒、前景載入中 30 秒、背景 75 秒沒心跳）。
    被拒：記下這個新頁被拒的時間。之後若原播出頁送過心跳（代表還活著）回 preview，新頁停止重試；
    原播出頁一直沒有心跳就回 wait，新頁繼續重試到它逾時再接手。release=true 表示舊頁讓位（pagehide）。"""
    pid = str(d.get('pid', ''))[:64]
    if not pid:
        return {'owner': False, 'reason': 'no_pid'}
    with srv.page_lock:
        now = time.monotonic()
        cur = srv.page
        if d.get('release'):
            if cur is not None and cur['pid'] == pid:
                srv.page = None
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
                denied = srv.page_denied.get(pid)
                if denied is None:
                    srv.page_denied[pid] = {'at': now}
                    return {'owner': False, 'reason': 'wait'}
                if cur['last'] > denied['at']:
                    return {'owner': False, 'reason': 'preview'}   # 原播出頁被拒後還送過心跳：還活著
                return {'owner': False, 'reason': 'wait'}
        srv.page_denied.pop(pid, None)
        srv.page = {'pid': pid, 'last': now, 'hidden': hidden, 'loaded': False}   # 每次頁面載入（含重新整理）都從載入中開始
        srv.show.heartbeat(hidden=hidden)   # 換成新的播出頁：背景狀態以新頁為準
        return {'owner': True}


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
        self.page = None   # 目前的播出頁：{'pid', 'last', 'hidden'}；只有它的心跳與事件會被採用（先到先得）
        self.page_lock = threading.Lock()   # 登記、代號檢查、心跳更新都在這把鎖內（多執行緒伺服器）
        self.page_denied = {}               # 被拒登記的新頁代號 → {'at'}
        self.nonlocal_peers = 0   # 來源不是 127.0.0.1 的請求數（應為 0）
        self.stop_flag = threading.Event()

    def tick_loop(self):
        while not self.stop_flag.is_set():
            try:
                self.show.tick()
            except Exception as e:  # 不讓計時執行緒死掉
                self.show._log('tick_error', err=type(e).__name__)
            time.sleep(0.1)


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

        def _send(self, code, body, ctype='application/json; charset=utf-8'):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            try:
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
                with srv.page_lock:
                    owner = page_is_owner(srv, {'pid': q.get('pid', '')})
                if not owner:
                    return self._send(409, {'error': 'not_owner'})   # 不是播出頁不給指令
                after = int(q['after']) if q.get('after', '').isdigit() else 0
                return self._send(200, srv.show.next_directives(after))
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
                return self._send(403, {'error': 'forbidden'})
            try:
                n = int(self.headers.get('Content-Length') or 0)
            except ValueError:
                self.close_connection = True   # 長度不明，不能再讀下一個請求
                return self._send(400, {'error': 'body'})
            if not 0 < n <= 8192:
                self.close_connection = True   # 沒讀完的 body 會讓下一個請求錯位，直接關連線
                return self._send(400, {'error': 'body'})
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
                with srv.page_lock:
                    owner = page_is_owner(srv, d)
                    if owner and p == '/api/heartbeat':
                        srv.page['last'] = time.monotonic()
                        if 'hidden' in d:
                            srv.page['hidden'] = bool(d.get('hidden'))
                        if d.get('loaded'):
                            srv.page['loaded'] = True   # 只會從載入中變成已載入，同一次載入不會變回去
                if not owner:
                    # 不是目前播出頁（預覽頁、舊頁、或沒帶代號）：一律不採用
                    return self._send(409, {'error': 'not_owner'})
            if p == '/api/watch':
                # 值班 watch 的心跳／通知：只登記，不接手
                return self._send(200, sh.watch_report(str(d.get('state', '')), (str(d.get('event') or '')[:64] or None)))
            if p == '/api/control':
                return self._send(200, sh.command(d))
            if p == '/api/ack':
                try:
                    seq = int(d.get('seq', -1))
                except (TypeError, ValueError):
                    return self._send(400, {'error': 'seq'})
                return self._send(200, sh.ack(seq, str(d.get('status', '')), str(d.get('reason', ''))[:80]))
            if p == '/api/game':
                name = str(d.get('name', ''))[:32]
                data = d.get('data') if isinstance(d.get('data'), dict) else {}
                return self._send(200, sh.game_event(name, data))
            if p == '/api/heartbeat':
                now = time.monotonic()
                if srv.last_hb is not None and sh.state()['scene'] == 'safe' and now - srv.last_hb > 1.5:
                    srv.hb_gaps.append(round(now - srv.last_hb, 2))
                srv.last_hb = now
                if 'hidden' in d:
                    sh.heartbeat(hidden=bool(d.get('hidden')))   # 心跳帶的背景狀態：以它為準
                return self._send(200, {'ok': True})
            if p == '/api/start':
                return self._send(200, {'started': sh.start()})
            if p == '/api/voice':
                # 播出頁回報語音的實際開始、結束與被切掉的時間（瀏覽器時鐘，毫秒）
                name = str(d.get('name', ''))[:80]
                if not S.VOICE_RE.match(name):
                    return self._send(400, {'error': 'voice'})
                phase = str(d.get('phase', ''))[:8]
                if phase not in ('play', 'audible', 'sub', 'paint', 'start', 'end', 'cut', 'guard', 'error', 'blocked'):   # play：叫播放；audible：估計實際出聲；sub：字幕出現；paint：字幕真的畫到螢幕的那一格；guard：語音播完的保險時間到（onended 沒來）；start：舊版（已不再送）
                    return self._send(400, {'error': 'phase'})
                try:
                    ms = int(d.get('ms') or 0)
                except (TypeError, ValueError):
                    return self._send(400, {'error': 'ms'})
                sh._log('voice', name=name, phase=phase, client_ms=ms)
                return self._send(200, {'ok': True})
            if srv.sim and p == '/api/sim/question':
                return self._send(200, sh.viewer_question(str(d.get('event_id', '')), str(d.get('text', ''))[:100]))
            if srv.sim and p == '/api/sim/fault':
                allowed = {k: d[k] for k in ('game_freeze', 'reload_fail', 'prop_no_receipt') if k in d}
                return self._send(200, sh.set_fault(**allowed))
            return self._send(404, {'error': 'not found'})
    return H


def build(port, script_path, log_path, sim=False, fake_model=False, wake_timeout=None, lease_ttl=60.0,
          model_session=False, voice=False):
    srv = Server(port, script_path, log_path, sim=sim, fake_model=fake_model,
                 wake_timeout=wake_timeout, lease_ttl=lease_ttl, model_session=model_session, voice=voice)
    httpd = ThreadingHTTPServer(('127.0.0.1', port), make_handler(srv))
    return srv, httpd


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
    a = ap.parse_args()
    # 行程層級稽核：只在伺服器行程裝上，計數對外連線、DNS 與子行程
    sys.addaudithook(_audit)
    Path(a.log).parent.mkdir(parents=True, exist_ok=True)
    srv, httpd = build(a.port, a.script, a.log, sim=a.sim, fake_model=a.fake_model, wake_timeout=a.wake_timeout,
                       model_session=a.model_session, voice=a.voice)
    threading.Thread(target=srv.tick_loop, daemon=True).start()
    print(f'http://127.0.0.1:{a.port}/  sim={a.sim} fake_model={a.fake_model} model_session={a.model_session}', flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop_flag.set()
        if srv.session is not None:
            srv.session.close()


if __name__ == '__main__':
    main()
