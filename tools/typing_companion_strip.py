# -*- coding: utf-8 -*-
"""把"陪你打字"的三个时刻真渲成一条胶片：淡入 → 挂住 → 淡出。

跑法：python tools/typing_companion_strip.py     （项目那个带 PySide6 的解释器）

为什么要真渲：typing_state_check.py 量的是姿态字典里的 alpha 数值，
数值对不代表画出来对（叠底、取景、脚的位置都是 rig 的事）。淡入淡出这条
路径是**新写的**（循环序列以前根本没有淡化），所以要在图上亲眼看见两套
几何在中间那几帧是叠在一起的，而不是"啪"地互换。

拼在一张图上是为了能横向对着看：每格下面标了模拟时刻和实测 alpha。
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)
sys.path.insert(0, HERE)

import numpy as np                                             # noqa: E402
from PIL import Image, ImageDraw, ImageFont                     # noqa: E402
from PySide6.QtWidgets import QApplication                      # noqa: E402

import gugugaga_skel as D                                           # noqa: E402
import typing_state_check as T                                  # noqa: E402

DT = T.DT
H = 440
OUT = os.path.join(ROOT, "rig", "_check", "_typing_companion.png")


def _w(img):
    """内容（alpha>16）的横向跨度，单位像素"""
    a = np.asarray(img)[:, :, 3]
    ys, xs = np.nonzero(a > 16)
    return int(xs.max() - xs.min() + 1) if xs.size else 0


def main():
    QApplication([sys.argv[0]])
    random.seed(3)
    D.save_config = lambda *a, **k: None      # 改身高会写用户的配置文件
    pet, w, clock = T.new_pet()
    pet._apply_mask = lambda *a, **k: None    # set_height 里是带参数调的
    pet.set_height(H)
    # set_height 里换的是 lazy 的 rig（帧序列没读），而且它的预热挂在 800ms
    # 定时器上 —— 这个脚本不跑 Qt 事件循环，等不到，只能自己同步读。
    pet.rig.load_seq("typing_still")

    cells = []          # (标题, PIL 图, alpha)

    def snap(label):
        _, in_t, al = T.seq_state(pet)
        img = pet.rig.render(pet.engine.nested()).convert("RGBA")
        cells.append((label, img, None if not in_t else al))

    def go(secs, typing):
        for _ in range(int(round(secs / DT))):
            clock.t += DT
            w.typing = typing
            if typing:
                w.last = clock.t
            pet._tick()

    snap("待机")
    w.typing, w.last = True, clock.t
    go(DT, True)
    snap("打字 t=0.02s")
    go(0.06, True)
    snap("淡入中 +0.08s")
    go(0.16, True)
    snap("淡入完 +0.24s")
    go(2.0, True)
    snap("挂着 +2.2s")
    go(0.6, True)
    snap("一直敲 +2.8s")
    go(0.8, False)                       # 停手：0.8s < 2.0s，不该动
    snap("停手 +0.8s")
    go(1.22, False)                      # 累计 2.02s → 该开始退场
    snap("淡出中 +2.04s")
    go(0.06, False)
    snap("淡出中 +2.10s")
    go(0.2, False)
    snap("回待机 +2.30s")

    cols, pad, cap = 3, 10, 30
    cw, ch = cells[0][1].size
    rows = (len(cells) + cols - 1) // cols
    strip = Image.new("RGBA", (pad + (cw + pad) * cols,
                               cap + (ch + cap) * rows + pad),
                      (246, 243, 250, 255))
    d = ImageDraw.Draw(strip)
    try:
        f = ImageFont.truetype("msyh.ttc", 18)
        fs = ImageFont.truetype("msyh.ttc", 15)
    except OSError:
        f = fs = ImageFont.load_default()
    d.text((pad, 6), "陪你打字：进场淡入 → 你敲她就一直在 → 停手 2s 后淡出"
                     "（每格下：距进场的秒数 / 实测帧 alpha / 内容宽）",
           font=f, fill=(40, 36, 50))
    for i, (label, img, al) in enumerate(cells):
        x = pad + (i % cols) * (cw + pad)
        y = cap + (i // cols) * (ch + cap)
        strip.alpha_composite(img, (x, y))
        d.text((x + 2, y + ch + 4),
               "%s  alpha=%s  宽%d" % (label, "—" if al is None else "%.2f" % al, _w(img)),
               font=fs, fill=(70, 62, 84))
    strip.save(OUT)
    print("已写出 %s  (%dx%d)" % (OUT, strip.width, strip.height))

    # ★ 关键自检：淡化期必须**两层都在画**。
    #   2026-09-29 起垫的那一层是**整帧底图**，不再是 19 层骨骼（理由见
    #   core/rig.py `_render_full` 里的注释和 tools/typing_state_check.py §7b）。
    #   判据还是"宽度 + 差值"，不是"看起来糊糊的"：定格比底图窄 14px，淡出期
    #   只要底下那层在画，内容框就会比纯定格宽；再看它和纯底图的色差，
    #   确认上面那张定格真的还画着 —— 两头都不等于"硬切"。
    w_frame = _w(cells[4][1])                       # 纯定格（alpha=1）
    base_img = np.asarray(cells[0][1], dtype=np.int16)   # 打字之前的整帧底图
    m = base_img[..., 3] > 16
    w_base = _w(cells[0][1])
    bad = []
    for label, img, al in cells:
        if al is None:
            print("  %-14s 不在打字态" % label)
            continue
        if not 0.05 < al < 0.90:
            continue
        w = _w(img)
        d_base = float(np.abs(np.asarray(img, dtype=np.int16)[..., :3]
                              - base_img[..., :3])[m].mean())
        ok = w >= w_frame + 2 and d_base > 2.0
        print("  %-14s alpha=%.2f  内容宽 %d（纯定格 %d / 纯底图 %d）"
              "  离底图 %.1f%s"
              % (label, al, w, w_frame, w_base, d_base,
                 "" if ok else "   !! 只有一层在画"))
        if not ok:
            bad.append(label)
    if bad:
        print("!! 这些淡化帧其实是硬切：%s" % "、".join(bad))
        return 1
    print("判定: 通过（淡化期两层同时在画，垫底是整帧底图）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
