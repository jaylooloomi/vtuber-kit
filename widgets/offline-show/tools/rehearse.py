"""彩排錄影工具：啟動伺服器、用 Playwright 開播出頁，並由瀏覽器錄下本分頁的畫面與播出的聲音。

錄影：頁面內 getDisplayMedia（只選本分頁，靠 --auto-accept-this-tab-capture；suppressLocalAudioPlayback 讓聲音不從主人電腦喇叭出來）
加 MediaRecorder。畫面與聲音在同一個 webm、同一個時鐘，不再事後混音；資料每秒交給 Python 寫檔，Python 不逐格處理影像。
mp4 由 ffmpeg 轉出（影格補到固定 50 fps），聲音取自錄影本身。時間對應只用錄影開始的時刻；av_sync 在成品裡自己找聲音的位置，
所以這裡的對應只需約略正確。

用法（一次只跑一場）：
  python tools/rehearse.py --run a --script rehearsal-local/show-v1.json
  python tools/rehearse.py --run b --script rehearsal-local/show-v1-b.json --sim

--sim 會開模擬端點；(b) 會依時間注入：觀眾提問（兩次，第二次是重複）、遊戲卡住（凍結 ~7 秒後解凍，重開）、道具沒反應。
錄影存到 rehearsal-local/runs/<run>/：<run>-rec.webm（原始錄影，保留）與 <run>.mp4。
長度與實際錄影時間對不上、或缺畫面或聲音，就不產出 mp4，並在 result.json 寫明原因。
"""
import argparse
import base64
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright  # noqa: E402
from showlog import read_show_log  # noqa: E402

HERE = Path(__file__).resolve().parents[1]
RUNS = HERE / 'rehearsal-local' / 'runs'
FFMPEG = os.environ.get('FFMPEG', 'ffmpeg')
FFPROBE = os.environ.get('FFPROBE', 'ffprobe')
VOICE_DIR = Path(os.environ.get('OFFLINE_SHOW_VOICE_DIR') or (HERE / 'rehearsal-local' / 'voice-ready'))   # 開演前產好並裁掉開頭靜音的語音，演出中只讀本機檔
END_HOLD_S = 1.0                                  # 節目結束後再錄這麼久就停
END_PHASES = ('end', 'cut', 'guard', 'error', 'blocked')   # guard：語音播完的保險時間到（onended 沒來），與 cut 一樣以紀錄時間計長度
CAPTURE_FPS = 50        # 成品 mp4 的固定影格率（錄影的影格時間照原樣補進這個格子，約 20 毫秒一格）
CAPTURE_TOL_S = 1.0     # 成品長度與實際錄影時間相差超過這麼多，就不可信，不產出 mp4
SERVER_STOP_S = 25     # 請伺服器收尾後最多等這麼久（伺服器自己最多等紀錄寫完 15 秒）
LEAD_S = 0.3            # 開演前保留這麼久（之前的部分裁掉）
CODEC_MIME = {'vp8': 'video/webm;codecs=vp8,opus', 'h264': 'video/mp4;codecs=avc1.42E01E,mp4a.40.2'}

# 只在彩排錄影時注入，不影響正式播出頁
# 關掉瀏覽器的聲音處理（回音消除、降噪、自動增益）：這三項若開著，會改動錄進來的聲音；實際值由 track.getSettings() 讀回並檢查
AUDIO_CONSTRAINTS = {'echoCancellation': False, 'noiseSuppression': False, 'autoGainControl': False}
AUDIO_OFF_KEYS = ('echoCancellation', 'noiseSuppression', 'autoGainControl')

def audio_settings_problem(settings):
    """三項必須都是 False；缺少或不是 False 都算失敗，回傳說明（None 表示通過）。"""
    if not isinstance(settings, dict):
        return '沒有讀到聲音軌的設定（track.getSettings()）'
    bad = [k for k in AUDIO_OFF_KEYS if settings.get(k) is not False]
    if bad:
        return '聲音處理未關閉：' + '、'.join(f'{k}={settings.get(k)!r}' for k in bad)
    return None

CAPTURE_JS = """async (o) => {
  try {
    const s = await navigator.mediaDevices.getDisplayMedia({video: {frameRate: o.fps, width: {ideal: 1280}, height: {ideal: 720}}, audio: o.audio, preferCurrentTab: true,
      selfBrowserSurface: 'include', systemAudio: 'exclude', suppressLocalAudioPlayback: true});
    if (!s.getAudioTracks().length || !s.getVideoTracks().length) return {error: '擷取到的不是畫面加聲音'};
    const surf = s.getVideoTracks()[0].getSettings();
    if (surf.displaySurface !== 'browser') { s.getTracks().forEach((x) => x.stop()); return {error: '擷取到的不是本分頁（' + surf.displaySurface + '），已取消'}; }
    window.__stream = s;
    window.__chain = Promise.resolve();
    const rec = new MediaRecorder(s, {mimeType: o.mime, videoBitsPerSecond: o.vbps, audioBitsPerSecond: 160000});
    rec.ondataavailable = (e) => { if (!e.data.size) return; window.__chain = window.__chain.then(async () => {
      const b = new Uint8Array(await e.data.arrayBuffer());
      let bin = ''; for (let i = 0; i < b.length; i += 0x8000) bin += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000));
      await window.saveChunk(btoa(bin)); }); };
    window.__rec = rec;
    window.__recStart = Date.now();   // 開始錄的時刻（onstart 在負載高時可能延遲，不用它）
    rec.start(1000);
    const aset = s.getAudioTracks()[0].getSettings();   // 錄影開始後才讀：實際生效的聲音設定
    return {width: surf.width, height: surf.height, fps: surf.frameRate, mime: o.mime, vbps: o.vbps, audio: aset};
  } catch (e) { return {error: e.name + ': ' + e.message}; }
}"""

STOP_JS = """() => new Promise((r) => { window.__rec.onstop = r; window.__rec.stop(); })
  .then(() => window.__chain)
  .then(() => Date.now())"""
# 不在這裡停掉擷取的軌道：停掉本分頁的擷取軌道會讓 Chrome 關掉分頁（實測）；瀏覽器關閉時軌道一併結束

# 量畫面更新間隔（rAF）：錄影前後各一段，分清是節目畫面卡，還是錄影漏格
PERF_PROBE_JS = (Path(__file__).resolve().parent / 'perf_probe.js').read_text(encoding='utf-8')
RAF_JS = "window.__raf=[];(function f(t){window.__raf.push(performance.now());requestAnimationFrame(f);})();"
LONGTASK_JS = ("window.__lt=[];try{new PerformanceObserver(l=>{for(const e of l.getEntries()){const a=(e.attribution&&e.attribution[0])||{};"
               "window.__lt.push([Math.round(e.startTime),Math.round(e.duration),a.containerName||'',a.containerSrc||'',a.containerType||''])}"
               "}).observe({entryTypes:['longtask']})}catch(e){}")


ENV_CHECK_S = 10      # 開錄前：播出頁待機這麼久，量最近這段的每秒畫面更新次數
ENV_MIN_HZ = 55       # 每秒畫面更新至少這麼多次才算環境合格（開錄前與節目中都用這個門檻）
EXIT_ENV = 3          # 環境不合格（未錄影）或錄影中變差：不是節目失敗，也不是合格證據


class CaptureError(RuntimeError):
    pass


class EnvError(CaptureError):
    """開錄前環境不合格：未錄影，不產生影片。"""
    pass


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


def first_sub(records):
    """同一個語音檔的紀錄，由近到遠：碰到這一次播放的邊界之前的字幕紀錄；沒有就回 None。"""
    for y in records:
        if y.get('phase') == 'sub':
            return y
        if y.get('phase') in END_PHASES or y.get('phase') in ('audible', 'start'):
            return None
    return None


def voice_timeline(logs, to_video, trim):
    """依 show.jsonl 的語音紀錄算每句在 mp4 時間軸上的位置。
    to_video 把瀏覽器時鐘（毫秒）換成錄影時間（相對錄影開始）；trim 是裁掉的開頭秒數。"""
    rows, failed = [], []
    for i, x in enumerate(logs):
        if x.get('kind') != 'voice':
            continue
        # 缺檔或音訊沒啟動：只會記到 error／blocked，從來沒有 audible，要直接算失敗（否則全部缺檔也會被當成成功）
        if x.get('phase') in ('error', 'blocked'):
            failed.append({'name': x['name'], 'phase': x['phase']})
            continue
        # audible：排程估計的實際出聲（新版）；start：舊版 HTMLAudio 的 onplay（舊紀錄仍可讀）
        if x.get('phase') not in ('audible', 'start'):
            continue
        name = x['name']
        same = lambda ys: (y for y in ys if y.get('kind') == 'voice' and y.get('name') == name)
        end = next((y for y in same(logs[i + 1:]) if y.get('phase') in END_PHASES), None)
        # 字幕（sub）：新版在出聲之後、這句結束之前才記；舊紀錄記在 start 之前。
        # 兩邊都只找到這一次播放的邊界（結束，或另一次出聲）為止：同一個檔播兩次不會拿到另一次的
        sub = first_sub(same(logs[i + 1:])) or first_sub(same(reversed(logs[:i])))
        start_s = to_video(x['client_ms']) - trim
        if end is None or end['phase'] in ('error', 'blocked'):
            failed.append({'name': name, 'phase': end['phase'] if end else 'no_end'})
            continue
        cut = end['phase'] in ('cut', 'guard')
        played = (end['client_ms'] - x['client_ms']) / 1000 if cut else mp3_seconds(VOICE_DIR / name)
        rows.append({'name': name, 'start_s': round(start_s, 3), 'played_s': round(played, 3), 'cut': cut,
                     'end_phase': end['phase'],
                     'sub_s': round(to_video(sub['client_ms']) - trim, 3) if sub else None})
    for r in rows:
        r['gap_s'] = None if r['sub_s'] is None else round(r['start_s'] - r['sub_s'], 3)
    rows.sort(key=lambda r: r['start_s'])
    return rows, failed


def gaps_summary(ts):
    """ts：毫秒時間戳（rAF 或影格），回傳相鄰間隔的摘要。"""
    g = [b - a for a, b in zip(ts, ts[1:])]
    if not g:
        return None
    span = (ts[-1] - ts[0]) / 1000
    return {'n': len(g), 'max_ms': round(max(g), 1), 'over_120_ms': sum(1 for x in g if x > 120),
            'mean_hz': round(len(g) / span, 1) if span > 0 else None}


def webm_frame_times(webm):
    """錄影檔裡每一格視訊的時間（秒）。"""
    r = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries', 'packet=pts_time',
                        '-of', 'csv=p=0', str(webm)], capture_output=True, text=True, timeout=300)
    return [float(x) for x in r.stdout.split() if x.strip() and x.strip() != 'N/A']


def hz_last(ts, span_ms):
    """ts：毫秒時間戳（rAF）；取最後 span_ms 毫秒內的次數，換算成每秒次數。"""
    if not ts:
        return None
    last = ts[-1]
    n = sum(1 for t in ts if t >= last - span_ms)
    return round(n / (span_ms / 1000), 1)


def start_server(cmd, env, err_path):
    """伺服器的標準錯誤寫到檔案：接到管線卻不讀，寫滿 64 KB 後伺服器會卡住，收尾時只能強制關掉。"""
    with open(err_path, 'wb') as err:
        return subprocess.Popen(cmd, cwd=str(HERE), env=dict(env, PYTHONIOENCODING='utf-8'), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err)


def stop_server(srv, result):
    """請伺服器把紀錄寫完再離開；terminate() 在 Windows 是直接砍掉，還沒寫的會遺失。"""
    srv.stdin.close()
    try:
        srv.wait(timeout=SERVER_STOP_S)
    except subprocess.TimeoutExpired:
        srv.kill()
        srv.wait(timeout=5)
        result['server_killed'] = True
    result['server_exit'] = srv.returncode


def log_problems(result, logs, err_path):
    """這一場的紀錄可不可以當證據。回傳問題清單，空的才算完整。"""
    out = []
    if result.get('server_killed'):
        out.append(f'伺服器 {SERVER_STOP_S} 秒內沒有結束，被強制關閉')
    elif result.get('server_exit'):
        out.append(f'伺服器異常結束（結束碼 {result["server_exit"]}）')
    if result.get('show_bad_lines'):
        out.append(f'show.jsonl 有 {result["show_bad_lines"]} 行壞掉')
    lost = sum(x.get('n', 0) for x in logs if x['kind'] == 'log_dropped')
    said = re.findall('紀錄檔少了 ([0-9]+) 筆', err_path.read_text(encoding='utf-8', errors='replace')) if err_path.exists() else []
    lost = max([lost] + [int(n) for n in said])      # 伺服器收尾時印的是總數，含已寫明的 log_dropped
    if lost:
        out.append(f'紀錄少了 {lost} 筆')
    if logs and logs[-1]['kind'] != 'log_end' and not out:
        out.append('紀錄最後沒有 log_end，可能少了幾筆')
    return out


def run_status(result, flow, no_capture):
    """ok 只有在流程走完、沒有 run_error，且（錄影時）成品已產出、環境全程合格；其餘一律 failed。
    環境：開錄前不合格 → env_failed（未錄影）；錄影中變差 → env_degraded（那場不能當合格證據）。
    紀錄不完整（掉紀錄、壞行、伺服器被強制關閉）→ log_failed：流程與語音的檢查都靠紀錄，少了就不能算數。"""
    if not no_capture and result.get('env_precheck_ok') is False:
        return 'env_failed'
    if result.get('log_problems'):
        return 'log_failed'
    if flow or result.get('run_error'):
        return 'failed'
    if not no_capture and result.get('voice_lines_failed') and not result.get('voice_lines_played'):
        return 'failed'   # 語音全部失敗（沒有任何一句播出來）：不可以當成彩排成功
    if not no_capture and not result.get('mp4'):
        return 'failed'
    if not no_capture and result.get('env_in_run_ok') is False:
        return 'env_degraded'
    return 'ok'


def exit_code(status, expect_failure=False):
    """預設：ok → 0，failed、log_failed → 1，環境不合格或變差 → EXIT_ENV(3)。刻意測失敗（expect_failure）：failed → 2（預期的失敗，已記錄），ok → 1。"""
    if status in ('env_failed', 'env_degraded'):
        return EXIT_ENV
    if expect_failure:            # 紀錄不完整（log_failed）不是預期中的那種失敗
        return 2 if status == 'failed' else 1
    return 0 if status == 'ok' else 1


def flow_problems(plan, events):
    """每場都先確認流程走對（再看音字差）。回傳缺少的項目，空表示通過。
    共同：比賽開始、遊戲開始、比賽結束、節目收尾都要有。
    b：卡住事件、卡住後重開成功、道具無回執、觀眾提問有回答或備援。
    c：導播 take 成功 → 重開成功 → release → 從 B4 接回（之後又有比賽開始）→ 比賽結束 → 收尾，依序出現。"""
    missing = []

    def find(start, pred):
        for i in range(start, len(events)):
            if pred(events[i]):
                return i
        return None

    def need(label, pred, start=0):
        i = find(start, pred)
        if i is None:
            missing.append(label)
            return len(events)
        return i + 1

    need('比賽開始（match_start）', lambda e: e.get('kind') == 'match_start')
    need('遊戲開始（game_start）', lambda e: e.get('kind') == 'game_start')
    need('比賽結束（match_end）', lambda e: e.get('kind') == 'match_end')
    need('節目收尾（ending）', lambda e: e.get('kind') == 'ending')
    if plan == 'b':
        need('卡住事件（game_stall）', lambda e: e.get('kind') == 'game_stall')
        need('卡住後重開成功（reload done）', lambda e: e.get('kind') == 'reload' and e.get('result') == 'done')
        need('道具無回執（receipt failed）', lambda e: e.get('kind') == 'receipt' and e.get('status') == 'failed')
        need('觀眾提問有回答或備援（question）', lambda e: e.get('kind') == 'question' and e.get('status') in ('answered', 'fallback'))
    if plan == 'c':
        p = need('導播 take 成功', lambda e: e.get('kind') == 'cmd' and e.get('cmd') == 'take' and e.get('status') == 'done')
        p = need('接手後重開成功（reload_game done）', lambda e: e.get('kind') == 'cmd' and e.get('cmd') == 'reload_game' and e.get('status') == 'done', p)
        p = need('release 交還', lambda e: e.get('kind') == 'cmd' and e.get('cmd') == 'release' and e.get('status') == 'done', p)
        p = need('從 B4 接回（交還後比賽再開始）', lambda e: e.get('kind') == 'match_start', p)
        p = need('接回後比賽結束', lambda e: e.get('kind') == 'match_end', p)
        need('接回後節目收尾', lambda e: e.get('kind') == 'ending', p)
    return missing


def make_mp4(webm, mp4, trim_s, length_s):
    subprocess.run([FFMPEG, '-v', 'error', '-y', '-ss', f'{trim_s:.3f}', '-i', str(webm), '-t', f'{length_s:.3f}',
                    '-vf', 'scale=1280:720', '-r', str(CAPTURE_FPS), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
                    '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', str(mp4)], check=True, timeout=1800)


FRAME_W, FRAME_H = 1280, 720   # 錄影與成品的畫面尺寸；實際影格不是這個就不可信（底部或右側會被切）

def check_frame_size(webm):
    """錄影檔的實際影格尺寸必須是 1280×720；不是就報錯（例如 playwright 1.66.1 錄成 1280×712）。"""
    r = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
                        '-of', 'csv=p=0', str(webm)], capture_output=True, text=True, timeout=120)
    parts = [x.strip() for x in r.stdout.strip().split(',')]
    if len(parts) < 2 or not all(x.isdigit() for x in parts[:2]):
        raise CaptureError('讀不到錄影的畫面尺寸')
    w, h = int(parts[0]), int(parts[1])
    if (w, h) != (FRAME_W, FRAME_H):
        raise CaptureError(f'錄影畫面是 {w}×{h}，不是 {FRAME_W}×{FRAME_H}（畫面會被切，不可信）')
    return w, h


def archive_previous_run(out):
    """同名重跑：舊資料夾（有內容的）改名保留成 <名稱>.old-時間，不刪、也不和新的混在一起。沒有舊的就回傳 None。"""
    if not out.exists() or not any(out.iterdir()):
        return None
    stamp = time.strftime('%Y%m%d-%H%M%S')
    dest = out.with_name(f'{out.name}.old-{stamp}')
    n = 1
    while dest.exists():
        n += 1
        dest = out.with_name(f'{out.name}.old-{stamp}-{n}')
    out.rename(dest)
    return dest


def check_mp4(mp4, length_s):
    """成品要有畫面與聲音，長度與實際錄影時間相符；不符就報錯（不可信的錄影不產出）。"""
    r = subprocess.run([FFPROBE, '-v', 'error', '-show_entries', 'format=duration:stream=codec_type', '-of', 'json', str(mp4)],
                       capture_output=True, text=True, timeout=60)
    d = json.loads(r.stdout)
    kinds = {s['codec_type'] for s in d.get('streams', [])}
    if not {'video', 'audio'} <= kinds:
        raise CaptureError(f'成品缺少{"畫面" if "video" not in kinds else "聲音"}軌')
    dur = float(d['format']['duration'])
    if abs(dur - length_s) > CAPTURE_TOL_S:
        raise CaptureError(f'成品長度 {dur:.2f} 秒與錄影時間 {length_s:.2f} 秒相差超過 {CAPTURE_TOL_S} 秒')
    return dur


def _playwright_version():
    try:
        from importlib.metadata import version
        return version('playwright')
    except Exception:
        return None


def run(a):
    if not (VOICE_DIR / 'manifest.json').exists():
        raise SystemExit(f'缺少 {VOICE_DIR / "manifest.json"}，請先跑 tools/make_voice.py 與 tools/voice_trim.py（開演前產檔）')
    port = a.port or free_port()
    out = RUNS / a.run
    archived = archive_previous_run(out)   # 同名重跑：舊資料夾先改名保留，不刪、不混用
    out.mkdir(parents=True, exist_ok=True)
    log = out / 'show.jsonl'
    log.unlink(missing_ok=True)
    cmd = [sys.executable, str(HERE / 'server.py'), '--port', str(port), '--script', a.script, '--log', str(log), '--voice', '--stop-on-stdin-close']
    if a.sim: cmd.append('--sim')
    if a.fake_model: cmd.append('--fake-model')
    if a.model_session: cmd.append('--model-session')   # 只有 (b) 才啟動常駐真模型；(a) 不帶
    env = dict(os.environ, OFFLINE_SHOW_PORT=str(port), OFFLINE_SHOW_LEASE_FILE=str(out / 'lease.json'))
    if a.wake_cmd:
        env['OFFLINE_SHOW_WAKE_CMD'] = a.wake_cmd           # (c-dry) 假導播：JSON 陣列，不經 shell
        env['OFFLINE_SHOW_DIRECTOR_LOG'] = str(out / 'fake-director.log')
    (out / 'lease.json').unlink(missing_ok=True)
    err_path = out / 'server-stderr.txt'
    srv = start_server(cmd, env, err_path)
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
    result = {'run': a.run, 'script': Path(a.script).name, 'port': port, 'sim': a.sim,
              'archived_previous': archived.name if archived else None, 'playwright_version': _playwright_version()}
    injections = []
    webm = out / f"{a.run}-rec.{'mp4' if a.codec == 'h264' else 'webm'}"
    mp4 = out / f'{a.run}.mp4'
    rec_file = webm.open('wb') if not a.no_capture else open(os.devnull, 'wb')
    rec_start_ms = stop_ms = t0 = None
    try:
        with sync_playwright() as p:
            # 有頭模式但視窗放在螢幕外：headless 用軟體 WebGL，幀率只有 5～18；有頭才用到 GPU
            # 不加 --mute-audio：靜音會讓擷取到的聲音也是空的；改由 suppressLocalAudioPlayback 只擷取、不出聲
            br = p.chromium.launch(headless=False, args=['--autoplay-policy=no-user-gesture-required', '--ignore-gpu-blocklist',
                                                         '--window-position=-3000,-3000', '--window-size=1280,760',
                                                         '--auto-accept-this-tab-capture',
                                                         '--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding',
                                                         '--disable-background-timer-throttling',
                                                         '--disable-features=CalculateNativeWinOcclusion'])
            ctx = br.new_context(viewport={'width': 1280, 'height': 720})
            ctx.add_init_script(LONGTASK_JS)
            if os.environ.get('OFFLINE_SHOW_PERF_PROBE'):
                ctx.add_init_script(PERF_PROBE_JS)   # 先包裝，再由 RAF_JS 使用
            ctx.add_init_script(RAF_JS)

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
            page.expose_binding('saveChunk', lambda _src, b64: rec_file.write(base64.b64decode(b64)))
            page.on('pageerror', lambda e: errors.append(str(e)[:200]))
            page.on('crash', lambda _p: errors.append('PAGE CRASHED'))
            br.on('disconnected', lambda _b: errors.append('BROWSER DISCONNECTED ' + time.strftime('%H:%M:%S')))
            page.on('console', lambda m: errors.append('console.' + m.type + ': ' + m.text[:200]) if m.type == 'error' else None)
            # 127.0.0.1 是安全來源，navigator.mediaDevices（錄影用）可用
            page.goto(f'http://127.0.0.1:{port}/', wait_until='load')
            ready = False
            for _ in range(300):
                ok = page.evaluate("() => { const w = document.getElementById('game').contentWindow; return !!(w && w.__APEX__ && w.__APEX__.game); }")
                hv = page.evaluate("() => !document.getElementById('start').hidden")
                if ok and hv:
                    ready = True; break
                page.wait_for_timeout(200)
            result['ready'] = ready
            page.wait_for_timeout(2000)
            # 開錄前環境檢查：播出頁待機 ENV_CHECK_S 秒，最近這段的每秒畫面更新次數要 ≥ ENV_MIN_HZ，否則不錄影
            page.wait_for_timeout(ENV_CHECK_S * 1000)
            hz_pre = hz_last(page.evaluate('window.__raf'), ENV_CHECK_S * 1000)
            result['env_precheck_hz'] = hz_pre
            result['env_precheck_ok'] = hz_pre is not None and hz_pre >= ENV_MIN_HZ
            if not result['env_precheck_ok'] and not a.no_capture:
                raise EnvError(f'開錄前每秒畫面更新 {hz_pre} 次，低於 {ENV_MIN_HZ} 次，未錄影')
            raf_before = page.evaluate('window.__raf')
            result['codec_support'] = page.evaluate("() => ({vp8_webm: MediaRecorder.isTypeSupported('video/webm;codecs=vp8,opus'), "
                                                    "h264_mp4: MediaRecorder.isTypeSupported('video/mp4;codecs=avc1.42E01E,mp4a.40.2')})")
            result['capture_mode'] = 'off' if a.no_capture else 'on'
            result['settings'] = {'fps': a.fps, 'vbps': a.vbps, 'codec': a.codec}
            if not a.no_capture:
                wall_capture_start = time.time()
                cap = page.evaluate(CAPTURE_JS, {'fps': a.fps, 'vbps': a.vbps, 'mime': CODEC_MIME[a.codec], 'audio': AUDIO_CONSTRAINTS})
                result['capture_start'] = cap
                if cap.get('error'):
                    raise CaptureError('錄影無法開始：' + cap['error'])
                result['audio_settings'] = cap.get('audio')
                problem = audio_settings_problem(cap.get('audio'))
                result['audio_settings_ok'] = problem is None
                if problem:
                    raise CaptureError(problem)
                rec_start_ms = page.evaluate('window.__recStart')
                page.wait_for_timeout(1000)
                result['wall_capture_start'] = wall_capture_start
            page.wait_for_timeout(1000)
            # 節目窗口的量測起點：按下開始前的 rAF 與長任務位置
            raf_click_idx = len(page.evaluate('window.__raf'))
            perf_click = page.evaluate('performance.now()')
            result['wall_click'] = time.time()
            trace_out = os.environ.get('OFFLINE_SHOW_TRACE_OUT')   # 只給效能分析：Chrome 追蹤（CDP Tracing），按下開始時開始、結束時存檔
            trace_events = []
            if trace_out:
                cdp = page.context.new_cdp_session(page)
                cdp.on('Tracing.dataCollected', lambda ev: trace_events.extend(ev.get('value', [])))
                cdp.send('Tracing.start', {'categories': 'devtools.timeline,disabled-by-default-devtools.timeline,'
                                           'disabled-by-default-v8.cpu_profiler,v8.execute',
                                           'transferMode': 'ReportEvents'})
            prof_out = os.environ.get('OFFLINE_SHOW_CPU_PROFILE')   # 只給卡頓分析：CDP 取樣式 CPU 分析（按下開始時開始）
            prof = None
            if prof_out:
                prof = page.context.new_cdp_session(page)
                prof.send('Profiler.enable')
                prof.send('Profiler.setSamplingInterval', {'interval': 500})
                prof.send('Profiler.start')
            page.click('#start')
            t0 = time.time()
            result['t0_client_ms'] = int(t0 * 1000)
            result['rec_start_client_ms'] = rec_start_ms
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
            try:
                shots_taken = set()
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
                    if st['phase'] == 'ending' and end_seen is None:
                        end_seen = time.time()
                    if end_seen and time.time() - end_seen > END_HOLD_S:
                        break
                    if st['phase'] == 'stopped':
                        break
                    shot_dir = os.environ.get('OFFLINE_SHOW_SHOT_DIR')   # 只留截圖用：播出頁的畫面，依場景變化與每 15 秒各存一張
                    if shot_dir and (st.get('scene'), int(el) // 15) not in shots_taken:
                        shots_taken.add((st.get('scene'), int(el) // 15))
                        Path(shot_dir).mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=str(Path(shot_dir) / f'{int(el):04d}s-{st.get("scene")}.png'))
                    page.wait_for_timeout(500)
            except Exception as e:   # 錄影中斷也要留下結果（page 崩潰、逾時等）
                result['run_error'] = f'{type(e).__name__}: {str(e)[:200]}'
                errors.append('RUN ' + result['run_error'])
            result['counters_server'] = api(port, 'GET', '/api/counters')
            try:
                result['longtasks_top_ms'] = page.evaluate('window.__lt')[:40]
                if os.environ.get('OFFLINE_SHOW_PERF_PROBE'):
                    probe = page.evaluate('window.__probe || null')
                    result['warm_info'] = page.evaluate('window.__warmInfo || null')
                    Path(os.environ['OFFLINE_SHOW_PERF_PROBE']).parent.mkdir(parents=True, exist_ok=True)
                    Path(os.environ['OFFLINE_SHOW_PERF_PROBE']).write_text(json.dumps(probe, ensure_ascii=False), encoding='utf-8')
            except Exception:
                pass
            result['injections'] = injections
            result['ended'] = end_seen is not None
            try:
                if not a.no_capture:
                    stop_ms = page.evaluate(STOP_JS)
                    result['wall_stop'] = time.time()
                if prof_out:
                    prof_data = prof.send('Profiler.stop')['profile']
                    Path(prof_out).parent.mkdir(parents=True, exist_ok=True)
                    Path(prof_out).write_text(json.dumps(prof_data), encoding='utf-8')
                    result['cpu_profile'] = {'file': Path(prof_out).name, 'samples': len(prof_data.get('samples', []))}
                if trace_out:
                    done = {'flag': False}
                    cdp.on('Tracing.tracingComplete', lambda ev: done.__setitem__('flag', True))
                    cdp.send('Tracing.end')
                    for _ in range(200):
                        if done['flag']:
                            break
                        page.wait_for_timeout(100)
                    Path(trace_out).parent.mkdir(parents=True, exist_ok=True)
                    Path(trace_out).write_text(json.dumps({'traceEvents': trace_events}), encoding='utf-8')
                    result['trace'] = {'file': Path(trace_out).name, 'events': len(trace_events), 'perf_click_ms': perf_click}
                raf_all = page.evaluate('window.__raf')
                # 節目窗口（按開始 → 停止）的畫面更新間隔與長任務；兩種模式都量，才能對照
                result['wall_show_end'] = time.time()
                result['raf_show'] = gaps_summary(raf_all[raf_click_idx:])
                # 量測用：整段 rAF 時間線（同一個 performance.now 時鐘）與露出時刻，供分段計算
                result['reveal_ms'] = page.evaluate('window.__revealAt')
                (out / 'raf-show.json').write_text(json.dumps({'perf_click': perf_click, 'click_idx': raf_click_idx,
                                                              'ts': raf_all}), encoding='utf-8')
                hz_run = (result['raf_show'] or {}).get('mean_hz')
                result['env_in_run_hz'] = hz_run
                result['env_in_run_ok'] = hz_run is not None and hz_run >= ENV_MIN_HZ
                lts = [x for x in page.evaluate('window.__lt') if x[0] >= perf_click]
                result['longtasks_show'] = {'n': len(lts), 'total_ms': sum(x[1] for x in lts),
                                            'max_ms': max((x[1] for x in lts), default=0)}
                result['perf_click_ms'] = perf_click
                result['longtasks_show_list'] = [[round(x[0] - perf_click), x[1]] + list(x[2:]) for x in lts]   # 相對按下開始的毫秒；後三欄為來源（容器名、網址、類型）
                if not a.no_capture:
                    # 錄影前 3 秒與錄影期間的畫面更新間隔（rAF）
                    pre_ts = [t for t in raf_before if t >= raf_before[-1] - 3000] if raf_before else []
                    result['raf_before_capture'] = gaps_summary(pre_ts)
                    result['raf_during_capture'] = gaps_summary(raf_all[len(raf_before):])
            except Exception as e:
                result.setdefault('run_error', f'stop: {type(e).__name__}: {str(e)[:160]}')
            # 停止之後才關閉；關閉時的錯誤不影響已停止的錄影（實測：關分頁會讓 context 先關，屬預期）
            try:
                page.wait_for_timeout(500)
                br.close()
            except Exception as e:
                errors.append(f'close: {type(e).__name__}: {str(e)[:120]}')
    except CaptureError as e:
        result['run_error'] = str(e)
    finally:
        rec_file.close()
        if result.get('env_precheck_ok') is False and webm.exists() and webm.stat().st_size == 0:
            webm.unlink()   # 環境不合格：未錄影，不留空的錄影檔
        if standby_proc is not None and standby_proc.poll() is None:
            standby_proc.terminate()
        stop_server(srv, result)
        time.sleep(0.2)
    # 開錄前就不合格時還沒有任何紀錄（show.jsonl 不存在）：照空紀錄處理，結果仍寫入 result.json
    logs, bad_lines = read_show_log(log) if log.exists() else ([], 0)
    result['show_bad_lines'] = bad_lines   # 壞行跳過並記數量（寫入已加鎖；這裡只是防線）
    if bad_lines:
        print(f'show.jsonl 有 {bad_lines} 行壞掉，已跳過', file=sys.stderr)
    result['log_problems'] = log_problems(result, logs, err_path)
    if result['log_problems']:
        print('紀錄不完整：' + '、'.join(result['log_problems']), file=sys.stderr)
    flow = flow_problems(a.plan, logs)
    result['flow_missing'] = flow
    if flow:
        print('流程檢查未通過，缺：' + '、'.join(flow), file=sys.stderr)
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
    result['clock'] = 'webm-capture'
    result['rec_bytes'] = webm.stat().st_size if webm.exists() else 0
    # 成品：裁到開演前 LEAD_S 秒，長度到錄影結束為止；缺任何條件就不產出 mp4
    if 'run_error' not in result and rec_start_ms and stop_ms and t0 and webm.exists():
        try:
            trim = max(0.0, (result['t0_client_ms'] - rec_start_ms) / 1000 - LEAD_S)
            length = (stop_ms - rec_start_ms) / 1000 - trim
            check_frame_size(webm)
            times = webm_frame_times(webm)
            gaps = [b - a for a, b in zip(times, times[1:])]
            result['frames_captured'] = len(times)
            result['frame_gap_max_s'] = round(max(gaps), 3) if gaps else None
            result['frame_gap_over_0_12_s'] = sum(1 for g in gaps if g > 0.12)
            make_mp4(webm, mp4, trim, length)
            dur = check_mp4(mp4, length)
            result['mp4'] = str(mp4)
            result['mp4_s'] = round(dur, 2)
            result['mp4_mb'] = round(mp4.stat().st_size / 1e6, 1)
            result['trim_start_s'] = round(trim, 3)
            rows, failed = voice_timeline(logs, lambda ms: (ms - rec_start_ms) / 1000, trim)
            (out / 'voice-timeline.json').write_text(json.dumps({'rows': rows, 'failed': failed}, ensure_ascii=False, indent=1),
                                                     encoding='utf-8')
            result['voice_lines_played'] = len(rows)
            result['voice_lines_failed'] = failed
        except (CaptureError, subprocess.CalledProcessError) as e:
            result['run_error'] = (f'環境不合格：{e}' if isinstance(e, EnvError) else f'錄影不可信：{e}')
            if mp4.exists():
                mp4.unlink()
            result['mp4'] = None
    elif 'run_error' not in result and not a.no_capture:
        result['run_error'] = '錄影不完整：沒有開演時間或停止時間'
    result['run_status'] = run_status(result, flow, a.no_capture)
    result['wall_result'] = time.time()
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
    ns.add_argument('--no-capture', action='store_true', help='對照用：同一段節目但不錄影（只量畫面與長任務）')
    ns.add_argument('--fps', type=int, default=30, help='錄影的目標影格率（不低於 20）')
    ns.add_argument('--vbps', type=int, default=4000000, help='錄影的視訊位元率')
    ns.add_argument('--codec', choices=['vp8', 'h264'], default='vp8', help='錄影編碼（h264 需瀏覽器支援）')
    ns.add_argument('--expect-failure', action='store_true',
                    help='刻意測失敗的情境（例如重開兩次都失敗的對照）：失敗時退出碼 2，通過時退出碼 1；預設不加，失敗一律退出碼 1')
    ns_args = ns.parse_args()
    res = run(ns_args)
    missed = res.get('voice_lines_failed') or []
    if missed and res.get('run_status') == 'ok':
        # 只缺幾句（仍有句子播出）：結束碼照常，收尾提醒寫出缺幾句，不要悄悄當成完整
        print(f'提醒：{len(missed)} 句語音缺檔或未出聲，已列在 result.json 的 voice_lines_failed：'
              + '、'.join(str(m.get('name')) for m in missed), file=sys.stderr)
    sys.exit(exit_code(res['run_status'], ns_args.expect_failure))
