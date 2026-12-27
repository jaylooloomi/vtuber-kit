"""從伺服器紀錄整理 (c) 接手演練的時間戳：觸發、喚醒、take、第一個指令、release、安全畫面心跳中斷。

用法：python tools/c_timeline.py rehearsal-local/runs/c/show.jsonl [rehearsal-local/runs/c/result.json]
"""
import json
import sys
from pathlib import Path


def main(log_path, result_path=None):
    logs = [json.loads(l) for l in Path(log_path).read_text(encoding='utf-8').splitlines() if l.strip()]

    def first(pred):
        return next((x for x in logs if pred(x)), None)

    trigger = first(lambda x: x['kind'] == 'game_stall')
    wake = first(lambda x: x['kind'] == 'wake')
    take = first(lambda x: x['kind'] == 'handover' and x.get('to') == 'director')
    first_cmd = first(lambda x: x['kind'] == 'cmd' and take and x['t'] >= take['t'] and x.get('cmd') not in ('take',))
    release = first(lambda x: x['kind'] == 'handover' and x.get('to') == 'program' and take and x['t'] >= take['t'])
    stop = first(lambda x: x['kind'] == 'stop')
    rows = [
        ('觸發（遊戲沉默 5 秒）', trigger),
        ('喚醒指令送出', wake),
        ('導播 take', take),
        ('第一個指令', first_cmd),
        ('release 交還', release),
        ('緊急停止', stop),
    ]
    t0 = trigger['t'] if trigger else None
    print(f'{"事件":<20}{"牆鐘時間":<22}{"相對觸發":>10}  說明')
    for name, rec in rows:
        if rec is None:
            print(f'{name:<20}{"（沒有）":<22}')
            continue
        rel = f'{rec["t"] - t0:+.2f}s' if t0 is not None else '-'
        note = rec.get('note') or rec.get('cmd') or rec.get('reason') or rec.get('to') or ''
        print(f'{name:<20}{rec["wall"]:<22}{rel:>10}  {note}')
    if result_path and Path(result_path).exists():
        r = json.loads(Path(result_path).read_text(encoding='utf-8'))
        gaps = (r.get('counters_server') or {}).get('safe_gaps_over_1_5s')
        print(f'安全畫面心跳中斷超過 1.5 秒的次數：{len(gaps) if gaps is not None else "未知"}')
        print(f'模型呼叫次數：{r.get("model_calls")}；非本機連線：{len(r.get("browser_requests_nonlocal", []))}')


if __name__ == '__main__':
    main(*sys.argv[1:3])
