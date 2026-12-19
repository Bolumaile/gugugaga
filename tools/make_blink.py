# -*- coding: utf-8 -*-
"""从 AI 闭眼表情图里，裁出**逐眼**的闭眼补丁，对齐回 rig 画布坐标。
输出 rig/eye_shut_l.png / rig/eye_shut_r.png（与其它图层同尺寸，可直接被 rig 消费）。

为什么逐眼而不是一整条：
  生成图的眼距比源图宽 ~18%，整条 band 贴上去两只眼会各自偏一边。
  逐眼对齐后，横向误差为 0，纵向误差 <0.02 脸框（≈3px 源图），肉眼不可见。

为什么要色彩匹配：
  AI 重绘的脸和 front.png 不是同一张渲染，肤色/对比有系统性偏差，
  直接贴会在椭圆边缘看到一圈"脸皮分界线"。
"""
import glob
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.rig_params import EYE_ELL, GEN_EYE, SHUT_GROW  # noqa

# ---------------------------------------------------------------- 几何
with open(os.path.join(ROOT, "rig", "_stack.json"), encoding="utf-8") as f:
    import json
    META = json.load(f)
X0, Y0, X1, Y1 = META["src_bbox"]
CW, CH = META["canvas"]
# 脸部裁框（与 face_src/_face_box.png 完全一致）
FX0, FY0 = X0 + 0.10 * CW, Y0 + 0.25 * CH
FW, FH = 0.80 * CW, 0.28 * CH

# 源眼（front.png 像素）
SRC_EYE = {k: (X0 + cx * CW, Y0 + cy * CH, rx * CW, ry * CH)
           for k, (cx, cy, rx, ry) in EYE_ELL.items()}
print("源眼(front像素):", {k: tuple(round(v, 1) for v in vv) for k, vv in SRC_EYE.items()})

# 生成图
gp = [p for p in sorted(glob.glob(os.path.join(ROOT, "face_gen", "*.png")))
      if not os.path.basename(p).startswith("_")][-1]
gimg = Image.open(gp).convert("RGB")
GW, GH = gimg.size
print("生成图:", os.path.basename(gp)[:16], GW, GH)

# 两点解相似变换 p_src_norm = s * p_gen_norm + t（都在各自的脸框归一化坐标里）
sn = {k: ((v[0] - FX0) / FW, (v[1] - FY0) / FH) for k, v in SRC_EYE.items()}
dl = np.array([sn["eye_r"][0] - sn["eye_l"][0], sn["eye_r"][1] - sn["eye_l"][1]])
dg = np.array([GEN_EYE["eye_r"][0] - GEN_EYE["eye_l"][0],
               GEN_EYE["eye_r"][1] - GEN_EYE["eye_l"][1]])
S = float(np.linalg.norm(dl) / np.linalg.norm(dg))
T = np.array([sn["eye_l"][0] - S * GEN_EYE["eye_l"][0],
              sn["eye_l"][1] - S * GEN_EYE["eye_l"][1]])
print("尺度 s={:.4f}  平移 t=({:+.4f},{:+.4f})".format(S, T[0], T[1]))

# 源像素 -> 生成像素 的仿射系数
A = GW / (S * FW)
BX = -GW * (FX0 / FW + T[0]) / S
B = GH / (S * FH)
BY = -GH * (FY0 / FH + T[1]) / S
print("映射  gx={:.4f}*sx+{:.1f}   gy={:.4f}*sy+{:.1f}".format(A, BX, B, BY))


def soft_ring(prx, pry, erx, ery, fade=1.0):
    """椭圆软掩码：眼睛椭圆内(0.98)实心，到 fade 倍处淡出为 0。

    ★★ 2026-09-25 重要修正：这个"外环带"是**绝不能露出来的**（见下面 CORE_ONLY）。
      补丁排在眼睛层**下面**，比眼球大出来的那一圈会直接盖在原图上。
      而**上半环落在头发和眼线上**，色彩匹配却假设"环带两侧都是纯皮肤"
      （`ring = 1.06 ~ 1.26 倍眼椭圆`，见下），于是把头发当皮肤去统计均值/方差
      ⇒ 眼上方糊出一道厚重发暗的"疤"（用户报的「脸上有个疤」）。
      收紧到 ~1.3 倍只能减轻、不能消除；正解是**按眼球实心区裁掉环带**。
    """
    yy, xx = np.mgrid[-pry:pry, -prx:prx].astype(np.float32)
    re = np.sqrt((xx / erx) ** 2 + (yy / ery) ** 2)          # 相对眼睛椭圆
    inner = 0.98
    outer = 1.32 * fade
    t = np.clip((re - inner) / max(1e-6, (outer - inner)), 0, 1)
    a = 1.0 - t
    a = a * a * (3 - 2 * a)                                   # smoothstep
    return np.clip(a, 0, 1).astype(np.float32)


# ---------------------------------------------------------------- 眼球覆盖区（含填洞）
# ★★ 2026-09-25：`face_fix` 里 **静息时 `shut.alpha ≡ 1.0`**（补丁是常驻底，不是"淡入的另一半"），
#    而补丁排在 eye/iris **下面**。所以"补丁在静息态是否可见"有个**精确判据**：
#      patch 可见量 ∝ (1 - a_eye) * a_patch * (patch_rgb - head_rgb)
#    ⇒ **只要令 `a_patch = 0` 于所有 `a_eye < 1` 处，静息态就逐像素等同无补丁**。
#
#    但**不能直接拿 `a_eye >= 250` 当掩码**（踩过）：
#      `eye_l` 不是实心椭圆，而是"眼白环 + 上睫毛 + 下眼睑"，**瞳孔/角膜区是空的**
#      （虹膜是独立的 `iris_l` 层）。两者取 max 后**中间仍有一圈空洞**，
#      而闭眼弧恰好横穿那里 ⇒ 弧线被拦腰截断（实测闭眼帧弧线左段整块消失）。
#
#    正解：取眼球层足迹 `a_eye >= 1`，**再把内部空洞填实**，最后外扩 1px 保住抗锯齿边。
#      静息：足迹内被睁眼层满盖（a_eye=1）⇒ 不可见；足迹外 a_patch=0 ⇒ head 露出 ⇒ 不可见 ✔
#      闭眼：足迹内露出完整闭眼弧 ✔
CORE_A = 1          # ★ 只要眼球层有任何不透明像素就算"被覆盖"
CORE_FILL = True    # ★ 填内部空洞（不填会把闭眼弧截断）
CORE_GROW = 0       # ★ 外扩 px（1 会在静息留一圈可见残差，实测 61→47px，故取 0）
# ★★ 半透明过渡带：0 < a_eye < PARTIAL_A 的那一圈（眼球层自己的抗锯齿边）。
#    那里补丁只能"半露"，(1-a_eye)·a_patch·(patch-head) ≠ 0 就是静息残留的那道细暗边。
#    把这一圈的 RGB 换成 **head 层自己的像素** ⇒ 该项恒为 0（静息逐像素等同无补丁），
#    闭眼时显示的是原图的眼线边，比 AI 像素更连续。
PARTIAL_A = 250


def _fill_holes(m):
    """把布尔掩码的内部空洞填实（PIL floodfill 从加边后的外框灌背景）。"""
    h, w = m.shape
    im = Image.new("L", (w + 2, h + 2), 0)
    im.paste(Image.fromarray((m.astype(np.uint8) * 255)), (1, 1))
    ImageDraw.Draw(im)                       # ★ Pillow 12：先建 Draw，否则 floodfill 静默 return
    ImageDraw.floodfill(im, (0, 0), 128, thresh=0)
    a = np.array(im)[1:h + 1, 1:w + 1]
    return m | (a == 0)                      # 既不是背景也不是前景 ⇒ 空洞


def eye_core(pi0, pj0, pw, ph):
    """取该补丁窗口内的 (眼球层覆盖区掩码, 眼球层 alpha 窗口)。

    ★ PIL 的 numpy 视图是只读，取 alpha 后要 copy 才安全。
    """
    acc = np.zeros((CH, CW), np.uint8)
    for n in ("eye_l", "eye_r", "iris_l", "iris_r"):
        f = os.path.join(ROOT, "rig", n + ".png")
        if not os.path.exists(f):
            print("  ⚠ 缺少眼球层，跳过裁核心区:", n)
            return None, None
        am = np.array(Image.open(f).convert("RGBA"))[..., 3]
        acc = np.maximum(acc, am)
    m = acc >= CORE_A
    if CORE_FILL:
        m = _fill_holes(m)
    if CORE_GROW > 0:
        k = 2 * CORE_GROW + 1
        m = np.array(Image.fromarray(m.astype(np.uint8) * 255)
                     .filter(ImageFilter.MaxFilter(k))) > 0
    win = np.zeros((ph, pw), bool)
    accw = np.zeros((ph, pw), np.uint8)
    y0, x0 = max(0, pj0), max(0, pi0)
    y1, x1 = min(CH, pj0 + ph), min(CW, pi0 + pw)
    if y1 <= y0 or x1 <= x0:
        return None, None
    win[y0 - pj0:y1 - pj0, x0 - pi0:x1 - pi0] = m[y0:y1, x0:x1]
    accw[y0 - pj0:y1 - pj0, x0 - pi0:x1 - pi0] = acc[y0:y1, x0:x1]
    return win, accw


front = np.array(Image.open(os.path.join(ROOT, "assets", "front.png")).convert("RGB")).astype(np.float32)
out_dir = os.path.join(ROOT, "rig")
report = []
for k, (cx, cy, rx, ry) in SRC_EYE.items():
    grx, gry = SHUT_GROW
    prx, pry = int(round(rx * grx)), int(round(ry * gry))
    i0, j0 = int(round(cx - prx)), int(round(cy - pry))
    # 1) 从生成图采样
    patch = gimg.transform((2 * prx, 2 * pry), Image.AFFINE,
                           (A, 0.0, A * i0 + BX, 0.0, B, B * j0 + BY),
                           resample=Image.BICUBIC)
    P = np.array(patch).astype(np.float32)
    # 2) 软掩码
    a = soft_ring(prx, pry, rx, ry)
    # 3) 色彩匹配：只在"环带"(眼睛椭圆外、补丁内)统计，那里两边都是纯皮肤
    yy, xx = np.mgrid[-pry:pry, -prx:prx].astype(np.float32)
    re = np.sqrt((xx / rx) ** 2 + (yy / ry) ** 2)
    ring = (re > 1.06) & (re < 1.26)
    src_reg = front[j0:j0 + 2 * pry, i0:i0 + 2 * prx]
    out = P.copy()
    gains = []
    for c in range(3):
        pm, ps = float(P[..., c][ring].mean()), float(P[..., c][ring].std() + 1e-6)
        sm, ss = float(src_reg[..., c][ring].mean()), float(src_reg[..., c][ring].std() + 1e-6)
        g = np.clip(ss / ps, 0.80, 1.25)
        out[..., c] = np.clip((P[..., c] - pm) * g + sm, 0, 255)
        gains.append(round(g, 3))
    # 4) 落到整画布
    # ★★ 坐标换算（2026-09-24 修）：i0/j0 是 **front.png 全画布**坐标（X0+cx*CW），
    #    而 layer 是**内容框**尺寸 (CH,CW) ⇒ 写入时必须减掉内容框原点 (X0,Y0)。
    #    以前漏减，补丁整体偏 (X0,Y0)（旧 (10,18) / 新 (23,17)），实测**只盖住眼球的 69%**
    #    ⇒ 眨眼时眼球上缘一块没被补住。判定指标：补丁实心区 ∩ eye 层 = 100%。
    li0, lj0 = i0 - X0, j0 - Y0
    layer = np.zeros((CH, CW, 4), dtype=np.uint8)
    pj0, pj1 = max(0, lj0), min(CH, lj0 + 2 * pry)
    pi0, pi1 = max(0, li0), min(CW, li0 + 2 * prx)
    sy0, sx0 = pj0 - lj0, pi0 - li0
    sub = out[sy0:sy0 + (pj1 - pj0), sx0:sx0 + (pi1 - pi0)]
    am = a[sy0:sy0 + (pj1 - pj0), sx0:sx0 + (pi1 - pi0)]
    # ★★ 环带一律裁掉（只留"眼球覆盖区"，含填洞）—— 见 CORE 段说明
    core, accw = eye_core(pi0 - 0, pj0 - 0, 2 * prx, 2 * pry)
    if core is not None:
        core = core[sy0:sy0 + (pj1 - pj0), sx0:sx0 + (pi1 - pi0)]
        accw = accw[sy0:sy0 + (pj1 - pj0), sx0:sx0 + (pi1 - pi0)]
        am = np.where(core, am, 0.0)
        # ★ 半透明过渡带（0 < a_eye < PARTIAL_A）换成 head 层像素 ⇒ 静息差异严格为 0
        part = (accw > 0) & (accw < PARTIAL_A)
        if part.any():
            head_rgb = np.array(Image.open(os.path.join(ROOT, "rig", "head.png"))
                                .convert("RGBA"))[pj0:pj1, pi0:pi1, :3].astype(np.float32)
            sub = np.where(part[..., None], head_rgb, sub)
    layer[pj0:pj1, pi0:pi1, :3] = sub.astype(np.uint8)
    layer[pj0:pj1, pi0:pi1, 3] = (am * 255).astype(np.uint8)
    name = "eye_shut_" + k[-1]
    Image.fromarray(layer, "RGBA").save(os.path.join(out_dir, name + ".png"))
    cov = (am > 0.5).sum()
    ring_removed = int((a[sy0:sy0 + (pj1 - pj0), sx0:sx0 + (pi1 - pi0)] > 0.01).sum() - cov) \
        if core is not None else 0
    report.append((name, (pi0, pj0, 2 * prx, 2 * pry), gains, int(cov)))
    print("  {}  补丁框({},{},{},{})  增益{}  实心像素{}  裁掉环带{}px  (CORE_A={} FILL={} GROW={})".format(
        name, pi0, pj0, 2 * prx, 2 * pry, gains, cov, ring_removed,
        CORE_A, CORE_FILL, CORE_GROW))

print("\n已写入 rig/eye_shut_l.png, rig/eye_shut_r.png")

# ---------------------------------------------------------------- 注册进图层栈
# 顺序很关键：闭眼补丁必须**在 head 之上、眼睛之下**（且在 ex_* 表情补丁之后）。
#   在 head 之上 -> 能盖住头层补绘的脏块；
#   在眼睛之下   -> 平时被睁眼图层完全遮住，不参与显示；
#   在 ex_* 之后 -> 表情补丁（笑眼/半眯）整块重绘眼睛，应当压在闭眼补丁之上。
# ★ 2026-09-25：以前插在 `head` 之后（ex_* 之前），与上面说的第三条冲突；改为插在
#   `eye_l` 之前，恢复成与历史一致的位置。
sp = os.path.join(ROOT, "rig", "_stack.json")
with open(sp, encoding="utf-8") as f:
    meta = json.load(f)
order = [n for n in meta["order_back_to_front"] if n not in ("eye_shut_l", "eye_shut_r")]
if "eye_l" in order:
    i = order.index("eye_l")
else:
    i = order.index("head") + 1
order[i:i] = ["eye_shut_l", "eye_shut_r"]
meta["order_back_to_front"] = order
with open(sp, "w", encoding="utf-8") as f:
    json.dump(meta, f, ensure_ascii=False, indent=2)
print("_stack.json 顺序:", " -> ".join(order))
