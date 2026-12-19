# -*- coding: utf-8 -*-
"""AI 补绘手臂后的验收：静息是否还原、抬起是否更自然。

输出三栏：
  ① 原始立绘 front.png（基准）
  ② 补绘后 rig 静息渲染（应与 ① 几乎一致）
  ③ 补绘后 arm_l 抬起 40°（看肩部是否还有切痕）
另附 ① 与 ② 的差异热图。

用法：python tools/arm_aifix_check.py [H]
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.rig import Rig                      # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "rig")
CHECK = os.path.join(RIG, "_check")
MAGENTA = (255, 0, 255)


def flatten(im, color=(255, 255, 255)):
    bg = Image.new("RGB", im.size, color)
    bg.paste(im, (0, 0), im)
    return bg


def main():
    H = int(sys.argv[1]) if len(sys.argv) > 1 else 420
    rig = Rig(RIG, work_h=H)
    rest = rig.render({})
    up = rig.render({"arm_l": {"rot": 40.0, "bend": 1.0}})

    rest_c = rest.crop((rig.pad_l, rig.pad_t,
                        rig.pad_l + rig.w, rig.pad_t + rig.h))
    up_c = up.crop((rig.pad_l, rig.pad_t,
                    rig.pad_l + rig.w, rig.pad_t + rig.h))

    fx = os.path.join(ROOT, "assets", "front.png")
    fr = Image.open(fx).convert("RGB")
    # 立绘按角色框裁到同比例
    sc = rest_c.height / float(fr.height)
    fr = fr.resize((int(fr.width * sc), rest_c.height), Image.LANCZOS)

    tiles = [("1. original art (front.png)", fr),
             ("2. rig rest  (after AI fix)", flatten(rest_c)),
             ("3. arm_l 40 deg", flatten(up_c, MAGENTA))]

    pad, head = 10, 24
    cols = len(tiles)
    maxw = max(t[1].width for t in tiles)
    sheet = Image.new("RGB", (maxw * cols + pad * (cols + 1),
                              rest_c.height + head + pad * 2 + 130),
                      (243, 243, 243))
    d = ImageDraw.Draw(sheet)
    for i, (lab, im) in enumerate(tiles):
        x = pad + i * (maxw + pad)
        d.text((x + 2, pad + 5), lab, fill=(20, 20, 20))
        sheet.paste(im, (x, pad + head))

    # 差异热图：① 与 ② 对齐后比
    a = np.asarray(fr).astype(np.int16)
    b = np.asarray(flatten(rest_c)).astype(np.int16)
    hh = min(a.shape[0], b.shape[0])
    ww = min(a.shape[1], b.shape[1])
    diff = np.abs(a[:hh, :ww] - b[:hh, :ww]).mean(2)
    print("静息 vs 原立绘：均值差 %.2f  中位差 %.2f  >20 的像素占比 %.2f%%"
          % (diff.mean(), np.median(diff), 100.0 * (diff > 20).mean()))
    hmap = np.clip(diff * 4, 0, 255).astype(np.uint8)
    hm = Image.fromarray(hmap).convert("RGB")
    y = pad + head + rest_c.height + 14
    d.text((pad + 2, y - 18), "diff heatmap (x4, white=bigger)", fill=(20, 20, 20))
    sheet.paste(hm, (pad, y))

    out = os.path.join(CHECK, "_aifix_verify.png")
    sheet.save(out)
    print("-> %s  %s" % (out, sheet.size))


if __name__ == "__main__":
    main()
