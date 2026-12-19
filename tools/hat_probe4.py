# -*- coding: utf-8 -*-
"""诊断4：帽子周围的残留方块是什么色阶？棋盘格是否在局部变亮？"""
import numpy as np
from PIL import Image

import os
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
a = np.asarray(Image.open(os.path.join(_ROOT, "身体组件", "帽子.png")).convert("RGB")).astype(np.float32)
lum = a.mean(2)
mx, mn = a.max(2), a.min(2)
sat = (mx - mn) / np.maximum(mx, 1) * 100.0
H, W = lum.shape

def band(tag, y0, y1, x0, x1):
    seg = np.round(lum[y0:y1, x0:x1]).astype(int).ravel()
    v, c = np.unique(seg, return_counts=True)
    o = np.argsort(-c)[:12]
    hist = "  ".join("%d:%d" % (v[i], c[i]) for i in o)
    gap = ((seg >= 239) & (seg <= 251)).mean()
    print("[%s] 空档(239-251)占比 %.3f | %s" % (tag, gap, hist))

band("左上角", 0, 400, 0, 400)
band("右下角", 1648, 2048, 1648, 2048)
band("帽子左外侧", 800, 1100, 60, 330)
band("帽子右外侧", 800, 1100, 1700, 1990)
band("毛球正上方", 60, 200, 950, 1150)
band("帽子正下方", 1780, 1990, 800, 1300)

# 按行看：每行"空档像素"的最左/最右位置，判断残留方块分布
print("\n[每 128 行的空档像素横向范围]")
for y in range(640, 2048, 128):
    rowgap = np.where((lum[y] >= 239) & (lum[y] <= 251))[0]
    if len(rowgap):
        print("  y=%4d  空档数 %4d  x范围[%d,%d]" % (y, len(rowgap), rowgap.min(), rowgap.max()))
    else:
        print("  y=%4d  空档数 0" % y)

# 棋盘格方块尺寸：取一列纯背景，数亮暗翻转
col = lum[:, 20]
flip = np.where(np.abs(np.diff(col)) > 8)[0]
print("\n[背景列 x=20 的翻转点] %s ... 共 %d 个" % (flip[:14], len(flip)))
if len(flip) > 2:
    print("  平均方格边长 ≈ %.1f px" % (np.mean(np.diff(flip))))
