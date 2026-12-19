# -*- coding: utf-8 -*-
"""臂根延伸 v2：比较"延伸区域怎么取"，并出洋红底 A/B 图。

上一版 `grow(am,45) & body实心` 的问题：
  · 沿所有方向各扩 45px ⇒ 会往上扩进脖子/下巴，臂一转那块灰就从身体外冒出来；
  · `body实心` 用的是 alpha>=250 原值，被 LANCZOS 一糊，边界外的输出像素
    也会带上 alpha ⇒ 旋转时在轮廓外出现孤立灰点。

这一版加两个约束：
  · `solid` 先**腐蚀 E 像素**——只取"离身体轮廓至少 E 像素"的内部，
    模糊后就不可能溢到轮廓外；
  · 可选再限制"离肩关节 pivot 不超过 R 像素"——延伸只补在铰链附近，
    正是弯折时最需要连着肉的地方。

用法：
  python tools/extend_arm_variants.py            # 出对照表 + 举手 A/B 图
  python tools/extend_arm_variants.py --apply V2 # 把某个变体写回 rig/
"""
import os
import sys
import shutil
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                       # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine               # noqa: E402
from core import actions_skel as A                             # noqa: E402
from tools.seam_probe import analyze                           # noqa: E402

RIG = os.path.join(ROOT, "rig")
OUT = os.path.join(RIG, "_check")
ORPHAN = os.path.join(RIG, "_orphan")
H = 360
DT = 1 / 60.0
SOLID, A_ON, N = 250, 40, 45
# pivot（像素占比）取自 tools/rig_params.py 的 BONES 定义口径，源图坐标
PIVOT_SRC = {"l": (88.0, 557.0), "r": (500.0, 557.0)}
PROBE = [("举手", A.arms_up), ("伸懒腰", A.stretch),
         ("敬礼", A.auto_salute), ("抱自己", A.hug_self),
         ("转一圈", A.click_body_spin)]


def _font(size=15):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def grow(m, r):
    im = Image.fromarray((m * 255).astype(np.uint8), "L")
    for _ in range(r):
        im = im.filter(ImageFilter.MaxFilter(3))
    return np.asarray(im) > 40


def erode(m, r):
    im = Image.fromarray((m * 255).astype(np.uint8), "L")
    for _ in range(r):
        im = im.filter(ImageFilter.MinFilter(3))
    return np.asarray(im) > 40


def make_variants(side, am, a, solid, src_xy):
    base = grow(am, N)
    px, py = PIVOT_SRC[side]
    yy, xx = np.mgrid[0:a.shape[0], 0:a.shape[1]]
    rad = np.hypot(xx - px, yy - py)
    s_e = erode(solid, 10)
    return {
        "V1 grow45&实心": base & solid & (a == 0),
        "V2 +腐蚀10   ": base & s_e & (a == 0),
        "V3 +pivot R80": base & s_e & (a == 0) & (rad <= 80),
        "V4 +pivot R55": base & s_e & (a == 0) & (rad <= 55),
    }


def probe_worst(rig):
    out = []
    for label, fn in PROBE:
        eng = SkelEngine(IdleDrive(H=H, seed=3))
        eng.play(fn(), force=True)
        dur = eng.action.duration
        step = max(1, int(dur / DT) // 14)
        mp = mh = mc = 0
        for i in range(int(dur / DT) + 1):
            eng.step(DT)
            if i % step:
                continue
            p, hh, c, _ = analyze(rig.render(eng.nested()))
            if (p, hh, c) > (mp, mh, mc):
                mp, mh, mc = p, hh, c
        out.append((label, mp, mh, mc))
    return out


def build(tmp, A_, body, exts):
    for s in ("l", "r"):
        out = A_[s].copy()
        out[exts[s]] = body[exts[s]]
        Image.fromarray(out, "RGBA").save(os.path.join(tmp, "arm_%s.png" % s))


def ab_sheet(rig0, rig1, label, fn, name):
    """洋红底：上排=旧，下排=新，取该动作最明显的 5 帧。"""
    eng = SkelEngine(IdleDrive(H=H, seed=3))
    eng.play(fn(), force=True)
    dur = eng.action.duration
    step = max(1, int(dur / DT) // 24)
    frames = []
    for i in range(int(dur / DT) + 1):
        eng.step(DT)
        if i % step or len(frames) >= 6:
            continue
        frames.append(eng.nested())
    if not frames:
        return None
    tw, th = 168, 168
    sh = Image.new("RGB", (tw * len(frames) + 8, th * 2 + 46), (245, 245, 245))
    d = ImageDraw.Draw(sh)
    f = _font()
    d.text((6, 4), "%s  上=旧   下=新（臂根延伸）" % label, font=f, fill=(20, 20, 20))
    for j, pose in enumerate(frames):
        for r, rig in enumerate((rig0, rig1)):
            im = rig.render(pose)
            bg = Image.new("RGB", im.size, (255, 0, 255))
            bg.paste(im, (0, 0), im)
            W, Hh = bg.size
            box = (int(W * 0.14), int(Hh * 0.30), int(W * 0.86), int(Hh * 0.80))
            sh.paste(bg.crop(box).resize((tw, th), Image.LANCZOS),
                     (4 + j * tw, 24 + r * th))
    p = os.path.join(OUT, "_%s.png" % name)
    sh.save(p)
    print("-> %s" % p)
    return p


def main():
    body = np.array(Image.open(os.path.join(RIG, "body.png")).convert("RGBA"))
    solid = body[..., 3] >= SOLID
    A_ = {s: np.array(Image.open(os.path.join(RIG, "arm_%s.png" % s))
                      .convert("RGBA")) for s in ("l", "r")}
    am = {s: A_[s][..., 3] > A_ON for s in ("l", "r")}
    V = {s: make_variants(s, am[s], A_[s][..., 3], solid, None) for s in ("l", "r")}
    names = list(V["l"].keys())

    r0 = Rig(RIG, work_h=H)
    b0 = probe_worst(r0)
    print("基线            " + "  ".join("%s p%d/h%d/c%d" % t for t in b0))

    scores = {}
    for nm in names:
        tmp = tempfile.mkdtemp(prefix="gugugaga_v2_")
        for fn in os.listdir(RIG):
            if fn.endswith(".png") or fn == "_stack.json":
                shutil.copy2(os.path.join(RIG, fn), os.path.join(tmp, fn))
        build(tmp, A_, body, {s: V[s][nm] for s in ("l", "r")})
        tot = sum(int(V[s][nm].sum()) for s in ("l", "r"))
        r1 = Rig(tmp, work_h=H)
        # 静息：只看"肉眼可见"的差（通道差>24 且新 alpha>64）
        a = np.asarray(r0.render({}), np.int16)
        b = np.asarray(r1.render({}), np.int16)
        dv = np.abs(a - b).max(2)
        vis = int(((dv > 24) & (b[..., 3] > 64)).sum())
        pr = probe_worst(r1)
        score = sum(t[1] * 1000 + t[2] for t in pr)
        scores[nm] = score
        print("%s ext=%6d 静息可见差 %4d  %s"
              % (nm, tot, vis, "  ".join("%s p%d/h%d/c%d" % t for t in pr)))
        if nm == names[1]:
            r1.save = None
            ab_sheet(r0, r1, "举手", A.arms_up, "extend_v2_armsup")
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n基线得分 %d" % sum(t[1] * 1000 + t[2] for t in b0))
    for nm in names:
        print("  %s 得分 %d %s" % (nm, scores[nm],
                                 "✔ 改善" if scores[nm] < sum(
                                     t[1] * 1000 + t[2] for t in b0) else "—"))


if __name__ == "__main__":
    main()
