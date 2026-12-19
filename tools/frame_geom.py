# -*- coding: utf-8 -*-
"""测量 frames/ 下各表情帧的几何，与 assets/front.png 对比。

只回答一个问题：**这些帧能不能通过相似变换（等比缩放+平移）对齐到 front.png。**
判据：内容框的"宽/高比"是否一致。
  一致 -> 只需要一个 scale + translate，对齐可靠；
  不一致 -> 帧被非等比拉伸过（AI 出的图常见），必须逐区域解变换。
"""
import os
import sys
import glob

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def content_box(im, thr=128):
    a = np.array(im.convert("RGBA"))[..., 3]
    ys, xs = np.nonzero(a > thr)
    if len(ys) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def dark_mass(im, box, lum=70):
    """内容框内的深色像素（头发+身体）占比与质心，用来判断"人形"是否一致。"""
    a = np.array(im.convert("RGBA"))
    x0, y0, x1, y1 = box
    sub = a[y0:y1, x0:x1]
    op = sub[..., 3] > 128
    lum_a = 0.299 * sub[..., 0] + 0.587 * sub[..., 1] + 0.114 * sub[..., 2]
    d = op & (lum_a < lum)
    ys, xs = np.nonzero(d)
    cw, ch = x1 - x0, y1 - y0
    if len(ys) == 0:
        return 0.0, (0.0, 0.0)
    return (d.sum() / max(1, op.sum()),
            (float(xs.mean()) / cw, float(ys.mean()) / ch))


def report(path, tag):
    im = Image.open(path)
    box = content_box(im)
    if box is None:
        print("%-26s 空图" % tag)
        return None
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    ar = w / h
    dr, (cx, cy) = dark_mass(im, box)
    print("%-26s 内容 %3dx%-4d 宽高比 %5.3f  深色占比 %5.1f%%  深色质心 (%.3f,%.3f)  画布 %s"
          % (tag, w, h, ar, 100 * dr, cx, cy, "%dx%d" % im.size))
    return dict(path=path, box=box, w=w, h=h, ar=ar)


def main():
    base = report(os.path.join(ROOT, "assets", "front.png"), "front.png(骨骼源)")
    ref = base["ar"]
    print("  -> front.png 宽高比 %.4f 作为基准\n" % ref)
    rows = []
    for d in ("out_final", "out_blink", "out_blink2"):
        for p in sorted(glob.glob(os.path.join(ROOT, "frames", d, "f_*.png"))):
            tag = "%s/%s" % (d, os.path.basename(p))
            r = report(p, tag)
            if r:
                rows.append((tag, r, ref))
    print()
    print("相对 front.png：")
    print("%-26s %-10s %-10s %s" % ("帧", "宽高比差", "高度比", "结论"))
    for tag, r, ref in rows:
        dar = (r["ar"] / ref - 1.0) * 100
        sh = r["h"] / base["h"]
        verdict = "等比（只需缩放+平移）" if abs(dar) < 2.5 else \
                  ("横向被拉宽 %.1f%%" % dar if dar > 0 else "横向被压窄 %.1f%%" % dar)
        print("%-26s %+7.2f%%    %6.3f    %s" % (tag, dar, sh, verdict))
    print()
    print("同一批帧**相互之间**是否一致（这批帧彼此对齐才可能当序列播放）：")
    ars = [r["ar"] for _, r, _ in rows]
    if ars:
        print("  宽高比范围 %.4f ~ %.4f  （极差 %.2f%%）"
              % (min(ars), max(ars), 100 * (max(ars) / min(ars) - 1)))
    hs = [r["h"] for _, r, _ in rows]
    if hs:
        print("  内容高范围 %d ~ %d  （极差 %.2f%%）"
              % (min(hs), max(hs), 100 * (max(hs) / min(hs) - 1)))


if __name__ == "__main__":
    main()
