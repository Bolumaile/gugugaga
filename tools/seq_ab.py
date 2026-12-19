# -*- coding: utf-8 -*-
"""对照 GIF：验证"帧序列路线"和"帧序修复"两件事。

出两组左右并排动图（左 = 旧/骨骼版，右 = 新/AI 帧序列版）：

  _ab_jump.gif      左 骨骼版 jump_joy  /  右 AI 帧序列 hop
  _ab_wave_order.gif  左 字符串帧序（旧 bug）  /  右 数字帧序（修复后）

用法：python tools/seq_ab.py
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig, frame_key                            # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine               # noqa: E402
from core import actions_skel as A                             # noqa: E402
from tools.rig_showcase import _save_gif, desktop_bg, _font    # noqa: E402

RIG_DIR = os.path.join(ROOT, "rig")
OUT = os.path.join(RIG_DIR, "_check")
DT = 1 / 60.0
H = 260


def side_by_side(rig, runs, seconds, frame_ms=30, label=""):
    """runs = [(标签, 构造函数)]，并排渲染成一张图序列。"""
    engs = []
    for _, fn in runs:
        e = SkelEngine(IdleDrive(H=H, seed=5))
        e.play(fn(), force=True)
        engs.append(e)
    w, h = rig.canvas_w, rig.canvas_h
    frames, acc = [], 0.0
    for _ in range(int(seconds / DT)):
        for e in engs:
            e.step(DT)
        acc += DT * 1000.0
        if acc < frame_ms - 1e-6:
            continue
        acc -= frame_ms
        row = Image.new("RGBA", (w * len(engs), h), (0, 0, 0, 0))
        for k, e in enumerate(engs):
            row.paste(rig.render(e.nested()), (k * w, 0))
        frames.append(row)
    # 加标注条
    lab = Image.new("RGB", (frames[0].width, 22), (250, 250, 252))
    d = ImageDraw.Draw(lab)
    f = _font(14)
    for k, (t, _) in enumerate(runs):
        d.text((k * w + 6, 4), t, font=f, fill=(30, 30, 34))
    out = []
    for fr in frames:
        im = Image.new("RGB", (lab.width, lab.height + fr.height), (250, 250, 252))
        im.paste(lab, (0, 0))
        im.paste(fr, (0, lab.height), fr)
        out.append(im.convert("RGBA"))
    return out


def main():
    rig = Rig(RIG_DIR, work_h=H)
    os.makedirs(OUT, exist_ok=True)

    # ---- 1. 蹦跳：骨骼版 vs AI 帧序列 ----
    runs = [("骨骼版 jump_joy", A.jump_joy), ("AI 帧序列 hop", A.jump_video)]
    fr = side_by_side(rig, runs, 5.4)
    p = os.path.join(OUT, "_ab_jump.gif")
    n = _save_gif(fr, p, frame_ms=30)
    print("蹦跳对照 %d 帧 %.2f MB -> %s" % (len(fr), n / 1048576.0, p))

    # ---- 2. 帧序：字符串序（旧 bug） vs 数字序 ----
    names = [J for J in os.listdir(os.path.join(RIG_DIR, "seq", "wave"))
             if J.endswith(".png")]
    perm = [int(J[2:-4]) for J in sorted(names)]        # 字符串序 -> 数字下标
    good = list(rig.seqs["wave"])
    n_step = int(4.6 / DT)

    def play_once():
        e = SkelEngine(IdleDrive(H=H, seed=5))
        e.play(A.wave_video(), force=True)
        out, acc = [], 0.0
        for _ in range(n_step):
            e.step(DT)
            acc += DT * 1000.0
            if acc >= 30.0 - 1e-6:
                acc -= 30.0
                out.append(rig.render(e.nested()).copy())
        return out

    rig.seqs["wave"] = [good[j] for j in perm]          # 换成旧的错序
    old = play_once()
    rig.seqs["wave"] = good                             # 换回正确序
    new = play_once()

    w, h = rig.canvas_w, rig.canvas_h
    lab = Image.new("RGB", (w * 2, 22), (250, 250, 252))
    d = ImageDraw.Draw(lab); f = _font(14)
    d.text((6, 4), "✗ 字符串帧序（Rig 旧行为）", font=f, fill=(160, 30, 30))
    d.text((w + 6, 4), "✓ 数字帧序（已修复）", font=f, fill=(20, 120, 40))
    fr = []
    for a, b in zip(old, new):
        im = Image.new("RGB", (w * 2, 22 + h), (250, 250, 252))
        im.paste(lab, (0, 0))
        im.paste(a, (0, 22), a)
        im.paste(b, (w, 22), b)
        fr.append(im.convert("RGBA"))
    p = os.path.join(OUT, "_ab_wave_order.gif")
    n = _save_gif(fr, p, frame_ms=30)
    print("帧序对照 %d 帧 %.2f MB -> %s" % (len(fr), n / 1048576.0, p))


if __name__ == "__main__":
    main()
