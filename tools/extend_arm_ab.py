# -*- coding: utf-8 -*-
"""看 RAD 不同取值在几个动作上的"洞/散块"长什么样（洋红底，取最差帧）。

★ 基线必须取**原始臂层**，不能用 `rig/arm_*.png` ——
  那是已经延伸过的，再延伸一次就是"双重延伸"，会得出错误的乐观结论（踩过）。
  默认从 `rig/_orphan/arm_*_pre_extend_*.png` 里找最早的一份当原始。
  也可以 `--from <某个目录>` 指定。

可视化配色（`seam_probe.analyze`）：
  洋红=透明   蓝=连着的身体   红=被轮廓包住的背景(洞)   绿/黄=脱离身体的小块

用法：
  python tools/extend_arm_ab.py                     # 比较 r80 / r130
  python tools/extend_arm_ab.py -r 80,160
"""
import glob
import json
import os
import sys
import shutil
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig, BONES                                # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine               # noqa: E402
from core import actions_skel as A                             # noqa: E402
from tools.seam_probe import analyze                           # noqa: E402

RIG = os.path.join(ROOT, "rig")
OUT = os.path.join(RIG, "_check")
H, DT = 300, 1 / 60.0
SOLID, A_ON, N, EROD = 250, 40, 45, 10
# 画布尺寸从 _stack.json 读，**不要写死**（内容框 2026-09-24 已由 588x1102 变为 622x1108）
_CW, _CH = json.load(open(os.path.join(RIG, "_stack.json"), encoding="utf-8"))["canvas"]
PIVOT = {n.split("_")[1]: (pv[0] * _CW, pv[1] * _CH)
         for n, p, pv in BONES if n in ("arm_l", "arm_r")}
CASES = [("站立", A.transition_stand), ("蹲下", A.auto_squat),
         ("挥手", A.wave_video), ("鞠躬", A.bow)]


def origin_arm(side):
    """原始（未延伸）臂层路径：_orphan 里最早的一份。"""
    if "--from" in sys.argv:
        return os.path.join(sys.argv[sys.argv.index("--from") + 1],
                            "arm_%s.png" % side)
    hits = sorted(glob.glob(
        os.path.join(RIG, "_orphan", "arm_%s_pre_extend_*.png" % side)))
    if not hits:
        raise SystemExit("找不到原始臂层备份 rig/_orphan/arm_%s_pre_extend_*.png"
                         % side)
    return hits[0]


def _font(s=14):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, s)
            except Exception:
                pass
    return ImageFont.load_default()


def morph(m, r, mode):
    im = Image.fromarray((m * 255).astype(np.uint8), "L")
    f = ImageFilter.MaxFilter(3) if mode == "max" else ImageFilter.MinFilter(3)
    for _ in range(r):
        im = im.filter(f)
    return np.asarray(im) > 40


def worst_frame(rig, fn):
    eng = SkelEngine(IdleDrive(H=H, seed=3))
    eng.play(fn(), force=True)
    dur = eng.action.duration
    step = max(1, int(dur / DT) // 16)
    best, bt = None, 0.0
    for i in range(int(dur / DT) + 1):
        eng.step(DT)
        if i % step:
            continue
        im = rig.render(eng.nested())
        p, hh, c, vis = analyze(im)
        if best is None or (p, hh) > best:
            best, bt, bvis = (p, hh), i * DT, vis
    return best, bt, bvis


def main():
    body = np.array(Image.open(os.path.join(RIG, "body.png")).convert("RGBA"))
    A_ = {s: np.array(Image.open(origin_arm(s)).convert("RGBA"))
          for s in ("l", "r")}
    s_e = morph(body[..., 3] >= SOLID, EROD, "min")
    rads = [80, 130]
    if "-r" in sys.argv:
        rads = [int(x) for x in sys.argv[sys.argv.index("-r") + 1].split(",")]
    rigs = []
    for rad_r in rads:
        tmp = tempfile.mkdtemp(prefix="gugugaga_pk_")
        for fn in os.listdir(RIG):
            if fn.endswith(".png") or fn == "_stack.json":
                shutil.copy2(os.path.join(RIG, fn), os.path.join(tmp, fn))
        for s, rad in (("l", 80), ("r", rad_r)):
            a = A_[s][..., 3]
            px, py = PIVOT[s]
            yy, xx = np.mgrid[0:a.shape[0], 0:a.shape[1]]
            ext = (morph(a > A_ON, N, "max") & s_e & (a == 0)
                   & (np.hypot(xx - px, yy - py) <= rad))
            out = A_[s].copy()
            out[ext] = body[ext]
            Image.fromarray(out, "RGBA").save(os.path.join(tmp, "arm_%s.png" % s))
        rigs.append(Rig(tmp, work_h=H))

    f = _font()
    tw, th = 250, 250
    nr = len(rigs)
    sh = Image.new("RGB", (tw * len(CASES) + 8, th * nr + 56), (245, 245, 245))
    d = ImageDraw.Draw(sh)
    d.text((6, 4), "洋红=透明   蓝=连着的身体   红=被轮廓包住的背景(洞)"
                   "   绿/黄=脱离身体的小块", font=f, fill=(20, 20, 20))
    for j, (label, fn) in enumerate(CASES):
        row = []
        for r, rig in enumerate(rigs):
            (p, hh), t, vis = worst_frame(rig, fn)
            row.append((p, hh, t))
            bg = Image.fromarray(vis)
            W, Hh = bg.size
            box = (int(W * 0.10), int(Hh * 0.26), int(W * 0.90), int(Hh * 0.88))
            sh.paste(bg.crop(box).resize((tw, th), Image.NEAREST),
                     (4 + j * tw, 52 + r * th))
        d.text((6 + j * tw, 26), label, font=f, fill=(30, 30, 30))
        d.text((6 + j * tw, 40),
               " ".join("r%d p%d/h%d" % (rads[i], row[i][0], row[i][1])
                        for i in range(nr)),
               font=f, fill=(90, 90, 90))
    p = os.path.join(OUT, "_extend_ab_r%s.png"
                     % "_".join(str(x) for x in rads))
    sh.save(p)
    print("-> %s" % p)


if __name__ == "__main__":
    main()
