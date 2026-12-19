# -*- coding: utf-8 -*-
"""帽子专用抠图（色阶空档 + 双层掩码 + 补洞）。

【为什么不能沿用 parts_cut 的"从四边 flood"】
  帽子的白毛球 lum≈245~250，与棋盘格的亮格 255 几乎同色，
  flood 会顺着亮格一路灌进毛球内部，把毛球整块吃掉。

【为什么单靠色阶阈值也不行】
  实测背景灰阶 = {224..243} ∪ {251..255}
  （亮格 255 / 暗格 ~230，方格边缘 1~3px 抗锯齿过渡）。
  毛球核心 244~250 落在空档里 → 能分离。
  但**帽子自身的灰色绒毛亮度与暗格 230~243 严重重叠**，
  单阈值会在帽子内部咬出成片空洞。

【本脚本的做法：低分辨率轮廓 + 高分辨率细节】
  1/8 降采样求"轮廓"：开运算去棋盘格残留 → 最大连通块 → 闭运算填空洞
  → 补洞（从画面边缘泛洪，泛不到的就是内部洞）→ 再取最大块。
  轮廓很稳，因为棋盘格 1~3px 的抗锯齿细网在 1/8 降采样时已被平均掉。
  全尺寸求"细节"：色阶空档分割，保留毛边绒毛。
  合成：final = (细节 ∧ 轮廓) ∨ 轮廓  —— 外缘保毛边，内部空洞补实。
"""
import numpy as np
from PIL import Image, ImageFilter

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(_ROOT, "身体组件", "帽子.png")
OUT = os.path.join(_ROOT, "layers", "ready", "hat.png")
PREVIEW = os.path.join(_ROOT, "layers", "_hat_preview")

BG_HI = 251.0    # >= 判背景（亮格及其抗锯齿）
BG_LO = 224.0    # 暗格区间
BG_UP = 243.0
SAT_MAX = 3.5    # 空档 244~250 判前景（毛球）

SCALE = 4        # 轮廓计算的降采样倍数（8 太粗，毛球边会被切成阶梯）
OPEN_R = 4       # 开运算半径（低分辨率）
CLOSE_R = 8      # 闭运算半径（低分辨率），需 > 内部空洞宽度；过大轮廓会外扩吃进背景
BORDER = 8       # 全尺寸抹掉的边缘宽度（原图四角有暗色噪点）
CAV_LUM = 110.0  # 内腔亮度上限（内腔实测 ~50~60，帽身 ≥200）

# 帽檐下缘裁切线（占"帽子内容高度"比例）。
# 原图自上而下：毛球 → 帽顶 → 浅色帽檐带（~0.62~0.78）→ 内腔 + 外沿绒毛圈。
# 所以中缝切线要落在**帽檐带**上（0.66），两侧再低一点做出自然下垂。
# 教训：C 设小了会把切片切到帽顶中部，两侧留一堆尖角，变成"蝙蝠翼"。
import os as _os
BRIM_C = float(_os.environ.get("HAT_BRIM_C", 0.88))   # 中缝处
BRIM_S = float(_os.environ.get("HAT_BRIM_S", 0.94))   # 两侧
BRIM_SOFT = 0.020   # 羽化宽度：太小露硬线，太大会把帽檐整条糊掉
BRIM_JIT = 0.008    # 沿 x 的低频随机起伏，打散直线感


def label_components(mask):
    """numpy 双趟连通域（4 邻域）。返回 (labels, n_labels)。"""
    h, w = mask.shape
    lab = np.zeros((h, w), np.int32)
    parent = [0]

    def find(x):
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:
            parent[x], x = root, parent[x]
        return root

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[max(rx, ry)] = min(rx, ry)

    nxt = 1
    for y in range(h):
        row = mask[y]
        prev = mask[y - 1] if y > 0 else None
        for x in range(w):
            if not row[x]:
                continue
            nb = []
            if y > 0 and prev[x]:
                nb.append(lab[y - 1, x])
            if x > 0 and row[x - 1]:
                nb.append(lab[y, x - 1])
            if y > 0 and x > 0 and prev[x - 1]:
                nb.append(lab[y - 1, x - 1])
            if y > 0 and x + 1 < w and prev[x + 1]:
                nb.append(lab[y - 1, x + 1])
            if not nb:
                lab[y, x] = nxt
                parent.append(nxt)
                nxt += 1
            else:
                mn = min(nb)
                lab[y, x] = mn
                for v in nb:
                    union(v, mn)
    if nxt == 1:
        return lab, 0
    roots = np.array([find(i) for i in range(nxt)])
    _, lab = np.unique(roots[lab], return_inverse=True)
    return lab.reshape(h, w), int(lab.max()) + 1


def biggest(mask):
    lab, n = label_components(mask)
    if n == 0:
        return mask
    counts = np.bincount(lab.ravel(), minlength=n)
    counts[0] = 0
    return lab == int(np.argmax(counts))


def fill_holes(mask):
    """从画面边缘泛洪；泛不到的空腔即内部洞，填实。"""
    comp = ~mask
    lab, n = label_components(comp)
    if n == 0:
        return mask
    outside = set(np.unique(lab[0, :])) | set(np.unique(lab[-1, :]))
    outside |= set(np.unique(lab[:, 0])) | set(np.unique(lab[:, -1]))
    keep = np.ones(n, bool)
    for v in outside:
        keep[v] = False
    return mask | keep[lab]


def tone_split(a):
    lum = a.mean(2)
    mx, mn = a.max(2), a.min(2)
    sat = (mx - mn) / np.maximum(mx, 1) * 100.0
    bg = (lum >= BG_HI) | ((lum >= BG_LO) & (lum <= BG_UP) & (sat < SAT_MAX))
    return ~bg


def blur_or_erode(img, size):
    return img.filter(ImageFilter.MaxFilter(size) if size > 0 else img)


def main():
    im = Image.open(SRC).convert("RGB")
    W, H = im.size
    a = np.asarray(im).astype(np.float32)

    # ---- 1) 全尺寸细节掩码，并抹掉四角噪点 ----
    fg = tone_split(a)
    fg[:BORDER, :] = fg[-BORDER:, :] = False
    fg[:, :BORDER] = fg[:, -BORDER:] = False
    print("[1] 细节掩码前景占比 %.4f" % fg.mean())

    # ---- 2) 低分辨率轮廓 ----
    sw, sh = W // SCALE, H // SCALE
    m = Image.fromarray((fg * 255).astype(np.uint8), "L").resize((sw, sh), Image.BILINEAR)
    m = m.point(lambda v: 255 if v > 150 else 0)
    core = np.asarray(m) > 127
    lab, n = label_components(core)
    if n > 1:
        cnt = np.bincount(lab.ravel(), minlength=n)
        top = np.sort(cnt)[::-1][:5]
        print("    低分辨率连通块 %d 个，前 5 大像素数 %s" % (n, top.tolist()))
    # 闭运算：填内部空洞 + 把毛球和帽顶连成一体（必须在取最大块之前）
    core_img = Image.fromarray((core * 255).astype(np.uint8), "L")
    core_img = core_img.filter(ImageFilter.MaxFilter(CLOSE_R * 2 + 1))
    core_img = core_img.filter(ImageFilter.MinFilter(CLOSE_R * 2 + 1))
    core = np.asarray(core_img) > 127
    core = biggest(core)
    core = fill_holes(core)                                              # 补残余洞
    core = biggest(core)
    ys, xs = np.where(core)
    print("[2] 轮廓(缩略 %dx%d) 占比 %.4f  bbox x[%d,%d] y[%d,%d]"
          % (sw, sh, core.mean(), xs.min(), xs.max(), ys.min(), ys.max()))

    # ---- 3) 轮廓回全尺寸（双线性放大再二值化，避免 NEAREST 的阶梯锯齿）----
    outer = np.asarray(
        Image.fromarray((core * 255).astype(np.uint8), "L").resize((W, H), Image.BILINEAR)
    ) > 127

    # ---- 4) 合成：外缘保细节 + 内部补实 + 轮廓外噪点全剔 ----
    final = (fg & outer) | outer
    print("[3] 合成掩码占比 %.4f" % final.mean())

    # ---- 4b) 剔除离群小碎片（降采样取最大块，回全尺寸当门限）----
    q = 4
    qimg = Image.fromarray((final * 255).astype(np.uint8), "L").resize((W // q, H // q), Image.BILINEAR)
    qimg = qimg.filter(ImageFilter.MinFilter(9)).filter(ImageFilter.MaxFilter(9))  # 开运算切掉细长毛刺
    qm = np.asarray(qimg) > 127
    qm = biggest(qm)
    gate = np.asarray(
        Image.fromarray((qm * 255).astype(np.uint8), "L")
        .resize((W, H), Image.BILINEAR).filter(ImageFilter.MaxFilter(9))
    ) > 127
    before = final.sum()
    final = final & gate
    print("[3b] 去碎片：%d -> %d px" % (before, final.sum()))

    # ---- 4c) 抠掉内腔 ----
    # 帽子是"碗口朝向观者"的静物图：轮廓内有一大片内腔（实测 lum≈50~60，极暗）。
    # 直接贴到头上会把黑洞盖在脸上，所以必须挖成透明 —— 挖掉后剩下的
    # "帽顶 + 浅色帽檐带 + 外沿绒毛圈"才是能戴的帽子形状。
    lum = a.mean(2)
    dark_lo = np.asarray(
        Image.fromarray(((final & (lum < CAV_LUM)) * 255).astype(np.uint8), "L")
        .resize((W // 4, H // 4), Image.BILINEAR)
    ) > 127
    dark_lo = fill_holes(biggest(dark_lo))
    dark = np.asarray(
        Image.fromarray((dark_lo * 255).astype(np.uint8), "L")
        .resize((W, H), Image.BILINEAR)
    ) > 127
    print("[3c] 内腔挖除 %d px" % dark.sum())
    final = final & ~dark

    # ---- 5) 软 alpha ----
    mm = Image.fromarray((final * 255).astype(np.uint8), "L").filter(ImageFilter.MinFilter(3))
    mm = mm.filter(ImageFilter.GaussianBlur(1.6))
    alpha = np.clip((np.asarray(mm).astype(np.float32) / 255.0 - 0.32) / 0.34, 0, 1)
    alpha[alpha < 0.02] = 0

    # ---- 5b) 帽檐下缘：二次曲线裁切（比例以"内容外框"为基准）----
    cy, cx = np.where(alpha > 0.04)
    y0c, y1c = int(cy.min()), int(cy.max()) + 1
    x0c, x1c = int(cx.min()), int(cx.max()) + 1
    ch, cw = float(y1c - y0c), float(x1c - x0c)
    ys = np.arange(H)[:, None].astype(np.float32)
    xs = np.arange(W)[None, :].astype(np.float32)
    t = np.clip(np.abs(xs - (x0c + cw * 0.5)) / (0.5 * cw), 0, 1) ** 2
    rng = np.random.default_rng(7)
    jit = rng.normal(0.0, BRIM_JIT, size=(1, W)).astype(np.float32)
    jit = np.asarray(Image.fromarray(
        np.clip(jit * 255 + 128, 0, 255).astype(np.uint8), "L"
    ).filter(ImageFilter.GaussianBlur(9))).astype(np.float32)
    jit = (jit - jit.mean()) / 255.0 * 3.0        # 低频起伏，像绒毛边缘
    ycut = y0c + (BRIM_C + (BRIM_S - BRIM_C) * t + jit) * ch
    alpha = alpha * np.clip((ycut - ys) / max(1.0, BRIM_SOFT * ch), 0, 1)

    # ---- 5c) 裁切后再去一次碎片（裁出来的边角碎块）----
    q = 4
    qimg = Image.fromarray((alpha * 255).astype(np.uint8), "L").resize((W // q, H // q), Image.BILINEAR)
    qimg = qimg.filter(ImageFilter.MinFilter(11)).filter(ImageFilter.MaxFilter(11))
    qm = biggest(np.asarray(qimg) > 127)
    gate2 = np.asarray(
        Image.fromarray((qm * 255).astype(np.uint8), "L")
        .resize((W, H), Image.BILINEAR).filter(ImageFilter.MaxFilter(9))
    ) > 127
    alpha = alpha * gate2

    out = np.dstack([a.astype(np.uint8), (alpha * 255).astype(np.uint8)])
    # 纵向裁到内容外框，但**横向固定用裁切前的范围**。
    # 关键：装配时是按宽度归一化的，如果横向也跟着裁，切得越多剩余越窄、
    # 放大比例越大，帽子反而显得越大 —— 会陷入"C 越小帽子越大"的怪圈。
    yy, _ = np.where(alpha > 0.04)
    out = out[yy.min():yy.max() + 1, x0c:x1c]
    print("    裁剪 %dx%d → %dx%d（横向固定 %d..%d，纵向偏移 %d）"
          % (W, H, out.shape[1], out.shape[0], x0c, x1c, yy.min()))
    Image.fromarray(out, "RGBA").save(OUT)
    print("[4] 写出", OUT, " 不透明占比 %.4f" % (alpha > 0).mean())

    # ---- 6) 预览 ----
    rgb = a.astype(np.uint8)
    for name, bgc in (("白底", (255, 255, 255)), ("青底", (0, 200, 200))):
        canvas = Image.new("RGB", (W, H), bgc)
        layer = Image.fromarray(np.dstack([rgb, (alpha * 255).astype(np.uint8)]), "RGBA")
        canvas.paste(layer, (0, 0), layer)
        canvas.resize((W // 2, H // 2), Image.LANCZOS).save("%s_%s.png" % (PREVIEW, name))
    print("[5] 预览写出")


if __name__ == "__main__":
    main()
