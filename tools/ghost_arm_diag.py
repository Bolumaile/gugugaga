# -*- coding: utf-8 -*-
"""诊断两个现象的证据图：

  A. "残影" —— 是不是 plant_feet 把脚从身体上摘下来造成的错位
  B. "手臂切割平移" —— 是不是硬切图层做面内旋转的几何问题

为什么要写这个：
  之前几轮都在"调参数"，没先把现象拆成可测量的量。这里把两种后处理
  分别关掉，同帧对比，看差在哪 —— 归属清楚之后再决定改什么。

输出：rig/_check/_diag_ghost_arm.png
用法：python tools/ghost_arm_diag.py
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                  # noqa: E402
from core import anim_skel as AS                          # noqa: E402
from core import actions_skel as A                        # noqa: E402

OUT = os.path.join(ROOT, "rig", "_check")
DT = 1 / 60.0
H = 460


def font(sz):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, sz)
            except Exception:
                pass
    return ImageFont.load_default()


def checker(w, h, q=12):
    yy, xx = np.mgrid[0:h, 0:w]
    m = ((yy // q + xx // q) % 2).astype(bool)
    a = np.zeros((h, w, 3), np.uint8)
    a[..., :] = (240, 240, 246)
    a[m] = (216, 216, 226)
    return Image.fromarray(a, "RGB")


def on_checker(im):
    bg = checker(im.width, im.height)
    bg.paste(im, (0, 0), im)
    return bg


def run(fn, n_frames, plant=True, follow=True, lag=True, sample=1):
    """跑一个动作，返回 [(i, RGBA)]。可分别关掉三种后处理。"""
    eng = AS.SkelEngine(AS.IdleDrive(H=H, seed=4))
    keep_plant, keep_gain = AS.plant_feet, dict(AS.FT_GAIN)
    if not plant:
        AS.plant_feet = lambda p, h: None
    if not follow:
        eng.ft.apply = lambda p, dt: None
    if not lag:
        keep_lag, AS.BONE_LAG = AS.BONE_LAG, {}
    eng.play(fn(), force=True)
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    out = []
    for i in range(n_frames):
        eng.step(DT)
        if i % sample == 0:
            out.append((i, rig.render(eng.nested())))
    AS.plant_feet, AS.FT_GAIN = keep_plant, keep_gain
    if not lag:
        AS.BONE_LAG = keep_lag
    return rig, out


def strip(items, box, labels, zoom=2, cols=None):
    """把 (标签, RGBA) 列表裁同一区域、拼成网格"""
    tiles = []
    for lab, im in items:
        c = im.crop(box)
        bg = checker(c.width, c.height)
        bg.paste(c, (0, 0), c)
        t = bg.resize((c.width * zoom, c.height * zoom), Image.LANCZOS)
        d = ImageDraw.Draw(t)
        d.text((4, 3), lab, font=font(15), fill=(200, 40, 40))
        tiles.append(t)
    cols = cols or len(tiles)
    rows = (len(tiles) + cols - 1) // cols
    tw, th = tiles[0].size
    W = cols * (tw + 6) + 6
    Hh = rows * (th + 6) + 6
    sh = Image.new("RGB", (W, Hh), (255, 255, 255))
    for k, t in enumerate(tiles):
        r, c = divmod(k, cols)
        sh.paste(t, (6 + c * (tw + 6), 6 + r * (th + 6)))
    return sh


def main():
    os.makedirs(OUT, exist_ok=True)
    sheets = []

    # ---------------- A. 脚 vs 身：plant_feet 的归因 ----------------
    N = 26
    rig, with_plant = run(A.wave_loop, N, plant=True, sample=3)
    _, without = run(A.wave_loop, N, plant=False, sample=3)
    _, no_ft = run(A.wave_loop, N, plant=True, follow=False, sample=3)

    CW, CHc = rig.canvas_w, rig.canvas_h
    feet = (int(CW * 0.24), int(CHc * 0.74), int(CW * 0.76), int(CHc * 0.98))
    items = []
    for k in range(len(with_plant)):
        items.append(("有踩地  f%d" % with_plant[k][0], with_plant[k][1]))
        items.append(("无踩地  f%d" % without[k][0], without[k][1]))
    sheets.append(("A  【挥手】下半身：每 2 格一组，左=当前(开踩地) 右=关掉踩地",
                   strip(items, feet, None, zoom=2, cols=6)))

    # ---------------- B. 手臂面内旋转的几何问题 ----------------
    rig0 = Rig(os.path.join(ROOT, "rig"), work_h=H)
    arm_items = []
    for ang in (0, 15, 30, 45, 60):
        im = rig0.render({"arm_l": {"rot": float(ang)}})
        arm_items.append(("arm_l %d°" % ang, im))
    for ang in (0, -30, -60):
        im = rig0.render({"arm_r": {"rot": float(ang)}})
        arm_items.append(("arm_r %d°" % ang, im))
    body = (int(CW * 0.02), int(CHc * 0.34), int(CW * 0.98), int(CHc * 0.80))
    sheets.append(("B  【手臂纯骨骼旋转】看左侧鳍：0°是自然的鳍形，一转就成了带直边的黑板",
                   strip(arm_items, body, None, zoom=1, cols=4)))

    # ---------------- C. 脸部：表情交叉渐变期间有没有重影 ----------------
    rig2 = Rig(os.path.join(ROOT, "rig"), work_h=H)
    face_items = []
    for a in (0.0, 0.25, 0.5, 0.75, 1.0):
        # face_fix 吃的是**扁平**姿态字典，喂嵌套字典会原样留下一堆没用的键
        flat = {"ex_smile.alpha": a}
        AS.face_fix(flat, H)
        nested = {}
        for k, v in flat.items():
            b, c = k.rsplit(".", 1)
            nested.setdefault(b, {})[c] = v
        face_items.append(("ex_smile=%.2f" % a, rig2.render(nested)))
    fbox = (int(CW * 0.28), int(CHc * 0.20), int(CW * 0.72), int(CHc * 0.44))
    sheets.append(("C  【表情交叉渐变】alpha 0→1 逐档：眼睛淡出与笑眼补丁是否同时可见（重影）",
                   strip(face_items, fbox, None, zoom=3, cols=5)))

    # 拼总图
    W = max(s.width for _, s in sheets) + 12
    Hh = sum(s.height + 34 for _, s in sheets) + 12
    big = Image.new("RGB", (W, Hh), (252, 252, 254))
    d = ImageDraw.Draw(big)
    y = 6
    for title, s in sheets:
        d.text((8, y), title, font=font(17), fill=(20, 20, 30))
        y += 30
        big.paste(s, (6, y))
        y += s.height + 4
    path = os.path.join(OUT, "_diag_ghost_arm.png")
    big.save(path)
    print("->", path, big.size)
    return path


if __name__ == "__main__":
    main()
