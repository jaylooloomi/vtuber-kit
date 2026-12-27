"""彩排錄影工具：啟動伺服器、用 Playwright 開播出頁、錄影、記錄時間戳與計數。

用法（一次只跑一場）：
  python tools/rehearse.py --run a --script rehearsal-local/show-v1.json
  python tools/rehearse.py --run b --script rehearsal-local/show-v1-b.json --sim

--sim 會開模擬端點；(b) 會依時間注入：觀眾提問（兩次，第二次是重複）、遊戲卡住（凍結 ~7 秒後解凍，重開）、道具沒反應。
錄影存到 rehearsal-local/runs/<run>/，用完的 webm 會刪除，只留 mp4。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import socket
from playwright.sync_api import sync_playwright  # noqa: E402
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
RUNS = HERE / 'rehearsal-local' / 'runs'
FFMPEG = os.environ.get('FFMPEG', 'ffmpeg')


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


def api(port, method, path, body=None):
    data = json.dumps(body).encode('utf-8') if body is not None else None
    r = urllib.request.Request(f'http://127.0.0.1:{port}{path}', data=data, method=method)
    r.add_header('X-Show-Control', '1')
    if data is not None:
        r.add_header('Content-Type', 'application/json')
    with urllib.request.urlopen(r, timeout=10) as resp:
        return json.loads(resp.read().decode('utf-8'))


def run(a):
    port = a.port or free_port()
    out = RUNS / a.run
    out.mkdir(parents=True, exist_ok=True)
    log = out / 'show.jsonl'
    log.unlink(missing_ok=True)
    cmd = [sys.executable, str(HERE / 'server.py'), '--port', str(port), '--script', a.script, '--log', str(log)]
    if a.sim: cmd.append('--sim')
    if a.fake_model: cmd.append('--fake-model')
    srv = subprocess.Popen(cmd, cwd=str(HERE), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(100):
        try:
            api(port, 'GET', '/api/state'); break
        except Exception:
            time.sleep(0.1)
    counts = {'local': 0, 'nonlocal': []}
    errors = []
    result = {'run': a.run, 'script': Path(a.script).name, 'port': port, 'sim': a.sim}
    injections = []
    rec_dir = out / 'video'
    rec_dir.mkdir(exist_ok=True)
    try:
        with sync_playwright() as p:
            # 有頭模式但視窗放在螢幕外：headless 用軟體 WebGL，幀率只有 5～18，錄影會斷；有頭才用到 GPU（約 60 fps）
            br = p.chromium.launch(headless=False, args=['--autoplay-policy=no-user-gesture-required', '--ignore-gpu-blocklist',
                                                         '--window-position=-3000,-3000', '--window-size=1280,760',
                                                         '--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding',
                                                         '--disable-background-timer-throttling',
                                                         '--disable-features=CalculateNativeWinOcclusion'])
            ctx = br.new_context(viewport={'width': 1280, 'height': 720}, record_video_dir=str(rec_dir),
                                 record_video_size={'width': 1280, 'height': 720})
            ctx.add_init_script("window.__lt=[];try{new PerformanceObserver(l=>{for(const e of l.getEntries())window.__lt.push([Math.round(e.startTime),Math.round(e.duration)])}).observe({entryTypes:['longtask']})}catch(e){}")

            def route(r):
                u = r.request.url
                if u.startswith(f'http://127.0.0.1:{port}/'):
                    counts['local'] += 1
                    key = r.request.method + ' ' + u[len(f'http://127.0.0.1:{port}'):].split('?')[0][:40]
                    counts.setdefault('paths', {})
                    counts['paths'][key] = counts['paths'].get(key, 0) + 1
                    r.continue_()
                elif u.startswith(('data:', 'blob:')):
                    r.continue_()
                else:
                    counts['nonlocal'].append(u[:120])
                    r.abort()
            ctx.route('**/*', route)
            page = ctx.new_page()
            page.on('pageerror', lambda e: errors.append(str(e)[:200]))
            page.on('console', lambda m: errors.append('console.' + m.type + ': ' + m.text[:200]) if m.type == 'error' else None)
            page.goto(f'http://127.0.0.1:{port}/', wait_until='load')
            # 等遊戲與主持人載入完成
            ready = False
            for _ in range(300):
                ok = page.evaluate("() => { const w = document.getElementById('game').contentWindow; return !!(w && w.__APEX__ && w.__APEX__.game); }")
                hv = page.evaluate("() => !document.getElementById('start').hidden")
                if ok and hv:
                    ready = True; break
                page.wait_for_timeout(200)
            result['ready'] = ready
            page.wait_for_timeout(2000)
            page.click('#start')
            t0 = time.time()
            result['t0_wall'] = t0
            # (b) 的注入排程（相對於開始按下的秒數）
            plan = []
            # 故障解除不靠固定秒數（字幕間隔會延後台詞），改依伺服器狀態：
            #   道具：G2 已停用該道具（disabled_props）後解除；遊戲：進入 stall 後解除凍結，讓重開能成功。
            clear_when = {}
            if a.run.startswith('b'):
                plan = [
                    (50.0, 'q', 'viewer', 'ask'),
                    (52.0, 'q', 'viewer', 'dup'),
                    (66.0, 'fault', {'prop_no_receipt': True}, 'prop'),
                    (88.0, 'fault', {'game_freeze': True}, 'freeze'),
                ]
            end_seen = None
            while time.time() - t0 < a.max_s:
                el = time.time() - t0
                while plan and el >= plan[0][0]:
                    at, kind, arg, tag = plan.pop(0)
                    if kind == 'q':
                        eid = 'q-viewer-1' if tag == 'ask' else 'q-viewer-1'
                        r = api(port, 'POST', '/api/sim/question', {'event_id': eid, 'text': '主播你是 AI 嗎？'})
                        injections.append({'at': round(el, 2), 'what': 'viewer_question', 'tag': tag, 'result': r.get('status')})
                    else:
                        api(port, 'POST', '/api/sim/fault', arg)
                        injections.append({'at': round(el, 2), 'what': 'fault', 'arg': arg})
                st = api(port, 'GET', '/api/state')
                if 'prop' not in clear_when and 'sim_prop' in st['disabled_props']:
                    api(port, 'POST', '/api/sim/fault', {'prop_no_receipt': False})
                    clear_when['prop'] = round(el, 2)
                    injections.append({'at': round(el, 2), 'what': 'fault_clear', 'arg': 'prop_no_receipt'})
                if st.get('held') == 'stall' and 'freeze' not in clear_when:
                    api(port, 'POST', '/api/sim/fault', {'game_freeze': False})
                    clear_when['freeze'] = round(el, 2)
                    injections.append({'at': round(el, 2), 'what': 'fault_clear', 'arg': 'game_freeze'})
                if st['phase'] == 'ending' and end_seen is None:
                    end_seen = time.time()
                if end_seen and time.time() - end_seen > 4:
                    break
                if st['phase'] == 'stopped':
                    break
                page.wait_for_timeout(500)
            result['counters_server'] = api(port, 'GET', '/api/counters')
            try:
                result['longtasks_top_ms'] = page.evaluate('window.__lt')[:40]
            except Exception:
                pass
            result['injections'] = injections
            result['ended'] = end_seen is not None
            page.wait_for_timeout(1000)
            video = page.video
            page.close()
            ctx.close()
            webm = Path(video.path())
            br.close()
            result['webm'] = str(webm)
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except subprocess.TimeoutExpired:
            srv.kill()
        time.sleep(0.2)
    logs = [json.loads(l) for l in log.read_text(encoding='utf-8').splitlines() if l.strip()]
    start = next((x for x in logs if x['kind'] == 'start'), None)
    ending = next((x for x in logs if x['kind'] == 'ending'), None)
    if start and ending:
        result['show_length_s'] = round(ending['t'] - start['t'], 2)
    result['model_calls'] = sum(1 for x in logs if x['kind'] == 'model_call' and x.get('status') != 'skipped')
    result['model_call_events'] = [x for x in logs if x['kind'] in ('model_call', 'model_error')]
    result['browser_requests_local'] = counts['local']
    result['browser_requests_nonlocal'] = counts['nonlocal']
    result['browser_paths'] = counts.get('paths', {})
    result['page_errors'] = errors[:20]
    # 錄影轉 720p mp4
    webm = Path(result.get('webm', ''))
    if webm.exists():
        mp4 = out / f'{a.run}.mp4'
        subprocess.run([FFMPEG, '-y', '-loglevel', 'error', '-i', str(webm), '-vf', 'scale=1280:720', '-c:v', 'libx264',
                        '-preset', 'veryfast', '-crf', '32', '-pix_fmt', 'yuv420p', '-an', str(mp4)], check=False)
        if mp4.exists():
            result['mp4'] = str(mp4)
            result['mp4_mb'] = round(mp4.stat().st_size / 1e6, 1)
        webm.unlink(missing_ok=True)
        try:
            shutil.rmtree(rec_dir)
        except OSError:
            pass
    (out / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k not in ('model_call_events',)}, ensure_ascii=False, indent=2))
    return result


if __name__ == '__main__':
    ns = argparse.ArgumentParser()
    ns.add_argument('--run', required=True)
    ns.add_argument('--script', required=True)
    ns.add_argument('--sim', action='store_true')
    ns.add_argument('--fake-model', action='store_true')
    ns.add_argument('--max-s', type=float, default=420)
    ns.add_argument('--port', type=int, default=0, help='固定埠（手動 (c) 時用，讓控制 CLI 能連上）')
    run(ns.parse_args())
