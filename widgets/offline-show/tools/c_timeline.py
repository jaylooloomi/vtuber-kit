"""從伺服器紀錄整理 (c) 接手演練的時間戳，並檢查順序是否正確。

觸發（遊戲沉默）→ 備援畫面 → 重開失敗 → 喚醒 → take → 第一個指令 → reload 結果 → goto → release → 結尾。
用法：python tools/c_timeline.py <runs/x/show.jsonl> [runs/x/result.json]
結束碼：0 代表順序全部符合；1 代表有缺或順序錯。
"""
import json
import sys
from pathlib import Path


def main(log_path, result_path=None):
    logs = [json.loads(l) for l in Path(log_path).read_text(encoding='utf-8').splitlines() if l.strip()]

    def first(pred, after=None):
        for x in logs:
            if after is not None and x['t'] < after['t']:
                continue
            if pred(x):
                return x
        return None

    trigger = first(lambda x: x['kind'] == 'game_stall')   # 伺服器紀錄的 kind 就是 game_stall
    fallback = first(lambda x: x['kind'] == 'scene' and x.get('scene') == 'fallback', trigger)
    reload_fail = first(lambda x: x['kind'] == 'reload' and x.get('result') == 'failed', trigger)
    wake = first(lambda x: x['kind'] == 'wake' and x.get('sent'), trigger)
    take = first(lambda x: x['kind'] == 'handover' and x.get('to') == 'director', trigger)
    first_cmd = first(lambda x: x['kind'] == 'cmd' and x.get('cmd') != 'take', take)
    reload_ok = first(lambda x: x['kind'] == 'cmd' and x.get('cmd') == 'reload_game' and x.get('status') == 'done', take)
    goto = first(lambda x: x['kind'] == 'cmd' and x.get('cmd') == 'goto_cue' and x.get('status') == 'done', take)
    release = first(lambda x: x['kind'] == 'handover' and x.get('to') == 'program', take)
    restart = first(lambda x: x['kind'] == 'match_start', release)
    ending = first(lambda x: x['kind'] == 'ending', trigger)
    stop = first(lambda x: x['kind'] == 'stop')
    rows = [
        ('觸發（遊戲沉默）', trigger),
        ('備援畫面', fallback),
        ('重開失敗', reload_fail),
        (f'喚醒（{wake.get("method") or "外部"}）' if wake else '喚醒', wake),
        ('導播 take', take),
        ('第一個指令', first_cmd),
        ('reload_game 完成', reload_ok),
        ('goto_cue', goto),
        ('release 交還', release),
        ('比賽重新開始', restart),
        ('結尾', ending),
        ('緊急停止', stop),
    ]
    t0 = trigger['t'] if trigger else None
    print(f'{"事件":<20}{"牆鐘時間":<22}{"相對觸發":>10}  說明')
    for name, rec in rows:
        if rec is None:
            print(f'{name:<20}{"（沒有）":<22}')
            continue
        rel = f'{rec["t"] - t0:+.2f}s' if t0 is not None else '-'
        note = rec.get('note') or rec.get('cmd') or rec.get('reason') or rec.get('to') or rec.get('scene') or ''
        print(f'{name:<20}{rec["wall"]:<22}{rel:>10}  {note}')

    # 接手與交還的秒數（標明喚醒方式）：發現異常（遊戲沉默觸發）、通知、take、release
    method = (wake or {}).get('method') or '無'
    if trigger and take:
        print(f'發現異常 → take：{take["t"] - trigger["t"]:.2f} 秒（喚醒方式：{method}）')
    if wake and take:
        print(f'通知 → take：{take["t"] - wake["t"]:.2f} 秒（喚醒方式：{method}）')
    if take and release:
        print(f'take → release：{release["t"] - take["t"]:.2f} 秒')
    # 順序檢查：c-dry 要求的完整流程都要出現，且時間遞增
    seq = [trigger, fallback, reload_fail, wake, take, reload_ok, release, ending]
    ok = all(x is not None for x in seq) and all(seq[i]['t'] <= seq[i + 1]['t'] for i in range(len(seq) - 1))
    print('順序檢查：' + ('通過' if ok else '未通過（有缺或順序錯）'))

    if result_path and Path(result_path).exists():
        r = json.loads(Path(result_path).read_text(encoding='utf-8'))
        c = r.get('counters_server') or {}
        gaps = c.get('safe_gaps_over_1_5s')
        print(f'安全畫面心跳中斷超過 1.5 秒的次數：{len(gaps) if gaps is not None else "未知"}')
        print(f'模型呼叫（觀眾提問）：{r.get("model_calls")}；常駐模型程序的真實呼叫：{c.get("model_session_calls")}')
        print(f'非本機連線（瀏覽器）：{len(r.get("browser_requests_nonlocal", []))}；'
              f'伺服器對外連線：{c.get("ext_connect")}；DNS：{c.get("ext_dns")}；子行程：{c.get("child_procs")}')
        return 0 if ok else 1
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:3]))
