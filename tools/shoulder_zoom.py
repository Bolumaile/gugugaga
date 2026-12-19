# -*- coding: utf-8 -*-
"""肩部特写：把 arm_l 抬起时"臂根 ↔ 身体"的接合处放大看。

⚠ 不能用"有臂渲染 − 无臂渲染"的差分拿臂脚印 —— 实测 arm_l 的像素
  100% 落在 body 轮廓以内，两者差分恒为空。正确做法是**单独渲染臂层**
  （其余骨骼 alpha=0）取其 alpha 掩码。

输出：
  ① 静息          ② 抬起 bend=1          ③ 抬起 bend=0
  ④ 只有臂层（透明底）—— 看臂自身的形状与切边
  ⑤ 臂脚印位置的 body 原色 —— 看抬起后会露出什么颜色

背景铺洋红：一旦臂与身体之间夹住洋红，就是断裂/露馅。

用法：python tools/shoulder_zoom.py [H] [angle] [zoom]
"""
import sys

import numpy as np
from PIL import Image, ImageDraw

import os
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
from core.rig import Rig                      # noqa: E402

ROOT = _ROOT
MAGENTA = (255, 0, 255)


def mask_of(im, thr=40):
    return np.asarray(im)[..., 3] > thr


def flatten(im, color=MAGENTA):
    bg = Image.new("RGB", im.size, color)
    bg.paste(im, (0, 0), im)
    return bg


def only(rig, keep, pose=None):
    """只保留 keep 骨骼（alpha=1），其余全部透明。"""
    p = {}
    for name, _ in rig._bones:
        if name != keep:
            p[name] = {"alpha": 0.0}
    if pose:
        p[keep] = pose
    return p


def main():
    H = int(sys.argv[1]) if len(sys.argv) > 1 else 520
    ANG = float(sys.argv[2]) if len(sys.argv) > 2 else 40.0
    ZOOM = float(sys.argv[3]) if len(sys.argv) > 3 else 3.0

    rig = Rig(ROOT + r"\rig", work_h=H)

    no_arm = rig.render({"arm_l": {"alpha": 0.0}})           # 全身但隐藏左臂
    rest = rig.render({})
    up_bend = rig.render({"arm_l": {"rot": ANG, "bend": 1.0}})
    up_rigid = rig.render({"arm_l": {"rot": ANG, "bend": 0.0}})
    arm_solo = rig.render(only(rig, "arm_l"))

    arm_mask = mask_of(arm_solo)
    if not arm_mask.any():
        print("!! 单独渲染 arm_l 得到空掩码，检查骨骼名")
        print("   骨骼:", [n for n, _ in rig._bones])
        return

    ys, xs = np.nonzero(arm_mask)
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    print("左臂层 画布 bbox: x[%d,%d] y[%d,%d]  %dx%d  像素=%d"
          % (x0, x1, y0, y1, x1 - x0 + 1, y1 - y0 + 1, int(arm_mask.sum())))

    # —— 臂脚印处，body 原色统计（抬起后露出来的就是这些像素）——
    n = np.asarray(no_arm)
    rgb = n[..., :3].astype(np.int16)
    a = n[..., 3]
    sel = arm_mask & (a > 200)
    if sel.any():
        px = rgb[sel]
        lum = px.mean(1)
        print("脚印区 body 像素 %d 个 —— 暗(<60):%.1f%%  灰(60~150):%.1f%%  亮(>=150):%.1f%%"
              % (int(sel.sum()),
                 (lum < 60).mean() * 100,
                 ((lum >= 60) & (lum < 150)).mean() * 100,
                 (lum >= 150).mean() * 100))
        print("  脚印处 body 均值 RGB = (%.0f, %.0f, %.0f)  中位亮度 %.0f"
              % (px[:, 0].mean(), px[:, 1].mean(), px[:, 2].mean(), np.median(lum)))
    # 臂本身的颜色，作对比
    am = np.asarray(arm_solo)
    apx = am[..., :3].astype(np.int16)[arm_mask]
    print("  臂本体 均值 RGB = (%.0f, %.0f, %.0f)  中位亮度 %.0f"
          % (apx[:, 0].mean(), apx[:, 1].mean(), apx[:, 2].mean(),
             np.median(apx.mean(1))))
    print("  → 色差 Δ = %.1f 级（<8 视为同色，抬起后看不出接缝）"
          % abs(np.median(apx.mean(1)) - np.median(lum)) if sel.any() else
          "  → 脚印处 body 全透明（臂完全在轮廓外）")

    # 裁剪：臂 bbox 外扩
    m = int(0.16 * H)
    cx0, cy0 = max(0, x0 - m), max(0, y0 - m)
    cx1 = min(rest.width, x1 + m)
    cy1 = min(rest.height, y1 + m)
    cw, ch = cx1 - cx0, cy1 - cy0
    zw, zh = int(cw * ZOOM), int(ch * ZOOM)

    items = [
        ("1. rest (arm original)", flatten(rest)),
        ("2. %.0f deg  bend=1" % ANG, flatten(up_bend)),
        ("3. %.0f deg  bend=0 (old)" % ANG, flatten(up_rigid)),
        ("4. arm layer alone (magenta = empty)", flatten(arm_solo)),
        ("5. body under arm footprint", flatten(no_arm)),
    ]

    pad = 10
    head = 24
    cols = len(items)
    sheet = Image.new("RGB", (zw * cols + pad * (cols + 1), zh + head + pad * 2),
                      (243, 243, 243))
    d = ImageDraw.Draw(sheet)
    for i, (label, im) in enumerate(items):
        x = pad + i * (zw + pad)
        d.text((x + 2, pad + 5), label, fill=(20, 20, 20))
        crop = im.crop((cx0, cy0, cx1, cy1)).resize((zw, zh), Image.NEAREST)
        sheet.paste(crop, (x, pad + head))
    out = ROOT + r"\rig\_check\_shoulder_zoom.png"
    sheet.save(out)
    print("特写图 -> %s  %s" % (out, sheet.size))

    for tag, src, z in (("up_bend", flatten(up_bend), 2.0),
                        ("arm_solo", flatten(arm_solo), 2.0),
                        ("body_under", flatten(no_arm), 2.0)):
        big = src.crop((cx0, cy0, cx1, cy1))
        big = big.resize((int(cw * ZOOM * z), int(ch * ZOOM * z)), Image.LANCZOS)
        out2 = ROOT + r"\rig\_check\_shoulder_%s_big.png" % tag
        big.save(out2)
        print("放大图 -> %s  %s" % (out2, big.size))


if __name__ == "__main__":
    main()
