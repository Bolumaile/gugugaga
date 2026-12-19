# -*- coding: utf-8 -*-
"""眨眼逐帧条：预热后强制眨眼，抽 12 帧看过渡是否自然。"""
import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from core.rig import Rig  # noqa
from core.anim_skel import SkelEngine, IdleDrive  # noqa

DT = 1 / 60.0
rig = Rig(os.path.join(ROOT, "rig"), work_h=420)
W, H, ox, oy = rig.w, rig.h, rig.pad_l, rig.pad_t
FACE = (ox + int(0.10 * W), oy + int(0.26 * H), ox + int(0.90 * W), oy + int(0.50 * H))

eng = SkelEngine(IdleDrive(H=H, seed=5))
for _ in range(90):                      # 预热：让平滑器状态到位
    eng.step(DT)

frames = []
eng.idle.poke_blink(force=True)
for i in range(12):
    p = eng.step(DT)
    im = rig.render(eng.nested()).convert("RGB").crop(FACE)
    frames.append((i * DT * 1000, im, p.get("eye_l.alpha", 1.0), p.get("shut_l.alpha", 0.0)))

Z = 1
tw, th = frames[0][1].size
cols = 6
rows = (len(frames) + cols - 1) // cols
pad = 6
sheet = Image.new("RGB", (cols * (tw + pad) + pad, rows * (th + 20 + pad) + pad), (26, 26, 30))
d = ImageDraw.Draw(sheet)
for n, (ms, im, ea, sa) in enumerate(frames):
    cx = pad + (n % cols) * (tw + pad)
    cy = pad + (n // cols) * (th + 20 + pad)
    d.text((cx + 2, cy), "%dms  eye%.2f/shut%.2f" % (ms, ea, sa), fill=(250, 225, 120))
    sheet.paste(im, (cx, cy + 16))
out = os.path.join(ROOT, "rig", "_check", "_blink_seq.png")
sheet.save(out)
print("->", out, sheet.size)
