"""export_session.py（解析アプリ用の ecorun 形式への書き出し）の試験。作りものの走行記録で確かめる。

本体の時計を測位より約13分進め（11/8の朝と同じ）、測位は10Hz・届くまで40ms遅れ、周は線を越えて50ms後に数える。
"""
import gzip
import csv
import json
import math
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import export_session as ex  # noqa: E402

START = datetime(2026, 11, 8, 3, 0, 0, tzinfo=timezone.utc).timestamp()   # 本当の時刻で記録の始まり
HOST_AHEAD = 800.3       # 本体の時計の進み（秒）
LAP_S = [70.0, 61.25, 60.5, 62.0]   # 周の長さ（最初の周は線を越えるまでの走り出し）
INTRO = 3.0              # 測位が出るまでの秒
UNITS = {'Speed': 'km/h', 'RPM': 'rpm', 'LongAccel': 'g', 'ClutchDisengaged': '', 'Lat': '°', 'Lon': '°',
         'GPSSpeed': 'km/h', 'Yaw': '°', 'GPSFix': '', 'LapCount': '', 'LapTime': 'Min', 'LastSector': '',
         'SectorTime': 'Min', 'PressVoltState': ''}
HEADER = ['schema', 'host_utc', 'mcu_ms', 'Speed', 'RPM', 'LongAccel', 'ClutchDisengaged', 'Lat', 'Lon', 'Altitude',
          'GPSSpeed', 'Yaw', 'GPSFix', 'GPSSats', 'gnss_utc', 'gnss_itow_ms', 'gnss_hacc_m', 'LapCount', 'LapTime',
          'LastSector', 'SectorTime', 'PressVoltState']


def iso(t, frac=True):
    d = datetime.fromtimestamp(t, timezone.utc)
    return d.strftime('%Y-%m-%dT%H:%M:%S') + (d.strftime('.%f') + '+00:00' if frac else 'Z')


def crossings():
    out, at = [], START + INTRO
    for s in LAP_S:
        at += s
        out.append(at)
    return out          # 線を越えた本当の時刻（1周目の終わり、2周目の終わり、…）


def position(t):
    a = 2 * math.pi * (t - START) / 60.0
    return 35.0 + 0.0018 * math.cos(a), 135.0 + 0.0022 * math.sin(a)


def write_log(folder):
    path = Path(folder) / 'LOG_20261108T030000Z_test.csv'
    cross = crossings()
    rows = [HEADER]
    end = cross[-1] + 4.0
    n = int((end - START) * 100)
    for k in range(n):
        t = START + k / 100
        fix_t = math.floor((t - 0.04) * 10) / 10          # 40ms前までに出た最新の解
        has_fix = fix_t >= START + INTRO
        lap = sum(1 for c in cross if t >= c + 0.05)
        lap_time = '' if lap == 0 else f'{LAP_S[lap - 1] / 60:.8f}'
        lat, lon = position(fix_t)
        itow = round((fix_t + ex.LEAP - ex.GPS_EPOCH) % 604800 * 1000)
        # 周に入って20秒後にセクター1を越え、そのタイムは (20 + 済んだ周の数) 秒。越えるまでは前の値のまま
        began = cross[lap - 1] if lap else START + INTRO
        done = lap if t >= began + 20 else lap - 1
        sector = ('1', f'{(20 + done) / 60:.8f}') if done >= 0 else ('', '')
        rows.append(['1', iso(t + HOST_AHEAD), str(k * 10), '100', f'{2000 + k % 500}', '0.25', str(1 if k % 1000 < 50 else 0),
                     *((f'{lat:.8f}', f'{lon:.8f}', '120.5', '99.0', '45.0', '3', '12') if has_fix else ('',) * 7),
                     iso(math.floor(fix_t), frac=False) if has_fix else '', str(itow) if has_fix else '', '1.2' if has_fix else '',
                     str(lap), lap_time, *sector, '4'])
    with open(path, 'w', newline='', encoding='utf-8') as f:
        csv.writer(f).writerows(rows)
    Path(str(path) + '.meta.json').write_text(json.dumps({
        'units': UNITS, 'config': {'device_name': 'EcoLogger V2', 'signals': [{'name': 'RPM', 'can_id': 513}]}}), encoding='utf-8')
    return path


def read_gz(path):
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        return list(csv.reader(f))


class ExportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.log = write_log(cls.tmp.name)
        quiet = lambda *a: None   # noqa: E731
        cls.lap_dir, cls.lap = ex.export(cls.log, Path(cls.tmp.name) / 'lap.ecorun', laps=(2, 3), log=quiet)
        cls.all_dir, cls.all = ex.export(cls.log, Path(cls.tmp.name) / 'all.ecorun', log=quiet)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_session_header(self):
        s = self.lap
        self.assertEqual((s['format'], s['version'], s['clock']), ('ecorun', 1, 'gnss'))
        self.assertEqual(s['channels_file'], 'channels.csv.gz')
        self.assertEqual(s['gnss'], {'source': 'logger', 'rate_hz': 10.0})
        self.assertEqual(s['videos'], [])
        self.assertTrue(s['t0_utc'].endswith('Z'))

    def test_clock_is_corrected_to_gnss(self):
        # 2周目の始まり（1周目の終わり）の5秒前が t=0。本体の時計の13分の進みが取れていること
        t0 = ex.utc_seconds([self.lap['t0_utc']])[0]
        self.assertAlmostEqual(t0, crossings()[0] - 5.0, delta=0.12)

    def test_laps(self):
        cross = crossings()
        laps = self.lap['laps']
        self.assertEqual([x['lap'] for x in laps], [2, 3])
        t0 = ex.utc_seconds([self.lap['t0_utc']])[0]
        for x, (a, b), dur, sec in zip(laps, zip(cross[0:2], cross[1:3]), LAP_S[1:3], (21.0, 22.0)):
            self.assertEqual(x['time_s'], dur)
            self.assertAlmostEqual(x['start'] + t0, a, delta=0.12)
            self.assertAlmostEqual(x['end'] + t0, b, delta=0.12)
            self.assertEqual(x['sectors'], [sec])
        self.assertEqual([x['lap'] for x in self.all['laps']], [1, 2, 3, 4])

    def test_gnss_points_are_real_fixes_at_fix_time(self):
        rows = read_gz(self.lap_dir / 'gnss.csv.gz')
        self.assertEqual(rows[0], ['t', 'lat', 'lon', 'alt_m', 'speed_kmh', 'heading_deg', 'sats', 'hacc_m'])
        t0 = ex.utc_seconds([self.lap['t0_utc']])[0]
        ts = [float(r[0]) for r in rows[1:]]
        self.assertEqual(ts, sorted(set(ts)))
        for r in rows[1:]:
            fix = float(r[0]) + t0
            self.assertAlmostEqual((fix * 10) % 1, 0, delta=0.002) if (fix * 10) % 1 < 0.5 else \
                self.assertAlmostEqual((fix * 10) % 1, 1, delta=0.002)
            lat, lon = position(round(fix * 10) / 10)
            self.assertAlmostEqual(float(r[1]), lat, places=7)
            self.assertAlmostEqual(float(r[2]), lon, places=7)
        self.assertAlmostEqual(len(ts) / (ts[-1] - ts[0]), 10, delta=0.2)

    def test_channels(self):
        names = [c['name'] for c in self.lap['channels']]
        self.assertEqual(names, ['Speed', 'RPM', 'LongAccel', 'ClutchDisengaged'])   # 位置・周・状態の印は出さない
        kinds = {c['name']: (c['unit'], c['kind']) for c in self.lap['channels']}
        self.assertEqual(kinds['LongAccel'], ('g', 'number'))
        self.assertEqual(kinds['ClutchDisengaged'], ('', 'state'))
        rows = read_gz(self.lap_dir / 'channels.csv.gz')
        self.assertEqual(rows[0], ['t'] + names)
        ts = [float(r[0]) for r in rows[1:]]
        self.assertEqual(ts[0], 0.0)
        self.assertTrue(all(b > a for a, b in zip(ts, ts[1:])))
        self.assertAlmostEqual(ts[1] - ts[0], 0.02, places=6)
        self.assertAlmostEqual(ts[-1], self.lap['duration_s'], places=3)
        self.assertTrue(all(r[1] == '100' and r[3] == '0.25' for r in rows[1:]))

    def test_no_logger_internals(self):
        text = (self.lap_dir / 'session.json').read_text(encoding='utf-8')
        for word in ('can_id', 'signals', 'LapCount', 'imu_raw', 'mcu_ms'):
            self.assertNotIn(word, text)

    def test_resample_holds_and_expires(self):
        out = ex.resample(ex.np.array([0.0, 1.0, 5.0]), ex.np.array([1.0, 2.0, 3.0]), ex.np.array([-0.5, 0.5, 1.9, 3.0, 5.0]))
        self.assertTrue(math.isnan(out[0]))
        self.assertEqual(list(out[1:3]), [1.0, 2.0])
        self.assertTrue(math.isnan(out[3]))      # 1秒より古い値は持たない
        self.assertEqual(out[4], 3.0)

    def test_sync_pairs(self):
        rows = [(v, 1000.0 + v) for v in range(0, 11)]          # 動画の秒 v が UTC 1000+v
        pairs = ex.sync_pairs(rows, key_utc=1003.0, video_start=0.0, duration=5.0, t0=1001.0)
        self.assertEqual(pairs[0], [0.0, 2.0])                  # 切り出しの頭（UTC 1003）は t=2
        self.assertEqual(pairs[-1], [5.0, 7.0])
        self.assertEqual(len(pairs), 6)

    def test_line_crossings(self):
        # 北緯35度を東へ40m/sで走り、東向きの線（経度135度）を START+12.34 秒に越える。測位は10Hz
        m_per_deg = ex.EARTH_M_PER_DEG * math.cos(math.radians(35.0))
        t = ex.np.arange(START, START + 25, 0.1)
        x = 40.0 * (t - (START + 12.34))
        g = ex.pd.DataFrame({'utc': t, 'lat': 35.0 + 3.0 / ex.EARTH_M_PER_DEG, 'lon': 135.0 + x / m_per_deg})
        line = {'lat': 35.0, 'lon': 135.0, 'bearing': 90.0, 'width_m': 20.0}
        c = ex.line_crossings(g, line)
        self.assertEqual(len(c), 1)
        self.assertAlmostEqual(c[0], START + 12.34, delta=1e-4)
        self.assertEqual(len(ex.line_crossings(g, {**line, 'bearing': 270.0})), 0)   # 逆向きは数えない
        self.assertEqual(len(ex.line_crossings(g, {**line, 'width_m': 4.0})), 0)     # 中心から3m：幅4mの外
        gap = g[(g.utc < START + 12.0) | (g.utc > START + 13.2)]                       # 越えた所の前後1.2秒が抜けた
        self.assertEqual(len(ex.line_crossings(gap, line)), 0)

    def test_snap_laps_shares_boundaries(self):
        cross = [100.0, 161.25, 221.75, 283.75]
        delay = [0.05, 0.17, -0.01, 0.12]                   # 周が増えた行は、越えた時刻から周ごとに違うだけ遅れる
        times = [61.25, 60.5, 62.0]
        laps = [{'lap': i + 2, 'end': cross[i + 1] + delay[i + 1], 'time_s': times[i]} for i in range(3)]
        for x in laps:
            x['start'] = x['end'] - x['time_s']
        laps[2]['time_s'] = 62.5                            # 本体のタイムと合わない周（線が違う）
        laps[2]['start'] = laps[2]['end'] - 62.5
        self.assertEqual(ex.snap_laps(laps, ex.np.array(cross)), 2)
        self.assertEqual((laps[0]['start'], laps[0]['end']), (100.0, 161.25))
        self.assertEqual(laps[1]['start'], laps[0]['end'])  # 前の周の終わりと次の周の始まりが同じ時刻
        self.assertEqual(laps[1]['end'], 221.75)
        self.assertNotIn('snapped', laps[2])
        self.assertAlmostEqual(laps[2]['end'], 283.87)       # 合わない周は周が増えた行の時刻のまま
        self.assertEqual(ex.snap_laps(laps, ex.np.array([])), 0)

    def test_sd_is_used_only_when_it_covers_the_time(self):
        import pandas as pd
        from unittest import mock
        cols = ['utc', 'lat', 'lon', 'alt_m', 'speed_kmh', 'heading_deg', 'sats', 'hacc_m']

        def fake_sd(folder, t0, t1):
            if folder == 'empty':                    # 別の日のSD：この時間の解が無い
                return pd.DataFrame(columns=cols)
            if folder == 'broken':
                raise OSError('読めない')
            ts = [t0 + k * 0.1 for k in range(int((t1 - t0) * 10))]
            return pd.DataFrame({'utc': ts, 'lat': [35.0] * len(ts), 'lon': [135.0] * len(ts), 'alt_m': 0.0,
                                 'speed_kmh': 0.0, 'heading_deg': 0.0, 'sats': 20.0, 'hacc_m': 0.5})
        seen = []
        with mock.patch.object(ex, 'gnss_from_sd', fake_sd):
            _, s = ex.export(self.log, Path(self.tmp.name) / 'sd1.ecorun', laps=(2, 2), sd=['broken', 'empty', 'good'], log=seen.append)
            self.assertEqual(s['gnss']['source'], 'sd')
            self.assertTrue(any('SD good' in x for x in seen))
            _, s = ex.export(self.log, Path(self.tmp.name) / 'sd2.ecorun', laps=(2, 2), sd=['empty'], log=lambda *a: None)
            self.assertEqual(s['gnss']['source'], 'logger')      # 足りなければ本体の記録のまま
            _, s = ex.export(self.log, Path(self.tmp.name) / 'sd3.ecorun', laps=(2, 2), sd='good', log=lambda *a: None)
            self.assertEqual(s['gnss']['source'], 'sd')          # 1つだけ（前の呼び方）も通る

    def test_unknown_laps_stop_with_reason(self):
        with self.assertRaises(SystemExit) as cm:
            ex.export(self.log, Path(self.tmp.name) / 'x.ecorun', laps=(8, 9), log=lambda *a: None)
        self.assertIn('8〜9周', str(cm.exception))

# ---------------------------------------------------------------- 本体が2周を1周に数えた周（SP-15-2）
SHORT_R = 50.0          # ショートコース：半径50mの円を15秒で1周（約75km/h）。北の端を東へ越える線
SHORT_S = 15.0
SHORT_LINE = {'lat': 35.0 + SHORT_R / ex.EARTH_M_PER_DEG, 'lon': 135.0, 'bearing': 90.0, 'width_m': 30.0}


def short_position(t):
    a = 2 * math.pi * (t - START) / SHORT_S
    return (35.0 + SHORT_R * math.cos(a) / ex.EARTH_M_PER_DEG,
            135.0 + SHORT_R * math.sin(a) / (ex.EARTH_M_PER_DEG * math.cos(math.radians(35.0))))


def short_gnss(t_end, stop=None):
    """10Hzの測位。stop=(線を越えた時刻, 秒) なら、その時刻から線の上（越えた先1m以内）でふらつきながら止まる"""
    ts = ex.np.round(ex.np.arange(START, t_end, 0.1), 3)
    pts = []
    for t in ts:
        if stop and stop[0] <= t < stop[0] + stop[1]:
            k = round((t - stop[0]) * 10)
            pts.append((SHORT_LINE['lat'], 135.0 + (0.6 if k % 2 else -0.6) / (ex.EARTH_M_PER_DEG * math.cos(math.radians(35.0)))))
        else:
            pts.append(short_position(t - (stop[1] if stop and t >= stop[0] + stop[1] else 0)))
    return ex.pd.DataFrame({'utc': ts, 'lat': [p[0] for p in pts], 'lon': [p[1] for p in pts]})


def body_laps(cross, every, first=1):
    """本体の周：cross の every 個ごとに数えた周（両端は線を越えた時刻に置けたものとする）"""
    ends = cross[::every]
    return [{'lap': first + i, 'start': a, 'end': b, 'time_s': round(b - a, 3), 'sectors': [12.0], 'snapped': True}
            for i, (a, b) in enumerate(zip(ends, ends[1:]))]


class SplitTest(unittest.TestCase):
    def test_merged_laps_are_split_at_the_crossings(self):
        g = short_gnss(START + 137)
        cross = ex.line_crossings(g, SHORT_LINE)
        self.assertEqual(len(cross), 9)                                # START+15, 30, …, 135
        laps = body_laps(list(cross), 2)                               # min_lap_s 20：15秒の通過を捨て、30秒の周が4つ
        self.assertEqual(ex.split_laps(laps, cross, g, SHORT_LINE), 4)
        self.assertEqual([x['lap'] for x in laps], list(range(1, 9)))
        for x, (a, b) in zip(laps, zip(cross, cross[1:])):
            self.assertEqual((x['start'], x['end']), (a, b))           # 続いた周は境目が同じ
            self.assertAlmostEqual(x['time_s'], SHORT_S, delta=0.01)
            self.assertTrue(x['split'])
            self.assertEqual(x['sectors'], [])                         # 本体のセクターは2周ぶんのもの
        self.assertEqual([x['logger_lap'] for x in laps], [1, 1, 2, 2, 3, 3, 4, 4])

    def test_three_laps_in_one_and_later_laps_shift(self):
        g = short_gnss(START + 137)
        cross = list(ex.line_crossings(g, SHORT_LINE))
        laps = [{'lap': 5, 'start': cross[1], 'end': cross[4], 'time_s': round(cross[4] - cross[1], 3), 'sectors': [], 'snapped': True},
                {'lap': 6, 'start': cross[4], 'end': cross[5], 'time_s': round(cross[5] - cross[4], 3), 'sectors': [9.0], 'snapped': True},
                {'lap': 1, 'start': cross[6], 'end': cross[8], 'time_s': round(cross[8] - cross[6], 3), 'sectors': [], 'snapped': True}]
        self.assertEqual(ex.split_laps(laps, ex.np.array(cross), g, SHORT_LINE), 3)
        self.assertEqual([x['lap'] for x in laps], [5, 6, 7, 8, 1, 2])  # 0周に戻したあとはずらさない
        self.assertNotIn('split', laps[3])
        self.assertEqual(laps[3]['sectors'], [9.0])                    # 分けなかった周はそのまま

    def test_normal_laps_and_unsnapped_laps_are_kept(self):
        g = short_gnss(START + 137)
        cross = ex.line_crossings(g, SHORT_LINE)
        laps = body_laps(list(cross), 1)
        before = [dict(x) for x in laps]
        self.assertEqual(ex.split_laps(laps, cross, g, SHORT_LINE), 0)  # 本体が全部数えていれば何もしない
        self.assertEqual(laps, before)
        laps = body_laps(list(cross), 2)
        for x in laps:
            del x['snapped']                                           # 線が本体と合っていない周は分けない
        before = [dict(x) for x in laps]
        self.assertEqual(ex.split_laps(laps, cross, g, SHORT_LINE), 0)
        self.assertEqual(laps, before)
        self.assertEqual(ex.split_laps(laps, ex.np.array([]), g, SHORT_LINE), 0)

    def test_standing_on_the_line_does_not_split(self):
        # 線を越えた所で20秒止まり、測位が線の手前と先を行き来する（前向きに越えた形が何度も出る）。本体は1周（35秒）に数える
        g = short_gnss(START + 70, stop=(START + 15, 20.0))
        cross = ex.line_crossings(g, SHORT_LINE)
        self.assertGreater(len(cross), 5)
        end = START + 15 + 20 + SHORT_S
        start = START + 15
        lap = {'lap': 2, 'start': start, 'end': end, 'time_s': end - start, 'sectors': [], 'snapped': True}
        laps = [lap]
        self.assertEqual(ex.split_laps(laps, cross, g, SHORT_LINE), 0)
        self.assertEqual(laps[0]['time_s'], 35.0)

    def test_export_writes_split_laps_with_a_note(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            log = write_short_log(tmp)
            course = {'name': 'ショート', 'line': SHORT_LINE}
            with mock.patch.object(ex, 'course_info', lambda lat, lon: ('short', course)):
                _, s = ex.export(log, Path(tmp) / 'short.ecorun', log=lambda *a: None)
                _, part = ex.export(log, Path(tmp) / 'part.ecorun', laps=(2, 3), log=lambda *a: None)
        self.assertEqual([x['lap'] for x in s['laps']], list(range(1, 9)))
        self.assertTrue(all(x['split'] and abs(x['time_s'] - SHORT_S) < 0.01 for x in s['laps']))
        for a, b in zip(s['laps'], s['laps'][1:]):
            self.assertEqual(a['end'], b['start'])
        note = next(n for n in s['notes'] if '分けた' in n)
        self.assertIn('本体の1周目→1〜2周目', note)
        self.assertIn('本体の4周目→7〜8周目', note)
        self.assertEqual([x['lap'] for x in part['laps']], [3, 4, 5, 6])  # --laps は本体の番号で選ぶ


def write_short_log(folder):
    """本体が min_lap_s 20秒で数えた走行記録：15秒ごとに線を越え、2回に1回だけ周が増える（周のタイム30秒）"""
    path = Path(folder) / 'LOG_20261108T030000Z_short.csv'
    cross = [START + SHORT_S * k for k in range(1, 10)]              # 越えた時刻。最初の通過で周が始まる
    counted = cross[2::2]                                             # 本体が周を数えた通過
    rows = [HEADER]
    for k in range(int((cross[-1] + 4.0 - START) * 100)):
        t = START + k / 100
        fix_t = math.floor((t - 0.04) * 10) / 10
        has_fix = fix_t >= START
        lap = sum(1 for c in counted if t >= c + 0.05)
        lat, lon = short_position(fix_t)
        itow = round((fix_t + ex.LEAP - ex.GPS_EPOCH) % 604800 * 1000)
        rows.append(['1', iso(t + HOST_AHEAD), str(k * 10), '75', '3000', '0.1', '0',
                     *((f'{lat:.8f}', f'{lon:.8f}', '120.5', '75.0', '90.0', '3', '12') if has_fix else ('',) * 7),
                     iso(math.floor(fix_t), frac=False) if has_fix else '', str(itow) if has_fix else '', '1.0' if has_fix else '',
                     str(lap), '' if lap == 0 else f'{30.0 / 60:.8f}', '', '', '4'])
    with open(path, 'w', newline='', encoding='utf-8') as f:
        csv.writer(f).writerows(rows)
    Path(str(path) + '.meta.json').write_text(json.dumps({'units': UNITS, 'config': {'device_name': 'EcoLogger V2'}}), encoding='utf-8')
    return path




class ClockStepTest(unittest.TestCase):
    def test_step_is_bridged_to_the_last_clock(self):
        host = np.array([100.00, 100.01, 100.02, 33600.03, 33600.04])   # 3行めのあと、本体の時計が9.3時間跳んだ
        mcu = np.array([0, 10, 20, 30, 40])
        t, steps = ex.bridge_clock_steps(host, mcu)
        self.assertEqual(steps, 1)
        np.testing.assert_allclose(t, [33600.00, 33600.01, 33600.02, 33600.03, 33600.04])

    def test_gap_in_the_record_is_kept(self):
        host = np.array([100.0, 100.01, 400.0, 400.01])                 # 記録が5分抜けた：基板の時計も同じだけ進んでいる
        mcu = np.array([0, 10, 299_990, 300_000])
        t, steps = ex.bridge_clock_steps(host, mcu)
        self.assertEqual(steps, 0)
        np.testing.assert_allclose(t, host)

    def test_wrap_and_missing_values(self):
        host = np.array([100.0, np.nan, 100.02, 5000.03])
        mcu = np.array([2**32 - 10, 0, np.nan, 20])                     # 2^32 で一周、基板の時計が空の行
        t, steps = ex.bridge_clock_steps(host, mcu)
        self.assertEqual(steps, 1)
        np.testing.assert_allclose(t[[0, 3]], [5000.0, 5000.03])
        self.assertTrue(np.isnan(t[1]))

    def test_export_of_a_run_without_gnss_whose_clock_jumped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'LOG_20261207T033023Z_test.csv'
            rows = [['schema', 'host_utc', 'mcu_ms', 'Speed']]
            for k in range(6000):                                       # 100行/秒で60秒。12秒めで9.3時間跳ぶ
                t = START + k / 100 + (0 if k >= 1200 else -33500)
                rows.append(['1', iso(t), str(25000 + k * 10), '0'])
            with open(path, 'w', newline='', encoding='utf-8') as f:
                csv.writer(f).writerows(rows)
            Path(str(path) + '.meta.json').write_text(json.dumps({'units': {'Speed': 'km/h'}}), encoding='utf-8')
            out, session = ex.export(path, Path(tmp) / 'x.ecorun', log=lambda *a: None)
            self.assertAlmostEqual(session['duration_s'], 59.98, places=2)   # 9.3時間にならない
            self.assertEqual(session['clock'], 'host')
            self.assertTrue(any('跳んで' in n for n in session['notes']))

if __name__ == '__main__':
    unittest.main()


class AttitudeTest(unittest.TestCase):
    """車の軸の姿勢（SP-20）。NCECと同じく、ロガーが後ろ向き（センサーの X が車の後ろ）で、上が少し傾いた取付"""
    MOUNT = json.dumps({'up': [0.0, 0.0, 1.0], 'forward': [-1.0, 0.0, 0.0], 'learned': True})

    def frame(self, quats, gyro_z=0.0, mount_rows=(0,)):
        import pandas as pd
        n = len(quats)
        return pd.DataFrame({
            'quaternion': [json.dumps(list(q)) for q in quats],
            'imu_mount': [self.MOUNT if i in mount_rows else '' for i in range(n)],
            'GyroX': [0.0] * n, 'GyroY': [0.0] * n, 'GyroZ': [gyro_z] * n})

    def test_roll_right_side_down_is_plus(self):
        a = math.radians(3.0)     # センサーの X（車の前後の軸）まわりに回す：地面の上向きが車の右へ傾く
        r = ex.car_attitude(self.frame([(math.cos(a / 2), math.sin(a / 2), 0.0, 0.0)] * 3))
        self.assertAlmostEqual(float(r['CarRoll'][2]), 3.0, places=6)    # 校正は1行目だけ。後の行は前の値のまま
        self.assertAlmostEqual(float(r['CarPitch'][2]), 0.0, places=6)

    def test_pitch_nose_up_is_plus(self):
        b = math.radians(2.0)     # センサーの Y まわり：後ろ向きの取付なので、センサーの −X（車の前）が上がる
        r = ex.car_attitude(self.frame([(math.cos(b / 2), 0.0, math.sin(b / 2), 0.0)]))
        self.assertAlmostEqual(float(r['CarPitch'][0]), 2.0, places=6)
        self.assertAlmostEqual(float(r['CarRoll'][0]), 0.0, places=6)

    def test_level_and_yaw_rate_right_turn_is_plus(self):
        r = ex.car_attitude(self.frame([(1.0, 0.0, 0.0, 0.0)], gyro_z=-10.0))   # 上から見て時計回り＝右へ曲がる
        self.assertAlmostEqual(float(r['CarRoll'][0]), 0.0)
        self.assertAlmostEqual(float(r['YawRate'][0]), 10.0)

    def test_no_mount_yet_gives_nan(self):
        r = ex.car_attitude(self.frame([(1.0, 0.0, 0.0, 0.0)] * 2, mount_rows=(1,)))
        self.assertTrue(math.isnan(r['CarRoll'][0]))
        self.assertAlmostEqual(float(r['CarRoll'][1]), 0.0)

    def test_without_quaternion_nothing(self):
        import pandas as pd
        self.assertIsNone(ex.car_attitude(pd.DataFrame({'Speed': [1.0]})))


# ---------------------------------------------------------------- ラップの線の通過の見本（RF-2-1）
PARITY = Path(__file__).resolve().parents[2] / 'tools' / 'dev' / 'parity' / 'lap_crossings.json'


class LapParityTest(unittest.TestCase):
    """本体の lap.py・スマホの LapTimer.kt と同じ見本（tools/dev/parity/lap_crossings.json）を読み、
    書き出しの line_crossings・split_laps の答えが見本の export_session.py の期待と同じかを見る。
    測位の点は本体の記録の列（gnss_itow_ms・gnss_utc・Lat・Lon・gnss_hacc_m）にして gnss_from_log から通す
    （粗い点を落とすのも、解の時刻を itow から出すのも書き出しと同じ道）。説明は同じフォルダーの README.md"""
    TOL_MS = 0.01

    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(PARITY.read_text(encoding='utf-8'))   # 見本が無ければ飛ばさず落ちる

    def gnss(self, case):
        base = self.data['base_utc_ms']
        rows = {'gnss_itow_ms': [], 'gnss_utc': [], 'Lat': [], 'Lon': [], 'GPSFix': [], 'gnss_hacc_m': []}
        for t, lat, lon, hacc, _kmh, _yaw in case['fixes']:
            utc = base + t
            rows['gnss_itow_ms'].append(float((utc - ex.GPS_EPOCH * 1000 + ex.LEAP * 1000) % 604_800_000))
            rows['gnss_utc'].append(datetime.fromtimestamp(utc // 1000, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
            rows['Lat'].append(lat)
            rows['Lon'].append(lon)
            rows['GPSFix'].append(3)
            rows['gnss_hacc_m'].append(ex.np.nan if hacc is None else hacc)
        return ex.gnss_from_log(ex.pd.DataFrame(rows))

    def assert_times(self, got_s, want_ms):
        base = self.data['base_utc_ms']
        got = [(float(x) * 1000 - base) for x in got_s]
        self.assertEqual(len(got), len(want_ms), f'{got} と {want_ms}')
        for a, b in zip(got, want_ms):
            self.assertAlmostEqual(a, b, delta=self.TOL_MS)

    def test_cases_exist(self):
        self.assertGreaterEqual(len(self.data['cases']), 10)

    def test_crossings_and_split_match_the_samples(self):
        compared = 0
        for case in self.data['cases']:
            want = case['expect']['export_session.py']
            if 'skip' in want:
                continue
            compared += 1
            with self.subTest(case['id']):
                g = self.gnss(case)
                self.assertEqual(len(g), sum(1 for f in case['fixes'] if f[3] is None or f[3] <= ex.MAX_HACC))
                cross = ex.line_crossings(g, case['line'])
                self.assert_times(cross, want['crossings_exact_ms'])
                if want['split_exact_ms'] is None:
                    continue
                # 本体が最初の通過から最後の通過までを1周に数えた（線を越えた時刻に置けた）として、split_laps が分ける所
                lap = {'lap': 1, 'start': float(cross[0]), 'end': float(cross[-1]),
                       'time_s': round(float(cross[-1] - cross[0]), 3), 'sectors': [], 'snapped': True}
                laps = [lap]
                ex.split_laps(laps, cross, g, case['line'])
                self.assert_times([x['start'] for x in laps] + [laps[-1]['end']], want['split_exact_ms'])
        self.assertGreater(compared, 0)
