# -*- coding: utf-8 -*-
"""每帧预算体检：把 gugugaga_skel._tick 里最贵的三件事按真实顺序跑一遍，
量出"一帧到底花多少毫秒、能到多少帧"。

三件事：render（合成）→ 二值化建区域 → setMask（真窗口调 SetWindowRgn）。
setMask 必须在**真的顶层窗口**上量，QRegion 只在窗口上才落到系统 API。

用法：python tools/frame_budget.py [H1 H2 ...]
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
from PySide6.QtWidgets import QApplication, QWidget        # noqa: E402

from core.rig import Rig                                   # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine           # noqa: E402
from core import actions_skel as A                         # noqa: E402

RIG = os.path.join(ROOT, "rig")
app = QApplication(sys.argv)


def region_of(s):
    mono = np.where(s, 0, 255).astype(np.uint8)
    h, w = s.shape
    qi = QImage(mono.tobytes(), w, h, w, QImage.Format_Grayscale8)
    return QRegion(QBitmap.fromImage(qi, Qt.MonoOnly))


def main():
    Hs = [int(a) for a in sys.argv[1:]] or [180, 240, 300, 360]
    for H in Hs:
        rig = Rig(RIG, work_h=H)
        win = QWidget()
        win.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        win.setAttribute(Qt.WA_TranslucentBackground, True)
        win.resize(rig.canvas_w, rig.canvas_h)
        win.move(-5000, -5000)
        win.show()
        app.processEvents()
        # 三段分别计时
        for label, fn in (("待机", None), ("挥手", A.wave_loop),
                          ("举手", A.arms_up)):
            eng = SkelEngine(IdleDrive(H=H, seed=3))
            if fn is not None:
                eng.play(fn(), force=True)
            n = 240
            t_r = t_b = t_s = 0.0
            prev = None
            for i in range(n):
                eng.step(1 / 60.0)
                t0 = time.perf_counter()
                a = np.asarray(rig.render(eng.nested()))[..., 3]
                t1 = time.perf_counter()
                s = a > 24
                if prev is None or (s & ~prev).any():
                    reg = region_of(s)
                    prev = s
                t2 = time.perf_counter()
                win.setMask(reg)
                t3 = time.perf_counter()
                t_r += t1 - t0
                t_b += t2 - t1
                t_s += t3 - t2
            tot = (t_r + t_b + t_s) / n * 1000
            print("H=%3d 画布 %dx%d  %-4s  render %5.2f + 建区域 %4.2f + setMask %5.2f"
                  " = %5.2f ms/帧  → %5.1f fps"
                  % (H, rig.canvas_w, rig.canvas_h, label,
                     t_r / n * 1000, t_b / n * 1000, t_s / n * 1000, tot,
                     1000.0 / tot))
        win.close()


if __name__ == "__main__":
    main()
