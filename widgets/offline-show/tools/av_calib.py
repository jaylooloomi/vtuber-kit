"""錄影的影音校正（只給彩排錄影用，不影響播出頁）。

做法：每場在開演前（會被剪掉的那段）與結尾（也會被剪掉）各放 N 次「同一時刻的白色閃光＋短音」。
閃光與短音都在錄影檔裡量：畫面第一格變亮的時間，減去聲音短音起點的時間，就是這次的影音偏差（畫面比聲音晚多少）。
只用閃光與短音量，不用字幕或語音的誤差去推。

判定：
- 每次都要量到（閃光與短音各剛好一個），少量到就不合格。
- 所有量測值（開頭與結尾）的最大減最小不超過 SPREAD_MAX_S，否則不合格。
- 開頭中位數與結尾中位數相差超過 DRIFT_MAX_S（整場漂移），不合格。
- 合格時，校正值 = 開頭中位數；成品 mp4 把畫面提早這麼多（audio 不動）。不合格就不產出校正後的 mp4，不套用預設值。

純函式（方便合成測試）；measure_webm 負責從錄影檔解碼。
"""
import json
import subprocess

import numpy as np

FFMPEG = 'ffmpeg'
FFPROBE = 'ffprobe'
W, H = 160, 90
SR = 16000
N_EXPECT = 5          # 每段（開頭、結尾）各幾次
FLASH_THR = 150.0     # 整格平均亮度超過這個值才算閃光（平常畫面較暗）
BEEP_REL = 0.3        # 短音起點：包絡線超過它最大值的這個比例
BEEP_MIN_GAP_S = 0.3  # 兩次短音的最小間隔（同一次不會重複計）
TOL_S = 0.2           # 每次標記的搜尋範圍（秒，以預期時間為中心；標記間隔 1.3 秒）
SPREAD_MAX_S = 0.04
DRIFT_MAX_S = 0.04


def flash_onsets(luma, times):
    """每格平均亮度 luma、對應時間 times。閃光的起點取「最後一格暗、第一格亮」的中點，
    這樣量化誤差（最多一格）是對稱的，不會偏向亮的那一格的時間。"""
    on = []
    prev_v, prev_t = None, None
    for v, t in zip(luma, times):
        v = float(v)
        if prev_v is not None and prev_v <= FLASH_THR < v:
            on.append((prev_t + float(t)) / 2.0)
        prev_v, prev_t = v, float(t)
    return on


def beep_onsets(env, env_t, rel=BEEP_REL, min_gap=BEEP_MIN_GAP_S):
    """短音包絡線 env（與 env_t 對齊）。回傳每次短音的起點（由小到大的第一個超過門檻的取樣）。"""
    if env.size == 0 or float(env.max()) <= 0:
        return []
    above = env >= rel * float(env.max())
    rising = np.flatnonzero(above[1:] & ~above[:-1]) + 1
    if above[0]:
        rising = np.concatenate([[0], rising])
    on = []
    for i in rising:
        t = float(env_t[i])
        if not on or t - on[-1] > min_gap:
            on.append(t)
    return on


def envelope(x, sr=SR, smooth_s=0.005):
    """音訊取絕對值，再用 5 毫秒的移動平均平滑。"""
    k = max(1, int(smooth_s * sr))
    return np.convolve(np.abs(x), np.ones(k) / k, mode='same')


PAIRS_PER_MARKER = 3   # 每次標記是連續幾組閃光＋短音（取中位數，降低畫面格的抖動）
PAIR_GAP_S = 0.4       # 同一次標記裡，兩組之間的間隔（秒）；閃光 0.2 秒，組與組之間要有暗的格（掉格時仍量得到）
MARKER_GAP_S = 1.3     # 兩次標記之間的間隔（秒）；量測視窗 [第一組−0.1, 最後一組+0.25) 不會跨到下一次


def beep_in_window(env, env_t, lo, hi):
    """視窗 [lo, hi) 裡的短音起點：用這個視窗自己的最大值當門檻（全檔的最大值可能被別的聲音拉高）。"""
    m = (env_t >= lo) & (env_t < hi)
    if not m.any():
        return []
    seg, t = env[m], env_t[m]
    mx = float(seg.max())
    if mx <= 0:
        return []
    above = seg >= BEEP_REL * mx
    rising = np.flatnonzero(above[1:] & ~above[:-1]) + 1
    if above[0]:
        rising = np.concatenate([[0], rising])
    return [float(t[i]) for i in rising]


BEEP_NEAR_S = 0.15     # 每一次閃光配對的短音：取它附近 ±0.15 秒內、離得最近的一個（環境聲音不影響）


def marker_value(e_first, flash_on, env, env_t, n=PAIRS_PER_MARKER):
    """一次標記（連續 n 組）的量測值：視窗內的閃光必須正好 n 個；每個閃光取附近最近的短音（視窗自己的門檻），
    依順序配對，取 閃光−短音 的中位數。閃光數不對、或某個閃光附近沒有短音，就是 None（量不到）。"""
    lo, hi = e_first - 0.1, e_first + (n - 1) * PAIR_GAP_S + 0.25
    f = [t for t in flash_on if lo <= t < hi]
    if len(f) != n:
        return None
    offs = []
    for fi in f:
        cands = beep_in_window(env, env_t, fi - BEEP_NEAR_S, fi + BEEP_NEAR_S)
        if not cands:
            return None
        bi = min(cands, key=lambda b: abs(b - fi))
        offs.append(fi - bi)
    return float(np.median(offs))


def marker_offsets(expected_first_s, flash_on, env, env_t, n=PAIRS_PER_MARKER):
    """每次標記（以它第一組的預期時間為準）的量測值列表；量不到的是 None。"""
    return [marker_value(e, flash_on, env, env_t, n) for e in expected_first_s]


def judge(pre, end, n=N_EXPECT):
    """pre、end：各段的量測值（秒，None 代表沒量到）。回傳判定結果（含每次的值，供報告）。"""
    reasons = []
    if len(pre) != n or len(end) != n:
        reasons.append('marker_count')
    vals = [v for v in list(pre) + list(end) if v is not None]
    if len(vals) != len(pre) + len(end):
        reasons.append('marker_missing')
    res = {'pre_s': [None if v is None else round(v, 4) for v in pre],
           'end_s': [None if v is None else round(v, 4) for v in end],
           'pre_median_s': None, 'end_median_s': None, 'spread_s': None, 'drift_s': None,
           'applied_shift_s': None, 'ok': False, 'reasons': reasons}
    if reasons:
        return res
    spread = max(vals) - min(vals)
    res['spread_s'] = round(spread, 4)
    pm, em = float(np.median(pre)), float(np.median(end))
    res['pre_median_s'] = round(pm, 4)
    res['end_median_s'] = round(em, 4)
    res['drift_s'] = round(em - pm, 4)
    if spread > SPREAD_MAX_S:
        reasons.append('spread')
    if abs(em - pm) > DRIFT_MAX_S:
        reasons.append('drift')
    if not reasons:
        res['ok'] = True
        res['applied_shift_s'] = round(pm, 4)
    return res


def _probe_audio_start(path):
    p = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=start_time',
                        '-of', 'default=nw=1:nk=1', str(path)], capture_output=True, text=True, timeout=60)
    try:
        return float(p.stdout.strip())
    except ValueError:
        return 0.0


def decode_luma(webm):
    p = subprocess.run([FFMPEG, '-v', 'error', '-i', str(webm), '-vf', f'scale={W}:{H},format=gray',
                        '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'], capture_output=True, check=True, timeout=1800)
    F = np.frombuffer(p.stdout, np.uint8).reshape(-1, H, W).astype(np.float32)
    return F.mean(axis=(1, 2))


def decode_audio_env(webm):
    p = subprocess.run([FFMPEG, '-v', 'error', '-i', str(webm), '-vn', '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'],
                       capture_output=True, check=True, timeout=1800)
    x = np.frombuffer(p.stdout, np.float32).astype(np.float64)
    t0 = _probe_audio_start(webm)
    return envelope(x), t0 + np.arange(x.size) / SR


def measure_webm(webm, pre_expected_s, end_expected_s, frame_times_s, n=PAIRS_PER_MARKER):
    """從錄影檔量：pre_expected_s、end_expected_s 是錄影時間軸上每次標記第一組的預期時間（秒）。回傳 judge 的結果。
    frame_times_s：每一格的時間（與 decode_luma 的格子一一對應）。"""
    luma = decode_luma(webm)
    n_f = min(luma.size, len(frame_times_s))
    fl = flash_onsets(luma[:n_f], np.asarray(frame_times_s[:n_f], float))
    env, env_t = decode_audio_env(webm)
    pre = marker_offsets(pre_expected_s, fl, env, env_t, n)
    end = marker_offsets(end_expected_s, fl, env, env_t, n)
    res = judge(pre, end)
    res['flash_count'] = len(fl)
    res['pairs_per_marker'] = n
    return res


def dumps(res):
    return json.dumps(res, ensure_ascii=False, indent=1)
