# -*- coding: utf-8 -*-
"""把"鳍"从 body 层里切出去 —— 治"各部位不是一整体"的结构性根因。

## 为什么必须做（实测数据）

    行 y   body 左缘   arm_l 覆盖 x
    ----   --------   -----------
     600       64      [69,104]        ← 鳍还没鼓出来，这是**真正的躯干边缘**
     650        0      [1,116]         ← 鳍鼓出去了，body 轮廓一路到 0
     700        0      [1,108]         ← 同一件事
     750        0      [1,102]         ← 同一件事
     780       67      [70,94]         ← 又回到真躯干边缘

也就是说 `body` 层**自己就画着完整的企鹅（含两片鳍）**，`arm_l/arm_r`
只是叠在鳍上的"可动加强片"。臂一旋转，body 上那片**静止的鳍留在原地**
—— 画面上同时出现"转开的臂"和"没动的鳍"，就是用户说的
"各部位出现缝隙，不像连在一起的一个整体"。

试过但**不行**的办法（别再走）：
  · 形态学开运算：鳍是**凸**的肿块（65 宽 ×170 高），开运算只削凹不削凸，
    而且它贴着画布左缘 x=0，边界钳制会让腐蚀失效。实测 r=25~45 全是 0。
  · 二次曲线拟合躯干：拟合窗口被上方的"肩窝"（y=555~585 处 e=84~91）
    和下方的脚带偏，y=825 处凭空多切 13~23px。
  · 直接挖掉臂层脚印：臂层内缘在 x≈116，比真躯干边缘(≈65)**深 50px**，
    挖完躯干侧面会出现一个 50px 的凹口。

## 做法

1. **鳍带**：臂层里"伸到剪影外缘附近"的行（臂的 min x ≤ 外缘 + 8）。
   实测正好圈出 y≈600~785，和目视的鳍范围一致。
2. **躯干线**：用鳍带上下两端**没被污染**的两行外缘做线性插值
   （左端 e≈64，右端 e≈67 ⇒ 躯干侧面本来就是近乎垂直的直线）。
3. **只切"躯干线之外"且"臂层（外扩 2px）盖得住"的 body 像素**。
   后半句是硬保证：**静息时被切掉的区域 100% 压在臂层底下，画面完全不变。**

用法：
  python tools/rig_detach_arm.py --dry    # 只出对照图
  python tools/rig_detach_arm.py          # 写回（原图备份到 rig/_orphan/）
"""
import os
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "rig")
CHECK = os.path.join(RIG, "_check")
ORPHAN = os.path.join(RIG, "_orphan")
ALPHA_ON = 40
REACH = 8          # 臂层靠到"外缘 + 8px"以内就算伸到边上了
CUT_MIN = 3        # 收进少于 3px 的行不动（避免把噪声当鳍）
GROW = 2           # 臂层向外扩这么多像素，保证静息时盖得住切口


def _font(size=16):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def edge_profile(S, side):
    """每行剪影外缘 x。side=+1 取最左（左臂侧），-1 取最右。空行 NaN。"""
    h = S.shape[0]
    prof = np.full(h, np.nan)
    for y in range(h):
        xs = np.nonzero(S[y])[0]
        if len(xs):
            prof[y] = xs.min() if side > 0 else xs.max()
    return prof


def outer_x(A, side):
    """每行臂层的最外侧 x（左臂取 min，右臂取 max）。没像素的行 NaN。"""
    h = A.shape[0]
    out = np.full(h, np.nan)
    for y in range(h):
        xs = np.nonzero(A[y])[0]
        if len(xs):
            out[y] = xs.min() if side > 0 else xs.max()
    return out


def dilate(a, r):
    im = Image.fromarray((a * 255).astype(np.uint8), "L")
    for _ in range(r):
        im = im.filter(ImageFilter.MaxFilter(3))
    return np.asarray(im) > 40


def torso_line(prof, band, half=300, tol=6.0, iters=3):
    """用鳍带**之外**的行稳健拟合一条直线当躯干边缘。

    为什么不用"取上下两端插值"：右臂带的末端（y=765，R=536）其实**还在鳍上**
    （右鳍的行范围比臂层掩码宽），拿它当端点会把躯干线拉成 500→536 的斜线，
    切口跟着变成斜的。所以改成：窗口内所有"带外行"参与最小二乘，
    按 ±tol 迭代剔除外点（斜肩、鳍尾这些都会被剔掉）。
    """
    h = len(prof)
    y0, y1 = band
    lo = max(0, y0 - half)
    hi = min(h, y1 + half)
    ys = np.arange(lo, hi)
    ok = ~np.isnan(prof[lo:hi]) & ((ys < y0) | (ys > y1))
    # 把"陡峭过渡行"也剔掉：肩窝/颈根处外缘一行能走 1px 以上，它们不是
    # 躯干侧面，留在拟合里会把直线拉斜（实测左臂带会被拉成 48→62 的斜线）。
    seg = prof[lo:hi]
    slope = np.full(len(seg), 0.0)
    k = 10
    valid = ~np.isnan(seg)
    for i in range(len(seg)):
        a = i - k if i - k >= 0 else 0
        b = i + k if i + k < len(seg) else len(seg) - 1
        if valid[a] and valid[b]:
            slope[i] = abs(seg[b] - seg[a]) / float(max(1, b - a))
    ok &= slope <= 0.6
    yy = ys[ok].astype(np.float64)
    xx = prof[lo:hi][ok]
    if len(yy) < 8:
        return None
    keep = np.ones(len(yy), bool)
    c = None
    for _ in range(iters):
        if keep.sum() < 8:
            break
        c = np.polyfit(yy[keep], xx[keep], 1)
        keep = np.abs(np.polyval(c, yy) - xx) <= tol
    if c is None:
        return None
    return c


def build_cut(S, A, side):
    """返回 (cut 掩码, 诊断 dict)。side=+1 左，-1 右。"""
    prof = edge_profile(S, side)
    ax = outer_x(A, side)
    h = S.shape[0]
    # 1) 鳍带：臂层伸到剪影外缘附近的行
    reach = []
    for y in range(h):
        if np.isnan(ax[y]) or np.isnan(prof[y]):
            continue
        # 右侧要把 x 镜像回"离边缘的距离"
        reach.append(y if abs(ax[y] - prof[y]) <= REACH else -1)
    reach = [y for y in reach if y >= 0]
    if len(reach) < 5:
        return None, None
    y0, y1 = min(reach), max(reach)
    coef = torso_line(prof, (y0, y1))
    if coef is None:
        return None, None

    cut = np.zeros_like(S)
    n_rows = 0
    deepest = 0.0
    Ad = dilate(A, GROW)
    for y in range(y0, y1 + 1):
        if np.isnan(prof[y]):
            continue
        t = float(np.polyval(coef, y))                  # 躯干边缘（拟合直线）
        depth = (t - prof[y]) if side > 0 else (prof[y] - t)
        if depth <= CUT_MIN:
            continue
        n_rows += 1
        deepest = max(deepest, depth)
        if side > 0:
            x = int(np.ceil(t)) - 1
            if x >= 0:
                cut[y, :x + 1] = True
        else:
            x = int(np.floor(t)) + 1
            if x < S.shape[1]:
                cut[y, x:] = True
    cut &= Ad                    # ★ 只切臂层盖得住的地方 => 静息画面绝对不变
    diag = dict(y0=y0, y1=y1, e0=float(np.polyval(coef, y0)),
                e1=float(np.polyval(coef, y1)), rows=n_rows,
                deepest=deepest, px=int(cut.sum()))
    return cut, diag


def main():
    dry = "--dry" in sys.argv
    body_im = Image.open(os.path.join(RIG, "body.png")).convert("RGBA")
    arr = np.array(body_im)
    S = arr[..., 3] > ALPHA_ON
    cuts = {}
    for side, sgn in (("l", 1), ("r", -1)):
        A = np.asarray(Image.open(os.path.join(RIG, "arm_%s.png" % side))
                       .convert("RGBA"))[..., 3] > ALPHA_ON
        cut, d = build_cut(S, A, sgn)
        if cut is None:
            print("侧 %s: 找不到鳍带，跳过" % side)
            continue
        cuts[side] = cut
        print("侧 %s: 鳍带 y[%d,%d]  躯干线 x %.0f → %.0f  修 %d 行 %d px"
              "  最深 %.0f px" % (side, d["y0"], d["y1"], d["e0"], d["e1"],
                                  d["rows"], d["px"], d["deepest"]))
    if not cuts:
        print("没有任何一侧需要处理")
        return

    new = arr.copy()
    allcut = np.zeros_like(S)
    for c in cuts.values():
        allcut |= c
    new[..., 3][allcut] = 0
    new[..., :3][new[..., 3] == 0] = 0
    out = Image.fromarray(new, "RGBA")

    def on(im, bgc):
        b = Image.new("RGB", im.size, bgc)
        b.paste(im, (0, 0), im)
        return b

    overlay = np.array(on(out, (245, 245, 245)))
    overlay[allcut] = (255, 60, 60)

    # 上半部分出对照 + 下半部分出"抬起 70°"的真实效果
    ys = np.nonzero(allcut.any(1))[0]
    y0, y1 = max(0, int(ys.min()) - 80), min(arr.shape[0], int(ys.max()) + 80)
    tiles = [("旧 body", on(body_im, (255, 0, 255))),
             ("新 body（鳍已切）", on(out, (255, 0, 255))),
             ("切掉的部分(红)", Image.fromarray(overlay))]
    crop = (0, y0, arr.shape[1], y1)
    cw, ch = crop[2] - crop[0], crop[3] - crop[1]
    z = min(1.6, 1000.0 / ch)
    tw, th = int(cw * z), int(ch * z)
    sh = Image.new("RGB", (tw * len(tiles) + 8 * (len(tiles) + 1), th + 34),
                   (250, 250, 250))
    d = ImageDraw.Draw(sh)
    f = _font(16)
    for i, (label, im) in enumerate(tiles):
        x = 8 + i * (tw + 8)
        sh.paste(im.crop(crop).resize((tw, th), Image.LANCZOS), (x, 26))
        d.text((x + 2, 6), label, font=f, fill=(20, 20, 20))
    p = os.path.join(CHECK, "_arm_detach_preview.png")
    sh.save(p)
    print("对照图 -> %s  %s" % (p, sh.size))

    if dry:
        print("\n--dry：没有写盘。")
        return
    os.makedirs(ORPHAN, exist_ok=True)
    bak = os.path.join(ORPHAN, "body_pre_detach_%s.png"
                       % time.strftime("%Y%m%d_%H%M%S"))
    body_im.save(bak)
    out.save(os.path.join(RIG, "body.png"))
    print("已备份原 body -> %s" % bak)
    print("已写回 rig/body.png（切掉 %d px）" % int(allcut.sum()))


if __name__ == "__main__":
    main()
