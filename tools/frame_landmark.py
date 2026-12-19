# -*- coding: utf-8 -*-
"""自动定位 AI 表情帧里的双眼中心 —— 不再手工读网格。

为什么需要：
  rig_params.FRAME_EYE 原来是**目视读网格**读出来的，只对 f_000/f_001/f_003 有效。
  frames/out_final/f_002（平静闭眼）的脸在内容框里**比其他帧低约 0.05**
  （约 40px），沿用同一组地标会裁到一片皮肤，生成出来的补丁右边还有一团过曝白光。
  所以改成自动检测，并用已知正确的三帧做交叉验证。

判据怎么定的（关键，别再乱改）：
  睫毛 = **深色 + 偏红**（R 明显大于 G），且落在眼睛高度带内。
  * 不能用"深色"单独判 —— 刘海也是深的（但中性，R≈G），围巾阴影也是深的。
  * 必须限定 y 带：带以上是刘海，带以下是嘴（嘴也深、也偏红）。
  连通域的左右两个簇各取质心即为双眼中心。

用法：python tools/frame_landmark.py            # 检测并和 FRAME_EYE 对照
输出：rig/_check/_landmark_check.png（把检测到的十字画回帧上）
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools.rig_params import FRAME_EYE                          # noqa: E402

OUT = os.path.join(ROOT, "rig", "_check")

FRAMES = [
    ("f_000", "frames/out_final/f_000.png"),
    ("f_001", "frames/out_final/f_001.png"),
    ("f_002", "frames/out_final/f_002.png"),
    ("f_003", "frames/out_final/f_003.png"),
]

# 眼睛高度带（内容框归一化）。0.31 以下是刘海，0.44 以上开始混入嘴。
BAND_Y = (0.315, 0.435)
MIN_LUM = 150        # 亮度上限：睫毛是深的
MIN_RG = 8           # R-G 下限：把中性黑的刘海排除


def detect(path):
    """返回 (eye_l, eye_r, 诊断) —— 内容框归一化坐标"""
    im = Image.open(path).convert("RGBA")
    a = np.asarray(im)[..., 3]
    ys, xs = np.nonzero(a > 128)
    cb = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    c = im.crop(cb)
    V = np.asarray(c).astype(np.float32)
    R, G, B = V[..., 0], V[..., 1], V[..., 2]
    L = 0.299 * R + 0.587 * G + 0.114 * B
    h, w = L.shape
    y0, y1 = int(BAND_Y[0] * h), int(BAND_Y[1] * h)
    m = (L < MIN_LUM) & ((R - G) > MIN_RG)
    m[:y0] = False
    m[y1:] = False
    m[:, :int(0.10 * w)] = False
    m[:, int(0.90 * w):] = False

    yy, xx = np.nonzero(m)
    if len(xx) < 20:
        return None, None, {"n": int(len(xx))}
    xm = w * 0.5
    lx, ly = xx[xx < xm], yy[xx < xm]
    rx, ry = xx[xx >= xm], yy[xx >= xm]
    e_l = (float(lx.mean()) / w, float(ly.mean()) / h) if len(lx) else None
    e_r = (float(rx.mean()) / w, float(ry.mean()) / h) if len(rx) else None
    return e_l, e_r, {"n": int(len(xx)), "n_l": int(len(lx)), "n_r": int(len(rx))}


def font(size):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def main():
    print("帧      检测 eye_l        检测 eye_r        与 FRAME_EYE 差(dx,dy)  暗红像素")
    res = []
    for name, rel in FRAMES:
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            print("缺", rel)
            continue
        e_l, e_r, info = detect(p)
        if e_l is None:
            print("%-7s 检测失败 %s" % (name, info))
            continue
        dl = (e_l[0] - FRAME_EYE["eye_l"][0], e_l[1] - FRAME_EYE["eye_l"][1])
        dr = (e_r[0] - FRAME_EYE["eye_r"][0], e_r[1] - FRAME_EYE["eye_r"][1])
        print("%-7s (%.4f,%.4f)  (%.4f,%.4f)   L%+.4f,%+.4f  R%+.4f,%+.4f  %d"
              % (name, e_l[0], e_l[1], e_r[0], e_r[1],
                 dl[0], dl[1], dr[0], dr[1], info["n"]))
        res.append((name, p, e_l, e_r))

    # 画回帧上
    Z = 1.0
    tiles = []
    for name, p, e_l, e_r in res:
        im = Image.open(p).convert("RGBA")
        a = np.asarray(im)[..., 3]
        ys, xs = np.nonzero(a > 128)
        c = im.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1,
                     int(ys.max()) + 1))
        W, H = c.size
        d = ImageDraw.Draw(c)
        for (ex, ey), col in ((e_l, (0, 200, 0)), (e_r, (0, 200, 0))):
            X, Y = ex * W, ey * H
            d.line([(X - 14, Y), (X + 14, Y)], fill=col, width=2)
            d.line([(X, Y - 14), (X, Y + 14)], fill=col, width=2)
        for (ex, ey) in FRAME_EYE.values():          # 手读值画成红色供对照
            X, Y = ex * W, ey * H
            d.line([(X - 14, Y), (X + 14, Y)], fill=(230, 40, 40), width=2)
            d.line([(X, Y - 14), (X, Y + 14)], fill=(230, 40, 40), width=2)
        box = (0, int(0.16 * H), W, int(0.50 * H))
        t = c.crop(box)
        tiles.append((name, t))

    if tiles:
        Z = 1.6
        W = sum(int(t.width * Z) + 8 for _, t in tiles) + 8
        H = max(int(t.height * Z) for _, t in tiles) + 8
        sheet = Image.new("RGB", (W, H), (28, 28, 34))
        d = ImageDraw.Draw(sheet)
        f = font(15)
        x = 8
        for name, t in tiles:
            t2 = t.resize((int(t.width * Z), int(t.height * Z)), Image.LANCZOS)
            sheet.paste(t2, (x, 4), t2)
            d.text((x + 4, 6), name, font=f, fill=(255, 240, 120))
            x += t2.width + 8
        os.makedirs(OUT, exist_ok=True)
        p = os.path.join(OUT, "_landmark_check.png")
        sheet.save(p)
        print("\n绿=自动检测  红=手工 FRAME_EYE  ->", p, sheet.size)


if __name__ == "__main__":
    main()
