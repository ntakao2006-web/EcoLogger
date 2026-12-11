"""焼き込み録画（.ts）の「2コマだけ白く光る・暗く沈む」を数える（SP-19-2、手順書5-32）。

露出の窓（exposure.ini の roi。既定 0.05 0.25 0.95 0.62）の明るさの平均を1コマずつ出し、
「前のコマから THRESH 以上ずれ、ずれたままのコマが1〜2コマで、そのあと前の明るさの BACK 以内へ戻る」所を数える。
12/6の霧の林道（直す前）は60秒で11回（光る7・沈む4）だった。直したあとの曇り・霧の動画で0回なら直っている。

使い方：
  python tools/dev/video_flash_count.py <.tsかフォルダー> [...] [--start 150 --end 210] [--roi 0.05 0.25 0.95 0.62]
  フォルダーを渡すと中の .ts を全部見る。ffmpeg が要る（PCには入っている）。
出力：章ごとの回数と、見つけた所（章の中の秒・向き・倍率）。全体の明るさの範囲も出す
（暗い夜・明るい昼だけの章は起きない場面なので、回数0でも確かめにならない）。
"""
import argparse
import glob
import os
import shutil
import subprocess
import sys

W, H = 320, 180


def mean_series(path, roi, start, end):
    ff = shutil.which("ffmpeg")
    if not ff:
        sys.exit("ffmpeg が見つからない")
    cmd = [ff, "-v", "error"]
    if start:
        cmd += ["-ss", str(start)]
    cmd += ["-i", path]
    if end:
        cmd += ["-t", str(end - (start or 0))]
    cmd += ["-vf", f"scale={W}:{H}", "-pix_fmt", "gray", "-f", "rawvideo", "-"]
    x0, y0, x1, y1 = int(roi[0] * W), int(roi[1] * H), int(roi[2] * W), int(roi[3] * H)
    out = []
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    n = W * H
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n:
            break
        s = 0
        cnt = 0
        for y in range(y0, y1, 2):
            row = buf[y * W + x0:y * W + x1:2]
            s += sum(row)
            cnt += len(row)
        out.append(s / cnt if cnt else 0)
    p.wait()
    return out


def find_flashes(m, thresh, back, fps):
    ev = []
    i = 1
    while i < len(m) - 3:
        base = m[i - 1]
        if base < 8:  # 真っ暗は割合がぶれるので見ない
            i += 1
            continue
        r = m[i] / base
        if abs(r - 1) >= thresh:
            for k in (1, 2):  # ずれたままのコマ数
                after = m[i + k]
                inside = all(abs(m[i + j] / base - 1) >= thresh * 0.6 and (m[i + j] > base) == (m[i] > base) for j in range(k))
                if inside and abs(after / base - 1) <= back:
                    ev.append((i / fps, "光る" if r > 1 else "沈む", round(r, 2), k))
                    i += k
                    break
        i += 1
    return ev


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--roi", nargs=4, type=float, default=[0.05, 0.25, 0.95, 0.62])
    ap.add_argument("--start", type=float, default=0, help="章の中の秒から")
    ap.add_argument("--end", type=float, default=0, help="章の中の秒まで（0で終わりまで）")
    ap.add_argument("--thresh", type=float, default=0.08, help="前のコマからこれ以上ずれたら（既定8%%）")
    ap.add_argument("--back", type=float, default=0.05, help="戻ったとみなす前のコマとの差（既定5%%）")
    ap.add_argument("--fps", type=float, default=30.0)
    a = ap.parse_args()
    files = []
    for p in a.paths:
        files += sorted(glob.glob(os.path.join(p, "*.ts"))) if os.path.isdir(p) else sorted(glob.glob(p))
    total = 0
    for f in files:
        m = mean_series(f, a.roi, a.start, a.end)
        if not m:
            print(f"{os.path.basename(f)}  読めなかった")
            continue
        ev = find_flashes(m, a.thresh, a.back, a.fps)
        total += len(ev)
        print(f"{os.path.basename(f)}  {len(m)}コマ  明るさ {min(m):.0f}〜{max(m):.0f}（中央 {sorted(m)[len(m)//2]:.0f}）  2コマの光り・沈み {len(ev)}回")
        for t, kind, r, k in ev[:30]:
            s = a.start + t
            print(f"    {int(s // 60)}:{s % 60:05.2f}  {kind} {r}倍 {k}コマ")
        if len(ev) > 30:
            print(f"    …ほか{len(ev) - 30}回")
    print(f"合計 {total}回")


if __name__ == "__main__":
    main()
