"""彩排影片的聲音驗證：ffprobe 音訊串流、volumedetect、silencedetect（整段節目）、音字同步、重疊與被切掉的句子。

用法：python tools/check_audio.py rehearsal-local/runs/a
輸出：<run>/audio-check.json（數字），並印到螢幕。
"""
import json
import os
import re
import statistics
import subprocess
import sys
from pathlib import Path

FFMPEG = os.environ.get('FFMPEG', 'ffmpeg')
FFPROBE = os.environ.get('FFPROBE', 'ffprobe')
SYNC_LIMIT_S = 0.3


def run_out(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return r.stdout + r.stderr


def main(run_dir):
    run = Path(run_dir)
    mp4 = run / f'{run.name}.mp4'
    res = {'mp4': mp4.name}
    probe = json.loads(run_out([FFPROBE, '-v', 'error', '-print_format', 'json', '-show_streams', '-show_format', str(mp4)]))
    streams = probe.get('streams', [])
    audio = [s for s in streams if s.get('codec_type') == 'audio']
    res['streams'] = [s.get('codec_type') for s in streams]
    res['audio'] = [{'codec': s.get('codec_name'), 'sample_rate': s.get('sample_rate'), 'channels': s.get('channels')} for s in audio]
    res['duration_s'] = round(float(probe['format']['duration']), 2)
    if not audio:
        res['error'] = '沒有音訊串流'
    else:
        vol = run_out([FFMPEG, '-hide_banner', '-nostats', '-i', str(mp4), '-vn', '-af', 'volumedetect', '-f', 'null', '-'])
        res['mean_volume_db'] = float(re.search(r'mean_volume: (-?[\d.]+) dB', vol).group(1))
        res['max_volume_db'] = float(re.search(r'max_volume: (-?[\d.]+) dB', vol).group(1))
        sil = run_out([FFMPEG, '-hide_banner', '-nostats', '-i', str(mp4), '-vn', '-af', 'silencedetect=noise=-50dB:d=0.5',
                       '-f', 'null', '-'])
        starts = [float(x) for x in re.findall(r'silence_start: (-?[\d.]+)', sil)]
        durs = [float(d) for _, d in re.findall(r'silence_end: (-?[\d.]+) \| silence_duration: ([\d.]+)', sil)]
        res['silence_segments_ge_0_5s'] = len(durs)
        res['silence_total_s'] = round(sum(durs), 2)
        res['silence_buckets'] = {'0.5-1s': sum(1 for d in durs if d < 1), '1-3s': sum(1 for d in durs if 1 <= d < 3),
                                  '3-10s': sum(1 for d in durs if 3 <= d < 10), '>=10s': sum(1 for d in durs if d >= 10)}
        res['silence_leading_s'] = starts[0] if starts and starts[0] < 0.01 else None   # 開頭就靜音的長度（有的話才有值）
    tl_path = run / 'voice-timeline.json'
    if tl_path.exists():
        tl = json.loads(tl_path.read_text(encoding='utf-8'))
        rows = tl['rows']
        res['voice_lines_played'] = len(rows)
        res['voice_lines_failed'] = tl['failed']
        res['voice_cut_by_engine'] = sum(1 for r in rows if r['cut'])
        ov = 0
        for prev, cur in zip(rows, rows[1:]):
            if cur['start_s'] < prev['start_s'] + prev['played_s'] - 0.001:
                ov += 1
        res['voice_overlaps'] = ov
        gaps = [r['gap_s'] for r in rows if r['gap_s'] is not None]
        res['sync_checked'] = len(gaps)
        res['sync_within_0_3s'] = sum(1 for g in gaps if abs(g) <= SYNC_LIMIT_S)
        if gaps:
            res['sync_gap_s'] = {'min': min(gaps), 'median': round(statistics.median(gaps), 3), 'max': max(gaps),
                                 'mean_abs': round(sum(abs(g) for g in gaps) / len(gaps), 3)}
        res['sync_sample'] = [{'name': r['name'], 'sub_s': r['sub_s'], 'start_s': r['start_s'], 'gap_s': r['gap_s']}
                              for r in rows[:8]]
    (run / 'audio-check.json').write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 1 if res.get('error') else 0   # 沒有音訊串流等錯誤 = 不合格，退出碼非 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
