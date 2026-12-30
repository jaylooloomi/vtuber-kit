"""開演前一次產好節目裡所有會講的句子語音（edge-tts，主持人聲音：zh-CN-XiaoyiNeural 曉伊）。

這是「產檔工具」，只在開演前跑一次，會連網（送出的只有台詞文字）。播出程式（server.py、show/、web/）不匯入也不呼叫 edge-tts，
演出中只讀 rehearsal-local/voice/ 裡的本機檔案。

設定沿用 widgets/ai-host/server.py 的值：語音 zh-CN-XiaoyiNeural，心情 calm → 語速 +7%、音高 +0Hz。
- 收集：cue 台詞、事件台詞（{a}、{b} 代入小青／小粉兩種順序）、突發事件台詞（接話、備援、F1～F4、G1～G2）。
- 檔名 v<SHA-1 前 16 位>.mp3；同一句只產一次。
- 格子 slot：cue 是到下一個不同時間點的秒數；事件與突發事件用固定值（見 collect）。
- 放不下時才加快語速（+20%、+35%），並在報告中列出哪些句子被加速。仍放不下就列為 overflow，不改台詞。
- 失敗：同一句最多重試 3 次（共最多 4 次請求）；仍失敗就停止並印出原因，不換聲音、不改用其他來源。
- 輸出（都在 rehearsal-local/voice/，不進版控）：<檔名>.mp3、manifest.json（文字 → 檔名、秒數）、
  voice-report.json（每句的語速、秒數、是否 overflow）、produce-log.json（請求次數、重試、失敗）。

用法：python tools/make_voice.py rehearsal-local/show-v1.json rehearsal-local/show-v1-b.json
"""
import asyncio
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
VOICE_DIR = HERE / 'rehearsal-local' / 'voice'          # 原檔（edge-tts 產出，不改）
VOICE_READY_DIR = HERE / 'rehearsal-local' / 'voice-ready'   # 裁掉開頭靜音後的檔（播出與錄影只讀這裡）
VOICE = 'zh-CN-XiaoyiNeural'
PITCH = '+0Hz'                       # ai-host 的 calm
RATES = ['+7%', '+20%', '+35%']      # 第一個是 ai-host 的 calm；放不下才依序加快
GAP_S = 0.25                         # 與 show/engine.py 的 VOICE_GAP_S 一致
MAX_RETRY = 3
NAMES = [('小青', '小粉'), ('小粉', '小青')]   # 事件台詞的 {a}、{b}
EVENT_SLOT_S = 8.0
SUDDEN_SLOT_S = 4.0
IDLE_SLOT_S = 10.0


def fname(text):
    return 'v' + hashlib.sha1(text.encode('utf-8')).hexdigest()[:16] + '.mp3'


def collect(paths):
    items = {}   # 文字 → 最小格子秒數

    def add(text, slot):
        text = str(text).strip()
        if not text or '{' in text:
            return
        items[text] = min(slot, items.get(text, slot))

    for p in paths:
        d = json.loads(Path(p).read_text(encoding='utf-8'))
        cues = d['cues']
        times = sorted({c['time'] for c in cues})
        for c in cues:
            if c.get('line'):
                nxt = next((t for t in times if t > c['time']), None)
                add(c['line'], (nxt - c['time']) if nxt is not None else 10.0)
        for spec in d.get('events', {}).values():
            for ln in spec['lines']:
                for a, b in NAMES:
                    add(ln['line'].replace('{a}', a).replace('{b}', b), EVENT_SLOT_S)
        for kind, spec in d.get('sudden', {}).items():
            for key, val in spec.items():
                if key in ('ack', 'first', 'second', 'after_reload', 'giveup'):
                    add(val['line'], SUDDEN_SLOT_S)
                elif key == 'fallback':
                    for ln in val:
                        add(ln['line'], SUDDEN_SLOT_S)
                elif key == 'idle':   # 待機台詞不綁時間軸，格子放寬到 cue 預設的 10 秒
                    for ln in val:
                        add(ln['line'], IDLE_SLOT_S)
    return items


def mp3_seconds(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                        '-of', 'default=nw=1:nk=1', str(path)], capture_output=True, text=True, timeout=60)
    return float(r.stdout.strip())


async def _synth_all(jobs, stats):
    """jobs: [(file, text, rate)]。循序產生；每句最多 MAX_RETRY 次重試，仍失敗就丟出例外停止。"""
    import edge_tts   # 只有這個產檔工具會匯入 edge-tts
    for file, text, rate in jobs:
        path = VOICE_DIR / file
        last = None
        for attempt in range(MAX_RETRY + 1):
            stats['requests'] += 1
            if attempt:
                stats['retries'] += 1
            try:
                await edge_tts.Communicate(text, VOICE, rate=rate, pitch=PITCH).save(str(path))
                if path.exists() and path.stat().st_size > 0:
                    break
                last = 'empty audio'
            except Exception as e:   # 只記錄型別與訊息，不寫入台詞
                last = f'{type(e).__name__}: {e}'
            stats['failures'] += 1
        else:
            stats['stopped'] = {'file': file, 'error': last}
            raise SystemExit(f'語音產生失敗，已停止（{file}，重試 {MAX_RETRY} 次後仍失敗）：'
                             + str(last).encode('ascii', 'replace').decode())


def main(paths):
    items = collect(paths)
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    info = {t: {'file': fname(t), 'slot': s, 'rate': RATES[0], 'sec': None, 'overflow': False} for t, s in items.items()}
    stats = {'lines': len(info), 'requests': 0, 'retries': 0, 'failures': 0, 'stopped': None}
    # 沿用上一次已產好、檔案還在、而且放得下格子的句子（同一句不重複請求）
    prev = {}
    rp = VOICE_DIR / 'voice-report.json'
    if rp.exists():
        prev = {r['file']: r for r in json.loads(rp.read_text(encoding='utf-8'))}
    reused = 0
    for t, v in info.items():
        old = prev.get(v['file'])
        if old and not old.get('overflow') and (VOICE_DIR / v['file']).exists():
            sec = mp3_seconds(VOICE_DIR / v['file'])
            if sec + GAP_S <= v['slot']:
                v.update(rate=old['rate'], sec=round(sec, 2))
                reused += 1
    pending = [(info[t]['file'], t, RATES[0]) for t in info if info[t]['sec'] is None]
    print(f'沿用已產好的 {reused} 句，需要重新產生 {len(pending)} 句')
    try:
        for i, rate in enumerate(RATES):
            if not pending:
                break
            if i:
                print(f'語速 {rate}：重產 {len(pending)} 句')
            asyncio.run(_synth_all(pending, stats))
            still = []
            for file, t, r in pending:
                sec = mp3_seconds(VOICE_DIR / file)
                info[t].update(rate=r, sec=round(sec, 2))
                if sec + GAP_S > info[t]['slot']:
                    still.append((file, t, RATES[i + 1] if i + 1 < len(RATES) else r))
            print(f'語速 {rate}：超過格子的 {len(still)} 句')
            if i + 1 == len(RATES):
                for _, t, _ in still:
                    info[t]['overflow'] = True
                still = []
            pending = still
    finally:
        (VOICE_DIR / 'produce-log.json').write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding='utf-8')
    manifest = {t: {'file': v['file'], 'sec': v['sec']} for t, v in info.items()}
    (VOICE_DIR / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
    from voice_trim import trim_dir   # 同資料夾的工具；裁掉人聲前的靜音，秒數以裁切後為準
    trim_dir(VOICE_DIR, VOICE_READY_DIR, manifest)
    report = [{'file': v['file'], 'text': t, 'slot': v['slot'], 'sec': v['sec'], 'rate': v['rate'],
               'sped_up': v['rate'] != RATES[0], 'overflow': v['overflow']} for t, v in info.items()]
    (VOICE_DIR / 'voice-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    over = [r for r in report if r['overflow']]
    sped = [r for r in report if r['sped_up'] and not r['overflow']]
    print(f'共 {len(report)} 句；請求 {stats["requests"]} 次，重試 {stats["retries"]} 次，失敗 {stats["failures"]} 次')
    print(f'加快語速後放得下的 {len(sped)} 句；仍放不下的 {len(over)} 句（格子 slot 秒，語音秒）：')
    for r in over:
        print(f'  {r["file"]} slot={r["slot"]} sec={r["sec"]}')
    return 1 if over else 0   # 仍放不下格子的句子 = 產出不合格，退出碼非 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
