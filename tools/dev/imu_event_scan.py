"""eMMCの記録（LOG_*.csv）から、IMU（BNO055）の様子がおかしい所を探す（SP-35）。

見るもの（imu_raw＝BNO055の0x08からの46バイト）：
  - frozen：同じimu_rawが続いた所（ふつうは数行。BNO055の中が止まると何秒も同じ値になる）
  - zero  ：imu_rawが全部0（BNO055が初期の状態＝CONFIGに戻った印。SP-35の直しのあとは長くて約1秒）
  - fail  ：imu_rawが空（STM32がIMUを読めなかった行）
見つけた所ごとに、前後の電圧（BatteryVolt）・回転数・車速・上下のG・行の数を並べる。

使い方：python tools/dev/imu_event_scan.py <CSVかフォルダー> [...] [--frozen-rows 30]
"""
import argparse
import csv
import glob
import os
import sys

csv.field_size_limit(10**7)


def files_of(paths):
    out = []
    for p in paths:
        if os.path.isdir(p):
            out += sorted(glob.glob(os.path.join(p, "**", "LOG_*.csv"), recursive=True))
        else:
            out += sorted(glob.glob(p))
    return [f for f in out if f.endswith(".csv")]


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def around(rows, i, ix, span=300):
    lo, hi = max(0, i - span), min(len(rows), i + span)
    seg = rows[lo:hi]
    def rng(col):
        vals = [x for x in (num(r[ix[col]]) for r in seg) if x is not None] if col in ix else []
        return f"{min(vals):.2f}〜{max(vals):.2f}" if vals else "-"
    return f"電圧 {rng('BatteryVolt')} V・回転 {rng('RPM')}・車速 {rng('Speed')}・上下G {rng('AccelZ')}"


def scan(path, frozen_rows):
    with open(path, newline="", encoding="utf-8", errors="replace") as fh:
        r = csv.reader(fh)
        try:
            head = next(r)
        except StopIteration:
            return []
        if "imu_raw" not in head:
            return []
        ix = {k: i for i, k in enumerate(head)}
        rows = [row for row in r if len(row) >= len(head)]
    k = ix["imu_raw"]
    events = []
    i = 0
    n = len(rows)
    while i < n:
        raw = rows[i][k]
        j = i
        while j + 1 < n and rows[j + 1][k] == raw:
            j += 1
        run = j - i + 1
        kind = None
        if raw == "":
            kind = "fail"
        elif set(raw) <= {"0"}:
            kind = "zero"
        elif run >= frozen_rows:
            kind = "frozen"
        if kind:
            t0, t1 = rows[i][ix["host_utc"]], rows[j][ix["host_utc"]]
            m0, m1 = num(rows[i][ix["mcu_ms"]]), num(rows[j][ix["mcu_ms"]])
            dur = (m1 - m0) / 1000 if m0 is not None and m1 is not None else None
            events.append((kind, t0, t1, run, dur, around(rows, i, ix)))
        i = j + 1
    return events, n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--frozen-rows", type=int, default=30, help="同じ値がこの行数以上続いたら frozen（100行≒1秒）")
    a = ap.parse_args()
    total = 0
    for f in files_of(a.paths):
        res = scan(f, a.frozen_rows)
        if not res:
            continue
        events, n = res
        total += n
        print(f"{os.path.relpath(f)}  {n}行  見つけた所 {len(events)}")
        for kind, t0, t1, run, dur, ctx in events[:20]:
            d = f"{dur:.2f}秒" if dur is not None else "?"
            print(f"  {kind:6s} {t0[:23]}〜{t1[11:23]}  {run}行 {d}  {ctx}")
        if len(events) > 20:
            print(f"  …ほか{len(events) - 20}件")
    print(f"合計 {total}行")


if __name__ == "__main__":
    sys.exit(main())
