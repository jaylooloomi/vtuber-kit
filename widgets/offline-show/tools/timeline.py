"""錄影時間軸（純計算，不匯入瀏覽器套件，方便測試）。

做法：每一格畫面都帶著 CDP screencast 的擷取時間 metadata.timestamp（epoch 秒，與頁面 Date.now() 同一時鐘）。
影片的時間 = 該格的擷取時間 − 第一格的擷取時間，不再用兩點線性對應，也不假設時鐘同速。
同步標記（洋紅方塊）只用來驗證：標記在影片裡第一格的擷取時間，應該與頁面送出標記的時間一致。
驗證不過就丟 TimelineError，不產出看似正常的影片。
"""

FPS = 25
MARK_MIN_RUN_S = 0.15        # 洋紅方塊至少連續這麼久才算一個標記（實際約 0.4 秒）
MARK_SPREAD_TOL_S = 0.10     # 各標記的殘差（影片擷取時間 − 頁面時間）最大與最小之差，超過就報失敗
MARK_MEDIAN_RANGE_S = (-0.05, 0.50)   # 殘差中位數應該是正的小數（擷取晚於送出），超出範圍就報失敗


class TimelineError(RuntimeError):
    pass


def dedupe_frames(frames):
    """frames: [(ts, payload)] 依時間排序。同一個時間戳只留最後一格。"""
    out = []
    for ts, payload in sorted(frames, key=lambda f: f[0]):
        if out and ts <= out[-1][0]:
            out[-1] = (out[-1][0], payload)
        else:
            out.append((ts, payload))
    return out


def concat_durations(ts_list):
    """每一格顯示的時間 = 下一格的擷取時間 − 這一格的擷取時間；最後一格用一個影格長度。"""
    if not ts_list:
        raise TimelineError('沒有任何畫面（screencast 沒有送出影格）')
    d = [b - a for a, b in zip(ts_list, ts_list[1:])]
    if any(x <= 0 for x in d):
        raise TimelineError('畫面時間戳沒有遞增')
    return d + [1.0 / FPS]


def to_video(client_ms, origin_s):
    """頁面時鐘（毫秒，Date.now()）→ 影片秒。origin_s 是第一格的擷取時間（epoch 秒）。"""
    return client_ms / 1000.0 - origin_s


def marker_runs(flags):
    """flags: [(ts, magenta_bool)]，依時間排序。回傳每一段連續洋紅方塊的第一格擷取時間。"""
    runs, start, last = [], None, None
    for ts, on in flags:
        if on and start is None:
            start = ts
        if not on and start is not None:
            if last - start >= MARK_MIN_RUN_S:
                runs.append(start)
            start = None
        last = ts
    if start is not None and last is not None and last - start >= MARK_MIN_RUN_S:
        runs.append(start)
    return runs


def check_markers(marks_client_ms, found_ts):
    """marks_client_ms：頁面送出每個標記的時間（毫秒）；found_ts：影片裡找到的標記第一格擷取時間（秒）。
    數量不符、殘差散開、殘差中位數不合理，都丟 TimelineError。回傳殘差摘要。"""
    if len(found_ts) != len(marks_client_ms):
        raise TimelineError(f'同步標記數量不符：頁面送出 {len(marks_client_ms)} 個，影片裡找到 {len(found_ts)} 個')
    if len(found_ts) < 2:
        raise TimelineError('同步標記至少要有開頭與結尾兩個')
    resid = sorted(f - m / 1000.0 for f, m in zip(found_ts, marks_client_ms))
    spread = resid[-1] - resid[0]
    med = resid[len(resid) // 2]
    if spread > MARK_SPREAD_TOL_S:
        raise TimelineError(f'時間對應不可信：標記殘差相差 {spread:.3f} 秒（上限 {MARK_SPREAD_TOL_S} 秒）')
    lo, hi = MARK_MEDIAN_RANGE_S
    if not lo <= med <= hi:
        raise TimelineError(f'時間對應不可信：標記殘差中位數 {med:.3f} 秒，超出 {lo}～{hi} 秒')
    return {'markers': len(found_ts), 'resid_median_s': round(med, 4), 'resid_spread_s': round(spread, 4),
            'resid_min_s': round(resid[0], 4), 'resid_max_s': round(resid[-1], 4)}


def frame_gaps(ts_list):
    """相鄰兩格的擷取間隔（秒）。靜止畫面沒有新影格是正常的，所以只回報，不當成失敗。"""
    gaps = [b - a for a, b in zip(ts_list, ts_list[1:])]
    return {'frames': len(ts_list), 'max_gap_s': round(max(gaps), 3) if gaps else 0.0}
