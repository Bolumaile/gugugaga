# -*- coding: utf-8 -*-
"""诊断5：帽子内腔能不能靠"局部纹理度"识别出来（内腔光滑，绒毛粗糙）。"""
import numpy as np
from PIL import Image, ImageFilter

import os
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
a = np.asarray(Image.open(os.path.join(_ROOT, "layers", "ready", "hat.png")).convert("RGBA")).astype(np.float32)
rgb, al = a[:, :, :3], a[:, :, 3]
lum = rgb.mean(2)
H, W = lum.shape
print("尺寸", W, "x", H)

L = Image.fromarray(np.clip(lum, 0, 255).astype(np.uint8), "L")
k = 9
mx = np.asarray(L.filter(ImageFilter.MaxFilter(k))).astype(np.float32)
mn = np.asarray(L.filter(ImageFilter.MinFilter(k))).astype(np.float32)
tex = mx - mn

pts = {
    "毛球": (190, 789), "帽顶": (556, 789), "帽身左下": (760, 420),
    "浅色帽檐带": (921, 789), "内腔中心": (1170, 789), "内腔左": (1180, 500),
    "外沿绒毛(左)": (1180, 130), "外沿绒毛(底)": (1400, 789),
}
print("\n%-14s %8s %8s" % ("位置", "lum", "tex(9x9)"))
for name, (y, x) in pts.items():
    if 0 <= y < H and 0 <= x < W:
        print("%-14s %8.1f %8.1f    alpha=%.0f" % (name, lum[y, x], tex[y, x], al[y, x]))
    else:
        print("%-14s 越界" % name)

# 内腔掩码：低纹理 & 在轮廓内
cav = (tex < 12) & (al > 128)
print("\n低纹理(tex<12)像素占比 %.4f" % cav.mean())
for t in (6, 8, 10, 12, 16, 20, 26):
    print("  tex<%2d -> 占比 %.4f" % (t, ((tex < t) & (al > 128)).mean()))

# 可视化
vis = np.dstack([rgb.astype(np.uint8), (al * (0.25 + 0.75 * (tex / max(1.0, tex.max())))).astype(np.uint8)])
Image.fromarray(vis, "RGBA").resize((W // 2, H // 2)).save(os.path.join(_ROOT, "layers", "_hat_tex.png"))
print("纹理可视化 -> layers/_hat_tex.png")
