# -*- coding: utf-8 -*-
"""统计渲染结果里角色**内部的洞**（被背景穿透的像素）—— 定位"手臂像被挖掉一块"。

洞的定义：从图像四边 flood fill 能到达的是外部背景；剪影之内、
flood fill 到不了的透明像素就是洞。
待机 + 若干大幅动作各跑一遍，报洞数、洞的连通块数、最大洞面积与位置。
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.rig import Rig                                       # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine               # noqa: E402
from core import actions_skel as A                             # noqa: E402

DT = 1 / 60.0


def holes_of(alpha):
    """返回洞的布尔图。alpha: HxW uint8"""
    solid = alpha > 24
    # 从四边泛洪找外部背景
    lab = Image.fromarray((~solid).astype(np.uint8) * 255)
    d = ImageDraw.Draw(lab)              # ★ 先建 Draw 触发可写（Pillow 12 只读坑）
    h, w = solid.shape
    for x in range(w):
        for y in (0, h - 1):
            if lab.getpixel((x, y)) == 255:
                ImageDraw.floodfill(lab, (x, y), 128)
    for y in range(h):
        for x in (0, w - 1):
            if lab.getpixel((x, y)) == 255:
                ImageDraw.floodfill(lab, (x, y), 128)
    arr = np.asarray(lab)
    return arr == 255                    # 既不是实体也不是外部 = 洞


def blobs(mask, min_px=12):
    """粗连通块计数（4 邻域，BFS）"""
    h, w = mask.shape
    seen = np.zeros_like(mask)
    out = []
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys, xs):
        if seen[y0, x0]:
            continue
        stack = [(y0, x0)]
        seen[y0, x0] = True
        px = []
        while stack:
            y, x = stack.pop()
            px.append((y, x))
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                yy, xx = y + dy, x + dx
                if 0 <= yy < h and 0 <= xx < w and mask[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = True
                    stack.append((yy, xx))
        if len(px) >= min_px:
            yy = [p[0] for p in px]; xx = [p[1] for p in px]
            out.append((len(px), min(xx), min(yy), max(xx), max(yy)))
    out.sort(reverse=True)
    return out


def main():
    H = int(sys.argv[1]) if len(sys.argv) > 1 else 180
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    print("H=%d 画布 %dx%d" % (H, rig.canvas_w, rig.canvas_h))

    # --- 待机 ---
    eng = SkelEngine(IdleDrive(H=H, seed=4))
    worst = (0, -1, None)
    tot = 0
    sheet = []
    for i in range(420):
        eng.step(DT)
        al = np.asarray(rig.render(eng.nested()))[..., 3]
        hm = holes_of(al)
        n = int(hm.sum())
        tot += n
        if n > worst[0]:
            worst = (n, i, hm)
        if i % 70 == 0:
            sheet.append((i, al, hm))
    print("【待机】420 帧 洞总数 %d  单帧最多 %d（第 %d 帧）"
          % (tot, worst[0], worst[1]))
    if worst[2] is not None and worst[0]:
        b = blobs(worst[2])
        print("        最大帧的洞块: %s" % (b[:5],))

    # --- 动作 ---
    print("\n%-12s %8s %8s %s" % ("动作", "洞总数", "单帧max", "最大洞块(面积@位置)"))
    for lab, fn in (("摆臂", lambda: A.arm_swing("both")),
                    ("挥手", lambda: A.wave_video()),
                    ("举手", lambda: A.arms_up()),
                    ("跳舞", lambda: A.auto_dance()),
                    ("转一圈", lambda: A.click_body_spin())):
        e = SkelEngine(IdleDrive(H=H, seed=4))
        act = fn()
        e.play(act, force=True)
        n = int(act.duration / DT) + 8
        tot, mx, who = 0, 0, None
        for i in range(n):
            e.step(DT)
            al = np.asarray(rig.render(e.nested()))[..., 3]
            hm = holes_of(al)
            v = int(hm.sum()); tot += v
            if v > mx:
                mx, who = v, hm
        top = blobs(who)[:1] if who is not None and mx else []
        print("%-12s %8d %8d %s" % (lab, tot, mx, top[0] if top else "-"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
