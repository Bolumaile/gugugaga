# -*- coding: utf-8 -*-
"""骨骼挥手 vs AI 视频挥手 —— 并排对照动图（左骨骼 / 右视频帧）。

回答的问题只有一个：**大幅肢体动作到底是骨骼的锅，还是素材的锅。**
两边用同样的显示高度、同样的浅色底、同样的时间轴推进，不受抠图质量干扰 ——
右侧故意用**未抠图的原始视频帧**（裁掉背景留白、缩到同一高度），
这样对比的是"动作本身"，不是"抠图效果"。

用法：
  python tools/wave_ab.py [高度=300] [起始帧=88] [结束帧=109]
"""
import glob
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                       # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine               # noqa: E402
from core import actions_skel as A                             # noqa: E402
from tools.rig_showcase import _save_gif, desktop_bg, _font    # noqa: E402

RAW = os.path.join(ROOT, "assets", "gen", "raw")
OUT = os.path.join(ROOT, "rig", "_check", "_wave_ab.gif")
DT = 1 / 60.0
GIF_MS = 30.0


def video_crop(paths, thr=30):
    """视频帧的共用内容框（用高阈值，避开 AI 生成的一圈低对比光晕）。"""
    x0, y0, x1, y1 = 10 ** 9, 10 ** 9, 0, 0
    for p in paths:
        v = np.asarray(Image.open(p).convert("RGB")).astype(np.float32)
        ring = np.concatenate([v[:6].reshape(-1, 3), v[-6:].reshape(-1, 3),
                               v[:, :6].reshape(-1, 3), v[:, -6:].reshape(-1, 3)])
        d = np.abs(v - np.median(ring, 0)).max(2)
        ys, xs = np.nonzero(d > thr)
        x0, y0 = min(x0, int(xs.min())), min(y0, int(ys.min()))
        x1, y1 = max(x1, int(xs.max()) + 1), max(y1, int(ys.max()) + 1)
    return x0, y0, x1, y1


def main():
    H = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    s = int(sys.argv[2]) if len(sys.argv) > 2 else 88
    e = int(sys.argv[3]) if len(sys.argv) > 3 else 109

    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    eng = SkelEngine(IdleDrive(H=H, seed=7))
    eng.play(A.wave_loop(), force=True)

    paths = sorted(glob.glob(os.path.join(RAW, "*.png")))[s - 1:e]
    bx0, by0, bx1, by1 = video_crop(paths)
    vh = by1 - by0
    print("视频内容框 (%d,%d)-(%d,%d)  %dx%d" % (bx0, by0, bx1, by1, bx1 - bx0, vh))

    # 视频帧 -> 缩放到"角色高度 = rig 的角色高度"
    vimgs = []
    for p in paths:
        c = Image.open(p).convert("RGB").crop((bx0, by0, bx1, by1))
        sc = rig.h / float(vh)
        c = c.resize((max(1, int(round(c.width * sc))), rig.h), Image.LANCZOS)
        vimgs.append(c)
    vfps = 24.0

    total = 2.0
    frames = []
    t = 0.0
    while t < total - 1e-9:
        eng.step(DT)
        li = rig.render(eng.nested())
        panel = desktop_bg(li.width, li.height)
        panel.paste(li, (0, 0), li)

        # 右：按照视频自身的 fps 取帧
        vi = int(round(t * vfps)) % len(vimgs)
        rp = desktop_bg(li.width, li.height)
        c = vimgs[vi]
        rp.paste(c, ((rp.width - c.width) // 2, (rp.height - c.height) // 2))

        sh = Image.new("RGBA", (li.width * 2 + 16, li.height), (0, 0, 0, 0))
        sh.paste(panel, (0, 0))
        sh.paste(rp, (li.width + 16, 0))
        d = ImageDraw.Draw(sh)
        f = _font(15)
        d.text((8, 4), "骨骼 wave_loop", font=f, fill=(60, 60, 60))
        d.text((li.width + 24, 4), "AI 视频帧（未抠图）", font=f, fill=(60, 60, 60))
        frames.append(sh)
        t += GIF_MS / 1000.0

    n = _save_gif(frames, OUT, frame_ms=int(GIF_MS))
    print("wave A/B  %d 帧  %.2f MB  -> %s" % (len(frames), n / 1048576, OUT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
