# -*- coding: utf-8 -*-
"""查"抠图把角色身体抠没了"—— 现有闸门全都查不到这一类。

为什么需要它：`mask_envelope` / `seq_fit_check` 只约束**外轮廓包络和落点**，
`seq_order_check` 只管帧序，`seq_perf_check` 只管性能。2026-09-26 那次
`kill_floor` 在静息帧把整个下奶白肚皮抠掉（单帧 31140 px，占剪影 10%），
洞和外部连通 ⇒ 外轮廓反而"更小更乖"，四道闸门全绿。我自己先用
`binary_fill_holes` 也只抓到两腿之间那 2108 px 的**封闭**孔，对通外的缺口全瞎。

判据（唯一一条，简单且不自证）：
    某个像素**输出 alpha≈0**，但它在源图里的颜色**一点都不像背景** ⇒ 这是身体被抠掉了。
背景模型直接复用 `vid_to_seq.bg_fit`（边框环取样 + 多项式最小二乘 + 迭代剔群点），
所以渐变棚拍地也能建模；真的背景残留会落在"像背景"一侧，不会被误报。

用法：
    python tools/seq_body_loss_check.py wave --src assets/gen/wave3/raw
"""
import argparse
import io
import json
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
TOOLS = os.path.join(ROOT, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

from core.rig import frame_key                                   # noqa: E402
from vid_to_seq import bg_fit                                     # noqa: E402


def check(seq_dir, src_dir, src_box, alpha_dead=24, bg_tol=60,
          min_px=400, report=8):
    """返回 (每帧最大"不像背景的死像素"连通块, 明细列表)。"""
    from scipy import ndimage
    names = sorted([n for n in os.listdir(seq_dir) if n.endswith(".png")],
                   key=frame_key)
    srcs = sorted([n for n in os.listdir(src_dir)
                   if n.lower().endswith(".png")], key=frame_key)
    if len(names) != len(srcs):
        print("!! 帧数不符：序列 %d / 源 %d" % (len(names), len(srcs)))
    x0, y0, x1, y1 = src_box
    rows = []
    for i, fn in enumerate(names):
        if i >= len(srcs):
            break
        a = np.asarray(Image.open(os.path.join(seq_dir, fn)).convert("RGBA"))
        al = a[..., 3]
        src = np.asarray(Image.open(os.path.join(src_dir, srcs[i])).convert("RGB")
                         ).astype(np.float32)[y0:y0 + al.shape[0],
                                              x0:x0 + al.shape[1]]
        if src.shape[0] != al.shape[0] or src.shape[1] != al.shape[1]:
            print("!! 第 %d 帧尺寸对不上：序列 %s 源 %s" % (i, al.shape, src.shape))
            break
        bg = bg_fit(src)
        d = np.abs(src - bg).max(2)               # 离背景越远越像"身体"
        # ★ 只看"离拟合背景多远"会把**阴影里的地面**当成身体。实测两腿之间那
        #   块地面源色 (33,110,63)、拟合背景 (88,135,84)，最大通道差 p90=82，
        #   超过 bg_tol=60 就被误报成"身体被抠掉"（573 px/帧、69/97 帧）。
        #   阴影只是变暗，**不会变不绿**，所以再加一条绿度：比同位置背景更不绿
        #   才算身体。奶白肚皮 (165,166,158) 的 g-max(r,b)=+1，同位置背景是 +47，
        #   差 -46 ⇒ 照样报；阴影地面 +47 vs +47 ⇒ 差 0 ⇒ 不报。
        gness = lambda x: x[..., 1] - np.maximum(x[..., 0], x[..., 2])
        dead = (al <= alpha_dead) & (d > bg_tol) & ((gness(src) - gness(bg)) < -20)
        if not dead.any():
            rows.append((i, 0, None))
            continue
        lab, k = ndimage.label(dead)
        sz = ndimage.sum(dead, lab, range(1, k + 1))
        j = int(np.argmax(sz)) + 1
        c = np.where(lab == j)
        rows.append((i, int(sz[j - 1]),
                     (int(c[1].min()), int(c[0].min()),
                      int(c[1].max()), int(c[0].max()))))
    bad = [r for r in rows if r[1] > min_px]
    return rows, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name", help="rig/seq 下的序列名")
    ap.add_argument("--src", required=True, help="抽帧原图目录")
    ap.add_argument("--bg-tol", type=int, default=60,
                    help="离拟合背景面的最大通道差，超过=肯定不是背景（默认 60）")
    ap.add_argument("--min-px", type=int, default=400,
                    help="单帧死像素连通块超过这个数就报（默认 400）")
    args = ap.parse_args()

    sd = os.path.join(ROOT, "rig", "seq", args.name)
    with io.open(os.path.join(sd, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    src_box = meta.get("src_box") or meta.get("box")
    print("序列 %s  %d 帧  src_box=%s  源 %s"
          % (args.name, meta.get("count"), src_box, args.src))

    rows, bad = check(sd, os.path.join(ROOT, args.src), src_box,
                      bg_tol=args.bg_tol, min_px=args.min_px)
    peak = max((r[1] for r in rows), default=0)
    print("每帧最大「不像背景却被抠掉」连通块：峰值 %d px，超过 %d px 的帧 %d/%d"
          % (peak, args.min_px, len(bad), len(rows)))
    for i, n, bb in sorted(bad, key=lambda r: -r[1])[:8]:
        print("   f_%03d  %6d px  bbox x[%d,%d] y[%d,%d]" % (i, n, bb[0], bb[2], bb[1], bb[3]))
    if bad:
        print("判定: **不通过** —— 有身体像素被抠掉（不是背景残留）")
        return 1
    print("判定: 通过（没有『不像背景却被抠掉』的成片像素）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
