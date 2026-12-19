# -*- coding: utf-8 -*-
"""跟随滞后 / 脚踩地 的**开-关并排对照**动图。

为什么要做这个：
  "贴纸感"是主观判断，光看单版动画说不清改没改好。
  把同一动作在**新引擎**和**旧引擎**下各跑一遍、左右并排，
  一眼就能看出差别（尤其是转身/侧倾/挥手这种原来"整块平移"的动作）。

左 = 旧（关掉 FollowThrough + plant_feet）
右 = 新（开启）

用法：python tools/lag_ab.py            # 默认几个动作
      python tools/lag_ab.py 害羞 摸头
输出：rig/_check/_lag_ab.gif
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                       # noqa: E402
from core import anim_skel as AS                               # noqa: E402
from core import actions_skel as A                             # noqa: E402

OUT = os.path.join(ROOT, "rig", "_check")
DT = 1 / 60.0
H = int(os.environ.get("AB_H", "240"))

SHOW = {
    "害羞": A.emote_shy,
    "摸头": A.click_head_pat,
    "转身": A.turn_body,
    "挥手": A.wave_loop,
    "侧倾": A.lean,
    "开心": A.emote_happy,
}

BG_TOP = (245, 243, 248)
BG_BOT = (218, 216, 226)


def font(size):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'msyhbd.ttc')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def backdrop(w, h):
    a = np.array(BG_TOP, dtype=np.float32)
    b = np.array(BG_BOT, dtype=np.float32)
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    return Image.fromarray(
        np.repeat((a[None, None, :] * (1 - t) + b[None, None, :] * t), w, axis=1)
        .astype(np.uint8), "RGB")


def run(rig, fn, H, legacy):
    """跑一遍动作，返回 30fps 的 RGBA 帧列表。legacy=True 时关掉新后处理。"""
    eng = AS.SkelEngine(AS.IdleDrive(H=H, seed=5))
    if legacy:
        eng.ft.apply = lambda p, dt: None
        AS.plant_feet, keep = (lambda p, HH: None), AS.plant_feet
    eng.play(fn(), force=True)
    act = eng.action
    frames = []
    n = int((act.duration + 0.30) / DT)
    for i in range(n):
        eng.step(DT)
        if i % 2 == 0:
            frames.append(rig.render(eng.nested()))
    if legacy:
        AS.plant_feet = keep
    return frames


def main():
    names = sys.argv[1:] or ["害羞", "摸头", "转身", "挥手"]
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    CW, CH = rig.canvas_w, rig.canvas_h
    lab_h, gap = 30, 14

    out = []
    for lab in names:
        fn = SHOW.get(lab) or getattr(A, lab, None)
        if fn is None:
            print("跳过（找不到）", lab)
            continue
        old = run(rig, fn, H, True)
        new = run(rig, fn, H, False)
        n = min(len(old), len(new))
        print("  · %-6s %d 帧" % (lab, n))
        for i in range(n):
            tile = backdrop(2 * CW + gap, CH + lab_h)
            tile.paste(old[i], (0, lab_h), old[i])
            tile.paste(new[i], (CW + gap, lab_h), new[i])
            d = ImageDraw.Draw(tile)
            f = font(17)
            d.text((6, 4), "%s  旧（无跟随滞后）" % lab, font=f, fill=(120, 70, 70))
            d.text((CW + gap + 6, 4), "%s  新（跟随滞后+脚踩地）" % lab,
                   font=f, fill=(50, 90, 120))
            d.line([(CW + gap // 2, 0), (CW + gap // 2, CH + lab_h)],
                   fill=(200, 196, 210), width=1)
            out.append(tile)
        # 每个动作之间垫几帧
        out += [out[-1]] * 4

    p = os.path.join(OUT, "_lag_ab.gif")
    os.makedirs(OUT, exist_ok=True)
    pal = [f.convert("P", palette=Image.ADAPTIVE, colors=128,
                     dither=Image.FLOYDSTEINBERG) for f in out]
    pal[0].save(p, save_all=True, append_images=pal[1:],
                duration=int(1000 / 15), loop=0, optimize=True, disposal=2)
    print("-> %s  %d 帧  %.2f MB  %s" % (p, len(out),
                                        os.path.getsize(p) / 1048576.0,
                                        pal[0].size))


if __name__ == "__main__":
    main()
