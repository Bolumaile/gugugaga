# -*- coding: utf-8 -*-
"""两帧轮播在**真机尺寸**下读不读得出"打字"——出 GIF，别报数字。

读的是 rig/seq/typing_still/ 里**已经入库**的帧，不是原始素材：入库后经过
make_seq 的并集裁剪，那才是屏幕上真的会画出来的像素。帧数从 meta.json 读，
以后接第三帧不用再改这个脚本。

桌宠默认 height=180（DEFAULT_CONFIG["height"]），不是体检图里的 440。
所以每格给两栏：
  左：按真机 180px 渲染，1:1 像素 —— 屏幕上她真的就这么大
  右：抬手横条放大 3 倍（近邻）—— 真机下那一两个像素到底动了没有
"""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
SEQ = os.path.join(ROOT, "rig", "seq", "typing_still")
OUT = os.path.join(ROOT, "rig", "_check", "_typing_pair_alt.gif")
H = 180                      # 真机高度
Z = 3                        # 横条放大倍数
BAND = (740, 970)            # 手部横条（序列坐标）—— 只框两只前肢和键盘上沿
ALPHA = 16


def body_box(im):
    """只认大连通块 —— 碎屑会把框撑大，比例尺就成了假的。"""
    m = np.asarray(im)[..., 3] > ALPHA
    lab, n = ndimage.label(m)
    if n <= 1:
        ys, xs = np.nonzero(m)
        return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    sizes = ndimage.sum(m, lab, np.arange(1, n + 1))
    ids = [int(i + 1) for i, s in enumerate(sizes) if s >= 20000] or [1]
    ys, xs = np.nonzero(np.isin(lab, ids))
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def paw_bottom(im, x0):
    """左爪底缘。窗口里混着键盘缝的暗部，必须取最大连通块才量得准。"""
    x = np.asarray(im).astype(np.int16)
    dark = (x[..., 3] > ALPHA) & (x[..., :3].max(2) < 105)
    sub = np.zeros_like(dark)
    sub[BAND[0]:BAND[1], x0 + 40:x0 + 320] = dark[BAND[0]:BAND[1], x0 + 40:x0 + 320]
    lab, n = ndimage.label(sub)
    if not n:
        return 0
    k = int(np.argmax(ndimage.sum(sub, lab, np.arange(1, n + 1)))) + 1
    return int(np.nonzero(lab == k)[0].max())


def font(sz):
    try:
        return ImageFont.truetype("msyh.ttc", sz)
    except OSError:
        return ImageFont.load_default()


def checker(w, h, step=10):
    c = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    d = ImageDraw.Draw(c)
    for yy in range(0, h, step):
        for xx in range(0, w, step):
            if (xx // step + yy // step) % 2:
                d.rectangle([xx, yy, xx + step - 1, yy + step - 1],
                            fill=(233, 231, 238, 255))
    return c


def main():
    meta = json.load(open(os.path.join(SEQ, "meta.json"), encoding="utf-8"))
    n = int(meta.get("count", 1))
    paths = [os.path.join(SEQ, "f_%02d.png" % i) for i in range(n)]
    ims = [Image.open(p).convert("RGBA") for p in paths]
    print("序列 %s：%d 帧 @ %.1ffps" % (os.path.basename(SEQ), n, meta["fps"]))
    # 入库帧是 make_seq 按**并集框**裁的，各帧自己的内容框本来就该不一样（抬起的爪子
    # 只会比静帧多占几行）。拿"框不一样"当抖动是误报 —— 真会抖的是头顶和桌沿在动，
    # 那才是取景没对齐。
    bs = [body_box(im) for im in ims]
    print("各帧内容框 %s" % bs)
    tops = [b[1] for b in bs]
    if max(tops) - min(tops) > 3:
        print("!! 头顶在帧间移了 %d 源px —— 取景没对齐，轮播会抖" % (max(tops) - min(tops)))
        return 1
    x0 = min(b[0] for b in bs)
    y0 = min(b[1] for b in bs)
    x1 = max(b[2] for b in bs)
    y1 = max(b[3] for b in bs)
    scale = H / float(y1 - y0)
    w = int((x1 - x0) * scale)
    print("共用内容框 %s -> 真机 %dx%d   源图 1px = %.3f 屏幕px"
          % ((x0, y0, x1, y1), w, H, scale))

    bottoms = [paw_bottom(im, x0) for im in ims]
    delta = max(bottoms) - min(bottoms)
    print("左爪底缘 %s  帧间最大差 %d 源px = 真机 %.1f px"
          % (bottoms, delta, delta * scale))

    bw, bh = (x1 - x0) * Z, (BAND[1] - BAND[0]) * Z
    pad, cap = 14, 46
    cw = pad + w + pad + bw + pad
    chh = cap + max(H, bh) + pad + 22
    ms = int(round(1000.0 / meta["fps"]))
    frames = []
    for i, (im, p) in enumerate(zip(ims, paths)):
        sheet = Image.new("RGBA", (cw, chh), (246, 243, 250, 255))
        d = ImageDraw.Draw(sheet)
        d.text((pad, 6), "%d 帧轮播 · 左=真机 %dpx 原大   右=抬手横条放大 %d 倍"
               % (n, H, Z), font=font(16), fill=(40, 36, 50))
        c = checker(w, H)
        c.alpha_composite(im.crop((x0, y0, x1, y1)).resize((w, H), Image.LANCZOS))
        sheet.alpha_composite(c, (pad, cap))
        zc = checker(bw, bh, 24)
        zc.alpha_composite(im.crop((x0, BAND[0], x1, BAND[1])).resize((bw, bh),
                                                                     Image.NEAREST))
        sheet.alpha_composite(zc, (pad + w + pad, cap))
        nm = os.path.basename(p)
        d.text((pad, cap + H + 4), "%s（整身 1:1）" % nm,
               font=font(13), fill=(40, 36, 50))
        d.text((pad + w + pad, cap + bh + 4),
               "%s  爪底 y%d" % (nm, bottoms[i]),
               font=font(13), fill=(40, 36, 50))
        frames.append(sheet.convert("P", palette=Image.ADAPTIVE))

    frames[0].save(OUT, save_all=True, append_images=frames[1:],
                   duration=ms, loop=0, disposal=2)
    print("-> %s  (%dx%d, %dms/帧 = %.1ffps)"
          % (OUT, cw, chh, ms, meta["fps"]))

    # 再存一张静图：GIF 在很多地方只会显示第一帧，"交替"就必须靠并排才看得见
    still = os.path.join(ROOT, "rig", "_check", "_typing_pair_alt.png")
    row = pad + (bw + pad) * n
    grid = Image.new("RGBA", (row, pad + bh + pad + 22), (246, 243, 250, 255))
    dg = ImageDraw.Draw(grid)
    dg.text((pad, 6), "入库帧的手部横条（放大 %d 倍）—— 左右对着看才看得出动了多少"
            % Z, font=font(16), fill=(40, 36, 50))
    for i, (im, p) in enumerate(zip(ims, paths)):
        zc = checker(bw, bh, 24)
        zc.alpha_composite(im.crop((x0, BAND[0], x1, BAND[1])).resize((bw, bh),
                                                                      Image.NEAREST))
        grid.alpha_composite(zc, (pad + i * (bw + pad), pad + 22))
        dg.text((pad + i * (bw + pad), pad + 22 + bh + 4),
                "%s  爪底 y%d" % (os.path.basename(p), bottoms[i]),
                font=font(13), fill=(40, 36, 50))
    grid.save(still)
    print("-> %s  (%dx%d)" % (still, grid.width, grid.height))
    return 0


if __name__ == "__main__":
    sys.exit(main())
