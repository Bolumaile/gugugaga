# -*- coding: utf-8 -*-
"""帽球回补后的三道闸门：改动范围、有没有啃出洞、渲染会不会被画布裁到。

对比 rig/_orphan/hat.png.bak_pom_* 里最新那份（改前）与 rig/hat.png（改后）。
改后图比改前高 `need` 行，所以改前内容整体下移 need 行再比。
"""
import glob
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
RIG = os.path.join(ROOT, "rig")


def main():
    baks = sorted(glob.glob(os.path.join(RIG, "_orphan",
                                         "hat.png.bak_pom_*")))
    if not baks:
        print("!! 找不到改前备份，闸门无意义")
        return 1
    old = Image.open(baks[-1]).convert("RGBA")
    new = Image.open(os.path.join(RIG, "hat.png")).convert("RGBA")
    need = new.height - old.height
    print("备份 %s   改前 %dx%d  改后 %dx%d  顶部余量 %d 行"
          % (os.path.basename(baks[-1]), old.width, old.height,
             new.width, new.height, need))

    A = np.asarray(new)[..., 3] > 16                      # 改后（画布坐标）
    B = np.zeros_like(A)
    B[need:need + old.height] = np.asarray(old)[..., 3] > 16   # 改前对到同一坐标

    # ── 闸门 1：改动必须只在帽球那一块 ────────────────────────────────
    # 擦掉旧残球的地方由不透明贴片接管，所以**轮廓只会外扩、不会内缩**；
    # 真正的改动体现在"新增的不透明像素"和"RGB 变了的像素"两处，两者都必须
    # 落在球的邻域里，且不得越过帽冠顶行（越过就意味着动到了帽冠/帽檐）。
    grew = A & ~B
    lost = B & ~A
    yc = 96 + need                            # 帽冠顶行（画布坐标）
    CX, CY, R = 320.0, 79 + need, 119.0       # 球心与半径（画布坐标）

    def far(yi, xi):
        return float(np.hypot(xi - CX, yi - CY).max()) if len(xi) else 0.0

    ys, xs = np.nonzero(grew)
    print("闸门1 新增不透明 %d px，离球心最远 %.0f px（球半径 %.0f），最低 y=%d（帽冠顶 y=%d）"
          % (len(xs), far(ys, xs), R, ys.max() if len(xs) else -1, yc))
    print("闸门1 消失不透明 %d px（必须为 0：轮廓不能内缩）" % int(lost.sum()))

    AN = np.asarray(new).astype(np.float64)
    BN = np.zeros((new.height, new.width, 4), np.float64)
    BN[need:need + old.height] = np.asarray(old).astype(np.float64)
    diff = np.abs(AN[..., :3] - BN[..., :3]).max(2)
    dy, dx = np.nonzero((diff > 6) & (A | B))
    print("闸门1 RGB 变了 %d px，离球心最远 %.0f px，最低 y=%d"
          % (len(dx), far(dy, dx), dy.max() if len(dx) else -1))
    ok1 = (int(lost.sum()) == 0
           and (not len(xs) or (far(ys, xs) <= R + 14 and ys.max() <= yc + 14))
           and (not len(dx) or (far(dy, dx) <= R + 14 and dy.max() <= yc + 14)))
    print("闸门1 %s" % ("通过" if ok1 else "**不通过**"))

    # ── 闸门 2：旧残球要擦净、贴片要实心接管，两处都必须能真的失败 ──────
    # 2a 残留：帽冠顶行以上、改前不透明、却落在圆盘之外的像素 = 没被贴片盖住的旧球。
    #    旧球本来就有一圈 alpha 很低的绒毛飞边，允许少量（圆盘是"抖动的圆"，
    #    飞边露在外面反而更像毛），但必须是低 alpha 的碎屑而不是成块的旧球。
    yy = np.arange(new.height)[:, None]
    d = np.hypot(np.arange(new.width)[None, :] - CX, yy - CY)
    left = B & (yy < yc) & (d > R + 2)
    ly, lx = np.nonzero(left)
    solid = int((BN[ly, lx, 3] > 200).sum()) if len(lx) else 0
    print("闸门2a 圆盘外残留旧球 %d px（其中实心 %d px），包围盒 x[%s,%s] y[%s,%s]"
          % (len(lx), solid, lx.min() if len(lx) else "-", lx.max() if len(lx) else "-",
             ly.min() if len(ly) else "-", ly.max() if len(ly) else "-"))
    # 2b 洞：球芯（离边留 20px）应当是实心绒毛；边缘本来就是软的，不计
    inner = (d <= R - 20) & (yy <= yc - 2)
    core = AN[..., 3][inner]
    print("闸门2b 球芯 %d px 最低 alpha %d（<200 的 %d px）"
          % (inner.sum(), int(core.min()), int((core < 200).sum())))
    ok2 = solid <= 40 and core.min() > 200
    # 2c 阳性对照：把"不擦旧球"的版本再算一遍，和真写回的文件 diff。
    #    diff 出来的就是擦除真正发生的区域 —— 空 diff 说明擦除是句空话。
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import rig_fix_pom as T
    ref = Image.open(T.REF).convert("RGBA")
    hy2, R2, cx2, cy2, sc2 = T.measure(old, ref)
    p2, box2 = T.make_patch(ref, R2, sc2)
    ctrl, _ = T.compose(old, p2, cx2, cy2, box2, hy2, erase=False)
    D = np.abs(np.asarray(ctrl).astype(np.float64)
               - AN).max(2) > 6
    cyv, cxv = np.nonzero(D)
    print("闸门2c 擦除实际影响 %d px，包围盒 x[%d,%d] y[%d,%d]，离球心最远 %.0f px"
          % (len(cxv), cxv.min(), cxv.max(), cyv.min(), cyv.max(),
             far(cyv, cxv)))
    okc = (len(cxv) > 3000 and far(cyv, cxv) <= R + 14
           and cyv.max() <= yc + 14
           and abs(R2 - R) < 1 and abs(cy2 + need - CY) < 1)
    print("闸门2c %s（同时回归配准：半径 %.0f 球心 y %.0f）"
          % ("通过" if okc else "**不通过**", R2, cy2 + need))
    ok2 = ok2 and okc
    print("闸门2 %s" % ("通过" if ok2 else "**不通过**"))

    # ── 闸门 3：渲染后球顶离画布上沿还剩多少 ─────────────────────────
    import core.rig as RM
    bad = 0
    for H in (180, 360, 540):
        r = RM.Rig(RIG, work_h=H)
        im = r.render({})
        a = np.asarray(im.convert("RGBA"))[..., 3]
        ys3, _ = np.nonzero(a > 8)
        print("闸门3 H=%d  lpad=%d  画布 %dx%d  最高不透明行 y=%d（0 表示顶到边）"
              % (H, r._lpad.get("hat", -1), im.width, im.height, ys3.min()))
        bad += int(ys3.min() == 0)
    print("闸门3 %s" % ("通过" if bad == 0 else "**不通过：球顶被画布切到**"))
    return 0 if (ok1 and ok2 and bad == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
