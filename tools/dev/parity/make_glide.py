"""惰性の計算（ER-11-21・ER-8-11）の見本 glide.json を作る・確かめる。

同じ計算が2か所にある：ピットの tools/home_telemetry/glide.py と、ドライバーのアプリの Glide.kt。答えは glide.py が出し、
glide.py の答えそのものは test_glide.py が、手で計算できる表と 2026-10-24 の解析の数字で別に確かめる。

    python tools/dev/parity/make_glide.py           # glide.json を書く
    python tools/dev/parity/make_glide.py --check   # 書いてあるものと同じか
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / 'glide.json'
sys.path.insert(0, str(HERE.parents[1] / 'home_telemetry'))
import glide  # noqa: E402

# (やめる, 再加速)：表の中・端数・表の下と上の外・上下が逆や同じ
CYCLES = [(38, 15.2), (36, 16.5), (40, 13.8), (37.4, 12.6), (20.7, 20.2), (30, 5), (46.5, 18.4), (15, 15), (15, 20), (20, -1)]
# (やめる, 目標の平均)：2026-10-24の目標、ほかの速さ、遅すぎる・速すぎる目標、やめる速度が低すぎる
RESTARTS = [(38, 25.32), (36, 25.32), (40, 25.32), (38.5, 23.0), (41, 28.0), (38, 15.0), (38, 37.9), (11, 10.5), (9, 9)]


def build():
    t = glide.MAJESTA
    return {'about': '惰性の計算の見本（make_glide.py が作る）。avg_kmh・restart_kmh は km/h、null は答えなし',
            'first_kmh': glide.FIRST_KMH, 'table': [list(r) for r in t],
            'cycles': [{'stop': s, 'restart': r, 'expect': None if c is None else
                        {'avg_kmh': round(c[0], 6), 'seconds': round(c[1], 6), 'metres': round(c[2], 6)}}
                       for s, r in CYCLES for c in [glide.cycle(t, s, r)]],
            'restarts': [{'stop': s, 'target': g, 'restart_kmh': None if a is None else round(a, 6)}
                         for s, g in RESTARTS for a in [glide.restart_for(t, s, g)]]}


def main():
    text = json.dumps(build(), ensure_ascii=False, indent=1) + '\n'
    if '--check' in sys.argv[1:]:
        same = OUT.read_bytes().decode('utf-8').replace('\r\n', '\n') == text
        print(('同じ：' if same else '違う：') + str(OUT))
        return 0 if same else 1
    OUT.write_bytes(text.encode('utf-8'))
    print('書いた：' + str(OUT))
    return 0


if __name__ == '__main__':
    sys.exit(main())
