# -*- coding: utf-8 -*-
"""诊断 + 验证：清除 assets/front.png 底部残留白背景带。

现象：body 图层底部约 15px、横跨全宽、RGB(≈228,228,225) 的近白条，
渲染后是"脚下一条白条"，每帧都在。

根因：三视图抠图时角色下方的亮底没被 flood-fill 吃掉（近白与角色白肚皮难分），
留下一片 alpha=255 的假前景。

判据为什么不能只看颜色：角色自己的白肚皮、围巾、帽子毛球同样是近白近中性。
区别在**连通性 + 位置**：
  残留背景带 → 沿着内容框**底边**连成一片；
  白肚皮/围巾/毛球 → 被其它材质包住，不连到内容框底边。
所以：只在内容框下半部、从**底边**做 flood fill。
"""
import os
import sys
from collections import deque

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "assets", "front.png")
OUT = os.path.join(ROOT, "rig", "_check")

# 判据参数
LUM_T = 196      # 亮度下限（白肚皮 L≈218 也会进候选，靠连通性区分）
SAT_T = 30       # 饱和度上限
Y_FROM = 0.88    # 只在内容框 88% 以下找（背景带只在最底部）


def flood(mask, seed):
    h, w = mask.shape
    out = np.zeros_like(mask)
    q = deque()
    ys, xs = np.nonzero(seed & mask)
    for y, x in zip(ys.tolist(), xs.tolist()):
        if not out[y, x]:
            out[y, x] = True
            q.append((y, x))
    while q:
        y, x = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not out[ny, nx]:
                out[ny, nx] = True
                q.append((ny, nx))
    return out


def find_band(a):
    """返回"底部残留背景带"的布尔掩码"""
    h, w = a.shape[:2]
    al = a[..., 3]
    L = 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]
    sat = a[..., :3].max(2) - a[..., :3].min(2)
    ys, xs = np.nonzero(al > 60)
    x0, y0, x1, y1 = xs.min(), ys.min(), xs.max(), ys.max()
    cand = (al > 100) & (L > LUM_T) & (sat < SAT_T)
    lo = y0 + int(Y_FROM * (y1 - y0 + 1))
    win = np.zeros((h, w), bool)
    win[lo:y1 + 1, x0:x1 + 1] = True
    cand &= win
    seed = np.zeros((h, w), bool)
    seed[y1, x0:x1 + 1] = True                 # 内容框底边
    seed[lo:y1 + 1, x0] = True                 # 左缘
    seed[lo:y1 + 1, x1] = True                 # 右缘
    return flood(cand, seed), (x0, y0, x1, y1)


def main():
    im = Image.open(SRC).convert("RGBA")
    a = np.array(im).astype(np.float32)
    band, (x0, y0, x1, y1) = find_band(a)
    print("内容框 [%d,%d,%d,%d]" % (x0, y0, x1, y1))
    print("检出的底部残留背景带: %d px (占画布 %.2f%%)" % (int(band.sum()), 100 * band.mean()))
    if band.sum() == 0:
        print("没检出，检查判据")
        return
    ys, xs = np.nonzero(band)
    print("  bbox x[%d,%d] y[%d,%d]" % (xs.min(), xs.max(), ys.min(), ys.max()))

    # 白肚皮 / 围巾 / 毛球 探针：必须**不在**带里
    probes = [("白肚皮", 0.47, 0.72), ("围巾", 0.40, 0.62), ("帽顶毛球", 0.50, 0.045),
              ("白肚皮偏下", 0.47, 0.86)]
    for name, fx, fy in probes:
        py = y0 + int(fy * (y1 - y0 + 1))
        px = x0 + int(fx * (x1 - x0 + 1))
        print("  探针 %-10s (%4d,%4d) 在带里? %s" % (name, px, py, bool(band[py, px])))

    fixed = a.copy()
    fixed[..., 3][band] = 0.0
    fimg = Image.fromarray(np.clip(fixed, 0, 255).astype(np.uint8), "RGBA")

    # 底部对照图
    cb = 200
    c0 = im.crop((x0, y1 - cb, x1 + 1, y1 + 1))
    c1 = fimg.crop((x0, y1 - cb, x1 + 1, y1 + 1))
    z = 2
    cb2 = c0.resize((c0.width * z, cb * z), Image.LANCZOS)
    cc2 = c1.resize((c1.width * z, cb * z), Image.LANCZOS)
    pad = 8
    sheet = Image.new("RGB", (cb2.width + pad * 2, cb2.height * 2 + pad * 3 + 20), (255, 0, 255))
    d = ImageDraw.Draw(sheet)
    d.text((pad, 3), "原图底部（注意白带）", fill=(0, 0, 0))
    sheet.paste(cb2, (pad, pad + 14), cb2)
    d.text((pad, pad * 2 + cb2.height + 16), "清除后", fill=(0, 0, 0))
    sheet.paste(cc2, (pad, pad * 2 + cb2.height + 28), cc2)
    p = os.path.join(OUT, "_bgband_fix.png")
    sheet.save(p)
    print("\n->", p, sheet.size)


if __name__ == "__main__":
    main()
