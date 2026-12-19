# -*- coding: utf-8 -*-
"""
扫描 front.png（定稿正视图），逐行输出颜色分类图，用来精确切层。

输出:
  1) 调色板：出现频次最高的若干色调
  2) 逐行分类图：每行一个字符，标出该 x 位置属于哪个部件
  3) 每行的轮廓左右边界
"""
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "assets", "front.png")

COLS = 56      # 分类图列数
ROWSTEP = 14   # 采样行间隔（像素）


def classify(rgb):
    """返回 0..N 的类别号"""
    r, g, b = rgb
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    mx, mn = max(r, g, b), min(r, g, b)
    sat = mx - mn
    # 脚：橙黄，R 明显大于 B
    if r > 150 and r - b > 55 and lum > 120:
        return 4
    # 深色：头发 / 鳍 / 帽子缝线
    if lum < 95:
        return 3
    # 帽子灰：低饱和 + 中亮度
    if sat < 26 and 120 <= lum < 200:
        return 2
    # 围巾 / 肚皮：暖白，轻微偏黄
    if lum >= 200 and (r - b) >= 4:
        return 5
    # 纯白毛绒 / 高光
    if lum >= 200:
        return 1
    # 皮肤
    return 6


CH = {0: ".", 1: "w", 2: "G", 3: "K", 4: "Y", 5: "c", 6: "s"}


def main():
    im = Image.open(SRC).convert("RGBA")
    a = np.asarray(im).astype(np.int16)
    alpha = a[:, :, 3]
    rgb = a[:, :, :3]
    H, W = alpha.shape
    print("源图 %dx%d" % (W, H))

    ys, xs = np.where(alpha > 60)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    print("内容框 x=%d..%d  y=%d..%d  (h=%d)" % (x0, x1, y0, y1, y1 - y0))
    ch = y1 - y0 + 1
    cx = (x0 + x1) / 2.0

    # ---------- 逐行分类 ----------
    print()
    print("y%%   左右边界      " + "".join(str(i % 10) for i in range(COLS)))
    for y in range(y0, y1 + 1, ROWSTEP):
        row_a = alpha[y]
        idx = np.where(row_a > 60)[0]
        if len(idx) == 0:
            print("%5.3f  (空)" % ((y - y0) / ch))
            continue
        l, r = idx.min(), idx.max()
        line = []
        for c in range(COLS):
            xx = int(round(cx + (c / (COLS - 1.0) - 0.5) * (x1 - x0)))
            xx = min(max(xx, 0), W - 1)
            if row_a[xx] <= 60:
                line.append(" ")
            else:
                line.append(CH[classify(rgb[y, xx])])
        print("%5.3f  %4d..%4d  %s" % ((y - y0) / ch, l, r, "".join(line)))

    # ---------- 调色板 ----------
    print()
    print("--- 主要色调（按频次）---")
    flat = rgb[alpha > 60].reshape(-1, 3)
    q = (flat // 16 * 16)
    uniq, cnt = np.unique(q, axis=0, return_counts=True)
    order = np.argsort(-cnt)[:18]
    tot = cnt.sum()
    for i in order:
        c = uniq[i]
        print("  RGB(%3d,%3d,%3d)  %5.2f%%" % (c[0], c[1], c[2], 100.0 * cnt[i] / tot))

    # ---------- 关键纵向剖面（找分界） ----------
    print()
    print("--- 纵向剖面：每 5% 高度上的中心列颜色 ---")
    for f in [i / 40.0 for i in range(41)]:
        y = int(y0 + f * ch)
        y = min(y, H - 1)
        px = rgb[y, int(cx)]
        if alpha[y, int(cx)] <= 60:
            print("  y%%=%.3f  中心列透明" % f)
        else:
            print("  y%%=%.3f  中心 RGB(%3d,%3d,%3d)  类别=%s"
                  % (f, px[0], px[1], px[2], CH[classify(px)]))


if __name__ == "__main__":
    main()
