# -*- coding: utf-8 -*-
"""把指定动作按大尺寸抽帧拼成对照图，用来看"动作到底哪里别扭"。

用法：
  python tools/act_inspect.py 摸头 开心 害羞 惊讶
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                   # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine           # noqa: E402
from core import actions_skel as A                         # noqa: E402

OUT = os.path.join(ROOT, "rig", "_check")
DT = 1 / 60.0
H = int(os.environ.get("ACT_H", "440"))

# 检查用的底色。**必须叠底色再导出，不能直接 convert("RGB")** ——
# 直接丢 alpha 会把"alpha 只有 20 的白色边缘像素"显示成实心白线，
# 于是看出根本不存在的"白条 / 白缝"（踩过，白查了半天）。
BG_A = (244, 242, 247)
BG_B = (216, 214, 224)


def backdrop(w, h):
    top = np.array(BG_A, dtype=np.float32)
    bot = np.array(BG_B, dtype=np.float32)
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    arr = (top[None, None, :] * (1 - t) + bot[None, None, :] * t)
    return Image.fromarray(np.repeat(arr, w, axis=1).astype(np.uint8), "RGB")


def flatten(im, w, h):
    bg = backdrop(w, h)
    bg.paste(im, (0, 0), im)
    return bg


def font(size):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def main():
    names = sys.argv[1:]
    if not names:
        names = ["摸头", "开心", "害羞", "惊讶"]
    cat = {}
    for grp in (A.MENU_POSE, A.MENU_FACE, A.MENU_EGG):
        for lab, fn in grp:
            cat[lab] = fn

    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    CW, CH = rig.canvas_w, rig.canvas_h
    f = font(16)
    rows = []
    for lab in names:
        fn = cat.get(lab)
        if fn is None:
            candidate = getattr(A, lab, None)
            fn = candidate if callable(candidate) else None
        if fn is None:
            print("跳过（找不到动作）", lab)
            continue
        eng = SkelEngine(IdleDrive(H=H, seed=3))
        eng.play(fn(), force=True)
        act = eng.action
        n = int(act.duration / DT) + 4
        picks = np.linspace(0, n - 1, 6).astype(int)
        row = []
        for i in range(n):
            eng.step(DT)
            if i in picks:
                row.append(flatten(rig.render(eng.nested()), CW, CH))
        rows.append((lab, row))
        print("  ·", lab, "duration %.2fs" % act.duration)

    if not rows:
        return
    tw, th = rows[0][1][0].size
    pad, labw = 4, 64
    cols = max(len(r) for _, r in rows)
    W = labw + cols * (tw + pad) + pad
    Hh = len(rows) * (th + pad) + pad
    sheet = Image.new("RGB", (W, Hh), (240, 238, 243))
    d = ImageDraw.Draw(sheet)
    for ri, (lab, row) in enumerate(rows):
        y = pad + ri * (th + pad)
        d.text((4, y + th // 2), lab, font=f, fill=(40, 36, 50))
        for ci, im in enumerate(row):
            sheet.paste(im, (labw + ci * (tw + pad), y))
    p = os.path.join(OUT, "_act_inspect.png")
    sheet.save(p)
    print("->", p, sheet.size)


if __name__ == "__main__":
    main()
