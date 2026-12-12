"""PCのアプリの「コースと線」の段（2026-11-13、SP-4-4・SP-4-10・SP-4-11 のうちコースと線の分。`SPEC.md` 4章 T-5、7-5）。

本体のラップの線（コントロールライン・スタート・ゴール・セクターの終わり）を、航空写真の上で見る・引き直す・本体へ入れる。
ここは、読む・比べる・確かめるだけの部品（本体やLTEへは送らない。送るのは app_ops.py）。

  pc_courses()            PCにあるコースの設定（tools/setups/courses/）。読むだけで、書き換えない
  clean(line)             画面から来た線を、本体の lap.json の line と同じ平らな形にそろえる
  problems(line)          形のおかしい所の一覧（本体の決まり EcoCapture-Web/lap.py の LapLine と同じ範囲。無ければ空）
  changes(now, new)       変わる所（どの線が何m動くか・幅・向き・足す／消す）を、確認の画面に出す文にする
  match(line, courses)    線が、PCのどのコースの設定と同じか（名前。無ければ None）
  speed(telemetry)        本体の /api/telemetry から車速（km/h。分からなければ None）
  device_view(...)        見張り（now_status.py）が読んだ値から、この段に出す「本体のいま」を作る
  view(app)               画面へ渡すまとめ（/api/state の course）
  save_plan(line, id, name)  引いた線をPCのコースの設定（tools/setups/courses/<id>.json）に残すと変わる所（書かない）
  save(line, id, name)    残す（2026-12-03、ユーザー「本体にも入れる・設定にも残す」）。前のファイルは
                          %USERPROFILE%\\.ecologger\\course_backups\\ に控える。変えるのは線（場所・向き・幅・スタート・ゴール・
                          セクター）だけで、1周の最短・ピットの値・車載画面の値・確認の速さは今のファイルのまま。
                          ここだけが tools/setups/courses/ を書き換える（このリポジトリは公開なので、サーキットの線だけを残す）

線の形：コントロールラインは line の直下（lat・lon・bearing・width_m）、start・goal は線1本か None、sectors は線の並び。
本体は線を「矢印の向きに横切ったときだけ」数える（lap.py の crossing_point）。両方向で数える仕組みは本体に無いので、
画面にも「両方向」は出していない。
"""
import copy
import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'tools' / 'setups'))

GATE_KEYS = ('lat', 'lon', 'bearing', 'width_m')
# 線のほかに、コースの設定が持っている値（PCの設定をそのまま入れるときだけ一緒に送る）：(言い方, 下限, 上限)
RACE_KEYS = {
    'min_lap_s': ('1周の最短（秒）', 5, 7200), 'max_lap_s': ('1周の最長（秒）', 10, 86400),
    'total_laps': ('走る周の数', 1, 1000), 'time_limit_s': ('規定時間（秒）', 0, 86400), 'margin_s': ('余裕（秒）', 0, 3600),
    'pit_offset_m': ('ピットレーンまでの横の離れ（m）', -100, 100), 'pit_max_kmh': ('ピットレーンとみなす速さ（km/h）', 0, 300),
}
MAX_SECTORS = 9             # 本体の決まり（lap.py の MAX_SECTOR_LINES）
WIDTH_M = (5, 200)          # 本体の決まり（lap.py の width_m）
DEFAULT_WIDTH_M = 30
DEFAULT_RACING_KMH = 60     # コースの設定が分からないときの目安（確認を1つ増やす速さ）
SAME_PLACE_M = 0.005        # これより近ければ「場所は同じ」
M_PER_DEG = 111320.0
COURSES_KEEP_S = 5
_courses = (0.0, [])
BACKUPS = Path.home() / '.ecologger' / 'course_backups'   # PCのコースの設定を書き換える前の控え（course_sync.py と同じ所。12/13まで別の名前だった、D-14）
SAVE_GATE_KEYS = ('lat', 'lon', 'bearing', 'width_m', 'start', 'goal', 'sectors')   # 設定に残すときに書き換える所（線だけ）
# 新しいコースの仮の値。1周の最短は本体の下限の5秒（SP-15-1）：同じ通過を2度数えないのは本体の Watch（線の幅より離れるまで
# 次を取らない）が受け持つので、最短を長くしておく意味が無く、1周がそれより短いショートコースで2周が1周にまとまる事故だけが残る
NEW_COURSE_LINE = {'min_lap_s': 5.0, 'max_lap_s': 3600.0, 'total_laps': None, 'time_limit_s': None, 'margin_s': None,
                   'pit_offset_m': None, 'pit_max_kmh': None}


def setups():
    import setups as module
    return module


def pc_courses():
    """PCにあるコースの設定。[{id, name, line, racing_speed_kmh}]。形のおかしいファイルは {id, name, error}"""
    global _courses
    made, found = _courses
    if time.time() - made < COURSES_KEEP_S:
        return found
    s, found = setups(), []
    for name in s.names('course'):
        try:
            course = s.load('course', name)
            found.append({'id': name, 'name': course['name'], 'line': course['line'],
                          'racing_speed_kmh': course['confirm']['racing_speed_kmh']})
        except s.SetupError as exc:
            found.append({'id': name, 'name': name, 'error': str(exc)})
    _courses = (time.time(), found)
    return found


def course(name):
    return next((c for c in pc_courses() if c['id'] == name and 'line' in c), None)


def number(value, low=None, high=None):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and \
        (low is None or value >= low) and (high is None or value <= high)


# ---------------------------------------------------------------- 形をそろえる・確かめる
def clean_gate(gate):
    if not isinstance(gate, dict):
        return gate   # 形になっていないものは problems が拾う
    return {'lat': gate.get('lat'), 'lon': gate.get('lon'), 'bearing': gate.get('bearing'),
            'width_m': gate.get('width_m', DEFAULT_WIDTH_M)}


def clean(line):
    """画面から来た線を、本体へ送る形にそろえる。線はまるごと（start・goal・sectors は、無ければ「無し」として送る）。
    知らない項目と set_at（本体が付ける）は落とす。線でないものは ValueError"""
    if not isinstance(line, dict):
        raise ValueError('線の形になっていません')
    out = {'enabled': True, **clean_gate(line)}
    for key in ('start', 'goal'):
        out[key] = None if line.get(key) is None else clean_gate(line[key])
    sectors = line.get('sectors') or []
    out['sectors'] = [clean_gate(g) for g in sectors] if isinstance(sectors, list) else sectors
    for key in RACE_KEYS:
        if key in line:
            out[key] = line[key]
    return out


def gate_problems(gate, label, need_bearing=False):
    if not isinstance(gate, dict):
        return [f'{label}：線の形（場所・向き・幅）になっていません']
    out = []
    if not number(gate.get('lat'), -90, 90) or not number(gate.get('lon'), -180, 180):
        out.append(f'{label}：場所（緯度・経度）が入っていないか、範囲の外です')
    bearing = gate.get('bearing')
    if bearing is None:
        if need_bearing:
            out.append(f'{label}：進む向きが要ります（セクターの線は、向きを自分で覚えません）')
    elif not number(bearing, 0, 360) or bearing >= 360:
        out.append(f'{label}：進む向きが 0〜359.5° の外です')
    if not number(gate.get('width_m'), *WIDTH_M):
        out.append(f'{label}：幅が {WIDTH_M[0]}〜{WIDTH_M[1]} m の外です')
    return out


def problems(line):
    """形のおかしい所の一覧（無ければ空）。line は clean したもの"""
    if line.get('lat') is None and line.get('lon') is None:
        out = ['コントロールライン（周を数える線）がありません。1本要ります']
    else:
        out = gate_problems(line, 'コントロールライン')
    for key, label in (('start', 'スタートの線'), ('goal', 'ゴールの線')):
        if line.get(key) is not None:
            out += gate_problems(line[key], label)
    sectors = line.get('sectors')
    if not isinstance(sectors, list):
        return out + ['セクターの線の並びになっていません']
    if len(sectors) > MAX_SECTORS:
        out.append(f'セクターの線が{len(sectors)}本あります（本体は{MAX_SECTORS}本まで）')
    for i, gate in enumerate(sectors):
        out += gate_problems(gate, f'セクター{i + 1}の終わりの線', need_bearing=True)
    for key, (label, low, high) in RACE_KEYS.items():
        value = line.get(key)
        if key in ('min_lap_s', 'max_lap_s') and key in line and value is None:
            out.append(f'{label}が入っていません')
        elif value is not None and (not number(value, low, high) or (key == 'total_laps' and not isinstance(value, int))
                                    or (key in ('time_limit_s', 'pit_max_kmh') and value <= 0)):
            out.append(f'{label}が {low}〜{high} の外です')
    if number(line.get('min_lap_s')) and number(line.get('max_lap_s')) and line['max_lap_s'] <= line['min_lap_s']:
        out.append('1周の最長が、最短より長くなっていません')
    return out


# ---------------------------------------------------------------- 比べる
def control(line):
    """コントロールラインを線1本の形で（無ければ None）"""
    if not isinstance(line, dict) or not line.get('enabled') or line.get('lat') is None or line.get('lon') is None:
        return None
    return {key: line.get(key) for key in GATE_KEYS}


def gates(line):
    """[(名前, 線か None)]：コントロールライン・スタート・ゴール。セクターは sector_gates"""
    line = line if isinstance(line, dict) else {}
    return [('コントロールライン', control(line)), ('スタート', line.get('start') if line.get('enabled') else None),
            ('ゴール', line.get('goal') if line.get('enabled') else None)]


def sector_gates(line):
    return list(line.get('sectors') or []) if isinstance(line, dict) and line.get('enabled') else []


def count(line):
    return sum(1 for _, g in gates(line) if g) + len(sector_gates(line))


def moved_m(a, b):
    """a から b へ、(動いた長さm, 方角の言葉)"""
    north = (b['lat'] - a['lat']) * M_PER_DEG
    east = (b['lon'] - a['lon']) * M_PER_DEG * math.cos(math.radians(a['lat']))
    words = ['北', '北東', '東', '南東', '南', '南西', '西', '北西']
    return math.hypot(north, east), words[round(math.degrees(math.atan2(east, north)) / 45) % 8]


def deg(value):
    return '通ったときに覚える' if value is None else f'{value:g}°'


def gate_text(gate):
    return f"幅 {gate.get('width_m'):g} m・向き {deg(gate.get('bearing'))}"


def gate_change(name, a, b):
    """線1本の変わる所（文。変わらなければ None）"""
    if a is None and b is None:
        return None
    if a is None:
        return f"足す：{name}（{b['lat']:.7f}, {b['lon']:.7f}・{gate_text(b)}）"
    if b is None:
        return f'消す：{name}'
    parts = []
    distance, way = moved_m(a, b)
    if distance >= SAME_PLACE_M:
        parts.append(f'{way}へ {distance:.2f} m 動かす')
    if not same_number(a.get('width_m'), b.get('width_m')):
        parts.append(f"幅 {a.get('width_m'):g} → {b.get('width_m'):g} m")
    if not same_number(a.get('bearing'), b.get('bearing')):
        parts.append(f"向き {deg(a.get('bearing'))} → {deg(b.get('bearing'))}")
    return f"{name}：{'・'.join(parts)}" if parts else None


def same_number(a, b):
    if a is None or b is None:
        return a is b
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


def changes(now, new):
    """本体のいまの線 now を new にすると変わる所。(文の一覧, セクターの線が変わるか)。
    一覧が空なら、変わる所は無い。new に入っていない「線のほかの値」は、本体のものをそのまま残すので比べない"""
    out = []
    for (name, a), (_, b) in zip(gates(now), gates(new)):
        text = gate_change(name, a, b)
        if text:
            out.append(text)
    old, want = sector_gates(now), sector_gates(new)
    sector_changed = False
    for i in range(max(len(old), len(want))):
        text = gate_change(f'セクター{i + 1}の終わり', old[i] if i < len(old) else None, want[i] if i < len(want) else None)
        if text:
            out.append(text)
            sector_changed = True
    for key, (label, _, _) in RACE_KEYS.items():
        if key in new and not same_number((now or {}).get(key), new[key]):
            show = lambda v: '無し' if v is None else f'{v:g}'  # noqa: E731
            out.append(f'{label}：{show((now or {}).get(key))} → {show(new[key])}')
    if out:
        out.insert(0, f'線 {count(now)}本 → {count(new)}本')
    return out, sector_changed


def lines_moved(now, new):
    """線そのもの（場所・幅・向き・本数）が変わるか。「線のほかの値」だけの違いは数えない"""
    pairs = list(zip(gates(now), gates(new)))
    old, want = sector_gates(now), sector_gates(new)
    return any(gate_change(name, a, b) for (name, a), (_, b) in pairs) or len(old) != len(want) or \
        any(gate_change('', a, b) for a, b in zip(old, want))


def describe(line):
    """線の一覧を文にする（本体のいまの線が分からないときに「送る線」として出す）"""
    out = [f'線 {count(line)}本']
    for name, gate in gates(line):
        if gate:
            out.append(f"{name}：{gate['lat']:.7f}, {gate['lon']:.7f}・{gate_text(gate)}")
    for i, gate in enumerate(sector_gates(line)):
        out.append(f"セクター{i + 1}の終わり：{gate['lat']:.7f}, {gate['lon']:.7f}・{gate_text(gate)}")
    return out


def match(line, courses=None):
    """線が、PCのどのコースの設定と同じか（名前。同じものが無ければ None）"""
    if not isinstance(line, dict):
        return None
    s = setups()
    for c in pc_courses() if courses is None else courses:
        if 'line' in c and not s.diff_course({'line': c['line']}, line):
            return c['id']
    return None


def racing_kmh(*course_ids):
    """確認を1つ増やす速さ。(km/h, どこから決めたかの言葉)。はじめに見つかったコースの設定を使う"""
    for name in course_ids:
        c = course(name) if name else None
        if c:
            return c['racing_speed_kmh'], f"コースの設定「{name}」のレーシングスピード {c['racing_speed_kmh']:g} km/h"
    return DEFAULT_RACING_KMH, f'コースの設定が分からないので、{DEFAULT_RACING_KMH} km/h を目安にしています'


# ---------------------------------------------------------------- PCのコースの設定に残す
def gates_only(line):
    """線（場所・向き・幅・スタート・ゴール・セクター）だけの形。比べるときに「線のほかの値」を混ぜない"""
    return {'enabled': True, **{key: line.get(key) for key in SAVE_GATE_KEYS}}


def save_plan(line, course_id, name=None):
    """引いた線を PCのコースの設定 <course_id>.json に残すと、どうなるか（書かない）。
    おかしければ {'problems': [...]}。そうでなければ
    {'id', 'name', 'new'（ファイルを新しく作る）, 'same'（もう同じ）, 'changes', 'notes', 'data'（書く中身）}"""
    s = setups()
    course_id = str(course_id or '').strip()
    if not s.NAME.match(course_id):
        return {'problems': ['設定の名前は、英小文字・数字・_・- で32文字までにしてください（例：tsukude・fuji）。LTEで「名前だけ送る」ときに使います']}
    try:
        line = clean(line)
    except ValueError as exc:
        return {'problems': [str(exc)]}
    bad = problems(line)
    for label, gate in [('コントロールライン', line)] + [(n, g) for n, g in gates(line)[1:] if g]:
        if isinstance(gate, dict) and gate.get('bearing') is None:   # 本体は通ったときに覚えられるが、設定のファイルには向きが要る
            bad.append(f'{label}：PCの設定に残すには、進む向きが要ります（矢印の向きを決めてから保存してください）')
    if bad:
        return {'problems': bad}
    path = s.KINDS['course'] / f'{course_id}.json'
    want = gates_only(line)
    stamp = f'{datetime.now():%Y-%m-%d}'
    if path.is_file():
        try:
            data = s.load('course', course_id)
        except s.SetupError as exc:
            return {'problems': [f'今のファイルが読めないので、保存しません（{exc}）']}
        found, _ = changes(gates_only(data['line']), want)
        data = copy.deepcopy(data)
        data['line'].update({key: copy.deepcopy(want[key]) for key in SAVE_GATE_KEYS}, enabled=True)
        what = '・'.join(found[1:]) if found else ''
        data['notes'] = list(data.get('notes') or []) + [f'line（{stamp}）：PCのアプリ「コースと線」で引き直して保存した（{what}）']
        new = False
    else:
        name = str(name or '').strip() or course_id
        if len(name) > 40:
            return {'problems': ['コースの名前は40文字までにしてください']}
        data = {'format': 1, 'id': course_id, 'name': name,
                'line': {**want, **NEW_COURSE_LINE},
                'dash': {key: None for key in s.COURSE_DASH},
                'confirm': {'racing_speed_kmh': DEFAULT_RACING_KMH},
                'notes': [f'line（{stamp}）：PCのアプリ「コースと線」で引いて作った。公式の計測の位置かは確かめていない',
                          f'line.min_lap_s・max_lap_s・pit_offset_m・pit_max_kmh：仮の値（最短{NEW_COURSE_LINE["min_lap_s"]:g}秒。ピットは見分けない）。走ってから決める',
                          f'dash：ピットの制限速度はまだ決めていない。confirm.racing_speed_kmh：仮に{DEFAULT_RACING_KMH} km/h']}
        found = describe(want)
        new = True
    bad = s.validate_course(data)
    if bad:
        return {'problems': bad}
    notes = ['変えるのは線（場所・向き・幅・スタート・ゴール・セクター）だけです。1周の最短・ピットの値・車載画面の値は今のファイルのまま。' if not new
             else '新しいコースの設定を作ります。1周の最短・ピット・車載画面の値は仮の値で入れるので、走ったあとに決め直してください。',
             'このファイルは公開のリポジトリに入ります。サーキットなど、人に見られてよい場所の線だけを残してください。',
             '保存しても、本体の線は変わりません。本体へは「この線を本体へ入れる」で入れます。']
    if not new:
        notes.insert(1, f'今のファイルは、保存する前に {BACKUPS} へ控えます。')
    return {'id': course_id, 'name': data['name'], 'new': new, 'same': not new and not found,
            'changes': found or ['変わる所はありません（PCの設定の線は、もう同じです）'], 'notes': notes, 'data': data}


def save(line, course_id, name=None):
    """引いた線を PCのコースの設定に残す。おかしければ ValueError（理由つき）。結果の文の一覧を返す"""
    global _courses
    plan = save_plan(line, course_id, name)
    if plan.get('problems'):
        raise ValueError('保存していません：' + '／'.join(plan['problems']))
    if plan['same']:
        return [f'PCの設定「{plan["id"]}」の線は、もう同じでした（何も変えていません）。']
    s = setups()
    path = s.KINDS['course'] / f'{plan["id"]}.json'
    out = []
    if path.is_file():
        BACKUPS.mkdir(parents=True, exist_ok=True)
        backup = BACKUPS / f'{plan["id"]}-{datetime.now():%Y%m%d-%H%M%S}.json'
        backup.write_bytes(path.read_bytes())
        out.append(f'前のファイルは {backup} に控えました。')
    text = json.dumps(plan['data'], ensure_ascii=False, indent=1) + '\n'
    with open(path, 'w', encoding='utf-8', newline='\n') as f:   # リポジトリのほかの設定と同じ LF
        f.write(text)
    _courses = (0.0, [])
    back = s.load('course', plan['id'])   # 読み直して、書いた線と同じかを見る
    left, _ = changes(gates_only(back['line']), gates_only(plan['data']['line']))
    head = (f'PCのコースの設定「{plan["id"]}」（{plan["name"]}）を{"作りました" if plan["new"] else "書き換えました"}'
            f'（tools/setups/courses/{plan["id"]}.json）。読み直して確かめました：' + ('書いた線と同じです。' if not left else '★書いた線と違う所があります。'))
    return [head, *plan['changes'], *out, '本体の線はまだ変わっていません。入れるときは「この線を本体へ入れる」か setups_apply.py --course ' + plan['id'] + ' --apply。']


# ---------------------------------------------------------------- 本体から読んだ値
def sample_values(telemetry):
    sample = (telemetry or {}).get('sample') if isinstance(telemetry, dict) else None
    values = sample.get('values') if isinstance(sample, dict) else None
    return values if isinstance(values, dict) else {}


def speed(telemetry):
    """本体の /api/telemetry から車速（km/h）。車の信号の Speed と GNSSの GPSSpeed のうち、読めているものの大きい方。
    どちらも読めなければ None（測位していない・値が届いていない）"""
    values = sample_values(telemetry)
    found = [values[key] for key in ('Speed', 'GPSSpeed') if number(values.get(key), 0, 1000)]
    return max(found) if found else None


def position(telemetry):
    """車のいまの位置。{'lat', 'lon', 'yaw', 'speed_kmh', 'hacc_m'}。測位していなければ None"""
    values = sample_values(telemetry)
    if not number(values.get('GPSFix'), 3) or not number(values.get('Lat'), -90, 90) or not number(values.get('Lon'), -180, 180):
        return None
    hacc = (telemetry.get('sample') or {}).get('gnss_hacc_m')
    return {'lat': values['Lat'], 'lon': values['Lon'], 'yaw': values['Yaw'] if number(values.get('Yaw'), 0, 360) else None,
            'speed_kmh': values['GPSSpeed'] if number(values.get('GPSSpeed'), 0) else None, 'hacc_m': hacc if number(hacc, 0) else None}


def vehicle_view(config):
    """本体が読んでいる信号が、PCにある車の設定と同じか（setups.diff_vehicle）。本体は車の名前を持っていないので、中身で比べる。
    いちばん違いの少ない設定について {id, name, same, count, diffs（はじめの数個の文）}。比べられなければ None"""
    if not isinstance(config, dict):
        return None
    s, best = setups(), None
    for name in s.names('vehicle'):
        try:
            vehicle = s.load('vehicle', name)
            found = s.diff_vehicle(vehicle, config)
        except (ValueError, KeyError, TypeError):
            continue
        if best is None or len(found) < best['count']:
            best = {'id': name, 'name': vehicle['name'], 'same': not found, 'count': len(found),
                    'diffs': [f'{item}：本体 {now} → 設定 {want}' for item, now, want in found[:6]]}
    return best


def device_view(lap, telemetry=None, config=None):
    """見張りが読んだ /api/lap・/api/telemetry・/api/config から、「本体のいま」を作る。線が読めなければ None"""
    if not isinstance(lap, dict) or not isinstance(lap.get('line'), dict):
        return None
    return {'line': lap['line'], 'running': bool(lap.get('running')), 'laps': (lap.get('values') or {}).get('LapCount'),
            'speed_kmh': speed(telemetry), 'vehicle': vehicle_view(config), 'read_at': time.time(), 'sent': False}


def view(app):
    """画面へ渡すまとめ。device は本体の線（つながっていない間は、最後に分かっているもの。live が偽）"""
    now = getattr(app, 'now', None) or {}
    connected = now.get('phase') == 'connected'
    courses = pc_courses()
    device = now.get('course')
    if device:
        device = {**device, 'match': match(device['line'], courses), 'live': connected and not device.get('sent')}
    return {'connected': connected, 'via': now.get('via') or '', 'device': device, 'courses': courses,
            'default_racing_kmh': DEFAULT_RACING_KMH}
