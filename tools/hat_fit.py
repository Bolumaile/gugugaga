# -*- coding: utf-8 -*-
"""帽子站位试验台：把帽子按不同 crop_b / sy / w 套到头部上，出对照表挑最优。

站位语义（与 parts_layout.place 一致）：
  w        帽子内容宽度 / 角色总高
  sy       纵向额外压缩
  crop_b   从帽子底部裁掉的比例（切掉内腔）
  top      内容上边缘落在角色高度比例（替代 bottom，顶部对齐更稳）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw  # noqa: E402

import parts_layout as PL  # noqa: E402

OUT = os.path.join(PL.OUT_DIR, "_hat_fit.png")

CROPS = [0.00]
SYS = [1.00]
WS = [0.58, 0.63, 0.68]
TOP = 0.00


def render(spec, guide):
    PL.LAYOUT["hat"] = spec
    comp, _ = PL.build(with_face=True, guide=guide)
    return comp.convert("RGB")


def main():
    guide = PL.ref_guide()
    base = dict(PL.LAYOUT["hat"])
    cells = []
    for cb in CROPS:
        for sy in SYS:
            for w in WS:
                spec = dict(base)
                spec.update(w=w, sy=sy, crop_b=cb, top=TOP)
                spec.pop("bottom", None)
                img = render(spec, guide)
                t = img.copy()
                t.thumbnail((520, 10000), Image.LANCZOS)
                cells.append(((cb, sy, w), t))
    print("变体数:", len(cells))

    cw = max(t.width for _, t in cells)
    ch = max(t.height for _, t in cells)
    cols = 4
    rows = (len(cells) + cols - 1) // cols
    PAD, LBL = 6, 26
    sheet = Image.new("RGB", (cols * (cw + PAD), rows * (ch + PAD + LBL)), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    for i, (key, t) in enumerate(cells):
        r, c = divmod(i, cols)
        x = c * (cw + PAD) + (cw - t.width) // 2
        y = r * (ch + PAD + LBL)
        sheet.paste(t, (x, y + LBL))
        d.text((c * (cw + PAD) + 6, y + 6),
               "crop%.2f sy%.2f w%.2f" % key, fill=(20, 20, 20))
    sheet.save(OUT)
    print("写出", OUT, sheet.size)


if __name__ == "__main__":
    main()
