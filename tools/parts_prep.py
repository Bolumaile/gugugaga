# -*- coding: utf-8 -*-
"""
身体组件预处理 —— 把用户分好的部件图转成可用的透明图层

输入: <项目目录>\身体组件\*.png   (2048x2048, 棋盘格模拟透明)
输出: layers/parts/*.png            (透明 RGBA, 保留原始 2048 画布坐标)

关键: 所有部件都由同一张参考图派生, 因此**画布坐标天然对齐**。
      不做任何归一化, 原样保留位置 —— 这样叠上去就是对的。
"""
import os
import sys
import glob

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from PIL import Image

from frame_align import cutout, content_bbox, keep_main_blob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "身体组件")
OUT = os.path.join(ROOT, "layers", "parts")

# 部件名 -> (是否需要保留多个连通块)
SPEC = {
    "头.png":   "head",
    "帽子.png": "hat",
    "眼睛.png": "eye",
    "嘴.png":   "mouth",
    "躯干.png": "body",
    "围巾.png": "scarf",
    "左臂.png": "arm_l",
    "左脚.png": "foot_l",
    "背部..png": "body_back",
}


def prep(name):
    p = os.path.join(SRC, name)
    im = Image.open(p).convert("RGB")
    cut = cutout(im)
    # 眼睛/嘴/围巾是多个不相连的小块, 不能只留主块
    if SPEC[name] not in ("eye", "mouth", "scarf"):
        cut = keep_main_blob(cut)
    return cut


def main():
    os.makedirs(OUT, exist_ok=True)
    print("=" * 74)
    print("部件抠图 (保留原始 2048 画布坐标)")
    print("=" * 74)
    rows = []
    for fname, key in SPEC.items():
        p = os.path.join(SRC, fname)
        if not os.path.exists(p):
            print("  缺失:", fname)
            continue
        im = prep(fname)
        dst = os.path.join(OUT, key + ".png")
        im.save(dst)
        bb = content_bbox(im)
        a = np.asarray(im)[:, :, 3]
        cov = 100.0 * (a > 30).sum() / a.size
        if bb:
            x0, y0, x1, y1 = bb
            rows.append((key, fname, im.width, im.height, x0, y0, x1, y1,
                         x1 - x0, y1 - y0, cov))
            print("  %-11s <- %-12s  画布%dx%d  内容[%4d,%4d -> %4d,%4d]  %4dx%-4d  覆盖%.1f%%"
                  % (key, fname, im.width, im.height, x0, y0, x1, y1,
                     x1 - x0, y1 - y0, cov))
        else:
            print("  %-11s <- %-12s  !! 内容为空" % (key, fname))

    # ---------------- 原生叠加测试 ----------------
    print()
    print("=" * 74)
    print("原生叠加测试 (不缩放, 直接按 2048 坐标叠)")
    print("=" * 74)

    def load(k):
        q = os.path.join(OUT, k + ".png")
        return Image.open(q).convert("RGBA") if os.path.exists(q) else None

    order = ["body", "arm_l", "arm_r_probe", "foot_l", "scarf", "head", "hat"]
    canvas = Image.new("RGBA", (2048, 2048), (0, 0, 0, 0))
    for k in order:
        if k == "arm_r_probe":
            a = load("arm_l")
            if a is not None:
                a = a.transpose(Image.FLIP_LEFT_RIGHT)
                a.save(os.path.join(OUT, "arm_r_mirror.png"))
        else:
            a = load(k)
        if a is None:
            continue
        canvas.alpha_composite(a)
        print("  叠加", k)

    canvas.save(os.path.join(ROOT, "layers", "_stack_native.png"))
    bb = content_bbox(canvas)
    print("  合成包围盒:", bb)

    # 缩小预览
    th = canvas.copy()
    th.thumbnail((760, 760), Image.LANCZOS)
    bgc = Image.new("RGBA", th.size, (238, 236, 243, 255))
    bgc.alpha_composite(th)
    bgc.convert("RGB").save(os.path.join(ROOT, "build", "_stack_native_small.png"))
    print("  预览: build/_stack_native_small.png")
    return


if __name__ == "__main__":
    main()
