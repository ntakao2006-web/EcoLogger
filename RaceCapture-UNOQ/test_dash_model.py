import io
import json
import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from dash_model import (DEFAULTS, DashModel, LapRef, Warning, batt_bad, fmt_hms, fmt_lap, fmt_signed, lap_now, load_config,
                        press_limit, rpm_bar, segment_colours, send_light, sensor_light, tone_wav)

LAT0, LON0, RADIUS = 38.14, 140.77, 400.0


def config(**changes):
    data = json.loads(json.dumps(DEFAULTS))
    data.update(changes)
    return data


def on_circle(fraction):
    angle = 2 * math.pi * fraction
    return (LAT0 + RADIUS * math.sin(angle) / 111320.0,
            LON0 + RADIUS * math.cos(angle) / (111320.0 * math.cos(math.radians(LAT0))))


def frame(lap=None, oil=98.0, water=88.0, lat=LAT0, lon=LON0, connected=True, logging=True, press=None, rpm=None, speed=None):
    can = {'OilTemp': oil, 'WaterTemp': water}
    if press is not None:
        can['OilPress'] = press
    return {'status': {'connected': connected, 'logging': {'active': logging}},
            'sample': {'values': {'Lat': lat, 'Lon': lon, 'RPM': rpm, 'GPSSpeed': speed}, 'can_signals': can,
                       'gnss_utc': '2026-11-08T02:16:15Z', 'lap': lap or {}}}


def shown(w):
    return [(a.label, a.value) for a in w.active()]


class FormatTests(unittest.TestCase):
    def test_times(self):
        self.assertEqual(fmt_lap(112.34), '1:52.34')
        self.assertEqual(fmt_lap(72.39, 1), '1:12.3')  # cut, never rounded up to the next tenth
        self.assertEqual(fmt_lap(5.0), '0:05.00')
        self.assertEqual(fmt_lap(None), '--')
        self.assertEqual(fmt_hms(2175), '0:36:15')
        self.assertEqual(fmt_hms(7322.9), '2:02:02')

    def test_signed(self):
        self.assertEqual(fmt_signed(0.41), '+0.41')
        self.assertEqual(fmt_signed(-0.84), '−0.84')
        self.assertEqual(fmt_signed(0.001), '0.00')
        self.assertEqual((fmt_signed(38.42), fmt_signed(-123.4)), ('+38.4', '−123'))
        self.assertEqual(fmt_signed(None), '--')


class RpmSpeedTests(unittest.TestCase):
    def test_bar_fills_to_the_shift_point_then_shift_and_limit(self):
        c = config(rpm_segments=10)
        self.assertEqual(rpm_bar(c, None), (0, None))
        self.assertEqual(rpm_bar(c, 3999), (0, None))
        self.assertEqual(rpm_bar(c, 4000), (1, None))      # the first segment at rpm_bar_start
        self.assertEqual(rpm_bar(c, 5750), (6, None))      # 350 rpm a segment
        self.assertEqual(rpm_bar(c, 7149), (9, None))
        self.assertEqual(rpm_bar(c, 7150), (10, None))     # the full bar just before the shift
        self.assertEqual(rpm_bar(c, 7499), (10, None))
        self.assertEqual(rpm_bar(c, 7500), (10, 'shift'))  # the red flashing, 500 short of the limiter
        self.assertEqual(rpm_bar(c, 7949), (10, 'shift'))
        self.assertEqual(rpm_bar(c, 8000), (10, 'limit'))
        self.assertEqual(rpm_bar(config(rpm_segments=10, shift_rpm=7200, limit_rpm=7800), 7300), (10, 'shift'))

    def test_default_bar_is_forty_segments(self):
        c = config()
        self.assertEqual(rpm_bar(c, 4000), (1, None))
        self.assertEqual(rpm_bar(c, 7412), (39, None))
        self.assertEqual(rpm_bar(c, 7413), (40, None))     # 87.5 rpm a segment
        self.assertEqual(rpm_bar(c, 7500), (40, 'shift'))
        self.assertEqual(segment_colours(40), ('g',) * 16 + ('y',) * 12 + ('r',) * 12)
        c = config(rpm_segments=30)                        # the bar as it was until 2026-11-19
        self.assertEqual(rpm_bar(c, 7382), (29, None))
        self.assertEqual(rpm_bar(c, 7384), (30, None))     # 116.7 rpm a segment

    def test_finer_bar(self):
        c = config(rpm_segments=20)
        self.assertEqual(rpm_bar(c, 3999), (0, None))
        self.assertEqual(rpm_bar(c, 4000), (1, None))
        self.assertEqual(rpm_bar(c, 4175), (2, None))      # 175 rpm a segment
        self.assertEqual(rpm_bar(c, 7324), (19, None))
        self.assertEqual(rpm_bar(c, 7325), (20, None))
        self.assertEqual(rpm_bar(c, 7500), (20, 'shift'))
        self.assertEqual(segment_colours(10), ('g',) * 4 + ('y',) * 3 + ('r',) * 3)
        self.assertEqual(segment_colours(20), ('g',) * 8 + ('y',) * 6 + ('r',) * 6)
        self.assertEqual(segment_colours(30), ('g',) * 12 + ('y',) * 9 + ('r',) * 9)

    def test_state_has_rpm_and_speed(self):
        m = DashModel(config())
        s, _ = m.update(frame(rpm=7712.4, speed=127.6), 0.0)
        self.assertEqual((s['rpm'], s['rpm_lit'], s['rpm_mode'], s['speed'], s['speed_kind']), ('7712', 40, 'shift', '128', None))
        s, _ = m.update(frame(connected=False), 10.0)
        self.assertEqual((s['rpm'], s['rpm_lit'], s['rpm_mode'], s['speed']), ('--', 0, None, '--'))

    def test_pit_lane_speed_after_the_line_until_out_of_the_pit_lane(self):
        m = DashModel(config())
        kinds = lambda lap, *speeds: [m.update(frame(lap=lap, speed=v), 0.0)[0]['speed_kind'] for v in speeds]
        out = {'CurrentLap': 5, 'LapStartPit': True}
        self.assertEqual(kinds(out, 0, 40, 55.4, 55.6, 60.4, 60.6, 75), [None, None, None, 'warn', 'warn', 'over', 'over'])
        self.assertEqual(kinds(out, 81, 60, 58), [None, None, None])     # on the track now: not the pit lane any more
        self.assertEqual(kinds({'CurrentLap': 6}, 58), [None])           # a lap not begun in the pit lane
        self.assertEqual(kinds({'CurrentLap': 9, 'LapStartPit': True}, 62), ['over'])  # the next pit stop arms it again


class WarningTests(unittest.TestCase):
    def test_on_after_five_seconds_with_one_sound(self):
        w = Warning(config())
        self.assertIsNone(w.update(0.0, 121, 100))
        self.assertIsNone(w.update(4.9, 121, 100)); self.assertFalse(w.on)
        self.assertEqual(w.update(5.0, 121, 100), 'warn'); self.assertTrue(w.on)
        self.assertEqual(shown(w), [('油温', 121)])
        for t in (5.1, 9.0, 13.0):
            self.assertIsNone(w.update(t, 135, 100))  # no second level, no repeat
        self.assertEqual(shown(w), [('油温', 135)])

    def test_the_defi_voltage_falling_at_key_off_does_not_warn(self):
        # 2026-11-07 00:17:34 JST as logged at 100 Hz: the Defi unit lost its power with the key, the oil
        # temperature read 132 C (197 C seen on the screen) for 1.03 s, then nothing (the voltage near 0 V)
        w = Warning(config())
        t, sounds = 0.0, []
        for oil in [82.0] * 100 + [132.3] * 103 + [None] * 600 + [83.0] * 500:
            sounds.append(w.update(t, oil, 83.0)); t += 0.01
        self.assertEqual([x for x in sounds if x], [])
        self.assertFalse(w.on)

    def test_off_five_seconds_after_and_a_short_dip_keeps_it(self):
        w = Warning(config())
        w.update(0.0, 125, 100); w.update(5.0, 125, 100)
        w.update(6.0, 118, 100)
        self.assertIsNone(w.update(8.0, 124, 100)); self.assertTrue(w.on)  # back up before 5 s: no new sound
        w.update(9.0, 115, 100)
        self.assertIsNone(w.update(13.9, 115, 100)); self.assertTrue(w.on)
        self.assertIsNone(w.update(14.0, 115, 100)); self.assertFalse(w.on)

    def test_below_120_nothing_and_water_warns_when_the_oil_sensor_is_lost(self):
        w = Warning(config())
        w.update(0.0, 119, 109); w.update(6.0, 119, 109)
        self.assertFalse(w.on)  # no caution level below the warning any more
        w2 = Warning(config())
        w2.update(0.0, None, 112); self.assertEqual(w2.update(5.0, None, 112), 'warn')
        self.assertEqual((w2.on, shown(w2)), (True, [('水温', 112)]))

    def test_oil_pressure_line_follows_the_engine_speed(self):
        c = config()
        self.assertIsNone(press_limit(c, None))
        self.assertIsNone(press_limit(c, 900))     # idle: 80 kPa hot is normal
        self.assertIsNone(press_limit(c, 1499))
        self.assertEqual(press_limit(c, 1500), 100)
        self.assertAlmostEqual(press_limit(c, 2250), 150)
        self.assertEqual((press_limit(c, 3000), press_limit(c, 7200)), (200, 200))  # flat above 3000 rpm
        self.assertIsNone(press_limit(config(oil_press_warn='broken'), 4000))   # a bad setting never stops the dash

    def test_oil_pressure_warns_after_half_a_second_only_with_the_engine_running(self):
        w = Warning(config())
        self.assertIsNone(w.update(0.0, 98, 88, 0.0, 0.0))     # engine off: 0 kPa, no warning
        self.assertIsNone(w.update(5.0, 98, 88, 60.0, 1000))   # idle
        self.assertIsNone(w.update(9.0, 98, 88, 60.0, 1000)); self.assertFalse(w.on)
        self.assertIsNone(w.update(10.0, 98, 88, 150.0, 5000))
        self.assertIsNone(w.update(10.4, 98, 88, 150.0, 5000)); self.assertFalse(w.on)
        self.assertEqual(w.update(10.5, 98, 88, 150.0, 5000), 'warn')
        self.assertEqual(shown(w), [('油圧', 150.0)])
        self.assertIsNone(w.update(11.0, 98, 88, 380.0, 5000)); self.assertTrue(w.on)  # off 5 s after
        self.assertIsNone(w.update(16.0, 98, 88, 380.0, 5000)); self.assertFalse(w.on)
        self.assertIsNone(w.update(20.0, 98, 88, None, 5000)); self.assertFalse(w.on)  # no sensor: nothing

    def test_warnings_side_by_side_each_with_its_sound(self):
        w = Warning(config())
        w.update(0.0, 122, 100, 380.0, 5000)
        self.assertEqual(w.update(5.0, 122, 100, 380.0, 5000), 'warn')
        w.update(6.0, 124, 104, 120.0, 5000)
        self.assertEqual(w.update(6.5, 124, 104, 120.0, 5000), 'warn')  # the oil pressure comes on: a new sound
        self.assertEqual(shown(w), [('油圧', 120.0), ('油温', 124)])      # oil pressure first
        w.update(7.0, 125, 111, 120.0, 5000)
        self.assertEqual(w.update(12.0, 125, 111, 120.0, 5000), 'warn')
        self.assertEqual([a.label for a in w.active()], ['油圧', '油温', '水温'])
        self.assertIsNone(w.update(12.1, 126, 112, 110.0, 5000))  # all on already: no more sound


class LapRefTests(unittest.TestCase):
    def drive(self, ref, laps, hz=10.0, until=None):
        """Laps of the given durations round the circle; LapTime/BestLap as lap.py reports them."""
        times, best = [], None
        for k, lap_s in enumerate(laps, start=1):
            steps = int(lap_s * hz)
            for j in range(steps):
                el = j / hz
                if until is not None and k == len(laps) and el > until:
                    return
                lat, lon = on_circle(el / lap_s)
                ref.update(lat, lon, k, el, times[-1] if times else None, best)
            times.append(lap_s); best = min(times)

    def test_gap_to_the_best_lap_at_the_same_place(self):
        ref = LapRef()
        self.drive(ref, [100.0, 110.0], until=50.0)
        self.assertIsNotNone(ref.ref); self.assertEqual(ref.ref['no'], 1)
        self.assertAlmostEqual(ref.delta, 50.0 * (1 - 100 / 110), delta=0.15)

    def test_a_slower_lap_does_not_replace_the_best_and_the_file_survives(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'lapref.json'
            ref = LapRef(path)
            self.drive(ref, [100.0, 104.0, 98.0, 101.0], until=40.0)
            self.assertEqual(ref.ref['no'], 3)
            self.assertAlmostEqual(ref.delta, 40.0 * (1 - 98 / 101), delta=0.15)
            again = LapRef(path)
            self.assertEqual(again.ref['no'], 3)
            lat, lon = on_circle(0.25)
            self.assertAlmostEqual(again.update(lat, lon, 9, 26.0, 101.0, 98.0), 26.0 - 24.5, delta=0.15)
            self.assertIsNone(again.update(lat, lon, 9, 26.0, 101.0, 97.0))  # best changed (reset): not this track

    def test_far_from_the_track_gives_no_gap(self):
        ref = LapRef()
        self.drive(ref, [100.0, 105.0], until=10.0)
        self.assertIsNotNone(ref.delta)
        self.assertIsNone(ref.update(LAT0 + 0.01, LON0, 2, 11.0, 100.0, 100.0))


class ModelTests(unittest.TestCase):
    def test_screen_values(self):
        m = DashModel(config())
        lap = {'CurrentLap': 23, 'ElapsedTime': 72.3 / 60, 'LapTime': 112.34 / 60, 'BestLap': 111.12 / 60,
               'RaceTime': 2175 / 60, 'LapDiffS': 0.41, 'LastLapPit': False}
        s, _ = m.update(frame(lap), 0.0)
        self.assertEqual((s['lap_now'], s['last'], s['best'], s['lap_no'], s['elapsed'], s['clock']),
                         ('1:12.3', '1:52.34', '1:51.12', '23', '0:36:15', '11:16'))
        self.assertEqual((s['last_note'], s['last_note_kind']), ('+0.41', 'slower'))
        self.assertEqual((s['notice'], s['warn']), ('', False))
        self.assertTrue(s['rec'] and s['gnss'] and s['oil_sensor'] and not s['stale'])
        self.assertEqual((s['video'], s['video_kind']), ('', None))  # an EcoCapture without the video summary

    def test_video_light(self):
        m = DashModel(config())
        f = frame()
        f['status']['video'] = {'recording': True, 'minutes_left': 108}
        s, _ = m.update(f, 0.0)
        self.assertEqual((s['video'], s['video_kind']), ('録画 1:48', 'warn'))  # short of a 120-minute race
        f['status']['video'] = {'recording': True, 'minutes_left': 150}
        s, _ = m.update(f, 0.1)
        self.assertEqual((s['video'], s['video_kind']), ('録画 2:30', 'ok'))
        f['status']['video'] = {'recording': False, 'minutes_left': 150}
        s, _ = m.update(f, 0.2)
        self.assertEqual((s['video'], s['video_kind']), ('録画なし', 'warn'))

    def test_sending_light(self):
        ok = {'enabled': True, 'state': 'streaming', 'message': 'センサ値を送信中', 'last_sent_age_ms': 120}
        self.assertEqual(send_light(ok, 5.0), ('送信中', 'ok'))
        self.assertEqual(send_light({**ok, 'last_sent_age_ms': 5000}, 5.0), ('送信中', 'ok'))
        self.assertEqual(send_light({**ok, 'last_sent_age_ms': 5001}, 5.0), ('未送信', 'warn'))  # streaming, but stopped
        self.assertEqual(send_light({**ok, 'last_sent_age_ms': None}, 5.0), ('未送信', 'warn'))  # nothing sent yet
        self.assertEqual(send_light({**ok, 'last_sent_age_ms': 2500}, 2.0), ('未送信', 'warn'))  # the limit is a setting
        for state in ('connecting', 'authenticating', 'waiting', 'waiting_gps', 'retry', 'auth_failed', 'relay_connecting'):
            self.assertEqual(send_light({**ok, 'state': state}, 5.0), ('未送信', 'warn'), state)

    def test_sending_light_off_and_not_known(self):
        off = {'enabled': False, 'state': 'off', 'message': 'Podium送信OFF', 'last_sent_age_ms': None}
        self.assertEqual(send_light(off, 5.0), ('送信OFF', 'off'))
        self.assertEqual(send_light({**off, 'last_sent_age_ms': 90000}, 5.0), ('送信OFF', 'off'))  # switched off after sending
        self.assertEqual(send_light({'state': 'off'}, 5.0), ('送信OFF', 'off'))  # no 'enabled' item
        self.assertEqual(send_light({'state': 'streaming', 'last_sent_age_ms': 80}, 5.0), ('送信中', 'ok'))
        for unknown in (None, 'streaming', [], 3):  # not known, never an error
            self.assertEqual(send_light(unknown, 5.0), ('送信 --', None))
        self.assertEqual(send_light({}, 5.0), ('未送信', 'warn'))  # an empty item: nothing known to go out
        self.assertEqual(send_light({'enabled': True, 'state': 'streaming', 'last_sent_age_ms': 'x'}, 5.0), ('未送信', 'warn'))

    def test_state_has_the_sending_light(self):
        m = DashModel(config())
        s, _ = m.update(frame(), 0.0)  # an EcoCapture without the podium item
        self.assertEqual((s['send'], s['send_kind']), ('送信 --', None))
        f = frame()
        f['status']['podium'] = {'enabled': True, 'state': 'streaming', 'last_sent_age_ms': 300}
        s, _ = m.update(f, 0.1)
        self.assertEqual((s['send'], s['send_kind']), ('送信中', 'ok'))
        f['status']['podium'] = {'enabled': True, 'state': 'waiting_gps', 'last_sent_age_ms': 300}
        s, _ = m.update(f, 0.2)
        self.assertEqual((s['send'], s['send_kind']), ('未送信', 'warn'))
        f['status']['podium'] = {'enabled': True, 'state': 'streaming', 'last_sent_age_ms': 9000}
        s, _ = m.update(f, 0.3)
        self.assertEqual((s['send'], s['send_kind']), ('未送信', 'warn'))
        s, _ = DashModel(config(send_stale_s=10.0)).update(f, 0.3)
        self.assertEqual(s['send_kind'], 'ok')
        f['status']['podium'] = {'enabled': False, 'state': 'off', 'last_sent_age_ms': None}
        s, _ = m.update(f, 0.4)
        self.assertEqual((s['send'], s['send_kind']), ('送信OFF', 'off'))
        self.assertTrue(s['rec'] and s['gnss'] and not s['stale'])  # the lights already there are as before
        s, _ = m.update(None, 0.5)  # the API could not be read
        self.assertEqual((s['send'], s['send_kind']), ('送信 --', None))

    def test_the_screen_draws_the_sending_light(self):
        import ecocapture_dash as dash  # no GTK needed up to here
        kinds = {name: dash.fixed_state(config(), name)['send_kind']
                 for name in ('normal', 'start', 'pit', 'warn3', 'lost', 'stale', 'sendwait', 'sendoff')}
        self.assertEqual(kinds, {'normal': 'ok', 'start': 'ok', 'pit': 'ok', 'warn3': 'ok', 'lost': 'ok',
                                 'stale': None, 'sendwait': 'warn', 'sendoff': 'off'})
        s, _ = DashModel(config()).update(dash.DemoFeed(0.0).frame(30.0), 30.0)
        self.assertEqual((s['send'], s['send_kind']), ('送信中', 'ok'))
        source = Path(dash.__file__).read_text(encoding='utf-8')  # paint puts the model's text and kind on the light
        self.assertIn("s.get('send', '送信 --')", source)
        self.assertIn("{'ok': 'ok', 'warn': 'warn'}.get(s.get('send_kind'), 'off')", source)

    def test_battery_limits(self):
        c = config()
        self.assertFalse(batt_bad(c, None, 3000))
        self.assertFalse(batt_bad(c, 13.7, 3000))
        self.assertTrue(batt_bad(c, 12.7, 3000))   # running and not charging
        self.assertFalse(batt_bad(c, 12.5, 0))     # engine off: a rested battery
        self.assertFalse(batt_bad(c, 12.5, None))  # no engine speed: taken as off
        self.assertTrue(batt_bad(c, 11.9, 0))      # engine off and low
        self.assertTrue(batt_bad(c, 15.1, 3000))   # the regulator failed
        self.assertTrue(batt_bad(c, 15.1, 0))

    def test_battery_light_only_after_ten_seconds_out_of_range_and_no_sound(self):
        m = DashModel(config())

        def at(t, volts, rpm=3000):
            f = frame(rpm=rpm)
            f['sample']['values']['BatteryVolt'] = volts
            return m.update(f, t)

        s, _ = at(0.0, 13.8)
        self.assertIsNone(s['batt'])
        for k in range(100):  # 9.9 s under the line: not yet
            s, sound = at(1.0 + k * 0.1, 12.3)
            self.assertIsNone(sound)
        self.assertIsNone(s['batt'])
        s, sound = at(11.1, 12.3)
        self.assertEqual(s['batt'], '電圧 12.3V')
        self.assertIsNone(sound)                  # a light, not an alarm
        self.assertFalse(s['warn'])               # and not the red band
        s, _ = at(12.0, None)                     # the reading lost: the light stays with the last value
        self.assertEqual(s['batt'], '電圧 12.3V')
        s, _ = at(13.0, 13.9)
        self.assertEqual(s['batt'], '電圧 13.9V')  # back in range: goes off after 10 s
        s, _ = at(23.1, 13.9)
        self.assertIsNone(s['batt'])
        s, _ = at(24.0, 12.3, rpm=0)              # engine off: 12.3 V is a rested battery
        s, _ = at(40.0, 12.3, rpm=0)
        self.assertIsNone(s['batt'])

    def test_the_screen_draws_the_battery_light_only_when_out_of_range(self):
        import ecocapture_dash as dash
        self.assertIsNone(dash.fixed_state(config(), 'normal')['batt'])
        self.assertEqual(dash.fixed_state(config(), 'batt')['batt'], '電圧 12.3V')
        source = Path(dash.__file__).read_text(encoding='utf-8')
        self.assertIn("lights.append((s['batt'], 'warn'))", source)

    def test_every_fixed_screen_paints(self):
        """paint() draws each fixed screen at three sizes without an error and leaves something on it
        (needs cairo and Pango: skipped on a PC without them, run in WSL and on the UNO Q)."""
        try:
            import cairo
            import gi
            gi.require_version('Pango', '1.0')
            gi.require_version('PangoCairo', '1.0')
            from gi.repository import Pango, PangoCairo
        except (ImportError, ValueError):
            self.skipTest('no cairo / Pango here')
        import ecocapture_dash as dash
        painter = dash.Painter(Pango, PangoCairo)
        for segments in (40, 30):
            c = config(rpm_segments=segments)
            colours = segment_colours(segments)
            for name in ('normal', 'slower', 'start', 'pit', 'pitbox', 'pitlane', 'shift', 'limit', 'warn', 'warnpress',
                         'warn2', 'warn3', 'lost', 'stale', 'sendwait', 'sendoff', 'batt'):
                state = dash.fixed_state(c, name)
                for w, h in ((1280, 800), (1920, 1080), (1024, 768)):
                    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
                    ctx = cairo.Context(surface)
                    k = min(h / dash.DESIGN_H, w / dash.DESIGN_W)
                    ctx.scale(k, k)
                    for now in (0.0, 0.3):  # both halves of the flashing
                        dash.paint(ctx, painter, state, w / k, colours, now)
                    self.assertTrue(any(bytes(surface.get_data())), (name, w, h))

    def test_waiting_pit_lost_and_stale(self):
        m = DashModel(config())
        s, _ = m.update(frame({'CurrentLap': 0, 'RaceTime': None}, oil=None), 0.0)
        self.assertEqual((s['elapsed'], s['lap_now'], s['lap_no']), ('スタート待ち', '--', '--'))
        self.assertFalse(s['oil_sensor'])
        s, _ = m.update(frame({'CurrentLap': 8, 'LapTime': 3.7, 'LapDiffS': None, 'LastLapPit': True}), 0.1)
        self.assertEqual((s['last_note'], s['last_note_kind']), ('PIT', 'pit'))
        s, _ = m.update(None, 2.0); self.assertFalse(s['stale'])
        s, _ = m.update(None, 2.2); self.assertTrue(s['stale']); self.assertAlmostEqual(s['stale_s'], 2.1)
        s, _ = m.update(frame(connected=False), 3.0); self.assertTrue(s['stale'])

    def test_a_pit_stop_is_not_shown_as_a_warning(self):
        m = DashModel(config())
        m.lapref.update = lambda *args: 41.5  # what the pit lane, 11 m from the track, would give
        lap = {'CurrentLap': 9, 'ElapsedTime': 0.5, 'LapStartPit': False}
        moving = lambda **kw: {**frame(lap={**lap, **kw}), 'sample': {**frame(lap={**lap, **kw})['sample'],
                                                                         'values': {'Lat': LAT0, 'Lon': LON0, 'GPSSpeed': 120.0}}}
        s, _ = m.update(moving(), 0.0)
        self.assertEqual((s['delta'], s['delta_kind'], s['notice']), ('+41.5', 'slower', ''))
        in_box = moving(LapStartPit=True, LastLapPit=True); in_box['sample']['values']['GPSSpeed'] = 0.0
        s, _ = m.update(in_box, 0.1)  # stopped in the box, past the line: the gap stays (2026-12-04, the user)
        self.assertEqual((s['delta'], s['notice']), ('+41.5', 'PIT IN'))
        s, _ = m.update(moving(LapStartPit=True, LastLapPit=True), 0.2)  # the out lap
        self.assertEqual((s['delta'], s['delta_kind'], s['notice']), ('+41.5', 'slower', 'PIT OUT'))
        self.assertEqual((s['last_note'], s['last_note_kind'], s['warn']), ('PIT', 'pit', False))
        stopped = moving(); stopped['sample']['values']['GPSSpeed'] = 3.0
        s, _ = m.update(stopped, 0.3)  # stopped on the in lap (a box before the line)
        self.assertEqual((s['delta'], s['notice']), ('+41.5', ''))

    def test_the_running_lap_runs_between_bursts_and_each_second_lasts_one_second(self):
        m = DashModel(config())

        def burst(elapsed_s, mcu, now, lap_no=9, age_ms=0):
            f = frame({'CurrentLap': lap_no, 'ElapsedTime': elapsed_s / 60})
            f['status']['age_ms'] = age_ms
            f['sample']['mcu_ms'] = mcu
            return m.update(f, now)[0]

        s = burst(10.0, 1000, 100.0, age_ms=200)  # the sample was 0.2 s old when it was read
        self.assertEqual([lap_now(s, 100.0 + k / 10) for k in range(4)], ['0:10.2', '0:10.3', '0:10.4', '0:10.5'])
        self.assertEqual(lap_now(s, 103.0), '0:11.2')  # runs on its own at most 1 s after the last burst
        s = burst(10.0, 1000, 100.1, age_ms=300)  # the same sample read again changes nothing
        self.assertEqual(lap_now(s, 100.3), '0:10.5')
        # bursts 0.4 s apart that come a little late or early are only nudged: the time never runs back
        shown, now = [], 100.0
        for k in range(1, 30):
            late = 0.06 if k % 3 else -0.06
            s = burst(10.0 + 0.4 * k + late, 1000 + k, 100.0 + 0.4 * k, age_ms=200)
            shown += [float(lap_now(s, 100.0 + 0.4 * k + j / 100)[2:]) for j in range(0, 40, 5)]
        self.assertTrue(all(b >= a - 0.051 for a, b in zip(shown, shown[1:])))
        # a new lap starts from the logger's value
        s = burst(0.3, 2000, 113.0, lap_no=10)
        self.assertEqual(lap_now(s, 113.0), '0:00.3')
        # the lap time stops with the logger's (the race finished): the clock stops too
        s = burst(0.7, 2001, 113.4, lap_no=10)
        s = burst(0.7, 2002, 113.8, lap_no=10)
        self.assertEqual((lap_now(s, 113.8), lap_now(s, 115.0)), ('0:00.7', '0:00.7'))
        s = m.update(frame({'CurrentLap': 10}), 114.0)[0]  # no running lap
        self.assertEqual(lap_now(s, 114.0), '--')

    def test_the_strip_shows_the_sector_just_completed_against_its_best(self):
        m = DashModel(config())
        lap = {'CurrentLap': 9, 'ElapsedTime': 0.5, 'LapStartPit': False, 'Sector': 3, 'LastSector': 2,
               'SectorTime': 31.42 / 60, 'SectorDiffS': -0.31}
        s, _ = m.update(frame(lap), 0.0)
        self.assertEqual((s['notice'], s['notice_kind']), ('S2 −0.31', 'faster'))
        s, _ = m.update(frame({**lap, 'SectorDiffS': 0.42}), 0.1)
        self.assertEqual((s['notice'], s['notice_kind']), ('S2 +0.42', 'slower'))
        s, _ = m.update(frame({**lap, 'SectorDiffS': None}), 0.2)  # the first time round, or a pit sector
        self.assertEqual((s['notice'], s['notice_kind']), ('', None))
        s, _ = m.update(frame({**lap, 'LapStartPit': True}), 0.3)  # the pit stop comes first
        self.assertEqual((s['notice'], s['notice_kind']), ('PIT OUT', 'pit'))
        s, _ = m.update(frame({k: v for k, v in lap.items() if 'Sector' not in k}), 0.4)  # no sector lines
        self.assertEqual((s['notice'], s['notice_kind']), ('', None))

    def test_the_temperature_warning_is_apart_from_the_pit_strip(self):
        m = DashModel(config())
        out_lap = {'CurrentLap': 9, 'ElapsedTime': 0.5, 'LapStartPit': True, 'LastLapPit': True}
        sounds = [m.update(frame(out_lap, oil=122), k * 0.1)[1] for k in range(52)]
        s, _ = m.update(frame(out_lap, oil=122), 5.2)
        self.assertEqual((s['warn'], s['warns'], s['notice']), (True, [{'label': '油温', 'value': '122', 'unit': '℃'}], 'PIT OUT'))
        self.assertEqual([x for x in sounds if x], ['warn'])

    def test_the_band_flashes_for_a_minute_after_each_new_warning(self):
        w = Warning(config())
        w.update(0.0, 122, 100); w.update(5.0, 122, 100)  # the oil comes on at 5.0
        self.assertTrue(w.flashing(5.0)); self.assertTrue(w.flashing(64.9))
        self.assertFalse(w.flashing(65.0))  # then steady red
        w.update(80.0, 122, 100, 120.0, 5000); w.update(80.5, 122, 100, 120.0, 5000)  # the oil pressure joins
        self.assertTrue(w.flashing(80.5)); self.assertFalse(w.flashing(140.5))
        self.assertFalse(Warning(config(flash_s=0)).flashing(0.0))
        m = DashModel(config())
        states = [m.update(frame(oil=125), k * 0.5)[0] for k in range(140)]
        self.assertEqual([s['warn_flash'] for s in states if s['warn']][:2], [True, True])
        self.assertEqual((states[-1]['warn'], states[-1]['warn_flash']), (True, False))

    def test_the_band_lists_every_warning_and_the_sensor_light(self):
        m = DashModel(config())
        s, _ = m.update(frame(oil=98), 0.0)
        self.assertEqual((s['press_sensor'], s['sensor']), (None, ('油温センサー', True)))  # oil pressure not wired yet
        for k in range(52):
            s, _ = m.update(frame(oil=123, press=110.0, rpm=5200.0), 0.1 + k * 0.1)
        self.assertEqual(s['warns'], [{'label': '油圧', 'value': '110', 'unit': 'kPa'},
                                      {'label': '油温', 'value': '123', 'unit': '℃'}])
        self.assertEqual((s['press_sensor'], s['sensor']), (True, ('油温・油圧', True)))
        s, _ = m.update(frame(oil=98), 6.0)  # the oil pressure lost after it had come
        self.assertEqual((s['press_sensor'], s['sensor']), (False, ('油圧センサー途絶', False)))
        self.assertEqual(s['warns'][0], {'label': '油圧', 'value': '110', 'unit': 'kPa'})  # last value until it goes off
        self.assertEqual([sensor_light(False, None), sensor_light(False, True), sensor_light(False, False)],
                         [('油温センサー途絶', False), ('油温センサー途絶', False), ('油温・油圧途絶', False)])

    def test_no_warning_from_values_of_a_dead_link(self):
        m = DashModel(config())
        m.update(frame(oil=135), 0.0)
        s, sound = m.update(frame(oil=135, connected=False), 1.5)
        self.assertEqual((s['warn'], sound), (False, None))


class SoundAndConfigTests(unittest.TestCase):
    def test_a_new_warning_starts_the_sound_again(self):
        from ecocapture_dash import Sound  # no GTK needed for the sound
        sound = Sound({'sound': {**DEFAULTS['sound'], 'route': [], 'repeat': 1, 'volume': 0.0, 'command': ['sleep', '5']}})
        first = sound.play('warn')
        second = sound.play('warn')  # while the first is still sounding
        try:
            self.assertIsNotNone(first.poll())  # stopped
            self.assertIsNone(second.poll())    # the new one sounds from the top
        finally:
            second.kill(); second.wait()

    def test_tones(self):
        with wave.open(io.BytesIO(tone_wav('warn')), 'rb') as w:  # six bursts of 1.5 s, 0.25 s apart
            self.assertAlmostEqual(w.getnframes() / w.getframerate(), 10.25, places=2)
        with wave.open(io.BytesIO(tone_wav('warn', repeat=1)), 'rb') as w:
            self.assertAlmostEqual(w.getnframes() / w.getframerate(), 1.5, places=2)
            rate = w.getframerate()
            pcm = struct.unpack(f'<{w.getnframes()}h', w.readframes(w.getnframes()))
        for i in range(15):  # 15 beeps of 0.05 s, each followed by 0.05 s of silence
            self.assertTrue(any(pcm[int(rate * (i * .1 + .01)):int(rate * (i * .1 + .04))]))
            self.assertFalse(any(pcm[int(rate * (i * .1 + .051)):int(rate * (i * .1 + .099))]))
        with wave.open(io.BytesIO(tone_wav('warn', volume=1.0)), 'rb') as w:
            loud = struct.unpack(f'<{w.getnframes()}h', w.readframes(w.getnframes()))
            gap = loud[int(rate * 1.55):int(rate * 1.7)]
        self.assertLessEqual(max(abs(v) for v in loud), 32000)  # no clipping
        self.assertFalse(any(gap))  # the break between bursts is silent

    def test_config_file_overrides_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'dash.json'
            path.write_text(json.dumps({'oil_warn': 115, 'sound': {'device': 'hdmi'}, 'unknown': 1}))
            c = load_config(path)
            self.assertEqual(c['oil_warn'], 115)
            self.assertEqual((c['sound']['device'], c['sound']['volume']), ('hdmi', 0.8))
            self.assertNotIn('unknown', c)
        self.assertEqual(load_config('/nonexistent.json')['water_warn'], 110.0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'dash.json'
            path.write_text(json.dumps({'oil_press_warn': [[2000, 150], [4000, 250]], 'oil_press_min_rpm': 2000}))
            c = load_config(path)
            self.assertEqual((press_limit(c, 1900), press_limit(c, 3000), press_limit(c, 6000)), (None, 200, 250))


REPO = Path(__file__).resolve().parent.parent
PARITY = REPO / 'tools' / 'dev' / 'parity' / 'circuit_dash.json'


# The device's update (EcoCapture-Web/deploy.sh, tools/sugo_setup) runs this file without the rest of the repository:
# there the samples are not there, so the class is skipped. Inside the repository a missing file still fails.
@unittest.skipUnless((REPO / 'ARCHITECTURE.md').is_file(), 'outside the repository (the device update): the samples are only in tools/dev/parity/')
class CircuitParityTest(unittest.TestCase):
    """The shared dash samples (RF-2-2): the phone's circuit screen (android-logger Circuit.kt, CircuitParityTest.kt)
    reads the same file. tools/dev/parity/README.md explains it; make_circuit_dash.py writes it from this dash_model.py."""

    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(PARITY.read_text(encoding='utf-8'))  # missing file: the test fails, never skips

    def same(self, got, want, where):
        if isinstance(want, float) or isinstance(got, float):
            self.assertIsNotNone(got, where)
            self.assertIsNotNone(want, where)
            self.assertAlmostEqual(got, want, places=9, msg=where)
        elif isinstance(want, list):
            self.assertIsInstance(got, list, where)
            self.assertEqual(len(got), len(want), where)
            for k, (g, w) in enumerate(zip(got, want)):
                self.same(g, w, f'{where}[{k}]')
        elif isinstance(want, dict):
            self.assertEqual(sorted(got), sorted(want), where)
            for k in want:
                self.same(got[k], want[k], f'{where}.{k}')
        else:
            self.assertEqual(got, want, where)

    def config(self, case):
        c = json.loads(json.dumps(DEFAULTS))
        c.update(case.get('config') or {})
        return c

    def envelope(self, f):
        """A frame of the samples as /api/telemetry (the phone gets the same values from field.py's dash block)."""
        if f is None:
            return None
        status = {'connected': f.get('connected', True), 'logging': {'active': f.get('rec', False)}}
        if 'video' in f:
            status['video'] = f['video']
        if f.get('send') is not None:
            status['podium'] = self.data['podium_for_send'][f['send']]
        values = {name: f[k] for k, name in (('lat', 'Lat'), ('lon', 'Lon'), ('speed', 'GPSSpeed'), ('rpm', 'RPM'),
                                             ('batt', 'BatteryVolt')) if f.get(k) is not None}
        can = {name: f[k] for k, name in (('oil', 'OilTemp'), ('water', 'WaterTemp'), ('press', 'OilPress'))
               if f.get(k) is not None}
        sample = {'values': values, 'can_signals': can, 'lap': f.get('lap', {})}
        if f.get('utc') is not None:
            sample['gnss_utc'] = f['utc']
        return {'status': status, 'sample': sample}

    def answers(self, case):
        from datetime import datetime, timedelta, timezone
        from dash_model import JST, Alarm, parse_utc
        c, kind, fn = self.config(case), case['kind'], case.get('fn')
        if kind == 'call':
            out = []
            for a in case['calls']:
                if fn == 'fmt_lap':
                    out.append(fmt_lap(a[0], a[1]))
                elif fn == 'fmt_hms':
                    out.append(fmt_hms(a[0]))
                elif fn == 'fmt_signed':
                    out.append(fmt_signed(a[0]))
                elif fn == 'parse_utc':
                    stamp = parse_utc(a[0])
                    out.append(None if stamp is None else (stamp - datetime(1970, 1, 1, tzinfo=timezone.utc)) // timedelta(milliseconds=1))
                elif fn == 'segment_colours':
                    out.append(''.join(segment_colours(a[0])))
                elif fn == 'rpm_bar':
                    out.append(list(rpm_bar(c, a[0])))
                elif fn == 'press_limit':
                    v = press_limit(c, a[0])
                    out.append(None if v is None else float(v))
                elif fn == 'batt_bad':
                    out.append(batt_bad(c, a[0], a[1]))
                elif fn == 'sensor_light':
                    out.append(list(sensor_light(a[0], a[1])))
                elif fn == 'send_light':
                    text, light = send_light(a['podium'], c['send_stale_s'])
                    self.assertEqual(light, a['send'], 'the phone gets field.py send_state, the same rule as the kind here')
                    out.append([text, light])
                else:
                    self.fail(f'unknown fn {fn}')
            return out
        if kind == 'steps':
            out = []
            if fn == 'alarm':
                a = case['alarm']
                alarm = Alarm(a['label'], a['unit'], a['hold_on_s'], a['hold_off_s'])
                for now, bad, value in case['steps']:
                    came = alarm.update(now, bad, value)
                    out.append([came, alarm.on, alarm.value, alarm.on_at])
            elif fn == 'warning':
                w = Warning(c)
                for now, oil, water, press, rpm in case['steps']:
                    sound = w.update(now, oil, water, press, rpm)
                    out.append([sound == 'warn', w.on, [[a.label, a.value] for a in w.active()], w.flashing(now)])
            elif fn == 'lapref':
                ref = LapRef(None)
                out = [ref.update(*row) for row in case['steps']]
            elif fn == 'pit_speed':
                m = DashModel(c)
                out = [m.pit_speed(*row) for row in case['steps']]
            else:
                self.fail(f'unknown fn {fn}')
            return out
        if kind == 'model':
            m = DashModel(c)
            wall = parse_utc(case['wall_utc']).astimezone(JST)
            out = []
            for i, s in enumerate(case['steps']):
                state, sound = m.update(self.envelope(s['frame']), s['t'], wall)
                if s['check']:
                    shown = dict(state, sound=sound == 'warn', sensor=list(state['sensor']),
                                 warns=[[w['label'], w['value'], w['unit']] for w in state['warns']], step=i)
                    shown.pop('lap_clock')  # dash_model.py only (the phone shows the lap time as it came)
                    out.append(shown)
            return out
        if kind == 'tone':
            out = []
            for volume, repeat in case['calls']:
                with wave.open(io.BytesIO(tone_wav('warn', volume, repeat=repeat))) as w:
                    raw = w.readframes(w.getnframes())
                s = struct.unpack(f'<{len(raw) // 2}h', raw)
                at = [k for k, _ in case['expect']['dash_model.py']['results'][len(out)]['at']]
                out.append({'n': len(s), 'sum': sum(s), 'abs_sum': sum(abs(v) for v in s), 'peak': max(abs(v) for v in s),
                            'at': [[k, s[k] if k < len(s) else None] for k in at]})
            return out
        if kind == 'defaults':
            import dash_model
            want = case['expect']['dash_model.py']['results'][0]
            return [{'config': [[k, DEFAULTS[k]] for k, _ in want['config']],
                     'constants': {k: getattr(dash_model, k) for k in want['constants']},
                     'dash_model_only': want['dash_model_only']}]
        self.fail(f'unknown kind {kind}')

    def test_cases_exist(self):
        self.assertGreaterEqual(len(self.data['cases']), 30)
        self.assertEqual(len({c['id'] for c in self.data['cases']}), len(self.data['cases']))

    def test_dash_model_matches_the_samples(self):
        for case in self.data['cases']:
            with self.subTest(case['id']):
                want = case['expect']['dash_model.py']['results']
                self.same(self.answers(case), want, case['id'])

    def test_every_case_has_an_expectation_for_the_phone(self):
        for case in self.data['cases']:
            kt = case['expect'].get('Circuit.kt')
            self.assertIsNotNone(kt, case['id'])
            self.assertTrue('skip' in kt or 'results' in kt, case['id'])
            if 'results' in kt:  # where the phone answers otherwise, the sample says why
                self.assertEqual(len(kt['results']), len(case['expect']['dash_model.py']['results']), case['id'])
                if kt['results'] != case['expect']['dash_model.py']['results']:
                    self.assertTrue(kt.get('differs'), case['id'])


if __name__ == '__main__':
    unittest.main()
