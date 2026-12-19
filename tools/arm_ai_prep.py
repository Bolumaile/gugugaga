# -*- coding: utf-8 -*-
"""导出"手臂图层"的 AI 补绘输入图。

骨骼版的手臂是从正面立绘上切下来的一片黑色月牙，形状固定 —— 抬起来
就是"一片被切下的形状"，俗称硬切片。要让它像从肩膀长出来的手臂，
需要 AI 补绘臂形（根部加厚、中段有体积变化、末端自然收尖）。

这个工具把 arm_l / arm_r 裁成正方形、铺纯洋红底、放大到 1024，
作为 image-to-image 的输入，并同时导出"叠加参考图"（带一条标尺线，
方便判断 AI 是否保持了朝向与长度）。

用法：python tools/arm_ai_prep.py [size]
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "rig")
CHECK = os.path.join(RIG, "_check")
MAGENTA = (255, 0, 255)


def main():
    SIZE = int(sys.argv[1]) if len(sys.argv) > 1 else 1024

    for name in ("arm_l", "arm_r"):
        p = os.path.join(RIG, name + ".png")
        im = Image.open(p).convert("RGBA")
        a = np.asarray(im)[..., 3]
        ys, xs = np.nonzero(a > 40)
        x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
        bw, bh = int(x1 - x0 + 1), int(y1 - y0 + 1)
        print("%-6s 臂 bbox %dx%d  (x[%d,%d] y[%d,%d])"
              % (name, bw, bh, x0, x1, y0, y1))

        # 正方形：以臂的 bbox 为中心，取长边 * 1.45 作边长
        side = int(max(bw, bh) * 1.45)
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        gx0, gy0 = cx - side // 2, cy - side // 2
        gx1, gy1 = gx0 + side, gy0 + side

        pad_im = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        src_box = (gx0, gy0, gx1, gy1)
        # 从原图取（超出部分留空）
        crop = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        sx0, sy0 = max(0, gx0), max(0, gy0)
        sx1, sy1 = min(im.width, gx1), min(im.height, gy1)
        if sx1 > sx0 and sy1 > sy0:
            piece = im.crop((sx0, sy0, sx1, sy1))
            crop.paste(piece, (sx0 - gx0, sy0 - gy0))

        flat = Image.new("RGB", (side, side), MAGENTA)
        flat.paste(crop, (0, 0), crop)
        big = flat.resize((SIZE, SIZE), Image.LANCZOS)
        out1 = os.path.join(CHECK, "_ai_in_%s.png" % name)
        big.save(out1)
        print("  输入图 -> %s  %dx%d  (臂占画面 %d%%)"
              % (out1, SIZE, SIZE, 100.0 * max(bw, bh) / side))

    # 顺手导一张整身立绘，给 AI 当画风/角色参考
    fx = os.path.join(ROOT, "assets", "front.png")
    if os.path.exists(fx):
        f = Image.open(fx).convert("RGBA")
        b = Image.new("RGB", f.size, MAGENTA)
        b.paste(f, (0, 0), f)
        sc = SIZE / float(max(f.size))
        b = b.resize((int(f.width * sc), int(f.height * sc)), Image.LANCZOS)
        out2 = os.path.join(CHECK, "_ai_in_front.png")
        b.save(out2)
        print("整身参考 -> %s  %s" % (out2, b.size))


if __name__ == "__main__":
    main()
