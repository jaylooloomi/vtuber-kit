"""彩排錄影工具：啟動伺服器、用 Playwright 開播出頁、錄影、記錄時間戳與計數。
錄影改用 CDP screencast：每一格畫面都帶著擷取時間（與頁面 Date.now() 同一時鐘），影片時間直接由這些時間組成（見 tools/timeline.py）。

用法（一次只跑一場）：
  python tools/rehearse.py --run a --script rehearsal-local/show-v1.json
  python tools/rehearse.py --run b --script rehearsal-local/show-v1-b.json --sim

--sim 會開模擬端點；(b) 會依時間注入：觀眾提問（兩次，第二次是重複）、遊戲卡住（凍結 ~7 秒後解凍，重開）、道具沒反應。
錄影存到 rehearsal-local/runs/<run>/，用完的影格會刪除，只留 mp4（時間對不上就不產出 mp4）。
"""
import argparse
import base64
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
import timeline as T  # noqa: E402  （tools/ 目錄，純計算）

HERE = Path(__file__).resolve().parents[1]
RUNS = HERE / 'rehearsal-local' / 'runs'
FFMPEG = os.environ.get('FFMPEG', 'ffmpeg')
FFPROBE = os.environ.get('FFPROBE', 'ffprobe')
VOICE_DIR = HERE / 'rehearsal-local' / 'voice'   # 開演前產好的語音（edge-tts 曉伊），演出中只讀本機檔
END_HOLD_S = 1.0                                  # 節目結束後再錄這麼久就停（之後影片裁到這裡）
END_PHASES = ('end', 'cut', 'error', 'blocked')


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


def mp3_seconds(path):
    r = subprocess.run([FFPROBE, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1',
                        str(path)], capture_output=True, text=True, timeout=60)
    return float(r.stdout.strip())


JPEG_Q = int(os.environ.get("REHEARSE_JPEG_Q", "90"))   # 錄影影格的 JPEG 品質（診斷用，預設 90）
MARK_EVERY_S = 20.0        # 開演後每隔這麼久再閃一次同步標記（驗證用；標記是洋紅色 400 毫秒方塊，見 web/player.js）


def is_magenta_frame(path):
    """影格（JPEG）左上角是否為同步標記的洋紅色。先降採樣到 1/4 再取平均，速度快。"""
    from PIL import Image
    im = Image.open(path)
    im.draft('RGB', (320, 180))
    px = list(im.convert('RGB').crop((0, 0, 30, 30)).getdata())
    n = len(px)
    r = sum(p[0] for p in px) / n
    g = sum(p[1] for p in px) / n
    b = sum(p[2] for p in px) / n
    return r > 200 and b > 200 and g < 80


def render_frames(out, run, frames, marks_client_ms, t0_client_ms, end_client_ms, logs, result):
    """frames：[(擷取時間秒, 影格路徑)]，已去重、依時間排序。
    1) 同步標記驗證（數量、殘差）；不過就丟 T.TimelineError，不產出影片。
    2) 用每格的擷取時間組成 25 fps 影片，裁頭（開始前 0.3 秒）與尾（結束後 1 秒）。
    回傳 (silent 影片路徑, 影片時間對應函式, 裁頭秒數)。"""
    origin = frames[0][0]
    flags = [(ts, is_magenta_frame(p)) for ts, p in frames]
    found_ts = T.marker_runs(flags)
    result['marker_check'] = T.check_markers(sorted(marks_client_ms), found_ts)   # 不過就丟例外
    result['frame_gaps'] = T.frame_gaps([ts for ts, _ in frames])
    durs = T.concat_durations([ts for ts, _ in frames])
    lst = out / 'frames' / 'concat.txt'
    with lst.open('w', encoding='utf-8') as f:
        for (ts, p), d in zip(frames, durs):
            f.write(f"file '{p.resolve().as_posix()}'\nduration {d:.6f}\n")
        f.write(f"file '{frames[-1][1].resolve().as_posix()}'\n")   # concat 格式：最後一格要再列一次
    full = out / f'{run}-full.mp4'
    subprocess.run([FFMPEG, '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', str(lst),
                    '-vf', 'fps=25,scale=1280:720', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
                    '-pix_fmt', 'yuv420p', '-an', str(full)], check=True)
    def to_video(client_ms):
        return T.to_video(client_ms, origin)
    trim = max(0.0, to_video(t0_client_ms) - 0.3)     # 正式影片從開始前 0.3 秒起算
    tail = to_video(end_client_ms) + 1.0 if end_client_ms else None
    result['origin_epoch_s'] = round(origin, 3)
    result['trim_start_s'] = round(trim, 3)
    result['mp4_end_video_s'] = round(tail, 3) if tail else None
    result['mp4_trim_start_s'] = round(trim, 3)
    silent = out / f'{run}-silent.mp4'
    cut = ['-t', f'{tail - trim:.3f}'] if tail else []
    subprocess.run([FFMPEG, '-y', '-loglevel', 'error', '-ss', f'{trim:.3f}', '-i', str(full), *cut,
                    '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '32', '-pix_fmt', 'yuv420p', '-an', str(silent)],
                   check=True)
    full.unlink(missing_ok=True)
    return silent, to_video, trim


def voice_timeline(logs, to_video, trim):
    """依 show.jsonl 的語音紀錄算每句在 mp4 時間軸上的位置。
    to_video 把瀏覽器時鐘（毫秒）換成錄影時間（由同步標記對應）；trim 是裁掉的開頭秒數。"""
    rows, failed = [], []
    for i, x in enumerate(logs):
        if x.get('kind') != 'voice' or x.get('phase') != 'start':
            continue
        name = x['name']
        end = next((y for y in logs[i + 1:] if y.get('kind') == 'voice' and y.get('name') == name
                    and y.get('phase') in END_PHASES), None)
        sub = next((y for y in reversed(logs[:i]) if y.get('kind') == 'voice' and y.get('name') == name
                    and y.get('phase') == 'sub'), None)
        start_s = to_video(x['client_ms']) - trim
        if end is None or end['phase'] in ('error', 'blocked'):
            failed.append({'name': name, 'phase': end['phase'] if end else 'no_end'})
            continue
        cut = end['phase'] == 'cut'
        played = (end['client_ms'] - x['client_ms']) / 1000 if cut else mp3_seconds(VOICE_DIR / name)
        rows.append({'name': name, 'start_s': round(start_s, 3), 'played_s': round(played, 3), 'cut': cut,
                     'end_phase': end['phase'],
                     'sub_s': round(to_video(sub['client_ms']) - trim, 3) if sub else None})
    for r in rows:
        r['gap_s'] = None if r['sub_s'] is None else round(r['start_s'] - r['sub_s'], 3)
    rows.sort(key=lambda r: r['start_s'])
    return rows, failed


def mix_voice(silent, out_mp4, rows, work):
    """把每句語音依播放時間（adelay）混進影片，音訊 AAC；不做音量正規化（normalize=0）。"""
    inputs, parts, labels = [], [], []
    for i, r in enumerate(rows):
        inputs += ['-i', str(VOICE_DIR / r['name'])]
        ms = max(0, round(r['start_s'] * 1000))
        cut = f"atrim=0:{r['played_s']:.3f}," if r['cut'] else ''
        parts.append(f"[{i + 1}:a]{cut}asetpts=PTS-STARTPTS,adelay={ms}|{ms},aformat=sample_rates=48000:channel_layouts=stereo[a{i}]")
        labels.append(f'[a{i}]')
    parts.append(''.join(labels) + f'amix=inputs={len(rows)}:normalize=0:dropout_transition=0[aout]')
    fc = work / 'mix-filter.txt'
    fc.write_text(';\n'.join(parts), encoding='utf-8')
    cmd = [FFMPEG, '-y', '-loglevel', 'error', '-i', str(silent)] + inputs + [
        '-filter_complex_script', str(fc), '-map', '0:v', '-map', '[aout]', '-c:v', 'copy',
        '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', str(out_mp4)]
    subprocess.run(cmd, check=True)
    fc.unlink(missing_ok=True)


def run(a):
    if not (VOICE_DIR / 'manifest.json').exists():
        raise SystemExit('缺少 rehearsal-local/voice/manifest.json，請先跑 tools/make_voice.py（開演前產檔）')
    port = a.port or free_port()
    out = RUNS / a.run
    out.mkdir(parents=True, exist_ok=True)
    log = out / 'show.jsonl'
    log.unlink(missing_ok=True)
    cmd = [sys.executable, str(HERE / 'server.py'), '--port', str(port), '--script', a.script, '--log', str(log), '--voice']
    if a.sim: cmd.append('--sim')
    if a.fake_model: cmd.append('--fake-model')
    if a.model_session: cmd.append('--model-session')   # 只有 (b) 才啟動常駐真模型；(a) 不帶
    env = dict(os.environ, OFFLINE_SHOW_PORT=str(port), OFFLINE_SHOW_LEASE_FILE=str(out / 'lease.json'))
    if a.wake_cmd:
        env['OFFLINE_SHOW_WAKE_CMD'] = a.wake_cmd           # (c-dry) 假導播：JSON 陣列，不經 shell
        env['OFFLINE_SHOW_DIRECTOR_LOG'] = str(out / 'fake-director.log')
    (out / 'lease.json').unlink(missing_ok=True)
    srv = subprocess.Popen(cmd, cwd=str(HERE), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(100):
        try:
            api(port, 'GET', '/api/state'); break
        except Exception:
            time.sleep(0.1)
    standby_proc = None
    if a.standby:
        # 值班：假導播跑 control.py watch，需要導播時自己跑 recover（不走外部喚醒指令）
        senv = dict(env, OFFLINE_SHOW_DIRECTOR_LOG=str(out / 'fake-director.log'))
        standby_proc = subprocess.Popen([sys.executable, str(HERE / 'tools' / 'fake_director.py'), '--standby'],
                                        cwd=str(HERE), env=senv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    counts = {'local': 0, 'nonlocal': []}
    errors = []
    result = {'run': a.run, 'script': Path(a.script).name, 'port': port, 'sim': a.sim}
    injections = []
    frames_dir = out / 'frames'
    frames_dir.mkdir(exist_ok=True)
    frame_list = []     # [(擷取時間秒, 影格路徑)]
    marks = []          # 頁面送出的同步標記時間（毫秒）
    try:
        with sync_playwright() as p:
            # 有頭模式但視窗放在螢幕外：headless 用軟體 WebGL，幀率只有 5～18，錄影會斷；有頭才用到 GPU（約 60 fps）
            # --mute-audio：錄影時不出聲；語音仍照常播放並回報起訖時間，聲音之後依紀錄混進 mp4
            br = p.chromium.launch(headless=False, args=['--autoplay-policy=no-user-gesture-required', '--ignore-gpu-blocklist', '--mute-audio',
                                                         '--window-position=-3000,-3000', '--window-size=1280,760',
                                                         '--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding',
                                                         '--disable-background-timer-throttling',
                                                         '--disable-features=CalculateNativeWinOcclusion'])
            ctx = br.new_context(viewport={'width': 1280, 'height': 720})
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
            # CDP screencast：每一格畫面附上擷取時間；收到就存檔並回報（不回報會停止送影格）
            cdp = ctx.new_cdp_session(page)
            def on_frame(ev):
                path = frames_dir / f'{len(frame_list):07d}.jpg'
                path.write_bytes(base64.b64decode(ev['data']))
                frame_list.append((float(ev['metadata']['timestamp']), path))
                cdp.send('Page.screencastFrameAck', {'sessionId': ev['sessionId']})
            cdp.on('Page.screencastFrame', on_frame)
            page.on('pageerror', lambda e: errors.append(str(e)[:200]))
            page.on('crash', lambda _p: errors.append('PAGE CRASHED'))
            br.on('disconnected', lambda _b: errors.append('BROWSER DISCONNECTED'))
            page.on('console', lambda m: errors.append('console.' + m.type + ': ' + m.text[:200]) if m.type == 'error' else None)
            page.goto(f'http://127.0.0.1:{port}/', wait_until='load')
            # 錄影從頁面載入完成後才開始（載入途中開始，影格會在導覽時中斷）
            cdp.send('Page.startScreencast', {'format': 'jpeg', 'quality': JPEG_Q, 'maxWidth': 1280, 'maxHeight': 720, 'everyNthFrame': 1})
            # 等遊戲與主持人載入完成
            ready = False
            for _ in range(300):
                ok = page.evaluate("() => { const w = document.getElementById('game').contentWindow; return !!(w && w.__APEX__ && w.__APEX__.game); }")
                hv = page.evaluate("() => !document.getElementById('start').hidden")
                if ok and hv:
                    ready = True; break
                page.wait_for_timeout(200)
            result['ready'] = ready
            # 同步標記：瀏覽器時鐘記下標記亮起的時刻，之後在影格裡找到同一格（見 is_magenta_frame／timeline.check_markers）
            mark_client_ms = int(page.evaluate('() => window.__mark()'))
            result['mark_client_ms'] = mark_client_ms
            marks.append(mark_client_ms)
            page.wait_for_timeout(2000)
            page.click('#start')
            t0 = time.time()
            last_mark_wall = t0
            result['t0_wall'] = t0
            result['t0_client_ms'] = int(t0 * 1000)
            # (b) 的注入排程（相對於開始按下的秒數）
            plan = []
            # 故障解除不靠固定秒數（字幕間隔會延後台詞），改依伺服器狀態：
            #   道具：G2 已停用該道具（disabled_props）後解除；遊戲：進入 stall 後解除凍結，讓重開能成功。
            clear_when = {}
            if a.plan == 'b':
                plan = [
                    (50.0, 'q', 'viewer', 'ask'),
                    (52.0, 'q', 'viewer', 'dup'),
                    (66.0, 'fault', {'prop_no_receipt': True}, 'prop'),
                    (88.0, 'fault', {'game_freeze': True}, 'freeze'),
                ]
            elif a.plan == 'c':
                # (c-dry)：卡住同時重開失敗 → 喚醒假導播 → 假導播清除故障、reload_game、goto、release
                plan = [(40.0, 'fault', {'game_freeze': True, 'reload_fail': True}, 'c-stall')]
            end_seen = None
            end_mark_client_ms = None
            try:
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
                    if a.plan != 'b':
                        pass   # (c-dry) 故障由假導播清除，錄影端不動
                    elif 'prop' not in clear_when and 'sim_prop' in st['disabled_props']:
                        api(port, 'POST', '/api/sim/fault', {'prop_no_receipt': False})
                        clear_when['prop'] = round(el, 2)
                        injections.append({'at': round(el, 2), 'what': 'fault_clear', 'arg': 'prop_no_receipt'})
                    if a.plan == 'b' and st.get('held') == 'stall' and 'freeze' not in clear_when:
                        api(port, 'POST', '/api/sim/fault', {'game_freeze': False})
                        clear_when['freeze'] = round(el, 2)
                        injections.append({'at': round(el, 2), 'what': 'fault_clear', 'arg': 'game_freeze'})
                    if end_seen is None and time.time() - last_mark_wall >= MARK_EVERY_S:
                        # 定期標記：每 MARK_EVERY_S 秒閃一次，驗證整段影格時間與頁面時間的一致性
                        marks.append(int(page.evaluate('() => window.__mark()')))
                        last_mark_wall = time.time()
                    if st['phase'] == 'ending' and end_seen is None:
                        end_seen = time.time()
                        if marks and time.time() - last_mark_wall < 2.0:
                            # 剛閃過定期標記：同一影格不再閃第二次（否則影片裡只找到一個，數量對不上）
                            end_mark_client_ms = marks[-1]
                        else:
                            end_mark_client_ms = int(page.evaluate('() => window.__mark()'))
                            marks.append(end_mark_client_ms)
                    if end_seen and time.time() - end_seen > END_HOLD_S:
                        break
                    if st['phase'] == 'stopped':
                        break
                    page.wait_for_timeout(500)
            except Exception as e:   # 錄影中斷也要留下結果（page 崩潰、逾時等）
                result['run_error'] = f'{type(e).__name__}: {str(e)[:200]}'
                errors.append('RUN ' + result['run_error'])
            result['counters_server'] = api(port, 'GET', '/api/counters')
            try:
                result['longtasks_top_ms'] = page.evaluate('window.__lt')[:40]
            except Exception:
                pass
            result['injections'] = injections
            result['ended'] = end_seen is not None
            result['end_seen_client_ms'] = int(end_seen * 1000) if end_seen else None
            result['mark_end_client_ms'] = end_mark_client_ms
            try:
                page.wait_for_timeout(1000)
                try:
                    cdp.send('Page.stopScreencast')
                except Exception:
                    pass
                page.close()
                ctx.close()
            except Exception as e:   # 頁面已崩潰時，影片可能還在；至少保留紀錄
                result.setdefault('run_error', f'close: {type(e).__name__}: {str(e)[:160]}')
            try:
                br.close()
            except Exception:
                pass
    finally:
        if standby_proc is not None and standby_proc.poll() is None:
            standby_proc.terminate()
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
    # 影格 → 影片：時間軸由每格的擷取時間決定；標記驗證不過就不產出 mp4（保留影格與紀錄以便查）
    mp4 = out / f'{a.run}.mp4'
    result['marks_client_ms'] = marks
    result['frames'] = len(frame_list)
    result['clock'] = 'cdp-frame-timestamps'
    (frames_dir / 'index.json').write_text(json.dumps([[ts, pth.name] for ts, pth in frame_list]), encoding='utf-8')   # 每格的擷取時間（診斷用）
    frames = T.dedupe_frames(frame_list)
    try:
        if not frames:
            raise T.TimelineError('沒有任何畫面（screencast 沒有送出影格）')
        if result.get('t0_client_ms') is None:
            raise T.TimelineError('沒有開演時間')
        silent, to_video, trim = render_frames(out, a.run, frames, marks, result['t0_client_ms'],
                                               result.get('end_seen_client_ms'), logs, result)
    except (T.TimelineError, RuntimeError, subprocess.CalledProcessError) as e:
        result['run_error'] = f'對齊失敗：{e}'
        result['mp4'] = None
        silent = None
    if silent is not None:
        rows, failed = voice_timeline(logs, to_video, trim)
        (out / 'voice-timeline.json').write_text(json.dumps({'rows': rows, 'failed': failed}, ensure_ascii=False, indent=1),
                                                 encoding='utf-8')
        result['voice_lines_played'] = len(rows)
        result['voice_lines_failed'] = failed
        result['voice_note'] = '聲音是依播放紀錄後製混入，不是現場側錄'
        if silent.exists() and rows:
            mix_voice(silent, mp4, rows, out)
            silent.unlink(missing_ok=True)
        elif silent.exists():
            silent.replace(mp4)   # 沒有任何語音紀錄：保留無聲影片，並在結果中標明
        if mp4.exists():
            result['mp4'] = str(mp4)
            result['mp4_mb'] = round(mp4.stat().st_size / 1e6, 1)
    if mp4.exists() or 'run_error' not in result:
        shutil.rmtree(frames_dir, ignore_errors=True)    # 影格只是中間檔；對齊失敗時保留，方便查
    (out / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k not in ('model_call_events',)}, ensure_ascii=False, indent=2))
    return result


if __name__ == '__main__':
    ns = argparse.ArgumentParser()
    ns.add_argument('--run', required=True, help='輸出資料夾名稱，例如 a、b、c-dry')
    ns.add_argument('--script', required=True)
    ns.add_argument('--plan', choices=['a', 'b', 'c'], default='a',
                    help='a：固定腳本；b：三種事件；c：卡住且重開失敗（c-dry 用假導播）')
    ns.add_argument('--sim', action='store_true')
    ns.add_argument('--fake-model', action='store_true')
    ns.add_argument('--model-session', action='store_true', help='啟動常駐真模型（只給正式 (b)）')
    ns.add_argument('--wake-cmd', default='', help='喚醒指令的 JSON 陣列，例如 ["python","tools/fake_director.py"]')
    ns.add_argument('--standby', action='store_true', help='值班：假導播以 watch＋recover 接手（不用外部喚醒指令）')
    ns.add_argument('--max-s', type=float, default=420)
    ns.add_argument('--port', type=int, default=0, help='固定埠（手動 (c) 時用，讓控制 CLI 能連上）')
    run(ns.parse_args())
