"""從成品 mp4 量音字同步：字幕第一次出現的那一格，對上該句語音檔在影片聲音軌裡的起點。

做法（只讀 mp4 與本機語音檔，不用播放紀錄量結果）：
  1. 聲音：從 mp4 解出 16 kHz 單聲道，用該句語音檔的開頭片段做正規化互相關，找到它在影片聲音軌的位置 A
     （語音檔第 0 個取樣 = 播放起點）。播放紀錄只給搜尋範圍（start_s ± 1.5 秒）。
  2. 字幕：字幕框內部（框是不透明的，框內只會因字幕文字改變）逐格比較，文字改變的那一格就是字幕出現的格 S。
     取 [A−1.2, A+0.6] 內最後一次改變。
  3. 誤差 = S − A（負數代表字幕比聲音早）。

用法：python tools/av_sync.py <影片.mp4> <voice-timeline.json> [--out 結果.json]
輸出每句的 A、S、誤差，以及平均、平均絕對值、最大絕對值，並依前／中／後段分組。
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
VOICE_DIR = HERE / 'rehearsal-local' / 'voice'
FFMPEG = os.environ.get('FFMPEG', 'ffmpeg')
FFPROBE = os.environ.get('FFPROBE', 'ffprobe')
SR = 16000
# 字幕框內部（框 bottom:40px、高 96px，1280x720 畫面）；只取框內側，避開邊框
BOX = {'x': 958, 'y': 596, 'w': 292, 'h': 72}   # 字幕框在 1280x720 畫面右下（x≈952～1262、y≈588～676）；只取框內側，避開遊戲畫面
DARK_LEVEL = 110        # 文字是深色（約 40～80），框是淺色（約 250）；低於這個灰階視為文字
NEW_T = 0.015           # 與這句樣板的像素不同比例 ≤1.5%：是這句（實測新字幕首格約 1.2%，舊字幕約 2.5%，隱藏約 17%）
PAD_BEFORE_S = 1.2
PAD_AFTER_S = 0.6
SEARCH_S = 1.5
PASS_S = 0.12


def decode_audio(path):
    p = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-vn', '-ac', '1', '-ar', str(SR),
                        '-f', 's16le', '-'], capture_output=True, timeout=900)
    if p.returncode != 0:
        raise RuntimeError(f'解碼失敗：{Path(path).name}')
    return np.frombuffer(p.stdout, np.int16).astype(np.float32) / 32768.0


def frame_times(video):
    p = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'frame=pts_time',
                        '-of', 'default=nw=1:nk=1', str(video)], capture_output=True, text=True, timeout=900)
    return np.array([float(x) for x in p.stdout.split() if x.strip()])


def box_frames(video):
    """框內灰階影格（每隔一個像素取樣，省記憶體），形狀 (格數, 高, 寬)。"""
    b = BOX
    n = b['w'] * b['h']
    p = subprocess.Popen([FFMPEG, '-v', 'error', '-i', str(video), '-vf',
                          f"crop={b['w']}:{b['h']}:{b['x']}:{b['y']},format=gray", '-f', 'rawvideo', '-'],
                         stdout=subprocess.PIPE)
    frames = []
    try:
        while True:
            buf = p.stdout.read(n)
            if len(buf) < n:
                break
            frames.append(np.frombuffer(buf, np.uint8).reshape(b['h'], b['w'])[::2, ::2].astype(np.float32))
    finally:
        p.stdout.close()
        p.wait()
    return np.stack(frames) if frames else np.zeros((0, 1, 1), np.float32)


def subtitle_frame(F, times, A):
    """這句字幕第一次出現的格。
    字幕框是不透明的，文字是深色；用「深色像素遮罩」比對：
      - 這句字幕的樣板 = 說話中（A+0.3～A+0.9 秒）遮罩的多數決
      - 某格「是這句」= 與樣板的像素不同比例 ≤ NEW_T
      - 第一次出現 = 窗口內「是這句」而前一格不是，而且之後三格仍是
    回傳 (時間或 'clipped' 或 None, 窗口內相符格數)。"""
    M = F < DARK_LEVEL
    lo, hi = A - PAD_BEFORE_S, A + PAD_AFTER_S
    speak = np.flatnonzero((times >= A + 0.3) & (times <= A + 0.9))
    if speak.size == 0:
        return None, 0
    tgt = np.mean(M[speak], axis=0) >= 0.5
    N = M.shape[0]
    dist = np.array([float(np.mean(M[f] != tgt)) for f in range(N)])
    new = dist <= NEW_T
    win = np.flatnonzero((times >= lo) & (times <= hi))
    for f in win:
        f = int(f)
        if not new[f] or (f > 0 and new[f - 1]):
            continue
        if all(new[g] for g in range(f + 1, min(f + 4, N))) and f + 3 < N:
            if f == 0:
                return 'clipped', int(new[win].sum())   # 字幕在影片第一格就在畫面上：出現時間被裁掉
            return float(times[f]), int(new[win].sum())   # 字幕第一次出現的那一格（實測用中點會讓誤差往負向偏）
    return None, int(new[win].sum())


def onset_index(x):
    """語音檔第一個明顯有聲的取樣（峰值的 5%）。"""
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak == 0:
        return 0
    idx = np.flatnonzero(np.abs(x) >= 0.05 * peak)
    return int(idx[0]) if idx.size else 0


def locate_audio(audio, seg, guess_idx):
    """在 audio 的 guess_idx ± SEARCH_S 範圍內，找 seg 的正規化互相關最大位置（取樣索引）。"""
    lo = max(0, guess_idx - int(SEARCH_S * SR))
    hi = min(audio.size, guess_idx + int(SEARCH_S * SR) + seg.size)
    win = audio[lo:hi]
    if win.size < seg.size:
        return None, 0.0
    s = seg - seg.mean()
    corr = np.correlate(win - win.mean(), s, mode='valid')
    # 視窗的能量（用來正規化）
    c2 = np.concatenate([[0.0], np.cumsum(win.astype(np.float64) ** 2)])
    m = seg.size
    local = np.sqrt(np.maximum(c2[m:] - c2[:-m], 1e-12)) * np.sqrt(float(np.sum(s * s)))
    ncc = corr / local
    k = int(np.argmax(ncc))
    return lo + k, float(ncc[k])


def measure(video, rows):
    audio = decode_audio(video)
    times = frame_times(video)
    F = box_frames(video)
    n = min(F.shape[0], times.size)
    F, times = F[:n], times[:n]
    out = []
    for r in rows:
        ref = decode_audio(VOICE_DIR / r['name'])
        on = onset_index(ref)
        seg = ref[on: on + SR // 2]           # 開頭 0.5 秒，足以定位
        guess = int(round(r['start_s'] * SR))
        idx, ncc = locate_audio(audio, seg, guess)
        if idx is None:
            out.append({'name': r['name'], 'status': 'no_audio_match'}); continue
        A = (idx - on) / SR                    # 語音檔第 0 個取樣在影片裡的時間
        S, nmatch = subtitle_frame(F, times, A)
        if S is None or S == 'clipped':
            out.append({'name': r['name'], 'A': round(A, 3), 'ncc': round(ncc, 3),
                        'status': 'no_subtitle_frame' if S is None else 'clipped_at_video_start'})
            continue
        out.append({'name': r['name'], 'start_s': r['start_s'], 'A': round(A, 3), 'S': round(S, 3),
                    'err': round(S - A, 3), 'ncc': round(ncc, 3), 'match_frames_in_window': nmatch,
                    'status': 'ok'})
    return out


def summarize(items):
    ok = [x for x in items if x.get('status') == 'ok']
    if not ok:
        return {'n': 0}
    e = np.array([x['err'] for x in ok])
    third = len(ok) // 3
    groups = {'前段': ok[:third], '中段': ok[third:2 * third], '後段': ok[2 * third:]}
    per = {k: (round(float(np.mean([x['err'] for x in v])), 3) if v else None) for k, v in groups.items()}
    return {
        'n': len(ok), 'unmatched': len(items) - len(ok),
        'mean_err_s': round(float(e.mean()), 3), 'mean_abs_err_s': round(float(np.abs(e).mean()), 3),
        'max_abs_err_s': round(float(np.abs(e).max()), 3), 'min_ncc': round(min(x['ncc'] for x in ok), 3),
        'within_0_12s': int(np.sum(np.abs(e) <= PASS_S)),
        'mean_by_third': per,
        'pass': bool(np.all(np.abs(e) <= PASS_S) and len(ok) >= 8),
    }


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('video')
    ap.add_argument('timeline')
    ap.add_argument('--out', default=None)
    a = ap.parse_args(argv)
    data = json.loads(Path(a.timeline).read_text(encoding='utf-8'))
    rows = [r for r in data.get('rows', []) if not r.get('cut')]
    rows.sort(key=lambda r: r['start_s'])
    items = measure(a.video, rows)
    summary = summarize(items)
    result = {'video': Path(a.video).name, 'summary': summary, 'items': items}
    if a.out:
        Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary.get('pass') else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
