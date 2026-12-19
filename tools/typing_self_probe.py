# -*- coding: utf-8 -*-
"""看图 + 量数：auto_typing_self 的中段帧到底像不像在敲键盘。

三张证据，都叠了底色（直接 convert("RGB") 会把 alpha 只有 20 的白边显示成
实心白线，看出根本不存在的"白条"，踩过）：
  _typing_self_strip.png   起手→收尾 8 格全身
  _typing_self_belly.png   腹前键区放大，看两指尖是否对称、肩有没有脱开
  _typing_self_vs_ref.png  和 assets/ref/typing_sit.png 并排对构图

用法：python tools/typing_self_probe.py
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig, LAYER_BONE                        # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine            # noqa: E402
from core import actions_skel as A                          # noqa: E402

OUT = os.path.join(ROOT, "rig", "_check")
H = int(os.environ.get("ACT_H", "440"))
DT = 1 / 60.0
ALPHA_ON = 24
# 腹前键区：围巾下沿到脚之间，横向留出两条前肢的全部活动范围
BELLY = (188, 366, 412, 502)

BG_A = np.array((244, 242, 247), dtype=np.float32)
BG_B = np.array((216, 214, 224), dtype=np.float32)


def flatten(im, w, h):
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    bg = Image.fromarray(
        np.repeat((BG_A[None, None, :] * (1 - t) + BG_B[None, None, :] * t),
                  w, axis=1).astype(np.uint8), "RGB")
    bg.paste(im, (0, 0), im)
    return bg


def font(size=15):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def engine():
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    return rig, SkelEngine(IdleDrive(H=H, seed=3))


def pose_at(eng, u):
    act = A.auto_typing_self()
    eng.play(act, force=True)
    for _ in range(max(1, int(round(u * act.duration / DT)))):
        eng.step(DT)
    return eng.nested()


def iso(rig, pose, layer):
    """只留 layer 可见 —— 量它自己的像素，不被别的层骗到。

    必须把**所有**骨骼写进 pose：world_matrices 对不在 pose 里的骨骼取 alpha
    缺省 1.0，漏掉谁谁就整层露出来（第一版因此量成了全身轮廓）。
    走 pose 而不是改 rig._alpha：render 第一件事就是 world_matrices(pose)，
    那会把 _alpha 整个重算一遍，事后改等于白改。
    """
    bone = LAYER_BONE.get(layer, layer)
    p = {n: {"alpha": 1.0 if n == bone else 0.0} for n, _ in rig._bones}
    for k, v in pose.items():
        if isinstance(v, dict) and k in p:
            p[k].update(v)
            p[k]["alpha"] = 1.0 if k == bone else 0.0
    a = np.asarray(rig.render(p).convert("RGBA"))[:, :, 3]
    ys, xs = np.nonzero(a > ALPHA_ON)
    if not len(xs):
        return None
    sel = ys >= np.percentile(ys, 88)      # 最下 12% 像素的重心 = 指尖
    return (int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max()),
            float(xs[sel].mean()), float(ys[sel].mean()))


def fmt(b):
    return "none" if b is None else \
        "x %3d..%3d y %3d..%3d tip=(%.0f,%.0f)" % b


def sheet(rows, path, lab_w=74):
    """rows: [(标签, [Image,...])] → 一行一格"""
    tw, th = rows[0][1][0].size
    pad = 5
    W = lab_w + len(rows[0][1]) * (tw + pad) + pad
    s = Image.new("RGB", (W, th + 2 * pad), (240, 238, 243))
    d = ImageDraw.Draw(s)
    f = font()
    for i, (lab, ims) in enumerate(rows):
        y = pad + i * (th + pad) if len(rows) > 1 else pad
        d.text((4, y + th // 2), lab, font=f, fill=(40, 36, 50))
        for j, im in enumerate(ims):
            s.paste(im, (lab_w + pad + j * (tw + pad), y))
    s.save(path)
    print("->", path, s.size)


def main():
    rig, eng = engine()
    CW, CH = rig.canvas_w, rig.canvas_h
    cx = CW / 2.0
    f = font()

    us = (0.0, 0.10, 0.20, 0.40, 0.55, 0.70, 0.88, 1.0)
    cells, rows = [], []
    print("canvas %dx%d centre x=%.1f" % (CW, CH, cx))
    for u in us:
        p = pose_at(eng, u)
        bl, br = iso(rig, p, "arm_l"), iso(rig, p, "arm_r")
        im = flatten(rig.render(p), CW, CH)
        d = ImageDraw.Draw(im)
        tipL = (bl[4], bl[5]) if bl else (0.0, 0.0)
        tipR = (br[4], br[5]) if br else (0.0, 0.0)
        for xy in (tipL, tipR):
            d.ellipse([xy[0] - 3, xy[1] - 3, xy[0] + 3, xy[1] + 3],
                      outline=(210, 40, 90), width=2)
        cells.append(im)
        rows.append((im.crop(BELLY).resize(((BELLY[2] - BELLY[0]) * 2,
                                            (BELLY[3] - BELLY[1]) * 2),
                                           Image.LANCZOS)))
        sym = ("对称差 %.0fpx" % abs((cx - tipL[0]) - (tipR[0] - cx))
               if bl and br else "-")
        # 顺手报眼睛 alpha：这格曾经"看着像闭眼"其实是 ex_smirk 把真眼淡到 0.12。
        # 不列出来的话，眨眼和 bug 在图上长得一模一样，分不出来。
        ea = (p.get("eye_l") or {}).get("alpha", 1.0)
        es = (p.get("ex_smirk_l") or {}).get("alpha", 0.0)
        print("u=%.2f  arm_l[%s]  arm_r[%s]  %s  高差 %.0f  眼α=%.2f 眯补丁=%.2f" % (
            u, fmt(bl), fmt(br), sym,
            abs(tipL[1] - tipR[1]) if bl and br else -1, ea, es))
    sheet([("全身", cells)], os.path.join(OUT, "_typing_self_strip.png"))
    sheet([("键区×2", rows)], os.path.join(OUT, "_typing_self_belly.png"))

    # 和参考图并排：只比"两只手在哪、头有没有低下去"，不比画风
    ref = Image.open(os.path.join(ROOT, "assets", "ref", "typing_sit.png"))
    ref = ref.convert("RGBA")
    ref.thumbnail((CW, CH), Image.LANCZOS)
    rb = flatten(ref, *ref.size)
    mid = flatten(rig.render(pose_at(eng, 0.5)), CW, CH)
    h = max(rb.height, mid.height) + 26
    cmp_ = Image.new("RGB", (rb.width + mid.width + 30, h), (240, 238, 243))
    d = ImageDraw.Draw(cmp_)
    d.text((8, 4), "参考 assets/ref/typing_sit.png", font=f, fill=(40, 36, 50))
    d.text((rb.width + 22, 4), "骨骼 auto_typing_self u=0.5", font=f, fill=(40, 36, 50))
    cmp_.paste(rb, (8, 22))
    cmp_.paste(mid, (rb.width + 22, 22))
    pth = os.path.join(OUT, "_typing_self_vs_ref.png")
    cmp_.save(pth)
    print("->", pth, cmp_.size)


if __name__ == "__main__":
    main()
