"""量測觀眾提問的真模型回覆秒數（會用掉真模型呼叫，請只在量測時手動跑）。

做法：啟動常駐程序（與正式 server --model-session 相同），中間不送任何訊息，等 idle 秒後才問；
每題限時 3 秒，逾時照實記錄。結果寫到 rehearsal-local/probe-model.json（本機，不進版控）。
用法：python tools/probe_model.py --questions 1 --idle 15
"""
import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from show import model  # noqa: E402

LIMIT_S = 3.0
QUESTIONS = ['主播你是 AI 嗎？', '今天的遊戲你覺得誰會贏？', '可以唱一首歌嗎？']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--questions', type=int, default=1)
    ap.add_argument('--idle', type=float, default=15.0, help='啟動後不送訊息等待的秒數（不暖場）')
    a = ap.parse_args()
    t_start = time.monotonic()
    sess = model.Session()
    started = round(time.monotonic() - t_start, 2)
    print(f'程序已啟動（{started}s），idle {a.idle}s，不送任何訊息', flush=True)
    time.sleep(a.idle)
    rows = []
    try:
        for i in range(a.questions):
            q = QUESTIONS[i % len(QUESTIONS)]
            t0 = time.monotonic()
            try:
                ans = sess.ask(q, LIMIT_S)
                row = {'q': i + 1, 'sec': round(time.monotonic() - t0, 2), 'ok': True, 'answer_len': len(ans)}
            except Exception as e:  # 逾時、回覆不合格都照實記
                row = {'q': i + 1, 'sec': round(time.monotonic() - t0, 2), 'ok': False, 'err': type(e).__name__}
            rows.append(row)
            print(row, flush=True)
    finally:
        sess.close()
    out = {'limit_s': LIMIT_S, 'idle_s': a.idle, 'startup_s': started, 'calls': sess.calls, 'rows': rows}
    p = HERE / 'rehearsal-local' / 'probe-model.json'
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
