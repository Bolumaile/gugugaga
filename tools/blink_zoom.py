# -*- coding: utf-8 -*-
"""左眼区域的 4 倍放大对比，专看接缝/脏块。"""
import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from core.rig import Rig  # noqa
from core.anim_skel import to_nested  # noqa

rig = Rig(os.path.join(ROOT, "rig"), work_h=520)
W, H, ox, oy = rig.w, rig.h, rig.pad_l, rig.pad_t

# 左眼（内容框归一化 x 0.3556 y 0.3651；2026-09-24 内容框变宽后已折算）
CX, CY = int(0.3556 * W) + ox, int(0.3651 * H) + oy
hw, hh = int(0.130 * W), int(0.105 * H)

SO = {"eye_l.alpha": 0, "eye_r.alpha": 0, "iris_l.alpha": 0,
      "iris_r.alpha": 0, "shut_l.alpha": 1, "shut_r.alpha": 1}
OLD = {"eye_l.sy": 0.08, "eye_r.sy": 0.08, "iris_l.sy": 0.08,
       "iris_r.sy": 0.08, "iris_l.ty": -6, "iris_r.ty": -6}


def zoom(pose):
    im = rig.render(to_nested(pose)).convert("RGB")
    box = (CX - hw, CY - hh, CX + hw, CY + hh)
    c = im.crop(box)
    Z = 3
    return c.resize((c.width * Z, c.height * Z), Image.NEAREST)


panels = [("原样睁眼", zoom({})), ("旧：压扁", zoom(OLD)), ("新：闭眼补丁", zoom(SO))]
pad = 8
tw = max(p[1].width for p in panels)
sheet = Image.new("RGB", (tw + 2 * pad, sum(p[1].height + 18 for p in panels) + pad),
                  (24, 24, 28))
d = ImageDraw.Draw(sheet)
y = pad
for t, im in panels:
    d.text((pad + 2, y), t, fill=(250, 230, 120))
    y += 16
    sheet.paste(im, (pad, y))
    y += im.height
out = os.path.join(ROOT, "rig", "_check", "_blink_zoom.png")
sheet.save(out)
print("->", out, sheet.size)
