# -*- coding: utf-8 -*-
"""把导出的 GIF 抽帧拼成一张静态图，便于直观检查动作观感。"""
import os
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def strip(src, out, cols, rows, scale=0.55, bg=(35, 35, 38)):
    im = Image.open(src)
    n = getattr(im, "n_frames", 1)
    total = cols * rows
    frames = []
    for k in range(total):
        i = int(round(k * (n - 1) / max(1, total - 1)))
        im.seek(i)
        f = im.convert("RGB")
        w, h = f.size
        f = f.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
        frames.append(f)
    w, h = frames[0].size
    sheet = Image.new("RGB", (w * cols, h * rows), bg)
    for k, f in enumerate(frames):
        sheet.paste(f, ((k % cols) * w, (k // cols) * h))
    sheet.save(out)
    print("%-46s %sx%s  取 %d 帧 (原 %d 帧)" % (os.path.basename(out), sheet.size[0], sheet.size[1], total, n))


strip(os.path.join(ROOT, "rig/_check/_anim_actions.gif"),
      os.path.join(ROOT, "rig/_check/_strip_actions.png"), 8, 4, 0.55)
strip(os.path.join(ROOT, "rig/_check/_anim_idle.gif"),
      os.path.join(ROOT, "rig/_check/_strip_idle.png"), 6, 2, 0.80)
