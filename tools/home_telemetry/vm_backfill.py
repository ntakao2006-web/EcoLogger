"""One-off: push stored telemetry files into VictoriaMetrics again (2026-12-05: the disk filled
and VictoriaMetrics was read-only 12:06-23:14 JST, so live_bridge dropped those points).
Usage: python3 vm_backfill.py <file.jsonl>...   (run in ~/home_telemetry; dedup makes repeats harmless)"""
import sys, os
sys.path.insert(0, os.path.expanduser('~/home_telemetry'))
import live_bridge as lb

URL = 'http://127.0.0.1:8428/write'
total = 0
for path in sys.argv[1:]:
    room = os.path.basename(os.path.dirname(path))
    f = lb.Follower(path, from_start=True)
    pace = lb.Pace(None)
    points = f.poll()
    lines = []
    for ts, fields in points:
        fields = pace.add(ts, fields)
        for e in pace.events:
            tags = {'room': room, 'lap': f"{e['lap']:02d}", 'kind': e['kind'], 'race': e['race'],
                    'seconds': '-' if e['lap_s'] is None else f"{e['lap_s']:.1f}",
                    'avg': '-' if e['avg'] is None else f"{e['avg']:.1f}"}
            lines.append(lb.line_protocol('ecorun_lap', tags, {'at': float(e['at_ms'])}, e['at_ms']))
        pace.events.clear()
        lines.append(lb.line_protocol('ecorun', {'room': room}, fields, ts))
    for i in range(0, len(lines), 2000):
        lb.http_post(URL, '\n'.join(lines[i:i + 2000]) + '\n')
    total += len(lines)
    print(os.path.basename(path), len(points), 'points', len(lines), 'lines')
print('total lines', total)
