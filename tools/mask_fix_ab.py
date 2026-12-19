# -*- coding: utf-8 -*-
"""出一张"窗口区域修复前后"的对照图，用来解释为什么抬手以前会被裁。

三层叠在一起（同尺寸、同一坐标系）：
  · 灰底方块   = v2 的区域（= 待机剪影，96x182，比例 0.527 —— 用户说的"竖屏框"）
  · 淡蓝色块   = v3 的区域（= 全动作静态包络，170x234，比例 0.726）
  · 深色人形   = 「举手」全程手臂最高的那一帧剪影
  · 亮红色     = 那一帧**落在 v2 区域之外**的部分 ← 这就是以前被 Windows 裁掉的
  · 洋红色     = 落在 v3 包络之外的部分 ← 期望 0 像素

输出 rig/_check/_mask_fix_ab.png（放大 2 倍 + 图例）

用法：python tools/mask_fix_ab.py
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                       # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine               # noqa: E402
from core import actions_skel as A                             # noqa: E402

DT = 1 / 60.0
H = 180


def sil(rig, eng):
    return np.asarray(rig.render(eng.nested()))[..., 3] > 24


def main():
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    cw, ch = rig.canvas_w, rig.canvas_h
    print("画布 %dx%d" % (cw, ch))

    # ---- v2 的区域：某一帧的待机剪影 ----
    eng = SkelEngine(IdleDrive(H=H, seed=3))
    for _ in range(180):                       # 跑满 3 秒待机，取一个稳定姿态
        eng.step(DT)
    idle = sil(rig, eng)
    ys, xs = np.nonzero(idle)
    print("v2 区域(待机剪影) %dx%d 比例 %.3f"
          % (xs.max() - xs.min() + 1, ys.max() - ys.min() + 1,
             (xs.max() - xs.min() + 1) / (ys.max() - ys.min() + 1)))

    # ---- 举手：取手臂抬得最高的那一帧 ----
    act = A.arms_up()
    eng = SkelEngine(IdleDrive(H=H, seed=3))
    eng.play(act, force=True)
    best, top = None, 10 ** 9
    for i in range(int(act.duration / DT) + 6):
        eng.step(DT)
        s = sil(rig, eng)
        yy, xx = np.nonzero(s)
        if len(yy) and yy.min() < top:
            top, best = int(yy.min()), s
    print("举手最高帧：剪影顶端 y=%d" % top)

    # ---- v3 的区域：静态包络 ----
    env = np.asarray(
        Image.open(os.path.join(ROOT, "rig", "_mask_envelope.png")).convert("L")
    ) > 127

    out_of_v2 = best & ~idle
    out_of_v3 = best & ~env
    print("举手帧落在 v2 区域外: %d px   （= 以前被裁掉的部分）"
          % int(out_of_v2.sum()))
    print("举手帧落在 v3 包络外: %d px   （= 现在仍会被裁，期望 0）"
          % int(out_of_v3.sum()))

    # ---- 合成 ----
    img = np.zeros((ch, cw, 3), np.uint8)
    img[...] = 255
    img[env] = (205, 224, 247)          # 新包络：淡蓝
    img[idle] = (205, 205, 205)         # 旧区域：灰
    img[best] = (90, 90, 90)            # 举手剪影：深灰
    img[out_of_v2] = (232, 48, 48)      # ★ 旧区域裁掉的部分：亮红
    img[out_of_v3] = (255, 0, 255)      # 连新包络都出界：洋红（期望 0）

    pil = Image.fromarray(img).resize((cw * 2, ch * 2), Image.NEAREST)
    pad = 78
    sheet = Image.new("RGB", (pil.width + 24, pil.height + pad + 16), (255, 255, 255))
    sheet.paste(pil, (12, pad))

    d = ImageDraw.Draw(sheet)
    d.text((12, 10), "gugugaga window visible-region fix  (H=%d, canvas %dx%d, 2x zoom)"
           % (H, cw, ch), fill=(0, 0, 0))
    legend = [
        ((205, 205, 205), "old region = one idle silhouette  %dx%d  ratio %.3f"
         % (xs.max() - xs.min() + 1, ys.max() - ys.min() + 1,
            (xs.max() - xs.min() + 1) / (ys.max() - ys.min() + 1))),
        ((205, 224, 247), "new region = all-action envelope  170x234  ratio 0.726"),
        ((90, 90, 90), "arms-up silhouette (topmost frame)"),
        ((232, 48, 48), "cut off by old region  ->  %d px" % int(out_of_v2.sum())),
        ((255, 0, 255), "outside new envelope   ->  %d px" % int(out_of_v3.sum())),
    ]
    for i, (col, txt) in enumerate(legend):
        y = 30 + i * 9
        d.rectangle([12, y, 24, y + 7], fill=col, outline=(80, 80, 80))
        d.text((29, y - 1), txt, fill=(0, 0, 0))

    out = os.path.join(ROOT, "rig", "_check", "_mask_fix_ab.png")
    sheet.save(out)
    print("saved ->", out)
    return 0 if not out_of_v3.any() else 1


if __name__ == "__main__":
    sys.exit(main())
