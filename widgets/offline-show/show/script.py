"""節目腳本 schema 與驗證。只接受 registry.json 登記過的資源 ID；未知欄位、未知 ID 一律失敗。"""
import json
import re
from pathlib import Path

HERE = Path(__file__).parent
REGISTRY = json.loads((HERE / 'registry.json').read_text(encoding='utf-8'))
MAX_LINE = 60
TOP_KEYS = {'show_id', 'version', 'cues', 'events', 'sudden'}
CUE_KEYS = {'id', 'time', 'scene', 'line', 'mood', 'pose', 'prop', 'sfx', 'duration', 'voice',
            'fallback', 'when', 'needs', 'start_match', 'safe', 'end', 'on_game', 'by'}
GAME_TRIGGERS = {'tenSeconds'}   # 遊戲送來的觸發事件；cue 會等這個事件，不靠時間
DEFAULT_BY_S = 30.0              # on_game 的 cue 最晚等到 time + by，還沒事件就跳過
LINE_KEYS = {'line', 'mood', 'pose', 'prop', 'sfx', 'duration', 'voice'}
VOICE_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}\.(mp3|ogg|wav)$')
EVENT_KEYS = {'cooldown', 'lines'}
EVENT_NAMES = {'eat_streak', 'prize', 'contested', 'blade_start', 'blade_end', 'blade_slash',
               'blade_head', 'blade_clash', 'crash_wall', 'crash_self', 'crash_rival', 'crash_head_on',
               'lead_change'}
SUDDEN = {
    'viewer_question': {'ack', 'fallback', 'timeout_s', 'ack_s', 'answer_s'},
    'game_stall': {'stall_s', 'first', 'second', 'after_reload', 'giveup', 'giveup_cue', 'reload_timeout_s', 'wake_timeout_s', 'idle'},
    'prop_fail': {'timeout_s', 'first', 'second'},
}
WHEN_KEYS = {'result', 'close', 'tie'}
# 引擎會直接取用的備援台詞（不論是否有預設值都必填）；game_stall.second 只在有設定時播放，所以不在此列
REQUIRED_SUDDEN = {
    'viewer_question': ('ack', 'fallback'),
    'game_stall': ('first', 'after_reload', 'giveup'),
    'prop_fail': ('first', 'second'),
}


class ScriptError(ValueError):
    pass


def _check_line(obj, where, errors, need_line=True):
    if not isinstance(obj, dict):
        errors.append(f'{where}: 必須是物件'); return
    extra = set(obj) - LINE_KEYS
    if extra: errors.append(f'{where}: 未知欄位 {sorted(extra)}')
    if need_line:
        t = obj.get('line')
        if not isinstance(t, str) or not 0 < len(t) <= MAX_LINE:
            errors.append(f'{where}: line 必須是 1～{MAX_LINE} 字的字串')
    if 'mood' in obj and obj['mood'] not in REGISTRY['moods']:
        errors.append(f'{where}: 未知 mood {obj["mood"]!r}')
    if 'pose' in obj and obj['pose'] is not None and obj['pose'] not in REGISTRY['poses']:
        errors.append(f'{where}: 未知 pose {obj["pose"]!r}')
    if obj.get('prop') is not None and obj['prop'] not in REGISTRY['props']:
        errors.append(f'{where}: 未知 prop {obj["prop"]!r}')
    if obj.get('sfx') is not None and obj['sfx'] not in REGISTRY['sfx']:
        errors.append(f'{where}: 未知 sfx {obj["sfx"]!r}')
    if obj.get('voice') is not None and not (isinstance(obj['voice'], str) and VOICE_RE.match(obj['voice'])):
        errors.append(f'{where}: voice 只能是本機檔名（英數、底線、連字號 + mp3/ogg/wav）')
    d = obj.get('duration', 0)
    if not isinstance(d, (int, float)) or d < 0 or d > 60:
        errors.append(f'{where}: duration 須為 0～60 秒')


def validate(data):
    """回傳錯誤清單；空清單代表通過。"""
    errors = []
    if not isinstance(data, dict):
        return ['腳本必須是 JSON 物件']
    extra = set(data) - TOP_KEYS - {'_說明'}
    if extra: errors.append(f'未知頂層欄位 {sorted(extra)}')
    if not isinstance(data.get('show_id'), str) or not data.get('show_id'):
        errors.append('缺少 show_id')
    if data.get('version') != 1:
        errors.append('version 必須是 1')
    cues = data.get('cues')
    if not isinstance(cues, list) or not cues:
        return errors + ['cues 必須是非空陣列']
    ids = set()
    for i, c in enumerate(cues):
        w = f'cues[{i}]'
        if not isinstance(c, dict):
            errors.append(f'{w}: 必須是物件'); continue
        extra = set(c) - CUE_KEYS
        if extra: errors.append(f'{w}: 未知欄位 {sorted(extra)}')
        cid = c.get('id')
        if not isinstance(cid, str) or not cid:
            errors.append(f'{w}: 缺少 id')
        elif cid in ids:
            errors.append(f'{w}: id 重複 {cid!r}')
        else:
            ids.add(cid)
            w = f'cue {cid}'
        t = c.get('time')
        if not isinstance(t, (int, float)) or t < 0:
            errors.append(f'{w}: time 須為非負數')
        if c.get('scene', 'main') not in REGISTRY['scenes']:
            errors.append(f'{w}: 未知 scene {c.get("scene")!r}')
        if c.get('line') is not None:
            _check_line({k: v for k, v in c.items() if k in LINE_KEYS}, w, errors)
        if c.get('when') is not None:
            wh = c['when']
            if not isinstance(wh, dict) or set(wh) - WHEN_KEYS:
                errors.append(f'{w}: when 只能含 result、close、tie')
            elif 'result' in wh and wh['result'] not in ('p1', 'p2', 'draw'):
                errors.append(f'{w}: when.result 只能是 p1、p2、draw')
            elif 'tie' in wh and not isinstance(wh['tie'], bool):
                errors.append(f'{w}: when.tie 只能是 true 或 false')
        if c.get('needs') not in (None, 'match_result'):
            errors.append(f'{w}: needs 只能是 match_result')
        if c.get('on_game') is not None:
            if c['on_game'] not in GAME_TRIGGERS:
                errors.append(f'{w}: on_game 只能是 {sorted(GAME_TRIGGERS)}')
            if c.get('needs') or c.get('start_match'):
                errors.append(f'{w}: on_game 不能和 needs、start_match 併用')
            by = c.get('by', DEFAULT_BY_S)
            if not isinstance(by, (int, float)) or by <= 0:
                errors.append(f'{w}: by 須為正數秒')
        elif 'by' in c:
            errors.append(f'{w}: by 只能和 on_game 併用')
    for c in cues:
        if isinstance(c, dict) and c.get('fallback') is not None and c['fallback'] not in ids:
            errors.append(f'cue {c.get("id")}: fallback 指向不存在的 cue {c["fallback"]!r}')
    need = [c.get('id') for c in cues if isinstance(c, dict) and c.get('needs') == 'match_result']
    if need and not any(isinstance(c, dict) and c.get('start_match') for c in cues):
        errors.append(f'沒有開賽點（start_match），卻有需要賽果的 cue（{need[0]}）：永遠等不到賽果')
    rows = [c for c in cues if isinstance(c, dict)]
    first = next((i for i, c in enumerate(rows) if c.get('start_match')), -1)
    for c in rows[:first + 1]:   # 演到這裡比賽還沒開始（開賽那一句自己也是），等不到賽果或比賽事件
        for key, what in (('needs', '賽果'), ('on_game', '比賽事件')):
            if c.get(key):
                errors.append(f'cue {c.get("id")}: 等{what}（{key}）的句子要放在開賽點 {rows[first].get("id")} 之後，比賽開始前永遠等不到')
    times = [c.get('time') for c in cues if isinstance(c, dict) and isinstance(c.get('time'), (int, float))]
    if times != sorted(times):
        errors.append('cues 的 time 必須依序遞增（分支用 when 條件，不靠亂序）')

    events = data.get('events', {})
    if not isinstance(events, dict):
        errors.append('events 必須是物件')
    else:
        for name, spec in events.items():
            if name not in EVENT_NAMES:
                errors.append(f'未知事件名稱 {name!r}'); continue
            if not isinstance(spec, dict) or set(spec) - EVENT_KEYS:
                errors.append(f'events.{name}: 欄位錯誤'); continue
            if not isinstance(spec.get('lines'), list) or not spec['lines']:
                errors.append(f'events.{name}: lines 須為非空陣列')
            for j, ln in enumerate(spec.get('lines') or []):
                _check_line(ln, f'events.{name}.lines[{j}]', errors)

    sudden = data.get('sudden')
    if sudden is None:
        errors.append('缺少 sudden（突發事件備援台詞是必填）')
        sudden = {}
    if not isinstance(sudden, dict) or set(sudden) - set(SUDDEN):
        errors.append('sudden 只能含 viewer_question、game_stall、prop_fail')
    else:
        # 程式會用到的備援台詞：缺漏、為空或型別不對都要擋下，不能等到演出中才拋例外或換成佔位台詞
        for kind, keys in REQUIRED_SUDDEN.items():
            spec = sudden.get(kind)
            if not isinstance(spec, dict):
                errors.append(f'sudden.{kind} 缺少（必填）')
                continue
            for key in keys:
                if key not in spec:
                    errors.append(f'sudden.{kind}.{key} 缺少（必填）')
                elif key == 'fallback' and (not isinstance(spec[key], list) or not spec[key]):
                    errors.append(f'sudden.{kind}.fallback 須為非空陣列')
        for kind, spec in sudden.items():
            if not isinstance(spec, dict) or set(spec) - SUDDEN[kind]:
                errors.append(f'sudden.{kind}: 欄位錯誤'); continue
            for k, v in spec.items():
                if k == 'idle':   # 選填：等導播時輪播的待機台詞；有欄位就必須是非空陣列，每句都是合法台詞
                    if not isinstance(v, list) or not v:
                        errors.append(f'sudden.{kind}.idle 須為非空陣列（不要留空，沒有待機台詞就刪掉這個欄位）'); continue
                    for j, ln in enumerate(v):
                        _check_line(ln, f'sudden.{kind}.idle[{j}]', errors)
                elif k in ('first', 'second', 'after_reload', 'giveup', 'ack'):
                    # 單一台詞欄位：引擎直接讀 obj['line']，所以必須是一句台詞物件；陣列、空值都要在載入時擋下
                    if isinstance(v, list):
                        errors.append(f'sudden.{kind}.{k} 必須是單一台詞物件，不可以是陣列'); continue
                    _check_line(v, f'sudden.{kind}.{k}', errors)
                elif k == 'fallback':
                    if not isinstance(v, list) or not v:
                        errors.append(f'sudden.{kind}.fallback 須為非空陣列'); continue
                    for j, ln in enumerate(v):
                        _check_line(ln, f'sudden.{kind}.fallback[{j}]', errors)
                elif k == 'giveup_cue':
                    if v not in ids: errors.append(f'sudden.{kind}.giveup_cue 指向不存在的 cue {v!r}')
                elif not isinstance(v, (int, float)) or v < 0:
                    errors.append(f'sudden.{kind}.{k} 須為非負數')
    return errors


def load(path_or_dict):
    data = path_or_dict if isinstance(path_or_dict, dict) else json.loads(Path(path_or_dict).read_text(encoding='utf-8'))
    errs = validate(data)
    if errs:
        raise ScriptError('；'.join(errs))
    return data
