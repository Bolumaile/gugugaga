# -*- coding: utf-8 -*-
"""
部件抠图 v3

三种 key:
  flood —— 从四边 flood fill 判背景 (角色内部有亮色区域的部件用)
  lum   —— 只按亮度: 明显暗于背景 → 内容 (深色线条/黑色部件)
  sat   —— 只按饱和度: 明显饱和于背景 → 内容 (橙色脚掌等彩色部件)

共通后处理:
  erode   向内收 1~3px, 切掉 AI 出图自带的"亮边/白边"光晕
  feather 高斯羽化, 得到自然软边
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from PIL import Image, ImageFilter
from collections import deque

from parts_spec import PARTS, MIRROR, src_path, out_path, PARTS_DIR


# ---------------------------------------------------------------- 基础
def _detect_period(lum):
    h, w = lum.shape
    cand = []
    for y in (2, 3, 5):
        if y >= h:
            continue
        d = np.abs(np.diff(lum[y, :]))
        edges = np.where(d > 4)[0]
        if len(edges) > 6:
            gaps = np.diff(edges)
            gaps = gaps[(gaps >= 3) & (gaps <= 64)]
            if len(gaps):
                cand.append(int(np.median(gaps)))
    return max(4, min(64, int(np.median(cand)))) if cand else 8


def _border_median(arr):
    k = 20
    px = np.concatenate([
        arr[:k, :].reshape(-1, 3), arr[-k:, :].reshape(-1, 3),
        arr[:, :k].reshape(-1, 3), arr[:, -k:].reshape(-1, 3)], axis=0)
    return np.median(px, axis=0)


def _flood(cand, h, w):
    m = np.zeros((h, w), dtype=bool)
    q = deque()
    for x in range(w):
        for y in (0, h - 1):
            if cand[y, x] and not m[y, x]:
                m[y, x] = True; q.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if cand[y, x] and not m[y, x]:
                m[y, x] = True; q.append((y, x))
    while q:
        y, x = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and cand[ny, nx] and not m[ny, nx]:
                m[ny, nx] = True; q.append((ny, nx))
    return m


def _fill_holes(a):
    trans = a < 0.5
    reach = _flood(trans, *a.shape)
    holes = trans & ~reach
    if not holes.any():
        return a
    out = a.copy()
    out[holes] = 1.0
    return out


def _morph(a, op, k):
    """op: 'max' 膨胀 / 'min' 腐蚀 ; k 半径(px)"""
    m = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8), "L")
    size = k * 2 + 1
    m = m.filter(ImageFilter.MaxFilter(size) if op == "max" else ImageFilter.MinFilter(size))
    return np.asarray(m).astype(np.float32) / 255.0


# ---------------------------------------------------------------- alpha
def make_alpha(arr, mode="flood", hi_lum=210, hi_sat=10, period=False,
               max_range=52, floor_off=28, ramp=84,
               sat_off=10, sat_ramp=26, close_px=0):
    h, w, _ = arr.shape
    lum = arr.mean(axis=2)
    sat = arr.max(axis=2) - arr.min(axis=2)
    bg = _border_median(arr)
    bg_lum = float(bg.mean())
    bg_sat = float(bg.max() - bg.min())

    a_lum = np.clip((bg_lum - lum - floor_off) / max(1.0, ramp), 0, 1)
    a_sat = np.clip((sat - bg_sat - sat_off) / max(1.0, sat_ramp), 0, 1)

    if mode == "lum":
        alpha = a_lum
    elif mode == "sat":
        alpha = a_sat
    else:
        cand = (lum > hi_lum) & (sat < hi_sat)
        if period:
            p = _detect_period(lum)
            k = int(max(5, min(31, round(p * 1.5))))
            if k % 2 == 0:
                k += 1
            L = Image.fromarray(np.clip(lum, 0, 255).astype(np.uint8), "L")
            rng = (np.asarray(L.filter(ImageFilter.MaxFilter(k))).astype(np.float32)
                   - np.asarray(L.filter(ImageFilter.MinFilter(k))).astype(np.float32))
            cand &= (rng <= max_range)
        bgm = _flood(cand, h, w)
        # 膨胀背景: 吃掉紧贴角色的棋盘残余
        grown = _morph(bgm.astype(np.float32), "max", 2) > 0.5
        bgm = bgm | (grown & (lum > bg_lum - 16) & (sat < bg_sat + 20))

        alpha = np.where(bgm, 0.0, 1.0).astype(np.float32)
        # 过渡带: 用颜色内容度压暗, 消光晕
        ring = (_morph(bgm.astype(np.float32), "max", 5) > 0.5) & ~bgm
        alpha[ring] = np.minimum(alpha[ring], np.maximum(np.maximum(a_lum, a_sat)[ring], 0.10))
        alpha = _fill_holes(alpha)
        if close_px > 0:
            alpha = _morph_fast(_morph_fast(alpha, "max", close_px), "min", close_px)
            alpha = _fill_holes(alpha)

    return np.clip(alpha, 0, 1)


def cut(img, erode=2, feather=1.4, **kw):
    arr = np.asarray(img.convert("RGB")).astype(np.float32)
    alpha = make_alpha(arr, **kw)
    if erode > 0:
        alpha = _morph(alpha, "min", erode)
    if feather > 0:
        m = Image.fromarray((alpha * 255).astype(np.uint8), "L").filter(
            ImageFilter.GaussianBlur(feather))
        a = np.asarray(m).astype(np.float32) / 255.0
        alpha = np.clip((a - 0.14) / 0.86, 0, 1)
    return Image.fromarray(
        np.dstack([np.clip(arr, 0, 255), (alpha * 255).astype(np.uint8)]).astype(np.uint8),
        "RGBA")


# ---------------------------------------------------------------- 后处理
def trim(im, pad=0):
    a = np.asarray(im)[:, :, 3]
    ys, xs = np.where(a > 10)
    if len(ys) == 0:
        return im, (0, 0)
    x0, y0 = max(0, int(xs.min()) - pad), max(0, int(ys.min()) - pad)
    x1, y1 = min(im.width, int(xs.max()) + 1 + pad), min(im.height, int(ys.max()) + 1 + pad)
    return im.crop((x0, y0, x1, y1)), (x0, y0)


def drop_specks(im, min_area=900, keep_ratio=0.02, ds=6):
    arr = np.asarray(im).copy()
    a = arr[:, :, 3] > 90
    ys, xs = np.where(a)
    if len(ys) == 0:
        return im
    y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
    sub = a[y0:y1, x0:x1]
    sh, sw = sub.shape
    hs, ws = sh // ds, sw // ds
    if hs < 2 or ws < 2:
        return im
    small = sub[:hs * ds, :ws * ds].reshape(hs, ds, ws, ds).any(axis=(1, 3))
    lab = np.zeros((hs, ws), np.int32)
    comps, cur = [], 0
    for yy in range(hs):
        for xx in range(ws):
            if small[yy, xx] and lab[yy, xx] == 0:
                cur += 1
                lab[yy, xx] = cur
                q = deque([(yy, xx)]); n = 0
                while q:
                    cy, cx = q.popleft(); n += 1
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < hs and 0 <= nx < ws and small[ny, nx] and lab[ny, nx] == 0:
                            lab[ny, nx] = cur; q.append((ny, nx))
                comps.append((cur, n))
    if len(comps) < 2:
        return im
    main = max(c for _, c in comps)
    thr = max(min_area / float(ds * ds), main * keep_ratio)
    keep = {i for i, c in comps if c >= thr}
    full = np.repeat(np.repeat(lab, ds, axis=0), ds, axis=1)
    canvas = np.zeros_like(sub)
    canvas[:full.shape[0], :full.shape[1]] = np.isin(full, list(keep))
    arr[y0:y1, x0:x1][~canvas, 3] = 0
    return Image.fromarray(arr, "RGBA")


def _morph_fast(a, op, k):
    """大半径形态学: 降采样后做, 快很多(掩膜用途足够)"""
    if k <= 4:
        return _morph(a, op, k)
    ds = 4
    h, w = a.shape
    im = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8), "L")
    small = im.resize((max(2, w // ds), max(2, h // ds)), Image.BILINEAR)
    kk = max(1, int(round(k / float(ds))))
    size = kk * 2 + 1
    small = small.filter(ImageFilter.MaxFilter(size) if op == "max"
                         else ImageFilter.MinFilter(size))
    back = small.resize((w, h), Image.BILINEAR)
    return np.asarray(back).astype(np.float32) / 255.0


def process(key):
    cfg = dict(PARTS[key])
    f = cfg.pop("file")
    keep_small = cfg.pop("keep_small", True)
    if cfg.get("close_px", 0) > 4:
        cfg["close_px"] = cfg["close_px"]  # 由 _morph_fast 处理
    out = cut(Image.open(src_path(key)).convert("RGB"), **cfg)
    out = drop_specks(out, min_area=400 if keep_small else 900,
                      keep_ratio=0.02 if keep_small else 0.04)
    t, off = trim(out)
    return t, off


def main():
    os.makedirs(PARTS_DIR, exist_ok=True)
    print("=" * 82)
    print("部件抠图 v3 → layers/parts/")
    print("=" * 82)
    for key in PARTS:
        if not os.path.exists(src_path(key)):
            print("  %-10s  !! 源文件缺失" % key)
            continue
        out, off = process(key)
        out.save(out_path(key))
        a = np.asarray(out)[:, :, 3]
        print("  %-10s %-8s %-7s → %4dx%-4d  原画布偏移(%d,%d)"
              % (key, PARTS[key]["file"], PARTS[key].get("mode", "flood"),
                 out.width, out.height, off[0], off[1]))
    for s, d in MIRROR.items():
        p = out_path(s)
        if os.path.exists(p):
            Image.open(p).convert("RGBA").transpose(Image.FLIP_LEFT_RIGHT)\
                 .save(out_path(d))
            print("  %-10s ← 镜像自 %s" % (d, s))
    print()
    print("输出:", PARTS_DIR)


if __name__ == "__main__":
    main()
