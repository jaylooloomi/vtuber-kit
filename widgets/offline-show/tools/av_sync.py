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
import math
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
NEW_CAP = 0.05          # 「是這句」的絕對上限：與這句樣板的像素不同比例 ≤5%（實測新字幕約 1.2～1.9%，空框或別句約 10～65%）。
                        # 另外要求比「窗口前的狀態」更像這句（相對比較），所以舊字幕還在畫面上時不會被認成新字幕
PAD_BEFORE_S = 1.2
PAD_AFTER_S = 0.6
SEARCH_S = 1.5
PASS_S = 0.12
# 聲音定位的可信門檻（正規化互相關）。依據：已知正確定位的句子（a3、a4、b3、b4、b5、c-dry3、c-dry4、c2-synced、smoke1，
# 以及 a5、c-dry5-fix 的診斷版）共 300 多句，最低 0.963、中位數 1.000；瀏覽器擷取的短測試（short1c/e/f、best1–3、set1–3）
# 中位數約 0.82、最低 0.33，正是定位不可信的情況。0.9 低於已知正確的最低值，又遠高於不可信的範圍。
NCC_MIN = 0.9
# 能量下限：低於這個均方根的片段視為靜音，不做定位（避免正規化除以接近 0）
ENERGY_MIN = 1e-4
# 多段一致定位（取代只看開頭 0.5 秒的做法，因為開頭常疊到遊戲音效）：語音切成 0.25 秒一段，每 0.5 秒取一段，
# 各段各自定位。可信的條件：有聲段中至少 MIN_PASS 段達 NCC_MIN；達標段數 ≥ 有聲段數的 PASS_FRACTION；
# 達標段推得的起點彼此相差不超過 SPREAD_MAX_S。位置取達標段起點的中位數。
SEG_S = 0.25
STEP_S = 0.5
VOICED_RMS = 0.01       # 段的均方根低於這個值視為沒有聲音（不計入有聲段）
MIN_PASS = 3
PASS_FRACTION = 0.6
SPREAD_MAX_S = 0.020
# ffmpeg 讀完字幕框後等待結束的上限（秒）；超過就視為卡住，報錯而不是無限等待
WAIT_S = 120


def decode_audio(path):
    p = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-vn', '-ac', '1', '-ar', str(SR),
                        '-f', 's16le', '-'], capture_output=True, timeout=900)
    if p.returncode != 0:
        raise RuntimeError(f'解碼失敗：{Path(path).name}')
    return np.frombuffer(p.stdout, np.int16).astype(np.float32) / 32768.0


def frame_times(video):
    p = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'frame=pts_time',
                        '-of', 'default=nw=1:nk=1', str(video)], capture_output=True, text=True, timeout=900)
    if p.returncode != 0:
        raise RuntimeError(f'ffprobe 失敗（返回碼 {p.returncode}）：{Path(video).name}')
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
        try:
            rc = p.wait(timeout=WAIT_S)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            raise RuntimeError(f'ffmpeg 擷取字幕框逾時（超過 {WAIT_S} 秒）：{Path(video).name}')
    if rc != 0:
        raise RuntimeError(f'ffmpeg 擷取字幕框失敗（返回碼 {rc}）：{Path(video).name}')
    return np.stack(frames) if frames else np.zeros((0, 1, 1), np.float32)


def subtitle_frame(F, times, H):
    """這句字幕第一次完整出現的格。H = 人聲真正開始的時間（語音檔內峰值 5% 的取樣 + 語音起點）。
    字幕框是不透明的，文字是深色；用「深色像素遮罩」比對：
      - 樣板 = 說話中（H+0.3～H+0.9 秒）遮罩的多數決，代表這句
      - 窗口前的狀態 = 窗口開始前 0.3～1.0 秒遮罩的多數決，代表上一個畫面（舊字幕或空框）
      - 某格「是這句」= 與樣板的不同比例 ≤ NEW_CAP，而且比與窗口前狀態的不同比例更近（相對比較）
      - 第一次出現 = 窗口內「是這句」而前一格不是，而且之後三格仍是
    回傳 (時間或 'clipped' 或 None, 窗口內相符格數)。"""
    M = F < DARK_LEVEL
    lo, hi = H - PAD_BEFORE_S, H + PAD_AFTER_S
    speak = np.flatnonzero((times >= H + 0.3) & (times <= H + 0.9))
    if speak.size == 0:
        return None, 0
    tgt = np.mean(M[speak], axis=0) >= 0.5
    before = np.flatnonzero((times >= lo - 1.0) & (times <= lo - 0.3))
    old = np.mean(M[before], axis=0) >= 0.5 if before.size else None
    N = M.shape[0]
    d_new = np.array([float(np.mean(M[f] != tgt)) for f in range(N)])
    d_old = (np.array([float(np.mean(M[f] != old)) for f in range(N)]) if old is not None
             else np.full(N, np.inf))
    new = (d_new <= NEW_CAP) & (d_new < d_old)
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
    if seg.size == 0:
        return None, 0.0                       # 空的語音片段無從定位（避免 0/0 得到 NaN）
    lo = max(0, guess_idx - int(SEARCH_S * SR))
    hi = min(audio.size, guess_idx + int(SEARCH_S * SR) + seg.size)
    win = audio[lo:hi]
    if win.size < seg.size:
        return None, 0.0
    s = seg - seg.mean()
    seg_energy = float(np.sum(s * s))
    if np.sqrt(seg_energy / s.size) < ENERGY_MIN:
        return None, 0.0                       # 語音樣本本身是靜音：無從定位
    corr = np.correlate(win - win.mean(), s, mode='valid')
    # 視窗的能量（用來正規化）；低於下限的視窗視為靜音，相關值記為 0
    c2 = np.concatenate([[0.0], np.cumsum(win.astype(np.float64) ** 2)])
    m = seg.size
    win_energy = np.maximum(c2[m:] - c2[:-m], 0.0)
    quiet = np.sqrt(win_energy / m) < ENERGY_MIN
    local = np.sqrt(np.maximum(win_energy, 1e-12)) * np.sqrt(seg_energy)
    ncc = np.where(quiet, 0.0, corr / local)
    k = int(np.argmax(ncc))
    return lo + k, float(ncc[k])


def locate_voice(audio, ref, guess_idx):
    """多段一致定位。回傳 (語音檔第 0 個取樣在影片裡的取樣索引 或 None, 資訊 dict)。
    資訊：voiced（有聲段數）、passed（達標段數）、spread_s（達標段起點的最大差）、ncc（達標段 NCC 中位數）、reason（不可信的原因）。"""
    L = int(SEG_S * SR)
    step = int(STEP_S * SR)
    segs = [off for off in range(0, max(0, ref.size - L) + 1, step)
            if ref[off:off + L].size == L and float(np.sqrt(np.mean(ref[off:off + L].astype(np.float64) ** 2))) >= VOICED_RMS]
    info = {'voiced': len(segs), 'passed': 0, 'spread_s': None, 'ncc': None, 'reason': None}
    if not segs:
        info['reason'] = 'no_voiced_segments'
        return None, info
    starts, nccs = [], []
    for off in segs:
        idx, ncc = locate_audio(audio, ref[off:off + L], guess_idx + off)
        if idx is None or ncc < NCC_MIN:
            continue
        starts.append(idx - off)            # 這一段推得的語音起點
        nccs.append(ncc)
    info['passed'] = len(starts)
    if len(starts) < MIN_PASS:
        info['reason'] = 'too_few_passed_segments'
        return None, info
    if len(starts) < math.ceil(PASS_FRACTION * len(segs)):
        info['reason'] = 'too_many_segments_missing'
        return None, info
    spread = (max(starts) - min(starts)) / SR
    info['spread_s'] = round(spread, 4)
    if spread > SPREAD_MAX_S:
        info['reason'] = 'segment_positions_disagree'
        return None, info
    info['ncc'] = round(float(np.median(nccs)), 4)
    return int(np.median(starts)), info


ONSET_MAX_DIFF_S = 0.020   # 兩種方法都成立時，位置相差不超過這個值才可信（與多段法的 SPREAD_MAX_S 同一標準）


def locate_onset(audio, ref, guess_idx):
    """開頭法：語音檔開頭 0.5 秒（第一個有聲取樣起算）的 NCC 定位。回傳 (語音起點取樣或 None, ncc)。"""
    on = onset_index(ref)
    seg = ref[on: on + SR // 2]
    idx, ncc = locate_audio(audio, seg, guess_idx)
    if idx is None or ncc < NCC_MIN:
        return None, ncc
    return idx - on, ncc


VOICE_LEVEL_MIN = 0.5    # 缺段：有聲段在錄影中的均方根低於「依該句音量推算」的一半（遊戲聲只會增加能量，所以只看能量）


def voice_integrity(audio, ref, start):
    """語音完整性（開始位置已選定之後才檢查）。回傳 (通過 bool, 原因 或 None, 詳細 dict)。
    錯位（voice_conflict）：任何有聲段的 NCC ≥ NCC_MIN，但它推得的起點與 start 相差超過 SPREAD_MAX_S。
    缺段（voice_missing）：任何有聲段在錄影中的均方根 < VOICE_LEVEL_MIN × 依該句音量推算的均方根。
      該句音量 g = 用 start 對齊後的最小平方增益（只用這一句自己的對齊段）。
    NCC 低只代表被其他聲音蓋到，不判缺段。"""
    L = int(SEG_S * SR)
    step = int(STEP_S * SR)
    n = ref.size
    if n < L or start is None or start < 0 or start + n > audio.size:
        return True, None, {'skipped': 'window_outside_capture'}
    win = audio[start:start + n].astype(np.float64)
    r = ref.astype(np.float64)
    denom = float(np.dot(r, r))
    g = float(np.dot(win, r) / denom) if denom > 0 else 0.0
    detail = {'gain': round(g, 4), 'checked': 0, 'conflicts': 0, 'missing': 0}
    for off in range(0, n - L + 1, step):
        seg = ref[off:off + L]
        ref_rms = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2)))
        if ref_rms < VOICED_RMS:
            continue
        detail['checked'] += 1
        idx, ncc = locate_audio(audio, seg, start + off)
        if idx is not None and ncc >= NCC_MIN and abs((idx - off) - start) / SR > SPREAD_MAX_S:
            detail['conflicts'] += 1
        cap_rms = float(np.sqrt(np.mean(audio[start + off:start + off + L].astype(np.float64) ** 2)))
        if cap_rms < VOICE_LEVEL_MIN * abs(g) * ref_rms:
            detail['missing'] += 1
    if detail['conflicts']:
        return False, 'voice_conflict', detail
    if detail['missing']:
        return False, 'voice_missing', detail
    return True, None, detail


def locate_sentence(audio, ref, guess_idx):
    """可信規則（以人聲起點定位）：
      1. onset_ok：語音檔開頭 0.5 秒 NCC ≥ NCC_MIN（原規則，QA 已審過）。
      2. multiseg_ok：開頭法未過，但整句分段（SEG_S 段、STEP_S 步長，搜尋 ±SEARCH_S）多數段（≥ PASS_FRACTION）
         位置一致（差 ≤ SPREAD_MAX_S），而且語音完整性檢查沒有錯位、沒有缺段。
         適用於開頭被別的聲音蓋住（開頭段 NCC 低、其餘段 NCC 高且位置一致）的句子。
      3. unlocated：以上都不成立，不可信。
    回傳 (語音起點取樣 或 None, 情況名稱, 資訊 dict)。資訊 voice_check 列出兩種方法的數字與完整性結果。"""
    on_pos, on_ncc = locate_onset(audio, ref, guess_idx)
    info = {'onset_ncc': round(float(on_ncc), 4)}
    v_pos, vinfo = locate_voice(audio, ref, guess_idx)
    check = {'multi_seg_passed': v_pos is not None, 'reason': vinfo.get('reason'), 'voiced': vinfo.get('voiced'),
             'passed': vinfo.get('passed')}
    if on_pos is not None:
        ok, _, det = voice_integrity(audio, ref, on_pos)
        check['integrity'] = det
        check['integrity_ok'] = ok
        if v_pos is not None:
            check['methods_diff_s'] = round(abs(on_pos - v_pos) / SR, 4)
        info['voice_check'] = check
        return on_pos, 'onset_ok', info
    if v_pos is not None:
        ok, why, det = voice_integrity(audio, ref, v_pos)
        check['integrity'] = det
        check['integrity_ok'] = ok
        check['integrity_reason'] = why
        info['voice_check'] = check
        if ok:
            return v_pos, 'multiseg_ok', info
    else:
        info['voice_check'] = check
    return None, 'unlocated', info


CASES = ('onset_ok', 'multiseg_ok', 'unlocated')


def measure(video, rows, voice_dir=None):
    voice_dir = Path(voice_dir) if voice_dir else VOICE_DIR
    audio = decode_audio(video)
    times = frame_times(video)
    F = box_frames(video)
    n = min(F.shape[0], times.size)
    F, times = F[:n], times[:n]
    out = []
    for r in rows:
        ref = decode_audio(voice_dir / r['name'])
        guess = int(round(r['start_s'] * SR))
        pos, case, info = locate_sentence(audio, ref, guess)
        if pos is None:
            out.append({'name': r['name'], 'status': 'low_audio_confidence', 'case': case, 'info': info})
            continue
        A = pos / SR                           # 語音檔第 0 個取樣在影片裡的時間
        on = onset_index(ref) / SR             # 語音檔內人聲真正開始的時間（峰值 5%）
        H = A + on                             # 人聲在影片裡真正開始的時間：字幕以此為準
        S, nmatch = subtitle_frame(F, times, H)
        if S is None or S == 'clipped':
            out.append({'name': r['name'], 'A': round(A, 3), 'H': round(H, 3), 'case': case,
                        'voice_check': info.get('voice_check'),
                        'status': 'no_subtitle_frame' if S is None else 'clipped_at_video_start'})
            continue
        out.append({'name': r['name'], 'start_s': r['start_s'], 'A': round(A, 3), 'onset_in_file_s': round(on, 4),
                    'H': round(H, 3), 'S': round(S, 3),
                    'err': round(S - H, 3),          # 判定用：字幕第一次完整出現 − 人聲真正開始
                    'err_file0': round(S - A, 3),    # 只列出供參考（以檔案開頭計算，不能拿來判定）
                    'case': case, 'match_frames_in_window': nmatch,
                    'voice_check': info.get('voice_check'), 'status': 'ok'})
    return out


def summarize(items, excluded_cut=0):
    """通過條件（以人聲真正開始為準）：應量的句子（items，含未配對）全部可信配對、全部在 PASS_S 秒內，而且至少 8 句。
    任何未配對都列出原因（unmatched_reasons）並判未過；被切掉的句子不在應量之列，只列數量。
    case_counts 列出各判定情況的句數（含未配對）。"""
    ok = [x for x in items if x.get('status') == 'ok']
    bad = [x for x in items if x.get('status') != 'ok']
    reasons = {}
    for x in bad:
        reasons[x.get('status', '?')] = reasons.get(x.get('status', '?'), 0) + 1
    case_counts = {c: sum(1 for x in items if x.get('case') == c) for c in CASES}
    qa_flags = [x['name'] for x in ok if (x.get('voice_check') or {}).get('multi_seg_passed') is False
                or not (x.get('voice_check') or {}).get('integrity_ok', True)]
    base = {'expected': len(items), 'excluded_cut': excluded_cut, 'matched_ok': len(ok), 'unmatched': len(bad),
            'unmatched_reasons': reasons, 'case_counts': case_counts, 'qa_flags_multiseg': qa_flags, 'ncc_min': NCC_MIN, 'pass_limit_s': PASS_S}
    if not ok:
        base.update({'n': 0, 'pass': False})
        return base
    e = np.array([x['err'] for x in ok])
    third = len(ok) // 3
    groups = {'前段': ok[:third], '中段': ok[third:2 * third], '後段': ok[2 * third:]}
    per = {k: (round(float(np.mean([x['err'] for x in v])), 3) if v else None) for k, v in groups.items()}
    over = [x['name'] for x in ok if abs(x['err']) > PASS_S]
    base.update({
        'n': len(ok),
        'mean_err_s': round(float(e.mean()), 3), 'mean_abs_err_s': round(float(np.abs(e).mean()), 3),
        'max_abs_err_s': round(float(np.abs(e).max()), 3),
        'within_0_12s': int(np.sum(np.abs(e) <= PASS_S)), 'over_0_12s': len(over),
        'mean_by_third': per,
        'pass': bool(not bad and len(ok) >= 8 and not over),
    })
    return base


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('video')
    ap.add_argument('timeline')
    ap.add_argument('--out', default=None)
    ap.add_argument('--voice-dir', default=None,
                    help='這場實際播放的語音檔資料夾：舊影片用 rehearsal-local/voice，裁切後的新影片用 rehearsal-local/voice-ready')
    a = ap.parse_args(argv)
    data = json.loads(Path(a.timeline).read_text(encoding='utf-8'))
    rows = [r for r in data.get('rows', []) if not r.get('cut')]
    excluded_cut = len(data.get('rows', [])) - len(rows)
    rows.sort(key=lambda r: r['start_s'])
    items = measure(a.video, rows, a.voice_dir)
    # 語音紀錄裡沒有正常播完的句子（沒有 end、error、blocked）也算應量而未量到
    items += [{'name': f.get('name'), 'status': 'voice_failed', 'phase': f.get('phase')} for f in data.get('failed', [])]
    summary = summarize(items, excluded_cut)
    result = {'video': Path(a.video).name, 'summary': summary, 'items': items}
    if a.out:
        Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary.get('pass') else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
