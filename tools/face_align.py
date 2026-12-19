# -*- coding: utf-8 -*-
"""表情层对齐：把 frames/out_final 的 AI 表情帧对齐到 assets/front.png 的坐标系。

对齐策略：以"内容框高度"定缩放，以"内容框顶部 + 水平中心"定位。
输出并排头部特写，肉眼确认能否直接用作表情层。
"""
import os
import json

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "rig", "_check")

meta = json.load(open(os.path.join(ROOT, "rig", "_stack.json"), encoding="utf-8"))
CANVAS = tuple(meta["canvas"])          # 内容框尺寸，随 assets/front.png 变（现 622x1108）


def measure(im):
    a = np.asarray(im).astype(np.float32)
    rgb, al = a[..., :3], a[..., 3]
    op = al > 128
    ys, xs = np.nonzero(op)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def align_to(im, ref_box, scale=None):
    """把 im 按 ref_box 对齐，返回 (缩放后图, 落点)"""
    b = measure(im)
    h = b[3] - b[1]
    s = scale if scale else (ref_box[3] - ref_box[1]) / float(h)
    nw, nh = int(round(im.width * s)), int(round(im.height * s))
    scaled = im.resize((nw, nh), Image.LANCZOS)
    # 水平：内容框中心对齐；竖直：内容框顶部对齐
    dx = int(round((ref_box[0] + ref_box[2]) / 2.0 - (b[0] + b[2]) / 2.0 * s))
    dy = int(round(ref_box[1] - b[1] * s))
    return scaled, (dx, dy), s


base = Image.open(os.path.join(ROOT, "assets", "front.png")).convert("RGBA")

# 基准内容框（用实测值，等于 588x1101@(10,19)）
bb = measure(base)
print("front 内容框:", bb, "尺寸", bb[2] - bb[0], bb[3] - bb[1])

frames = {}
for i in range(4):
    p = os.path.join(ROOT, "frames", "out_final", "f_%03d.png" % i)
    frames[i] = Image.open(p).convert("RGBA")

print("\n=== 对齐（缩放到同一内容高，顶对齐 + 水平居中）===")
aligned = {}
for i, im in sorted(frames.items()):
    sc, pos, s = align_to(im, bb)
    aligned[i] = (sc, pos)
    print("  f_%03d scale=%.4f  落点 %s  尺寸 %s" % (i, s, pos, sc.size))

# ---- 预览 1：整身并排 ----
W, H = base.size
sheet = Image.new("RGBA", (W * 5, H), (248, 246, 249, 255))
sheet.alpha_composite(base, (0, 0))
for k, i in enumerate(sorted(aligned)):
    sc, pos = aligned[i]
    sheet.alpha_composite(sc, (pos[0] + W * (k + 1), pos[1]))
sheet.resize((sheet.width // 2, sheet.height // 2), Image.LANCZOS).save(
    os.path.join(OUT, "_face_body.png"))
print("\n整身并排:", os.path.join(OUT, "_face_body.png"))

# ---- 预览 2：头部特写（内容框 y 0.10~0.55，放大 1.6x）----
y0 = int(bb[1] + 0.10 * (bb[3] - bb[1]))
y1 = int(bb[1] + 0.55 * (bb[3] - bb[1]))
head = Image.new("RGBA", (W * 5, y1 - y0), (248, 246, 249, 255))
head.alpha_composite(base.crop((0, y0, W, y1)), (0, 0))
for k, i in enumerate(sorted(aligned)):
    sc, pos = aligned[i]
    crop = sc.crop((0, y0 - pos[1], sc.width, y1 - pos[1]))
    head.alpha_composite(crop, (W * (k + 1), 0))
head = head.resize((int(head.width * 1.6), int(head.height * 1.6)), Image.LANCZOS)
head.save(os.path.join(OUT, "_face_head.png"))
print("头部特写:", os.path.join(OUT, "_face_head.png"), head.size)

# ---- 数值：脸部关键列/行在两者中的位置差 ----
print("\n=== 关键结构位置对比（内容框归一化 y，用暗色像素密度找头发/眼/嘴）===")
def profile(im, tag):
    a = np.asarray(im).astype(np.float32)
    op = a[..., 3] > 128
    L = a[..., :3].mean(2)
    dark = op & (L < 70)
    # 只看中间 40% 宽度、上半身
    x0, x1 = int(im.width * 0.30), int(im.width * 0.70)
    ylim = int(im.height * 0.62)
    col = dark[:ylim, x0:x1].mean(1)
    rows = []
    for fy in (0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50):
        y = min(ylim - 1, int(fy * im.height))
        rows.append("%.2f:%.2f" % (fy, col[y]))
    print("  %-12s %s" % (tag, "  ".join(rows)))

profile(base, "front")
for i, im in sorted(frames.items()):
    profile(im, "f_%03d" % i)
