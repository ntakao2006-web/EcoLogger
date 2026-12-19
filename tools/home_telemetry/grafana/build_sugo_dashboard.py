"""Builds the pit's Grafana dashboards for the roadster NCEC at a circuit, one per course:
sugo-live.json (SUGO 120-minute endurance, 2026-11-08; task_sugo_20261108_breakdown.md SG-1-5)
and tsukude-live.json (Autoland Tsukude track day, 2026-12-05; task_tsukude_20261205_breakdown.md
TS-5-2). The screens are the same but for the title, where the map looks and the race length.

  python build_sugo_dashboard.py      -> writes <uid>.json for every course next to this file

A new course is one more entry in COURSES and one more line in vehicles.SCREENS.

The eco-run dashboard (ecorun-live.json) is about a time limit and average speeds; an endurance
at a circuit is about lap times and keeping the engine alive, so this one is laid out anew and
the eco-run one is left as it is:

  top     the timing sheet (laps.html: every lap as it comes, with its highest oil and water
          temperatures and speed, the race time and the temperatures with the team's limits)
          beside the map, fixed on the whole circuit. Both pushed by live_bridge.py and run
          on the browser's clock, as the eco-run clock (the pit's link at Motegi made polled
          panels ~30 s late).
  middle  G-G with this lap's points and the one before (gg.html ?lap=1), the oil and water
          temperatures over the last 30 minutes (polled; 15 s steps keep it small on the
          pit's phone), GNSS satellites and how late the data reaches the server.
  brake   the brake pressure with the speed over the last 2 minutes (2026-12-18, user: "put the
          brake pressure on the pit's Grafana too"), every row the logger sends (about 10 a second).
  bottom  collapsed (no queries until opened): speed and revs over time, every channel.

The vehicle list is the NCEC's rooms only (vehicles.py, 2026-11-04): the roadster is its own
vehicle, not the eco-run car whose logger it borrows.

The limits are the driver dash's (RaceCapture-UNOQ/configure_sugo_dashboard.py) from
ncec-roadster track/thermal-limits.md, provisional: when t960 changes them, change OIL/WATER
here and there.
"""
import json
from pathlib import Path

import vehicles
from build_dashboard import VM, ROOM, last, pos, stat, target

HERE = Path(__file__).parent
LIVE = HERE / 'ecorun-live.json'
OIL = (110, 120, 130)     # caution, start cooling, pit in (°C)
WATER = (100, 110, 120)
G_MAX = 1.25
# center/zoom show the whole circuit. race_min is the race length the timing sheet counts "残り"
# down from; 0 for a track day, which has no race (laps.html hides "残り").
COURSES = [
    # OpenStreetMap ways 107580358/107580877/107581644/107581031, 1.08 x 0.53 km
    {'uid': 'sugo-live', 'title': 'SUGO 120分耐久 Live', 'tag': 'sugo', 'race_min': 120,
     'center': (38.14042, 140.77666), 'zoom': 15.75},
    # OpenStreetMap way 87329052, 0.11 x 0.20 km (docs/research/tsukude_course_20261119.md)
    {'uid': 'tsukude-live', 'title': 'オートランド作手 Live', 'tag': 'tsukude', 'race_min': 0,
     'center': (35.03292, 137.46855), 'zoom': 17.25},
]


def frame(src):
    return {'mode': 'html', 'content': f'<iframe src="{src}" style="width:100%;height:100%;border:0;display:block"></iframe>'}


def csv(values):
    return ','.join(str(v) for v in values)


def temperatures(at):
    """Oil and water over the dashboard's 30 minutes, dashed lines at the oil limits."""
    steps = [{'color': 'green', 'value': None}] + [{'color': c, 'value': v} for c, v in zip(('yellow', 'orange', 'red'), OIL)]
    return {
        'type': 'timeseries', 'title': '油温・水温（30分）', 'gridPos': at, 'datasource': VM,
        'interval': '15s',   # one point per 15 s: ~120 per line, small on the pit's phone
        'description': f'点線は油温の注意{OIL[0]}℃・クーリング開始{OIL[1]}℃・ピットイン{OIL[2]}℃'
                       f'（水温はそれぞれ10℃下：{WATER[0]}・{WATER[1]}・{WATER[2]}℃）。問い合わせ方式なので回線が遅いと遅れる',
        # The key-off jump of the Defi oil temperature is left out (2026-12-19): as the ignition goes off it reads
        # high for about a second (115-156 °C at Fuji, 173-177 °C the night before). The logger records it (a real
        # overheat must reach the log, EcoCapture-Web/models.py NTC_VALID_C); this view drops a point more than
        # 20 °C above the lowest of the 30 s up to it, which no oil does. 30 s, not one step: after the jump the
        # values stop (key off), and at this panel's 15 s a shorter window had nothing to compare with. Tried on
        # 2026-12-19's rows: the five key-off points went, none while driving.
        'targets': [target(f'{OIL_SHOWN}', 'A', '油温', instant=False),
                    target(f'ecorun_WaterTemp{{{ROOM}}}', 'B', '水温', instant=False)],
        # soft limits: 60-140 at least, wider when the oil is still cold before the start (a hard
        # 60 hid the 5B demo's 54 °C oil, 2026-11-04)
        'fieldConfig': {'defaults': {'unit': 'celsius', 'decimals': 0,
                                     'thresholds': {'mode': 'absolute', 'steps': steps},
                                     'custom': {'axisSoftMin': 60, 'axisSoftMax': 140,
                                                'thresholdsStyle': {'mode': 'dashed'}, 'lineWidth': 2,
                                                'spanNulls': 60000, 'showPoints': 'never'}},
                        'overrides': [
                            {'matcher': {'id': 'byName', 'options': '油温'},
                             'properties': [{'id': 'color', 'value': {'mode': 'fixed', 'fixedColor': 'orange'}}]},
                            {'matcher': {'id': 'byName', 'options': '水温'},
                             'properties': [{'id': 'color', 'value': {'mode': 'fixed', 'fixedColor': 'blue'}}]}]},
        'options': {'legend': {'displayMode': 'list', 'placement': 'bottom'}, 'tooltip': {'mode': 'multi'}},
    }


OIL_Q = 'ecorun_OilTemp{' + ROOM + '}'
OIL_SHOWN = f'{OIL_Q} unless ({OIL_Q} - min_over_time({OIL_Q}[30s]) > 20)'
BRAKE_TOP = 138   # bar: the sensor's top (AiM 0-2000 psi), as the video gauge (tools/video_hud/hud.ini)


def brake(at):
    """Brake pressure and speed over the last 2 minutes, one line each (speed on the right axis).
    The logger records it at 100 Hz; LTE carries about 10 rows a second, so a short stab can read low."""
    return {
        'type': 'timeseries', 'title': 'ブレーキ圧・速度（2分）', 'gridPos': at, 'datasource': VM,
        'timeFrom': '2m', 'hideTimeOverride': True,
        'interval': '200ms', 'maxDataPoints': 600,   # ~10 rows a second arrive; 600 points over 2 minutes
        'description': f'ブレーキ圧（bar、左の目盛り）と速度（km/h、右の目盛り）の直近2分。'
                       f'ロガーは1秒に100回記録しているが、LTEで届くのは約1秒に10回なので、短く強く踏んだときの最大は低めに出る。'
                       f'センサーの上限は約{BRAKE_TOP} bar（超えた間は上限に張り付く）。問い合わせ方式なので回線が遅いと遅れる',
        'targets': [target(f'ecorun_BrakePress{{{ROOM}}}', 'A', 'ブレーキ圧', instant=False),
                    target(f'ecorun_Speed{{{ROOM}}}', 'B', '速度', instant=False)],
        # spanNulls 3 s: rows come in bursts every 0.5-1 s, and 1 s broke the speed line into dashes
        'fieldConfig': {'defaults': {'custom': {'lineWidth': 2, 'showPoints': 'never', 'spanNulls': 3000,
                                                'fillOpacity': 0}},
                        'overrides': [
                            {'matcher': {'id': 'byName', 'options': 'ブレーキ圧'}, 'properties': [
                                # 'pressurebar' turned a released -0.03 bar into "-30 mbar"
                                {'id': 'unit', 'value': 'suffix: bar'}, {'id': 'decimals', 'value': 0},
                                {'id': 'min', 'value': 0}, {'id': 'custom.axisSoftMax', 'value': 40},
                                {'id': 'custom.fillOpacity', 'value': 25},
                                {'id': 'color', 'value': {'mode': 'fixed', 'fixedColor': 'red'}}]},
                            {'matcher': {'id': 'byName', 'options': '速度'}, 'properties': [
                                {'id': 'unit', 'value': 'velocitykmh'}, {'id': 'decimals', 'value': 0},
                                {'id': 'min', 'value': 0}, {'id': 'custom.axisPlacement', 'value': 'right'},
                                {'id': 'custom.lineWidth', 'value': 1},
                                {'id': 'color', 'value': {'mode': 'fixed', 'fixedColor': 'text'}}]}]},
        'options': {'legend': {'displayMode': 'list', 'placement': 'bottom', 'calcs': ['lastNotNull', 'max']},
                    'tooltip': {'mode': 'multi'}},
    }


def gps(at):
    """Satellites and the receiver's horizontal accuracy as ±m, one above the other (2026-11-04,
    user: the count alone says little). GPSAcc is added to the Podium rows by podium.py itself."""
    # "or on() vector(-1)": with no data a stat panel shows one bare "—" and neither name, which
    # looked as if nothing had changed (2026-11-04); -1 is mapped back to "—" under each name.
    # on() is needed: without it the -1 came as well when there was data (its labels differ).
    p = stat('GPS', [target(f"{last('GPSSats')} or on() vector(-1)", 'A', '衛星数'),
                     target(f"{last('GPSAcc')} or on() vector(-1)", 'B', '位置の誤差（m）')], at,
             color_mode='value',
             description='衛星数と、受信機が自分で見積もった水平方向の位置の誤差（±m、小さいほど良い）。'
                         'Ver.2の受信機（MAX-M10M）は10/25のもてぎで±0.1〜0.3mと出ていて、カタログの精度（約1.5m）より'
                         '楽観的。値そのものより、急に大きくなったら受信が悪くなったと見る（屋内では±96m）。'
                         'ラップの判定のライン幅50mに対しては数mでも十分。LTEで約1秒に1回')
    p['fieldConfig']['overrides'] = [
        {'matcher': {'id': 'byName', 'options': '衛星数'}, 'properties': [
            {'id': 'decimals', 'value': 0},
            {'id': 'thresholds', 'value': {'mode': 'absolute', 'steps': [
                {'color': 'red', 'value': None}, {'color': 'orange', 'value': 6}, {'color': 'green', 'value': 10}]}}]},
        {'matcher': {'id': 'byName', 'options': '位置の誤差（m）'}, 'properties': [
            {'id': 'unit', 'value': 'prefix:±'}, {'id': 'decimals', 'value': 1},
            {'id': 'thresholds', 'value': {'mode': 'absolute', 'steps': [   # as ecorun-live's GNSS精度
                {'color': 'green', 'value': None}, {'color': 'orange', 'value': 3}, {'color': 'red', 'value': 8}]}}]},
    ]
    p['fieldConfig']['defaults']['color'] = {'mode': 'thresholds'}
    p['fieldConfig']['defaults']['mappings'] = [{'type': 'value', 'options': {'-1': {'text': '—', 'color': 'text', 'index': 0}}}]
    p['options']['orientation'] = 'vertical'   # stacked in the narrow panel
    return p


def build(live, course):
    race_min = course['race_min']
    clock = (f'経過・残りは、ラップのリセット後に最初にコントロールラインを通ってから{race_min}分で数える。' if race_min
             else '経過は、ラップのリセット後に最初にコントロールラインを通ってから数える。')
    every = live['panels'] + [q for p in live['panels'] for q in p.get('panels', [])]
    table = next(p for p in every if p['type'] == 'table' and '__name__=~' in json.dumps(p))

    laps_src = (f'/live/laps?room=$room&race_min={race_min}&oil={csv(OIL)}&water={csv(WATER)}')
    lat, lon = course['center']
    map_src = f"/live/map?room=$room&zoom={course['zoom']}&follow=0&center={lat},{lon}"
    panels = [
        {'type': 'text', 'title': 'ラップタイム（この端末の時計で進む）', 'gridPos': pos(0, 0, 13, 11),
         'description': '周ごとのラップタイム（新しい周が上）。ベストは紫、ベストより1割以上遅い周（ピット・給油・黄旗など）は灰色。'
                        '油温・水温・最高速はその周に届いた値の最大（LTEで約1秒に1回なので、最高速は数km/h低く出ることがある）。'
                        '「通信切れ」はその周の通過が届かなかった周（ロガーは記録している）。'
                        f'{clock}'
                        f'油温{OIL[0]}℃で黄（注意）・{OIL[1]}℃でオレンジ（クーリング開始）・{OIL[2]}℃で赤（ピットイン）、'
                        f'水温は{WATER[0]}・{WATER[1]}・{WATER[2]}℃',
         'options': frame(laps_src)},
        {'type': 'text', 'title': '', 'transparent': True, 'gridPos': pos(13, 0, 11, 11),
         'description': 'コース全体を表示（ドラッグ・拡大で動かせる。「追従する」で車を追いかける）',
         'options': {'mode': 'html', 'content': f'<iframe allow="geolocation" src="{map_src}" '
                                                'style="width:100%;height:100%;border:0;display:block"></iframe>'}},
        {'type': 'text', 'title': 'G（この周の点・灰色は前の周）', 'gridPos': pos(0, 11, 8, 5),
         'description': '前後・左右の加速度。下が加速・上が減速。この周に届いた点を全部残す（灰色は前の周）。'
                        'LTEで約1秒に1回なので、短いピークは拾えず最大は低めに出る',
         'options': frame(f'/live/gg?room=$room&lap=1&max={G_MAX}')},
        temperatures(pos(8, 11, 10, 5)),
        gps(pos(18, 11, 3, 5)),
        stat('サーバー到着までの遅れ', [target(f'time() - timestamp(ecorun_Interval{{{ROOM}}})')], pos(21, 11, 3, 5),
             unit='s', decimals=1,
             thresholds=[{'color': 'green', 'value': None}, {'color': 'orange', 'value': 3}, {'color': 'red', 'value': 10}],
             color_mode='background', no_value='受信なし',
             description='ロガーが測った時刻（GNSS）から、そのデータがサーバーに届くまでの秒数。'
                         'この画面の回線の遅れは含まない（そちらはラップタイムの一番下）'),
        brake(pos(0, 16, 24, 5)),
    ]
    detail = [
        {'type': 'timeseries', 'title': '速度・回転数（30分）', 'gridPos': pos(0, 22, 24, 7), 'datasource': VM, 'interval': '5s',
         'targets': [target(f'ecorun_Speed{{{ROOM}}}', 'A', '速度', instant=False),
                     target(f'ecorun_RPM{{{ROOM}}}', 'B', '回転数', instant=False)],
         'fieldConfig': {'defaults': {'custom': {'lineWidth': 1, 'showPoints': 'never', 'spanNulls': 60000}},
                         'overrides': [{'matcher': {'id': 'byName', 'options': '回転数'}, 'properties': [
                             {'id': 'custom.axisPlacement', 'value': 'right'}, {'id': 'unit', 'value': 'rotrpm'}]},
                             {'matcher': {'id': 'byName', 'options': '速度'}, 'properties': [
                                 {'id': 'unit', 'value': 'velocitykmh'}]}]},
         'options': {'legend': {'displayMode': 'list', 'placement': 'bottom'}, 'tooltip': {'mode': 'multi'}}},
        dict(table, title='全チャンネル（最新）', gridPos=pos(0, 29, 24, 7)),
    ]
    panels.append({'type': 'row', 'title': '詳細（速度・回転数の推移・全チャンネル）　開くと通信量が増えます',
                   'collapsed': True, 'gridPos': pos(0, 21, 24, 1), 'panels': detail})
    for n, p in enumerate(panels + detail, 1):
        p['id'] = n
    return {
        'uid': course['uid'], 'title': course['title'], 'tags': ['ecorun', course['tag']],
        'timezone': 'browser', 'editable': False, 'graphTooltip': 1,
        'time': {'from': 'now-30m', 'to': 'now'},
        # 10 s: the polled panels here change slowly; the laps, map and G are pushed.
        'refresh': '10s', 'timepicker': live.get('timepicker', {}),
        'schemaVersion': live.get('schemaVersion', 39),
        # The NCEC's own rooms only (vehicles.py), not the eco-run cars'
        'templating': {'list': [vehicles.sugo_variable()]},
        'links': vehicles.links(course['uid']),
        'panels': panels,
    }


if __name__ == '__main__':
    live = json.loads(LIVE.read_text(encoding='utf-8'))
    for course in COURSES:
        out = HERE / f"{course['uid']}.json"
        out.write_text(json.dumps(build(live.get('dashboard', live), course), ensure_ascii=False, indent=2) + '\n',
                       encoding='utf-8')
        print(f'wrote {out}')
