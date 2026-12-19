# -*- coding: utf-8 -*-
"""眨眼对照动图：旧方案(只压扁眼睛) vs 新方案(闭眼补丁) 并排。

旧方案 = 把 shut 层 alpha 固定为 0，仅剩 eye.sy 压扁 —— 即之前发的 GIF 的效果。
新方案 = 正常走 lid_fix。
两边都取脸部特写放大，眨眼才看得清。
"""
import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from core.rig import Rig  # noqa
from core.anim_skel import SkelEngine, IdleDrive  # noqa

DT = 1 / 60.0
H = 360
rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
W, Hh, ox, oy = rig.w, rig.h, rig.pad_l, rig.pad_t
FACE = (ox + int(0.12 * W), oy + int(0.26 * Hh), ox + int(0.88 * W), oy + int(0.48 * Hh))
Z = 2

OLD_OFF = {"shut_l.alpha": 0.0, "shut_r.alpha": 0.0}


def build(new):
    eng = SkelEngine(IdleDrive(H=Hh, seed=11))
    for _ in range(120):
        eng.step(DT)
    eng.idle.poke_blink(force=True)
    frames = []
    for i in range(170):
        if i == 55:                    # 第二次眨眼（next_blink 会被引擎自己改写，不能直接设）
            eng.idle.poke_blink(force=True)
        p = eng.step(DT)
        pose = eng.nested()
        if not new:
            pose.setdefault("shut_l", {})["alpha"] = 0.0
            pose.setdefault("shut_r", {})["alpha"] = 0.0
        im = rig.render(pose).convert("RGB").crop(FACE)
        frames.append(im.resize((im.width * Z, im.height * Z), Image.LANCZOS))
    return frames


print("渲染 旧方案 ...")
old = build(False)
print("渲染 新方案 ...")
new = build(True)

pad, top = 8, 20
w, h = new[0].size
sheet = []
for a, b in zip(old, new):
    canvas = Image.new("RGB", (w * 2 + pad * 3, h + top + pad), (24, 24, 28))
    d = ImageDraw.Draw(canvas)
    d.text((pad + 2, 4), "旧：只压扁眼睛", fill=(255, 150, 150))
    d.text((pad * 2 + w + 2, 4), "新：AI 闭眼补丁", fill=(150, 255, 170))
    canvas.paste(a, (pad, top))
    canvas.paste(b, (pad * 2 + w, top))
    sheet.append(canvas)

out = os.path.join(ROOT, "rig", "_check", "_blink_ab.gif")
# 抽帧成 GIF（每 2 帧取 1，控制体积）
keep = sheet[::2]
keep[0].save(out, save_all=True, append_images=keep[1:], duration=33, loop=0,
             optimize=True)
print("->", out, keep[0].size, len(keep), "帧")
