# -*- coding: utf-8 -*-
"""窗口遮罩(mask)重建耗时基准。

背景：gugugaga_skel._apply_mask() 用 QRegion(QBitmap) 给窗口开洞，
原来的写法是"粗网格签名 + 5Hz 限流"，本意是省性能。副作用是：
动作快时**窗口形状追不上剪影**，新伸出去的像素不在窗口区域里 = 被裁掉
（"抬手被框挡住"就是这么来的）。

这个脚本量清楚"每帧重建到底多贵"，才能判断能不能直接每帧重建。

用法：python tools/mask_bench.py
"""
import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PySide6.QtCore import Qt                              # noqa: E402
from PySide6.QtGui import QBitmap, QImage, QRegion         # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget         # noqa: E402

from core.rig import Rig                                   # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine           # noqa: E402
from core import actions_skel as A                         # noqa: E402

RIG_DIR = os.path.join(ROOT, "rig")
app = QApplication(sys.argv)


def region_from(alpha, stride=1, dilate=0, upscale=False):
    """alpha -> QRegion。

    upscale=True 时先在 1/stride 分辨率上做二值图，再把 **QBitmap** 放大回原尺寸
    生成区域 —— 区域矩形数会少一个量级，setMask 便宜很多，代价是边缘变成
    阶梯状（stride=2 时是 2px 方块）。对"窗口能不能点到"这件事完全看不出差别，
    但能省掉一半以上的 setMask 时间。
    """
    h, w = alpha.shape
    a = alpha
    if stride > 1:
        a = alpha[::stride, ::stride]
    sh, sw = a.shape
    m = a > 24
    if dilate:
        for dy in range(-dilate, dilate + 1):
            for dx in range(-dilate, dilate + 1):
                m = m | np.roll(np.roll(m, dy, 0), dx, 1)
    mono = np.where(m, 0, 255).astype(np.uint8)
    qi = QImage(mono.tobytes(), sw, sh, sw, QImage.Format_Grayscale8)
    bmp = QBitmap.fromImage(qi, Qt.MonoOnly)
    if stride > 1 and upscale:
        # ⚠ QBitmap.scaled() 返回的是 **QPixmap**（不是 QBitmap），
        #   直接丢给 QRegion 会 TypeError。要再用 QBitmap.fromPixmap 转回来。
        pm = bmp.scaled(w, h, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        bmp = QBitmap.fromPixmap(pm)
    elif stride > 1:
        # 不放大就只覆盖左上角，位置是错的 —— 这种组合没意义
        raise ValueError("stride>1 必须 upscale=True")
    return QRegion(bmp)


def main():
    for H in (180, 300, 420):
        rig = Rig(RIG_DIR, work_h=H)
        eng = SkelEngine(IdleDrive(H=H, seed=3))
        # 拿一个变化最快的动作：挥手
        eng.play(A.wave_loop(), force=True)
        frames = []
        for _ in range(60):
            eng.step(1 / 60.0)
            frames.append(np.asarray(rig.render(eng.nested()))[..., 3])
        print("\n== H=%d  画布 %dx%d ==" % (H, rig.canvas_w, rig.canvas_h))
        for stride, dil in ((1, 0), (1, 2), (2, 2), (3, 3)):
            t0 = time.perf_counter()
            n = 0
            for a in frames:
                r = region_from(a, stride, dil, True)
                n += r.rectCount()
            dt = (time.perf_counter() - t0) / len(frames) * 1000
            print("   建区域 stride=%d dilate=%d : %6.2f ms/帧   平均矩形数 %d"
                  % (stride, dil, dt, n // len(frames)))
        # 渲染本身多贵
        t0 = time.perf_counter()
        for _ in range(60):
            eng.step(1 / 60.0)
            rig.render(eng.nested())
        print("   （对照）render 本身 %.2f ms/帧"
              % ((time.perf_counter() - t0) / 60 * 1000))
        # ---- 真窗口上 setMask 的开销（这才是原来"限流"想省的东西）----
        w = QWidget()
        w.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        w.setAttribute(Qt.WA_TranslucentBackground, True)
        w.resize(rig.canvas_w, rig.canvas_h)
        w.move(-4000, -4000)          # 丢到屏幕外，别真闪一下
        w.show()
        regions = [region_from(a, 1, 2, True) for a in frames]
        app.processEvents()
        for tag, regs in (("全分辨率 stride=1 dil2", regions),
                          ("stride=2 dil2 放大",
                           [region_from(a, 2, 2, True) for a in frames]),
                          ("stride=3 dil3 放大",
                           [region_from(a, 3, 3, True) for a in frames])):
            t0 = time.perf_counter()
            for r in regs:
                w.setMask(r)
            dt = (time.perf_counter() - t0) / len(regs) * 1000
            print("   setMask(%s, %d 矩形) : %6.2f ms/次"
                  % (tag, regs[0].rectCount(), dt))
        w.close()


def rule_check():
    """模拟 gugugaga_skel._apply_mask 的新规则，验两件事：
       ① 窗口区域**永远**是当前剪影的超集 → 结构上不可能裁到角色；
       ② 每秒重建多少次（决定真实 CPU 开销）。
    """
    print("\n\n=== 遮罩重建规则模拟（只在\"长出去\"时重建）===")
    for H in (180, 300):
        rig = Rig(RIG_DIR, work_h=H)
        cases = [("待机 idle", None), ("挥手", A.wave_loop),
                 ("举手", A.arms_up), ("蹦跳", A.hop), ("转一圈", A.click_body_spin)]
        print("\n  -- H=%d  画布 %dx%d --" % (H, rig.canvas_w, rig.canvas_h))
        for label, fn in cases:
            eng = SkelEngine(IdleDrive(H=H, seed=3))
            if fn is not None:
                eng.play(fn(), force=True)
            secs = 6.0
            n = int(secs / (1 / 60.0))
            rebuilds = 0
            clip_px = 0
            mask_bool = None
            cost = 0.0
            for i in range(n):
                eng.step(1 / 60.0)
                s = np.asarray(rig.render(eng.nested()))[..., 3] > 24
                if mask_bool is None or (s & ~mask_bool).any():
                    t0 = time.perf_counter()
                    region_from(s, 1, 0, False)      # 建区域（setMask 另算）
                    cost += time.perf_counter() - t0
                    mask_bool = s
                    rebuilds += 1
                # 当前剪影里有没有落在窗口区域之外的像素 = 会被裁掉的像素
                clip_px += int((s & ~mask_bool).sum())
            print("     %-10s 重建 %5.1f 次/秒   建区域共 %.0f ms (%.2f ms/帧)"
                  "   被裁像素 %d"
                  % (label, rebuilds / secs, cost * 1000, cost / n * 1000, clip_px))


if __name__ == "__main__":
    main()
