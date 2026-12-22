"""Replay the logger's own lap timing and the DASH over recorded runs (TS-4-1, 2026-12-22).

Feeds the GNSS fixes of the body's eMMC logs (LOG_*.csv) through the same EcoCapture-Web/lap.py with a course
setting (tools/setups/courses/<id>.json) and the same RaceCapture-UNOQ/dash_model.py, so these can be checked
from the records without the car:
  - every control-line pass: its offset from the line's centre (m, + to the right of travel) and speed, and
    whether it was taken as the pit lane (pit_offset_m / pit_max_kmh)
  - the laps against what the logger itself recorded (LapCount / LapTime in the log)
  - what the DASH showed: the gap to the best lap at the end of each lap (should be the lap minus the best),
    how much of the lap it was shown while moving, the last lap's note (+/- the lap before, or PIT) and the
    strip on the next lap (PIT OUT, sector)

  python tools/dev/lap_replay.py --course fuji drive_logs/20261219/run02_1204/v2_emmc/LOG_*.csv ...
  python tools/dev/lap_replay.py --course sugo --pit-offset 21 --no-dash <logs>   # try another pit_offset_m

Logs are taken in name order (= time order) and treated as one day: lap.py's state carries over a power cycle
as on the body (lap.json). Reads only; writes nothing in the repository. The logs hold positions: they stay in
drive_logs/ (not in git), and so does anything printed from them.
"""
import argparse
import json
import math
import sys
import tempfile
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / 'EcoCapture-Web'), str(REPO / 'RaceCapture-UNOQ')]
import lap as lapmod  # noqa: E402
import dash_model as dm  # noqa: E402

COLS = ('mcu_ms', 'Lat', 'Lon', 'GPSSpeed', 'Yaw', 'gnss_utc', 'gnss_itow_ms', 'gnss_hacc_m', 'RPM', 'OilTemp',
        'WaterTemp', 'LapCount', 'LapTime')


def num(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else v


def signed(text):
    """dash_model.fmt_signed back to a number (it writes U+2212 for minus)."""
    try:
        return float(str(text).replace('+', '').replace('\u2212', '-'))
    except ValueError:
        return None


def jst(utc_ms):
    return pd.Timestamp(utc_ms, unit='ms', tz='UTC').tz_convert('Asia/Tokyo').strftime('%m-%d %H:%M:%S')


def replay(course, logs, pit_offset=None, dash=True):
    line = json.loads((REPO / 'tools/setups/courses' / f'{course}.json').read_text(encoding='utf-8'))['line']
    if pit_offset is not None:
        line['pit_offset_m'] = pit_offset
    tmp = Path(tempfile.mkdtemp())
    timer = lapmod.LapTimer(tmp)
    timer.configure(lapmod.LapLine.model_validate(line))
    model = dm.DashModel(dict(dm.DEFAULTS), tmp / 'lapref.json') if dash else None
    frames, logged = [], []
    for log in sorted(logs, key=lambda p: Path(p).name):
        df = pd.read_csv(log, usecols=lambda c: c in COLS, low_memory=False)
        timer.forget_motion()
        fix = df[df['gnss_itow_ms'].notna() & (df['gnss_itow_ms'] != df['gnss_itow_ms'].shift())]
        for r in fix.itertuples(index=False):
            sample = {'values': {'Lat': num(r.Lat), 'Lon': num(r.Lon), 'GPSSpeed': num(r.GPSSpeed), 'Yaw': num(r.Yaw)},
                      'gnss_itow_ms': int(r.gnss_itow_ms), 'gnss_hacc_m': num(r.gnss_hacc_m),
                      'gnss_utc': r.gnss_utc if isinstance(r.gnss_utc, str) else None}
            values = timer.update(sample)
            if num(getattr(r, 'LapTime', None)) is not None:
                logged.append((int(r.LapCount), round(r.LapTime * 60, 3)))
            if model is None:
                continue
            frame = {'status': {'connected': True},
                     'sample': {'values': sample['values'], 'lap': values, 'mcu_ms': r.mcu_ms, 'gnss_utc': sample['gnss_utc'],
                                'can_signals': {'RPM': num(r.RPM), 'OilTemp': num(r.OilTemp), 'WaterTemp': num(r.WaterTemp)}}}
            state, _ = model.update(frame, r.mcu_ms / 1000)
            frames.append({'lap': values['CurrentLap'], 'kmh': num(r.GPSSpeed), 'delta': signed(state['delta']),
                           'note': state['last_note'], 'notice': state['notice']})
    return timer.state, sorted(set(logged)), pd.DataFrame(frames)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--course', required=True, help='tools/setups/courses/<id>.json')
    ap.add_argument('--pit-offset', type=float, help='try this pit_offset_m instead of the course setting')
    ap.add_argument('--no-dash', action='store_true', help='the passes and laps only (quicker)')
    ap.add_argument('logs', nargs='+')
    args = ap.parse_args(argv)
    state, logged, frames = replay(args.course, args.logs, args.pit_offset, not args.no_dash)

    print('control-line passes (offset m: + right of travel)')
    for p in state['passes']:
        print(f"  {jst(p['utc_ms'])}  {p['offset_m']:+6.1f} m  {p['kmh'] if p['kmh'] is not None else '--':>6} km/h  {'PIT' if p['pit'] else ''}")
    laps = state['laps']
    mine = [(lap['n'], lap['s']) for lap in laps]
    if logged:
        last = {}
        for n, s in logged:
            last[n] = s
        same = all(abs(last.get(n, -1) - s) < 0.002 for n, s in mine if n in last)
        print(f"laps: {len(laps)} here, {len(last)} in the log; {'the same' if same else 'NOT the same'} times")

    best, rows = None, []
    for lap in laps:
        row = {'lap': lap['n'], 's': lap['s'], 'pit': lap['pit']}
        if not frames.empty:
            cur, after = frames[frames['lap'] == lap['n']], frames[frames['lap'] == lap['n'] + 1]
            moving = cur[cur['kmh'].fillna(0) > 30]
            row.update(expect=None if best is None else round(lap['s'] - best, 2),
                       dash_end=cur['delta'].dropna().iloc[-1] if cur['delta'].notna().any() else None,
                       shown=round(moving['delta'].notna().mean(), 3) if len(moving) else None,
                       note=after['note'].iloc[5] if len(after) > 5 else None,
                       next_strip=after['notice'].iloc[5] if len(after) > 5 else None)
        rows.append(row)
        best = lap['s'] if best is None else min(best, lap['s'])
    print(pd.DataFrame(rows).to_string(index=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
