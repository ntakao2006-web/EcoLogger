"""The parked demo of EcoCapture DASH (2026-12-05): while the car stands, the screen plays laps that were
really driven (SUGO 11/8: lap 30 then the best lap, 31), so that people at the track can see how the dash
moves. Asked for from the phone ("EcoLogger 操作" -> LTE -> EcoCapture's `dash_demo` command, which puts
`dash_demo: true` in /api/telemetry's status until it is switched off or the car moves).

The demo is shown only while all of these hold, and the real screen comes back at once when one fails:
  - EcoCapture asks for it (status.dash_demo)
  - live values from the logger, with a speed (GNSS, else the car's), under DEMO_MAX_KMH
  - no real warning on (oil pressure, temperatures): a warning is never hidden behind the demo
The laps are played into a DashModel of their own (a fresh one each time round), so the real lap reference,
warnings and lap clock are not touched; the real model goes on being fed underneath. The first lap is fed in
at once, unseen, so that what is shown starts on the second (the best lap) with the gap to the first already
running: nobody watches two minutes of a blank gap. The lights along the
bottom (recording, video, sending, GNSS, sensors, battery) are the real ones, and a blue plate there says that it is the demo.

The laps: ~/.config/ecocapture-dash-demo.json, made on the PC by tools/dev/dash_demo/make_demo_laps.py
from a LOG_*.csv (it holds positions, so it stays out of the repository). No file: no demo.
"""
from __future__ import annotations

import json
from pathlib import Path

from dash_model import DashModel, number

DEMO_PATH = Path.home() / '.config' / 'ecocapture-dash-demo.json'
DEMO_MAX_KMH = 5.0  # the car counts as standing under this (GNSS jitters about 1 km/h when parked)
# the lights along the bottom and the clock: always the real logger's, never the demo's
REAL_KEYS = ('rec', 'video', 'video_kind', 'send', 'send_kind', 'gnss', 'oil_sensor', 'press_sensor', 'sensor', 'batt', 'clock')
HOLD_S = 10.0  # after the last lap: the next lap begun, the last lap's time and its gain on the lap before


def load_laps(path=DEMO_PATH):
    """The demo file, checked, or None."""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        fields, rate, laps = data['fields'], float(data['rate_hz']), data['laps']
        if not laps or rate <= 0 or any(len(lap['frames']) < 10 or float(lap['time_s']) <= 0 for lap in laps):
            return None
        return {'title': str(data.get('title') or ''), 'fields': list(fields), 'rate_hz': rate,
                'laps': [{'time_s': float(lap['time_s']), 'frames': lap['frames']} for lap in laps]}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def standing(frame):
    """Live values from the logger say the car stands (no speed known: not standing)."""
    status = (frame or {}).get('status') or {}
    sample = (frame or {}).get('sample') or {}
    if not status.get('connected') or not sample:
        return False
    values, can = sample.get('values') or {}, sample.get('can_signals') or {}
    speed = number(values.get('GPSSpeed'))
    if speed is None:
        speed = number(can.get('Speed')) if number(can.get('Speed')) is not None else number(values.get('Speed'))
    return speed is not None and speed < DEMO_MAX_KMH


class Replay:
    """The laps one after the other, then HOLD_S of the next lap, round and round. What is shown each time
    round starts after the first lap (`skip`, fed in unseen by DemoMode) when there is more than one."""

    def __init__(self, laps, start):
        self.laps, self.start = laps, start
        self.times = [lap['time_s'] for lap in laps['laps']]
        self.skip = self.times[0] if len(self.times) > 1 else 0.0
        self.shown_s = sum(self.times) + HOLD_S - self.skip

    def at(self, now):
        """(time round, seconds into the laps: from skip to the end of the hold)"""
        t = max(0.0, now - self.start)
        return int(t // self.shown_s), self.skip + t % self.shown_s

    def values(self, lap, into):
        frames = self.laps['laps'][lap]['frames']
        row = frames[min(len(frames) - 1, int(into * self.laps['rate_hz']))]
        return {name: row[k] for k, name in enumerate(self.laps['fields']) if k < len(row)}

    def frame(self, turn, t, status):
        """An /api/telemetry envelope for t seconds into the laps, with the real logger's status."""
        times, begin, j = self.times, 0.0, 0
        while j < len(times) and begin + times[j] <= t:
            begin += times[j]
            j += 1
        into = t - begin
        done = times[:j]
        lap = {'CurrentLap': j + 1, 'LapCount': j, 'ElapsedTime': into / 60, 'RaceTime': t / 60,
               'LapTime': done[-1] / 60 if done else None, 'BestLap': min(done) / 60 if done else None,
               'LapDiffS': round(done[-1] - done[-2], 3) if len(done) >= 2 else None, 'LastLapPit': False if done else None}
        # in the hold after the last lap the car goes on as on the first lap (the laps are consecutive on the track)
        values = self.values(j if j < len(times) else 0, into)
        return {'status': {**(status or {}), 'connected': True, 'age_ms': 0},
                'sample': {'values': values, 'can_signals': {}, 'lap': lap,
                           'mcu_ms': turn * 10_000_000 + int(t * 1000)}}


class DemoMode:
    """Decides, frame by frame, whether the demo is shown, and makes its screen."""

    def __init__(self, config, path=DEMO_PATH, loader=load_laps):
        self.config, self.path, self.loader = config, path, loader
        self.laps, self.loaded = None, False
        self.replay, self.model, self.turn = None, None, None

    def wanted(self, frame):
        return bool(((frame or {}).get('status') or {}).get('dash_demo'))

    def stop(self):
        self.replay = self.model = self.turn = None

    def state(self, frame, real_state, now):
        """The demo's screen, or None for the real one (and the demo starts from the top next time)."""
        if not self.wanted(frame) or not standing(frame) or real_state.get('warn'):
            self.stop()
            return None
        if not self.loaded:  # read when first asked for, once
            self.laps, self.loaded = self.loader(self.path), True
        if self.laps is None:
            return None
        if self.replay is None:
            self.replay = Replay(self.laps, now)
        replay, status = self.replay, (frame or {}).get('status')
        turn, t = replay.at(now)
        if turn != self.turn:  # each time round from a clean model: lap 2 is measured against lap 1 again
            self.model, self.turn = DashModel(self.config, None), turn
            step = 1 / self.laps['rate_hz']
            for k in range(int(replay.skip / step)):  # the first lap, unseen, as if it had just been driven
                self.model.update(replay.frame(turn, k * step, status), now - replay.skip + k * step)
        state, _sound = self.model.update(replay.frame(turn, t, status), now)
        state.update({key: real_state.get(key) for key in REAL_KEYS})
        state['demo'] = f'デモ {self.laps["title"]}'.strip()
        return state
