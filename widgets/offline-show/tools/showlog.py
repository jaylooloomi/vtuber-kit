"""讀 show.jsonl：壞行（寫到一半、或被別的寫入交錯的行）跳過，數量回傳給呼叫的人寫進結果，不讓整場失敗。"""
import json


def read_show_log(path):
    """回傳 (紀錄清單, 壞行數)。空白行不算壞行。"""
    recs, bad = [], 0
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            if not line.strip():
                continue
            try:
                recs.append(json.loads(line))
            except json.JSONDecodeError:
                bad += 1
    return recs, bad
