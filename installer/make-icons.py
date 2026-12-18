"""Рисует иконки Srpski titlovi: extension/icons/icon{16,32,48,128}.png и installer/icon-1024.png.

Запуск: server/.venv/Scripts/python installer/make-icons.py  (нужен Pillow)
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
N = 1024  # рисуем крупно, потом уменьшаем — сглаженные края

def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))

def icon(simple):
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    # фон: градиент синего (сверху светлее)
    grad = Image.new("RGBA", (N, N))
    gd = ImageDraw.Draw(grad)
    top, bottom = (36, 110, 200), (12, 52, 110)
    for y in range(N):
        gd.line([(0, y), (N, y)], fill=lerp(top, bottom, y / N) + (255,))
    mask = Image.new("L", (N, N), 0)
    pad = 0 if simple else 24
    ImageDraw.Draw(mask).rounded_rectangle([pad, pad, N - pad, N - pad], radius=int(N * 0.22), fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)

    white = (255, 255, 255, 255)
    red = (214, 40, 57, 255)
    if simple:
        # 16 px: крупный треугольник и одна толстая строка
        cx, cy, s = N * 0.52, N * 0.38, N * 0.25
        d.polygon([(cx - s * 0.8, cy - s), (cx - s * 0.8, cy + s), (cx + s, cy)], fill=white)
        d.rounded_rectangle([N * 0.2, N * 0.72, N * 0.8, N * 0.86], radius=N * 0.07, fill=white)
    else:
        cx, cy, s = N * 0.53, N * 0.39, N * 0.19
        d.polygon([(cx - s * 0.85, cy - s), (cx - s * 0.85, cy + s), (cx + s, cy)], fill=white)
        d.rounded_rectangle([N * 0.18, N * 0.66, N * 0.82, N * 0.74], radius=N * 0.04, fill=white)
        d.rounded_rectangle([N * 0.28, N * 0.79, N * 0.72, N * 0.87], radius=N * 0.04, fill=red)
    return img


full, simple = icon(False), icon(True)
for size in (16, 32, 48, 128):
    src = simple if size <= 16 else full
    src.resize((size, size), Image.LANCZOS).save(ROOT / "extension" / "icons" / f"icon{size}.png")
full.save(ROOT / "installer" / "icon-1024.png")
print("иконки готовы")
