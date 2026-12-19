# -*- coding: utf-8 -*-
"""两个体检：
  A. rig/arm_l.png / arm_r.png 的 alpha 现状（AI 补绘有没有把柔边弄丢）
  B. 全部动作里，角色剪影离画布边缘最近多少像素（= 还有多少"被框裁"余量）
"""
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                     # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine             # noqa: E402
from core import actions_skel as A                           # noqa: E402

RIG = os.path.join(ROOT, "rig")
OUT = os.path.join(RIG, "_check")
DT = 1 / 60.0

print("=== A. 手臂图层 alpha 现状 ===")
for nm in ("arm_l", "arm_r"):
    im = Image.open(os.path.join(RIG, nm + ".png")).convert("RGBA")
    a = np.asarray(im)[..., 3]
    ys, xs = np.nonzero(a > 40)
    n = (a > 40).sum()
    soft = ((a > 8) & (a < 200)).sum()
    print("  %-6s %dx%d  bbox x[%d,%d] y[%d,%d]  不透明=%d  柔边(8~200)=%d (%.0f%%)"
          % (nm, im.width, im.height, xs.min(), xs.max(), ys.min(), ys.max(),
             n, soft, 100.0 * soft / max(1, n)))
    # 每行宽度，看是不是"细条"
    rows = np.nonzero((a > 40).any(1))[0]
    wid = [(a[y] > 40).sum() for y in rows[::max(1, len(rows) // 8)]]
    print("        逐行宽度样本:", wid)

print("\n=== B. 剪影到画布边缘的最近距离（越小越危险）===")
for H in (180, 300):
    rig = Rig(RIG, work_h=H)
    entries = []
    for grp in (A.MENU_POSE, A.MENU_FACE, A.MENU_EGG):
        entries += list(grp)
    entries += [("交互·慌张", A.rapid_panic), ("交互·落地", A.drop_land)]
    worst = []
    for label, fn in entries:
        eng = SkelEngine(IdleDrive(H=H, seed=3))
        eng.play(fn(), force=True)
        dur = eng.action.duration
        step = max(1, int(dur / DT) // 12)
        best = None
        for i in range(int(dur / DT) + 1):
            eng.step(DT)
            if i % step:
                continue
            a = np.asarray(rig.render(eng.nested()))[..., 3] > 40
            if not a.any():
                continue
            ys, xs = np.nonzero(a)
            d = {"左": int(xs.min()), "上": int(ys.min()),
                 "右": a.shape[1] - 1 - int(xs.max()),
                 "下": a.shape[0] - 1 - int(ys.max())}
            side = min(d, key=d.get)
            if best is None or d[side] < best[0]:
                best = (d[side], side, d)
        if best:
            worst.append((best[0], label, best[1], best[2]))
    worst.sort()
    print("  H=%d  画布 %dx%d (留白 L/R=%d T=%d B=%d)"
          % (H, rig.canvas_w, rig.canvas_h, rig.pad_l, rig.pad_t, rig.pad_b))
    for m, label, side, d in worst[:8]:
        print("       最近 %3d px [%s]   %-10s   四边 L%d T%d R%d B%d"
              % (m, side, label, d["左"], d["上"], d["右"], d["下"]))
