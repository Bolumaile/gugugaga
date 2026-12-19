"""临时探针：启动真实 GugugagaSkel，量窗口 / 画布 / **mask 可见区域** 三个尺寸。

用途：定位"用户看到的是竖屏框"到底是哪一层——
  ① 窗口尺寸竖了？      → 打印 pet.width()/height()
  ② 渲染画布竖了？      → 打印 rig.canvas_w/canvas_h
  ③ **窗口可见区域(mask)** → 打印 mask().boundingRect()
     修复前是逐帧剪影 → bbox 96x182（比例 0.527，就是"9:16 竖屏框"）
     修复后是静态包络 → bbox ≈ 170x234（比例 0.73，覆盖所有动作）

还会抓两张图：
  rig/_check/_probe_*_w.png   widget 自绘内容（不受 mask 影响）
  rig/_check/_probe_*_s.png   真实屏幕截取（**只有它能反映 mask 裁切**）

跑法：python tools/_probe_window.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PySide6.QtCore import QTimer                      # noqa: E402
from PySide6.QtGui import QGuiApplication              # noqa: E402
from PySide6.QtWidgets import QApplication             # noqa: E402

import gugugaga_skel as D                                  # noqa: E402

OUT = os.path.join(ROOT, "rig", "_check")


def report(tag, pet):
    m = pet.mask()
    bb = m.boundingRect()
    env = pet._mask_bool
    print("[%-6s] 窗口 %dx%d | 画布 %dx%d (%.3f) | 角色裸框 %dx%d (%.3f) "
          "| mask bbox = %d,%d %dx%d (%.3f) | 包络=%s"
          % (tag, pet.width(), pet.height(),
             pet.rig.canvas_w, pet.rig.canvas_h,
             pet.rig.canvas_w / max(1, pet.rig.canvas_h),
             pet.rig.w, pet.rig.h,
             pet.rig.w / max(1, pet.rig.h),
             bb.x(), bb.y(), bb.width(), bb.height(),
             bb.width() / max(1, bb.height()),
             "已加载" if env is not None else "无(mask 关闭)"))


def save(pet, tag):
    pet.grab().save(os.path.join(OUT, "_probe_%s_w.png" % tag))
    scr = QGuiApplication.primaryScreen()
    pm = scr.grabWindow(0)
    g = pet.geometry()
    if pm.width() > g.x() and pm.height() > g.y():
        pm.copy(g).save(os.path.join(OUT, "_probe_%s_s.png" % tag))


def main():
    app = QApplication(sys.argv)
    pet = D.GugugagaSkel(D.load_config())
    app.aboutToQuit.connect(pet.stop_warmup)   # 不停 = 退出时 abort（0xC0000409），见台账 #48
    pet.show()

    def snap_idle():
        report("待机", pet)
        save(pet, "1idle")
        try:
            pet.play(D.A.arms_up(), D.Priority.CLICK, force=True)
            print("  → 已触发「举手」动作")
        except Exception as e:
            print("  (动作触发失败：%s)" % e)
        QTimer.singleShot(600, snap_action)

    def snap_action():
        report("举手", pet)
        save(pet, "2action")
        app.quit()

    QTimer.singleShot(1500, snap_idle)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
