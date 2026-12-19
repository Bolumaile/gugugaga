# -*- coding: utf-8 -*-
"""量"手臂旋转到多少度会脱离身体"——臂根脱开是骨骼路线的结构性死穴。

对每个角度渲染两张：bend=0（刚性旋转，旧行为）和 bend=1（根部锚定弯曲）。
判定方法：arm 掩码 A、身体掩码 B0（除左臂外所有静息图层的并集）：
  - 把 B0 向外膨胀 k 像素
  - 脱开率 = |A 不在 B0 的 k 邻域内| / |A|
  - 最大缝隙 = 第一次全覆盖时的 k（切比雪夫距离）
同时输出上下两排对照图，肉眼复核。

用法：
  python tools/arm_gap_probe.py [H] [bend]     # 默认 H=520, bend=1
"""
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import os
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
from core.rig import Rig                      # noqa: E402


ROOT = _ROOT
ANGLES = [0, 10, 20, 30, 40, 50, 60, -20, -40]


def mask_of(im, thr=40):
    return np.asarray(im)[..., 3] > thr


def dilate1(m):
    """3x3 膨胀（切比雪夫距离 +1）。逐步攒距离场比一次大核快得多。"""
    im = Image.fromarray((m * 255).astype(np.uint8))
    return np.asarray(im.filter(ImageFilter.MaxFilter(3))) > 0


def dilate(m, k):
    im = Image.fromarray((m * 255).astype(np.uint8))
    return np.asarray(im.filter(ImageFilter.MaxFilter(2 * k + 1))) > 0


def stats(A, B0):
    """返回 (脱开率>3px, 脱开率>6px, 最大缝隙, 接缝像素, 接缝y跨度)

    ⚠ "脱开率/缝隙"会把手**正当抬起**（整条臂离身体越来越远）也算进去，
      所以另外给"接缝"两个指标：臂与身体在 1px 邻域内的公共像素数，
      以及这些接触点跨越的 y 高度。接缝不断 = 肩部没裂。
    """
    if A.sum() == 0:
        return None
    r3 = (A & ~dilate(B0, 3)).sum() / A.sum()
    r6 = (A & ~dilate(B0, 6)).sum() / A.sum()
    b = B0
    gap = 61
    for k in range(0, 61):
        if (A & ~b).sum() == 0:
            gap = k
            break
        b = dilate1(b)
    touch = A & dilate(B0, 1)
    trows = np.nonzero(touch.any(1))[0]
    tspan = (int(trows.max() - trows.min() + 1)) if len(trows) else 0
    return r3 * 100.0, r6 * 100.0, gap, int(touch.sum()), tspan


def flatten(im, color=(255, 255, 255)):
    bg = Image.new("RGB", im.size, color)
    bg.paste(im, (0, 0), im)
    return bg


def main():
    H = int(sys.argv[1]) if len(sys.argv) > 1 else 520
    rig = Rig(ROOT + r"\rig", work_h=H)

    rest = rig.render({})
    # ⚠ render() 输出含画布留白（pad_l/pad_t），而 layers 是角色框尺寸，
    #   必须按 (pad_l, pad_t) 平移对齐，否则掩码全空。
    B0 = np.zeros((rest.height, rest.width), bool)
    for name, im in rig.layers.items():
        if name == "arm_l":          # 只排除左臂；右臂静态，当身体参考的一部分
            continue
        if im.size != (rig.w, rig.h):
            continue
        m = mask_of(im)
        B0[rig.pad_t:rig.pad_t + rig.h, rig.pad_l:rig.pad_l + rig.w] |= m
    print("H=%d  画布 %dx%d  body(不含臂) 掩码像素=%d"
          % (H, rest.width, rest.height, B0.sum()))
    print()
    print("角度 |  刚性 bend=0                        |  弯曲 bend=1")
    print("     | 脱开>3px  缝隙  接缝px  接缝高 | 脱开>3px  缝隙  接缝px  接缝高")
    print("-" * 76)

    rows = {0.0: [], 1.0: []}
    for a in ANGLES:
        # ⚠ 姿态是**嵌套**字典（{'arm_l': {'rot': 30}}）；扁平 dotted key
        #   （'arm_l.rot'）会被 render 静默忽略，量出来全是 0。
        res = {}
        for bd in (0.0, 1.0):
            im = rig.render({"arm_l": {"rot": float(a), "bend": bd}})
            full = mask_of(im)
            A = full & (~B0)
            res[bd] = stats(A, B0)
            rows[bd].append((a, flatten(im)))
        def fmt(s):
            return "  ——（无臂）          " if s is None else \
                   "%7.1f%%  %4d  %6d  %5d" % (s[0], s[2], s[3], s[4])
        print("%4d° |%s |%s" % (a, fmt(res[0.0]), fmt(res[1.0])))

    cols = len(ANGLES)
    w, h = rows[0.0][0][1].size
    pad = 8
    sh = Image.new("RGB", (w * cols + pad * (cols + 1), (h + 26) * 2 + pad * 3),
                   (243, 243, 243))
    d = ImageDraw.Draw(sh)
    for ri, (bd, label) in enumerate(((0.0, "bend = 0  (刚性旋转，旧行为)"),
                                      (1.0, "bend = 1  (根部锚定弯曲)"))):
        ybase = pad + ri * (h + 26 + pad)
        d.text((pad + 4, ybase + 4), label, fill=(20, 20, 20))
        for ci, (a, tile) in enumerate(rows[bd]):
            x = pad + ci * (w + pad)
            sh.paste(tile, (x, ybase + 22))
            d.text((x + 4, ybase + 22 + h + 3), "arm_l.rot = %d deg" % a,
                   fill=(70, 70, 70))
    out = ROOT + r"\rig\_check\_arm_gap.png"
    sh.save(out)
    print()
    print("对照图 -> %s  %s" % (out, sh.size))


if __name__ == "__main__":
    main()
