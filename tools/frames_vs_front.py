# -*- coding: utf-8 -*-
"""把 frames/ 里的 AI 序列帧 与 骨骼版素材 并排对比（同高、脚底对齐）。

回答的问题：**之前做的序列动画帧能不能直接用？**
数字上比过（frames 内容框比 front 宽 11~12%），但必须肉眼并排看一次，
才能判断差的是"姿势/手臂张开"还是"整套比例根本不同"。

用法：
  python tools/frames_vs_front.py
输出：
  rig/_check/_frames_vs_front.png
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

OUT = os.path.join(ROOT, "rig", "_check")
os.makedirs(OUT, exist_ok=True)

# 要对比的素材：标签 -> 路径
ITEMS = [
    ("骨骼源图 front.png", "assets/front.png"),
    ("out_final f_000", "frames/out_final/f_000.png"),
    ("out_final f_001", "frames/out_final/f_001.png"),
    ("out_final f_002", "frames/out_final/f_002.png"),
    ("out_final f_003", "frames/out_final/f_003.png"),
    ("out_blink2 f_001", "frames/out_blink2/f_001.png"),
]

H = float(os.environ.get("FVH", "560"))   # 统一显示高度（内容框高度）
PER_ROW = int(os.environ.get("FVR", "6"))  # 每行放几个
GAP = 14
PAD = 10
LAB_H = 22


def font(size):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def content_box(im):
    """返回不透明内容框 (x0,y0,x1,y1)；全透明返回 None"""
    a = np.asarray(im.convert("RGBA"))[..., 3]
    ys, xs = np.nonzero(a > 8)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def bottom_row(im):
    """最低的不透明行（脚底）"""
    a = np.asarray(im.convert("RGBA"))[..., 3]
    ys, xs = np.nonzero(a > 40)
    if len(ys) == 0:
        return None
    return int(ys.max())


def load_norm(path):
    """按统一高度缩放，返回 (缩放后图, 内容框, 脚底行, 原始尺寸)"""
    im = Image.open(path).convert("RGBA")
    cb = content_box(im)
    if cb is None:
        return None
    ch = cb[3] - cb[1]
    s = H / float(ch)
    im2 = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))),
                    Image.LANCZOS)
    cb2 = tuple(int(v * s) for v in cb)
    return im2, cb2, bottom_row(im2), im.size


def backdrop(w, h):
    a = np.array((248, 246, 251), dtype=np.float32)
    b = np.array((214, 212, 222), dtype=np.float32)
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    arr = (a[None, None, :] * (1 - t) + b[None, None, :] * t)
    return Image.fromarray(np.repeat(arr, w, axis=1).astype(np.uint8), "RGB")


def main():
    loaded = []
    for lab, rel in ITEMS:
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            print("缺文件，跳过", rel)
            continue
        r = load_norm(p)
        if r is None:
            print("空图，跳过", rel)
            continue
        im2, cb2, bot, orig = r
        loaded.append((lab, im2, cb2, bot, orig, rel))
        cw, chh = cb2[2] - cb2[0], cb2[3] - cb2[1]
        print("%-22s 原始 %-11s 内容框 %dx%d  宽高比 %.4f  缩放比 %.3f"
              % (lab, "%dx%d" % orig, cw, chh, cw / float(chh),
                 H / (cb2[3] - cb2[1])))

    if not loaded:
        return

    # 布局：每格宽度按内容框宽的 1.9 倍留白，统一脚底基线；超宽自动折行
    cellw = max(int((it[2][2] - it[2][0]) * 1.9) for it in loaded)
    cellw = max(cellw, 200)
    baseline = int(H * 0.96)          # 脚底在格子里的 y
    cellh = int(H * 1.22)

    nrow = (len(loaded) + PER_ROW - 1) // PER_ROW
    ncol = min(len(loaded), PER_ROW)
    W = PAD * 2 + ncol * (cellw + GAP) - GAP
    Hh = PAD * 2 + nrow * (LAB_H + cellh + 26 + GAP) - GAP
    sheet = backdrop(W, Hh).convert("RGB")
    d = ImageDraw.Draw(sheet)
    f = font(16)
    fb = font(13)

    for i, (lab, im2, cb2, bot, orig, rel) in enumerate(loaded):
        ri, ci = divmod(i, PER_ROW)
        x0 = PAD + ci * (cellw + GAP)
        y0 = PAD + ri * (LAB_H + cellh + 26 + GAP)
        cw = cb2[2] - cb2[0]
        # 脚底基线（每行一条）
        d.line([(x0, y0 + LAB_H + baseline), (x0 + cellw, y0 + LAB_H + baseline)],
               fill=(196, 128, 128), width=1)
        # 水平居中（按内容框中心），垂直按脚底对齐
        dx = int(x0 + cellw / 2.0 - (cb2[0] + cb2[2]) / 2.0)
        dy = int(y0 + LAB_H + baseline - (bot if bot is not None else cb2[3]))
        sheet.paste(im2, (dx, dy), im2)
        d.text((x0 + 2, y0 + 2), lab, font=f, fill=(36, 32, 46))
        d.text((x0 + 2, y0 + LAB_H + cellh + 2),
               "画布 %d×%d  内容框 %d×%d  宽高比 %.4f"
               % (orig[0], orig[1], cw, cb2[3] - cb2[1],
                  cw / float(cb2[3] - cb2[1])),
               font=fb, fill=(92, 86, 104))

    p = os.path.join(OUT, "_frames_vs_front.png")
    sheet.save(p)
    print("->", p, sheet.size)


if __name__ == "__main__":
    main()
