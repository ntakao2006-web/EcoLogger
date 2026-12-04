import json
import math
import tempfile
import unittest
from pathlib import Path

from dash_demo import HOLD_S, DemoMode, Replay, load_laps, standing
from dash_model import DEFAULTS, DashModel

LAT0, LON0, RADIUS = 38.14, 140.77, 400.0
FIELDS = ['GPSSpeed', 'Speed', 'RPM', 'Lat', 'Lon', 'OilTemp', 'WaterTemp', 'BatteryVolt']


def config():
    return json.loads(json.dumps(DEFAULTS))


def lap(time_s):
    """One lap of the circle at 10 Hz, at an even pace."""
    frames = []
    for k in range(int(time_s * 10)):
        angle = 2 * math.pi * k / (time_s * 10) - math.pi / 2
        frames.append([90.0, 91.0, 6000.0, round(LAT0 + RADIUS * math.sin(angle) / 111320.0, 7),
                       round(LON0 + RADIUS * math.cos(angle) / (111320.0 * math.cos(math.radians(LAT0))), 7), 100.0, 88.0, None])
    return {'no': 1, 'time_s': time_s, 'frames': frames}


def laps_file(folder, times=(62.0, 60.0)):
    path = Path(folder) / 'demo.json'
    path.write_text(json.dumps({'schema': 1, 'title': 'TEST', 'rate_hz': 10, 'fields': FIELDS,
                                'laps': [lap(t) for t in times]}), encoding='utf-8')
    return path


def real(speed=0.4, demo=True, connected=True, oil=95.0):
    return {'status': {'connected': connected, 'dash_demo': demo, 'logging': {'active': True},
                       'video': {'recording': True, 'minutes_left': 150}},
            'sample': {'values': {'Lat': 35.0, 'Lon': 137.5, 'GPSSpeed': speed, 'RPM': 850.0},
                       'can_signals': {'OilTemp': oil, 'WaterTemp': 85.0}, 'lap': {}}}


class Standing(unittest.TestCase):
    def test_speed(self):
        self.assertTrue(standing(real(0.4)))
        self.assertTrue(standing(real(4.9)))
        self.assertFalse(standing(real(5.0)))
        self.assertFalse(standing(real(30.0)))

    def test_no_speed_or_no_logger_is_not_standing(self):
        self.assertFalse(standing(real(None)))
        self.assertFalse(standing(real(0.0, connected=False)))
        self.assertFalse(standing(None))

    def test_car_speed_when_no_gnss(self):
        frame = real(None)
        frame['sample']['can_signals']['Speed'] = 0.0
        self.assertTrue(standing(frame))


class Laps(unittest.TestCase):
    def test_load(self):
        with tempfile.TemporaryDirectory() as folder:
            laps = load_laps(laps_file(folder))
            self.assertEqual(laps['title'], 'TEST')
            self.assertEqual([l['time_s'] for l in laps['laps']], [62.0, 60.0])
            self.assertIsNone(load_laps(Path(folder) / 'none.json'))
            (Path(folder) / 'bad.json').write_text('{"laps": []}', encoding='utf-8')
            self.assertIsNone(load_laps(Path(folder) / 'bad.json'))

    def test_replay_lap_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            replay = Replay(load_laps(laps_file(folder)), 0.0)
        self.assertEqual(replay.skip, 62.0)
        self.assertAlmostEqual(replay.shown_s, 60.0 + HOLD_S)
        self.assertEqual(replay.at(0.0), (0, 62.0))  # what is shown starts on the second lap
        self.assertEqual(replay.at(70.0 + 1)[0], 1)
        first = replay.frame(0, 30.0, {})['sample']['lap']
        self.assertEqual((first['CurrentLap'], first['LapCount'], first['LapTime']), (1, 0, None))
        second = replay.frame(0, 92.0, {})['sample']['lap']
        self.assertEqual((second['CurrentLap'], second['LapTime'], second['BestLap']), (2, 62.0 / 60, 62.0 / 60))
        self.assertAlmostEqual(second['ElapsedTime'] * 60, 30.0)
        hold = replay.frame(0, 125.0, {})['sample']['lap']
        self.assertEqual((hold['CurrentLap'], hold['BestLap'], hold['LapDiffS']), (3, 60.0 / 60, -2.0))


class Mode(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = laps_file(self.folder.name)
        self.config = config()
        self.model = DashModel(self.config)

    def tearDown(self):
        self.folder.cleanup()

    def step(self, demo, frame, now):
        state, _ = self.model.update(frame, now)
        return demo.state(frame, state, now), state

    def test_shown_only_when_asked_and_standing(self):
        demo = DemoMode(self.config, self.path)
        shown, _ = self.step(demo, real(demo=False), 100.0)
        self.assertIsNone(shown)
        shown, _ = self.step(demo, real(), 100.1)
        self.assertEqual(shown['demo'], 'デモ TEST')
        self.assertEqual(shown['lap_no'], '2')
        self.assertEqual(shown['last'], '1:02.00')
        shown, _ = self.step(demo, real(speed=12.0), 100.2)
        self.assertIsNone(shown)  # moving: the real screen

    def test_gap_runs_from_the_start(self):
        demo = DemoMode(self.config, self.path)
        for k in range(100):  # ten seconds into the best lap
            shown, _ = self.step(demo, real(), 100.0 + k / 10)
        self.assertEqual(shown['delta_kind'], 'faster')  # 60 s against 62 s: ahead all the way
        self.assertTrue(shown['delta'].startswith('−') or shown['delta'].startswith('-'))

    def test_real_lights_and_starting_again(self):
        demo = DemoMode(self.config, self.path)
        frame = real()
        frame['status']['logging'] = {'active': False}
        shown, _ = self.step(demo, frame, 100.0)
        self.assertFalse(shown['rec'])  # the real logger's recording light, not the demo's
        no_gnss = real()
        no_gnss['sample']['values'].update(Lat=None, Lon=None)
        shown, _ = self.step(demo, no_gnss, 100.05)
        self.assertFalse(shown['gnss'])  # the real GNSS light (the demo's laps have positions)
        for k in range(1, 50):
            shown, _ = self.step(demo, real(), 100.0 + k / 10)
        self.assertEqual(shown['lap_now'], '0:04.9')
        self.step(demo, real(speed=20.0), 105.0)
        shown, _ = self.step(demo, real(), 106.0)
        self.assertEqual(shown['lap_now'], '0:00.0')  # from the top again

    def test_real_warning_ends_it(self):
        demo = DemoMode(self.config, self.path)
        shown = None
        for k in range(80):  # oil over 120 C for longer than the 5 s hold
            shown, state = self.step(demo, real(oil=125.0), 100.0 + k / 10)
        self.assertTrue(state['warn'])
        self.assertIsNone(shown)

    def test_no_file_no_demo(self):
        demo = DemoMode(self.config, Path(self.folder.name) / 'missing.json')
        shown, _ = self.step(demo, real(), 100.0)
        self.assertIsNone(shown)


if __name__ == '__main__':
    unittest.main()
