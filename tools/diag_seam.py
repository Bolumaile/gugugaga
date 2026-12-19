# -*- coding: utf-8 -*-
"""诊断"拼接/平移感"：① 关键图层在补绘区的实际像素 ② 闭眼/转体时的露底颜色。

判读：
  · 补绘区颜色若为灰白(≈128)或半透明 -> inpaint 失败
  · 若"露底"处下层根本没有像素 -> "互补分割、无重叠余量"的结构问题
"""
import os
import sys
import json

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _ROOT)
sys.path.insert(0, _HERE)

import numpy as np
from PIL import Image

meta = json.load(open(os.path.join(_ROOT, "rig", "_stack.json"), encoding="utf-8"))
W, H = meta["canvas"]
print("源画布 %dx%d" % (W, H))
print("order:", " -> ".join(meta["order_back_to_front"]))

from rig_params import EYE_ELL


def load(n):
    return np.array(Image.open(os.path.join(_ROOT, "rig", n + ".png")).convert("RGBA"))


print("\n=== (1) head 图层 眼睛椭圆内的实际像素 ===")
head = load("head")
for k, (cx, cy, rx, ry) in EYE_ELL.items():
    for dy in (-0.5, 0.0, 0.5):
        row = []
        for dx in (-0.6, -0.2, 0.2, 0.6):
            x = int((cx + rx * dx) * W)
            y = int((cy + ry * dy) * H)
            row.append("(%3d,%3d,%3d,%3d)" % tuple(int(v) for v in head[y, x]))
        print("  %-6s dy%+.1f " % (k, dy) + " ".join(row))
print("  脸颊参考(0.47,0.42)", tuple(int(v) for v in head[int(0.42 * H), int(0.47 * W)]))
print("  额头参考(0.47,0.30)", tuple(int(v) for v in head[int(0.30 * H), int(0.47 * W)]))

print("\n=== (2) head 图层 头顶（抬帽后应露出头发）===")
for fy in (0.03, 0.07, 0.11, 0.15):
    print("  y=%.2f" % fy, tuple(int(v) for v in head[int(fy * H), int(0.47 * W)]))

print("\n=== (3) body 图层 臂/围巾位置 ===")
body = load("body")
for name, fx, fy in [("左臂位", 0.17, 0.56), ("右臂位", 0.83, 0.56),
                     ("围巾左", 0.30, 0.56), ("围巾右", 0.66, 0.56),
                     ("胸口", 0.50, 0.62)]:
    print("  %-6s" % name, tuple(int(v) for v in body[int(fy * H), int(fx * W)]))

print("\n=== (4) 渲染：闭眼时眼部露出的到底是什么 ===")
from core.rig import Rig
from core.anim_skel import to_nested

rig = Rig(os.path.join(_ROOT, "rig"), work_h=400)
rest = np.array(rig.render(to_nested({})))
blink = np.array(rig.render(to_nested({"eye_l.sy": 0.08, "eye_r.sy": 0.08,
                                       "iris_l.sy": 0.08, "iris_r.sy": 0.08,
                                       "iris_l.ty": -6, "iris_r.ty": -6})))
d = np.abs(rest[..., :3].astype(int) - blink[..., :3].astype(int)).sum(2)
ys, xs = np.nonzero(d > 30)
if len(ys):
    print("  差异像素 %d  bbox x[%d,%d] y[%d,%d]" % (len(ys), xs.min(), xs.max(), ys.min(), ys.max()))
    step = max(1, len(ys) // 10)
    for i in range(0, len(ys), step):
        y, x = int(ys[i]), int(xs[i])
        print("    (%4d,%4d) 静息%-20s 闭眼%s"
              % (x, y, tuple(int(v) for v in rest[y, x]),
                 tuple(int(v) for v in blink[y, x])))

print("\n=== (5) 抬帽时头顶露出的到底是什么 ===")
lift = np.array(rig.render(to_nested({"hat.ty": -0.09 * rig.h, "hat.rot": -6})))
y0 = int(0.02 * rig.h) + rig.pad_t
x0 = int(0.47 * rig.w) + rig.pad_l
for fy in (0.02, 0.06, 0.10, 0.14):
    y = int(fy * rig.h) + rig.pad_t
    print("  y=%.2f  戴帽%-20s 抬帽%s"
          % (fy, tuple(int(v) for v in rest[y, x0]),
             tuple(int(v) for v in lift[y, x0])))
