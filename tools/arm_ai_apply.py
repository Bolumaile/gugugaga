# -*- coding: utf-8 -*-
"""把 AI 补绘的手臂轮廓应用回 arm_l / arm_r 图层。

思路：**AI 只提供形状，原图提供像素**。
  AI 重绘的右缘轮廓是对的（从"身体切线"变成自然的肩部弧），但它顺手加了
  浅灰绒毛边和右下角水印，直接贴回会脏、也会与原立绘的纯黑材质冲突。
  所以只取 AI 的**掩码**，掩码内的颜色一律用原图层的黑色采样填充
  => 形状变自然，材质与立绘完全一致。

对齐：AI 输入图是按 (gx0, gy0, side) 窗口从原图裁出再放大到 SIZE 的，
  所以几何映射是已知的；再用"左缘 + 底缘"做一次微调补偿 AI 的轻微位移。

用法：
  python tools/arm_ai_apply.py <ai_png> arm_l --dry
  python tools/arm_ai_apply.py <ai_png> arm_l          # 写回（自动备份）
"""
import os
import shutil
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "rig")
ORPHAN = os.path.join(RIG, "_orphan")
CHECK = os.path.join(RIG, "_check")
MAGENTA = (255, 0, 255)


def window_of(arm_w, arm_h):
    """复现 arm_ai_prep.py 的裁剪窗口。"""
    side = int(max(arm_w, arm_h) * 1.45)
    return side


def is_magenta(rgb):
    r, g, b = rgb[..., 0].astype(np.int16), rgb[..., 1].astype(np.int16), \
        rgb[..., 2].astype(np.int16)
    return (r > 170) & (b > 170) & (g < 130) & (np.abs(r - b) < 90)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return
    ai_path = sys.argv[1]
    name = sys.argv[2]
    dry = "--dry" in sys.argv

    arm_p = os.path.join(RIG, name + ".png")
    arm = Image.open(arm_p).convert("RGBA")
    a = np.asarray(arm).astype(np.float32)
    src_mask = a[..., 3] > 40
    ys, xs = np.nonzero(src_mask)
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    side = window_of(bw, bh)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    gx0, gy0 = cx - side // 2, cy - side // 2
    print("%s 图层 %dx%d  臂 bbox %dx%d  窗口 (%d,%d)+%d"
          % (name, arm.width, arm.height, bw, bh, gx0, gy0, side))

    ai = Image.open(ai_path).convert("RGB")
    S = ai.width
    ar = np.asarray(ai)
    # 臂 = 非洋红 且 不是亮水印
    mag = is_magenta(ar)
    lum = ar.astype(np.float32).mean(2)
    ai_mask = (~mag) & (lum < 200)
    # 去掉零散噪点（整图连通域太慢，开运算足够；亮水印已由 lum<200 排除）
    ai_mask = erode(dilate(ai_mask, 1), 1)
    ysa, xsa = np.nonzero(ai_mask)
    if len(xsa) == 0:
        print("!! AI 图里没抠到手臂")
        return

    # 位置微调：拿**未被 AI 改动的那条边**做锚
    #   arm_l 改的是右缘 -> 锚左缘；arm_r 改的是左缘 -> 锚右缘
    #   两者都锚底缘（末端没动）
    scale = side / float(S)
    ax0, ax1 = xsa.min(), xsa.max()
    ay0, ay1 = ysa.min(), ysa.max()
    anchor = "left"
    if "--anchor" in sys.argv:
        anchor = sys.argv[sys.argv.index("--anchor") + 1]
    dx = (gx0 + ax0 * scale - x0) if anchor == "left" \
        else (gx0 + ax1 * scale - x1)
    dy = gy0 + ay1 * scale - y1
    print("AI 掩码 bbox %dx%d  锚=%s  预估位移 dx=%.1f dy=%.1f"
          % (ax1 - ax0 + 1, ay1 - ay0 + 1, anchor, dx, dy))

    # 建新掩码（原图坐标系）
    new_mask = np.zeros((arm.height, arm.width), bool)
    # 把 AI 掩码按映射画到原坐标
    yy, xx = np.nonzero(ai_mask)
    tx = np.round(gx0 + xx * scale - dx).astype(np.int32)
    ty = np.round(gy0 + yy * scale - dy).astype(np.int32)
    ok = (tx >= 0) & (tx < arm.width) & (ty >= 0) & (ty < arm.height)
    new_mask[ty[ok], tx[ok]] = True

    # 只在"原臂 bbox 外扩 60px"范围内接受新增，防止 AI 乱画到别处
    keep = np.zeros_like(new_mask)
    ky0, ky1 = max(0, y0 - 60), min(arm.height, y1 + 61)
    kx0, kx1 = max(0, x0 - 60), min(arm.width, x1 + 61)
    keep[ky0:ky1, kx0:kx1] = True
    new_mask &= keep

    # 形态学收一下毛刺
    new_mask = open_close(new_mask)

    gain = int((new_mask & ~src_mask).sum())
    lost = int((src_mask & ~new_mask).sum())
    print("新增像素 %d   丢失像素 %d   原臂 %d -> 新臂 %d"
          % (gain, lost, int(src_mask.sum()), int(new_mask.sum())))

    # 合成：新掩码内，颜色用原臂的采样（形状变、材质不变）
    out = np.zeros((arm.height, arm.width, 4), np.float32)
    # 颜色源：原臂像素
    src_rgb = a[..., :3]
    med = np.median(src_rgb[src_mask], axis=0)
    print("原臂中位色 RGB = (%.0f, %.0f, %.0f)" % tuple(med))

    # 内圈 = 掩码腐蚀 1~2px，用原色；边缘用 alpha 羽化（与立绘柔边一致）
    inner = erode(new_mask, 2)
    rgb_out = np.zeros((arm.height, arm.width, 3), np.float32)
    rgb_out[:] = med
    rgb_out[inner] = med
    # 把原图层在掩码内的像素直接搬过来（保留原有纹理/明暗）
    use_src = src_mask & new_mask
    rgb_out[use_src] = src_rgb[use_src]
    # 新增区域：从邻近原臂像素扩散取色，保持真实材质
    rgb_out = inpaint_rgb(rgb_out, new_mask & ~src_mask, src_mask)

    out[..., :3] = rgb_out
    out[..., 3] = np.where(new_mask, 235.0, 0.0)
    # ★ 与原臂重叠处**完全保留原 alpha**（立绘的柔和绒毛边就在 alpha 渐变里），
    #   只有 AI 新增的区域才用固定 alpha —— 否则整条臂的边缘会变成硬边。
    keep_a = src_mask & new_mask
    out[keep_a, 3] = a[keep_a, 3]
    # 新增区域的边缘再羽化一档，接近立绘的柔边手感
    edge = new_mask & ~inner & ~src_mask
    out[edge, 3] = 170.0

    # ---- 预览 ----
    before = Image.fromarray(np.asarray(arm))
    after = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
    m = 30
    px0, py0 = max(0, x0 - m), max(0, y0 - m)
    px1, py1 = min(arm.width, x1 + m), min(arm.height, y1 + m)
    z = 3
    zw, zh = (px1 - px0) * z, (py1 - py0) * z
    sheet = Image.new("RGB", (zw * 2 + 30, zh + 40), (243, 243, 243))
    d = ImageDraw.Draw(sheet)
    for i, (tag, im) in enumerate((("before (straight cut edge)", before),
                                   ("after (AI shoulder contour)", after))):
        bgc = Image.new("RGB", (px1 - px0, py1 - py0), MAGENTA)
        c = im.crop((px0, py0, px1, py1))
        bgc.paste(c, (0, 0), c)
        bgc = bgc.resize((zw, zh), Image.NEAREST)
        px = 10 + i * (zw + 10)
        sheet.paste(bgc, (px, 30))
        d.text((px + 2, 10), tag, fill=(20, 20, 20))
    pv = os.path.join(CHECK, "_ai_apply_%s.png" % name)
    sheet.save(pv)
    print("预览 -> %s" % pv)

    if dry:
        print("--dry：未写盘")
        return

    os.makedirs(ORPHAN, exist_ok=True)
    bak = os.path.join(ORPHAN, "%s_pre_aifix_%s.png"
                       % (name, time.strftime("%Y%m%d_%H%M%S")))
    shutil.copy2(arm_p, bak)
    print("备份 -> %s" % bak)
    after.save(arm_p)
    print("已写回 %s" % arm_p)


# ---------------------------------------------------------------- 形态学
def _shift(m, dy, dx):
    r = np.zeros_like(m)
    h, w = m.shape
    ys0, ys1 = max(0, dy), min(h, h + dy)
    xs0, xs1 = max(0, dx), min(w, w + dx)
    r[ys0:ys1, xs0:xs1] = m[ys0 - dy:ys1 - dy, xs0 - dx:xs1 - dx]
    return r


def erode(m, k=1):
    r = m.copy()
    for dy in range(-k, k + 1):
        for dx in range(-k, k + 1):
            r &= _shift(m, dy, dx)
    return r


def dilate(m, k=1):
    r = m.copy()
    for dy in range(-k, k + 1):
        for dx in range(-k, k + 1):
            r |= _shift(m, dy, dx)
    return r


def open_close(m):
    return erode(dilate(erode(m, 1), 2), 1)


def largest_cc(m):
    """4 邻域连通域，返回最大的一块。"""
    h, w = m.shape
    lab = np.zeros((h, w), np.int32)
    cur = 0
    best, best_n = 0, 0
    for sy in range(h):
        row = np.nonzero(m[sy] & (lab[sy] == 0))[0]
        for sx in row:
            if lab[sy, sx]:
                continue
            cur += 1
            stack = [(sy, sx)]
            lab[sy, sx] = cur
            n = 0
            while stack:
                y, x = stack.pop()
                n += 1
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and m[ny, nx] \
                            and lab[ny, nx] == 0:
                        lab[ny, nx] = cur
                        stack.append((ny, nx))
            if n > best_n:
                best_n, best = n, cur
    return lab == best


def inpaint_rgb(rgb, hole, src, iters=64):
    """各向同性扩散，把 src 的颜色渗进 hole。"""
    if not hole.any():
        return rgb
    known = src & ~hole
    rgb = rgb.copy()
    for _ in range(iters):
        pad = np.pad(rgb, ((1, 1), (1, 1), (0, 0)), mode="edge")
        pk = np.pad(known.astype(np.float32), 1)
        nxt = np.zeros(rgb.shape, np.float32)
        cnt = np.zeros(rgb.shape[:2], np.float32)
        for dy in (0, 1, 2):
            for dx in (0, 1, 2):
                k = pk[dy:dy + rgb.shape[0], dx:dx + rgb.shape[1]]
                v = pad[dy:dy + rgb.shape[0], dx:dx + rgb.shape[1]]
                nxt += k[..., None] * v
                cnt += k
        m = hole & ~known & (cnt > 0)
        if not m.any():
            break
        rgb[m] = (nxt[m] / cnt[m][:, None])
        known = known | m
    return rgb


if __name__ == "__main__":
    main()
