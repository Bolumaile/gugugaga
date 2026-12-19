# -*- coding: utf-8 -*-
"""由两眼中心解算相似变换，并把源图眼睛椭圆画到生成图上做目视校核。"""
import glob
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.rig_params import EYE_ELL  # noqa

front = np.array(Image.open(os.path.join(ROOT, "assets", "front.png")).convert("RGBA"))
fy, fx = np.nonzero(front[..., 3] > 128)
X0, Y0 = int(fx.min()), int(fy.min())
CW, CH = int(fx.max() - X0 + 1), int(fy.max() - Y0 + 1)

# 源：脸部裁框（与 face_src/_face_box.png 同参数）
FX0 = X0 + 0.10 * CW
FY0 = Y0 + 0.25 * CH
FW = 0.80 * CW
FH = 0.28 * CH

# 源眼在"脸框归一化"坐标
s_eye = {}
for k, (cx, cy, rx, ry) in EYE_ELL.items():
    s_eye[k] = ((X0 + cx * CW - FX0) / FW, (Y0 + cy * CH - FY0) / FH, rx * CW / FW, ry * CH / FH)
print("源（脸框归一化）:")
for k, v in s_eye.items():
    print("  {}  中心({:.4f},{:.4f})  半径({:.4f},{:.4f})".format(k, *v))

# 生成图里目视读到的两眼中心（归一化到生成图）
g_eye = {"eye_l": (0.250, 0.520), "eye_r": (0.720, 0.500)}
print("\n生成（目视读数）:", g_eye)

# 两点解相似变换： p_src = s*p_gen + t
dl = np.array([s_eye["eye_r"][0] - s_eye["eye_l"][0], s_eye["eye_r"][1] - s_eye["eye_l"][1]])
dg = np.array([g_eye["eye_r"][0] - g_eye["eye_l"][0], g_eye["eye_r"][1] - g_eye["eye_l"][1]])
s = float(np.linalg.norm(dl) / np.linalg.norm(dg))
t = np.array([s_eye["eye_l"][0] - s * g_eye["eye_l"][0],
              s_eye["eye_l"][1] - s * g_eye["eye_l"][1]])
print("\n尺度 s = {:.4f}   平移 t = ({:+.4f}, {:+.4f})".format(s, t[0], t[1]))

# 反变换：源 -> 生成（用于在生成图上画校验椭圆）
def src_to_gen(px, py):
    return ((px - t[0]) / s, (py - t[1]) / s)

gp = [p for p in sorted(glob.glob(os.path.join(ROOT, "face_gen", "*.png")))
      if not os.path.basename(p).startswith("_")][-1]
gimg = Image.open(gp).convert("RGB")
W, H = gimg.size
prev = gimg.copy()
d = ImageDraw.Draw(prev)
for k, (cx, cy, rx, ry) in s_eye.items():
    gx, gy = src_to_gen(cx, cy)
    grx, gry = rx / s, ry / s
    box = [(gx - grx) * W, (gy - gry) * H, (gx + grx) * W, (gy + gry) * H]
    d.ellipse(box, outline=(0, 255, 0), width=5)
    print("  画 {}: 生成坐标中心({:.3f},{:.3f}) 半径({:.3f},{:.3f}) -> px {} ".format(
        k, gx, gy, grx, gry, [int(v) for v in box]))

prev.resize((760, int(H * 760 / W)), Image.LANCZOS).save(
    os.path.join(ROOT, "face_gen", "_align_check.png"))
np.save(os.path.join(ROOT, "face_gen", "_align.npy"), np.array([s, t[0], t[1], FX0, FY0, FW, FH]))
print("\n-> face_gen/_align_check.png")
