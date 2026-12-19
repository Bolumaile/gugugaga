# -*- coding: utf-8 -*-
"""校验"眼睛这一片"到底由谁显示 —— 证明表情补丁真的生效了。

之前踩过的坑：face_fix 写的 alpha 键名（eye_shut_l）不是 rig 真正读的键
（shut_l），于是闭眼补丁恒亮、把三个表情补丁全盖住 —— 表现是
"笑眼 / 闭眼 / 半眯看起来一模一样"，肉眼很难发现。

所以这里不看数字猜，直接：
  1. 逐个状态渲染同一块脸部区域；
  2. 算两两平均差（应该都明显 > 0）；
  3. 再单独验证"静息时闭眼补丁不露边"（关掉补丁 vs 打开的差应接近 0）。

用法：python tools/face_plate_check.py
输出：rig/_check/_face_plate.png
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

OUT = os.path.join(ROOT, "rig", "_check")
H = int(os.environ.get("PLATE_H", "560"))

# 状态名 -> 扁平姿态（会过 face_fix）
STATES = [
    ("静息（正常眼）", {}),
    ("眨眼（eye.sy 压扁）", {"eye_l.sy": 0.06, "eye_r.sy": 0.06,
                             "iris_l.sy": 0.06, "iris_r.sy": 0.06}),
    ("笑眼 ex_smile", {"ex_smile.alpha": 1.0}),
    ("半眯 ex_smirk", {"ex_smirk.alpha": 1.0}),
    ("半眯 0.5 混合", {"ex_smirk.alpha": 0.5}),
]


def font(size):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def render(rig, flat, H):
    p = dict(flat)
    AS.face_fix(p, H)
    return rig.render(AS.to_nested(p))


def backdrop(w, h):
    a = np.array((248, 246, 251), dtype=np.float32)
    b = np.array((214, 212, 222), dtype=np.float32)
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    return Image.fromarray(
        np.repeat((a[None, None, :] * (1 - t) + b[None, None, :] * t), w, axis=1)
        .astype(np.uint8), "RGB")


def main():
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    CW, CH = rig.canvas_w, rig.canvas_h
    print("画布 %dx%d" % (CW, CH))

    imgs = {}
    for lab, flat in STATES:
        imgs[lab] = render(rig, flat, H)

    # ---- 两两差异（用预乘 alpha，透明像素的 RGB 无意义） ----
    def premul(im):
        a = np.asarray(im).astype(np.float32)
        return a[..., :3] * (a[..., 3:4] / 255.0)

    labs = [l for l, _ in STATES]
    print("\n两两平均差（预乘 RGB，0~255）：")
    print("      " + "".join("%14s" % l.split("（")[0][:6] for l in labs))
    for l1 in labs:
        row = []
        for l2 in labs:
            d = np.abs(premul(imgs[l1]) - premul(imgs[l2])).mean()
            row.append("%14.3f" % d)
        print("%-10s" % l1.split("（")[0][:8] + "".join(row))

    # ---- 静息时闭眼补丁有没有露边 ----
    p0 = {}
    AS.face_fix(p0, H)
    shut_on = p0["shut_l.alpha"]
    p0off = dict(p0)
    p0off["shut_l.alpha"] = 0.0
    p0off["shut_r.alpha"] = 0.0
    off = render(rig, {}, H)
    d = np.abs(premul(imgs["静息（正常眼）"]) - premul(off)).mean()
    print("\n静息时 shut alpha=%.1f；把它关掉的差 = %.3f（越接近 0 越说明不露边）"
          % (shut_on, d))

    # ---- 脸部区域拼图 ----
    # 注意坐标系：rig 的 w/h 是**角色本体**，画布 = 本体 + pad。
    # 直接用 cx*CH 去裁画布会裁到帽子上（踩过）。
    k = H / float(rig.h)                      # 本体 -> 屏幕 的缩放
    cx_b, cy_b = 0.5134 * rig.w, 0.4030 * rig.h  # 脸中心（本体坐标；内容框变宽后已折算）
    hw, hh = 0.17 * rig.w, 0.088 * rig.h
    x0 = int(rig.pad_l + (cx_b - hw) * k)
    y0 = int(rig.pad_t + (cy_b - hh) * k)
    x1 = int(rig.pad_l + (cx_b + hw) * k)
    y1 = int(rig.pad_t + (cy_b + hh) * k)
    print("脸裁框 (画布像素): %d,%d - %d,%d" % (x0, y0, x1, y1))
    cw_s, ch_s = x1 - x0, y1 - y0

    tiles = []
    for l in labs:
        tiles.append((l, imgs[l].crop((x0, y0, x1, y1))))

    pad, lab_h = 10, 26
    W = pad + len(tiles) * (cw_s + pad)
    Hh = pad + lab_h + ch_s + pad
    sheet = backdrop(W, Hh)
    d2 = ImageDraw.Draw(sheet)
    f = font(16)
    for i, (lab, t) in enumerate(tiles):
        x = pad + i * (cw_s + pad)
        sheet.paste(t, (x, pad + lab_h), t)
        d2.text((x + 2, pad + 4), lab, font=f, fill=(36, 32, 46))
    p = os.path.join(OUT, "_face_plate.png")
    os.makedirs(OUT, exist_ok=True)
    sheet.save(p)
    print("->", p, sheet.size)


if __name__ == "__main__":
    main()
