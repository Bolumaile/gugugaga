# -*- coding: utf-8 -*-
"""切鳍前后对照：**不改动真素材**，在一个临时 rig 目录里试渲染。

做法：把 rig/ 的图层与 _stack.json 复制到临时目录（不复制 seq/，太慢），
把"切过鳍的 body"写进临时目录，然后分别从真 rig 与临时 rig 渲染
静息 / 抬臂 40° / 抬臂 70° / 蹦跳峰值，并排输出。

这样判断"到底改善没有"就不用先改素材、再回滚。

用法：python tools/detach_ab.py
"""
import os
import shutil
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                      # noqa: E402
from tools.rig_detach_arm import build_cut, ALPHA_ON          # noqa: E402

RIG = os.path.join(ROOT, "rig")
CHECK = os.path.join(RIG, "_check")
H = 420                 # 渲染得大一点，特写才看得清
CROP_Y = (0.32, 0.78)   # 只看"肩到腹"这一段


def _font(size=16):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def main():
    body = Image.open(os.path.join(RIG, "body.png")).convert("RGBA")
    arr = np.array(body)
    S = arr[..., 3] > ALPHA_ON
    cut_all = np.zeros_like(S)
    for side, sgn in (("l", 1), ("r", -1)):
        A = np.asarray(Image.open(os.path.join(RIG, "arm_%s.png" % side))
                       .convert("RGBA"))[..., 3] > ALPHA_ON
        cut, d = build_cut(S, A, sgn)
        if cut is not None:
            cut_all |= cut
            print("侧 %s 切 %d px  %s" % (side, d["px"], d))
    new = arr.copy()
    new[..., 3][cut_all] = 0
    new[..., :3][new[..., 3] == 0] = 0
    new_body = Image.fromarray(new, "RGBA")

    tmp = tempfile.mkdtemp(prefix="gugugaga_detach_")
    for fn in sorted(os.listdir(RIG)):
        if fn.endswith(".png"):
            shutil.copy2(os.path.join(RIG, fn), os.path.join(tmp, fn))
    shutil.copy2(os.path.join(RIG, "_stack.json"),
                 os.path.join(tmp, "_stack.json"))
    # 表情补丁等在 rig/ 根下的 png 已经复制；seq/ 不复制（本脚本用不到）
    new_body.save(os.path.join(tmp, "body.png"))
    print("临时 rig -> %s" % tmp)

    rig_old = Rig(RIG, work_h=H)
    rig_new = Rig(tmp, work_h=H)

    def only(rig, keep, pose):
        p = {}
        for name, _ in rig._bones:
            if name != keep:
                p[name] = {"alpha": 0.0}
        p[keep] = pose
        return p

    cases = [
        ("静息", {}, {}),
        ("双臂 40°", {"arm_l": {"rot": 40}, "arm_r": {"rot": -40}},
         {"arm_l": {"rot": 40}, "arm_r": {"rot": -40}}),
        ("双臂 70°", {"arm_l": {"rot": 70}, "arm_r": {"rot": -70}},
         {"arm_l": {"rot": 70}, "arm_r": {"rot": -70}}),
        ("单臂 90°", {"arm_l": {"rot": 90}, "arm_r": {"rot": 0}},
         {"arm_l": {"rot": 90}, "arm_r": {"rot": 0}}),
        ("臂 70° bend=0", {"arm_l": {"rot": 70, "bend": 0},
                          "arm_r": {"rot": -70, "bend": 0}},
         {"arm_l": {"rot": 70, "bend": 0}, "arm_r": {"rot": -70, "bend": 0}}),
    ]
    bg = (238, 236, 242)
    rows = []
    for label, po, pn in cases:
        io_ = rig_old.render(po)
        in_ = rig_new.render(pn)
        tiles = []
        for tag, im in (("旧", io_), ("新", in_)):
            b = Image.new("RGB", im.size, bg)
            b.paste(im, (0, 0), im)
            tiles.append((tag, b))
        rows.append((label, tiles))
    W, Hh = rows[0][1][0][1].size
    y0, y1 = int(Hh * CROP_Y[0]), int(Hh * CROP_Y[1])
    x0, x1 = int(W * 0.06), int(W * 0.94)
    cw, ch = x1 - x0, y1 - y0
    tw = 430
    th = int(ch * tw / cw)
    sh = Image.new("RGB", (tw * 2 + 12, (th + 40) * len(rows) + 8),
                   (250, 250, 250))
    d = ImageDraw.Draw(sh)
    f = _font(17)
    for i, (label, tiles) in enumerate(rows):
        for j, (tag, im) in enumerate(tiles):
            x = 4 + j * tw
            y = 4 + i * (th + 40)
            sh.paste(im.crop((x0, y0, x1, y1)).resize((tw, th), Image.LANCZOS),
                     (x + 4, y + 34))
            d.text((x + 6, y + 8), "%s · %s" % (label, tag), font=f,
                   fill=(20, 20, 20))
        d.line([(4 + tw, i * (th + 40)), (4 + tw, (i + 1) * (th + 40))],
               fill=(150, 150, 150))
    p = os.path.join(CHECK, "_detach_ab.png")
    sh.save(p)
    print("-> %s  %s" % (p, sh.size))
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
