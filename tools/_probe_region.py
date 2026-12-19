# -*- coding: utf-8 -*-
"""验证 setMask 得到的 QRegion 是否与包络位图**逐像素一致**。

怀疑点：`QRegion(QBitmap.fromImage(qi, Qt.MonoOnly))` 里，
`QBitmap::fromImage` 会把灰度图 `convertToFormat(Format_Mono, flags)`。
flags 若是默认的 AutoColor，Qt 会走**抖动（dither）**而不是硬阈值 ——
区域边缘就会出现"点状镂空"，表现正是"角色边缘被裁掉一小条"。

本探针：
  ① 打印 QRegion 的面积 / boundingRect，与元数据里的 area_ratio 对比；
  ② 把 QRegion 渲染成位图（region.toImage() 之类），与源包络做差集，
     报"区域里丢了哪些像素"；
  ③ 顺便试几种 flags 组合，看哪个和源图逐像素一致。
"""
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PySide6.QtCore import Qt, QRect, QPoint            # noqa: E402
from PySide6.QtGui import QBitmap, QImage, QRegion      # noqa: E402
from PySide6.QtWidgets import QApplication              # noqa: E402

ENV = os.path.join(ROOT, "rig", "_mask_envelope.png")


def region_to_bool(reg, w, h):
    """把 QRegion 逐矩形画回布尔图。"""
    m = np.zeros((h, w), bool)
    for r in reg.rects() if hasattr(reg, "rects") else [reg.boundingRect()]:
        x0, y0, rw, rh = r.x(), r.y(), r.width(), r.height()
        x0 = max(0, x0); y0 = max(0, y0)
        m[y0:min(h, y0 + rh), x0:min(w, x0 + rw)] = True
    return m


def make_region(im, flags):
    w, h = im.size
    arr = np.asarray(im)
    mono = np.where(arr > 127, 0, 255).astype(np.uint8)   # 内容 -> 0
    buf = mono.tobytes()
    qi = QImage(buf, w, h, w, QImage.Format_Grayscale8)
    bm = QBitmap.fromImage(qi, flags)
    return QRegion(bm)


def main():
    app = QApplication(sys.argv)
    im = Image.open(ENV).convert("L")
    src = np.asarray(im) > 127
    h, w = src.shape
    print("包络 %dx%d  源图占比 %.2f%%" % (w, h, 100.0 * src.mean()))

    cands = [
        ("Qt.MonoOnly", Qt.MonoOnly),
        ("Qt.AutoColor", Qt.AutoColor),
        ("MonoOnly|ThresholdDither", Qt.MonoOnly | Qt.ThresholdDither),
        ("MonoOnly|AvoidDither", Qt.MonoOnly | Qt.AvoidDither),
    ]
    best = None
    for name, fl in cands:
        try:
            reg = make_region(im, fl)
        except Exception as e:
            print("  %-26s ERR %s" % (name, e))
            continue
        bb = reg.boundingRect()
        got = region_to_bool(reg, w, h)
        lost = int((src & ~got).sum())
        extra = int((got & ~src).sum())
        print("  %-26s bbox %d,%d %dx%d | 占比 %.2f%% | **丢了 %5d px** | 多了 %5d px"
              % (name, bb.x(), bb.y(), bb.width(), bb.height(),
                 100.0 * got.mean(), lost, extra))
        if best is None or lost + extra < best[1]:
            best = (name, lost + extra, lost, extra)
    print("\n最接近源图的是：%s（差 %d px，其中丢 %d / 多 %d）"
          % (best[0], best[1], best[2], best[3]))

    # 把差别画出来：红=区域里丢了（会被裁）  蓝=多出来
    reg = make_region(im, Qt.MonoOnly)
    got = region_to_bool(reg, w, h)
    ov = np.zeros((h, w, 3), np.uint8)
    ov[src & got] = (60, 60, 60)
    ov[src & ~got] = (255, 40, 40)
    ov[got & ~src] = (60, 120, 255)
    Image.fromarray(ov).save(os.path.join(ROOT, "rig", "_check", "_region_vs_env.png"))
    print("对照图 -> rig/_check/_region_vs_env.png")

    # 用 MorphologyWinding / 手写 QRegion 的另一种构造法对比
    rows = []
    for y in range(h):
        xs = np.nonzero(src[y])[0]
        if len(xs):
            rows.append(QRect(int(xs.min()), y, int(xs.max() - xs.min() + 1), 1))
    reg2 = QRegion()
    for r in rows:
        reg2 = reg2.united(QRegion(r))
    bb2 = reg2.boundingRect()
    got2 = region_to_bool(reg2, w, h)
    print("逐行 united 构造：bbox %d,%d %dx%d | 占比 %.2f%% | 丢 %d 多 %d"
          % (bb2.x(), bb2.y(), bb2.width(), bb2.height(),
             100.0 * got2.mean(), int((src & ~got2).sum()), int((got2 & ~src).sum())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
