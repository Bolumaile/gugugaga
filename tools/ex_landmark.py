# -*- coding: utf-8 -*-
"""在 AI 表情帧里定位双眼中心，并画出标记供目视校核。

难点（踩过）：睫毛色 / 皮肤色 / 皮肤连通域三种自动判据都会被发丝、眉毛、
帽子、围巾污染，结论会反过来。所以这里只用一条**很窄**的判据：
  眼白 = 亮度高 + 饱和度低 + **上下邻近有更暗的像素**（局部对比）
再用"必须成对、左右各一、关于中轴对称"来筛选。
最后**必须目视校核**（脚本会输出带标记的图）。
"""
import os
import sys
import glob

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def content_box(arr, thr=128):
    """arr 是 HxWx4 的 RGBA 数组，返回 alpha>thr 的外接框"""
    ys, xs = np.nonzero(arr[..., 3] > thr)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def locate(path, tag):
    im = Image.open(path).convert("RGBA")
    arr = np.array(im).astype(np.float32)
    a = arr[..., 3]
    x0, y0, x1, y1 = content_box(arr)
    W, H = x1 - x0, y1 - y0
    R, G, B = arr[..., 0], arr[..., 1], arr[..., 2]
    L = 0.299 * R + 0.587 * G + 0.114 * B
    mx = np.max(arr[..., :3], axis=2)
    mn = np.min(arr[..., :3], axis=2)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6) * 255, 0)

    op = a > 200
    bright = op & (L > 168) & (sat < 46)

    # 只保留"上下 5px 内有明显更暗像素"的亮块 -> 眼白（被睫毛/虹膜包着）
    dark = op & (L < 120)
    near_dark = np.zeros_like(bright)
    rad = 6
    for dy in range(-rad, rad + 1):
        for dx in range(-rad, rad + 1):
            if dx * dx + dy * dy > rad * rad:
                continue
            near_dark |= np.roll(np.roll(dark, dy, 0), dx, 1)
    cand = bright & near_dark & ~dark

    # 限制在脸部纵向带（眼线大致在内容高 22%~42%）
    band = np.zeros_like(cand)
    band[int(y0 + 0.20 * H):int(y0 + 0.44 * H), int(x0 + 0.10 * W):int(x0 + 0.90 * W)] = True
    cand &= band

    ys, xs = np.nonzero(cand)
    print("%-24s 内容 %dx%d  眼白候选 %d px" % (tag, W, H, len(ys)))
    if len(ys) == 0:
        return None
    cx_mid = x0 + W / 2.0
    left = xs < cx_mid
    res = {}
    for k, sel in (("eye_l", left), ("eye_r", ~left)):
        if sel.sum() < 8:
            print("   %s 候选不足" % k)
            continue
        mx_, my_ = float(xs[sel].mean()), float(ys[sel].mean())
        res[k] = (mx_, my_)
        print("   %s  绝对(%.1f,%.1f)  内容归一化(%.4f,%.4f)  点数 %d"
              % (k, mx_, my_, (mx_ - x0) / W, (my_ - y0) / H, int(sel.sum())))
    if len(res) == 2:
        d = res["eye_r"][0] - res["eye_l"][0]
        print("   眼距 %.1f px = 内容高 %.4f  中点x %.4f"
              % (d, d / H, ((res["eye_l"][0] + res["eye_r"][0]) / 2 - x0) / W))

    # ---- 画标记 ----
    vis = im.copy()
    dr = ImageDraw.Draw(vis)
    # 百分比网格
    for u in range(1, 10):
        x = x0 + W * u / 10.0
        dr.line([(x, y0), (x, y1)], fill=(0, 200, 255, 110), width=1)
        dr.text((x + 1, y0 + 2), str(u), fill=(0, 160, 220, 255))
    for v in range(1, 10):
        y = y0 + H * v / 10.0
        dr.line([(x0, y), (x1, y)], fill=(0, 200, 255, 110), width=1)
        dr.text((x0 + 2, y + 1), str(v), fill=(0, 160, 220, 255))
    dr.rectangle([x0, y0, x1 - 1, y1 - 1], outline=(255, 60, 60, 255), width=2)
    for k, (mx_, my_) in res.items():
        dr.ellipse([mx_ - 6, my_ - 6, mx_ + 6, my_ + 6], outline=(255, 0, 255, 255), width=2)
        dr.line([(mx_ - 14, my_), (mx_ + 14, my_)], fill=(255, 0, 255, 255), width=1)
        dr.line([(mx_, my_ - 14), (mx_, my_ + 14)], fill=(255, 0, 255, 255), width=1)
    bg = Image.new("RGB", vis.size, (235, 233, 237))
    bg.paste(vis, (0, 0), vis)
    out = os.path.join(ROOT, "rig", "_check", "_lm_%s.png" % tag.replace("/", "_"))
    bg.save(out)
    print("   ->", out)
    return res


if __name__ == "__main__":
    targets = sys.argv[1:] or [
        "frames/out_blink2/f_002.png",
        "frames/out_final/f_001.png",
        "frames/out_final/f_000.png",
    ]
    for t in targets:
        p = os.path.join(ROOT, t)
        locate(p, os.path.basename(os.path.dirname(p)) + "_" + os.path.basename(p)[:-4])
        print()
