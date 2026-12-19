# -*- coding: utf-8 -*-
"""验证 Rig 里 hop 序列的归一化：静息身高是否 = 角色本体高、脚底是否落在脚线、
跳跃最高点是否还在画布内（不被 1:1 画布裁掉）。

用法：python tools/seq_fit_check.py
"""
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                       # noqa: E402

RIG = os.path.join(ROOT, "rig")
H = 300


def bbox(im, th=16):
    a = np.asarray(im)[..., 3]
    ys, xs = np.nonzero(a > th)
    if not len(ys):
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def main():
    r = Rig(RIG, work_h=H)
    print("画布 %dx%d   角色框 h=%d   pad_l=%d pad_t=%d pad_b=%d"
          % (r.canvas_w, r.canvas_h, r.h, r.pad_l, r.pad_t, r.pad_b))
    foot = r.pad_t + r.h
    print("脚线 y = %d   画布底 %d" % (foot, r.canvas_h - 1))
    print()

    # 骨骼静息（作为尺寸基准）
    b0 = bbox(r.render({}))
    h0 = b0[3] - b0[1] + 1
    print("骨骼静息     内容 bbox x[%d,%d] y[%d,%d]  高 %d  底 %d"
          % (b0[0], b0[2], b0[1], b0[3], h0, b0[3]))

    for seq in ("hop", "wave"):
        if seq not in r.seqs:
            continue
        n = len(r.seqs[seq])
        print("\n== seq/%s  %d 帧 ==" % (seq, n))
        rows = []
        for i in range(n):
            b = bbox(r.render({"__frame": {"seq": seq, "idx": i, "alpha": 1.0,
                                           "only": 1.0}}))
            rows.append((i, b, b[3] - b[1] + 1))
        hs = np.array([x[2] for x in rows])
        tops = np.array([x[1][1] for x in rows])
        bots = np.array([x[1][3] for x in rows])
        print("   内容高  %d~%d（中位 %d，= 静息的 %.0f%%）"
              % (hs.min(), hs.max(), int(np.median(hs)),
                 100.0 * np.median(hs) / h0))
        print("   顶 y    %d~%d        底 y %d~%d（脚线 %d）"
              % (tops.min(), tops.max(), bots.min(), bots.max(), foot))
        dist = min(int(tops.min()), r.canvas_h - 1 - int(bots.max()),
                   int(np.array([x[1][0] for x in rows]).min()),
                   r.canvas_w - 1 - int(np.array([x[1][2] for x in rows]).max()))
        print("   距画布边缘最近 %d px   %s"
              % (dist, "✔ 不出框" if dist >= 0 else "✘ 被裁"))
        # 静息帧（第 0 帧）脚底是否落在脚线上
        print("   第 0 帧 底 y = %d（应 ≈ %d，差 %d）"
              % (rows[0][1][3], foot, rows[0][1][3] - foot))
        print("   最高帧 idx=%d 顶 y=%d 底 y=%d"
              % (int(np.argmin(tops)), int(tops.min()), int(bots[int(np.argmin(tops))])))


if __name__ == "__main__":
    main()
