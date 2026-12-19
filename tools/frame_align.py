# -*- coding: utf-8 -*-
"""
帧对齐与归一化 —— 帧动画的关键环节

AI 逐帧生成时, 每帧的角色尺寸/位置会有偏差, 直接连播会"抖"。
本模块自动把每帧对齐到统一规格:
  1. 抠掉背景, 得到透明帧
  2. 检测角色的实际包围盒
  3. 按"高度归一 + 地平线对齐 + 水平居中"重排到统一画布
  4. 可选: 用第一帧作为基准, 后续帧做亚像素级对齐微调
"""
import os

import numpy as np
from PIL import Image, ImageFilter
from collections import deque


# ---------------------------------------------------------------- 抠背景
def _corner_bg(arr, k=14):
    """四角小块的均值色 —— 用于判断背景类型"""
    h, w, _ = arr.shape
    blocks = [
        arr[:k, :k], arr[:k, -k:], arr[-k:, :k], arr[-k:, -k:],
    ]
    return np.concatenate([b.reshape(-1, 3) for b in blocks], axis=0)


def is_checkerboard(arr, thresh=0.30):
    """
    判断背景是否为"棋盘格"(AI 模拟透明的常见画法)。
    特征: 四角区域存在两簇明显不同的灰度, 且都接近白/灰。
    """
    px = _corner_bg(arr).astype(np.float32)
    lum = px.mean(axis=1)
    sat = px.max(axis=1) - px.min(axis=1)
    if lum.mean() < 150:              # 太暗, 不像棋盘格背景
        return False
    if sat.mean() > 26:               # 有色, 不像灰白棋盘格
        return False
    # 看亮度分布是否"双峰"(两种灰)
    lo = (lum < lum.mean()).sum() / len(lum)
    hi = 1 - lo
    spread = lum.max() - lum.min()
    # 两簇都占一定比例 + 有明显亮度差 → 棋盘格
    return (0.18 < lo < 0.82) and spread > 14


def checker_bg_mask(arr, tol=34):
    """
    棋盘格背景抠图 (v2: 利用周期性, 避免误伤角色的白色毛绒)

    棋盘格的关键特征: 亮度沿横/纵方向呈**规则周期跳变**(如每 12px 一换)。
    角色的白色毛绒是连续大块, 不呈现这种周期。
    做法:
      1. 检测背景格周期
      2. 逐像素判断"是否属于棋盘格图案"(该点所在小方格的平均亮度是否接近两种格色之一)
      3. 从四边 flood fill, 只吃与边缘连通的
    """
    h, w, _ = arr.shape
    lum = arr.mean(axis=2)
    sat = arr.max(axis=2) - arr.min(axis=2)

    # --- 1. 估计格子周期(在顶部/底部背景行上找亮度跳变)---
    period = 12
    try:
        probe = lum[3, :]
        d = np.abs(np.diff(probe))
        edges = np.where(d > 6)[0]
        if len(edges) > 4:
            gaps = np.diff(edges)
            gaps = gaps[gaps > 3]
            if len(gaps):
                period = int(np.median(gaps))
                period = max(4, min(64, period))
    except Exception:
        pass

    # --- 2. 背景格色(两种灰)---
    corners = np.concatenate([
        arr[:6, :6].reshape(-1, 3), arr[:6, -6:].reshape(-1, 3),
        arr[-6:, :6].reshape(-1, 3), arr[-6:, -6:].reshape(-1, 3),
    ], axis=0).astype(np.float32)
    lum_c = corners.mean(axis=1)
    lo_col = float(np.percentile(lum_c, 20))
    hi_col = float(np.percentile(lum_c, 80))

    # --- 3. 候选: 低饱和 + 亮度接近两种格色之一 + 处于背景网格相位 ---
    close_lo = np.abs(lum - lo_col) < 9
    close_hi = np.abs(lum - hi_col) < 9
    is_gray = sat < 26
    candidate = (close_lo | close_hi) & is_gray & (lum > 190)

    # 周期性验证: 背景区域应呈现左右/上下交替
    # (用行列灰度的局部方差判断: 棋盘格区域在 period 尺度上有高频变化)
    valid = np.zeros((h, w), dtype=bool)
    step = max(2, period // 2)
    for y0 in range(0, h, step):
        for x0 in range(0, w, step):
            y1 = min(h, y0 + period * 2)
            x1 = min(w, x0 + period * 2)
            patch = lum[y0:y1, x0:x1]
            if patch.size == 0:
                continue
            if patch.std() > 3.0 and candidate[y0:y1, x0:x1].mean() > 0.55:
                valid[y0:y1, x0:x1] = True

    seed = candidate & valid

    # --- 4. flood fill: 只删与边缘连通的 ---
    visited = np.zeros((h, w), dtype=bool)
    q = deque()
    for x in range(w):
        for y in (0, h - 1):
            if seed[y, x] and not visited[y, x]:
                visited[y, x] = True
                q.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if seed[y, x] and not visited[y, x]:
                visited[y, x] = True
                q.append((y, x))
    while q:
        y, x = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and seed[ny, nx] and not visited[ny, nx]:
                visited[ny, nx] = True
                q.append((ny, nx))
    return visited


def flood_bg_mask(arr, tol=30):
    """从四边 flood fill 判定连通背景(与 prepare_assets.py 同法)"""
    h, w, _ = arr.shape
    corners = np.array([
        arr[0, 0], arr[0, w - 1], arr[h - 1, 0], arr[h - 1, w - 1],
        arr[0, w // 2], arr[h - 1, w // 2],
        arr[h // 2, 0], arr[h // 2, w - 1],
    ], dtype=np.float32)
    bg = corners.mean(axis=0)
    dist = np.sqrt(((arr.astype(np.float32) - bg) ** 2).sum(axis=2))
    candidate = dist < tol

    visited = np.zeros((h, w), dtype=bool)
    q = deque()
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


def cutout(img, tol=30, feather=True):
    """自动识别背景类型(白底/棋盘格) → 透明 RGBA"""
    arr = np.asarray(img.convert("RGB")).astype(np.float32)

    if is_checkerboard(arr):
        bg = checker_bg_mask(arr)
        bg_type = "棋盘格"
    else:
        bg = flood_bg_mask(arr, tol)
        bg_type = "纯色"

    alpha = np.where(bg, 0.0, 255.0).astype(np.float32)
    if feather:
        a = Image.fromarray(alpha.astype(np.uint8), "L")
        a = a.filter(ImageFilter.GaussianBlur(radius=0.9))
        alpha = np.asarray(a).astype(np.float32)
        alpha = np.clip((alpha - 42.0) * 255.0 / (255.0 - 42.0), 0, 255)

    # 去白晕(仅对亮色边缘; 棋盘格背景残留的是灰, 一并处理)
    rgb = arr.copy()
    a_n = alpha / 255.0
    edge = (a_n > 0.06) & (a_n < 0.94)
    if edge.any():
        mx = rgb.max(axis=2)
        mn = rgb.min(axis=2)
        wh = np.clip((mx - 185.0) / 70.0, 0, 1) * np.clip((36.0 - (mx - mn)) / 36.0, 0, 1)
        wh = (wh * edge.astype(np.float32))[:, :, None]
        rgb = rgb * (1 - wh * 0.85) + np.repeat(mn[:, :, None], 3, axis=2) * (wh * 0.85)

    out = np.dstack([np.clip(rgb, 0, 255), alpha]).astype(np.uint8)
    im = Image.fromarray(out, "RGBA")
    im.info["bg_type"] = bg_type
    return im


def keep_main_blob(im, min_area=180):
    """只保留最大连通块 + 有意义的小块, 去掉碎点"""
    a = np.asarray(im)[:, :, 3]
    mask = a > 40
    h, w = mask.shape
    labels = np.zeros((h, w), np.int32)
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
                comps.append({"id": cur, "area": len(pts),
                              "top": min(ys), "bottom": max(ys),
                              "left": min(xs), "right": max(xs)})
    if not comps:
        return im
    main = max(comps, key=lambda c: c["area"])
    keep = {main["id"]}
    for c in comps:
        bw = c["right"] - c["left"] + 1
        bh = c["bottom"] - c["top"] + 1
        if c["area"] >= min_area and bh > 10 and bw < w * 0.35:
            keep.add(c["id"])
    drop = np.isin(labels, list({c["id"] for c in comps} - keep))
    arr = np.asarray(im).copy()
    arr[drop, 3] = 0
    return Image.fromarray(arr, "RGBA")


def content_bbox(im, alpha_thresh=30):
    """角色实际内容的包围盒"""
    a = np.asarray(im)[:, :, 3]
    ys, xs = np.where(a > alpha_thresh)
    if len(ys) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


# ---------------------------------------------------------------- 归一化
class FrameNormalizer:
    """
    把一组帧对齐到统一规格。
    基准: 第 1 帧(或指定的基准帧)。
    对齐规则: 高度缩放一致 + 脚底(底边)对齐 + 水平中心对齐。
    """

    def __init__(self, target_h=760, canvas_w=460, canvas_h=820,
                 foot_margin=18, head_room=42):
        self.target_h = target_h        # 角色统一高度
        self.canvas_w = canvas_w
        self.canvas_h = canvas_h
        self.foot_margin = foot_margin  # 脚底距画布底边
        self.head_room = head_room      # 备用留白(未直接用, 保留参数)

    def normalize(self, frames, verbose=True):
        """frames: [PIL.Image(RGBA)] → [PIL.Image(RGBA)] 统一规格"""
        out = []
        for i, f in enumerate(frames):
            bb = content_bbox(f)
            if bb is None:
                out.append(Image.new("RGBA", (self.canvas_w, self.canvas_h),
                                     (0, 0, 0, 0)))
                continue
            x0, y0, x1, y1 = bb
            ch = y1 - y0
            cw = x1 - x0
            # 按高度归一化
            scale = self.target_h / float(ch)
            nw = max(1, int(round(cw * scale)))
            nh = self.target_h

            # 若宽度超限, 改为按宽度约束(避免裁掉)
            if nw > self.canvas_w - 12:
                scale = (self.canvas_w - 12) / float(cw)
                nw = self.canvas_w - 12
                nh = max(1, int(round(ch * scale)))

            crop = f.crop(bb)
            scaled = crop.resize((nw, nh), Image.LANCZOS)

            canvas = Image.new("RGBA", (self.canvas_w, self.canvas_h),
                               (0, 0, 0, 0))
            px = (self.canvas_w - nw) // 2
            py = self.canvas_h - self.foot_margin - nh
            canvas.alpha_composite(scaled, (max(0, px), max(0, py)))
            out.append(canvas)
            if verbose:
                print("    frame %2d: bbox=%dx%d scale=%.3f -> %dx%d @ (%d,%d)"
                      % (i, cw, ch, scale, nw, nh, px, py))
        return out


def load_and_prepare(path, tol=30):
    """读入一张生成图 → 抠背景 → 清理碎块"""
    im = Image.open(path).convert("RGB")
    cut = cutout(im, tol=tol)
    return keep_main_blob(cut)


def make_sheet(frames, path, cols=6, bg=(246, 244, 248, 255)):
    """把帧拼成对照图"""
    if not frames:
        return
    fw, fh = frames[0].size
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGBA", (fw * cols, fh * rows), bg)
    for i, f in enumerate(frames):
        r, c = divmod(i, cols)
        sheet.alpha_composite(f, (c * fw, r * fh))
    scale = min(1.0, 1500.0 / max(1, sheet.width))
    if scale < 1.0:
        sheet = sheet.resize((int(sheet.width * scale), int(sheet.height * scale)),
                             Image.LANCZOS)
    sheet.save(path)
    print("  对照图:", path)


if __name__ == "__main__":
    import sys
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    testdir = os.path.join(base, "frames", "test")
    if os.path.isdir(testdir):
        files = sorted(f for f in os.listdir(testdir) if f.lower().endswith(".png"))
        print("测试帧对齐, 共", len(files), "帧")
        frames = []
        for f in files:
            p = os.path.join(testdir, f)
            frames.append(load_and_prepare(p))
            print("  载入", f[:40])
        norm = FrameNormalizer()
        frames = norm.normalize(frames)
        make_sheet(frames, os.path.join(base, "frames", "_aligned.png"),
                   cols=len(frames))
