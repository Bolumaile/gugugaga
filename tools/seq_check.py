# -*- coding: utf-8 -*-
"""体检 rig/seq/ 里的整帧序列素材：会不会"被画框裁掉"、有没有抠图残色。

为什么要查这两件事：
  1. **贴边**：序列帧来自竖屏 AI 视频，角色在视频里被放得很大。
     如果某帧的不透明像素碰到了帧的**边缘**，就说明该部件在视频里
     已经被画框裁掉了 —— 这就是"竖屏框挡住手"。这种损失事后补不回来，
     只能重出视频（并要求 1:1 / 留边）。
  2. **残色**：绿幕/洋红幕抠图后边缘常留一圈半透明的幕色。
     统计"明显偏绿/偏洋红"的像素，并按帧报出来。

用法：python tools/seq_check.py            # 查全部 seq
     python tools/seq_check.py wave       # 只查某个
"""
import json
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from core.rig import frame_key                        # noqa: E402
SEQ = os.path.join(ROOT, "rig", "seq")


def main():
    names = sys.argv[1:] or sorted(os.listdir(SEQ))
    for name in names:
        d = os.path.join(SEQ, name)
        if not os.path.isdir(d):
            continue
        pngs = sorted((f for f in os.listdir(d) if f.endswith(".png")),
                      key=frame_key)
        if not pngs:
            continue
        edge_px = 0
        edge_frames = []
        green_px = 0
        green_frames = []
        box = None
        for i, p in enumerate(pngs):
            im = Image.open(os.path.join(d, p)).convert("RGBA")
            a = np.asarray(im)
            fg = a[..., 3] > 40
            if not fg.any():
                continue
            ys, xs = np.nonzero(fg)
            b = (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))
            box = b if box is None else (min(box[0], b[0]), min(box[1], b[1]),
                                         max(box[2], b[2]), max(box[3], b[3]))
            h, w = fg.shape
            n_edge = int(fg[0, :].sum() + fg[-1, :].sum()
                         + fg[:, 0].sum() + fg[:, -1].sum())
            if n_edge:
                edge_px += n_edge
                edge_frames.append((p, n_edge))
            rgb = a[..., :3].astype(np.int16)
            lum = rgb.mean(2)
            if name == "wave":
                # 绿幕：绿的显著高于红蓝
                bad = fg & ((rgb[..., 1] - np.maximum(rgb[..., 0], rgb[..., 2])) > 18)
            else:
                bad = fg & ((rgb[..., 0] > 150) & (rgb[..., 2] > 150)
                            & (rgb[..., 1] < 120))
            ng = int(bad.sum())
            if ng >= 8:
                green_px += ng
                green_frames.append((p, ng, float(lum[bad].mean())))
        print("\n== seq/%s   %d 帧 ==" % (name, len(pngs)))
        if os.path.exists(os.path.join(d, "meta.json")):
            with open(os.path.join(d, "meta.json"), encoding="utf-8") as f:
                m = json.load(f)
            print("   meta box=%s  源尺寸=%s" % (m.get("box"), m.get("src_size")))
        print("   全部帧内容并集 bbox = %s" % (box,))
        print("   贴边像素合计 %d" % edge_px)
        for p, n in edge_frames[:6]:
            print("       贴边 %s : %d px" % (p, n))
        print("   残色像素合计 %d" % green_px)
        for p, n, l in green_frames[:6]:
            print("       残色 %s : %d px  平均亮度 %.0f" % (p, n, l))


if __name__ == "__main__":
    main()
