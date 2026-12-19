# -*- coding: utf-8 -*-
"""全动作体检：跑完动作库 → 查异常 / 数值 / 画布溢出 / 性能。

为什么需要它：
  引擎级后处理（跟随滞后 FollowThrough、脚踩地 plant_feet、表情 face_fix）
  是对**所有**动作生效的，改动一处就可能把某个边角动作推出画布或者
  写出 NaN。逐个动作肉眼看不可能，所以全量跑一遍自动化检查。

检查项：
  1. 每个动作全程 step 不抛异常
  2. 姿态里没有 nan / inf
  3. 渲染结果的 alpha 外接框没有贴到画布边缘（贴边 = 内容被裁掉了）
  4. 端到端耗时 ms/帧

用法：python tools/anim_bench.py [--full]
"""
import os
import sys
import time

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                       # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine               # noqa: E402
from core import actions_skel as A                             # noqa: E402

DT = 1 / 60.0
H = int(os.environ.get("BENCH_H", "360"))


def collect():
    """把动作库里所有能调到的动作函数收全（菜单 + 下划线私有 + 参数化）"""
    out = []
    seen = set()

    def add(label, fn, *args, **kw):
        try:
            act = fn(*args, **kw)
        except Exception as e:            # 参数不对的就不收
            return None
        key = getattr(act, "name", label)
        if key in seen:
            return act
        seen.add(key)
        out.append((label, act))
        return act

    for grp in (A.MENU_POSE, A.MENU_FACE, A.MENU_EGG):
        for lab, fn in grp:
            add(lab, fn)
    for lab, fn in [("拖拽·拎起", A.drag_lifted), ("拖拽·探边", A.drag_edge_peek),
                    ("交互·落地", A.drop_land), ("交互·慌张", A.rapid_panic),
                    ("交互·生气", A.rapid_angry), ("交互·头晕", A.rapid_dizzy),
                    ("交互·摸头", A.click_head_pat), ("交互·戳脸", A.click_cheek_puff),
                    ("交互·转圈", A.click_body_spin)]:
        add(lab, fn)
    for d in (1, -1):
        add("侧倾%d" % d, A.lean, d)
        add("转身%d" % d, A.turn_body, d)
        add("歪头%d" % d, A.head_tilt, d)
        add("转头%d" % d, A.head_turn, d)
    for s in ("l", "r", "both"):
        add("摆臂 " + s, A.arm_swing, s)
    add("挥手循环", A.wave_loop)
    return out


def main():
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    print("画布 %dx%d  留白 l%d t%d r%d b%d"
          % (rig.canvas_w, rig.canvas_h, rig.pad_l, rig.pad_t, rig.pad_r, rig.pad_b))

    acts = collect()
    print("动作数 %d" % len(acts))

    bad_num, bad_err, edge = [], [], []
    t_all = 0.0
    n_all = 0

    for lab, act in acts:
        eng = SkelEngine(IdleDrive(H=H, seed=3))
        eng.play(act, force=True)
        n = int(act.duration / DT) + 6
        try:
            for i in range(n):
                eng.step(DT)
                for k, v in eng.pose.items():
                    # FrameSeq 动作（整帧序列）会把 __frame.seq 塞成**字符串**，
                    # 直接丢给 isfinite 会 TypeError。只查数值通道。
                    if not isinstance(v, (int, float)):
                        continue
                    if not np.isfinite(v):
                        bad_num.append((lab, i, k, v))
                if i % 3 == 0:
                    t0 = time.perf_counter()
                    im = rig.render(eng.nested())
                    t_all += time.perf_counter() - t0
                    n_all += 1
                    a = np.asarray(im)[..., 3]
                    ys, xs = np.nonzero(a > 8)
                    if len(xs) and (xs.min() <= 1 or ys.min() <= 1
                                    or xs.max() >= rig.canvas_w - 2
                                    or ys.max() >= rig.canvas_h - 2):
                        edge.append((lab, i, int(xs.min()), int(ys.min()),
                                     int(xs.max()), int(ys.max()), im.size))
        except Exception as e:
            bad_err.append((lab, repr(e)))

    print("\n异常: %d" % len(bad_err))
    for r in bad_err[:10]:
        print("   ", r)
    print("非有限值: %d" % len(bad_num))
    for r in bad_num[:10]:
        print("   ", r)
    print("画布贴边: %d 处（去重后动作 %d 个）"
          % (len(edge), len({e[0] for e in edge})))
    seen = set()
    for lab, i, x0, y0, x1, y1, sz in edge:
        if lab in seen:
            continue
        seen.add(lab)
        print("    %-14s 帧%-4d bbox x[%d,%d] y[%d,%d]  画布 %dx%d"
              % (lab, i, x0, x1, y0, y1, sz[0], sz[1]))
    if n_all:
        print("\n渲染 %.2f ms/帧（%d 帧，%.1f fps）"
              % (t_all / n_all * 1000, n_all, n_all / t_all))
    ok = not bad_err and not bad_num
    print("\n结论:", "通过" if ok else "**有失败项**")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
