# -*- coding: utf-8 -*-
"""把"散架那一块"归因到具体图层。

seam_which 告诉你有一块 371px 脱离身体、在 x[218,271]，但不告诉你它是
哪一层画的。做法：拿同一帧的姿态，**逐层单独渲染**（其余骨骼 alpha=0）
得到每层的变换后掩码，再和"脱离块掩码"求交，看谁的覆盖率最高。

用法：python tools/seam_layer_id.py arms_up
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
from tools.seam_which import comps                           # noqa: E402

RIG_DIR = os.path.join(ROOT, "rig")
DT = 1 / 60.0


def only(rig, keep, pose=None):
    p = {}
    for name, _ in rig._bones:
        if name != keep:
            p[name] = {"alpha": 0.0}
    if pose is not None:
        p[keep] = pose
    return p


def main():
    key = sys.argv[1] if len(sys.argv) > 1 else "arms_up"
    H = int(sys.argv[2]) if len(sys.argv) > 2 else 340
    rig = Rig(RIG_DIR, work_h=H)
    entries = {}
    for grp in (A.MENU_POSE, A.MENU_FACE, A.MENU_EGG):
        for label, fn in grp:
            entries[getattr(fn, "__name__", label)] = (label, fn)
    label, fn = entries[key]
    eng = SkelEngine(IdleDrive(H=H, seed=3))
    eng.play(fn(), force=True)
    dur = eng.action.duration
    NEST = None
    for i in range(int(dur / DT) + 1):
        eng.step(DT)
        n = eng.nested()
        a = np.asarray(rig.render(n))[..., 3]
        cs, holes, total, fg = comps(a)
        if len(cs) > 1:
            NEST = n
            break
    if NEST is None:
        print("%s: 全程没有脱离块" % label)
        return
    a = np.asarray(rig.render(NEST))[..., 3]
    cs, holes, total, fg = comps(a)
    small = np.zeros(a.shape, bool)
    for c in cs[1:]:
        small |= c["mask"]
    print("===== %s  t=%.2f  脱离块 %d 个 / 共 %d px  空洞 %d"
          % (label, i * DT, len(cs) - 1, int(small.sum()), holes))
    for c in cs[1:]:
        x0, y0, x1, y1 = c["bbox"]
        print("   脱离块 area=%d bbox x[%d,%d] y[%d,%d]" % (c["area"], x0, x1, y0, y1))
    print("\n各图层对这一块的贡献：")
    rows = []
    for bone, _ in rig._bones:
        im = rig.render(only(rig, bone, NEST.get(bone)))
        m = np.asarray(im)[..., 3] > 40
        if not m.any():
            continue
        inter = int((m & small).sum())
        cover = inter / float(max(1, small.sum()))
        rows.append((cover, bone, int(m.sum()), inter))
    rows.sort(reverse=True)
    for cover, bone, area, inter in rows[:8]:
        print("   %-12s 覆盖脱离块 %5.1f%%   该层总像素 %6d  交 %5d"
              % (bone, cover * 100, area, inter))


if __name__ == "__main__":
    main()
