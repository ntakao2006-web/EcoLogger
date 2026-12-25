r"""油圧（PICの0x580のPRESS）の揺れを回転数ごとに出し、CANの取りこぼしを数える（読むだけ）。

PICのファームv10とv11を同じ計算で比べるために作った（SG-4-3、2026-12-25）。
  揺れ：0.1秒ごとの値から、前後9点（約0.9秒）の平均を引いた残りの標準偏差。平均に自分も入る分を直す（√(9/8)倍）。
        9点の間に回転数が300 rpmより大きく動いた所は使わない
  取りこぼし：車のCANは0x211のbyte7、センサーハブは0x581のbyte3（どちらも1フレームごとに+1）の飛び

  python tools/dev/oil_press_ripple.py <...>.can.jsonl [...]      # PCに回収したeMMCのCAN生ログ
  本体で流すとき（記録中でもよい。優先度を下げる）：
  grep -E '^\[[0-9]+, (1, (513|529)|2, (1408|1409)),' <...>.can.jsonl | nice -n 19 python3 oil_press_ripple.py -
"""
import collections
import re
import statistics
import sys

WANTED = re.compile(r"^\[\d+, (?:1, (?:513|529)|2, (?:1408|1409)),")
ZERO, SCALE = 533.0, 5 / 4095 * 225.47  # tools/setups/vehicles/ncec.json の OilPress と同じ


def read(lines):
    """(油圧の点 [(ms, ADC, rpm)], 飛び {id: [(ms, 進んだ数)]}, 件数 {id: n})"""
    rpm, last = 0.0, {}
    press, steps, count = [], collections.defaultdict(list), collections.Counter()
    for line in lines:
        if not WANTED.match(line):
            continue
        p = line.split(",")
        if len(p) != 6:
            continue  # 書きかけの最後の行
        ms, cid, data = int(p[0][1:]), int(p[2]), p[5].strip()[1:-2]
        if len(data) < 16:
            continue
        count[cid] += 1
        if cid == 0x201:
            rpm = int(data[0:4], 16) / 4
        elif cid == 0x580:
            press.append((ms, int(data[2:4] + data[0:2], 16), rpm))
        else:
            k = int(data[14:16] if cid == 0x211 else data[6:8], 16)
            if cid in last and (k - last[cid]) % 256 != 1:
                steps[cid].append((ms, (k - last[cid]) % 256))
            last[cid] = k
    return press, steps, count


def ripple(press):
    """{回転数の帯の下端: (点の数, 平均kPa, 揺れの標準偏差kPa)}"""
    resid, mean = collections.defaultdict(list), collections.defaultdict(list)
    for k in range(4, len(press) - 4):
        w = press[k - 4:k + 5]
        r = [x[2] for x in w]
        if w[-1][0] - w[0][0] > 1000 or min(r) < 500 or max(r) - min(r) > 300 or min(x[1] for x in w) < 560:
            continue
        v = [(x[1] - ZERO) * SCALE for x in w]
        m = sum(v) / 9
        band = int(sum(r) / 9 // 500 * 500)
        resid[band].append((v[4] - m) * (9 / 8) ** 0.5)
        mean[band].append(m)
    return {b: (len(resid[b]), statistics.fmean(mean[b]), statistics.pstdev(resid[b]))
            for b in sorted(resid) if len(resid[b]) >= 20}


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    for path in sys.argv[1:]:
        if path == "-":
            press, steps, count = read(sys.stdin)
        else:
            with open(path, encoding="utf-8", errors="replace") as f:
                press, steps, count = read(f)
        print(path)
        for band, (n, mean, sd) in ripple(press).items():
            print("  %d-%d rpm  %6d点  平均 %3.0f kPa  揺れ %.1f kPa" % (band, band + 500, n, mean, sd))
        for cid, name in ((0x211, "車のCAN"), (0x581, "センサーハブ")):
            lost = sum(s - 1 for _, s in steps[cid] if 2 <= s <= 100)
            if count[cid]:
                print("  %s 0x%03x: 受信 %d / 欠け %d（%.3f%%）" % (name, cid, count[cid], lost, 100 * lost / (count[cid] + lost)))


if __name__ == "__main__":
    main()
