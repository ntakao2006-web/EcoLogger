"""惰性で走る四輪（majesta）の計算の芯（ER-11-21・ER-8-11）：加速をやめる速度と再加速する速度の組から、周の平均速度を当てる。

majesta は、加速して「やめる速度」まで上げ、惰性で「再加速する速度」まで落とすことをくり返す。速度が1 km/h変わるのに
かかる秒を、惰性と加速に分けて速度ごとの表にしておくと、上下の速度の組の1往復の時間と距離が足し算で出る。
  時間 = Σ（惰性の秒 + 加速の秒）    平均速度 = Σ（その幅の真ん中の速度 × 時間）÷ 時間
坂・風・コーナーは表に平均でしか入っていない（表を作ったのと同じコースの、同じ車の話）。

同じ計算がドライバーのアプリ（android-logger の Glide.kt）にもある。直したら両方をそろえ、見本 tools/dev/parity/glide.json で確かめる
（tools/dev/parity/make_glide.py）。5Bの live_bridge.py からも使えるよう、標準ライブラリだけで書く。

表を走行の記録（drive_logs/ecu_handoff_motegi_202610/csv/ の majesta のCSV）から作り直す・別の走行で確かめる：
    python tools/home_telemetry/glide.py table  <練習のCSV>
    python tools/home_telemetry/glide.py check  <本番のCSV>      周ごとに、山と谷から当てた平均と実際の平均を並べる
"""
import csv
import math
import sys

FIRST_KMH = 10      # 表の最初の幅（10〜11 km/h）
# (惰性の秒, 加速の秒)、1 km/hの幅ごと。2026-10-24のもてぎの練習走行（7周）から `glide.py table` で作った。
MAJESTA = (
    (3.13, 0.9),  # 10
    (3.5, 0.45),  # 11
    (3.29, 0.54),  # 12
    (3.24, 0.43),  # 13
    (3.77, 0.39),  # 14
    (4.04, 0.58),  # 15
    (3.89, 0.45),  # 16
    (3.82, 0.51),  # 17
    (4.77, 0.46),  # 18
    (3.22, 0.44),  # 19
    (3.64, 0.37),  # 20
    (3.5, 0.29),  # 21
    (3.13, 0.3),  # 22
    (2.94, 0.25),  # 23
    (3.01, 0.25),  # 24
    (3.45, 0.25),  # 25
    (3.54, 0.22),  # 26
    (3.19, 0.23),  # 27
    (3.17, 0.23),  # 28
    (2.83, 0.22),  # 29
    (2.73, 0.23),  # 30
    (2.39, 0.23),  # 31
    (2.37, 0.23),  # 32
    (2.1, 0.25),  # 33
    (2.06, 0.27),  # 34
    (1.98, 0.32),  # 35
    (1.97, 0.35),  # 36
    (1.92, 0.28),  # 37
    (1.97, 0.38),  # 38
    (1.74, 0.5),  # 39
    (1.71, 0.33),  # 40
    (1.73, 0.47),  # 41
)
HYSTERESIS_KMH = 3.0    # 山・谷とみなす速度の戻り
MIN_PASSES = 3.0        # 表に入れる幅は、惰性・加速とも3回ぶん以上通ったもの


def _bins(table, low, high):
    """[low, high] にかかる幅を (幅のうち使う分, 真ん中の速度, 惰性の秒, 加速の秒) で。表の外はいちばん近い幅の値で延ばす"""
    out = []
    for k in range(math.floor(low), math.ceil(high)):
        a, b = max(low, k), min(high, k + 1)
        if b > a:
            coast, power = table[min(max(k - FIRST_KMH, 0), len(table) - 1)]
            out.append((b - a, (a + b) / 2, coast, power))
    return out


def cycle(table, stop_kmh, restart_kmh):
    """やめる・再加速の1往復の (平均速度 km/h, 秒, m)。やめる速度が再加速の速度より上でなければ None"""
    if not 0 <= restart_kmh < stop_kmh:
        return None
    seconds = weighted = 0.0
    for part, middle, coast, power in _bins(table, restart_kmh, stop_kmh):
        t = part * (coast + power)
        seconds += t
        weighted += t * middle
    return weighted / seconds, seconds, weighted / 3.6


def restart_for(table, stop_kmh, target_kmh):
    """やめる速度を決めたとき、平均が目標になる再加速の速度（km/h）。

    表のある範囲（FIRST_KMH 以上、やめる速度の1 km/h下まで）で届かなければ None
    （None は「この組では目標にならない」。遅すぎる目標も速すぎる目標もある）。"""
    low, high = float(FIRST_KMH), stop_kmh - 1.0
    if high <= low or not cycle(table, stop_kmh, low)[0] <= target_kmh <= cycle(table, stop_kmh, high)[0]:
        return None
    for _ in range(40):     # 再加速の速度を上げると平均は必ず上がるので、二分で探せる
        middle = (low + high) / 2
        if cycle(table, stop_kmh, middle)[0] < target_kmh:
            low = middle
        else:
            high = middle
    return (low + high) / 2


# ---------------------------------------------------------------- 走行の記録から
def read(path):
    """CSVの新しい測位の行の [(秒, km/h, 周の番号)]。周の番号はスタート前が0"""
    with open(path, encoding='utf-8-sig', newline='') as f:
        return [(float(r['t_s']), float(r['gnss_speed_kmh']), int(r['current_lap'] or 0))
                for r in csv.DictReader(f) if r['gnss_new'] == '1' and r['gnss_speed_kmh']]


def smooth(values, half=5):
    """前後 half 点の平均（10 Hzで約1秒）"""
    out = []
    for i in range(len(values)):
        part = values[max(0, i - half):i + half + 1]
        out.append(sum(part) / len(part))
    return out


def turns(speed, rows):
    """スタートからゴールまでの山と谷の [(山か, 行の番号)]"""
    out, up = [], True
    racing = [i for i, r in enumerate(rows) if r[2] > 0]
    best = racing[0]
    for i in racing:
        if (speed[i] > speed[best]) if up else (speed[i] < speed[best]):
            best = i
        elif abs(speed[i] - speed[best]) > HYSTERESIS_KMH:
            out.append((up, best))
            up, best = not up, i
    return out


def make_table(rows):
    """山→谷を惰性、谷→山を加速として、1 km/hの幅ごとの秒を平均する"""
    speed = smooth([r[1] for r in rows])
    spent, passes = ({}, {}), ({}, {})
    marks = turns(speed, rows)
    for (peak, i), (_, j) in zip(marks, marks[1:]):
        kind = 0 if peak else 1
        for n in range(i, j):
            k = math.floor(speed[n])
            spent[kind][k] = spent[kind].get(k, 0.0) + rows[n + 1][0] - rows[n][0]
        for part, middle, _, _ in _bins(((0, 0),), *sorted((speed[i], speed[j]))):
            k = math.floor(middle)
            passes[kind][k] = passes[kind].get(k, 0.0) + part
    out, k = [], FIRST_KMH
    while all(passes[kind].get(k, 0) >= MIN_PASSES for kind in (0, 1)):
        out.append(tuple(round(spent[kind].get(k, 0.0) / passes[kind][k], 2) for kind in (0, 1)))
        k += 1
    if not out:
        raise ValueError(f'{FIRST_KMH} km/h の幅を通った回数が足りないので、表を作れません')
    return out


def check(table, rows):
    """周ごとの (周, 実際の平均, 山と谷から当てた平均)。周の頭・終わりの半端な上り下りも、そこまでの速度で数える"""
    speed, out = smooth([r[1] for r in rows]), []
    marks = [i for _, i in turns(speed, rows)]
    for lap in range(1, max(r[2] for r in rows) + 1):
        at = [i for i, r in enumerate(rows) if r[2] == lap]
        first, last = at[0], at[-1]
        real = sum((rows[i][1] + rows[i + 1][1]) / 2 * (rows[i + 1][0] - rows[i][0]) for i in range(first, last))
        points = [first] + [i for i in marks if first < i < last] + [last]
        seconds = weighted = 0.0
        for i, j in zip(points, points[1:]):
            kind = 2 if speed[j] < speed[i] else 3
            for b in _bins(table, *sorted((speed[i], speed[j]))):
                seconds += b[0] * b[kind]
                weighted += b[0] * b[kind] * b[1]
        out.append((lap, real / (rows[last][0] - rows[first][0]), weighted / seconds))
    return out


def main(argv):
    if len(argv) != 2 or argv[0] not in ('table', 'check'):
        print(__doc__)
        return 2
    rows = read(argv[1])
    if argv[0] == 'table':
        for k, (coast, power) in enumerate(make_table(rows), FIRST_KMH):
            print(f'    ({coast}, {power}),  # {k}')
    else:
        for lap, real, guess in check(MAJESTA, rows):
            print(f'{lap}周目  実際 {real:.2f}  当てた値 {guess:.2f}  差 {guess - real:+.2f} km/h')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
