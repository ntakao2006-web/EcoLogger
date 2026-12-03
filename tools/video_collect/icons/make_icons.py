"""デスクトップのアイコンの絵（EcoLogger・EcoLogger Analysis）を作る。書体は使わず、図形だけで描く（SP-14、2026-12-03）。
    python icons/make_icons.py   → icons/ecologger.ico・icons/analysis.ico
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
S = 256
SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def base(color):
    im = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((8, 8, S - 8, S - 8), radius=48, fill=color)
    return im, d


def ecologger():
    """計器（ロガー）：弧の目盛りと針"""
    im, d = base((22, 110, 74, 255))
    cx, cy, r = S / 2, S * 0.60, 86
    d.arc((cx - r, cy - r, cx + r, cy + r), start=150, end=390, fill='white', width=22)
    a = math.radians(-50)                       # 針（右上へ）
    d.line((cx, cy, cx + 74 * math.cos(a), cy + 74 * math.sin(a)), fill=(255, 196, 0, 255), width=18)
    d.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill='white')
    return im


def analysis():
    """解析：軸と折れ線"""
    im, d = base((30, 78, 150, 255))
    d.line((56, 52, 56, 200, 204, 200), fill='white', width=16, joint='curve')
    pts = [(70, 170), (104, 120), (136, 146), (168, 86), (200, 104)]
    d.line(pts, fill=(255, 196, 0, 255), width=18, joint='curve')
    return im


if __name__ == '__main__':
    for name, im in (('ecologger', ecologger()), ('analysis', analysis())):
        im.save(HERE / f'{name}.ico', sizes=SIZES)
        im.save(HERE / f'{name}.png')
        print(HERE / f'{name}.ico')
