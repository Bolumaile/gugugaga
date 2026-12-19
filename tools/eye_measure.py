# -*- coding: utf-8 -*-
"""逐眼测量：源图与生成图里"睫毛弧"的位置与外接框。

睫毛是深红棕（头发是中性黑），用 R-G / R-B 拉开。
只在各自的眼睛窗口里找，避免发丝污染。
"""
import glob
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.rig_params import EYE_ELL  # noqa


def lash_mask(rgb):
    R = rgb[..., 0].astype(np.float32)
    G = rgb[..., 1].astype(np.float32)
    B = rgb[..., 2].astype(np.float32)
    L = 0.299 * R + 0.587 * G + 0.114 * B
    return (R - G > 22) & (R - B > 22) & (L < 130)


def measure(rgb, x0, y0, x1, y1, label):
    """在窗口内找睫毛弧，返回 bbox / 质心。窗口用像素坐标。"""
    sub = rgb[y0:y1, x0:x1]
    m = lash_mask(sub)
    ys, xs = np.nonzero(m)
    if len(ys) == 0:
        print("  %-14s 无睫毛像素" % label)
        return None
    xs = xs + x0
    ys = ys + y0
    info = dict(n=len(xs), cx=float(xs.mean()), cy=float(ys.mean()),
                x0=int(xs.min()), x1=int(xs.max()),
                y0=int(ys.min()), y1=int(ys.max()))
    print("  %-14s 点%5d  中心(%7.1f,%7.1f)  x[%4d,%4d]宽%3d  y[%4d,%4d]高%3d"
          % (label, info["n"], info["cx"], info["cy"],
             info["x0"], info["x1"], info["x1"] - info["x0"],
             info["y0"], info["y1"], info["y1"] - info["y0"]))
    return info


# ================= 源图 =================
front = np.array(Image.open(os.path.join(ROOT, "assets", "front.png")).convert("RGBA"))
fa = front[..., :3]
fy, fx = np.nonzero(front[..., 3] > 128)
X0, Y0 = int(fx.min()), int(fy.min())
CW, CH = int(fx.max() - X0 + 1), int(fy.max() - Y0 + 1)
print("front.png 原点(%d,%d) 内容 %dx%d" % (X0, Y0, CW, CH))

src = {}
WINS_SRC = {"eye_l": (0, 1, 0.10, 0.50, 0.26, 0.46),
            "eye_r": (0, 1, 0.50, 0.92, 0.26, 0.46)}
for k, (_, _, ax, bx, ay, by) in WINS_SRC.items():
    x0 = X0 + int(ax * CW)
    x1 = X0 + int(bx * CW)
    y0 = Y0 + int(ay * CH)
    y1 = Y0 + int(by * CH)
    print("源 %s 窗口 x[%d,%d] y[%d,%d]" % (k, x0, x1, y0, y1))
    src[k] = measure(fa, x0, y0, x1, y1, "源 " + k)

# 复核：与 EYE_ELL 测得的椭圆对比
print("  （参考）椭圆中心:", {k: (round(X0 + v[0] * CW, 1), round(Y0 + v[1] * CH, 1))
                              for k, v in EYE_ELL.items()})

# ================= 生成图 =================
gp = [p for p in sorted(glob.glob(os.path.join(ROOT, "face_gen", "*.png")))
      if not os.path.basename(p).startswith("_")][-1]
g = np.array(Image.open(gp).convert("RGB"))
H, W = g.shape[:2]
print("\n生成图 %dx%d" % (W, H))

gen = {}
WINS_GEN = {"eye_l": (0.05, 0.45, 0.40, 0.64),
            "eye_r": (0.48, 0.95, 0.38, 0.62)}
for k, (ax, bx, ay, by) in WINS_GEN.items():
    x0, x1 = int(ax * W), int(bx * W)
    y0, y1 = int(ay * H), int(by * H)
    print("生成 %s 窗口 x[%d,%d] y[%d,%d]" % (k, x0, x1, y0, y1))
    gen[k] = measure(g, x0, y0, x1, y1, "生成 " + k)

# ================= 逐眼解尺度 =================
print("\n逐眼对齐（源 <- 生成）:")
for k in ("eye_l", "eye_r"):
    a, b = src.get(k), gen.get(k)
    if not a or not b:
        print("  %s 缺数据" % k)
        continue
    sw = (a["x1"] - a["x0"]) / max(1.0, b["x1"] - b["x0"])
    sh = (a["y1"] - a["y0"]) / max(1.0, b["y1"] - b["y0"])
    print("  {}  缩放 宽方向{:.4f}  高方向{:.4f}  中心 源{} / 生成{}".format(
        k, sw, sh, (round(a["cx"], 1), round(a["cy"], 1)),
        (round(b["cx"], 1), round(b["cy"], 1))))
