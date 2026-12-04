"""車載画面DASHの「停車中のデモ」で流す周を、本体のeMMCの走行記録（LOG_*.csv）から抜き出す（2026-12-05）。

    python tools/dev/dash_demo/make_demo_laps.py <LOG_*.csv> --laps 30 31 --title "SUGO 11/8" --out <出す先.json>

--laps に続けて並べた周を、その順に1本の再生にする（ふつうは「ベストの1つ前の周」と「ベストラップ」。
2周目の間、ベスト比のバーが1周目より速い側へ伸びていくのが見せどころ）。10 Hzに間引き、
DASHが使う値（速度・回転数・位置・油温・水温・電圧）だけを残す。

出すファイルは位置を含むので、リポジトリには入れない（drive_logs/ の下へ出し、本体の
~/.config/ecocapture-dash-demo.json へ置く）。読む側は RaceCapture-UNOQ/dash_demo.py。
"""
import argparse
import csv
import json
import math
from pathlib import Path

RATE_HZ = 10
KEEP = ('GPSSpeed', 'Speed', 'RPM', 'Lat', 'Lon', 'OilTemp', 'WaterTemp', 'BatteryVolt')


def number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def read_laps(path, wanted):
    """{周の番号: [(STM32の時刻 s, {値}), ...]} と {周の番号: 公式のラップタイム s}。
    公式のタイムは、次の周の最初の行のLapTime（本体がGNSSの時刻で計った値）。"""
    wanted = {str(n) for n in wanted}
    rows, official, prev = {}, {}, None
    with open(path, newline='', encoding='utf-8') as stream:
        for row in csv.DictReader(stream):
            lap = row.get('CurrentLap')
            if lap != prev and prev in wanted and number(row.get('LapTime')) is not None:
                official[prev] = number(row['LapTime']) * 60
            prev = lap
            if lap not in wanted:
                continue
            t = int(row['mcu_ms']) / 1000  # 1行ごとの時刻（host_utcは届いた束の時刻で、束ごとに同じ）
            rows.setdefault(lap, []).append((t, {k: number(row.get(k)) for k in KEEP}))
    return rows, official


def thin(rows, time_s):
    """10 Hzに間引く（各コマに、その時刻にいちばん近い行）。始まりを0秒にする。STM32の時計は
    GNSSより0.27%ほど遅い（SUGO 11/8の30・31周目が、どちらも公式より0.3秒短い）ので、周の長さを
    公式のタイムに伸ばしてから間引く。"""
    t0, t1 = rows[0][0], rows[-1][0] + 0.01
    stretch = time_s / (t1 - t0)
    out, i = [], 0
    for k in range(int(time_s * RATE_HZ)):
        at = t0 + k / RATE_HZ / stretch
        while i + 1 < len(rows) and abs(rows[i + 1][0] - at) <= abs(rows[i][0] - at):
            i += 1
        values = rows[i][1]
        out.append([None if values[name] is None else round(values[name], 7 if name in ('Lat', 'Lon') else 2)
                    for name in KEEP])
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('log')
    parser.add_argument('--laps', type=int, nargs='+', required=True)
    parser.add_argument('--title', required=True, help='画面に出す名前（例 "SUGO 11/8"）')
    parser.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    found, official = read_laps(args.log, args.laps)
    laps = []
    for n in args.laps:
        rows = found.get(str(n))
        if not rows or len(rows) < 100:
            raise SystemExit(f'{n}周目が記録に見つからない')
        if str(n) not in official:
            raise SystemExit(f'{n}周目のラップタイムが記録に無い（次の周まで記録されていない）')
        time_s = round(official[str(n)], 3)
        frames = thin(rows, time_s)
        laps.append({'no': n, 'time_s': time_s, 'frames': frames})
        print(f'{n}周目: {time_s:.3f} 秒（STM32の時計で {rows[-1][0] - rows[0][0] + 0.01:.2f} 秒）・{len(frames)} コマ')
    data = {'schema': 1, 'title': args.title, 'rate_hz': RATE_HZ, 'fields': list(KEEP), 'source': Path(args.log).name,
            'laps': laps}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, separators=(',', ':')), encoding='utf-8')
    print(f'{out}（{out.stat().st_size // 1024} KiB）')


if __name__ == '__main__':
    main()
