# -*- coding: utf-8 -*-
"""生成 assets/app.ico（构建期一次性使用，运行时不需要）。

图标含义：一个被红色禁止符覆盖的“关闭 X”= 关闭按钮失效。
依赖 Pillow（仅生成图标时需要，主程序本身不依赖）。
运行：python packaging/make_icon.py（输出到项目根的 assets/app.ico）
"""

import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "app.ico")
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]


def draw(size: int) -> Image.Image:
    s = float(size)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    m = s * 0.05
    d.rounded_rectangle(
        [m, m, s - m, s - m],
        radius=s * 0.24,
        fill=(38, 50, 72, 255),
        outline=(96, 128, 180, 255),
        width=max(1, int(round(s * 0.05))),
    )

    w = max(1, int(round(s * 0.10)))
    pad = s * 0.30
    # 灰色的 X（代表已被禁用的关闭按钮）
    d.line([pad, pad, s - pad, s - pad], fill=(168, 184, 204, 255), width=w)
    d.line([s - pad, pad, pad, s - pad], fill=(168, 184, 204, 255), width=w)

    # 红色禁止圈 + 斜杠
    r = s * 0.38
    d.ellipse(
        [s / 2 - r, s / 2 - r, s / 2 + r, s / 2 + r],
        outline=(226, 72, 72, 255),
        width=w,
    )
    d.line(
        [s / 2 - r * 0.7071, s / 2 + r * 0.7071, s / 2 + r * 0.7071, s / 2 - r * 0.7071],
        fill=(226, 72, 72, 255),
        width=w,
    )
    return img


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    base = draw(256)
    base.save(OUT, format="ICO", sizes=[(n, n) for n in SIZES])
    print("icon ->", OUT, os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
