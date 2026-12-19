# -*- coding: utf-8 -*-
"""闭眼补丁效果对比：原样 / 旧方案(压扁) / 新方案(闭眼补丁)。"""
import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from core.rig import Rig  # noqa
from core.anim_skel import to_nested  # noqa

rig = Rig(os.path.join(ROOT, "rig"), work_h=420)
W, H, ox, oy = rig.w, rig.h, rig.pad_l, rig.pad_t


def face(pose):
    """渲染后只取面部区域放大，便于看细节"""
    im = rig.render(to_nested(pose)).convert("RGB")
    # 脸区（内容框归一化 0.08~0.92 x, 0.22~0.54 y）
    box = (ox + int(0.08 * W), oy + int(0.22 * H), ox + int(0.92 * W), oy + int(0.54 * H))
    return im.crop(box)


SO = {"eye_l.alpha": 0, "eye_r.alpha": 0, "iris_l.alpha": 0, "iris_r.alpha": 0,
      "shut_l.alpha": 1, "shut_r.alpha": 1}
OLD = {"eye_l.sy": 0.08, "eye_r.sy": 0.08, "iris_l.sy": 0.08, "iris_r.sy": 0.08,
       "iris_l.ty": -6, "iris_r.ty": -6}

panels = [("原样（睁眼）", face({})),
          ("旧方案：压扁 → 黑杠+脏块", face(OLD)),
          ("新方案：闭眼补丁", face(SO))]

Z = 2
tiles = [(t, im.resize((im.width * Z, im.height * Z), Image.LANCZOS)) for t, im in panels]
pad = 12
tw = max(t[1].width for t in tiles)
th = tiles[0][1].height
sheet = Image.new("RGB", (tw + 2 * pad, (th + pad) * len(tiles) + pad + 20), (26, 26, 30))
d = ImageDraw.Draw(sheet)
y = pad + 16
for t, im in tiles:
    d.text((pad, y - 14), t, fill=(240, 230, 120))
    sheet.paste(im, (pad, y))
    y += th + pad
out = os.path.join(ROOT, "rig", "_check", "_blink_cmp.png")
sheet.save(out)
print("->", out, sheet.size)
