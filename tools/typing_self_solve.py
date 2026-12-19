# -*- coding: utf-8 -*-
"""解 auto_typing_self 两条前肢的落点：给定目标指尖，反解 rot/tx/ty。

为什么不能靠对称猜：rig 的 arm_l / arm_r 图层本来就不镜像
（静止指尖 arm_l=(212,430)、arm_r=(402,427)，图层高 115 vs 63px），
同一组数值左右出来是两个姿势。
为什么不能拿矩阵直接推：arm 的 BEND_DEFAULT=1.0，任何非零 rot 都走 _warp_bend
的弧面弯曲，世界矩阵乘出来的点和真实渲染像素差得远。
所以这里**用真实渲染量指尖**，数值雅可比 + 阻尼牛顿迭代。

tx/ty 是动作库里的裸像素（ACTION_REF_H=360 那档），渲染时乘 H/360；
rot 不缩放。输出的就是可以直接抄进 actions_skel 的数。

用法：SOLVE_H=440 python tools/typing_self_solve.py
"""
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig, LAYER_BONE                        # noqa: E402
from core.anim_skel import ACTION_REF_H                     # noqa: E402

H = int(os.environ.get("SOLVE_H", "440"))
S = H / ACTION_REF_H             # 位移缩放，和 SkelEngine 保持一致
ALPHA_ON = 24

RIG = Rig(os.path.join(ROOT, "rig"), work_h=H)
BONES = {n for n, _ in RIG._bones}


def tip(layer, rot, tx, ty, sy=1.0):
    """该前肢在给定通道下真实渲染出来的 (指尖, 肩端) 画布坐标。

    肩端 = 最上 12% 像素的重心，也要看：tx 是整层平移，指尖够到了但根
    跟着离家 —— 肩脱没脱开只有这个数能说明，光看指尖会骗人。
    sy 是第四个自由度：图层是侧视画的，前肢真正"伸向斜前方"时是被透视
    压短的，所以拿 sy 把它沿自身长轴拉长去够中线，比拿 tx 整层平移干净
    （实测 rot34/sy1.2 肩端只走 5~6px，同样落点用 tx 要走 17~26px）。
    """
    bone = LAYER_BONE[layer]
    p = {n: {"alpha": 1.0 if n == bone else 0.0} for n in BONES}
    p[bone].update({"rot": rot, "tx": tx * S, "ty": ty * S, "sy": sy})
    a = np.asarray(RIG.render(p).convert("RGBA"))[:, :, 3]
    ys, xs = np.nonzero(a > ALPHA_ON)
    if not len(xs):
        return None
    lo = ys >= np.percentile(ys, 88)
    hi = ys <= np.percentile(ys, 12)
    return (np.array([xs[lo].mean(), ys[lo].mean()]),
            np.array([xs[hi].mean(), ys[hi].mean()]))


def solve(layer, target, lim, iters=18):
    """阻尼牛顿。四个通道两个方程 → lstsq 的最小范数解会来回抖
    （实测 rot 39→35→36 震荡），所以记 best，一变差就退回并把步长减半。

    lim = (rot, tx, ty, sy-1) 的半带宽；x[3] 是 sy 的**增量**，起点 1.0。
    """
    x = np.array([0.0, 0.0, 0.0, 0.0])
    tgt = np.array(target, dtype=float)
    r0 = tip(layer, 0.0, 0.0, 0.0)
    print("\n%s  静止 指尖 (%.0f,%.0f)  肩端 (%.0f,%.0f)   目标指尖 (%.0f,%.0f)"
          % (layer, *r0[0], *r0[1], tgt[0], tgt[1]))
    best, damp = (9e9, x.copy()), 1.0
    for it in range(iters):
        tp, root = tip(layer, x[0], x[1], x[2], 1.0 + x[3])
        e = float(np.hypot(*(tgt - tp)))
        if e >= best[0]:
            x, damp = best[1].copy(), damp * 0.5
            print("  #%d 变差 %.1f>%.1f，退回 best，步长压到 %.2f"
                  % (it, e, best[0], damp))
            if damp < 0.1:
                break
            continue
        best = (e, x.copy())
        damp = 1.0
        if e < 1.2:
            break
        J = np.zeros((2, 4))
        for j in range(4):
            d = max(lim[j] * 0.12, 0.02 if j == 3 else 0.6)
            xp = x.copy()
            xp[j] += d
            J[:, j] = (tip(layer, xp[0], xp[1], xp[2], 1.0 + xp[3])[0] - tp) / d
        dx, *_ = np.linalg.lstsq(J, tgt - tp, rcond=None)
        k = min(1.0, 14.0 / max(1e-9, float(np.hypot(*(J @ dx)))))
        for j in range(4):
            x[j] = float(np.clip(x[j] + dx[j] * k * damp, -lim[j], lim[j]))
        tp2, root2 = tip(layer, x[0], x[1], x[2], 1.0 + x[3])
        print("  #%d 误差 %5.1fpx → rot=%+.1f tx=%+.1f ty=%+.1f sy=%.2f"
              "  指尖 (%.0f,%.0f)  肩端离家 %.0fpx"
              % (it, e, x[0], x[1], x[2], 1.0 + x[3], *tp2,
                 np.hypot(*(root2 - r0[1]))))
    e, x = best
    tp, root = tip(layer, x[0], x[1], x[2], 1.0 + x[3])
    print("  == 解 rot=%+.1f tx=%+.1f ty=%+.1f sy=%.2f  指尖 (%.0f,%.0f)"
          " 残差 %.1fpx  肩端离家 %.1fpx"
          % (x[0], x[1], x[2], 1.0 + x[3], *tp, e,
             np.hypot(*(root - r0[1]))))
    return x, tp


if __name__ == "__main__":
    CX = RIG.canvas_w / 2.0
    # 落点：两手关于画布中心对称、同一高度。
    # 为什么必须"提到最前 + 拉长"两个一起用：围巾图层排在 arm 之后
    # （_stack.json order_back_to_front），两条带小熊的穗子实测占
    # x 231..295 / 338..391、y 到 478，正好盖住指尖；而 arm_r 图层只有
    # 63px 高（arm_l 115px），单靠 tx 平移去够中线，肩端要走 17~26px，
    # 直接脱肩（#16 的老问题）。
    HALF, Y = 42.0, 452.0
    LIM = (44.0, 16.0, 20.0, 0.55)   # rot / tx / ty / (sy-1) 半带宽
    print("canvas %dx%d  centre x=%.1f  位移缩放 H/%g=%.3f"
          % (RIG.canvas_w, RIG.canvas_h, CX, ACTION_REF_H, S))
    solve("arm_l", (CX - HALF, Y), LIM)
    solve("arm_r", (CX + HALF, Y), LIM)
