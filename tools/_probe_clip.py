# -*- coding: utf-8 -*-
"""精确量「窗口裁切」：屏幕差分法。

为什么不能直接抓屏比颜色
------------------------
窗口背景透明，抓到的像素是"角色 + 桌面"的混合，没法判断某个像素
"到底显示了没"。颜色阈值法在"白肚子 vs 白桌面"上必然误判。

正确做法 —— **隐藏窗口前后差分**：
  A = 抓屏（窗口可见）
  pet.hide()
  B = 抓屏（同一块区域的桌面）
  D = |A - B|  → 非零处 = 窗口在这块区域里**真正显示出来**的像素

D 只受窗口可见区域(mask)限制，与渲染结果无关，所以
  leak = (render_alpha > 24) & (D == 0)
就是**被 Windows 裁掉、用户看不到**的那部分。

对 待机 / 挥手(帧序列) / 蹦跳(帧序列) / 举手 各测一遍。
"""
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PySide6.QtCore import QTimer                      # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage      # noqa: E402
from PySide6.QtWidgets import QApplication             # noqa: E402

import gugugaga_skel as D                                  # noqa: E402

OUT = os.path.join(ROOT, "rig", "_check")
FMT = QImage.Format.Format_ARGB32


def qi_to_np(qi):
    qi = qi.convertToFormat(FMT)
    w, h = qi.width(), qi.height()
    return np.frombuffer(bytes(qi.constBits()), np.uint8).reshape(h, w, 4)


def grab_area(pet):
    """抓窗口所在区域的屏幕像素。"""
    scr = QGuiApplication.primaryScreen()
    dpr = scr.devicePixelRatio()
    pm = scr.grabWindow(0)
    g = pet.geometry()
    x, y = int(round(g.x() * dpr)), int(round(g.y() * dpr))
    w, h = int(round(g.width() * dpr)), int(round(g.height() * dpr))
    pm = pm.copy(x, y, w, h)
    return qi_to_np(pm.toImage())[:, :, :3].astype(np.int16)


def measure(app, pet, tag):
    # 渲染侧
    arr = qi_to_np(pet.grab().toImage())
    alpha = arr[:, :, 3]
    on = alpha > 24
    h, w = on.shape

    A = grab_area(pet)
    pet.hide()
    app.processEvents()
    B = grab_area(pet)
    pet.show()
    pet.raise_()
    app.processEvents()

    if A.shape != B.shape or A.shape[:2] != (h, w):
        print("[%s] 形状不一致 A%s B%s render%s" % (tag, A.shape, B.shape, (h, w)))
        return 0
    D = np.abs(A - B).max(axis=2)
    shown = D > 10
    leak = on & ~shown
    extra = shown & ~on
    bb = pet.mask().boundingRect()
    print("[%-4s] 画布%dx%d mask区域%d,%d %dx%d(%.3f) | 渲染可见%6d | 屏上显示%6d | "
          "**被裁%5d** | 多显示%5d"
          % (tag, pet.rig.canvas_w, pet.rig.canvas_h,
             bb.x(), bb.y(), bb.width(), bb.height(),
             bb.width() / max(1, bb.height()),
             int(on.sum()), int(shown.sum()), int(leak.sum()), int(extra.sum())))
    ov = np.zeros((h, w, 3), np.uint8)
    ov[on & shown] = (0, 170, 0)
    ov[leak] = (255, 0, 0)
    ov[extra] = (0, 90, 255)
    Image.fromarray(ov).save(os.path.join(OUT, "_clip_%s_ov.png" % tag))
    ys, xs = np.nonzero(on)
    if len(xs):
        print("        渲染内容 bbox x[%d,%d] y[%d,%d]  距边 左%d 右%d 上%d 下%d"
              % (xs.min(), xs.max(), ys.min(), ys.max(),
                 xs.min(), w - 1 - xs.max(), ys.min(), h - 1 - ys.max()))
    return int(leak.sum())


def main():
    app = QApplication(sys.argv)
    pet = D.GugugagaSkel(D.load_config())
    app.aboutToQuit.connect(pet.stop_warmup)   # 不停 = 退出时 abort（0xC0000409），见台账 #48
    # ★ 挪到左上角：用户此时可能正开着另一个实例（右下角），
    #   两个窗口重叠会让"隐藏前后差分"把对方的角色算成我们的内容 → 全判成被裁。
    pet.move(80, 80)
    pet.show()
    pet.raise_()
    pet.activateWindow()

    from core import actions_skel as A

    steps = [
        ("待机", None, 900),
        ("挥手", lambda: pet.play(A.wave_video(), D.Priority.CLICK, force=True), 1500),
        ("蹦跳", lambda: pet.play(A.jump_video(), D.Priority.CLICK, force=True), 2200),
        ("举手", lambda: pet.play(A.arms_up(), D.Priority.CLICK, force=True), 800),
    ]
    total = []

    def run_next():
        if not steps:
            print("\n合计被裁 %d px" % sum(total))
            app.quit()
            return
        tag, fn, delay = steps.pop(0)
        if fn is not None:
            try:
                fn()
            except Exception as e:
                print("  (%s 触发失败: %s)" % (tag, e))

        def step():
            total.append(measure(app, pet, tag))
            run_next()
        QTimer.singleShot(delay, step)

    QTimer.singleShot(300, run_next)
    QTimer.singleShot(45000, app.quit)          # 兜底，别卡死
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
