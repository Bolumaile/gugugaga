# -*- coding: utf-8 -*-
"""逐帧量「实际剪影 超出 窗口包络」的像素数，定位窗口裁切到底出在哪个动作。

不猜。对全动作库（含 FrameSeq 帧序列动作）的每一帧渲染 alpha，
与 rig/_mask_envelope.png 做差集，报越界像素。
"""
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                       # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine               # noqa: E402
from core import actions_skel as A                             # noqa: E402
from tools.mask_envelope import collect                        # noqa: E402

DT = 1 / 60.0
ALPHA_ON = 24


def load_env(shape):
    p = os.path.join(ROOT, "rig", "_mask_envelope.png")
    im = Image.open(p).convert("L")
    h, w = shape
    if im.size != (w, h):
        im = im.resize((w, h), Image.BILINEAR)
    return np.asarray(im) > 127, im.size


def main():
    H = 180
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    shape = (rig.canvas_h, rig.canvas_w)
    env, raw_size = load_env(shape)
    print("画布 %dx%d   包络文件原始尺寸 %s" % (shape[1], shape[0], raw_size))
    ys, xs = np.nonzero(env)
    print("包络 bbox x[%d,%d] y[%d,%d] = %dx%d (比例 %.3f)"
          % (xs.min(), xs.max() + 1, ys.min(), ys.max() + 1,
             xs.max() + 1 - xs.min(), ys.max() + 1 - ys.min(),
             (xs.max() + 1 - xs.min()) / (ys.max() + 1 - ys.min())))

    # ---------------- 待机 ----------------
    eng = SkelEngine(IdleDrive(H=rig.h, seed=11))
    idle_union = np.zeros(shape, bool)
    worst_idle = (0, -1)
    for i in range(600):
        eng.step(DT)
        a = np.asarray(rig.render(eng.nested()))[..., 3] > ALPHA_ON
        idle_union |= a
        out = int((a & ~env).sum())
        if out > worst_idle[0]:
            worst_idle = (out, i)
    ys, xs = np.nonzero(idle_union)
    print("\n【待机】600 帧剪影并集 bbox x[%d,%d] y[%d,%d] = %dx%d (比例 %.3f)"
          % (xs.min(), xs.max() + 1, ys.min(), ys.max() + 1,
             xs.max() + 1 - xs.min(), ys.max() + 1 - ys.min(),
             (xs.max() + 1 - xs.min()) / (ys.max() + 1 - ys.min())))
    print("        越界最多帧 = 第 %d 帧，越界 %d px" % (worst_idle[1], worst_idle[0]))

    # ---------------- 全动作 ----------------
    acts = collect()
    print("\n动作数 %d" % len(acts))
    rows = []
    for lab, act in acts:
        e = SkelEngine(IdleDrive(H=rig.h, seed=11))
        e.play(act, force=True)
        dur = float(getattr(act, "duration", 0.0))
        n = int(dur / DT) + 8
        mx, mxf, frames = 0, -1, 0
        for i in range(n):
            e.step(DT)
            a = np.asarray(rig.render(e.nested()))[..., 3] > ALPHA_ON
            frames += 1
            out = int((a & ~env).sum())
            if out > mx:
                mx, mxf = out, i
        rows.append((mx, lab, dur, frames, mxf))

    rows.sort(reverse=True)
    print("\n%-18s %8s %8s %8s" % ("动作", "越界px", "时长s", "帧数"))
    for mx, lab, dur, frames, mxf in rows[:18]:
        flag = "  <== 会被裁" if mx > 0 else ""
        print("%-18s %8d %8.2f %8d%s" % (lab, mx, dur, frames, flag))

    bad = [r for r in rows if r[0] > 0]
    print("\n有越界动作 %d / %d" % (len(bad), len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
