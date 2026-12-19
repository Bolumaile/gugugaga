# -*- coding: utf-8 -*-
"""诊断：图层/渲染结果里有没有"硬直边"（= 被矩形裁过的痕迹）。

背景：之前所有"有没有被裁"的验证都是拿 rig.render() 的输出跟 mask 包络比，
两者用的是同一份图层 —— 如果**图层自己就被裁过**，那验证永远显示"越界 0"。
所以必须直接量图层的形状：沿 x 方向的极值位置如果有很长一段行都落在同一个 x 上，
那就是一条竖直切边（真实的手绘轮廓不可能这样）。

用法：
    python tools/_probe_layers.py            # 只查 rig/ 图层
    python tools/_probe_layers.py --render   # 再加待机/挥手的渲染结果
"""
import os
import sys
import argparse

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def edge_stats(mask, min_run=12):
    """返回 (bbox, 左直边 x/占比, 右直边 x/占比, 上直边 y/占比, 下直边 y/占比)。

    直边 = "该行最左非零像素位置" 在同一个 x 上重复出现的最大次数 / 有效行数。
    """
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return None
    y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
    h = y1 - y0 + 1
    w = x1 - x0 + 1
    lefts, rights, tops, bots = {}, {}, {}, {}
    for y in range(y0, y1 + 1):
        row = np.nonzero(mask[y])[0]
        if len(row):
            lefts[int(row[0])] = lefts.get(int(row[0]), 0) + 1
            rights[int(row[-1])] = rights.get(int(row[-1]), 0) + 1
    for x in range(x0, x1 + 1):
        col = np.nonzero(mask[:, x])[0]
        if len(col):
            tops[int(col[0])] = tops.get(int(col[0]), 0) + 1
            bots[int(col[-1])] = bots.get(int(col[-1]), 0) + 1

    def best(d, denom):
        if not d:
            return (-1, 0.0)
        k, v = max(d.items(), key=lambda kv: kv[1])
        return (k, 100.0 * v / denom)

    lx, lp = best(lefts, h)
    rx, rp = best(rights, h)
    ty, tp = best(tops, w)
    by, bp = best(bots, w)
    return (x0, x1, y0, y1, w, h), (lx, lp), (rx, rp), (ty, tp), (by, bp)


def report(name, mask, min_run=12):
    st = edge_stats(mask)
    if st is None:
        print("%-18s (空)" % name)
        return
    (x0, x1, y0, y1, w, h), L, R, T, B = st
    flags = []
    if L[1] >= 60:
        flags.append("左切边 x=%d(%.0f%%)" % L)
    if R[1] >= 60:
        flags.append("右切边 x=%d(%.0f%%)" % R)
    if T[1] >= 60:
        flags.append("上切边 y=%d(%.0f%%)" % T)
    if B[1] >= 60:
        flags.append("下切边 y=%d(%.0f%%)" % B)
    tag = "  <<< " + " / ".join(flags) if flags else ""
    print("%-18s bbox x[%4d,%4d] y[%4d,%4d]  %4dx%-4d  L%.0f%% R%.0f%% T%.0f%% B%.0f%%%s"
          % (name, x0, x1, y0, y1, w, h, L[1], R[1], T[1], B[1], tag))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--render", action="store_true", help="同时检查渲染结果")
    args = ap.parse_args()

    rig_dir = os.path.join(ROOT, "rig")
    print("=== rig/ 顶层图层（阈值 alpha>24）===")
    for fn in sorted(os.listdir(rig_dir)):
        if not fn.endswith(".png") or fn.startswith("_"):
            continue
        im = Image.open(os.path.join(rig_dir, fn)).convert("RGBA")
        a = np.asarray(im)[..., 3] > 24
        report(fn, a)

    print()
    print("=== 更敏感：alpha>200（不透明实心部分）===")
    for fn in sorted(os.listdir(rig_dir)):
        if not fn.endswith(".png") or fn.startswith("_"):
            continue
        im = Image.open(os.path.join(rig_dir, fn)).convert("RGBA")
        a = np.asarray(im)[..., 3] > 200
        report(fn, a)

    if args.render:
        print()
        print("=== 渲染结果 ===")
        from core.rig import Rig
        from core.anim_skel import IdleDrive, SkelEngine
        from core import actions_skel as A

        rig = Rig(rig_dir, work_h=180, lazy_seqs=True)
        for nm, mk, steps in (("idle", None, 90),
                              ("wave_video", A.wave_video, 60),
                              ("jump_video", A.jump_video, 60)):
            eng = SkelEngine(IdleDrive(H=180, seed=3))
            if mk:
                eng.play(mk(), force=True)
            for _ in range(steps):
                eng.step(1 / 60)
            im = rig.render(eng.nested())
            a = np.asarray(im)[..., 3] > 24
            report(nm, a)
            bg = Image.new("RGBA", im.size, (45, 45, 45, 255))
            bg.alpha_composite(im)
            bg.convert("RGB").resize((im.width * 3, im.height * 3),
                                     Image.NEAREST).save(
                os.path.join(rig_dir, "_check", "_probe_layers_%s.png" % nm))


if __name__ == "__main__":
    main()
