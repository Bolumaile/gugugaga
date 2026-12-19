# -*- coding: utf-8 -*-
"""auto_typing_self 的脸：四种眼睛处理并排比一次。

为什么要比：`ex_smirk` 不是"嘴角得意"，它是**替换整双眼睛**的补丁层
（core/anim_skel.face_fix：top 一到，真眼 alpha = 1-top*1.6 淡出）。
第一版给它 0.55 → 真眼淡到 0.12、补丁又只显一半，于是脸上两只眼睛都没有。
同理 `eye.sy` 也不只是压扁：sy 过 LID_FULL 就走同一条淡出路径。
所以"专注的眼神"到底用哪条通道，只能看图定，不能想当然。

用法：python tools/typing_face_cmp.py
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                   # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine, Track    # noqa: E402
from core import actions_skel as A                         # noqa: E402

OUT = os.path.join(ROOT, "rig", "_check")
H = int(os.environ.get("ACT_H", "440"))
DT = 1 / 60.0
U = float(os.environ.get("ACT_U", "0.5"))

rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
t = np.linspace(0.0, 1.0, rig.canvas_h, dtype=np.float32)[:, None, None]
BG = np.repeat((np.array((244, 242, 247), dtype=np.float32) * (1 - t)
                + np.array((216, 214, 224), dtype=np.float32) * t),
               rig.canvas_w, axis=1).astype(np.uint8)


def shot(smirk, lid):
    """smirk = ex_smirk 补丁的档位；lid = eye.sy（1 全睁，越小越垂）"""
    A.FACE_OVERRIDE["auto_typing_self"]["ex_smirk.alpha"] = [
        (0, 0), (0.24, smirk), (0.84, smirk), (1, 0)]
    act = A.auto_typing_self()
    for bn in ("eye_l", "eye_r"):
        act.tracks[bn + ".sy"] = Track([(0, 1), (0.25, lid),
                                        (0.85, lid), (1, 1)], "out")
    eng = SkelEngine(IdleDrive(H=H, seed=3))
    eng.play(act, force=True)
    for _ in range(max(1, int(round(U * act.duration / DT)))):
        eng.step(DT)
    cv = rig.render(eng.nested())
    im = Image.fromarray(BG, "RGB")
    im.paste(cv, (0, 0), cv)
    return im


def main():
    tiles = [
        ("A  补丁 0 / 眼皮 1.00（= 参考图那样睁眼往下看）", shot(0.00, 1.00)),
        ("B  补丁 .85 / 眼皮 1.00（半眯眼替换）", shot(0.85, 1.00)),
        ("C  补丁 0 / 眼皮 .92（轻微垂睑）", shot(0.00, 0.92)),
        ("D  补丁 0 / 眼皮 .84（垂得多，容易看成困）", shot(0.00, 0.84)),
    ]
    crop = (180, 110, 420, 330)
    ims = [im.crop(crop) for _, im in tiles]
    w, h = ims[0].size
    pad, labh = 10, 24
    cols = 2
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (w + pad) + pad,
                              rows * (h + labh + pad) + pad), (240, 238, 243))
    d = ImageDraw.Draw(sheet)
    try:
        f = ImageFont.truetype(os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), 15)
    except Exception:
        f = ImageFont.load_default()
    for i, (lab, _) in enumerate(tiles):
        x = pad + (i % cols) * (w + pad)
        y = pad + (i // cols) * (h + labh + pad)
        d.text((x + 2, y), lab, font=f, fill=(40, 36, 50))
        sheet.paste(ims[i], (x, y + labh))
    p = os.path.join(OUT, "_typing_face.png")
    sheet.save(p)
    print("->", p, sheet.size)


if __name__ == "__main__":
    main()
