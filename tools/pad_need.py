# -*- coding: utf-8 -*-
"""量"画布留白到底该给多少"——按**全部动作的实际越界量**反推。

做法：画布 = 角色框 + 留白，所以把剪影 bbox 减去留白就换算回"角色框坐标"。
于是
    左越界 = max(0, −min_x_rel)      右越界 = max(0, max_x_rel − w)
    上越界 = max(0, −min_y_rel)      下越界 = max(0, max_y_rel − h)
全部动作取最大值，就是留白应该 ≥ 的值（单位：像素 + 占 H 的比例）。

输出直接可以抄进 core/rig.py 的 pad 公式。

用法：python tools/pad_need.py [H1 H2 ...]
"""
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                     # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine             # noqa: E402
from core import actions_skel as A                           # noqa: E402

RIG = os.path.join(ROOT, "rig")
DT = 1 / 60.0


def main():
    Hs = [int(a) for a in sys.argv[1:]] or [180, 240, 300, 420]
    GAIN = 4.0      # 先把留白放大 4 倍，否则内容已被裁掉、量出来的是假值
    for H in Hs:
        rig = Rig(RIG, work_h=H, pad_gain=GAIN)
        entries = []
        for grp in (A.MENU_POSE, A.MENU_FACE, A.MENU_EGG):
            entries += list(grp)
        entries += [("交互·拖拽", A.drag_lifted), ("交互·落地", A.drop_land),
                    ("交互·慌张", A.rapid_panic)]
        worst = {"左": (0.0, ""), "右": (0.0, ""), "上": (0.0, ""), "下": (0.0, "")}
        for label, fn in entries:
            eng = SkelEngine(IdleDrive(H=H, seed=3))
            eng.play(fn(), force=True)
            dur = eng.action.duration
            step = max(1, int(dur / DT) // 20)
            for i in range(int(dur / DT) + 1):
                eng.step(DT)
                if i % step:
                    continue
                a = np.asarray(rig.render(eng.nested()))[..., 3] > 40
                if not a.any():
                    continue
                ys, xs = np.nonzero(a)
                ex = {
                    "左": max(0.0, rig.pad_l - float(xs.min())),
                    "右": max(0.0, float(xs.max()) - (rig.pad_l + rig.w - 1)),
                    "上": max(0.0, rig.pad_t - float(ys.min())),
                    "下": max(0.0, float(ys.max()) - (rig.pad_t + rig.h - 1)),
                }
                for k, v in ex.items():
                    if v > worst[k][0]:
                        worst[k] = (v, "%s t=%.2f" % (label, i * DT))
        print("\n== H=%d  角色框 %dx%d  当前留白 L%d T%d B%d =="
              % (H, rig.w, rig.h, rig.pad_l, rig.pad_t, rig.pad_b))
        for k in ("左", "右", "上", "下"):
            v, who = worst[k]
            print("   %s 越界最多 %6.1f px (%.4f·H)   %s" % (k, v, v / H, who))
        # 反推建议值（留 6% 余量）
        need = {k: worst[k][0] * 1.06 for k in worst}
        print("   → 建议留白比例：左 %.3f  右 %.3f  上 %.3f  下 %.3f"
              % (need["左"] / H, need["右"] / H, need["上"] / H, need["下"] / H))


if __name__ == "__main__":
    main()
