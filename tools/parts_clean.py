# -*- coding: utf-8 -*-
"""
部件净化 —— 把"为了分层动画必须去掉的烘焙内容"从部件里抹掉

要处理两处:
  body  底部烘焙了两只黄脚 → 抹掉(否则和独立脚图层重影, 也无法交替迈步)
  head  脸部烘焙了眼睛和嘴 → 抹掉(否则眨眼/换表情时旧五官还留在脸上)

抹除后的小洞用**扩散填充**(拉普拉斯式)补上邻近材质, 不是简单涂白。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from PIL import Image, ImageFilter

from parts_spec import PARTS_DIR

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
READY = os.path.join(ROOT, "layers", "ready")


# ---------------------------------------------------------------- 扩散填充
def diffuse_fill(rgb, hole, source=None, radius=42, iters=40):
    """
    归一化卷积填充(normalized convolution):
      只让 source 里的像素参与"平均", 因此不会把周围的头发/深色拉进洞里。
      每轮把已填好的像素并入 source, 于是颜色从边界逐轮向内推进。

    rgb    原始颜色
    hole   待填区域 (bool)
    source 可用作"颜料来源"的区域 (bool), 默认 = ~hole
    """
    h, w, _ = rgb.shape
    if not hole.any():
        return rgb
    if source is None:
        source = ~hole
    wmap = (source & ~hole).astype(np.float32)
    if wmap.sum() < 10:
        return rgb
    col = rgb * wmap[:, :, None]
    out = rgb.copy()

    for _ in range(iters):
        if wmap[hole].min() > 0:
            break
        bc = np.asarray(Image.fromarray(
            np.clip(col, 0, 255).astype(np.uint8), "RGB")
            .filter(ImageFilter.GaussianBlur(radius))).astype(np.float32)
        bw = np.asarray(Image.fromarray(
            (np.clip(wmap, 0, 1) * 255).astype(np.uint8), "L")
            .filter(ImageFilter.GaussianBlur(radius))).astype(np.float32) / 255.0
        est = bc / np.maximum(bw, 1e-5)[:, :, None]
        got = hole & (bw > 0.02)
        out[got] = est[got]
        col[got] = out[got]
        wmap[got] = 1.0

    # 剩余的孤立小片用均值兜底
    rest = hole & (wmap < 0.5)
    if rest.any():
        out[rest] = rgb[source].mean(axis=0) if source.any() else 200
    return out


def skin_mask(im):
    """脸部的肤色区域(用于限制填充来源, 避免把头发拉进来)"""
    a = np.asarray(im).astype(np.float32)
    rgb, al = a[:, :, :3], a[:, :, 3]
    lum = rgb.mean(axis=2)
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    m = (al > 60) & (lum > 185) & (sat > 6) & (rgb[:, :, 0] >= rgb[:, :, 2])
    # 只取最大连通块, 去掉散点
    return _largest_blob(m)


def _largest_blob(m):
    h, w = m.shape
    ds = 4
    hs, ws = h // ds, w // ds
    if hs < 2 or ws < 2:
        return m
    small = m[:hs * ds, :ws * ds].reshape(hs, ds, ws, ds).any(axis=(1, 3))
    from collections import deque as _dq
    lab = np.zeros((hs, ws), np.int32)
    best, best_n, cur = 0, 0, 0
    for yy in range(hs):
        for xx in range(ws):
            if small[yy, xx] and lab[yy, xx] == 0:
                cur += 1
                lab[yy, xx] = cur
                q = _dq([(yy, xx)]); n = 0
                while q:
                    cy, cx = q.popleft(); n += 1
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < hs and 0 <= nx < ws and small[ny, nx] and lab[ny, nx] == 0:
                            lab[ny, nx] = cur; q.append((ny, nx))
                if n > best_n:
                    best_n, best = n, cur
    full = np.repeat(np.repeat(lab, ds, axis=0), ds, axis=1)
    out = np.zeros((h, w), bool)
    out[:full.shape[0], :full.shape[1]] = (full == best)
    return out


# ---------------------------------------------------------------- 检测要抹的区域
def _box(h, w, b):
    m = np.zeros((h, w), bool)
    x0, y0, x1, y1 = (int(w * b[0]), int(h * b[1]), int(w * b[2]), int(h * b[3]))
    m[y0:y1, x0:x1] = True
    return m


def _ellipse(h, w, box, pad=0):
    x0, y0, x1, y1 = box
    x0 -= pad; y0 -= pad; x1 += pad; y1 += pad
    x0 = max(0, x0); y0 = max(0, y0); x1 = min(w, x1); y1 = min(h, y1)
    if x1 <= x0 or y1 <= y0:
        return np.zeros((h, w), bool)
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    rx, ry = max(1.0, (x1 - x0) / 2.0), max(1.0, (y1 - y0) / 2.0)
    yy, xx = np.mgrid[0:h, 0:w]
    return (((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2) <= 1.0


def foot_holes(im):
    """body 是否烘焙了脚: 高饱和暖色像素(经检测本角色的 body 没有脚, 保留作通用判断)"""
    a = np.asarray(im).astype(np.float32)
    rgb, al = a[:, :, :3], a[:, :, 3]
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    lum = rgb.mean(axis=2)
    yellow = (sat > 55) & (rgb[:, :, 0] > 140) & (rgb[:, :, 2] < 160) & (lum > 90) & (al > 60)
    h = im.height
    m = np.zeros((h, im.width), bool)
    m[int(h * 0.65):] = True
    return yellow & m


# 脸部五官抹除区(椭圆, 按头部部件实测比例 x0,y0,x1,y1)
#   左眼 / 右眼 / 嘴 —— 两个眼睛之间留出鼻梁皮肤不抹
FACE_FEATURES = [
    (0.222, 0.532, 0.452, 0.782),
    (0.518, 0.532, 0.768, 0.782),
    (0.448, 0.790, 0.552, 0.855),
]


def face_feature_holes(im):
    """脸上的眼睛和嘴 —— 用椭圆抹除, 保留鼻梁/腮红/额头"""
    h, w = im.height, im.width
    al = np.asarray(im)[:, :, 3]
    out = np.zeros((h, w), bool)
    for b in FACE_FEATURES:
        box = (int(w * b[0]), int(h * b[1]), int(w * b[2]), int(h * b[3]))
        out |= _ellipse(h, w, box, pad=10)
    return out & (al > 60)


def run(key):
    src = os.path.join(PARTS_DIR, key + ".png")
    if not os.path.exists(src):
        print("  跳过(不存在):", key)
        return None
    im = Image.open(src).convert("RGBA")
    a = np.asarray(im).astype(np.float32)
    rgb = a[:, :, :3].copy()
    al = a[:, :, 3]

    if key == "body":
        hole = foot_holes(im)
        src = None
    elif key == "head":
        hole = face_feature_holes(im)
        src = skin_mask(im)          # 只允许用脸上的皮肤色去填, 不拉头发
    else:
        return im

    ys, xs = np.where(hole)
    if len(ys) == 0:
        print("  %-6s 未检测到需要抹除的内容" % key)
        return im
    print("  %-6s 抹除区域 %d px, bbox x %d..%d y %d..%d"
          % (key, hole.sum(), xs.min(), xs.max(), ys.min(), ys.max()))

    # 抹除区域适当外扩, 保证边缘不留残色
    hm = Image.fromarray((hole * 255).astype(np.uint8), "L")
    hm = hm.filter(ImageFilter.MaxFilter(9))
    hole = np.asarray(hm) > 127

    filled = diffuse_fill(rgb, hole, source=src, radius=16, iters=160)
    # 边缘融合: 半径大一点, 让补出来的皮肤和周围自然过渡
    soft = np.asarray(Image.fromarray((hole * 255).astype(np.uint8), "L")
                      .filter(ImageFilter.GaussianBlur(9.0))).astype(np.float32) / 255.0
    soft = soft[:, :, None]
    rgb2 = rgb * (1 - soft) + filled * soft

    out = np.dstack([np.clip(rgb2, 0, 255), al]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def main():
    os.makedirs(READY, exist_ok=True)
    print("=" * 74)
    print("部件净化 → layers/ready/")
    print("=" * 74)
    keys = [f[:-4] for f in sorted(os.listdir(PARTS_DIR)) if f.endswith(".png")]
    for k in keys:
        out = run(k)
        if out is None:
            continue
        out.save(os.path.join(READY, k + ".png"))
        print("  %-10s → ready/%s.png  %dx%d" % (k, k, out.width, out.height))
    print()
    print("输出:", READY)


if __name__ == "__main__":
    main()
