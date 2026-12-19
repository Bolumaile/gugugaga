# -*- coding: utf-8 -*-
"""
咕咕嘎嘎 桌宠 —— 立绘绘制模块
把一张静态 PNG 按 Pose 通道渲染出"活"的效果:
  - 整体位移 / 旋转 / 缩放 / 透明度
  - 压扁拉伸(以脚底为锚点, 像真的踩在地上)
  - 头部独立偏移与旋转(上半身切片)
"""
import os

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QPainter, QPixmap, QTransform


class Sprite:
    """单张立绘的封装, 负责缓存各级缩放"""

    HEAD_SPLIT = 0.50       # 头部切片比例(从头往下切到这里)

    def __init__(self, path):
        self.pix = QPixmap(path)
        self.w = self.pix.width()
        self.h = self.pix.height()
        self._cache = {}
        self._head_cache = {}

    def scaled(self, scale):
        """按缩放比取缓存图"""
        key = round(scale, 4)
        if key not in self._cache:
            self._cache[key] = self.pix.scaled(
                QSize(max(1, int(self.w * scale)), max(1, int(self.h * scale))),
                Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return self._cache[key]

    def head_body(self, scale):
        """返回 (上半身, 下半身) 两张切片"""
        key = round(scale, 4)
        if key not in self._head_cache:
            full = self.scaled(scale)
            cut = int(full.height() * self.HEAD_SPLIT)
            top = full.copy(0, 0, full.width(), cut)
            bot = full.copy(0, cut, full.width(), full.height() - cut)
            self._head_cache[key] = (top, bot, cut)
        return self._head_cache[key]


def draw_sprite(painter, sprite, pose, scale, center=None):
    """
    渲染一帧。
    center: (cx, cy) 绘制中心; 为 None 时取 painter viewport 中心。
    压扁拉伸以底边为锚点(角色贴地)。
    """
    painter.save()
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.setRenderHint(QPainter.Antialiasing, True)

    sx = pose["sx"] * pose["squash"]
    sy = pose["sy"] * pose["squash"]
    sx = max(0.05, sx)
    sy = max(0.05, sy)

    alpha = max(0.0, min(1.0, pose["alpha"]))
    painter.setOpacity(alpha)

    base = sprite.scaled(scale)
    bw, bh = base.width(), base.height()

    # 绘制中心
    if center is None:
        vp = painter.viewport()
        cx = vp.width() / 2.0
        cy = vp.height() / 2.0
    else:
        cx, cy = center

    painter.translate(cx, cy)
    painter.translate(pose["x"], pose["y"])
    painter.rotate(pose["rot"])

    hx = pose["head_x"]
    hy = pose["head_y"]
    hr = pose["head_r"]
    has_head_move = abs(hx) > 0.25 or abs(hy) > 0.25 or abs(hr) > 0.25

    if not has_head_move:
        # ---- 简单路径: 整图绘制 ----
        t = QTransform()
        t.scale(sx, sy)
        painter.setTransform(t, True)
        painter.drawPixmap(QPointF(-bw / 2.0, -bh / 2.0), base)
    else:
        # ---- 头部独立运动: 分两片, 共用同一变换保证无缝衔接 ----
        top, bot, cut = sprite.head_body(scale)

        t = QTransform()
        t.scale(sx, sy)
        painter.setTransform(t, True)

        # 在缩放后的坐标系里, 整图左上角为 (-bw/2, -bh/2)
        # 下半身贴在原地
        painter.drawPixmap(QPointF(-bot.width() / 2.0,
                                   -bh / 2.0 + cut), bot)

        # 上半身绕"脖子中点"旋转 + 平移
        neck_y = -bh / 2.0 + cut          # 切片接缝的 y
        painter.save()
        painter.translate(0, neck_y)
        painter.rotate(hr * 0.6)
        painter.translate(hx, hy)
        painter.drawPixmap(QPointF(-top.width() / 2.0, -top.height()), top)
        painter.restore()

    painter.restore()
