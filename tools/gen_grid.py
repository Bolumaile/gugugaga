# -*- coding: utf-8 -*-
"""给生成图叠一层百分比坐标网格，便于直接读出眼睛位置。"""
import glob
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
gp = [p for p in sorted(glob.glob(os.path.join(ROOT, "face_gen", "*.png")))
      if not os.path.basename(p).startswith("_")][-1]

im = Image.open(gp).convert("RGB")
W, H = im.size
# 缩到宽 760 便于查看（保留坐标比例）
sc = 760.0 / W
im = im.resize((int(W * sc), int(H * sc)), Image.LANCZOS)
w, h = im.size
d = ImageDraw.Draw(im)
for i in range(1, 20):
    u = i / 20.0
    x = u * w
    y = u * h
    d.line([x, 0, x, h], fill=(0, 255, 0) if i % 2 == 0 else (0, 120, 0), width=1)
    d.line([0, y, w, y], fill=(0, 255, 0) if i % 2 == 0 else (0, 120, 0), width=1)
for i in range(1, 10):
    u = i / 10.0
    d.text((u * w + 3, 4), "x%.1f" % u, fill=(255, 255, 0))
    d.text((4, u * h + 3), "y%.1f" % u, fill=(255, 255, 0))
d.text((4, 4), "生成图 %dx%d  缩放%.3f" % (W, H, sc), fill=(255, 80, 80))
out = os.path.join(ROOT, "face_gen", "_grid.png")
im.save(out)
print(out, im.size)
