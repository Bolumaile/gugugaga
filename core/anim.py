# -*- coding: utf-8 -*-
"""
咕咕嘎嘎 桌宠 —— 动画核心
用"部件变换(位移/旋转/缩放) + 缓动插值 + 状态机"驱动静态立绘,
不依赖逐帧素材即可产生大量流畅动作。
"""
import math
from enum import IntEnum


# ---------------------------------------------------------------- 缓动函数
def ease_out_cubic(t):
    return 1 - (1 - t) ** 3


def ease_in_out_sine(t):
    return -(math.cos(math.pi * t) - 1) / 2


def ease_out_back(t, s=1.70158):
    t -= 1
    return t * t * ((s + 1) * t + s) + 1


def ease_out_elastic(t):
    if t in (0.0, 1.0):
        return t
    p = 0.35
    return math.pow(2, -10 * t) * math.sin((t - p / 4) * (2 * math.pi) / p) + 1


def ease_out_bounce(t):
    n1, d1 = 7.5625, 2.75
    if t < 1 / d1:
        return n1 * t * t
    elif t < 2 / d1:
        t -= 1.5 / d1
        return n1 * t * t + 0.75
    elif t < 2.5 / d1:
        t -= 2.25 / d1
        return n1 * t * t + 0.9375
    t -= 2.625 / d1
    return n1 * t * t + 0.984375


EASINGS = {
    "linear": lambda t: t,
    "out": ease_out_cubic,
    "inout": ease_in_out_sine,
    "back": ease_out_back,
    "elastic": ease_out_elastic,
    "bounce": ease_out_bounce,
}


# ---------------------------------------------------------------- 优先级
class Priority(IntEnum):
    IDLE = 0        # 基础待机呼吸
    AUTONOMOUS = 1  # 自主行为(散步/发呆/眺望)
    EMOTE = 2       # 情绪/彩蛋
    DRAG = 3        # 拖拽
    CLICK = 4       # 点击交互(最高)


# ---------------------------------------------------------------- 姿态
class Pose:
    """
    一个姿态 = 一组通道值。
    偏移类通道(x/y/rot/head_*/eye_*/lean/blush) 以 0 为静息值;
    倍率类通道(sx/sy/squash/alpha/eye_open) 以 1 为静息值。
    """
    OFFSET_CH = ("x", "y", "rot", "head_r", "head_x", "head_y",
                 "lean", "eye_x", "eye_y", "blush")
    SCALE_CH = ("sx", "sy", "squash", "alpha", "eye_open")

    def __init__(self):
        self.v = {k: 0.0 for k in self.OFFSET_CH}
        self.v.update({k: 1.0 for k in self.SCALE_CH})

    def reset(self):
        for k in self.OFFSET_CH:
            self.v[k] = 0.0
        for k in self.SCALE_CH:
            self.v[k] = 1.0

    def copy(self):
        p = Pose()
        p.v = dict(self.v)
        return p

    def __getitem__(self, k):
        return self.v[k]

    def __setitem__(self, k, val):
        self.v[k] = val


class Track:
    """通道关键帧轨道, keys = [(t_normalized, value), ...]"""

    def __init__(self, keys, easing="inout"):
        self.keys = sorted(keys, key=lambda k: k[0])
        self.easing = EASINGS.get(easing, ease_in_out_sine)

    def at(self, t):
        ks = self.keys
        if not ks:
            return 0.0
        if t <= ks[0][0]:
            return ks[0][1]
        if t >= ks[-1][0]:
            return ks[-1][1]
        for i in range(len(ks) - 1):
            t0, v0 = ks[i]
            t1, v1 = ks[i + 1]
            if t0 <= t <= t1:
                if t1 == t0:
                    return v1
                u = (t - t0) / (t1 - t0)
                return v0 + (v1 - v0) * self.easing(u)
        return ks[-1][1]


class Action:
    """
    一个动作 = 若干通道轨道 + 时长 + 循环标记。
    轨道值语义: 偏移类通道写"偏移量", 倍率类通道写"绝对倍率"。
    """

    def __init__(self, name, duration, tracks=None, loop=False,
                 priority=Priority.AUTONOMOUS, fade=0.18, tag=""):
        self.name = name
        self.duration = max(0.001, duration)
        self.tracks = tracks or {}
        self.loop = loop
        self.priority = priority
        self.fade = fade
        self.tag = tag
        self.elapsed = 0.0

    def reset(self):
        self.elapsed = 0.0

    @property
    def progress(self):
        if self.loop:
            return (self.elapsed / self.duration) % 1.0
        return min(1.0, self.elapsed / self.duration)

    @property
    def finished(self):
        return (not self.loop) and self.elapsed >= self.duration

    def apply(self, pose):
        """把当前时刻的通道值写入 pose(覆盖式, 由引擎负责混合)"""
        t = self.progress
        for ch, tr in self.tracks.items():
            if ch not in pose.v:
                continue
            val = tr.at(t) if isinstance(tr, Track) else float(tr)
            pose.v[ch] = val
