# -*- coding: utf-8 -*-
"""诊断：绿幕源图里，角色主体与"脚下一摊白影"是不是同一个连通域？

如果白影与脚分开 → 直接删掉该连通域即可，输入视频就干净了。
"""
import collections

import numpy as np
from PIL import Image

import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

for name in ("front_green.png", "front_green_pad.png"):
    p = os.path.join(ROOT, "assets", "gen", name)
    a = np.asarray(Image.open(p).convert("RGB")).astype(int)
    H, W, _ = a.shape
    green = (a[..., 1] - a[..., 0] > 40) & (a[..., 1] - a[..., 2] > 40)
    ch = ~green
    seen = np.zeros_like(ch, bool)
    comps = []
    for y0 in range(H):
        for x0 in range(W):
            if ch[y0, x0] and not seen[y0, x0]:
                q = collections.deque([(y0, x0)])
                seen[y0, x0] = True
                pts = []
                while q:
                    y, x = q.popleft()
                    pts.append((y, x))
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < H and 0 <= nx < W and ch[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            q.append((ny, nx))
                comps.append(np.array(pts))
    comps.sort(key=len, reverse=True)
    print("=== %s  连通域 %d 个 ===" % (name, len(comps)))
    for pts in comps[:6]:
        rgb = a[pts[:, 0], pts[:, 1]]
        near_white = ((rgb > 190).all(1)).mean() * 100
        print("   面积 %6d  y[%d,%d] x[%d,%d]  平均RGB %s  近白 %.1f%%"
              % (len(pts), pts[:, 0].min(), pts[:, 0].max(),
                 pts[:, 1].min(), pts[:, 1].max(),
                 rgb.mean(0).round(0).tolist(), near_white))
    print()
