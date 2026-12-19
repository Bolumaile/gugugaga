# -*- coding: utf-8 -*-
"""把手臂层的"臂根"向躯干内延伸 —— 治"臂一转就整块脱离身体"。

## 问题

`tools/seam_layer_id.py` 实测：举手动作里那块 **273~289 px 的脱离件**，
66~80% 由 **arm_r** 画出来；而 arm_r 整层渲染出来总共才 473 px
（源图只有 94×145，是左臂的 60%）。也就是说 **arm_r 基本上整块飘走了**。

原因很直接：臂层的"根"就切在肩关节附近，和躯干的重叠只有几十像素。
一旦绕肩转 40°~70°，这点重叠立刻不够，臂和身体之间断开。

## 做法（程序化，且**静息逐像素不变**）

把臂层沿自身 mask 外扩 N 像素、**只取落在"躯干内部"的部分**，
用 **body 的像素**填进去（RGB + alpha 直接搬 body 的）：

    solid = erode(body_alpha >= 250, EROD)          # 只取躯干"内部"
    ext   = dilate(arm_alpha > 40, N) & solid & (arm_alpha == 0)
            & (dist_to_pivot <= RAD)                # 只补在肩铰链附近
    new_arm[ext] = body[ext]

为什么静息一定不变：ext 只在 body 完全不透明的地方，盖上去的颜色/透明度
**完全相同** ⇒ 合成结果逐像素一致（脚本会验证：静息"肉眼可见差"必须是 0）。
转到别的角度时，这段延伸出来的"臂根"跟着臂走，肩部始终有肉连着。

## 三个约束各自解决什么（★ 都是实测踩出来的，别随手去掉）

· `arm_alpha == 0`：只碰臂层**全透明**的地方。用 `alpha <= 40` 会把臂自己的
  半透明晕圈也覆盖掉（晕圈 alpha 20 → 255），静息就变了。
· `erode(..., EROD)`：`alpha>=250` 的边界被 LANCZOS 一糊，输出侧会多出
  alpha>0 的像素；不腐蚀的话旋转后这些像素会**甩到身体轮廓外面**成孤立灰点。
· `dist_to_pivot <= RAD`：**最关键的一条**。不加限制时延伸会铺满半个躯干，
  `转一圈`（刻意压 root.sx=0.22 的 2D 转圈）会把整片延伸压进身体里，
  实测 holes 从 1 暴涨到 **113**。RAD=80 时 holes 只有 6。

四种取法的实测（`tools/extend_arm_variants.py`，基线得分 7011）：

    变体                        举手  伸懒腰 敬礼 抱自己 转一圈       静息可见差
    基线                        p2    p1    p1   p1    p2/h1        —
    V1 grow45 & 实心            p1    p1    p1   p1    p2/h113      10
    V2 + 腐蚀10                 p1    p1    p1   p1    p2/h113       0
    V3 + 距pivot<=80  ← 采用     p1    p1    p1   p1    p1/h6         0
    V4 + 距pivot<=55            p2    p1    p1   p1    p2/h0         0   ← 太小，没效果

V3 把 `举手` 和 `转一圈` 的 parts **2 → 1**（脱离件接回身体），
静息肉眼可见差 0，代价是 转一圈 holes 1→6（6 个像素的背景口袋，看不出来）。

用法：
  python tools/rig_extend_arm_root.py --dry    # 只出报告与特写图
  python tools/rig_extend_arm_root.py          # 写回（原图层备份到 rig/_orphan/）
  python tools/rig_extend_arm_root.py -n 60 -e 6 -r 80,130   # 调 N/EROD/RAD
  ★ 重复运行会**在已延伸的图层上再延伸**，要先用
    `rig/_orphan/arm_*_pre_extend_*.png` 还原再跑。
"""
import os
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig, BONES                                # noqa: E402

RIG = os.path.join(ROOT, "rig")
CHECK = os.path.join(RIG, "_check")
ORPHAN = os.path.join(RIG, "_orphan")
A_ON, SOLID = 40, 250
N, EROD = 45, 10      # 延伸距离 / 躯干腐蚀
# ★ RAD 必须**按侧分别给**：arm_l 的 pivot 在臂层顶部，RAD=80 就够，
#   再放宽会把 `转一圈`（刻意压 root.sx=0.22）的延伸片压进身体、holes 从 1 涨到 113；
#   而 arm_r 的 pivot 比它自己的 bbox 高 63px，RAD=80 只够到 644px（+7%，几乎没用）。
#   实测 l=80 / r=130：全量 43 动作 **parts>1 的动作 13(基线) → 6(都用80) → 0**，
#   且 站立/蹲下/鞠躬 的 holes 比 r=80 更小。r=160 结果与 130 相同但白多算 2300px。
RAD = {"l": 80, "r": 130}
SIDES = ("l", "r")
# pivot 直接从 core.rig.BONES 取，别再抄一份（抄了就会和骨骼定义漂移）
PIVOT_FRAC = {n.split("_")[1]: pv for n, p, pv in BONES if n in ("arm_l", "arm_r")}
# ★ 画布尺寸**不要写死**：内容框 2026-09-24 由 588x1102 变成 622x1108（修素材裁切），
#   写死会让 pivot 偏左 43px、延伸区整体错位。直接用图层实际尺寸。
SRC_W, SRC_H = None, None


def _font(size=16):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def grow(m, r):
    im = Image.fromarray((m * 255).astype(np.uint8), "L")
    for _ in range(r):
        im = im.filter(ImageFilter.MaxFilter(3))
    return np.asarray(im) > 40


def erode(m, r):
    im = Image.fromarray((m * 255).astype(np.uint8), "L")
    for _ in range(r):
        im = im.filter(ImageFilter.MinFilter(3))
    return np.asarray(im) > 40


def build_ext(alpha, solid, side, rad):
    """算出该侧的延伸掩码。"""
    # pivot 按**传入图层的实际尺寸**折算（内容框变宽后写死 588 会整体偏左）
    px, py = PIVOT_FRAC[side][0] * alpha.shape[1], PIVOT_FRAC[side][1] * alpha.shape[0]
    yy, xx = np.mgrid[0:alpha.shape[0], 0:alpha.shape[1]]
    r = np.hypot(xx - px, yy - py)
    return grow(alpha > A_ON, N) & solid & (alpha == 0) & (r <= rad)


def main():
    dry = "--dry" in sys.argv

    def _arg(flag, dflt):
        return int(sys.argv[sys.argv.index(flag) + 1]) if flag in sys.argv else dflt

    n, er = _arg("-n", N), _arg("-e", EROD)
    rad = dict(RAD)
    if "-r" in sys.argv:
        v = sys.argv[sys.argv.index("-r") + 1]
        if "," in v:
            for k, x in zip(SIDES, v.split(",")):
                rad[k] = int(x)
        else:
            rad = {k: int(v) for k in SIDES}

    body = Image.open(os.path.join(RIG, "body.png")).convert("RGBA")
    B = np.array(body)
    solid = erode(B[..., 3] >= SOLID, er)

    plans, newext = {}, {}
    for side in SIDES:
        p = os.path.join(RIG, "arm_%s.png" % side)
        arm = Image.open(p).convert("RGBA")
        A = np.array(arm)
        am = A[..., 3] > A_ON
        ext = build_ext(A[..., 3], solid, side, rad[side])
        plans[side] = (arm, A, ext)
        ys, xs = np.nonzero(ext)
        print("arm_%s(RAD=%d): 原 %6d px → 延伸 %6d px（+%.0f%%）  延伸框 x[%d,%d] y[%d,%d]"
              % (side, rad[side], int(am.sum()), int(ext.sum()),
                 100.0 * ext.sum() / max(1, am.sum()),
                 xs.min(), xs.max(), ys.min(), ys.max()))

    for side, (arm, A, ext) in plans.items():
        out = A.copy()
        out[ext] = B[ext]                 # ★ 直接搬 body 的像素
        newext[side] = Image.fromarray(out, "RGBA")

    # ---- 校验 ----
    # ★★ 判定"静息没变"**绝对不能只看 max(RGBA 通道差)**：alpha≈0 的像素 RGB
    #    从 0 变 255 也能报 255，但它对合成的贡献只有 1/255，肉眼为零。
    #    正确指标 = 通道差>24 **且** 新 alpha>64；再把"旧 alpha<8"的单列成 blob
    #    （旧画面那里什么都没有、新画面凭空多出一块 = 危险）。
    #    门槛：**恰好静息姿态必须 0 可见差**；小幅动作只报告不强求
    #    （torso.sy=1.03 时延伸片会在躯干上滑 ~2px，实测 88px 可见差，可接受）。
    import tempfile
    import shutil
    tmp = tempfile.mkdtemp(prefix="gugugaga_ext_")
    for fn in os.listdir(RIG):
        if fn.endswith(".png") or fn == "_stack.json":
            shutil.copy2(os.path.join(RIG, fn), os.path.join(tmp, fn))
    for side in SIDES:
        newext[side].save(os.path.join(tmp, "arm_%s.png" % side))
    H = 360
    r0, r1 = Rig(RIG, work_h=H), Rig(tmp, work_h=H)
    rest_vis, blob = 0, 0
    lines = []
    for lab, pose in (("静息", {}), ("躯干sy1.03", {"torso": {"sy": 1.03}}),
                      ("头转12", {"head": {"rot": 12}}),
                      ("双臂30", {"arm_l": {"rot": 30},
                                  "arm_r": {"rot": -30}})):
        a = np.asarray(r0.render(pose), np.int16)
        b = np.asarray(r1.render(pose), np.int16)
        d = np.abs(a - b).max(2)
        vis = int(((d > 24) & (b[..., 3] > 64)).sum())
        bl = int(((d > 24) & (b[..., 3] > 64) & (a[..., 3] < 8)).sum())
        lines.append("%s 可见%3d 凭空多出%2d" % (lab, vis, bl))
        if lab == "静息":
            rest_vis = vis
        blob += bl
    print("\n" + "   ".join(lines))
    print("静息可见差 %d   凭空多出的块 %d  %s"
          % (rest_vis, blob,
             "✔ 静息长相未变" if (rest_vis == 0 and blob == 0)
             else "✘ 静息被改了，别写盘"))

    # ---- 对照图：抬起 60° 的肩部特写 ----
    P = {"arm_l": {"rot": 60}, "arm_r": {"rot": -60}}
    im0, im1 = r0.render(P), r1.render(P)
    W, Hh = im0.size
    box = (int(W * 0.05), int(Hh * 0.34), int(W * 0.50), int(Hh * 0.72))
    b2 = (int(W * 0.50), int(Hh * 0.34), int(W * 0.95), int(Hh * 0.72))
    z = 2.2
    tw, th = int((box[2] - box[0]) * z), int((box[3] - box[1]) * z)
    sh = Image.new("RGB", (tw * 4 + 20, th + 34), (250, 250, 250))
    d = ImageDraw.Draw(sh)
    f = _font(15)
    for i, (l, im, bx) in enumerate((("旧·左肩", im0, box), ("新·左肩", im1, box),
                                     ("旧·右肩", im0, b2), ("新·右肩", im1, b2))):
        bg = Image.new("RGB", im.size, (255, 0, 255))
        bg.paste(im, (0, 0), im)
        sh.paste(bg.crop(bx).resize((tw, th), Image.NEAREST), (4 + i * (tw + 4), 30))
        d.text((6 + i * (tw + 4), 8), l, font=f, fill=(20, 20, 20))
    out = os.path.join(CHECK, "_arm_root_extend.png")
    sh.save(out)
    print("肩部对照 -> %s  %s" % (out, sh.size))
    shutil.rmtree(tmp, ignore_errors=True)

    if dry or rest_vis != 0 or blob != 0:
        print("\n--dry 或校验未过：没有写盘。")
        return
    os.makedirs(ORPHAN, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    for side in SIDES:
        plans[side][0].save(os.path.join(
            ORPHAN, "arm_%s_pre_extend_%s.png" % (side, ts)))
        newext[side].save(os.path.join(RIG, "arm_%s.png" % side))
    print("已备份原臂层到 rig/_orphan/arm_*_pre_extend_%s.png" % ts)
    print("已写回 rig/arm_l.png rig/arm_r.png")


if __name__ == "__main__":
    main()
