"""把既有錄影的聲音依量到的偏移重新混成同步版（畫面不動，只換聲音）。

用於已經錄完、無法重錄的場次（例如真的導播接手紀錄）。語音仍是原紀錄的每句檔案與播放起點，只把起點加上偏移。
偏移由 tools/av_sync.py 從影片量得（字幕出現時間 − 聲音起點 的平均值）。

用法：
  python tools/remix_synced.py --run-dir rehearsal-local/runs/c2 --video c2.mp4 --offset -0.435 --end 205.5 \
      --out rehearsal-local/runs/c2-synced
輸出：<out>/c2-synced.mp4、<out>/voice-timeline.json（已套用偏移，可直接給 av_sync.py 驗證）、<out>/remix.json
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tools'))
import rehearse as R  # noqa: E402  （只借用 mix_voice；語音目錄與 ffmpeg 設定相同）

FFMPEG = os.environ.get('FFMPEG', 'ffmpeg')


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('--run-dir', required=True)
    ap.add_argument('--video', required=True, help='run-dir 裡的影片檔名')
    ap.add_argument('--offset', type=float, required=True, help='秒；負數代表聲音要往後移')
    ap.add_argument('--end', type=float, required=True, help='影片保留到這個秒數（節目結束後約 1 秒）')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    run, out = Path(a.run_dir), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    data = json.loads((run / 'voice-timeline.json').read_text(encoding='utf-8'))
    rows, clamped = [], 0
    for r in data['rows']:
        if r.get('cut'):
            continue   # 被切掉的句子：原本就沒有完整的聲音，不混
        s = r['start_s'] + a.offset
        if s < 0:
            s, clamped = 0.0, clamped + 1
        rows.append({**r, 'start_s': round(s, 3)})
    rows.sort(key=lambda r: r['start_s'])
    silent = out / f'{Path(a.video).stem}-silent.mp4'
    subprocess.run([FFMPEG, '-y', '-loglevel', 'error', '-i', str(run / a.video), '-t', f'{a.end:.3f}',
                    '-an', '-c:v', 'copy', str(silent)], check=True)
    mp4 = out / 'c2-synced.mp4'
    R.mix_voice(silent, mp4, rows, out)
    silent.unlink(missing_ok=True)
    (out / 'voice-timeline.json').write_text(json.dumps({'rows': rows, 'failed': data.get('failed', [])},
                                                        ensure_ascii=False, indent=1), encoding='utf-8')
    info = {'source_run': run.name, 'source_video': a.video, 'offset_s': a.offset, 'end_s': a.end,
            'lines_mixed': len(rows), 'clamped_to_zero': clamped,
            'note': '畫面不變；聲音依播放紀錄重新混入，起點加上量到的偏移。與原始 mp4 的聲音不同。'}
    (out / 'remix.json').write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
