# -*- coding: utf-8 -*-
"""量测 front_green.png 剪影底部条带的颜色构成，用来定位"黄色脚丫"判据。"""
import os

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
a = np.asarray(Image.open(os.path.join(ROOT, "assets", "gen",
                                      "front_green.png")).convert("RGB")).astype(int)
H, W, _ = a.shape
green = (a[..., 1] - a[..., 0] > 40) & (a[..., 1] - a[..., 2] > 40)
sil = ~green
ys, xs = np.nonzero(sil)
y1, y0 = int(ys.max()), int(ys.min())
ch = y1 - y0 + 1
print("剪影 y[%d,%d] 高 %d" % (y0, y1, ch))

for frac in (0.06, 0.10, 0.14, 0.20):
    lo = y1 - int(ch * frac)
    band = sil.copy()
    band[:lo] = False
    rgb = a[band]
    print("\n底部 %.0f%% 条带 (y>=%d)  %d px" % (frac * 100, lo, band.sum()))
    # 粗聚类：按主色分堆
    key = (rgb // 48)
    uk, cnt = np.unique(key, axis=0, return_counts=True)
    for i in np.argsort(-cnt)[:7]:
        m = (key == uk[i]).all(1)
        print("   %6d px (%.0f%%)  均色 %s" % (cnt[i], 100 * cnt[i] / band.sum(),
                                              rgb[m].mean(0).round(0).tolist()))
