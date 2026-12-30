"""沒有導播接手的演出：固定種子、隨機的觀眾提問、遊戲事件、背景、卡住、重開失敗，記下送給播出頁的每一筆指令與時刻。
`python plain_show.py <offline-show 資料夾> <腳本 json 或 -> <起始種子> <幾組> [swap]` 印出 JSON，兩版引擎各跑一次就能逐筆比對。"""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakepage import Stage, script  # noqa: E402

LONG = {'length': 80.0}      # 正式節目的比賽長度（秒）


def play(engine, seed, data=None, swap=False):
    r = random.Random(seed)
    s = Stage(engine, data or script(), dt=0.1, winner=r.choice([0, 1, 2]), margin=r.choice([5, 60]), tie=r.random() < 0.3,
              **(LONG if data else {}))
    s.show.idle_rng = random.Random(seed)
    s.show.ask = None
    s.start()
    todo = {}
    if seed % 5:                                  # 每 5 組留 1 組完全順利的
        for i in range(r.randint(1, 5)):
            todo[r.randint(10, 1500)] = r.choice(['q', 'eat', 'eat', 'hide', 'freeze', 'bad', 'crash'] + ['swap'] * (2 if swap else 0))
    for n in range(4500):
        what = todo.get(n)
        if what == 'q':
            s.show.viewer_question(f'q{n}', '隨機')
        elif what in ('eat', 'crash'):
            s.show.game_event({'eat': 'eat_streak', 'crash': 'crash:wall'}[what], {'a': '甲', 'b': '乙'}) if s.page.match else None
        elif what == 'hide':
            s.page.set_hidden(True); todo[n + r.choice([30, 200, 1300])] = 'show'
        elif what == 'show':
            s.page.set_hidden(False)
        elif what == 'freeze':
            s.page.frozen = True; todo[n + r.choice([20, 100, 400])] = 'thaw'
        elif what == 'thaw':
            s.page.frozen = False
        elif what == 'bad':
            s.page.reload_ok, s.page.frozen = False, True
        elif what == 'swap':
            s.page.swap(load_s=r.choice([1, 5]))
        s.step(0.1)
        if s.show.phase == 'ending' and s.clock.t - s.page.got[-1][0] > 3:
            break
    return {'phase': s.show.phase, 'todo': sorted(todo.values()), 'ten': [round(c['ten'] - 1000, 1) for c in s.page.counts], 'got': [[round(t - 1000, 1), {k: v for k, v in d.items() if k != 'seq'}] for t, d in s.page.got]}


def runs(engine, a, n, data=None, swap=False):
    return {str(i): play(engine, i, data, swap) for i in range(a, a + n)}


if __name__ == '__main__':
    root, file, a, n = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    sys.path.insert(0, str(Path(root).resolve()))
    from show import engine as E
    print(json.dumps(runs(E, a, n, None if file == '-' else json.loads(Path(file).read_text(encoding='utf-8')), 'swap' in sys.argv[5:]), ensure_ascii=False))
