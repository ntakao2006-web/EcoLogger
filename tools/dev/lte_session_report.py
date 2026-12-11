"""本体のLTEの送信の記録（podium-events.jsonl）をまとめる（SP-32-1：高速道路でつなぎ直しが減ったか）。

使い方：
  python tools/dev/lte_session_report.py --from "2026-12-10 20:46" --to "2026-12-10 21:03"
      本体（ssh unoq）の podium-events.jsonl と .1 を読む。時刻は日本時間
  python tools/dev/lte_session_report.py --file <写したjsonl> [...] --from ... --to ...
出すもの：
  - 区間のつなぎ直し（session_end）の数と、10分あたりの数（12/10 20:46〜21:03 は17分で13本＝直す前の基準）
  - 1本ずつ：終わった時刻・理由・つながっていた秒・送った行・止めた回数（holds）と秒（hold_s）・
    返事の来ていない最大（unacked_max）・電波（rsrp・rsrq・sinr）・次に値が届くまでの秒
"""
import argparse
import datetime as dt
import json
import subprocess
import sys

JST = dt.timezone(dt.timedelta(hours=9))


def load(files):
    lines = []
    if files:
        for f in files:
            with open(f, encoding="utf-8", errors="replace") as fh:
                lines += fh.read().splitlines()
    else:
        cmd = ["ssh", "-o", "ConnectTimeout=10", "unoq",
               "cat ~/ecocapture-v2-data/podium-events.jsonl.1 ~/ecocapture-v2-data/podium-events.jsonl 2>/dev/null"]
        out = subprocess.run(cmd, capture_output=True, timeout=120)
        if out.returncode and not out.stdout:
            sys.exit("本体から読めなかった：" + out.stderr.decode(errors="replace"))
        lines = out.stdout.decode("utf-8", errors="replace").splitlines()
    ev = []
    for l in lines:
        l = l.strip()
        if not l.startswith("{"):
            continue
        try:
            ev.append(json.loads(l))
        except ValueError:
            pass
    ev.sort(key=lambda e: e.get("t", 0))
    return ev


def when(s):
    return dt.datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=JST).timestamp()


def hm(t):
    return dt.datetime.fromtimestamp(t, JST).strftime("%m-%d %H:%M:%S")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", nargs="*")
    ap.add_argument("--from", dest="t0", required=True, help='日本時間 "YYYY-MM-DD HH:MM"')
    ap.add_argument("--to", dest="t1", required=True)
    a = ap.parse_args()
    t0, t1 = when(a.t0), when(a.t1)
    ev = load(a.file)
    start = None
    ends = []
    for i, e in enumerate(ev):
        t = e.get("t", 0)
        if e.get("event") == "first_frame":
            start = t
        if e.get("event") != "session_end" or not (t0 <= t <= t1):
            continue
        nxt = next((x.get("t") for x in ev[i + 1:] if x.get("event") == "first_frame"), None)
        s = e.get("lte_send") or {}
        r = e.get("radio") or {}
        ends.append((t, e.get("reason"), (t - start) if start and start < t else None, e.get("frames"),
                     s.get("holds"), s.get("hold_s"), s.get("unacked_max"),
                     r.get("rsrp"), r.get("rsrq"), r.get("sinr"), (nxt - t) if nxt else None))
        start = None
    minutes = (t1 - t0) / 60
    print(f"{a.t0}〜{a.t1}（{minutes:.0f}分）：つなぎ直し {len(ends)}本、10分あたり {len(ends) / minutes * 10 if minutes else 0:.1f}本"
          "（直す前の基準：12/10 20:46〜21:03 は17分で13本＝7.6本）")
    for t, reason, up, frames, holds, hold_s, unacked, rsrp, rsrq, sinr, gap in ends:
        f = lambda v, fmt="{}": "-" if v is None else fmt.format(v)
        print(f"  {hm(t)}  {reason}  つながり{f(up, '{:.0f}')}秒 行{f(frames)}  止めた{f(holds)}回/{f(hold_s)}秒 未返事最大{f(unacked)}B"
              f"  rsrp{f(rsrp)} rsrq{f(rsrq)} sinr{f(sinr)}  次の値まで{f(gap, '{:.0f}')}秒")


if __name__ == "__main__":
    main()
