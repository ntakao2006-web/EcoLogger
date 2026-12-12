#!/usr/bin/env python3
"""ラップの線の通過の見本（lap_crossings.json）を作る・確かめる（RF-2-1、2026-12-13）。

    python tools/dev/parity/make_lap_crossings.py           # 見本を書き直す
    python tools/dev/parity/make_lap_crossings.py --check   # いまの lap.py の答えと見本が同じか（違えば 1 で終わる）

線の通過は3か所に別々に書いてある。同じ見本（場面ごとの測位の点）を3つの試験が読み、自分の答えが見本と同じかを見る。
  lap.py          本体の Linux（EcoCapture-Web/test_lap.py の LapParityTest）
  export_session  PC の書き出し（tools/analysis_export/test_export_session.py の LapParityTest）
  LapTimer.kt     スマホ（android-logger/app/src/test/.../LapParityTest.kt）

見本の答えは lap.py に計算させる（この道具は標準ライブラリと lap.py だけを読む。lap.py は pydantic が要る）。
ほかの2つは、ふだんは lap.py と同じ答えを期待し、わざと違う所だけ場面ごとに期待を書き換えて理由を添える（OVERRIDES）。
書き換えた期待は lap.py では計算できないので、ここに手で書く（形から答えが決まるように場面を作ってある）。
製品のコードは変えない：違いが見つかったら、ここに期待と理由を書き足す。

座標は作りもの（緯度35.0・経度137.0の架空の点のまわり）。時刻は BASE_UTC_MS からのミリ秒。
"""
import argparse
import json
import math
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE / 'lap_crossings.json'
sys.path.insert(0, str(ROOT / 'EcoCapture-Web'))
import lap  # noqa: E402

BASE_UTC_MS = 1799539200000          # 2027-01-10T00:00:00Z（作りもの。1000の倍数＝偶数なので、半ミリ秒の丸めの向きが決まる）
LAT0, LON0 = 35.0, 137.0             # 架空の点
GPS_EPOCH_MS = 315964800000
LEAP_MS = 18000
DEFAULT_HACC = 0.5                   # ふつうの点の精度（m）。LapTimer.kt はこれを線の幅に足す（slack）
M_PER_DEG = lap.EARTH_M_PER_DEG


# ---------------------------------------------------------------- 点を作る
def point(north, east):
    return (LAT0 + north / M_PER_DEG, LON0 + east / (M_PER_DEG * math.cos(math.radians(LAT0))))


def fix(t, north, east, hacc=DEFAULT_HACC, kmh=None, yaw=None):
    lat, lon = point(north, east)
    return [t, lat, lon, hacc, kmh, yaw]


def place(heading, dist, side):
    h = math.radians(heading)
    # 進む向き (sin h, cos h)（東, 北）、その右 (cos h, −sin h)
    east = dist * math.sin(h) + side * math.cos(h)
    north = dist * math.cos(h) - side * math.sin(h)
    return north, east


def pass_fixes(cross_ms, heading=0.0, side=0.0, mps=10.0, before=300, after=400, far=True, skip=(), rough=(), hacc=DEFAULT_HACC):
    """heading の向きに mps で走り、線の中心から右へ side の所を cross_ms に越える。点は100msの格子
    （cross_ms−before〜cross_ms+after）。far：その0.7秒前に200m手前の点（線から幅より遠い＝もう一度数えられる状態に戻る）。
    skip の時刻の点は出さない。rough の時刻の点は精度30m・横へ30mずれた粗い点にする"""
    out = []
    t0 = (cross_ms - before) // 100 * 100
    if far:
        n, e = place(heading, -200.0, side)
        out.append(fix(t0 - 700, n, e, hacc, mps * 3.6, heading))
    for t in range(t0, cross_ms + after + 1, 100):
        if t in skip:
            continue
        d = mps * (t - cross_ms) / 1000
        if t in rough:
            n, e = place(heading, d, side + 30.0)
            out.append(fix(t, n, e, 30.0, mps * 3.6, heading))
        else:
            n, e = place(heading, d, side)
            out.append(fix(t, n, e, hacc, mps * 3.6, heading))
    return out


def far_away(t, north=200.0, east=0.0):
    return fix(t, north, east, kmh=36.0, yaw=0.0)


# ---------------------------------------------------------------- 場面
def cases():
    c = []
    line = {'bearing': 0.0, 'width_m': 20.0}

    c.append(dict(id='oblique_interpolated', title='向きのある線（37度）を3回越える。越えた時刻は前後の点の補間、中心から右へ+4m・左へ3m・中心',
                  line={'bearing': 37.0, 'width_m': 20.0}, min_lap_s=10,
                  fixes=pass_fixes(10_050, 37.0, 4.0) + pass_fixes(52_350, 37.0, -3.0) + pass_fixes(93_125, 37.0, 0.0)))

    c.append(dict(id='reverse_direction', title='逆向き（南へ）に越えても数えない。そのあと前向きに越えた所から始まる',
                  line=line, min_lap_s=10,
                  fixes=pass_fixes(10_050, 180.0) + pass_fixes(60_050, 0.0)))

    c.append(dict(id='outside_width', title='幅20mの線の中心から12m横は数えない。9.5m・9.9m横は数える',
                  line=line, min_lap_s=10,
                  fixes=pass_fixes(10_050, 0.0, 12.0) + pass_fixes(50_050, 0.0, 9.5) + pass_fixes(90_050, 0.0, -9.9)))

    c.append(dict(id='edge_within_accuracy', title='中心から10.3m横（幅20mの外、精度0.5m）。lap.py・export は数えず、LapTimer.kt は精度を幅に足すので数える',
                  line=line, min_lap_s=10,
                  fixes=pass_fixes(10_050) + pass_fixes(50_050, 0.0, 10.3) + pass_fixes(90_050)))

    jitter = []
    for k in range(100):                                      # 越えた1秒後から10秒、線の上で±0.3mを行き来する
        t = 11_100 + k * 100
        jitter.append(fix(t, 0.3 if k % 2 else -0.3, 0.0, kmh=0.0, yaw=0.0))
    c.append(dict(id='jitter_rearm', title='越えたあと線の上で止まり、測位が±0.3mを行き来する（前向きに越えた形が50回）。幅より遠くへ離れるまで数えない',
                  line=line, min_lap_s=10,
                  fixes=pass_fixes(10_050) + jitter + [far_away(22_000)] + pass_fixes(50_050)))

    gap = [fix(-1000 + 50_000, -200.0, 0.0, kmh=36.0, yaw=0.0), fix(49_400, -6.0, 0.0, kmh=36.0, yaw=0.0),
           fix(50_600, 6.0, 0.0, kmh=36.0, yaw=0.0), fix(50_700, 7.0, 0.0, kmh=36.0, yaw=0.0)]
    c.append(dict(id='gap_over_1s', title='越えた所の前後の点が1.2秒離れている。lap.py・export は数えない（1秒まで）。LapTimer.kt は10秒までつなぐので数える',
                  line=line, min_lap_s=10,
                  fixes=pass_fixes(10_050) + gap + pass_fixes(90_050)))

    gap1 = [fix(49_000, -200.0, 0.0, kmh=36.0, yaw=0.0), fix(49_500, -5.0, 0.0, kmh=36.0, yaw=0.0),
            fix(50_500, 5.0, 0.0, kmh=36.0, yaw=0.0), fix(50_600, 6.0, 0.0, kmh=36.0, yaw=0.0)]
    c.append(dict(id='gap_exactly_1s', title='越えた所の前後の点がちょうど1.000秒離れている（1秒は「つながっている」側）',
                  line=line, min_lap_s=10,
                  fixes=pass_fixes(10_050) + gap1 + pass_fixes(90_050)))

    c.append(dict(id='rough_fix_between', title='越える直前の1点だけ粗い（精度30m）。lap.py は前の点を捨てるので数えない。export・LapTimer.kt は粗い点を飛ばして前後をつなぐので数える',
                  line=line, min_lap_s=10,
                  fixes=pass_fixes(10_050) + pass_fixes(50_050, rough=(50_000,)) + pass_fixes(90_050)))

    c.append(dict(id='rough_fixes_over_1s', title='越えた所のまわり1.5秒ぶんの点が粗い。lap.py・export は数えない。LapTimer.kt は10秒までつなぐので数える',
                  line=line, min_lap_s=10,
                  fixes=pass_fixes(10_050)
                  + pass_fixes(50_050, before=1200, after=1200, rough=tuple(range(49_300, 50_801, 100)))
                  + pass_fixes(90_050)))

    c.append(dict(id='shorter_than_min_lap', title='最短ラップ（10秒）未満の通過（8秒）は周を終えず、その周が続く。export の split_laps はそこで分ける',
                  line=line, min_lap_s=10,
                  fixes=pass_fixes(10_050) + pass_fixes(18_050) + pass_fixes(50_050)))

    c.append(dict(id='longer_than_max_lap', title='最長ラップ（60秒）を超えた周は数えず、そこから周をやり直す',
                  line=line, min_lap_s=10, max_lap_s=60,
                  fixes=pass_fixes(10_050) + pass_fixes(50_050) + pass_fixes(150_050) + pass_fixes(190_050)))

    c.append(dict(id='missed_control_line', title='30秒の周が2つのあと、60秒の周（途中の線を見落とした形）。LapTimer.kt はふつうの周の1.6倍以上を2周に分ける',
                  line=line, min_lap_s=10,
                  fixes=pass_fixes(10_050) + pass_fixes(40_050) + pass_fixes(70_050) + pass_fixes(130_050)))

    c.append(dict(id='quiet_over_15min', title='40秒の周のあと、20分たって次の通過（1200秒の周）。LapTimer.kt は15分なにも無ければ別のレースとして始め直す',
                  line=line, min_lap_s=10,
                  fixes=pass_fixes(10_050) + pass_fixes(50_050) + pass_fixes(1_250_050)))

    eps = 2.0 ** -17                                              # 緯度で約0.85m。35.0±eps は2進で正確に表せ、線からの距離がちょうど逆向き
    half = [fix(9_000, -200.0, 0.0, kmh=36.0, yaw=0.0),
            [10_000, LAT0 - eps, LON0, DEFAULT_HACC, 36.0, 0.0],
            [10_101, LAT0 + eps, LON0, DEFAULT_HACC, 36.0, 0.0],
            fix(10_200, 1.8, 0.0, kmh=36.0, yaw=0.0)]
    c.append(dict(id='half_millisecond', title='越えた時刻がちょうど x.5 ms（10,000msと10,101msの真ん中）。lap.py は偶数へ丸め（10,050）、LapTimer.kt は上へ丸め（10,051）、export は丸めない',
                  line=line, min_lap_s=10, fixes=half))

    on = [fix(9_000, -200.0, 0.0, kmh=36.0, yaw=0.0), fix(9_900, -1.0, 0.0, kmh=36.0, yaw=0.0),
          [10_000, LAT0, LON0, DEFAULT_HACC, 36.0, 0.0], fix(10_100, 1.0, 0.0, kmh=36.0, yaw=0.0),
          fix(10_200, 2.0, 0.0, kmh=36.0, yaw=0.0)]
    c.append(dict(id='point_on_the_line', title='点がちょうど線の上（距離0）。その点の時刻で1回だけ数える（手前<0、先>=0）',
                  line=line, min_lap_s=10, fixes=on))

    geo = {'bearing': None, 'width_m': 30.0}
    c.append(dict(id='geofence_learns_heading', title='向きの無い線（半径15mの円）。出るときの進む向き（0度）を線の向きにし、越えた時刻は円の中の点から出す。次の周はその線で',
                  line=geo, min_lap_s=10,
                  fixes=pass_fixes(10_050, before=2500, after=2500) + pass_fixes(50_050)))

    stay = pass_fixes(10_050, before=2500, after=500)             # 10,550ms に線の先5m
    stop_from = 10_600
    stop = [fix(stop_from + k * 100, 5.0, 0.0, kmh=0.0, yaw=0.0) for k in range(650)]   # 65秒止まる（650点）
    leave = [fix(stop_from + 65_000 + k * 100, 5.0 + (k + 1), 0.0, kmh=36.0, yaw=0.0) for k in range(15)]   # 6m〜20m
    c.append(dict(id='geofence_long_stay', title='向きの無い線を越えたあと円の中で65秒（650点）止まってから出る。lap.py は円の中の点を1200まで、LapTimer.kt は600まで覚えるので、越えた所を忘れる',
                  line=geo, min_lap_s=10, fixes=stay + stop + leave,
                  _kt_keep=dict(stop_from=stop_from, stop_n=650, leave_inside=10)))
    return c


# ---------------------------------------------------------------- lap.py の答え
def sample(f):
    t, lat, lon, hacc, kmh, yaw = f
    utc = BASE_UTC_MS + t
    itow = (utc - GPS_EPOCH_MS + LEAP_MS) % 604_800_000
    values = {'Lat': lat, 'Lon': lon}
    if kmh is not None:
        values['GPSSpeed'] = kmh
    if yaw is not None:
        values['Yaw'] = yaw
    return {'values': values, 'gnss_utc': datetime.fromtimestamp(utc // 1000, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'gnss_itow_ms': itow, 'gnss_hacc_m': hacc}


def pairwise(case):
    """lap.py の crossing_point を、粗い点（>25m）を落とした隣どうし（0<空き<=1秒）に当てた答え（export_session の数え方）。
    (丸めない時刻, line_crossing の丸めた時刻) の一覧。向きの無い線は None"""
    ln = case['line']
    if ln['bearing'] is None:
        return None
    usable = [f for f in case['fixes'] if f[3] is None or f[3] <= lap.MAX_HACC_M]
    out = []
    for p, q in zip(usable, usable[1:]):
        if not 0 < q[0] - p[0] <= lap.MAX_FIX_GAP_MS:
            continue
        a = (BASE_UTC_MS + p[0], *lap.offset_m(LAT0, LON0, p[1], p[2]))
        b = (BASE_UTC_MS + q[0], *lap.offset_m(LAT0, LON0, q[1], q[2]))
        hit = lap.crossing_point(ln['bearing'], a, b)
        if hit is None or abs(hit[1]) > ln['width_m'] / 2:
            continue
        exact = a[0] + (b[0] - a[0]) * hit[0] - BASE_UTC_MS
        out.append((round(exact, 4), lap.line_crossing(ln['bearing'], ln['width_m'] / 2, a, b) - BASE_UTC_MS))
    return out


def run_lap_py(case):
    rel = lambda v: None if v is None else v - BASE_UTC_MS
    with tempfile.TemporaryDirectory() as tmp:
        timer = lap.LapTimer(tmp)
        ln = case['line']
        timer.configure(lap.LapLine(enabled=True, lat=LAT0, lon=LON0, bearing=ln['bearing'], width_m=ln['width_m'],
                                    min_lap_s=case['min_lap_s'], max_lap_s=case.get('max_lap_s', 3600)))
        for f in case['fixes']:
            timer.update(sample(f))
        s = timer.state
        return {'passes_ms': [rel(p['utc_ms']) for p in s['passes']],
                'count': s['count'], 'laps_s': [x['s'] for x in s['laps']],
                'race_start_ms': rel(s['race_start_ms']), 'lap_start_ms': rel(s['lap_start_ms']),
                'bearing': timer.line.bearing}


# ---------------------------------------------------------------- わざと違う所（lap.py では計算できない期待）
HACC = 'lap.py は粗い測位（精度>25m）が来ると前の点を捨てる（その点をまたいだ通過は数えない）。'
GAP_KT = 'LapTimer.kt は隣の点が10秒（MAX_FIX_GAP_MS 10_000）まで離れていてもつなぐ。lap.py・export は1秒まで。'
OVERRIDES = {
    'edge_within_accuracy': {
        'LapTimer.kt': dict(why='LapTimer.kt は線の半幅に測位の精度（ここでは0.5m、上限25m）を足す（slack）。10.3m横は 10+0.5=10.5m の内側',
                            laps_s=[40.0, 40.0], count=2, race_start_ms=10_050, lap_start_ms=90_050),
    },
    'jitter_rearm': {
        'export_session.py': dict(why='export の line_crossings は向きと幅だけを見て、もう一度数えられる状態に戻る決まり（Watch の再武装）を持たない。'
                                      '線の上のふらつきを全部返す。周を分ける split_laps のほうが「幅より遠くへ離れてから」を見るので、そちらは同じ',
                                  crossings='pairwise'),
    },
    'gap_over_1s': {
        'LapTimer.kt': dict(why=GAP_KT, laps_s=[39.95, 40.05], count=2, race_start_ms=10_050, lap_start_ms=90_050),
    },
    'rough_fix_between': {
        'export_session.py': dict(why=HACC + 'export は粗い点を先に落としてから隣どうしをつなぐので、前後が1秒以内なら数える',
                                  crossings='pairwise', split='pairwise'),
        'LapTimer.kt': dict(why=HACC + 'LapTimer.kt は粗い点を飛ばし、前のよい点と次のよい点をつなぐ（10秒まで）',
                            laps_s=[40.0, 40.0], count=2, race_start_ms=10_050, lap_start_ms=90_050),
    },
    'rough_fixes_over_1s': {
        'LapTimer.kt': dict(why=HACC + GAP_KT + 'ここでは前後のよい点が1.7秒離れている',
                            laps_s=[40.0, 40.0], count=2, race_start_ms=10_050, lap_start_ms=90_050),
    },
    'missed_control_line': {
        'LapTimer.kt': dict(why='LapTimer.kt は、それまでの周の中央値（予定の周の長さがあればそれ）の1.6倍以上の周を、線を見落とした k 周として等分する（MISSED_LAP_FACTOR）。lap.py・export は1周のまま',
                            laps_s=[30.0, 30.0, 30.0, 30.0], count=4, race_start_ms=10_050, lap_start_ms=130_050),
    },
    'quiet_over_15min': {
        'LapTimer.kt': dict(why='LapTimer.kt は、周の出来事が15分（STALE_MS）無かったあとの通過で、それまでの周を練習とみて捨て、新しいレースを始める。lap.py は最長ラップ（既定3600秒）までは1周に数える',
                            laps_s=[], count=0, race_start_ms=1_250_050, lap_start_ms=1_250_050),
    },
    'half_millisecond': {
        'LapTimer.kt': dict(why='丸め方の違い：lap.py は Python の round（ちょうど半分は偶数へ）、LapTimer.kt は roundToLong（ちょうど半分は上へ）。export は丸めない（10,050.5）',
                            race_start_ms=10_051, lap_start_ms=10_051),
    },
    'geofence_learns_heading': {
        'export_session.py': dict(skip='export は向きの無い線を扱わない（コースの線はいつも向きつき）。line_crossings に bearing=None を渡すと TypeError'),
    },
    'geofence_long_stay': {
        'export_session.py': dict(skip='export は向きの無い線を扱わない（コースの線はいつも向きつき）'),
        'LapTimer.kt': dict(why='向きの無い線の円の中で覚える点の数：LapTimer.kt の KEEP_INSIDE は600、lap.py は1200（10Hzで2分）。'
                                '600点では越えた所の2点が先に消え、出るときの向きの線を越えた所が見つからないので、残った点のうち中心にいちばん近い点'
                                '（止まっていた点のうち残った最初の点）の時刻になる', race_start='kt_keep_inside'),
    },
}


def kt_keep_inside(case):
    """geofence_long_stay の LapTimer.kt の答え：円の中の点を最後の600点だけ覚える。出る直前の600点は、
    止まった点の後ろの (600 − 円の中を出ていく点) 個と、円の中を出ていく点。いちばん中心に近いのは止まった点（5m）で、
    同じ距離なら最初のもの"""
    k = case['_kt_keep']
    first = k['stop_n'] - (600 - k['leave_inside'])
    return k['stop_from'] + first * 100


def build():
    out_cases = []
    for case in cases():
        py = run_lap_py(case)
        pw = pairwise(case)
        exact = None if pw is None else [e for e, _ in pw]
        rounded = None if pw is None else [r for _, r in pw]
        if pw is not None:
            # lap.py が数えた通過の、丸めない時刻（export の split_laps の期待に使う）
            passes_exact = []
            for p in py['passes_ms']:
                m = [e for e in exact if abs(e - p) <= 0.5]
                passes_exact.append(m[0] if m else None)
        over = OVERRIDES.get(case['id'], {})
        impl = {'lap.py': {**py, 'pairwise_ms': rounded}}

        ex = over.get('export_session.py', {})
        if 'skip' in ex:
            impl['export_session.py'] = {'skip': ex['skip']}
        else:
            crossings = exact if ex.get('crossings') == 'pairwise' else passes_exact
            if ex.get('crossings') != 'pairwise' and crossings != exact:
                # 上書きが無いのに export の数え方（隣どうし）と lap.py の通過が違う：違いをここに書き足すこと
                raise SystemExit(f'{case["id"]}: export_session の期待が lap.py と違う（{exact} と {passes_exact}）。OVERRIDES に書く')
            split = exact if ex.get('split') == 'pairwise' else passes_exact
            block = {'crossings_exact_ms': crossings, 'split_exact_ms': split if len(crossings) >= 2 else None}
            if 'why' in ex:
                block['differs'] = ex['why']
            impl['export_session.py'] = block

        kt = over.get('LapTimer.kt', {})
        if 'skip' in kt:
            impl['LapTimer.kt'] = {'skip': kt['skip']}
        else:
            block = {k: py[k] for k in ('count', 'laps_s', 'race_start_ms', 'lap_start_ms', 'bearing')}
            block.update({k: v for k, v in kt.items() if k in block})
            if kt.get('race_start') == 'kt_keep_inside':
                block['race_start_ms'] = block['lap_start_ms'] = kt_keep_inside(case)
            if 'why' in kt:
                block['differs'] = kt['why']
            impl['LapTimer.kt'] = block

        ln = case['line']
        out_cases.append({'id': case['id'], 'title': case['title'],
                          'line': {'lat': LAT0, 'lon': LON0, 'bearing': ln['bearing'], 'width_m': ln['width_m']},
                          'min_lap_s': case['min_lap_s'], 'max_lap_s': case.get('max_lap_s', 3600),
                          'expect': impl, 'fixes': case['fixes']})
    return {
        'about': 'ラップの線の通過の見本（RF-2-1）。作るのは tools/dev/parity/make_lap_crossings.py、説明は同じフォルダーの README.md。'
                 '座標は作りもの。時刻は base_utc_ms からのミリ秒。fixes は [t_ms, lat, lon, hacc_m, km/h, yaw]（null は無い値）。'
                 'expect は実装ごとの期待で、differs はわざと違う所の理由、skip はその実装では対象外',
        'base_utc_ms': BASE_UTC_MS,
        'cases': out_cases,
    }


def dump(data):
    """1点を1行にして、差分が読める形で書く"""
    lines = ['{']
    lines.append(f'  "about": {json.dumps(data["about"], ensure_ascii=False)},')
    lines.append(f'  "base_utc_ms": {data["base_utc_ms"]},')
    lines.append('  "cases": [')
    for i, c in enumerate(data['cases']):
        lines.append('    {')
        for key in ('id', 'title', 'line', 'min_lap_s', 'max_lap_s'):
            lines.append(f'      "{key}": {json.dumps(c[key], ensure_ascii=False)},')
        lines.append('      "expect": {')
        names = list(c['expect'])
        for j, name in enumerate(names):
            comma = ',' if j < len(names) - 1 else ''
            lines.append(f'        {json.dumps(name)}: {json.dumps(c["expect"][name], ensure_ascii=False)}{comma}')
        lines.append('      },')
        lines.append('      "fixes": [')
        for j, f in enumerate(c['fixes']):
            comma = ',' if j < len(c['fixes']) - 1 else ''
            lines.append(f'        {json.dumps(f)}{comma}')
        lines.append('      ]')
        lines.append('    }' + (',' if i < len(data['cases']) - 1 else ''))
    lines.append('  ]')
    lines.append('}')
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--check', action='store_true', help='見本を書かず、いまの答えと同じかだけ見る')
    args = ap.parse_args()
    text = dump(build())
    if args.check:
        old = OUT.read_text(encoding='utf-8') if OUT.exists() else ''
        if old == text:
            print(f'同じ：{OUT.relative_to(ROOT)}')
            return 0
        new_cases = {c['id']: c for c in json.loads(text)['cases']}
        old_cases = {c['id']: c for c in json.loads(old)['cases']} if old else {}
        for cid in sorted(set(new_cases) | set(old_cases)):
            if new_cases.get(cid) != old_cases.get(cid):
                print(f'違う：{cid}')
        print('見本といまの答えが違う。lap.py を変えたのなら、違いが意図どおりか確かめてから書き直す')
        return 1
    OUT.write_text(text, encoding='utf-8', newline='\n')
    print(f'書いた：{OUT.relative_to(ROOT)}（{len(json.loads(text)["cases"])}場面）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
