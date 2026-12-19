# -*- coding: utf-8 -*-
"""用"脸部皮肤连通域"解算 生成图 -> front.png 的相似变换。

皮肤是大面积均匀色块，比睫毛稳得多。
输出：把源图双眼椭圆映射到生成图上的预览，用于目视校核。
"""
import glob
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.rig_params import EYE_ELL  # noqa


def skin_mask(rgb):
    R, G, B = rgb[..., 0].astype(np.float32), rgb[..., 1].astype(np.float32), rgb[..., 2].astype(np.float32)
    L = 0.299 * R + 0.587 * G + 0.114 * B
    mx = np.maximum(np.maximum(R, G), B)
    mn = np.minimum(np.minimum(R, G), B)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1) * 100, 0)
    return (R - B > 18) & (L > 140) & (sat < 62)


def biggest_blob_bbox(mask, ymax):
    """取上半部分里皮肤像素的 bbox 与质心（不跑连通域，够用）"""
    m = mask.copy()
    m[int(ymax):] = False
    ys, xs = np.nonzero(m)
    return xs, ys


# ---------- 源 ----------
front = np.array(Image.open(os.path.join(ROOT, "assets", "front.png")).convert("RGBA"))
fa = front[..., :3]
fy, fx = np.nonzero(front[..., 3] > 128)
X0, Y0 = int(fx.min()), int(fy.min())
CW, CH = int(fx.max() - X0 + 1), int(fy.max() - Y0 + 1)

s_msk = skin_mask(fa)
s_msk[:, :X0] = False
s_msk[:, X0 + CW:] = False
s_msk[:Y0] = False
s_msk[Y0 + CH:] = False
s_xs, s_ys = biggest_blob_bbox(s_msk, Y0 + 0.52 * CH)
s_c = (float(s_xs.mean()), float(s_ys.mean()))
s_box = (int(s_xs.min()), int(s_ys.min()), int(s_xs.max()), int(s_ys.max()))
print("源脸皮肤  质心 ({:.1f},{:.1f})  bbox {}  点数 {}".format(
    s_c[0], s_c[1], s_box, len(s_xs)))

# ---------- 生成 ----------
gp = [p for p in sorted(glob.glob(os.path.join(ROOT, "face_gen", "*.png")))
      if not os.path.basename(p).startswith("_")][-1]
gimg = Image.open(gp).convert("RGB")
g = np.array(gimg)
g_msk = skin_mask(g)
g_xs, g_ys = biggest_blob_bbox(g_msk, 0.62 * g.shape[0])
g_c = (float(g_xs.mean()), float(g_ys.mean()))
g_box = (int(g_xs.min()), int(g_ys.min()), int(g_xs.max()), int(g_ys.max()))
print("生成脸皮肤 质心 ({:.1f},{:.1f})  bbox {}  点数 {}".format(
    g_c[0], g_c[1], g_box, len(g_xs)))

# ---------- 变换 ----------
# 用两个独立尺度（宽/高）核对，取平均
sw = (g_box[2] - g_box[0]) / max(1.0, s_box[2] - s_box[0])
sh = (g_box[3] - g_box[1]) / max(1.0, s_box[3] - s_box[1])
s = (sw + sh) / 2.0
print("\n尺度  宽度比 {:.5f}  高度比 {:.5f}  ->  采用 {:.5f}".format(sw, sh, s))
print("（宽度比/高度比不一致说明脸形被改过，差值 {:.4f}）".format(abs(sw - sh)))

tx = g_c[0] - s * s_c[0]
ty = g_c[1] - s * s_c[1]


def map_pt(x, y):
    return (s * x + tx, s * y + ty)


# ---------- 画预览 ----------
prev = gimg.copy()
d = ImageDraw.Draw(prev)
for k, (cx, cy, rx, ry) in EYE_ELL.items():
    px = X0 + cx * CW
    py = Y0 + cy * CH
    prx, pry = rx * CW, ry * CH
    gx, gy = map_pt(px, py)
    grx, gry = prx * s, pry * s
    d.ellipse([gx - grx, gy - gry, gx + grx, gy + gry], outline=(0, 255, 0), width=4)
    print("  {} 源({:.0f},{:.0f}) -> 生成({:.0f},{:.0f})  半径({:.0f},{:.0f})".format(
        k, px, py, gx, gy, grx, gry))
# 十字标出质心
gx, gy = g_c
d.line([gx - 40, gy, gx + 40, gy], fill=(255, 0, 255), width=3)
d.line([gx, gy - 40, gx, gy + 40], fill=(255, 0, 255), width=3)

prev.save(os.path.join(ROOT, "face_gen", "_eyemap.png"))
np.save(os.path.join(ROOT, "face_gen", "_xform.npy"), np.array([s, tx, ty]))
print("\n预览 -> face_gen/_eyemap.png   变换 -> face_gen/_xform.npy")
