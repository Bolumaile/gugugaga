# -*- coding: utf-8 -*-
"""
三视图 -> 单体透明 PNG (v2: flood-fill 版)
JPG 有压缩噪点, 用亮度阈值抠不干净。改为:
  1. 从四边做 flood fill 确定"连通背景"区域(容差判定), 只删连通到边缘的白
  2. 对边缘做 alpha 羽化 + 去白晕
  3. 自动定位主体外接框, 保证三视图对齐(以脚底为基准)
"""
import os
import sys
from collections import deque

import numpy as np
from PIL import Image, ImageFilter

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "assets", "src", "turnaround.png")
OUT = os.path.join(BASE, "assets")


def flood_bg_mask(arr, tol=26):
    """
    从四条边开始 flood fill, 标记所有连通的"背景色"像素。
    背景色取样自四角。
    """
    h, w, _ = arr.shape
    # 四角取样求背景基准色
    corners = np.array([
        arr[0, 0], arr[0, w - 1], arr[h - 1, 0], arr[h - 1, w - 1],
        arr[0, w // 2], arr[h - 1, w // 2],
        arr[h // 2, 0], arr[h // 2, w - 1],
    ], dtype=np.float32)
    bg = corners.mean(axis=0)

    # 与背景色的距离
    diff = arr.astype(np.float32) - bg
    dist = np.sqrt((diff ** 2).sum(axis=2))

    # 候选背景(接近背景色)
    candidate = dist < tol

    # BFS flood fill: 只保留与边缘连通的候选
    visited = np.zeros((h, w), dtype=bool)
    q = deque()

    # 种子: 四条边上的候选像素
    for x in range(w):
        for y in (0, h - 1):
            if candidate[y, x] and not visited[y, x]:
                visited[y, x] = True
                q.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if candidate[y, x] and not visited[y, x]:
                visited[y, x] = True
                q.append((y, x))

    while q:
        y, x = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and candidate[ny, nx] and not visited[ny, nx]:
                visited[ny, nx] = True
                q.append((ny, nx))

    return visited


def make_alpha(arr, bg_mask, soft=1.6):
    """
    背景 -> alpha 0, 前景 -> alpha 255。
    对边界用距离变换做羽化, 消除锯齿。
    """
    alpha = np.where(bg_mask, 0.0, 255.0).astype(np.float32)

    # 用高斯模糊对 alpha 边缘做 1px 级羽化
    a_img = Image.fromarray(alpha.astype(np.uint8), "L")
    # 只为平滑边缘: 先轻微模糊
    a_img = a_img.filter(ImageFilter.GaussianBlur(radius=0.8))
    alpha2 = np.asarray(a_img).astype(np.float32)

    # 拉伸对比度, 让核心仍是不透明
    alpha2 = np.clip((alpha2 - 40.0) * 255.0 / (255.0 - 40.0), 0, 255)
    return alpha2


def despill(arr, alpha):
    """半透明边缘去白晕: 用邻近前景色回填边缘像素"""
    rgb = arr.astype(np.float32).copy()
    a = alpha / 255.0
    edge = (a > 0.06) & (a < 0.94)

    if edge.any():
        # 计算"白度": 像素各通道都高 -> 是被白底污染的边缘
        mx = rgb.max(axis=2)
        mn = rgb.min(axis=2)
        sat = mx - mn
        whiteness = np.clip((mx - 190.0) / 65.0, 0, 1) * np.clip((34.0 - sat) / 34.0, 0, 1)
        whiteness = whiteness * edge.astype(np.float32)

        # 向该像素自身的最暗通道收缩, 去掉白色偏移
        target = np.repeat(mn[:, :, None], 3, axis=2)
        k = (whiteness * 0.88)[:, :, None]
        rgb = rgb * (1 - k) + target * k

    return rgb


def clean_specks(im, min_area=220, max_w_ratio=0.30):
    """
    清理零散小块: 保留最大连通块(主体), 丢弃面积过小或过扁的碎块
    (比如右侧鳍边残片、地面阴影条)
    """
    from PIL import ImageDraw

    a = np.asarray(im)[:, :, 3]
    mask = a > 40
    h, w = mask.shape

    labels = np.zeros((h, w), dtype=np.int32)
    cur = 0
    comps = []

    for y0 in range(h):
        for x0 in range(w):
            if mask[y0, x0] and labels[y0, x0] == 0:
                cur += 1
                q = deque([(y0, x0)])
                labels[y0, x0] = cur
                pts = []
                while q:
                    y, x = q.popleft()
                    pts.append((y, x))
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and labels[ny, nx] == 0:
                            labels[ny, nx] = cur
                            q.append((ny, nx))
                ys = [p[0] for p in pts]
                xs = [p[1] for p in pts]
                comps.append({
                    "id": cur, "area": len(pts),
                    "top": min(ys), "bottom": max(ys),
                    "left": min(xs), "right": max(xs),
                })

    if not comps:
        return im

    # 主体 = 面积最大的块
    main = max(comps, key=lambda c: c["area"])
    keep = {main["id"]}

    for c in comps:
        if c["id"] == main["id"]:
            continue
        bw = c["right"] - c["left"] + 1
        bh = c["bottom"] - c["top"] + 1
        # 保留真正有意义的块(面积够 & 不太扁)
        if c["area"] >= min_area and bh > 12 and bw < w * max_w_ratio:
            keep.add(c["id"])

    remove = np.isin(labels, list(set(c["id"] for c in comps) - keep))
    arr = np.asarray(im).copy()
    arr[remove, 3] = 0
    return Image.fromarray(arr, "RGBA")


def find_view_spans(arr, thr=215, min_count=12, min_gap=10, min_width=120):
    """按**列投影的空隙**找三个姿态各自的横向范围。

    ★★ 为什么不能按"三等分 + 内缩"切（2026-09-24 踩过的坑）：
       AI 生成的三视图里，角色**会跨过 1/3 格的分界线**。实测正面角色是
       x[623,1244]，而格边界在 640 —— 左缘跨过去 17px，再叠加 26px 内缩，
       ⇒ 帽檐与鳍的**左侧被切掉 43px**，左轮廓被切平（用户一眼看出来）。
       所以切分必须按"角色自己的范围"，而不是格边界。

    前景判据用 g < thr：能吃到帽檐/围巾的浅色，又不会把白底算进来
    （实测 thr=205/215 给出的三个段完全一致，段间空隙 ≥14px，很稳）。

    min_count: 一列至少这么多前景像素才算"属于角色"（滤掉水印/阴影噪点）
    min_gap  : 连续这么多列"空"才算段与段的分隔
    min_width: 段太窄就当噪声丢掉

    返回 [(x0, x1), ...]，按从左到右排序。
    """
    g = arr.mean(2)
    colsum = (g < thr).sum(0)
    w = len(colsum)

    spans = []
    s = 0
    run = 0
    for x in range(w):
        if colsum[x] < min_count:
            run += 1
        else:
            if run >= min_gap:
                # 刚走过一个有效空隙 ⇒ [s, x-run-1] 是一个姿态
                if x - run - s >= min_width:
                    spans.append((s, x - run - 1))
                s = x
            run = 0
    # 尾段
    if (run >= min_gap and w - run - s >= min_width) or (w - s >= min_width and run < min_gap):
        spans.append((s, w - run - 1))
    return spans


def main():
    if not os.path.exists(SRC):
        print("MISSING:", SRC)
        sys.exit(1)

    src = Image.open(SRC).convert("RGB")
    W, H = src.size
    print("source:", W, "x", H)

    # ---- 切分三个视图 ----------------------------------------------------
    # ★★ 2026-09-24 修正：改为"按角色自身的横向范围"切，不再按 1/3 格内缩。
    # ★★ 2026-09-24 修正：改为"按角色自身的横向范围"切，不再按 1/3 格内缩。
    #    PAD 必须为 0：实测角色左侧 x=598~622 这 24 列在 g<215 下**全 0**
    #    （只有 g<225 才有少量像素），那是地面投影的浅灰，不是角色本体。
    #    留 PAD 就会把这些阴影带进裁剪框，让内容框虚宽 15px、破坏左右对称。
    PAD = 0
    spans = find_view_spans(np.asarray(src).astype(np.float32))
    if len(spans) == 3:
        keys = ("side", "front", "back")
        views = {}
        for i, (k, (x0, x1)) in enumerate(zip(keys, spans)):
            lo = max(0, x0 - PAD)
            hi = min(W, x1 + 1 + PAD)
            # 相邻两段的外扩不能重叠（PAD>0 时才可能触发）
            if i > 0:
                lo = max(lo, (spans[i - 1][1] + 1 + x0) // 2)
            if i < len(spans) - 1:
                hi = min(hi, (x1 + 1 + spans[i + 1][0]) // 2)
            views[k] = (lo, hi)
        print("  按角色范围切分:", {k: v for k, v in views.items()},
              " 段宽:", [x1 - x0 for x0, x1 in spans])
    else:
        # 兜底：老的"格边界 + 内缩"（会切到跨格的角色，只在自动分段失败时用）
        third = W // 3
        inset = 26
        views = {
            "side":  (inset, third - inset),
            "front": (third + inset, third * 2 - inset),
            "back":  (third * 2 + inset, W - inset),
        }
        print("  !! 自动分段得到 %d 段（期望 3），回退到「格边界内缩 %d」" % (len(spans), inset))

    results = {}
    for name, (x0, x1) in views.items():
        crop = src.crop((x0, 0, x1, H))
        arr = np.asarray(crop).astype(np.float32)

        bg_mask = flood_bg_mask(arr, tol=30)
        alpha = make_alpha(arr, bg_mask)
        rgb = despill(arr, alpha)

        out = np.dstack([np.clip(rgb, 0, 255), alpha]).astype(np.uint8)
        im = Image.fromarray(out, "RGBA")
        im = clean_specks(im)

        # 裁掉四周全透明
        bbox = im.getbbox()
        if bbox:
            l, t, r, b = bbox
            l = max(0, l - 3); t = max(0, t - 3)
            r = min(im.width, r + 3); b = min(im.height, b + 3)
            im = im.crop((l, t, r, b))

        results[name] = im
        print(f"  {name}: {im.width}x{im.height}")

    # ---- 三视图对齐: 以"脚底"为基准线, 统一画布尺寸 ----
    max_h = max(im.height for im in results.values())
    max_w = max(im.width for im in results.values())
    canvas_w = max_w + 20
    canvas_h = max_h + 20

    for name, im in results.items():
        canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        # 水平居中, 垂直贴底
        px = (canvas_w - im.width) // 2
        py = canvas_h - im.height - 6
        canvas.alpha_composite(im, (px, py))
        canvas.save(os.path.join(OUT, f"{name}.png"))

        hd = canvas.resize((canvas_w * 2, canvas_h * 2), Image.LANCZOS)
        hd.save(os.path.join(OUT, f"{name}_hd.png"))
        print(f"  saved {name}.png  {canvas_w}x{canvas_h}")

    # 头部特写(从前视图上半部取)
    f = Image.open(os.path.join(OUT, "front.png"))
    head = f.crop((0, 0, f.width, int(f.height * 0.55)))
    bbox = head.getbbox()
    if bbox:
        head = head.crop(bbox)
    pad = Image.new("RGBA", (head.width + 16, head.height + 16), (0, 0, 0, 0))
    pad.alpha_composite(head, (8, 8))
    pad.save(os.path.join(OUT, "head.png"))
    pad.resize((pad.width * 2, pad.height * 2), Image.LANCZOS).save(
        os.path.join(OUT, "head_hd.png"))
    print(f"  head: {pad.width}x{pad.height}")

    print("DONE ->", OUT)


if __name__ == "__main__":
    main()
