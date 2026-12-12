#!/usr/bin/env python3
"""取付の向きの計算の見本（imu_mount.json）を作る・確かめる（RF-2-3、2026-12-13）。

    python tools/dev/parity/make_imu_mount.py           # 見本を書き直す
    python tools/dev/parity/make_imu_mount.py --check   # いまの imu_mount.py の答えと見本が同じか（違えば 1 で終わる）

センサーの軸を車の前後・左右・上下へ直す計算が2か所にある。同じ見本（場面ごとの入力）を2つの試験が読み、自分の答えが見本と同じかを見る。
  imu_mount.py  本体の EcoCapture（EcoCapture-Web/test_imu_mount.py の MountParityTest）
  Mount.kt      スマホ（android-logger/app/src/test/.../MountParityTest.kt）

見本の答えは imu_mount.py に計算させる（この道具は標準ライブラリと imu_mount.py だけを読む）。
Mount.kt は、ふだんは同じ答えを期待し、わざと違う所・食い違いだけ場面ごとに期待を書き換えて理由を添える（OVERRIDES）。
書き換えた期待は imu_mount.py では計算できないので、ここに手で書く。製品のコードは変えない。

全部の場面に掛かる違いが1つある（SYSTEMATIC）：上下の G（vehicle の3つ目）は、imu_mount.py は測った重力 g を引いて止まっていると0、
Mount.kt は引かずに止まっていると約1。Mount.kt の期待は imu_mount.py の答えに g/G を足して作る。

場面の種類（kind）：
  call   形の関数（dot・norm・unit・cross・horizontal・angle_deg）を1回ずつ呼ぶ（calls の1つずつに答えが1つ）
  mount  ImuMount / Mount に ops を順に入れる。答えは level・check・public の1つずつに1つ
ops（どちらの試験も同じ順に入れる）：
  ["row", 加速度[3] m/s², ジャイロ[3] °/s, 速さ km/h か null, n]
      0.1秒の行を n 回。imu_mount.py は100Hzの行を受けるので、同じ値を 10×n 回 add する。Mount.kt は onRow を n 回
  ["fix", 時刻 ms, 速さ m/s か null, 進む向き ° か null]
      imu_mount.py は on_fix(iTOW)、Mount.kt は onFix(UTC)
  ["level"]   imu_mount.py の level_now()、Mount.kt の calibrateNow()。答えは受けたか（true / false）
  ["clear"]   clear() / clearCalibration()
  ["check", [加速度[3], ...]]
      その時の up・manual・moved・forward_weight・learned・forward と、渡した加速度ごとの vehicle（車の前後・左右・上下 G）
  ["public"]  imu_mount.py の public() の角度（tilt_deg・forward_from_x_deg）。Mount.kt に同じものは無い（場面ごと対象外）
"""
import argparse
import copy
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = HERE / 'imu_mount.json'
sys.path.insert(0, str(ROOT / 'EcoCapture-Web'))
import imu_mount as im  # noqa: E402

G = im.G
TOL = 1e-9          # 小数の比べの幅：|答え−期待| ≤ TOL×max(1, |期待|)
Z, X = [0.0, 0.0, 1.0], [1.0, 0.0, 0.0]
STILL = [0.0, 0.0, 0.0]


def g_of(up):
    return [G * u for u in up]


def tilt_about_x(deg):
    a = math.radians(deg)
    return [0.0, math.sin(a), math.cos(a)]


def row(accel, n, speed=0.0, gyro=STILL):
    return ['row', list(accel), list(gyro), speed, n]


def check(*accels):
    return ['check', [list(a) for a in accels]]


def drive(fwd, up=Z, steps=30, fix_ms=1000, rows_per_fix=10, heading=lambda k: 90.0, t0=100000, v0=5.0):
    """直線で加速 0.6 m/s²・減速 0.5 m/s² を1秒ずつくり返す。GNSS は fix_ms おき、その間に0.1秒の行を rows_per_fix 回"""
    ops = []
    t, v = t0, v0
    ops.append(['fix', t, v, heading(0)])
    per_s = 1000 // fix_ms
    for k in range(steps):
        acc = 0.6 if k % 2 == 0 else -0.5
        for _ in range(per_s):
            ops.append(row([G * up[i] + fwd[i] * acc for i in range(3)], rows_per_fix, speed=v * 3.6))
            t += fix_ms
            v += acc / per_s
            ops.append(['fix', t, v, heading(k)])
    return ops


def fix_pair(t, v, heading, n_rows, accel):
    """前の点から n_rows 行あけて次の点（行の速さは次の点の速さ。測位が切れたときは30 km/h）"""
    return [row(accel, n_rows, speed=30.0 if v is None else v * 3.6), ['fix', t, v, heading]]


# ---------------------------------------------------------------- 場面
def cases():
    c = []
    # ---- 形の関数
    c.append(dict(id='helpers_angle', title='2つの向きの角度（同じ・直角・反対・長さが違う・acos の端を丸めて出さない）', kind='call', calls=[
        ['angle_deg', Z, Z], ['angle_deg', X, [0.0, 1.0, 0.0]], ['angle_deg', Z, [0.0, 0.0, -1.0]],
        ['angle_deg', [0.0, 0.0, 9.8], [0.0, 0.5, 9.8]], ['angle_deg', [1e8, 1.0, 0.0], [1e8, 1.0, 0.0]],
        ['angle_deg', [0.1, 0.2, 0.3], [0.1, 0.2, 0.3]], ['angle_deg', tilt_about_x(10.0), Z]]))
    c.append(dict(id='helpers_vectors', title='内積・長さ・単位・外積・水平の成分', kind='call', calls=[
        ['dot', [1.0, 2.0, 3.0], [4.0, -5.0, 6.0]], ['norm', [3.0, 4.0, 12.0]], ['unit', [0.0, 3.0, 4.0]],
        ['cross', X, [0.0, 1.0, 0.0]], ['cross', [0.0, 1.0, 0.0], Z], ['cross', [1.0, 2.0, 3.0], [-2.0, 0.5, 4.0]],
        ['horizontal', [1.0, 2.0, 3.0], Z], ['horizontal', [0.0, 0.0, -1.0], im.unit([1.0, 2.0, 2.0])]]))
    c.append(dict(id='helpers_unit_zero', title='長さ0の単位ベクトル', kind='call', calls=[['unit', [0.0, 0.0, 0.0]]]))

    # ---- 1G（上の向き）を取る
    probe = [[0.2 * G, -0.5 * G, 1.1 * G], [0.0, 0.0, G], [1.0, 2.0, 3.0]]
    c.append(dict(id='flat_auto_level', title='水平（センサーのZが上）：止まって2秒で1G。前方は覚える前の仮定', kind='mount', ops=[
        row(g_of(Z), 19), check(*probe), row(g_of(Z), 1), check(*probe)]))
    side = [[G, -0.5 * G, -0.2 * G], [G, 0.0, 0.0], [1.0, 2.0, 3.0]]
    c.append(dict(id='side_mount', title='横倒し（センサーのXが上）。前方の仮定は両方とも−Z', kind='mount', ops=[
        row(g_of(X), 20), check(*side)]))
    up80 = [math.sin(math.radians(80.0)), 0.0, math.cos(math.radians(80.0))]
    c.append(dict(id='nearly_side_80', title='Zから80°倒れている（Xの水平の成分が0.3未満なので、imu_mount.py の仮定も−Zへ移る）', kind='mount', ops=[
        row(g_of(up80), 20), check([G * up80[0] + 1.0, G * up80[1] + 2.0, G * up80[2] + 3.0], [0.5, -0.5, 9.0])]))
    c.append(dict(id='upside_down', title='逆さ（センサーのZが下）', kind='mount', ops=[
        row(g_of([0.0, 0.0, -1.0]), 20), check([0.2 * G, -0.5 * G, -1.1 * G], [0.0, 0.0, -G])]))
    t40 = tilt_about_x(40.0)
    c.append(dict(id='tilted_40', title='Xのまわりに40°傾いている', kind='mount', ops=[
        row(g_of(t40), 20), check([G * u + (0.3 * G if i == 0 else 0.0) for i, u in enumerate(t40)], [1.0, 2.0, 3.0])]))

    # 1Gを取る条件の場面は横倒し（Xが上）で：前方の仮定が両方とも −Z で同じになり、違いが条件だけに出る
    c.append(dict(id='still_conditions', title='止まっている、の条件（横倒し）：速さが無い・15 km/h・ジャイロ5°/s・ちょうど1 km/h・ちょうど2°/s では取らず、0.99 km/h・1.9°/s で取る', kind='mount', ops=[
        row(g_of(X), 40, speed=None), row(g_of(X), 40, speed=15.0), row(g_of(X), 40, gyro=[0.0, 0.0, 5.0]),
        row(g_of(X), 20, speed=1.0), row(g_of(X), 20, gyro=[2.0, 0.0, 0.0]), check(),
        row(g_of(X), 20, speed=0.99, gyro=[1.9, 0.0, 0.0]), check([G, 0.0, 0.0])]))
    jig = lambda d: [row([G + (d if k % 2 else -d), 0.0, 0.0], 1) for k in range(20)]
    c.append(dict(id='steady_limits', title='ゆれ・重力の大きさで断る（横倒し）：10.5 m/s²（G から0.69）・±0.09のゆれは断り、±0.07のゆれ・10.3 m/s²（0.49）は取る。間に走る行をはさんで数え直す', kind='mount', ops=[
        row([10.5, 0.0, 0.0], 20), check(), row(g_of(X), 1, speed=15.0),
        *jig(0.09), check(), row(g_of(X), 1, speed=15.0),
        *jig(0.07), check(), ['clear'],
        row([10.3, 0.0, 0.0], 20), check([10.3, 0.0, 0.0])]))
    c.append(dict(id='shaky_then_steady', title='止まって最初の0.5秒だけゆれ、そのあと静か（横倒し）：取る時（25行目か40行目か）', kind='mount', ops=[
        *[row([G + (1.0 if k % 2 else -1.0), 0.0, 0.0], 1) for k in range(5)], row(g_of(X), 20), check(),
        row(g_of(X), 15), check()]))
    t2, t15 = tilt_about_x(2.0), tilt_about_x(15.0)
    c.append(dict(id='blend_and_remount', title='前方を覚えたあと、2°違う停車は混ぜ（前方は残す）、15°違う停車は付け直しとみて取り直す（前方も忘れる）', kind='mount', ops=[
        row(g_of(Z), 20), *drive([0.0, -1.0, 0.0]), check([0.0, -2.0, G]),
        row(g_of(t2), 20), check([0.0, -2.0, G]),
        row(g_of(t15), 20), check([0.0, -2.0, G])]))

    # ---- 手で取る1G
    c.append(dict(id='manual_level', title='手で取る1G：屋内（速さなし）で取って固定。別の向きの停車では変えず moved、元の向きに戻ると moved が消える', kind='mount', ops=[
        row(g_of(X), 20, speed=None), ['level'], check([G, 0.0, 0.0]),
        row(g_of(Z), 20), check([G, 0.0, 0.0]), row(g_of(X), 20), check()]))
    c.append(dict(id='manual_level_refused', title='手で取る1Gを断る：2秒たまっていない・ゆれている・重力の大きさが違う', kind='mount', ops=[
        row(g_of(Z), 19, speed=None), ['level'],
        *[row([0.0, 0.0, G + (1.0 if k % 2 else -1.0)], 1, speed=None) for k in range(20)], ['level'],
        row([0.0, 0.0, 9.0], 20, speed=None), ['level'], check()]))
    c.append(dict(id='manual_level_after_learning', title='前方を覚えたあと、手で取る1G：5°違う（前方は残る）、つぎに90°違う（付け直し）', kind='mount', ops=[
        row(g_of(Z), 20), *drive([0.0, -1.0, 0.0]), check(),
        row(g_of(tilt_about_x(5.0)), 20, speed=None), ['level'], check([0.0, -2.0, G]),
        row(g_of(X), 20, speed=None), ['level'], check([1.0, -2.0, 3.0])]))

    # ---- 前方を走って覚える
    c.append(dict(id='forward_1hz', title='前方：GNSS 1秒おき。90°回して付けた（Xが左、−Yが前）のを直線の加減速で覚える', kind='mount', ops=[
        row(g_of(Z), 20), *drive([0.0, -1.0, 0.0]), check([0.0, -2.0, G], [1.0, -2.0, 9.0])]))
    obl = im.unit([1.0, 2.0, 2.0])
    f_obl = im.unit(im.horizontal([0.3, -1.0, 0.2], obl))
    c.append(dict(id='forward_oblique', title='斜め（上が (1,2,2) の向き）に付け、前方を覚える', kind='mount', ops=[
        row(g_of(obl), 20), *drive(f_obl, up=obl), check([G * obl[i] + 2.0 * f_obl[i] for i in range(3)], [1.0, 2.0, 3.0])]))
    c.append(dict(id='forward_10hz', title='前方：GNSS 0.1秒おき（本体の受信機）。点の間は0.1秒の行が1つ', kind='mount', ops=[
        row(g_of(Z), 20), *drive([0.0, -1.0, 0.0], fix_ms=100, rows_per_fix=1), check([0.0, -2.0, G])]))
    # 覚えるかどうかの条件の場面も横倒しで（覚えないときの前方の仮定が両方とも −Z）
    c.append(dict(id='turn_4deg_per_s', title='向きの変わり（横倒し）：ちょうど4°/s（358°→2°の0をまたぐ所も）は直線とみる', kind='mount', ops=[
        row(g_of(X), 20), *drive([0.0, -1.0, 0.0], up=X, heading=lambda k: float((358 + 4 * k) % 360)), check()]))
    c.append(dict(id='turn_20deg_per_s', title='向きの変わり（横倒し）：20°/s は曲がっているので覚えない', kind='mount', ops=[
        row(g_of(X), 20), *drive([0.0, -1.0, 0.0], up=X, heading=lambda k: 20.0 * k), check()]))
    fa = [G, 0.6, 0.0]
    pairs = [['fix', 100000, 1.9, 90.0]]
    pairs += fix_pair(101000, 2.5, 90.0, 10, fa) + [check()]       # 前が2 m/s 未満
    pairs += fix_pair(102000, 2.0, 90.0, 10, fa) + [check()]       # ちょうど2 m/s、−0.5
    pairs += fix_pair(103000, 2.29, 90.0, 10, fa) + [check()]      # 0.29 m/s²
    pairs += fix_pair(104000, 2.59, 90.0, 10, fa) + [check()]      # 2.59−2.29（小数では0.3より少し小さい）
    pairs += fix_pair(105000, 3.0, 90.0, 10, fa) + [check()]       # 0.41
    pairs += fix_pair(106700, 3.6, 90.0, 10, fa) + [check()]       # 1.7秒あいた
    pairs += fix_pair(108300, 4.2, 90.0, 10, fa) + [check()]       # ちょうど1.6秒
    pairs += fix_pair(109300, 4.8, None, 10, fa) + [check()]       # 向きが無い
    pairs += fix_pair(110300, 5.4, 90.0, 10, fa) + [check()]       # 前の点に向きが無い
    pairs += fix_pair(111300, 6.0, 90.0, 4, fa) + [check()]        # 間の行が0.4秒ぶん
    pairs += fix_pair(112300, 6.6, 90.0, 5, fa) + [check()]        # 0.5秒ぶん
    pairs += fix_pair(113300, None, None, 10, fa) + [check()]      # 測位が切れた
    pairs += fix_pair(114300, 7.2, 90.0, 10, fa) + [check()]       # 切れたあとの最初の点
    pairs += fix_pair(115300, 7.8, 90.0, 10, fa) + [check()]       # ふつう
    c.append(dict(id='fix_limits', title='前方を覚える点の組の条件（横倒し。遅い・加速の小さい・あきすぎ・向きが無い・行が足りない・測位が切れた）。一組ごとに重みを見る', kind='mount', ops=[
        row(g_of(X), 20), *pairs]))
    c.append(dict(id='no_level_no_learning', title='1G を取る前に走っても前方は覚えない', kind='mount', ops=[
        *drive([0.0, -1.0, 0.0], steps=10), check([0.0, -2.0, G])]))
    c.append(dict(id='gnss_week_rollover', title='時刻が週の終わりで0へ戻る（GPS の iTOW。横倒し）', kind='mount', ops=[
        row(g_of(X), 20), ['fix', 604799500, 5.0, 90.0], *fix_pair(500, 5.6, 90.0, 10, fa), check()]))
    c.append(dict(id='clear', title='校正を消す', kind='mount', ops=[
        row(g_of(Z), 20), *drive([0.0, -1.0, 0.0]), ['clear'], check([0.0, 0.0, G])]))
    c.append(dict(id='clear_then_level', title='校正を消してすぐ手で1Gを取る（消す前の2秒は静かに横倒し）', kind='mount', ops=[
        row(g_of(X), 20, speed=None), ['clear'], ['level'], check([G, 0.0, 0.0])]))

    # ---- 画面に出す角度の丸め（imu_mount.py だけ）
    tilt_rows = [  # angle_deg(up, Z) がちょうどその値になる加速度（探して見つけた。作るときに確かめる）
        (45.25, [0.0, 6.964539413856092, 6.904025997586122]),
        (45.75, [0.0, 7.024522453485385, 6.842986813006413]),
        (40.15, [0.0, 6.323238721269466, 7.4958012444526885]),
        (40.35, [0.0, 6.3493654271574895, 7.473683355275174]),
        (35.5, [0.0, 5.694750640622687, 7.983745948088997]),
    ]
    ops = []
    for _, a in tilt_rows:
        ops += [['clear'], row(a, 20), ['public']]
    c.append(dict(id='public_tilt_rounding', title='画面の傾き（小数1けた）：ちょうど45.25°・45.75°、2進で半分の少し下の40.15°・少し上の40.35°、35.5°', kind='mount',
                  ops=ops, raw_tilt=[t for t, _ in tilt_rows]))
    offset_dirs = [(0.5, [0.9999619230641713, 0.008726535498373935, 0.0]),
                   (-0.5, [0.9999619230641713, -0.008726535498373935, 0.0])]
    ops = []
    for _, f in offset_dirs:
        ops += [['clear'], row(g_of(Z), 20), *drive(f, steps=10), ['public']]
    c.append(dict(id='public_offset_rounding', title='画面の「X軸から何度」（整数）：ちょうど+0.5°・−0.5°', kind='mount', ops=ops,
                  raw_offset=[d for d, _ in offset_dirs]))
    return c


# ---------------------------------------------------------------- imu_mount.py の答え
def vec(v):
    return None if v is None else [float(x) for x in v]


def snapshot(m, accels):
    return {'up': vec(m.up), 'g': m.g if m.up is not None else None, 'manual': m.manual, 'moved': m.moved,
            'forward_weight': m.forward_weight, 'learned': m.forward_learned, 'forward': vec(m.forward()),
            'vehicle': [vec(m.vehicle(list(a))) for a in accels]}


def raw_public(m):
    """public() が丸める前の角度（作るときに、探した入力がちょうどの値になっているかを確かめるだけ）"""
    tilt = im.angle_deg(m.up, [0.0, 0.0, 1.0])
    x = im.horizontal([1.0, 0.0, 0.0], m.up)
    f = m.forward()
    off = math.degrees(math.atan2(im.dot(im.cross(im.unit(x), f), m.up), im.dot(im.unit(x), f)))
    return tilt, off


def run(case):
    if case['kind'] == 'call':
        out = []
        for fn, *args in case['calls']:
            try:
                v = getattr(im, fn)(*args)
            except ZeroDivisionError:
                out.append({'error': 'ZeroDivisionError'})
                continue
            out.append(float(v) if isinstance(v, (int, float)) else vec(v))
        return out
    m = im.ImuMount()
    out = []
    raws = []
    for op in case['ops']:
        k = op[0]
        if k == 'row':
            _, a, gyro, speed, n = op
            for _ in range(10 * n):
                m.add(list(a), list(gyro), speed)
        elif k == 'fix':
            m.on_fix(op[1], op[2], op[3])
        elif k == 'level':
            out.append(m.level_now())
        elif k == 'clear':
            m.clear()
        elif k == 'check':
            out.append(snapshot(m, op[1]))
        elif k == 'public':
            p = m.public()
            out.append({'tilt_deg': p['tilt_deg'], 'forward_from_x_deg': p['forward_from_x_deg']})
            raws.append(raw_public(m))
        else:
            raise SystemExit(f'知らない op: {k}')
    if 'raw_tilt' in case and [r[0] for r in raws] != case['raw_tilt']:
        raise SystemExit(f'{case["id"]}: 傾きがちょうどの値にならない {raws}')
    if 'raw_offset' in case and [r[1] for r in raws] != case['raw_offset']:
        raise SystemExit(f'{case["id"]}: X軸からの角度がちょうどの値にならない {raws}')
    return out


# ---------------------------------------------------------------- Mount.kt の期待
SYSTEMATIC = {
    'vertical': dict(known=True, real=True, why=(
        '上下の G（vehicle の3つ目）：imu_mount.py は停車中に測った重力の大きさ g を引き、止まっていると0（注釈「VertAccel + up with gravity removed (0 at rest)」）。'
        'Mount.kt は引かず、止まっていると約1（注釈「VertAccel + up (about 1 G at rest)」）。'
        'Mount.kt の期待は imu_mount.py の答えに g/G を足したもの（全部の場面）')),
}
PY_ONLY = {
    'g': 'imu_mount.py は停車中の重力の大きさ g を覚えて上下の G から引く。Mount.kt は覚えない（上の vertical）',
    'public': 'imu_mount.py の public()（Web の画面の文と、傾き tilt_deg・X軸からの角度 forward_from_x_deg の丸め）。'
              'Mount.kt に同じものは無い。スマホの画面の文は Imu.kt の describe() で、角度は「画面の向き（−Z）から」の符号の無い値（forwardOffsetDeg）を "%.0f" で出す。'
              '基準の軸が違い（X と −Z）、両方の角度が出る取付では別の角を測るので比べない',
    'restart_fresh': 'imu_mount.py の起動ごとの扱い（new_mounting・fresh・FORWARD_KEEP）、保存のファイル、on_pvt（UBX NAV-PVT を読む）、出力の低域フィルター（LowPass）。Mount.kt は保存の形（save・load の9個の数）が別',
    'two_wheel': 'Mount.kt の twoWheel（二輪は走りながら1Gを取る）と、ジャイロ・加速度が無い行（null）の扱い。imu_mount.py には無い',
}
GUESS = ('覚える前の前方の仮定：imu_mount.py は BNO055 の +X（水平の成分が0.3未満なら −Z、つぎに +Y）、'
         'Mount.kt は画面が運転手を向く「スマホの背中（−Z）」（水平の成分が0.3未満なら +Y）。付け方の決まりが違う（両方の注釈に書いてある設計の違い）')


def kt_vehicle(up, f, accels):
    """Mount.kt の vehicle の式：前方 f・右 f×up・上 up へ写し、上下は g を引かない（書き換えた前方から期待を出すため）"""
    r = im.cross(f, up)
    return [[im.dot(a, f) / G, im.dot(a, r) / G, im.dot(a, up) / G] for a in accels]


def minus_z_guess(up):
    """−Z の水平の成分の向き（Mount.kt が覚える前に前とする向き。水平の成分が0.3以上のとき）"""
    return im.unit(im.horizontal([0.0, 0.0, -1.0], up))


def overrides():
    """場面 → known・real・why・results（答えの番号 → Mount.kt の答え。check は項目だけ書き換える。
    関数なら imu_mount.py の答えの並びを受けて書き換えを返す）"""
    o = {}
    o['helpers_unit_zero'] = dict(known=False, real=False, why=(
        '長さ0のベクトルを単位にすると、imu_mount.py は ZeroDivisionError、Mount.kt は NaN が3つ。'
        '呼ぶ側はどちらも先に長さを見る（forward の 1e-6・0.3、steady_mean の重力の大きさ）ので、実際には出ない'),
        results={0: ['NaN', 'NaN', 'NaN']})
    probe = [[0.2 * G, -0.5 * G, 1.1 * G], [0.0, 0.0, G], [1.0, 2.0, 3.0]]
    y = [0.0, 1.0, 0.0]
    o['flat_auto_level'] = dict(known=True, real=True, why=GUESS + '。水平に置くと imu_mount.py は +X、Mount.kt は −Z が上下を向くので +Y を前にする',
                                results={1: dict(forward=y, vehicle=kt_vehicle(Z, y, probe))})
    down = [0.0, 0.0, -1.0]
    o['upside_down'] = dict(known=True, real=True, why=GUESS + '。逆さに置くと imu_mount.py は +X、Mount.kt は +Y を前にする',
                            results={0: dict(forward=y, vehicle=kt_vehicle(down, y, [[0.2 * G, -0.5 * G, -1.1 * G], [0.0, 0.0, -G]]))})
    t40 = tilt_about_x(40.0)
    f40 = minus_z_guess(t40)  # (0, cos40°, −sin40°)
    o['tilted_40'] = dict(known=True, real=True, why=GUESS + '。Xのまわりに40°傾けると、imu_mount.py は +X、Mount.kt は (0, cos40°, −sin40°) を前にする',
                          results={0: dict(forward=f40, vehicle=kt_vehicle(t40, f40, [[G * u + (0.3 * G if i == 0 else 0.0) for i, u in enumerate(t40)], [1.0, 2.0, 3.0]]))})
    t15 = tilt_about_x(15.0)
    f15 = minus_z_guess(t15)
    o['blend_and_remount'] = dict(known=True, real=True, why=GUESS + '。15°違う停車で前方を忘れたあとの仮定だけが違う（imu_mount.py は +X、Mount.kt は (0, cos15°, −sin15°)）',
                                  results={2: dict(forward=f15, vehicle=kt_vehicle(t15, f15, [[0.0, -2.0, G]]))})
    o['shaky_then_steady'] = dict(known=False, real=True, why=(
        '止まったのにゆれていて取れなかったときの次の試し：imu_mount.py は止まった行を数え直し、さらに2秒（20行）後にもう一度試す。'
        'Mount.kt は数を戻さず、次の行から毎行試す（steadyMean() ?: return が stillRows = 0 より前）。'
        '止まって最初の0.5秒だけゆれると、Mount.kt は25行目（2.5秒）で取り、imu_mount.py は40行目（4秒）で取る。停車の直後に起こりうる（違いは1.5秒の遅れだけ）'),
        results={0: dict(up=X, forward=[0.0, 0.0, -1.0])})
    o['manual_level_after_learning'] = dict(known=False, real=True, why=(
        '手で取る1Gが前の1Gと10°を超えて違うとき：imu_mount.py の level_now は付け直しとみて覚えた前方を忘れる（自動の停車と同じ）。'
        'Mount.kt の calibrateNow は前方の和をそのまま残し、新しい上に対する水平の成分を前にし続ける。'
        '付け直してから設定の画面の「1Gを取る」を押すと起こる（前が付け直しの前の向きのまま）'),
        results={4: lambda py: dict(forward_weight=py[0]['forward_weight'], learned=True, forward=[0.0, -1.0, 0.0],
                                    vehicle=kt_vehicle(X, [0.0, -1.0, 0.0], [[1.0, -2.0, 3.0]]))})
    o['forward_10hz'] = dict(known=True, real=False, why=(
        'GNSS の点の間隔：imu_mount.py は本体の10 Hz の受信機に合わせ、前の点から0.95秒たつまで加速度を足し続けて約1秒の組にする（FIX_MS）。'
        'Mount.kt は点ごとに組を作るので、0.1秒おきの点では dt（0.5〜1.6秒）にも行の数（5以上）にも届かず、前方を覚えない（覚える前の仮定 +Y のまま）。'
        'スマホの GNSS（Android の位置）は1秒おきなので、スマホでは出ない'),
        results={0: dict(forward_weight=0.0, learned=False, forward=y, vehicle=kt_vehicle(Z, y, [[0.0, -2.0, G]]))})
    o['gnss_week_rollover'] = dict(known=False, real=False, why=(
        '時刻が戻る：imu_mount.py は GPS の週の中の時刻（iTOW）を受けるので、604,800,000 ms で割った余りで差を取り、週の終わりをまたいでも1秒とみる。'
        'Mount.kt は UTC のミリ秒を受け、差が負になるので使わない。スマホの時刻は週で戻らないので、実際には出ない'),
        results={0: dict(forward_weight=0.0)})
    o['clear_then_level'] = dict(known=False, real=True, why=(
        '校正を消したとき：imu_mount.py の clear は直前の2秒の行（window）も、GNSS の組も捨てる（restart）。'
        'Mount.kt の clearCalibration は1Gと前方だけを消し、行と前の点は残す。消してすぐ「1Gを取る」を押すと、'
        'Mount.kt は消す前の2秒で取り（true）、imu_mount.py は2秒たまるまで断る（false）'),
        results={0: True, 1: dict(up=X, forward=[0.0, 0.0, -1.0], manual=True, vehicle=kt_vehicle(X, [0.0, 0.0, -1.0], [[G, 0.0, 0.0]]))})
    return o


def kotlin(py):
    """imu_mount.py の答えから Mount.kt のふだんの期待を作る（g を消し、上下に g/G を足す＝SYSTEMATIC の vertical）"""
    out = []
    for r in py:
        if isinstance(r, dict) and 'vehicle' in r:
            g = r['g']
            k = {key: v for key, v in r.items() if key != 'g'}
            k['vehicle'] = [None if v is None else [v[0], v[1], v[2] + g / G] for v in r['vehicle']]
            out.append(k)
        else:
            out.append(copy.deepcopy(r))
    return out


def build():
    out_cases = []
    over_all = overrides()
    for case in cases():
        py = run(case)
        if any(op[0] == 'public' for op in case.get('ops', [])):
            kt_block = {'skip': PY_ONLY['public']}
        else:
            kt = kotlin(py)
            kt_block = {}
            over = over_all.get(case['id'])
            if over:
                for i, v in over['results'].items():
                    if callable(v):
                        v = v(py)
                    if isinstance(v, dict) and isinstance(kt[i], dict):
                        for key in v:
                            if key not in kt[i]:
                                raise SystemExit(f'{case["id"]}: 知らない項目 {key}')
                        if all(kt[i][key] == v[key] for key in v):
                            raise SystemExit(f'{case["id"]}: 答え{i}の書き換えが imu_mount.py と同じ（書き換えは要らない）')
                        kt[i].update(v)
                    else:
                        if kt[i] == v:
                            raise SystemExit(f'{case["id"]}: 答え{i}の書き換え {v!r} が imu_mount.py と同じ（書き換えは要らない）')
                        kt[i] = v
                kt_block = {'differs': over['why'], 'known': over['known'], 'real': over['real']}
            kt_block['results'] = kt
        out = {k: v for k, v in case.items() if k not in ('calls', 'ops')}
        if 'calls' in case:
            out['calls'] = case['calls']
        if 'ops' in case:
            out['ops'] = case['ops']
        out['expect'] = {'imu_mount.py': {'results': py}, 'Mount.kt': kt_block}
        out_cases.append(out)
    for cid in over_all:
        if cid not in {c['id'] for c in out_cases}:
            raise SystemExit(f'OVERRIDES の {cid} が場面に無い')
    return {
        'about': '取付の向きの計算の見本（RF-2-3）。作るのは tools/dev/parity/make_imu_mount.py、説明は同じフォルダーの README.md。'
                 '本体の EcoCapture-Web/imu_mount.py とスマホの android-logger/.../Mount.kt が同じ見本を読む。'
                 'expect は実装ごとの期待（results は call の calls の順、mount の level・check・public の順）。'
                 'differs は Mount.kt がわざと・たまたま違う所の理由、known はこの見本の前から分かっていた差か、real は実際に起こりうるか。'
                 'vehicle の上下は全部の場面で違う（systematic.vertical）。g は imu_mount.py だけ。座標・場所は入っていない',
        'G': G,
        'tolerance': TOL,
        'systematic': SYSTEMATIC,
        'imu_mount_only': PY_ONLY,
        'cases': out_cases,
    }


def dump(data):
    """場面の入力・答えを1つ1行にして、差分が読める形で書く"""
    j = lambda v: json.dumps(v, ensure_ascii=False)
    head = [k for k in data if k != 'cases']
    lines = ['{'] + [f'  {j(k)}: {j(data[k])},' for k in head] + ['  "cases": [']
    for i, c in enumerate(data['cases']):
        lines.append('    {')
        body = []
        for key, v in c.items():
            if key in ('calls', 'ops'):
                rows = ',\n'.join(f'        {j(r)}' for r in v)
                body.append(f'      "{key}": [\n{rows}\n      ]')
            elif key == 'expect':
                parts = []
                for name, block in v.items():
                    hd = {k: x for k, x in block.items() if k != 'results'}
                    inner = ''.join(f'          {j(k)}: {j(x)},\n' for k, x in hd.items())
                    if 'results' in block:
                        rows = ',\n'.join(f'            {j(r)}' for r in block['results'])
                        parts.append(f'        {j(name)}: {{\n{inner}          "results": [\n{rows}\n          ]\n        }}')
                    else:
                        parts.append(f'        {j(name)}: {{\n{inner.rstrip().rstrip(",")}\n        }}')
                body.append('      "expect": {\n' + ',\n'.join(parts) + '\n      }')
            else:
                body.append(f'      "{key}": {j(v)}')
        lines.append(',\n'.join(body))
        lines.append('    }' + (',' if i < len(data['cases']) - 1 else ''))
    lines += ['  ]', '}']
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--check', action='store_true', help='見本を書かず、いまの答えと同じかだけ見る')
    args = ap.parse_args()
    text = dump(build())
    json.loads(text)  # 書いた形が JSON として読めること
    if args.check:
        old = OUT.read_text(encoding='utf-8') if OUT.exists() else ''
        if old == text:
            print(f'同じ：{OUT.relative_to(ROOT)}')
            return 0
        new_cases = {c['id']: c for c in json.loads(text)['cases']}
        old_cases = {c['id']: c for c in json.loads(old)['cases']} if old else {}
        for cid in sorted(set(new_cases) | set(old_cases)):
            if new_cases.get(cid) != old_cases.get(cid):
                print(f'違う：{cid}')
        print('見本といまの答えが違う。imu_mount.py を変えたのなら、違いが意図どおりか確かめてから書き直す')
        return 1
    OUT.write_text(text, encoding='utf-8', newline='\n')
    print(f'書いた：{OUT.relative_to(ROOT)}（{len(json.loads(text)["cases"])}場面）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
