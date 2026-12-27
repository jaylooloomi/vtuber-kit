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
VOICE_DIR = (HERE / 'rehearsal-local' / 'voice').resolve()   # 本機語音檔，不進版控
STATIC = {'/': 'index.html', '/index.html': 'index.html', '/player.js': 'player.js', '/player.css': 'player.css'}
SHARED_FILES = {'/shared/snake.html': 'snake.html'}
MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
        '.json': 'application/json; charset=utf-8', '.psd': 'application/octet-stream', '.png': 'image/png',
        '.svg': 'image/svg+xml'}


class Server:
    def __init__(self, port, script_path, log_path, sim=False, fake_model=False, lease_ttl=30.0, wake_timeout=None):
        self.port = port
        self.sim = sim
        self.script = S.load(script_path)
        ask = None
        if fake_model:
            ask = lambda text, timeout: '這是假模型的回答。'
        else:
            ask = model.ask_claude
        self.show = Show(self.script, clock=time.monotonic, ask=ask, log_path=log_path,
                         lease_ttl=lease_ttl, wake_timeout=wake_timeout)
        self.last_hb = None
        self.hb_gaps = []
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
                # 語音檔只從本機 rehearsal-local/voice/ 讀；檔名經過 VOICE_RE 檢查，沒有檔就 404（播出頁會靜音）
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
            if p == '/api/next':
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
                return self._send(200, {'nonlocal_peers': srv.nonlocal_peers, 'model_calls': srv.show.budget['calls'],
                                        'safe_gaps_over_1_5s': srv.hb_gaps})
            return self._send(404, {'error': 'not found'})

        def do_POST(self):
            if not self._host_ok() or not self._origin_ok() or self.headers.get('X-Show-Control') != '1':
                return self._send(403, {'error': 'forbidden'})
            n = int(self.headers.get('Content-Length') or 0)
            if not 0 < n <= 8192:
                return self._send(400, {'error': 'body'})
            try:
                d = json.loads(self.rfile.read(n).decode('utf-8'))
                assert isinstance(d, dict)
            except Exception:
                return self._send(400, {'error': 'json'})
            p = urlparse(self.path).path
            sh = srv.show
            if p == '/api/control':
                return self._send(200, sh.command(d))
            if p == '/api/ack':
                return self._send(200, sh.ack(int(d.get('seq', -1)), str(d.get('status', '')), str(d.get('reason', ''))[:80]))
            if p == '/api/game':
                name = str(d.get('name', ''))[:32]
                data = d.get('data') if isinstance(d.get('data'), dict) else {}
                return self._send(200, sh.game_event(name, data))
            if p == '/api/heartbeat':
                now = time.monotonic()
                if srv.last_hb is not None and sh.state()['scene'] == 'safe' and now - srv.last_hb > 1.5:
                    srv.hb_gaps.append(round(now - srv.last_hb, 2))
                srv.last_hb = now
                return self._send(200, {'ok': True})
            if p == '/api/start':
                return self._send(200, {'started': sh.start()})
            if srv.sim and p == '/api/sim/question':
                return self._send(200, sh.viewer_question(str(d.get('event_id', '')), str(d.get('text', ''))[:100]))
            if srv.sim and p == '/api/sim/fault':
                allowed = {k: d[k] for k in ('game_freeze', 'reload_fail', 'prop_no_receipt') if k in d}
                return self._send(200, sh.set_fault(**allowed))
            return self._send(404, {'error': 'not found'})
    return H


def build(port, script_path, log_path, sim=False, fake_model=False, wake_timeout=None, lease_ttl=30.0):
    srv = Server(port, script_path, log_path, sim=sim, fake_model=fake_model,
                 wake_timeout=wake_timeout, lease_ttl=lease_ttl)
    httpd = ThreadingHTTPServer(('127.0.0.1', port), make_handler(srv))
    return srv, httpd


def main():
    ap = argparse.ArgumentParser(description='離線主播伺服器（只聽 127.0.0.1）')
    ap.add_argument('--port', type=int, default=int(os.environ.get('OFFLINE_SHOW_PORT', '8777')))
    ap.add_argument('--script', default=str(HERE / 'examples' / 'synthetic-script.json'))
    ap.add_argument('--log', default=str(HERE / 'rehearsal-local' / 'logs' / 'show.jsonl'))
    ap.add_argument('--sim', action='store_true', help='開放模擬注入端點（只給彩排與測試）')
    ap.add_argument('--fake-model', action='store_true', help='用假模型（不呼叫 Claude）')
    ap.add_argument('--wake-timeout', type=float, default=None)
    a = ap.parse_args()
    Path(a.log).parent.mkdir(parents=True, exist_ok=True)
    srv, httpd = build(a.port, a.script, a.log, sim=a.sim, fake_model=a.fake_model, wake_timeout=a.wake_timeout)
    threading.Thread(target=srv.tick_loop, daemon=True).start()
    print(f'http://127.0.0.1:{a.port}/  sim={a.sim} fake_model={a.fake_model}', flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop_flag.set()


if __name__ == '__main__':
    main()
