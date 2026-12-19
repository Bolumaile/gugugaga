# -*- coding: utf-8 -*-
"""把 原脸 / AI生成脸 并排拼一张小图，便于比对表情是否可用。"""
import glob
import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

src = os.path.join(ROOT, "face_src", "_face_box.png")
gens = sorted(glob.glob(os.path.join(ROOT, "face_gen", "*.png")))

items = [("原图(睁眼)", src)] + [(os.path.basename(p)[:14], p) for p in gens]

# 统一到同一显示高度
H = 360
thumbs = []
for label, p in items:
    im = Image.open(p).convert("RGB")
    w = max(1, int(round(im.width * H / im.height)))
    thumbs.append((label, im.resize((w, H), Image.LANCZOS)))

pad = 10
top = 26
W = sum(t[1].width for t in thumbs) + pad * (len(thumbs) + 1)
sheet = Image.new("RGB", (W, H + top + pad), (30, 30, 34))
d = ImageDraw.Draw(sheet)
x = pad
for label, im in thumbs:
    sheet.paste(im, (x, top))
    d.text((x + 2, 8), label, fill=(230, 230, 235))
    x += im.width + pad

out = os.path.join(ROOT, "face_gen", "_cmp.png")
sheet.save(out)
print("拼图", sheet.size, "->", out)
for label, p in items:
    print("  ", label, Image.open(p).size)
