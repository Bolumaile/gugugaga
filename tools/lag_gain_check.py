# -*- coding: utf-8 -*-
"""量化"跟随滞后"到底有没有做出来 —— 调 FT_GAIN / BONE_LAG 时的仪表盘。

原理：
  贴纸感 = 各层**同步**到达。所以指标不是"某骨骼转了多少度"，
  而是**父子骨骼之间的相对角**。相对角越大、随时间起伏越明显，
  说明"末端晚到 / 被甩出去"越强。

  对每个动作同时跑两遍（关掉后处理 = 旧引擎 / 开启 = 新引擎），
  对比"相对角"的均值与峰值。

用法：python tools/lag_gain_check.py
"""
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import anim_skel as AS                               # noqa: E402
from core import actions_skel as A                             # noqa: E402

DT = 1 / 60.0
H = 280.0

PAIRS = [
    ("头-躯干", "head", "torso"),
    ("帽-头", "hat", "head"),
    ("臂L-躯干", "arm_l", "torso"),
    ("围巾-躯干", "scarf", "torso"),
    ("脚-胯", "foot_l", "hips"),
]

ACTS = [
    ("害羞", A.emote_shy), ("摸头", A.click_head_pat), ("转身", A.turn_body),
    ("挥手", A.wave_loop), ("侧倾", A.lean), ("开心", A.emote_happy),
    ("惊讶", A.emote_surprised), ("慌张", A.rapid_panic), ("鞠躬", A.bow),
    ("伸懒腰", A.stretch), ("生气", A.emote_angry), ("发抖", A.wobble),
]

PARENT = dict(AS.CHAIN)


def wrot(p, b):
    """b 的世界角 = 沿链累加到 root"""
    acc = 0.0
    cur = b
    guard = 0
    while cur is not None and guard < 20:
        acc += float(p.get(cur + ".rot", 0.0))
        cur = PARENT.get(cur)
        guard += 1
    return acc + float(p.get("root.rot", 0.0))


def series(fn, legacy):
    eng = AS.SkelEngine(AS.IdleDrive(H=H, seed=5))
    if legacy:
        eng.ft.apply = lambda p, dt: None
        AS.plant_feet, keep = (lambda p, HH: None), AS.plant_feet
    eng.play(fn(), force=True)
    a = eng.action
    rows = []
    for _ in range(int((a.duration + 0.30) / DT)):
        eng.step(DT)
        p = eng.pose
        rows.append({tag: wrot(p, c) - wrot(p, par) for tag, c, par in PAIRS})
    if legacy:
        AS.plant_feet = keep
    return rows


def mean_abs(rows, tag):
    return float(np.mean([abs(r[tag]) for r in rows]))


def amp(rows, tag):
    """相对角的峰峰值 —— 反映"摆了多少"，比均值更能看出甩动"""
    v = [r[tag] for r in rows]
    return float(np.max(v) - np.min(v))


def main():
    print("动作     指标        旧(均/峰)          新(均/峰)          峰增幅")
    tot = {t: [0.0, 0.0] for t, _, _ in PAIRS}
    for lab, fn in ACTS:
        o, n = series(fn, True), series(fn, False)
        for tag, _, _ in PAIRS:
            mo, mn = mean_abs(o, tag), mean_abs(n, tag)
            ao, an = amp(o, tag), amp(n, tag)
            tot[tag][0] += ao
            tot[tag][1] += an
            if abs(an - ao) > 1.0:
                print("%-8s %-10s %5.2f/%5.2f      %5.2f/%5.2f      %+6.2f"
                      % (lab, tag, mo, ao, mn, an, an - ao))
    print("\n各指标 峰峰值 合计（越大说明甩动越明显）：")
    for tag, _, _ in PAIRS:
        a, b = tot[tag]
        k = (b / a - 1.0) * 100 if a else 0.0
        print("   %-10s 旧 %7.2f  新 %7.2f   %+6.1f%%" % (tag, a, b, k))


if __name__ == "__main__":
    main()
