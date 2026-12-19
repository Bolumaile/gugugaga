# -*- coding: utf-8 -*-
"""
动作渲染自检: 把若干动作在多个时间点渲染成拼图, 肉眼确认画面正确。
输出: build/preview_<action>.png
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from core.anim import Pose
from core.render import Sprite, draw_sprite
from core import actions as A

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "build")
CELL_W, CELL_H = 200, 380
COLS = 6


def render_strip(app, sprite, maker, name):
    action = maker()
    n = COLS
    canvas = QPixmap(CELL_W * n, CELL_H + 26)
    canvas.fill(QColor(246, 244, 248))
    p = QPainter(canvas)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.setRenderHint(QPainter.Antialiasing, True)

    f = QFont("Microsoft YaHei", 8)
    p.setFont(f)

    for i in range(n):
        t = (i / (n - 1)) if n > 1 else 0
        action.elapsed = t * action.duration
        pose = Pose()
        action.apply(pose)

        p.save()
        p.setClipRect(QRect(i * CELL_W, 0, CELL_W, CELL_H))
        p.setPen(QColor(150, 145, 155))
        p.drawText(i * CELL_W + 6, 16, "t=%.2f" % action.elapsed)
        # 显式给定该格子的中心点
        cx = i * CELL_W + CELL_W / 2.0
        cy = CELL_H / 2.0
        draw_sprite(p, sprite, pose, 0.28, center=(cx, cy))
        p.restore()

        p.setPen(QColor(206, 202, 212))
        p.drawLine(i * CELL_W, 0, i * CELL_W, CELL_H)

    p.setPen(QColor(80, 75, 90))
    p.drawText(8, CELL_H + 18, name)
    p.end()

    path = os.path.join(OUT, "preview_%s.png" % name)
    canvas.save(path)
    print("  ->", name)


def main():
    app = QApplication(sys.argv)
    sprite = Sprite(os.path.join(ROOT, "assets", "front.png"))
    print("sprite:", sprite.w, "x", sprite.h)

    tests = [
        ("呼吸", A.idle_breathe),
        ("摸头", A.click_head_pat),
        ("受惊", A.click_cheek_startle),
        ("蹦跳", A.click_body_hop),
        ("转圈", A.click_body_spin),
        ("晕眩", A.rapid_dizzy),
        ("摔倒", A.drag_settle_fall),
        ("开心", A.emote_happy),
        ("害羞", A.emote_shy_cover),
        ("生气", A.emote_angry),
        ("委屈", A.emote_sad),
        ("惊讶", A.emote_surprised),
        ("跳舞", A.auto_dance),
        ("散步", A.auto_walk),
        ("眺望", A.auto_gaze),
        ("蹲下", A.auto_squat),
        ("睡觉", A.sleep_deep),
        ("递咖啡", A.auto_coffee),
    ]
    for name, maker in tests:
        render_strip(app, sprite, maker, name)

    # 汇总成一张大图, 便于一次看完
    files = [os.path.join(OUT, "preview_%s.png" % n) for n, _ in tests]
    imgs = [QPixmap(f) for f in files if os.path.exists(f)]
    if imgs:
        gap = 8
        total_h = sum(i.height() + gap for i in imgs)
        sheet = QPixmap(max(i.width() for i in imgs), total_h)
        sheet.fill(QColor(240, 238, 244))
        sp = QPainter(sheet)
        y = 0
        for im in imgs:
            sp.drawPixmap(0, y, im)
            y += im.height() + gap
        sp.end()
        p2 = os.path.join(OUT, "preview_ALL.png")
        sheet.save(p2)
        print("汇总:", p2, sheet.width(), "x", sheet.height())


if __name__ == "__main__":
    main()
