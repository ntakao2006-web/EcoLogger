#!/usr/bin/env python3
"""車載画面の計算の見本（circuit_dash.json）を作る・確かめる（RF-2-2、2026-12-13）。

    python tools/dev/parity/make_circuit_dash.py           # 見本を書き直す
    python tools/dev/parity/make_circuit_dash.py --check   # いまの dash_model.py の答えと見本が同じか（違えば 1 で終わる）

同じ車載画面の計算が2か所にある。同じ見本（場面ごとの入力）を2つの試験が読み、自分の答えが見本と同じかを見る。
  dash_model.py  本体の EcoCapture DASH（RaceCapture-UNOQ/test_dash_model.py の CircuitParityTest）
  Circuit.kt     スマホの「サーキット」の面（android-logger/app/src/test/.../CircuitParityTest.kt）

見本の答えは dash_model.py に計算させる（この道具は標準ライブラリと dash_model.py だけを読む）。
Circuit.kt は、ふだんは同じ答えを期待し、わざと違う所・食い違いだけ場面ごとに期待を書き換えて理由を添える（OVERRIDES）。
書き換えた期待は dash_model.py では計算できないので、ここに手で書く。製品のコードは変えない。

場面の種類（kind）：
  call      関数を1回ずつ呼ぶ（calls の1つずつに答えが1つ）
  steps     状態を持つもの（警告・ベスト比・ピットロードの速さ）に順に入れる（steps の1つずつに答えが1つ）
  model     DashModel.update / CircuitModel.update に1こまずつ入れ、check の付いたこまの画面を比べる
  tone      警告音の波形
  defaults  既定の設定値と定数
座標は作りもの（緯度35.0・経度137.0の架空の点のまわり）。時刻（t）は単調な秒。
"""
import argparse
import copy
import io
import json
import math
import sys
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE / 'circuit_dash.json'
sys.path.insert(0, str(ROOT / 'RaceCapture-UNOQ'))
import dash_model as dm  # noqa: E402

LAT0, LON0 = 35.0, 137.0       # 架空の点
WALL_UTC = '2027-01-10T00:00:00Z'  # 測位の時刻が無いときの壁時計（作りもの。JSTで09:00）
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

# frame の send（field.py の send_state の答え）を、dash_model.py の send_light が読む podium.py の status() に戻す形
PODIUM = {'ok': {'enabled': True, 'state': 'streaming', 'last_sent_age_ms': 200},
          'warn': {'enabled': True, 'state': 'connecting', 'last_sent_age_ms': None},
          'off': {'enabled': False, 'state': 'off', 'last_sent_age_ms': None}}

# model の場面で比べる画面の項目（dash_model の state の名前。Circuit.kt の CircuitState はそれぞれ同じ意味の項目）。
# lap_clock（今の周の時計をなめらかに進める）は dash_model.py にしか無いので比べない
KEYS = ['stale', 'stale_s', 'rpm', 'rpm_lit', 'rpm_mode', 'speed', 'speed_kind', 'lap_now', 'notice', 'notice_kind',
        'delta', 'delta_kind', 'delta_frac', 'last', 'last_note', 'last_note_kind', 'best', 'lap_no', 'elapsed', 'clock',
        'rec', 'video', 'video_kind', 'send', 'send_kind', 'gnss', 'oil_sensor', 'press_sensor', 'sensor', 'warn',
        'warn_flash', 'warns', 'batt', 'sound']

# CircuitConfig に同じ項目がある設定（dash_model の DEFAULTS の名前）
CONFIG_KEYS = ['oil_warn', 'water_warn', 'hold_on_s', 'hold_off_s', 'oil_press_warn', 'oil_press_min_rpm', 'press_hold_on_s',
               'flash_s', 'delta_full_scale_s', 'stale_s', 'video_warn_min', 'rpm_bar_start', 'shift_rpm', 'rpm_segments',
               'limit_rpm', 'pit_speed_limit_kmh', 'pit_speed_warn_kmh', 'pit_lane_max_kmh', 'batt_low_run_v', 'batt_low_off_v',
               'batt_high_v', 'batt_run_rpm', 'batt_hold_s']
CONSTANTS = {'STOPPED_KMH': dm.STOPPED_KMH, 'LR_MAX': dm.LR_MAX, 'LR_MATCH_M': dm.LR_MATCH_M, 'LR_EDGE_S': dm.LR_EDGE_S}
PY_ONLY = {
    'api': '本体の EcoCapture の住所。スマホは field.py の流れを受ける',
    'sound': '本体の音の出し先（ALSA）。スマホは AlarmTone を Android の警報の音で鳴らす',
    'send_stale_s': 'スマホは field.py が send_state で決めた "ok" / "warn" / "off" を受けるので、送信の古さを自分では見ない（field.py の SEND_STALE_S）',
    'lap_clock': 'dash_model.py は今の周の時計を lap_clock・lap_now でなめらかに進める（CLOCK_SNAP_S・CLOCK_NUDGE_S・CLOCK_RUN_S）。Circuit.kt に同じものは無く、届いた値のまま出す',
    'load_config': 'dash_model.py は設定のファイルを読む。スマホは oil_warn・water_warn だけを設定の画面から渡し（CircuitFeed.kt）、ほかは CircuitConfig の既定',
}


def point(north, east):
    return (LAT0 + north / 111320.0, LON0 + east / (111320.0 * math.cos(math.radians(LAT0))))


def on_circle(fraction, radius=200.0):
    a = 2 * math.pi * fraction
    return point(radius * math.sin(a), radius * math.cos(a))


# ---------------------------------------------------------------- 場面
def call(cid, title, fn, calls, config=None):
    return dict(id=cid, title=title, kind='call', fn=fn, config=config or {}, calls=calls)


def steps(cid, title, fn, rows, config=None, **extra):
    return dict(id=cid, title=title, kind='steps', fn=fn, config=config or {}, steps=rows, **extra)


def model(cid, title, rows, config=None):
    return dict(id=cid, title=title, kind='model', config=config or {}, wall_utc=WALL_UTC, steps=rows)


def fr(t, check=True, **frame):
    """model の1こま。frame の既定：つながっていて、記録中、架空の点にいる"""
    if frame.get('none'):
        return {'t': t, 'frame': None, 'check': check}
    f = {'connected': True, 'rec': True, 'lat': LAT0, 'lon': LON0}
    f.update(frame)
    return {'t': t, 'frame': {k: v for k, v in f.items()}, 'check': check}


def cases():
    c = []
    # ---- 表示の形
    c.append(call('fmt_lap', '周の時間の表示（切り捨て、1e-6 の余裕）', 'fmt_lap',
                  [[None, 2], [-0.01, 2], [0.0, 2], [112.339, 2], [112.3449, 2], [59.999, 2], [59.9999999, 2], [3600.5, 2],
                   [72.35, 1], [72.39, 1], [0.05, 1], [0.0999999, 1]]))
    c.append(call('fmt_hms', 'レースの経過（時:分:秒、切り捨て）', 'fmt_hms',
                  [[None], [-1.0], [0.0], [59.9], [3599.99], [4530.0], [36000.0]]))
    c.append(call('fmt_signed', '差の表示（+/−、10秒から小数1けた、100秒から整数。0.005未満は0.00）。ちょうど半分・半分の近くは入れない', 'fmt_signed',
                  [[None], [0.0], [0.004999], [-0.004], [0.005], [-0.005], [0.41], [-0.84], [0.135], [9.994], [9.999],
                   [10.0], [38.44], [-38.46], [99.94], [99.96], [100.0], [123.4], [-1234.4]]))
    c.append(call('fmt_signed_half', '差の表示の丸め：ちょうど半分（0.125・0.625・12.25・122.5）と、2進で半分の少し下（0.015・1.005・2.675・9.995）', 'fmt_signed',
                  [[0.125], [0.625], [-0.125], [12.25], [122.5], [0.015], [-0.015], [1.005], [2.675], [9.995]]))
    c.append(call('parse_utc', '測位の時刻（Z・小数・+09:00・時差なし＝UTC・空・壊れた値）。答えは1970年からのミリ秒', 'parse_utc',
                  [['2027-01-10T03:04:05Z'], ['2027-01-10T03:04:05.123Z'], ['2027-01-10T12:04:05+09:00'],
                   ['2027-01-10T03:04:05'], [''], [None], ['garbage'], ['2027-13-01T00:00:00Z']]))
    c.append(call('parse_utc_forms', '時刻の形：日付と時刻の間が空白・日付だけ', 'parse_utc',
                  [['2027-01-10 03:04:05Z'], ['2027-01-10']]))

    # ---- 回転数のバー
    c.append(call('segment_colours', 'バーのコマの色（緑40%・黄30%・赤30%）', 'segment_colours', [[3], [10], [20], [30], [40], [60]]))
    c.append(call('segment_colours_half', 'バーのコマの色：黄が n×0.3 でちょうど x.5（15・35・55コマ）', 'segment_colours', [[15], [35], [55]]))
    c.append(call('segment_colours_below_3', 'バーのコマの色：3コマ未満を渡したとき', 'segment_colours', [[1], [2]]))
    c.append(call('rpm_bar', '回転数のバー（既定：4000から、7500で全部点滅、7950で数字も反転、40コマ）', 'rpm_bar',
                  [[None], [0.0], [3999.9], [4000.0], [4087.4], [4087.5], [5750.0], [7412.4], [7412.5], [7499.99], [7500.0],
                   [7949.0], [7950.0], [9000.0]]))
    c.append(call('rpm_bar_custom', '回転数のバー（10コマ、5000から、7700・8000）', 'rpm_bar',
                  [[4999.0], [5000.0], [5269.9], [5270.0], [7699.0], [7700.0], [8000.0]],
                  config={'rpm_segments': 10, 'rpm_bar_start': 5000, 'shift_rpm': 7700, 'limit_rpm': 8000}))
    c.append(call('rpm_bar_degenerate', '回転数のバー（始まり＝点滅の回転数、2コマ→3コマ）', 'rpm_bar',
                  [[4999.0], [5000.0], [6000.0]],
                  config={'rpm_segments': 2, 'rpm_bar_start': 5000, 'shift_rpm': 5000, 'limit_rpm': 6000}))

    # ---- 油圧の線・電圧・センサーの灯・送信の灯
    c.append(call('press_limit', '油圧の線（既定：1500で100kPa、3000で200kPa、1500未満は見ない）', 'press_limit',
                  [[None], [1499.0], [1500.0], [2250.0], [3000.0], [6000.0]]))
    c.append(call('press_limit_unsorted', '油圧の線（点が回転数の順に並んでいない設定）', 'press_limit',
                  [[1500.0], [3500.0], [5000.0]],
                  config={'oil_press_warn': [[4000, 250], [1500, 100], [3000, 200]]}))
    c.append(call('press_limit_empty', '油圧の線（点が無い設定）', 'press_limit', [[2000.0]], config={'oil_press_warn': []}))
    c.append(call('press_limit_duplicate_rpm', '油圧の線（同じ回転数の点が2つある設定）', 'press_limit',
                  [[1800.0], [2000.0], [2500.0]], config={'oil_press_warn': [[2000, 200], [2000, 100]]}))
    c.append(call('batt_bad', '電圧の範囲（回っている：12.8V未満、止まっている：12.0V未満、15.0V超え。回っている＝500rpm以上）', 'batt_bad',
                  [[None, 3000.0], [13.7, 3000.0], [12.8, 3000.0], [12.79, 3000.0], [12.5, 0.0], [12.5, None], [12.5, 499.9],
                   [12.5, 500.0], [12.0, 0.0], [11.99, 0.0], [15.0, 3000.0], [15.01, 0.0]]))
    c.append(call('sensor_light', '油温・油圧のセンサーの灯（油圧が一度も来ていない＝None）', 'sensor_light',
                  [[True, None], [False, None], [True, True], [True, False], [False, True], [False, False]]))
    c.append(call('send_light', '送信の灯。dash_model.py は podium.py の status() を、Circuit.kt は field.py の send_state の答え（send）を受ける', 'send_light',
                  [{'podium': None, 'send': None},
                   {'podium': {'enabled': False, 'state': 'streaming', 'last_sent_age_ms': 100}, 'send': 'off'},
                   {'podium': {'state': 'off'}, 'send': 'off'},
                   {'podium': {'enabled': True, 'state': 'streaming', 'last_sent_age_ms': 5000}, 'send': 'ok'},
                   {'podium': {'enabled': True, 'state': 'streaming', 'last_sent_age_ms': 5001}, 'send': 'warn'},
                   {'podium': {'enabled': True, 'state': 'streaming', 'last_sent_age_ms': None}, 'send': 'warn'},
                   {'podium': {'enabled': True, 'state': 'connecting'}, 'send': 'warn'},
                   {'podium': {'state': 'streaming', 'last_sent_age_ms': 100}, 'send': 'ok'}]))

    # ---- 警告（続いた秒数）
    c.append(steps('alarm_hold', '1つの警告：5秒続いたら出る（ちょうど5.000秒で出る）、5秒戻ったら消える、読めない間は前の値を残す', 'alarm',
                   [[0.0, True, 121.0], [4.9, True, 122.0], [5.0, True, 123.0], [6.0, False, 100.0], [10.9, False, None],
                    [11.0, False, 99.0], [12.0, False, 98.0]],
                   alarm={'label': '油温', 'unit': '℃', 'hold_on_s': 5.0, 'hold_off_s': 5.0}))
    c.append(steps('alarm_dip', '1つの警告：出たあと3秒だけ戻ってまた上がっても消えない（数え直し）', 'alarm',
                   [[0.0, True, 125.0], [5.0, True, 125.0], [6.0, False, 118.0], [9.0, False, 118.0], [9.5, True, 121.0],
                    [13.0, False, 118.0], [17.9, False, 118.0], [18.0, False, 118.0]],
                   alarm={'label': '油温', 'unit': '℃', 'hold_on_s': 5.0, 'hold_off_s': 5.0}))
    keyoff = [[0.0, 98.0, 88.0, None, None]] + [[1.0 + k * 0.1, 132.0 + 6.5 * k, 88.0, None, None] for k in range(11)] \
        + [[2.1, None, None, None, None], [3.0, None, None, None, None], [8.0, None, None, None, None]]
    c.append(steps('warning_keyoff_spike', 'キーを切ったときのDefiの電圧の落ち：油温が132〜197℃を約1秒読む。温度は5秒続かないと出ない', 'warning', keyoff))
    c.append(steps('warning_temps_and_press', '3つの警告：油温が読めないときも水温で出る、油圧は回転数で線が変わり0.5秒で出る、並びは油圧・油温・水温、点滅は出てから60秒', 'warning',
                   [[0.0, None, 111.0, 300.0, 2000.0], [4.9, None, 111.0, 300.0, 2000.0], [5.0, None, 111.0, 300.0, 2000.0],
                    [6.0, 125.0, 111.0, 130.0, 2000.0], [6.4, 125.0, 111.0, 130.0, 2000.0], [6.5, 125.0, 111.0, 130.0, 2000.0],
                    [7.0, 125.0, 111.0, 130.0, 1400.0], [11.0, 125.0, 111.0, 130.0, 1400.0], [12.0, 125.0, 111.0, 120.0, 2000.0],
                    [12.5, 125.0, 111.0, 120.0, 2000.0], [65.0, 125.0, 111.0, 300.0, 3000.0], [72.0, 125.0, 111.0, 300.0, 3000.0],
                    [72.5, 119.9, 109.9, 300.0, 3000.0], [77.5, 119.9, 109.9, 300.0, 3000.0]]))

    # ---- ベスト比（lap_ref.h の移植）
    rows = []
    for k in range(30):                                  # 1周目：30秒で円を1周（1秒ごと）
        lat, lon = on_circle(k / 30)
        rows.append([lat, lon, 1.0, float(k), None, None])
    for k in range(0, 34 * 2):                           # 2周目：1割遅い（0.5秒ごと）。ベストは1周目の30秒
        e = k * 0.5
        lat, lon = on_circle(min(e / 33, 0.999))
        rows.append([lat, lon, 2.0, e, 30.0, 30.0])
    far = point(500.0, 500.0)
    rows.append([far[0], far[1], 2.0, 34.0, 30.0, 30.0])  # 線から500m（ピットの奥など）：差は出ない
    lat, lon = on_circle(0.1)
    rows.append([lat, lon, 3.0, 3.0, 33.0, 30.0])         # 3周目
    rows.append([lat, lon, 3.0, 3.5, 33.0, 29.0])         # ベストが変わった（見本の30秒と0.05秒以上違う）：差は出ない
    rows.append([0.0, 0.0, 3.0, 4.0, 33.0, 30.0])         # 0, 0（最初の測位の前）
    c.append(steps('lapref_gap', 'ベスト比：1周目を覚え、1割遅い2周目の差。線から遠い・ベストが変わった・0,0 は差なし', 'lapref', rows))

    # ---- ピットロードの速さ
    c.append(steps('pit_speed', 'ピットロードの速さ（ピットで始まった周だけ。56から黄、60を超えたら赤、80を超えたらピットを出た）。ちょうど半分は入れない', 'pit_speed',
                   [[False, 1.0, 50.0], [True, 2.0, 5.0], [True, 2.0, 55.4], [True, 2.0, 56.0], [True, 2.0, 59.6], [True, 2.0, 60.4],
                    [True, 2.0, 61.0], [True, 2.0, None], [True, 2.0, 81.0], [True, 2.0, 58.0], [True, 3.0, 58.0], [False, 3.0, 58.0]]))
    c.append(steps('pit_speed_half', 'ピットロードの速さ：ちょうど半分（55.5・56.5・59.5・60.5 km/h）', 'pit_speed',
                   [[True, 2.0, 55.5], [True, 2.0, 56.5], [True, 2.0, 59.5], [True, 2.0, 60.5]]))

    # ---- 警告音・既定値
    c.append(dict(id='tone', title='警告音（2500Hzの矩形波を0.05秒ずつ15回で1.5秒、0.25秒あけて repeat 回）', kind='tone',
                  calls=[[0.8, 1], [1.0, 6], [1.5, 2], [0.8, 0]]))
    c.append(dict(id='defaults', title='既定の設定値と定数（CircuitConfig と、CircuitModel・LapRef の定数）', kind='defaults'))

    # ---- 画面（DashModel.update / CircuitModel.update）
    lap = {'CurrentLap': 3, 'ElapsedTime': 0.5, 'LapTime': 1.8723, 'BestLap': 1.85, 'RaceTime': 75.5, 'LapDiffS': 0.41}
    c.append(model('model_screen', 'ふつうの画面（周・前周・ベスト・経過・時計・録画・送信）、つぎにつながっていないこま', [
        fr(0.0, rpm=6000.0, speed=123.4, oil=98.0, water=88.0, press=400.0, batt=13.8, utc='2027-01-10T03:04:05Z',
           video={'recording': True, 'minutes_left': 200.0}, send='ok', lap=lap),
        fr(0.1, connected=False, rpm=6000.0, speed=123.4, oil=98.0, utc='2027-01-10T03:04:05Z', lap=lap),
    ]))
    c.append(model('model_waiting_lost_stale', 'スタート待ち（周の値なし）・測位0,0・時刻なし（壁時計）、そのあと何も来ない（2秒を超えると古い）', [
        fr(0.0, lat=0.0, lon=0.0, speed=0.0),
        fr(0.5, none=True), fr(2.0, none=True), fr(2.1, none=True),
    ]))
    c.append(model('model_pit_stop', 'ピットで始まった周：止まっていると PIT IN、動くと PIT OUT、速さの色。前の周がピットなら PIT', [
        fr(0.0, speed=4.0, lap={'CurrentLap': 5, 'ElapsedTime': 0.2, 'LapTime': 2.5, 'BestLap': 1.85, 'LapStartPit': True, 'LastLapPit': True}),
        fr(1.0, speed=57.0, lap={'CurrentLap': 5, 'ElapsedTime': 0.3, 'LapTime': 2.5, 'BestLap': 1.85, 'LapStartPit': True, 'LastLapPit': True}),
        fr(2.0, speed=62.0, lap={'CurrentLap': 5, 'ElapsedTime': 0.4, 'LapTime': 2.5, 'BestLap': 1.85, 'LapStartPit': True, 'LastLapPit': True}),
        fr(3.0, speed=85.0, lap={'CurrentLap': 5, 'ElapsedTime': 0.5, 'LapTime': 2.5, 'BestLap': 1.85, 'LapStartPit': True, 'LastLapPit': True}),
        fr(4.0, speed=58.0, lap={'CurrentLap': 5, 'ElapsedTime': 0.6, 'LapTime': 2.5, 'BestLap': 1.85, 'LapStartPit': True, 'LastLapPit': True}),
        fr(5.0, speed=150.0, lap={'CurrentLap': 6, 'ElapsedTime': 0.01, 'LapTime': 2.0, 'BestLap': 1.85, 'LapDiffS': -30.0}),
    ]))
    c.append(model('model_sector_and_note', 'セクターの差（遅い・速い・同じ・セクター0は出さない）と前周の差（ちょうど半分は入れない）', [
        fr(0.0, lap={'CurrentLap': 2, 'ElapsedTime': 0.4, 'LastSector': 1, 'SectorDiffS': 0.31, 'LapDiffS': -0.84}),
        fr(0.1, lap={'CurrentLap': 2, 'ElapsedTime': 0.6, 'LastSector': 2, 'SectorDiffS': -1.27, 'LapDiffS': 0.004}),
        fr(0.2, lap={'CurrentLap': 2, 'ElapsedTime': 0.8, 'LastSector': 3, 'SectorDiffS': 0.005, 'LapDiffS': 12.34}),
        fr(0.3, lap={'CurrentLap': 2, 'ElapsedTime': 0.9, 'LastSector': 0, 'SectorDiffS': 0.5, 'LapDiffS': 123.4}),
        fr(0.4, lap={'CurrentLap': 2, 'LastSector': 3, 'SectorDiffS': 0.5}),
    ]))
    c.append(model('model_round_speed_rpm', '速さ・回転数の表示とピットロードの色：ちょうど半分（60.5 km/h・7500.5 rpm・62.5 km/h）', [
        fr(0.0, speed=60.5, rpm=7500.5, lap={'CurrentLap': 4, 'ElapsedTime': 0.1, 'LapStartPit': True}),
        fr(0.1, speed=62.5, rpm=6000.5, lap={'CurrentLap': 4, 'ElapsedTime': 0.11, 'LapStartPit': True}),
        fr(0.2, speed=59.5, rpm=6001.5, lap={'CurrentLap': 4, 'ElapsedTime': 0.12, 'LapStartPit': True}),
    ]))
    temp = [fr(t * 0.5, check=t in (9, 10, 11), oil=125.0, water=88.0) for t in range(12)]
    temp += [fr(10.0, oil=100.0, water=88.0), fr(14.5, oil=100.0, water=88.0), fr(15.0, oil=100.0, water=88.0)]
    c.append(model('model_temperature_hold', '油温125℃が5秒続いたら帯と音（4.5秒ではまだ）、5秒戻ったら消える', temp))
    half = [fr(t * 0.5, check=t in (0, 12), oil=122.5, water=88.0, press=84.5, rpm=2000.0) for t in range(13)]
    c.append(model('model_warn_value_half', '帯の値：ちょうど半分（油温122.5℃・油圧84.5kPa）', half))
    batt = [fr(t * 1.0, check=t in (10, 11), rpm=3000.0, batt=12.25) for t in range(12)]
    batt += [fr(12.0, rpm=3000.0, batt=12.35), fr(13.0, rpm=3000.0, batt=13.85)]
    c.append(model('model_batt_value', '電圧の灯：10秒続いたら出て、値は小数1けた（12.25・12.35・13.85V）', batt))
    c.append(model('model_send_not_connected', 'つながっていない（本体のSTM32が来ない）こまの送信の灯', [
        fr(0.0, connected=False, send='ok'), fr(0.1, connected=False, send='off'), fr(0.2, connected=False, send=None),
        fr(0.3, connected=True, send='warn'),
    ]))
    c.append(model('model_video', '録画の灯（録っていない・残りが分からない・130分未満は黄・130分）', [
        fr(0.0, video={'recording': False, 'minutes_left': 300.0}), fr(0.1, video={'recording': True, 'minutes_left': None}),
        fr(0.2, video={'recording': True, 'minutes_left': 129.9}), fr(0.3, video={'recording': True, 'minutes_left': 130.0}),
        fr(0.4, video={'recording': True, 'minutes_left': 0.0}),
    ]))
    c.append(model('model_video_negative', '録画の灯：残りがマイナス（-5.5分）', [fr(0.0, video={'recording': True, 'minutes_left': -5.5})]))
    c.append(model('model_sensor_light', 'センサーの灯：油圧が一度も来ないうちは油温だけ、来たあと途絶えると途絶', [
        fr(0.0, oil=98.0), fr(0.1, oil=None), fr(0.2, oil=98.0, press=300.0, rpm=3000.0), fr(0.3, oil=98.0, rpm=3000.0),
        fr(0.4, oil=None, press=300.0, rpm=3000.0), fr(0.5, oil=None, rpm=3000.0),
    ]))
    gap = []
    for k in range(25):                                   # 1周目：25秒で1周（1秒ごと）
        lat, lon = on_circle(k / 25)
        gap.append(fr(float(k), check=False, lat=lat, lon=lon, speed=100.0,
                      lap={'CurrentLap': 1, 'ElapsedTime': k / 60}))
    for k in range(8):                                    # 2周目：1割遅い（2秒ごと）
        e = 2.0 * k
        lat, lon = on_circle(e / 27.5)
        gap.append(fr(25.0 + e, check=k in (0, 1, 4, 7), lat=lat, lon=lon, speed=100.0,
                      lap={'CurrentLap': 2, 'ElapsedTime': e / 60, 'LapTime': 25 / 60, 'BestLap': 25 / 60}))
    c.append(model('model_gap_to_best', 'ベスト比の表示：1周目（25秒）を覚え、1割遅い2周目の差・色・棒の長さ', gap))
    return c


# ---------------------------------------------------------------- dash_model.py の答え
def cfg(changes):
    out = copy.deepcopy(dm.DEFAULTS)
    out.update(changes)
    return out


def envelope(f):
    """model の1こまを /api/telemetry の形に（dash_model.py が読む形）"""
    if f is None:
        return None
    status = {'connected': f.get('connected', True), 'logging': {'active': f.get('rec', False)}}
    if 'video' in f:
        status['video'] = f['video']
    if f.get('send') is not None:
        status['podium'] = PODIUM[f['send']]
    values = {name: f[k] for k, name in (('lat', 'Lat'), ('lon', 'Lon'), ('speed', 'GPSSpeed'), ('rpm', 'RPM'),
                                         ('batt', 'BatteryVolt')) if f.get(k) is not None}
    can = {name: f[k] for k, name in (('oil', 'OilTemp'), ('water', 'WaterTemp'), ('press', 'OilPress')) if f.get(k) is not None}
    sample = {'values': values, 'can_signals': can, 'lap': f.get('lap', {})}
    if f.get('utc') is not None:
        sample['gnss_utc'] = f['utc']
    return {'status': status, 'sample': sample}


def project(state, sound):
    out = {}
    for k in KEYS:
        if k == 'sound':
            out[k] = sound == 'warn'
        elif k == 'sensor':
            out[k] = list(state['sensor'])
        elif k == 'warns':
            out[k] = [[w['label'], w['value'], w['unit']] for w in state['warns']]
        else:
            out[k] = state[k]
    return out


def utc_ms(text):
    stamp = dm.parse_utc(text)
    return None if stamp is None else (stamp - EPOCH) // timedelta(milliseconds=1)


def run_call(case):
    c = cfg(case['config'])
    fn = case['fn']
    out = []
    for a in case['calls']:
        if fn == 'fmt_lap':
            out.append(dm.fmt_lap(a[0], a[1]))
        elif fn == 'fmt_hms':
            out.append(dm.fmt_hms(a[0]))
        elif fn == 'fmt_signed':
            out.append(dm.fmt_signed(a[0]))
        elif fn == 'parse_utc':
            out.append(utc_ms(a[0]))
        elif fn == 'segment_colours':
            out.append(''.join(dm.segment_colours(a[0])))
        elif fn == 'rpm_bar':
            out.append(list(dm.rpm_bar(c, a[0])))
        elif fn == 'press_limit':
            v = dm.press_limit(c, a[0])
            out.append(None if v is None else float(v))
        elif fn == 'batt_bad':
            out.append(dm.batt_bad(c, a[0], a[1]))
        elif fn == 'sensor_light':
            out.append(list(dm.sensor_light(a[0], a[1])))
        elif fn == 'send_light':
            text, kind = dm.send_light(a['podium'], c['send_stale_s'])
            if kind != a['send']:  # field.py の send_state と同じ決まりのはず（test_field.py が2つをつないでいる）
                raise SystemExit(f'{case["id"]}: send_light の kind {kind} と見本の send {a["send"]} が違う')
            out.append([text, kind])
        else:
            raise SystemExit(f'知らない fn: {fn}')
    return out


def run_steps(case):
    c = cfg(case['config'])
    fn = case['fn']
    out = []
    if fn == 'alarm':
        a = case['alarm']
        alarm = dm.Alarm(a['label'], a['unit'], a['hold_on_s'], a['hold_off_s'])
        for now, bad, value in case['steps']:
            came = alarm.update(now, bad, value)
            out.append([came, alarm.on, alarm.value, alarm.on_at])
    elif fn == 'warning':
        w = dm.Warning(c)
        for now, oil, water, press, rpm in case['steps']:
            sound = w.update(now, oil, water, press, rpm)
            out.append([sound == 'warn', w.on, [[a.label, a.value] for a in w.active()], w.flashing(now)])
    elif fn == 'lapref':
        ref = dm.LapRef(None)
        for lat, lon, no, el, last, best in case['steps']:
            out.append(ref.update(lat, lon, no, el, last, best))
    elif fn == 'pit_speed':
        m = dm.DashModel(c)
        for out_lap, no, speed in case['steps']:
            out.append(m.pit_speed(out_lap, no, speed))
    else:
        raise SystemExit(f'知らない fn: {fn}')
    return out


def run_model(case):
    m = dm.DashModel(cfg(case['config']))
    wall = dm.parse_utc(case['wall_utc']).astimezone(dm.JST)
    out = []
    for i, s in enumerate(case['steps']):
        state, sound = m.update(envelope(s['frame']), s['t'], wall)
        if s['check']:
            out.append({'step': i, **project(state, sound)})
    return out


def tone_summary(volume, repeat):
    with wave.open(io.BytesIO(dm.tone_wav('warn', volume, repeat=repeat))) as w:
        raw = w.readframes(w.getnframes())
    s = [int.from_bytes(raw[k:k + 2], 'little', signed=True) for k in range(0, len(raw), 2)]
    at = [0, 1, 7, 50, 100, 1102, 2204, 2205, 4410, 4411, 66149, 66150, 77175, 77176]
    return {'n': len(s), 'sum': sum(s), 'abs_sum': sum(abs(v) for v in s), 'peak': max(abs(v) for v in s),
            'at': [[k, s[k] if k < len(s) else None] for k in at]}


def run(case):
    kind = case['kind']
    if kind == 'call':
        return run_call(case)
    if kind == 'steps':
        return run_steps(case)
    if kind == 'model':
        return run_model(case)
    if kind == 'tone':
        return [tone_summary(v, r) for v, r in case['calls']]
    if kind == 'defaults':
        return [{'config': [[k, dm.DEFAULTS[k]] for k in CONFIG_KEYS], 'constants': CONSTANTS,
                 'dash_model_only': PY_ONLY}]
    raise SystemExit(f'知らない kind: {kind}')


# ---------------------------------------------------------------- わざと違う所・食い違い（dash_model.py では計算できない期待）
# results：答えの番号（calls・steps の順、model は check の付いたこまの順）→ Circuit.kt の答え（model は項目だけ書き換える）
# known：作業の前から分かっていた差か（True）、この見本を作る中で見つかった差か（False）
FORMAT_HALF = ('丸め方の違い：dash_model.py の f-string（{:.2f} など）は、2進で持っている値そのものを、ちょうど半分なら偶数へ丸める。'
               'Circuit.kt の "%.2f".format（Java の Formatter）は、値をいったん最短の10進（Double.toString の桁）にしてから半分を上へ丸める。'
               'そのため、ちょうど半分（0.125）だけでなく、2進では半分の少し下の値（0.015＝0.01499…）でも Circuit.kt は上へ丸める')
ROUND_HALF = '丸め方の違い：dash_model.py の round は、ちょうど半分を偶数へ丸める。Circuit.kt の Math.round は上へ丸める（ちょうど半分のときだけ違う）'
OVERRIDES = {
    'fmt_signed_half': dict(known=True, why=FORMAT_HALF, results={
        0: '+0.13', 1: '+0.63', 2: '−0.13', 3: '+12.3', 4: '+123', 5: '+0.02', 6: '−0.02', 7: '+1.01', 8: '+2.68', 9: '+10.00'}),
    'parse_utc_forms': dict(known=False, why=(
        '時刻の形の受け方：dash_model.py の datetime.fromisoformat は日付と時刻の間の空白も日付だけ（その日の0時）も読む。'
        'Circuit.kt は OffsetDateTime・LocalDateTime の ISO の形（間は T）だけを読み、読めないと時計は壁時計になる。'
        'EcoCapture の gnss_utc・host_utc はいつも T と Z の形なので、実際には出ない'),
        results={0: None, 1: None}),
    'segment_colours_half': dict(known=False, why=(
        ROUND_HALF + '。黄のコマの数 n×0.3 がちょうど x.5 になる15・35・55コマで、黄と赤の数が1つずつ入れ替わる。'
        '既定の40コマ（スマホは RPM_SEGMENTS 40 に固定）では出ない'),
        results={0: 'gggggg' + 'y' * 5 + 'r' * 4, 1: 'g' * 14 + 'y' * 11 + 'r' * 10, 2: 'g' * 22 + 'y' * 17 + 'r' * 16}),
    'segment_colours_below_3': dict(known=False, why=(
        '受け口の違い：Circuit.kt の segmentColours は3コマ未満を3にしてから分ける。dash_model.py の segment_colours は渡された数のまま分け、'
        '1・2では緑1・黄1の2コマになる（3にするのは呼ぶ側の rpm_segments）。本体は rpm_segments を通して呼ぶので、画面では出ない'),
        results={0: 'gyr', 1: 'gyr'}),
    'press_limit_duplicate_rpm': dict(known=False, why=(
        '並べ方の違い：dash_model.py は点を (回転数, 油圧) の組で並べる（同じ回転数なら油圧の小さい順）。Circuit.kt は回転数だけで並べ、'
        '同じ回転数の点は設定に書いた順のまま。同じ回転数の点を2つ書いた設定でだけ、線の端の値が入れ替わる（既定の設定では出ない。スマホは油圧の線を設定できない）'),
        results={0: 200.0, 1: 200.0, 2: 100.0}),
    'pit_speed_half': dict(known=True, why=ROUND_HALF + '。60.5 km/h は dash_model.py では60（黄）、Circuit.kt では61で60を超える（赤）',
                           results={3: 'over'}),
    'model_round_speed_rpm': dict(known=True, why=ROUND_HALF + '。速さ・回転数の数字と、ピットロードの速さの色（60.5 km/h）が分かれる',
                                  results={0: {'speed': '61', 'speed_kind': 'over', 'rpm': '7501'},
                                           1: {'speed': '63', 'rpm': '6001'}}),
    'model_warn_value_half': dict(known=True, why=FORMAT_HALF + '。帯の値は小数0けた（{:.0f} と "%.0f"）', results={
        1: {'warns': [['油圧', '85', 'kPa'], ['油温', '123', '℃']]}}),
    'model_batt_value': dict(known=False, why=FORMAT_HALF + '。電圧の灯は小数1けた（{:.1f} と "%.1f"）。12.35V・13.85V は2進では半分の少し下なのに、Circuit.kt は上へ丸める',
                             results={0: {'batt': '電圧 12.3V'}, 1: {'batt': '電圧 12.3V'}, 2: {'batt': '電圧 12.4V'}, 3: {'batt': '電圧 13.9V'}}),
    'model_send_not_connected': dict(known=False, why=(
        'つながっていないこまの送信の灯：dash_model.py は EcoCapture の status の podium を、本体（STM32）がつながっていなくても出す。'
        'Circuit.kt は live（connected）のときだけ send を読み、つながっていなければ「送信 --」（色なし）にする（CircuitModel.update の sendLight(if (live) ...)）'),
        results={0: {'send': '送信 --', 'send_kind': None}, 1: {'send': '送信 --', 'send_kind': None}}),
    'model_video_negative': dict(known=False, why=(
        '割り算の違い：dash_model.py の // と % は負の数を下へ丸める（-5 → -1時間55分）。Circuit.kt の / と % は0へ向けて切る（0時間-5分）。'
        'EcoCapture の minutes_left は負にならないので、実際には出ない'),
        results={0: {'video': '録画 0:-5'}}),
}


def build():
    out_cases = []
    for case in cases():
        py = run(case)
        over = OVERRIDES.get(case['id'])
        kt = copy.deepcopy(py)
        kt_block = {}
        if over:
            for i, v in over['results'].items():
                if case['kind'] == 'model':
                    for k in v:
                        if k not in kt[i]:
                            raise SystemExit(f'{case["id"]}: 知らない項目 {k}')
                    if all(kt[i][k] == v[k] for k in v):
                        raise SystemExit(f'{case["id"]}: 答え{i}の書き換えが dash_model.py と同じ（書き換えは要らない）')
                    kt[i].update(v)
                else:
                    if kt[i] == v:
                        raise SystemExit(f'{case["id"]}: 答え{i}の書き換え {v!r} が dash_model.py と同じ（書き換えは要らない）')
                    kt[i] = v
            kt_block['differs'] = over['why']
            kt_block['known'] = over['known']
        kt_block['results'] = kt
        out = {k: v for k, v in case.items() if k not in ('calls', 'steps')}
        if 'calls' in case:
            out['calls'] = case['calls']
        if 'steps' in case:
            out['steps'] = case['steps']
        out['expect'] = {'dash_model.py': {'results': py}, 'Circuit.kt': kt_block}
        out_cases.append(out)
    for cid in OVERRIDES:
        if cid not in {c['id'] for c in out_cases}:
            raise SystemExit(f'OVERRIDES の {cid} が場面に無い')
    return {
        'about': '車載画面の計算の見本（RF-2-2）。作るのは tools/dev/parity/make_circuit_dash.py、説明は同じフォルダーの README.md。'
                 '本体の RaceCapture-UNOQ/dash_model.py とスマホの android-logger/.../Circuit.kt が同じ見本を読む。'
                 'expect は実装ごとの期待（results は calls・steps の順、model は check の付いたこまの順）。'
                 'differs は Circuit.kt がわざと・たまたま違う所の理由、known はこの見本の前から分かっていた差か。座標は作りもの',
        'podium_for_send': PODIUM,
        'cases': out_cases,
    }


def dump(data):
    """場面の入力・答えを1つ1行にして、差分が読める形で書く"""
    j = lambda v: json.dumps(v, ensure_ascii=False)
    lines = ['{', f'  "about": {j(data["about"])},', f'  "podium_for_send": {j(data["podium_for_send"])},', '  "cases": [']
    for i, c in enumerate(data['cases']):
        lines.append('    {')
        body = []
        for key, v in c.items():
            if key in ('calls', 'steps'):
                rows = ',\n'.join(f'        {j(r)}' for r in v)
                body.append(f'      "{key}": [\n{rows}\n      ]')
            elif key == 'expect':
                parts = []
                for name, block in v.items():
                    head = {k: x for k, x in block.items() if k != 'results'}
                    rows = ',\n'.join(f'            {j(r)}' for r in block['results'])
                    inner = ''.join(f'          {j(k)}: {j(x)},\n' for k, x in head.items())
                    parts.append(f'        {j(name)}: {{\n{inner}          "results": [\n{rows}\n          ]\n        }}')
                body.append('      "expect": {\n' + ',\n'.join(parts) + '\n      }')
            else:
                body.append(f'      "{key}": {j(v)}')
        lines.append(',\n'.join(body))
        lines.append('    }' + (',' if i < len(data['cases']) - 1 else ''))
    lines += ['  ]', '}']
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--check', action='store_true', help='見本を書かず、いまの答えと同じかだけ見る')
    args = ap.parse_args()
    text = dump(build())
    json.loads(text)  # 書いた形が JSON として読めること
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
        print('見本といまの答えが違う。dash_model.py を変えたのなら、違いが意図どおりか確かめてから書き直す')
        return 1
    OUT.write_text(text, encoding='utf-8', newline='\n')
    print(f'書いた：{OUT.relative_to(ROOT)}（{len(json.loads(text)["cases"])}場面）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
