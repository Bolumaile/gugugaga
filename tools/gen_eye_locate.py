# -*- coding: utf-8 -*-
"""在 AI 生成的表情图里定位双眼（闭眼=深色睫毛弧），换算到 front.png 坐标系。

只做测量并打印，不写任何素材。
"""
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.rig_params import EYE_ELL  # noqa

# ---- 源图内容框 ----
front = Image.open(os.path.join(ROOT, "assets", "front.png")).convert("RGBA")
fa = np.array(front)
fy, fx = np.nonzero(fa[..., 3] > 128)
X0, Y0 = int(fx.min()), int(fy.min())
CW, CH = int(fx.max() - X0 + 1), int(fy.max() - Y0 + 1)
print(f"front.png 内容框 原点({X0},{Y0})  尺寸 {CW}x{CH}")

src_eye = {}
for k, (cx, cy, rx, ry) in EYE_ELL.items():
    src_eye[k] = (X0 + cx * CW, Y0 + cy * CH, rx * CW, ry * CH)
    print(f"  源 {k}: 中心 ({src_eye[k][0]:.1f},{src_eye[k][1]:.1f}) 半径 ({src_eye[k][2]:.1f},{src_eye[k][3]:.1f})")

# ---- 找生成图 ----
import glob
gen_path = sorted(glob.glob(os.path.join(ROOT, "face_gen", "*.png")))
gen_path = [p for p in gen_path if not os.path.basename(p).startswith("_")]
assert gen_path, "face_gen/ 里没有生成图"
gp = gen_path[-1]
g = np.array(Image.open(gp).convert("RGB")).astype(np.float32)
H, W = g.shape[:2]
print(f"\n生成图 {os.path.basename(gp)[:20]}  {W}x{H}")

R, G, B = g[..., 0], g[..., 1], g[..., 2]
L = 0.299 * R + 0.587 * G + 0.114 * B
# 睫毛/闭合线：深红棕（头发是中性黑，R≈G，靠 R-G 拉开）
lash = (R - G > 30) & (R - B > 30) & (L < 110)
print("睫毛像素合计 %d (%.2f%%)" % (lash.sum(), 100 * lash.mean()))

ys, xs = np.nonzero(lash)
if len(ys) == 0:
    print("!! 没找到睫毛")
    sys.exit(1)
# 只取画面中上部（脸区），排除底部阴影
keep = (ys > H * 0.20) & (ys < H * 0.75) & (xs > W * 0.05) & (xs < W * 0.95)
ys, xs = ys[keep], xs[keep]
print("脸区睫毛像素 %d" % len(ys))

# 用 x 轴投影找两个簇（两眼的闭合线）
hist, edges = np.histogram(xs, bins=64, range=(0, W))
print("x 投影（每列 8 字符）:")
for i in range(0, 64, 8):
    row = "".join("##" if hist[j] > hist.max() * 0.25 else (".." if hist[j] > 0 else "  ") for j in range(i, min(i + 8, 64)))
    print("  x %4d-%4d %s" % (edges[i], edges[min(i + 8, 64)], row))

# 以中位数分左右两簇
mid = np.median(xs)
res = {}
for tag, sel in (("l", xs < mid), ("r", xs >= mid)):
    # 取该簇中的极值点：最左/最右，用于量跨度
    cx, cy = float(xs[sel].mean()), float(ys[sel].mean())
    res[tag] = (cx, cy, xs[sel].min(), xs[sel].max(), ys[sel].min(), ys[sel].max())
    print("  生成 {}簇: 中心 ({:.0f},{:.0f})  x[{},{}]  y[{},{}]  点数 {}".format(
        tag, cx, cy, int(xs[sel].min()), int(xs[sel].max()),
        int(ys[sel].min()), int(ys[sel].max()), int(sel.sum())))

np.save(os.path.join(ROOT, "face_gen", "_lash.npy"),
        np.stack([xs, ys]).astype(np.int32))
print("\n睫毛点已存 face_gen/_lash.npy")
