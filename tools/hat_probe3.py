# -*- coding: utf-8 -*-
"""诊断3：棋盘格是 255/232 两个"精确色阶"，毛球是否落在两者之间的空档里。"""
import numpy as np
from PIL import Image

import os
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(_ROOT, "身体组件", "帽子.png")
a = np.asarray(Image.open(SRC).convert("RGB")).astype(np.float32)
H, W, _ = a.shape
lum = a.mean(axis=2)
mx = a.max(axis=2); mn = a.min(axis=2)
sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1) * 100.0, 0.0)

def tone_hist(name, y0, y1, x0, x1):
    seg = np.round(lum[y0:y1, x0:x1]).astype(int)
    v, c = np.unique(seg, return_counts=True)
    o = np.argsort(-c)[:14]
    print("[%s] %s" % (name, "  ".join("%d:%d" % (v[i], c[i]) for i in o)))
    print("      sat mean %.2f  min%.1f max%.1f" % (sat[y0:y1, x0:x1].mean(), seg.min(), seg.max()))

tone_hist("纯背景(左上)", 0, 300, 0, 300)
tone_hist("纯背景(右下)", 1700, 2000, 1700, 2000)
tone_hist("毛球区", 230, 620, 700, 1330)
tone_hist("帽檐灰区", 700, 1000, 700, 1300)

# 空档统计：255/232 之外有多少像素
d = np.minimum(np.abs(lum - 255.0), np.abs(lum - 232.0))
for t in (2.0, 3.0, 4.0, 5.0, 6.0):
    fg = (d > t) | (sat > 3.0)
    print("阈值 %.1f -> 前景占比 %.4f" % (t, fg.mean()))

# 逐行看毛球带的"空档像素"占位（判断毛球是否能形成连续块）
print("\n[毛球带：每 40px 一行，空档(非255/232)像素数 / 段内总数]")
for y in range(200, 640, 40):
    seg = d[y, 700:1330]
    print("  y=%4d  空档像素 %4d / 630  段内lum中位 %.0f" % (y, int((seg > 4).sum()), np.median(lum[y, 700:1330])))
