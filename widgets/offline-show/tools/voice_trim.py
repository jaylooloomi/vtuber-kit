"""去掉語音檔開頭的靜音：把 rehearsal-local/voice/ 的原檔裁到「人聲真正開始」前 PRE_S 秒，寫到另一個資料夾。

- 人聲起點的定義：該句第一個達到峰值 5% 的取樣（與 QA scripts/measure.py 相同；av_sync.py 的 onset_index 也是這個定義）。
- 原檔不動：輸出到 voice-ready/，原本的 voice/ 完整保留（舊影片要靠它重新量測）。
- 不切到第一個字：保留人聲起點前 PRE_S（70 毫秒）的前導，輕的字頭（起點前的氣音）完整留下；裁切後重新編成 mp3（同一碼率、同聲道數），所以秒數與 manifest 都要更新。
- 只用本機 ffmpeg，不連網，台詞與聲音不變（只是開頭被裁掉）。

用法：python tools/voice_trim.py <來源資料夾 voice> <輸出資料夾 voice-ready>
      （make_voice.py 產完檔後會自動呼叫 trim_dir，寫出 voice-ready/manifest.json）
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

FFMPEG = os.environ.get('FFMPEG', 'ffmpeg')
FFPROBE = os.environ.get('FFPROBE', 'ffprobe')
PRE_S = 0.07           # 保留的前導（秒）：人聲起點前 60 到 80 毫秒，輕的字頭不會被切掉
ONSET_RATIO = 0.05     # 人聲起點：第一個達到峰值 5% 的取樣（與 QA 定義相同）
DECODE_SR = 16000


def decode_mono(path, sr=DECODE_SR):
    p = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-'],
                       capture_output=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(f'解碼失敗：{Path(path).name}')
    return np.frombuffer(p.stdout, np.float32).astype(np.float64)


def onset_seconds(x, sr=DECODE_SR):
    """人聲起點（秒）。完全沒有聲音時回 None。"""
    pk = float(np.max(np.abs(x))) if x.size else 0.0
    if pk == 0:
        return None
    idx = np.flatnonzero(np.abs(x) >= ONSET_RATIO * pk)
    return float(idx[0]) / sr if idx.size else None


def _probe_bitrate_channels(path):
    p = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                        'stream=bit_rate,channels', '-of', 'json', str(path)],
                       capture_output=True, text=True, timeout=60)
    s = json.loads(p.stdout)['streams'][0]
    return int(s.get('bit_rate') or 0), int(s.get('channels') or 1)


def _probe_duration(path):
    p = subprocess.run([FFPROBE, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', str(path)],
                       capture_output=True, text=True, timeout=60)
    return float(p.stdout.strip())


def trim_file(src, dst, pre_s=PRE_S):
    """回傳 (裁前的人聲起點秒數, 裁後秒數, 裁後檔內的人聲起點秒數)。裁切點 = 人聲起點 − pre_s（不小於 0）。"""
    x = decode_mono(src)
    on = onset_seconds(x)
    if on is None:
        raise RuntimeError(f'沒有聲音，無法裁切：{Path(src).name}')
    start = max(0.0, on - pre_s)
    br, ch = _probe_bitrate_channels(src)
    args = [FFMPEG, '-v', 'error', '-y', '-i', str(src), '-ss', f'{start:.6f}', '-vn',
            '-ac', str(ch), '-c:a', 'libmp3lame']
    if br:
        args += ['-b:a', str(br)]
    args.append(str(dst))
    p = subprocess.run(args, capture_output=True, timeout=120)
    if p.returncode != 0 or not Path(dst).exists():
        raise RuntimeError(f'裁切失敗：{Path(src).name}')
    return on, _probe_duration(dst), on - start


def trim_dir(src_dir, dst_dir, manifest):
    """manifest：文字 → {file, sec}。只處理 manifest 裡的檔；輸出的 manifest 秒數改成裁切後的秒數。"""
    src_dir, dst_dir = Path(src_dir), Path(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    out, info = {}, {}
    for text, v in manifest.items():
        on, sec, design_in_file = trim_file(src_dir / v['file'], dst_dir / v['file'])
        # onset_s：人聲起點在「裁後檔」內的秒數，從裁後的檔量（不是設計值）：mp3 重新編碼後，
        # 輕的前導可能剛好跨過 5% 門檻，量到的值會跟設計值不同；播放端與錄影校正都用這個量測值
        measured = onset_seconds(decode_mono(dst_dir / v['file']))
        if measured is None:
            raise RuntimeError(f'裁後沒有聲音：{v["file"]}')
        out[text] = {'file': v['file'], 'sec': round(sec, 2), 'onset_s': round(measured, 4)}
        info[v['file']] = {'onset_raw_s': round(on, 4), 'onset_design_s': round(design_in_file, 4),
                           'onset_s': round(measured, 4), 'sec_raw': v.get('sec'), 'sec_trimmed': round(sec, 2)}
    (dst_dir / 'manifest.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    (dst_dir / 'trim-report.json').write_text(json.dumps({'pre_s': PRE_S, 'files': info}, ensure_ascii=False, indent=1),
                                              encoding='utf-8')
    return out


if __name__ == '__main__':
    src, dst = sys.argv[1], sys.argv[2]
    m = json.loads((Path(src) / 'manifest.json').read_text(encoding='utf-8'))
    trim_dir(src, dst, m)
    print(f'裁切完成：{len(m)} 句 → {dst}')
