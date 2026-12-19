# -*- coding: utf-8 -*-
"""定位"散架"时到底是哪一块脱离了身体。

seam_probe 只告诉你 parts=2，不告诉你是哪块。这里把每个连通块的
面积 / 包围盒 / 质心 / 在角色框里的相对位置打出来，并导出一张
"原图 + 脱离块高亮"的对照图。

用法：
  python tools/seam_which.py wave_loop
  python tools/seam_which.py arms_up salute
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig, LAYER_BONE                          # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine             # noqa: E402
from core import actions_skel as A                           # noqa: E402

RIG_DIR = os.path.join(ROOT, "rig")
OUT = os.path.join(RIG_DIR, "_check")
DT = 1 / 60.0


def _font(size=14):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def comps(alpha, thr=100, min_frac=0.004):
    fg = alpha > thr
    h, w = fg.shape
    img = Image.fromarray(np.where(fg, 0, 255).astype(np.uint8), "L")
    # ★★ Pillow 12 的 Image.fromarray 返回**只读**图；ImageDraw.floodfill 遇到
    #    pixel[x,y]=value 抛 ValueError 时会**静默 return**（源码里的
    #    `except (ValueError, IndexError): return`）—— 也就是"填了个寂寞"，
    #    结果被当成"没有空洞/没有脱离"。
    #    建一个 ImageDraw 对象就会触发 Pillow 内部 im._copy() 变成可写。
    #    所以这一行**必须**留着，哪怕后面用的是模块级 floodfill。
    ImageDraw.Draw(img)
    for seed in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if img.getpixel(seed) == 255:
            ImageDraw.floodfill(img, seed, 128)
    arr = np.asarray(img)
    holes = int((arr == 255).sum())
    total = max(1, int(fg.sum()))
    out = []
    nid = 0
    while True:
        # ⚠ 别用 "200+nid" 当填充色：连通块超过 55 个时溢出 uint8 变回 0，
        #   floodfill 填了个"和背景同色"的值 → arr==0 永远为真 → 死循环。
        #   统一填 250，靠"填之前是 0 / 填之后是 250"的差分圈出这一块。
        rem = np.argwhere(arr == 0)
        if len(rem) == 0:
            break
        nid += 1
        before = (arr == 0)
        ImageDraw.floodfill(img, (int(rem[0][1]), int(rem[0][0])), 250)
        arr = np.asarray(img)
        sel = before & (arr == 250)
        area = int(sel.sum())
        if area == 0:                      # 保险：真出现异常就跳出，别转死
            break
        ys, xs = np.nonzero(sel)
        out.append(dict(area=area, frac=area / float(total),
                        bbox=(int(xs.min()), int(ys.min()), int(xs.max()),
                              int(ys.max())),
                        cx=float(xs.mean()), cy=float(ys.mean()),
                        mask=sel))
    out.sort(key=lambda c: -c["area"])
    out = [c for c in out if c["frac"] >= min_frac]
    return out, holes, total, fg


def main():
    names = sys.argv[1:] or ["wave_loop"]
    rig = Rig(RIG_DIR, work_h=340)
    CH, CW = rig.canvas_h, rig.canvas_w
    entries = []
    for grp in (A.MENU_POSE, A.MENU_FACE, A.MENU_EGG):
        entries += list(grp)
    entries += [("交互·慌张", A.rapid_panic), ("交互·落地", A.drop_land)]
    for label, fn in entries:
        key = getattr(fn, "__name__", "")
        if not any(nm in key or nm in label for nm in names):
            continue
        eng = SkelEngine(IdleDrive(H=340, seed=3))
        eng.play(fn(), force=True)
        dur = eng.action.duration
        step = max(1, int(dur / DT) // 16)
        worst = None
        for i in range(int(dur / DT) + 1):
            eng.step(DT)
            if i % step:
                continue
            im = rig.render(eng.nested())
            a = np.asarray(im)[..., 3]
            cs, holes, total, fg = comps(a)
            sc = (len(cs), holes)
            if worst is None or sc > worst[0]:
                worst = (sc, i * DT, im, cs, holes, total, fg)
        _, t, im, cs, holes, total, fg = worst
        print("\n===== %s  最差帧 t=%.2fs  剪影 %d px  块数 %d  空洞 %d"
              % (label, t, total, len(cs), holes))
        for k, c in enumerate(cs):
            x0, y0, x1, y1 = c["bbox"]
            print("   块%d  area=%6d (%4.1f%%)  bbox x[%d,%d] y[%d,%d]"
                  "  质心(%.0f,%.0f)  相对高度 %.2f"
                  % (k + 1, c["area"], c["frac"] * 100, x0, x1, y0, y1,
                     c["cx"], c["cy"], (c["cy"] - rig.pad_t) / float(rig.h)))
        # 可视化：原图 + 块着色
        base = Image.new("RGB", (CW, CH), (245, 245, 245))
        base.paste(im, (0, 0), im)
        ov = np.array(base).copy()
        palette = [(255, 40, 40), (40, 160, 255), (30, 210, 90), (255, 170, 0),
                   (170, 60, 255), (0, 210, 210)]
        for k, c in enumerate(cs[1:], start=1):
            sel = c["mask"]
            ov[sel] = (0.25 * ov[sel] + 0.75 * np.array(
                palette[(k - 1) % len(palette)])).astype(np.uint8)
        small = Image.fromarray(ov).resize((CW * 2, CH * 2), Image.NEAREST)
        d = ImageDraw.Draw(small)
        f = _font(15)
        d.text((6, 4), "%s  t=%.2f   parts=%d holes=%d"
               % (label, t, len(cs), holes), font=f, fill=(20, 20, 20))
        for k, c in enumerate(cs):
            x0, y0, x1, y1 = [v * 2 for v in c["bbox"]]
            col = (255, 255, 255) if k == 0 else (0, 0, 0)
            d.rectangle([x0, y0, x1, y1], outline=col, width=2)
            d.text((x0 + 2, y0 + 2), str(k + 1), font=f, fill=col)
        p = os.path.join(OUT, "_which_%s.png" % key)
        small.save(p)
        print("   -> %s" % p)


if __name__ == "__main__":
    main()
