# -*- coding: utf-8 -*-
"""表情补丁效果对照：静息 / 笑眼 / 半眯困倦 / 半眯抿嘴 / 闭眼，并排看对齐与接缝。

激活一个表情 = ① 该表情补丁 alpha=1；② 眼睛/虹膜/闭眼补丁 alpha=0。
补丁排在眼睛层**下面**，所以必须把上面那几层淡掉它才显形。
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig  # noqa: E402

OUT = os.path.join(ROOT, "rig", "_check")
RIG = os.path.join(ROOT, "rig")

FACE = None   # 由 main 填

EXPRS = [("静息", None), ("笑眼", "smile"), ("半眯困倦", "drowsy"),
         ("半眯抿嘴", "smirk"), ("闭眼", "shut")]


def pose_for(expr, names):
    """names 是全部补丁图层名（用于把非目标补丁关掉）"""
    p = {}
    for n in names:
        p.setdefault(n, {})["alpha"] = 0.0
    for n in ("eye_l", "eye_r", "iris_l", "iris_r", "eye_shut_l", "eye_shut_r"):
        p.setdefault(n, {})["alpha"] = 0.0
    if expr is None:
        for n in ("eye_l", "eye_r", "iris_l", "iris_r"):
            p.setdefault(n, {})["alpha"] = 1.0
    elif expr == "shut":
        p.setdefault("eye_shut_l", {})["alpha"] = 1.0
        p.setdefault("eye_shut_r", {})["alpha"] = 1.0
    else:
        for n in ("ex_%s_l" % expr, "ex_%s_r" % expr):
            p.setdefault(n, {})["alpha"] = 1.0
    return p


def font(size):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def main():
    H = int(os.environ.get("EX_H", "460"))
    rig = Rig(RIG, work_h=H)
    W, HH, ox, oy = rig.w, rig.h, rig.pad_l, rig.pad_t
    names = [n for n in rig.order if n.startswith("ex_")]
    if not names:
        print("没有表情补丁，先跑 tools/make_face.py")
        return
    print("补丁图层:", names)

    box = (ox + int(0.06 * W), oy + int(0.22 * HH), ox + int(0.94 * W), oy + int(0.52 * HH))
    tiles = []
    for label, expr in EXPRS:
        if expr in (None, "shut"):
            pass
        elif not any(n == "ex_%s_l" % expr for n in names):
            continue
        im = rig.render(pose_for(expr, names)).convert("RGB").crop(box)
        z = 2
        tiles.append((label, im.resize((im.width * z, im.height * z), Image.LANCZOS)))

    pad = 6
    Wt = sum(t[1].width for t in tiles) + pad * (len(tiles) + 1)
    Ht = max(t[1].height for t in tiles) + pad * 2 + 20
    sheet = Image.new("RGB", (Wt, Ht), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    f = font(16)
    x = pad
    for label, im in tiles:
        d.text((x + 3, 3), label, font=f, fill=(250, 225, 120))
        sheet.paste(im, (x, pad + 16))
        x += im.width + pad
    p = os.path.join(OUT, "_expr_check.png")
    sheet.save(p)
    print("->", p, sheet.size)


if __name__ == "__main__":
    main()
