# -*- coding: utf-8 -*-
"""量 assets/ref/typing_sit.png 的构图：两只前肢和键盘分别在哪。

为什么要量：#25 的落点目标一直是我拍的数（"两手对称、间隔 XX px"），
而参考图就是这次构图的依据。先把它换算成 rig 画布坐标，再拿它当目标，
比继续猜下去快，也免得又"量了个自己定的数"。

用法：python tools/ref_typing_measure.py
"""
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = os.path.join(ROOT, "assets", "ref", "typing_sit.png")

im = np.asarray(Image.open(P).convert("RGBA")).astype(np.float32)
A = im[:, :, 3] > 40
rgb = im[:, :, :3]
lum = rgb.mean(2)
sat = rgb.max(2) - rgb.min(2)
ys, xs = np.nonzero(A)
x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
W, H = x1 - x0 + 1, y1 - y0 + 1
print("角色外接框 x %d..%d  y %d..%d   (%dx%d)" % (x0, x1, y0, y1, W, H))

dark = (lum < 78) & A                      # 深炭黑连体服 / 前肢
white = (lum > 190) & (sat < 45) & A      # 键盘、肚皮、帽球都是近白

print("\n-- 逐 5%% 高的黑色团块（左/右各自的 x 范围和像素质心）--")
cxr = (x0 + x1) / 2.0
for k in range(20):
    lo, hi = y0 + int(H * k / 20.0), y0 + int(H * (k + 1) / 20.0)
    m = dark[lo:hi, :]
    yy, xx = np.nonzero(m)
    if len(xx) < 40:
        continue
    L, R = xx[xx < cxr], xx[xx >= cxr]
    s = " y %4d-%4d (%.2f-%.2fH)" % (lo, hi, (lo - y0) / H, (hi - y0) / H)
    if len(L) > 30:
        s += "  左 x %3d..%3d 心 %3d  n=%4d" % (L.min(), L.max(), L.mean(), len(L))
    if len(R) > 30:
        s += "  右 x %3d..%3d 心 %3d  n=%4d" % (R.min(), R.max(), R.mean(), len(R))
    print(s)

print("\n-- 近白横条（键盘候选：宽 > 0.35W 且厚度在 0.02~0.10H）--")
rows = np.nonzero(white.sum(1) > 0.35 * W)[0]
if len(rows):
    segs, s, prev = [], rows[0], rows[0]
    for v in rows[1:]:
        if v > prev + 2:
            segs.append((s, prev))
            s = v
        prev = v
    segs.append((s, prev))
    for a_, b_ in segs:
        band = white[a_:b_ + 1, :]
        xx = np.nonzero(band.any(0))[0]
        print("  y %4d..%4d  (h/H %.2f..%.2f)  x %3d..%3d  宽 %.2fW"
              % (a_, b_, (a_ - y0) / H, (b_ - y0) / H, xx.min(), xx.max(),
                 (xx.max() - xx.min()) / float(W)))
else:
    print("  没找到 —— 说明这张参考图里**根本没有键盘**（只有肚皮），"
          "那 #25 的构图依据就得改。")
