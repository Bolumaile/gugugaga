# -*- coding: utf-8 -*-
"""
部件装配 —— 把抠好的部件按"骨骼层次 + 站位"拼成一个完整角色

为什么需要这个:
  AI 逐部件生成时, 每个部件都会被"画满画布", 部件之间的**相对比例和位置是丢失的**。
  所以必须由我们显式定义每个部件的目标站位(宽度 / 底边高度 / 水平偏移)。

坐标约定:
  角色总高 H 归一化为 1.0
  bottom = 底边距角色顶部的比例   (0.0=头顶, 1.0=脚底)
  width  = 目标宽度 / H
  dx     = 水平偏移 / H  (正=右)

装配顺序(从后到前):
  body → 脚 → 臂 → 围巾 → 头 → 帽子 → 眼 → 嘴
  围巾盖住身体和脖子的接缝; 帽子盖住头发顶; 五官盖在脸上。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from PIL import Image, ImageFilter

from parts_spec import PARTS_DIR

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "layers")
READY_DIR = os.path.join(OUT_DIR, "ready")
REF = os.path.join(ROOT, "assets", "front.png")

CANVAS_W, CANVAS_H = 1000, 1500
CHAR_H = 1400
CHAR_TOP = 60
CHAR_CX = 500

# ---------------------------------------------------------------- 站位表
#   w        目标宽度 / 角色总高
#   bottom   内容底边落在角色高度的比例 (0=头顶, 1=脚底)
#   dx       水平偏移 / 角色总高  (正=右)
#   sy       额外的纵向缩放(默认1.0), 用于修正部件自身长宽比与角色不符
#   crop_b   从部件底部裁掉的高度比例(默认0), 用于去掉帽子内腔那种不该出现的内容
#   anchor   'bottom'(默认) | 'top'
LAYOUT = {
    "body":      dict(w=0.610, bottom=0.872, dx=0.000),
    "foot_l":    dict(w=0.158, bottom=1.000, dx=-0.086),
    "foot_r":    dict(w=0.158, bottom=1.000, dx=+0.086),
    "arm_l":     dict(w=0.145, bottom=0.668, dx=-0.256),
    "arm_r":     dict(w=0.145, bottom=0.668, dx=+0.256),
    "scarf":     dict(w=0.470, bottom=0.800, dx=0.000),
    "head":      dict(w=0.575, bottom=0.478, dx=0.000),
    # 帽子用 top 对齐（顶边贴角色头顶，比底边稳）
    # 内腔与帽檐下缘的曲线裁切已在 hat_fix.py 里烘焙进 hat.png，这里不再裁
    "hat":       dict(w=float(os.environ.get("HAT_W", 0.660)),
                      top=float(os.environ.get("HAT_TOP", 0.000)), dx=0.000,
                      sy=float(os.environ.get("HAT_SY", 0.600))),
    "eye":       dict(w=0.331, bottom=0.371, dx=0.000),
    "mouth":     dict(w=0.078, bottom=0.404, dx=0.000),
}

ORDER = ["body", "foot_l", "foot_r", "arm_l", "arm_r",
         "scarf", "head", "hat", "eye", "mouth"]

# 需要单独渲染的部件(不参与装配, 留给动画层用)
ANIM_ONLY = {"mouth", "eye"}


# ---------------------------------------------------------------- 工具
def y_frac(f):
    """角色高度比例 → 画布 y"""
    return CHAR_TOP + f * CHAR_H


def load(key):
    for d in (READY_DIR, PARTS_DIR):
        p = os.path.join(d, key + ".png")
        if os.path.exists(p):
            return Image.open(p).convert("RGBA")
    return None


def place(canvas, im, spec):
    """把一个部件按站位放进画布, 返回 (x, y, w, h)"""
    crop_b = spec.get("crop_b", 0.0)
    if crop_b > 0:
        im = im.crop((0, 0, im.width, max(1, int(im.height * (1 - crop_b)))))
    tw = max(1, int(round(spec["w"] * CHAR_H)))
    sc = tw / float(im.width)
    th = max(1, int(round(im.height * sc * spec.get("sy", 1.0))))
    im2 = im.resize((tw, th), Image.LANCZOS)
    x = int(round(CHAR_CX + spec.get("dx", 0.0) * CHAR_H - tw / 2.0))
    if "top" in spec:
        y = int(round(y_frac(spec["top"])))      # 顶边对齐（帽子用，比底边稳）
    else:
        y = int(round(y_frac(spec["bottom"]) - th))
    canvas.alpha_composite(im2, (x, y))
    return (x, y, tw, th)


def build(with_face=True, guide=None, hide=()):
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    boxes = {}
    for k in ORDER:
        if k in hide:
            continue
        if not with_face and k in ANIM_ONLY:
            continue
        im = load(k)
        if im is None:
            continue
        if k not in LAYOUT:
            continue
        boxes[k] = place(canvas, im, LAYOUT[k])
    if guide is not None:
        bg = Image.new("RGBA", canvas.size, (250, 249, 252, 255))
        bg.alpha_composite(guide)
        bg.alpha_composite(canvas)
        return bg, boxes
    return canvas, boxes


def ref_guide():
    """把参考图按同一坐标系铺到画布上(半透明), 用来肉眼校准站位"""
    if not os.path.exists(REF):
        return None
    ref = Image.open(REF).convert("RGBA")
    a = np.asarray(ref)
    ys, xs = np.where(a[:, :, 3] > 60)
    ry0, ry1 = ys.min(), ys.max() + 1
    scale = CHAR_H / float(ry1 - ry0)
    nw = max(1, int(round(ref.width * scale)))
    nh = max(1, int(round(ref.height * scale)))
    ref2 = ref.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    x = int(round(CHAR_CX - 300 * scale))
    y = int(round(CHAR_TOP - ry0 * scale))
    canvas.alpha_composite(ref2, (x, y))
    # 压低不透明度, 只作参考
    arr = np.asarray(canvas).copy()
    arr[:, :, 3] = (arr[:, :, 3].astype(np.float32) * 0.35).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def thumb(im, path, bg=(250, 249, 252, 255), width=520, label=""):
    t = im.copy()
    t.thumbnail((width, 10000), Image.LANCZOS)
    out = Image.new("RGB", t.size, bg)
    out.paste(t, (0, 0), t)
    out.save(path)
    return path


def contact(*paths, out, cell=380, bg=(252, 251, 254)):
    ims = [Image.open(p).convert("RGBA") for p in paths]
    n = len(ims)
    sheet = Image.new("RGB", (cell * n, cell), bg)
    for i, im in enumerate(ims):
        im.thumbnail((cell - 10, cell - 10), Image.LANCZOS)
        sheet.paste(im, (i * cell + (cell - im.width) // 2,
                         (cell - im.height) // 2), im)
    sheet.save(out)
    return out


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    guide = ref_guide()

    comp, boxes = build(with_face=True)
    comp.save(os.path.join(OUT_DIR, "_composite.png"))
    if guide is not None:
        g, _ = build(with_face=True, guide=guide)
        g.save(os.path.join(OUT_DIR, "_composite_guide.png"))
        thumb(g, os.path.join(OUT_DIR, "_preview_guide.png"))
    thumb(comp, os.path.join(OUT_DIR, "_preview.png"))

    # 只装配身体层(不含五官), 方便单独看基础体块
    body_only, _ = build(with_face=False)
    body_only.save(os.path.join(OUT_DIR, "_composite_noface.png"))

    print("站位(画布 %dx%d, 角色高 %d):" % (CANVAS_W, CANVAS_H, CHAR_H))
    for k, b in boxes.items():
        print("  %-9s w=%-4d h=%-4d  x=%-4d y=%-4d" % (k, b[2], b[3], b[0], b[1]))
    print()
    print("输出: layers/_composite.png / _composite_guide.png / _preview.png")


if __name__ == "__main__":
    main()
