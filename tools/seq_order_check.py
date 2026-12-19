# -*- coding: utf-8 -*-
"""验证 rig/seq/<名>/ 的帧序：装载序必须等于时间序。

Rig 用 core.rig.frame_key 的数字序装载（`sorted()` 的字符串序会把 f_100 排到
f_11 前面）。这里量两件事：

1. 硬错 —— 帧名解析不出序号、序号重复、序号断档。这类错 frame_key 也救不了，
   表现是序列少帧/跳帧，退出码 1。
2. 软证据 —— 字符串序 vs 数字序的"相邻帧平均绝对差"（alpha 加权）。真序下相邻
   帧画面几乎一样，错序会频繁跳到时间上很远的帧，均值越大越糟。仅报告。
"""
import os
import re
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import frame_key                                   # noqa: E402

SEQS = ("wave", "hop")


def load(d, names):
    return [np.asarray(Image.open(os.path.join(d, n)).convert("RGBA"),
                       dtype=np.float32) for n in names]


def seq_cost(ims):
    tot = 0.0
    for a, b in zip(ims, ims[1:]):
        w = np.maximum(a[..., 3], b[..., 3]) / 255.0
        tot += float((np.abs(a[..., :3] - b[..., :3]).max(2) * w).mean())
    return tot / max(1, len(ims) - 1)


bad = 0
for nm in SEQS:
    d = os.path.join(ROOT, "rig", "seq", nm)
    if not os.path.isdir(d):
        continue
    pngs = [f for f in os.listdir(d)
            if f.endswith(".png") and not f.startswith("_")]
    idx = [frame_key(f) for f in pngs]

    unparsed = [f for f, i in zip(pngs, idx) if i >= 1 << 30]
    dup = sorted({i for i in idx if idx.count(i) > 1})
    gaps = sorted(set(range(min(idx), max(idx) + 1)) - set(idx)) if idx else []
    if unparsed or dup or gaps:
        bad = 1
        print("%-6s !! 帧名解析失败 %s  重复 %s  断档 %s"
              % (nm, unparsed[:4], dup[:6], gaps[:6]))
        continue

    num_order = sorted(pngs, key=frame_key)
    str_order = sorted(pngs)
    ca = seq_cost(load(d, str_order))
    cb = seq_cost(load(d, num_order))
    print("%-6s %d 帧  序号连续 0..%d  ✔" % (nm, len(pngs), max(idx)))
    print("       Rig 播放的帧号前 12: %s" % [frame_key(f) for f in num_order[:12]])
    if str_order != num_order:
        print("       字符串序会把相邻帧差从 %.2f 抬到 %.2f（%.1f×）—— "
              "frame_key 在这里是必需的" % (cb, ca, ca / max(1e-6, cb)))
    print()

sys.exit(bad)
