# -*- coding: utf-8 -*-
"""抓「动作进行中」的真实屏幕序列 —— 唯一能反映 mask 裁切的手段。

把窗口区域每隔 ~0.25s 抓一张（grabWindow(0) = 桌面合成结果），
在洋红背景上拼成一张长图，直接肉眼看手臂有没有被切断。

跑法：python tools/_probe_shots.py [动作名]
     动作名 wave_video / jump_video / arms_up / idle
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


def build(which):
    app = QApplication(sys.argv)
    pet = D.GugugagaSkel(D.load_config())
    app.aboutToQuit.connect(pet.stop_warmup)   # 不停 = 退出时 abort（0xC0000409），见台账 #48
    pet.move(80, 80)                       # 避开用户在跑的那个实例
    pet.show()
    pet.raise_()
    pet.activateWindow()

    from core import actions_skel as A
    FN = {"wave_video": A.wave_video, "jump_video": A.jump_video,
          "arms_up": A.arms_up}
    frames = []
    geo = [pet.geometry()]

    def shot():
        scr = QGuiApplication.primaryScreen()
        pm = scr.grabWindow(0)
        g = geo[0]
        pm = pm.copy(g.x(), g.y(), g.width(), g.height())
        a = qi_to_np(pm.toImage())[:, :, :3]
        # 与渲染 alpha 叠一下，标出"渲染有内容但屏幕上看不见"的像素
        r = qi_to_np(pet.grab().toImage())
        on = r[:, :, 3] > 24
        shown = a.astype(np.int16)
        return a, on, shown

    n = [0]
    total = 26

    def tick():
        a, on, _ = shot()
        frames.append((a.copy(), on.copy()))
        n[0] += 1
        if n[0] < total:
            QTimer.singleShot(220, tick)
        else:
            app.quit()

    def start():
        if which != "idle":
            pet.play(FN[which](), D.Priority.CLICK, force=True)
        QTimer.singleShot(120, tick)

    QTimer.singleShot(600, start)
    QTimer.singleShot(30000, app.quit)
    app.exec()

    if not frames:
        print("没抓到帧")
        return 1
    h, w = frames[0][0].shape[:2]
    cols = 6
    rows = (len(frames) + cols - 1) // cols
    pad = 6
    sheet = np.full((rows * (2 * h + pad) + pad, cols * (w + pad) + pad, 3),
                    40, np.uint8)
    for i, (a, on) in enumerate(frames):
        r, c = divmod(i, cols)
        y0 = pad + r * (2 * h + pad)
        x0 = pad + c * (w + pad)
        sheet[y0:y0 + h, x0:x0 + w] = a                       # 真实屏幕
        # 下一行：渲染 alpha 轮廓（红=渲染里有内容）
        sub = sheet[y0 + h + 2:y0 + 2 * h + 2, x0:x0 + w]
        sub[:] = (18, 18, 28)
        sub[on] = (255, 60, 60)
    out = os.path.join(OUT, "_shots_%s.png" % which)
    Image.fromarray(sheet).save(out)
    print("saved", out, sheet.shape)
    return 0


if __name__ == "__main__":
    sys.exit(build(sys.argv[1] if len(sys.argv) > 1 else "wave_video"))
