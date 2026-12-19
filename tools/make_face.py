# -*- coding: utf-8 -*-
"""从 AI 表情帧里裁出**逐眼**的表情补丁，对齐回 rig 画布坐标。

这是"混合路线"的第二步：骨骼负责连续微动（呼吸/视线/重心/拖拽），
AI 帧负责骨骼给不了的东西 —— **真实的眼睑、睫毛、眼形**。

为什么用用户已有的 frames/ 而不是重新生成：
  frames/out_final 与 frames/out_blink2 里已经有 5 张**已经抠干净**的表情帧
  （笑眼 / 惊讶睁大 / 平静闭眼 / 半眯抿嘴 / 半眯困倦），零额度。
  它们彼此只差 1%（同一批生成，几何自洽），可以当一套用。

为什么不能整身贴（关键，别再试）：
  帧与 front.png **不是同一套全身比例** —— 内容框宽高比差 11~12%
  （帧更圆、脚更大），整身对齐会把身体拼歪。
  但**脸部**很近：帧眼距 0.335 vs 源 0.3205，只宽 4.5%。
  所以只用双眼中心解相似变换，只裁**眼周一圈**。

对齐可信度怎么来的（不是猜的）：
  用双眼解出变换后，去投影**嘴**的位置：
      帧嘴 (0.500,0.415) --变换--> (0.461,0.426)
  front.png 实测嘴框中心 (0.466,0.425)  ->  吻合。
  两个独立地标互相印证，说明解出的相对几何是对的。
  校核脚本：tools/expr_align_check.py（会把椭圆画回帧上，肉眼确认）。

输出：rig/ex_<表情>_l.png / rig/ex_<表情>_r.png，并自动注册进 _stack.json。
图层顺序：head -> 所有表情补丁 -> eye_shut -> eye/iris。
补丁在眼睛层**下面**：平时被睁眼层盖住，只在"这个表情被激活"时把眼睛层淡出才显形。
"""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.rig_params import EYE_ELL, EXPR_GROW, FRAME_EYE  # noqa: E402

# ---------------------------------------------------------------- 素材清单
# 表情名 -> (帧路径, 中文说明)
# 只收"虹膜不需要单独跟随光标"的表情（闭眼/半眯/笑眼）。
# **惊讶睁大没收**：那个表情的瞳孔要能追光标，交给骨骼的 eye/iris 层更合适。
#
# ⚠ frames/out_final 里只有 **2 张能用**，别以为有 4 张（踩过两次）：
#   ① 三个 out_* 文件夹是同一批生成的**重复存放**，字节数只差十几字节：
#        out_final/f_001 == out_blink2/f_002 == out_blink/f_001  （睁大眼）
#        out_final/f_002 == out_blink2/f_000 == out_blink/f_000  （平静闭眼）
#        out_final/f_003 == out_blink2/f_001                     （半眯抿嘴）
#      起初把 drowsy 指到 out_blink2/f_001、smirk 指到 out_final/f_003，
#      于是两个"表情"生成出**完全相同**的补丁（MD5 一致）。
#   ② **f_002 的脸和另外三帧不在同一位置**：
#      alpha 掩码互相关显示身体轮廓对齐（位移 ≤7px），但那只是身体一致 ——
#      按固定 FRAME_EYE 去裁 f_002，裁到的是一片皮肤（眼睛根本不在框里），
#      生成出来的补丁右眼还有一团过曝白光。所以 f_002 也**不能用**，
#      "平静闭眼"这个表情直接砍掉，困倦状态改由 ex_smirk + 压扁 eye.sy 表达。
#   ③ 判定方法（可复用）：把各帧按内容框归一化后裁同一块眼周区域并排放大看，
#      一眼就能看出哪帧的脸对不上；`tools/frames_vs_front.py` 是同类工具。
EXPRS = {
    "smile": ("frames/out_final/f_000.png", "笑眼（开心）"),
    "smirk": ("frames/out_final/f_003.png", "半眯抿嘴（得意 / 无奈 / 困）"),
}


def solve_frame_to_src():
    """解 p_src_norm = s * R * p_frame_norm + t（帧 -> 源，内容框归一化坐标）。"""
    a = np.array([EYE_ELL["eye_l"][:2], EYE_ELL["eye_r"][:2]])
    b = np.array([FRAME_EYE["eye_l"], FRAME_EYE["eye_r"]])
    da, db = a[1] - a[0], b[1] - b[0]
    s = float(np.linalg.norm(da) / np.linalg.norm(db))
    ang = float(np.arctan2(da[1], da[0]) - np.arctan2(db[1], db[0]))
    c, sn = np.cos(ang), np.sin(ang)
    R = np.array([[c, -sn], [sn, c]])
    t = a[0] - s * (R @ b[0])
    return s, R, t


def soft_ring(prx, pry, erx, ery, inner=0.98, outer=1.30):
    """椭圆软掩码：眼睛椭圆内实心，到 outer 倍处淡出为 0（smoothstep）"""
    yy, xx = np.mgrid[-pry:pry, -prx:prx].astype(np.float32)
    re = np.sqrt((xx / erx) ** 2 + (yy / ery) ** 2)
    t = np.clip((re - inner) / max(1e-6, (outer - inner)), 0, 1)
    a = 1.0 - t
    return np.clip(a * a * (3 - 2 * a), 0, 1).astype(np.float32), re


def soften(m, r=1.0):
    im = Image.fromarray((np.clip(m, 0, 1) * 255).astype(np.uint8), "L")
    return np.asarray(im.filter(ImageFilter.GaussianBlur(r))).astype(np.float32) / 255.0


def hair_exclude(src_reg, re):
    """原图里"深色中性 = 头发"的掩码，用来把**椭圆外**的头发从补丁里剔掉。

    为什么必须在椭圆外才剔：椭圆**内**在 front.png 里是睫毛/虹膜/眼白，
    那里本来就不是头发；虹膜 RGB(70,77,93) 亮度低，只按颜色判会被误当成头发，
    于是补丁不敢画眼睛 -> 露出头层补绘的糊块。
    """
    R, G, B = src_reg[..., 0], src_reg[..., 1], src_reg[..., 2]
    L = 0.299 * R + 0.587 * G + 0.114 * B
    hair = ((L < 56) & (np.abs(R - G) < 16)).astype(np.float32)
    hair = soften(hair, 1.0)
    wgt = np.clip((re - 1.00) / 0.08, 0, 1)     # 椭圆外才开始排除
    return hair * wgt


def main():
    with open(os.path.join(ROOT, "rig", "_stack.json"), encoding="utf-8") as f:
        meta = json.load(f)
    X0, Y0, X1, Y1 = meta["src_bbox"]
    CW, CH = meta["canvas"]
    S, R, T = solve_frame_to_src()
    print("帧->源：s=%.4f  旋转 %.2f°  t=(%+.4f,%+.4f)"
          % (S, np.degrees(np.arctan2(R[1, 0], R[0, 0])), T[0], T[1]))

    Rinv = R.T
    front = np.array(
        Image.open(os.path.join(ROOT, "assets", "front.png")).convert("RGB")
    ).astype(np.float32)[Y0:Y1 + 1, X0:X1 + 1]

    out_dir = os.path.join(ROOT, "rig")
    made = []
    for name, (rel, label) in EXPRS.items():
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            print("!! 缺素材", rel)
            continue
        fimg = Image.open(path).convert("RGB")
        fa = np.array(Image.open(path).convert("RGBA"))[..., 3]
        ys, xs = np.nonzero(fa > 128)
        fx0, fy0 = int(xs.min()), int(ys.min())
        FW, FH = int(xs.max()) - fx0 + 1, int(ys.max()) - fy0 + 1
        print("\n%s  %s  内容 %dx%d" % (name, label, FW, FH))

        for k, (cx, cy, rx, ry) in EYE_ELL.items():
            gx, gy = EXPR_GROW
            prx, pry = int(round(rx * CW * gx)), int(round(ry * CH * gy))
            i0, j0 = int(round(X0 + cx * CW - prx)), int(round(Y0 + cy * CH - pry))

            # 画布像素 (i0+px, j0+py) -> 帧像素 的仿射
            u0 = np.array([(i0 - X0) / CW, (j0 - Y0) / CH])
            M = Rinv / S
            Bv = -Rinv @ T / S
            base = M @ u0 + Bv
            a_, b_ = M[0, 0] / CW, M[0, 1] / CH
            d_, e_ = M[1, 0] / CW, M[1, 1] / CH
            coeff = (FW * a_, FW * b_, fx0 + FW * base[0],
                     FH * d_, FH * e_, fy0 + FH * base[1])

            patch = fimg.transform((2 * prx, 2 * pry), Image.AFFINE, coeff,
                                   resample=Image.BICUBIC)
            P = np.array(patch).astype(np.float32)
            am, re = soft_ring(prx, pry, rx * CW, ry * CH)

            src_reg = front[j0 - Y0:j0 - Y0 + 2 * pry, i0 - X0:i0 - X0 + 2 * prx]
            am = am * (1.0 - hair_exclude(src_reg, re))

            # 色彩匹配：只在"眼睛椭圆外、补丁内"的环带统计（那里两边都是纯皮肤）
            ring = (re > 1.06) & (re < 1.26)
            out = P.copy()
            gains = []
            for c in range(3):
                if ring.sum() < 20:
                    gains.append(1.0)
                    continue
                pm, ps = float(P[..., c][ring].mean()), float(P[..., c][ring].std() + 1e-6)
                sm, ss = float(src_reg[..., c][ring].mean()), float(src_reg[..., c][ring].std() + 1e-6)
                g = float(np.clip(ss / ps, 0.80, 1.25))
                out[..., c] = np.clip((P[..., c] - pm) * g + sm, 0, 255)
                gains.append(round(g, 3))

            # ★★ 坐标换算（2026-09-24 修）：i0/j0 是 **front.png 全画布**坐标（X0+cx*CW），
            #    而 layer 是**内容框**尺寸 (CH,CW) ⇒ 写入时必须减掉 (X0,Y0)。
            #    以前漏减，补丁整体偏 (X0,Y0)，实测只盖住眼球的 69%（与 make_blink 同一个坑）。
            li0, lj0 = i0 - X0, j0 - Y0
            layer = np.zeros((CH, CW, 4), dtype=np.uint8)
            pj0, pj1 = max(0, lj0), min(CH, lj0 + 2 * pry)
            pi0, pi1 = max(0, li0), min(CW, li0 + 2 * prx)
            sy0, sx0 = pj0 - lj0, pi0 - li0
            layer[pj0:pj1, pi0:pi1, :3] = out[sy0:sy0 + (pj1 - pj0),
                                              sx0:sx0 + (pi1 - pi0)].astype(np.uint8)
            layer[pj0:pj1, pi0:pi1, 3] = (am[sy0:sy0 + (pj1 - pj0),
                                             sx0:sx0 + (pi1 - pi0)] * 255).astype(np.uint8)
            lname = "ex_%s_%s" % (name, k[-1])
            Image.fromarray(layer, "RGBA").save(os.path.join(out_dir, lname + ".png"))
            made.append(lname)
            print("   %-12s 补丁框(%d,%d,%d,%d) 增益%s 实心 %d px"
                  % (lname, pi0, pj0, 2 * prx, 2 * pry, gains, int((am > 0.5).sum())))

    # ---------------------------------------------------------- 注册图层栈
    # 顺序：head -> 表情补丁 -> eye_shut -> eye/iris
    sp = os.path.join(ROOT, "rig", "_stack.json")
    order = [n for n in meta["order_back_to_front"] if not n.startswith("ex_")]
    i = order.index("head") + 1
    order[i:i] = made
    meta["order_back_to_front"] = order
    meta["expr_order"] = [n for n in made]
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print("\n_stack.json 顺序:")
    print("  " + " -> ".join(order))
    print("\n共生成 %d 个补丁：%s" % (len(made), ", ".join(made)))


if __name__ == "__main__":
    main()
