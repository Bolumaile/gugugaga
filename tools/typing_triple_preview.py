# -*- coding: utf-8 -*-
"""三帧轮播在真机尺寸下读不读得出来 —— 出图，别只报数字。

前两列是**已入库**的 f_0 / f_1（rig/seq/typing_still/），第三列是候选帧按同一
并集框裁出来的样子。每列两行：上 180px（屏幕上她真的就这么大），下抬手横条 3x
近邻放大。候选帧里"本帧独有、别帧 16px 内找不到同色"的橙色块用红框标出 ——
那种东西在 5fps 硬切轮播里会凭空一闪。

候选帧路径给 argv[1]；不给就用 assets/local/抬手打字2.png
"""
from pathlib import Path as _ProjectPath
_PROJECT_DIR = _ProjectPath(__file__).resolve().parents[1]
_LOCAL_ART = _PROJECT_DIR / 'assets' / 'local'
if not _LOCAL_ART.is_dir():
    _LOCAL_ART = (_PROJECT_DIR.parent / '咕嘎素材原图')

import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
SEQ = os.path.join(ROOT, "rig", "seq", "typing_still")
CAND = str(_LOCAL_ART / '抬手打字2.png')
H = 180
Z = 3
BAND = (740, 970)            # 序列坐标下的手部横条
ALPHA = 16


def font(sz):
    try:
        return ImageFont.truetype("msyh.ttc", sz)
    except OSError:
        return ImageFont.load_default()


def body_box(im):
    m = np.asarray(im)[..., 3] > ALPHA
    lab, n = ndimage.label(m)
    if n <= 1:
        ys, xs = np.nonzero(m)
    else:
        sizes = ndimage.sum(m, lab, np.arange(1, n + 1))
        ids = [int(i + 1) for i, s in enumerate(sizes) if s >= 20000] or [1]
        ys, xs = np.nonzero(np.isin(lab, ids))
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def orange_blinkers(this, others, gap=16, min_area=200):
    """本帧有、其它任一帧 16px 邻域内都没有同色块的橙色团 —— 会凭空一闪。"""
    a = np.asarray(this)
    here = (a[..., 0] > 200) & (a[..., 1] > 110) & (a[..., 1] < 200) & (a[..., 2] < 120)
    here &= a[..., 3] > ALPHA
    near = np.zeros_like(here)
    for o in others:
        b = np.asarray(o)
        om = (b[..., 0] > 200) & (b[..., 1] > 110) & (b[..., 1] < 200) & (b[..., 2] < 120)
        near |= ndimage.binary_dilation(om, iterations=gap)
    lab, n = ndimage.label(here)
    out = []
    if not n:
        return out
    sizes = ndimage.sum(here, lab, np.arange(1, n + 1))
    for i, s in enumerate(sizes):
        if s < min_area:
            continue
        one = lab == (i + 1)
        if float((one & near).sum()) / max(1.0, float(s)) < 0.15:
            ys, xs = np.nonzero(one)
            out.append((int(s), int(xs.min()), int(xs.max()) + 1,
                        int(ys.min()), int(ys.max()) + 1))
    return out


def main():
    global CAND
    if len(sys.argv) > 1:
        CAND = os.path.abspath(sys.argv[1])

    meta = json.load(open(os.path.join(SEQ, "meta.json"), encoding="utf-8"))
    box = meta["box"]
    frames = []
    for i in range(meta["count"]):
        p = os.path.join(SEQ, "f_%02d.png" % i)
        frames.append(Image.open(p).convert("RGBA"))
        print("已入库 %s: %s" % (os.path.basename(p), frames[-1].size))

    cand_raw = Image.open(CAND).convert("RGBA")
    bx = body_box(cand_raw)
    # 候选必须走和 make_seq 一样的路：先按"所有帧的并集"裁，才知道它会不会把
    # 共享取景撑大。这里并集取 已入库 src_box ∪ 候选主体框。
    sx, sy, sw, sh = meta["src_box"]
    u = (min(sx, bx[0]), min(sy, bx[1]), max(sx + sw, bx[2]), max(sy + sh, bx[3]))
    print("候选主体框 %s (WxH=%dx%d)  已入库 src_box=%s" % (bx, bx[2] - bx[0], bx[3] - bx[1], (sx, sy, sw, sh)))
    print("并集 %s = %dx%d  (入库时是 %dx%d)" % (u, u[2] - u[0], u[3] - u[1], sw, sh))
    cand = cand_raw.crop(u)
    frames.append(cand)
    # 预览**不许**为了对齐而切候选：切了就等于在我自己的证据图里犯"角色不完整"。
    # 多出来的那几行留给 make_seq 去并集，两帧入库素材在下方留白，一眼看得出谁多占了几行。
    uw, uh = u[2] - u[0], u[3] - u[1]
    print("候选按并集 %dx%d 裁 -> 无裁剪；入库两帧需补白 右%d 下%d px"
          % (uw, uh, uw - sw, uh - sh))
    box = [0, 0, uw, uh]
    for i in range(meta["count"]):
        pad_im = Image.new("RGBA", (uw, uh), (0, 0, 0, 0))
        pad_im.paste(frames[i], (u[0] - sx, u[1] - sy))
        frames[i] = pad_im

    # 闪烁块：逐帧 vs 其余两帧。只测候选是不够的 —— 得先证明这把尺子不会把
    # 已入库、肉眼确认过没闪的那一对也判成"有闪"，否则检出本身就是假的。
    hits = []
    for i, im in enumerate(frames):
        others = [o for j, o in enumerate(frames) if j != i]
        h = orange_blinkers(im, others)
        label = ["f_0", "f_1", "f_2"][i]
        print("%s 会凭空一闪的橙色块: %s" % (label, h or "无"))
        if i == 2:
            hits = h

    cell_w = int(box[2] * (H / float(box[3])))
    s = cell_w / float(box[2])           # 入库帧 -> 屏幕像素 的统一缩放
    band_h = int((BAND[1] - BAND[0]) * s * Z)
    pad, gap = 14, 12
    W = pad * 2 + cell_w * 3 + gap * 2
    Hh = pad + 20 + H + 8 + band_h + pad + 46
    canvas = Image.new("RGB", (W, Hh), (28, 28, 34))
    d = ImageDraw.Draw(canvas)
    f1, f2 = font(13), font(11)
    names = ["f_0 已入库", "f_1 已入库", "f_2 新候选"]
    for i, im in enumerate(frames[:3]):
        x0 = pad + i * (cell_w + gap)
        chk = Image.new("RGB", im.size, (255, 255, 255))
        dd = ImageDraw.Draw(chk)
        for yy in range(0, im.size[1], 24):
            for xx in range(0, im.size[0], 24):
                if (xx // 24 + yy // 24) % 2:
                    dd.rectangle([xx, yy, xx + 23, yy + 23], fill=(226, 226, 230))
        chk.paste(im, (0, 0), im)
        full = chk.resize((cell_w, int(im.size[1] * s)), Image.LANCZOS)
        canvas.paste(full, (x0, pad + 20))
        d.rectangle([x0, pad + 20, x0 + cell_w - 1, pad + 20 + full.size[1] - 1],
                    outline=(90, 90, 100), width=1)
        # 抬手横条 3x 近邻：真机下她只有一两个像素的差，靠这里读
        by1 = min(int(BAND[1] * s), full.size[1])
        band = full.crop((0, int(BAND[0] * s), cell_w, by1))
        band = band.resize((band.size[0] * Z, band.size[1] * Z), Image.NEAREST)
        canvas.paste(band, (x0, pad + 20 + H + 8))
        d.text((x0, pad + 20 + H + 8 + band_h + 4), names[i], fill=(235, 235, 240), font=f1)
    # 标红闪烁块：hits 是在**已裁剪的候选**上量的，坐标本来就是相对 u[0],u[1]
    x0 = pad + 2 * (cell_w + gap)
    for (_a, x1, x2, y1, y2) in hits:
        d.rectangle([x0 + int(x1 * s) - 2, pad + 20 + int(y1 * s) - 2,
                     x0 + int(x2 * s) + 2, pad + 20 + int(y2 * s) + 2],
                    outline=(255, 60, 60), width=3)
    tip = ("上排 = 真机 180px 实际大小；下排 = 抬手横条 %dx 近邻。"
           "三列同按并集取景、谁都不裁；红框 = 该帧独有、会在 5fps 硬切里凭空一闪的色块。" % Z)
    d.text((pad, Hh - 40), tip, fill=(200, 200, 210), font=f2)
    out = os.path.join(ROOT, "rig", "_check", "_typing_triple.png")
    canvas.save(out)
    print("->", out)

    # 轮播顺序胶片 + GIF：候选还没清洗也照跑，让"闪"这件事被看见而不是被推断
    order = [frames[0], frames[1], frames[2], frames[1]]
    ZF = 2
    cells = []
    for im in order:
        chk = Image.new("RGB", im.size, (255, 255, 255))
        dd = ImageDraw.Draw(chk)
        for yy in range(0, im.size[1], 24):
            for xx in range(0, im.size[0], 24):
                if (xx // 24 + yy // 24) % 2:
                    dd.rectangle([xx, yy, xx + 23, yy + 23], fill=(226, 226, 230))
        chk.paste(im, (0, 0), im)
        cells.append(chk.resize((int(im.size[0] * s * ZF), int(im.size[1] * s * ZF)),
                                Image.LANCZOS))
    film = Image.new("RGB", (sum(c.size[0] for c in cells) + 12 * (len(cells) - 1),
                             cells[0].size[1] + 26), (28, 28, 34))
    fd = ImageDraw.Draw(film)
    x = 0
    for i, c in enumerate(cells):
        film.paste(c, (x, 22))
        fd.text((x, 4), "第%d拍 -> %s" % (i + 1, ["f_0", "f_1", "f_2", "f_1"][i]),
                fill=(235, 235, 240), font=f1)
        x += c.size[0] + 12
    fo = os.path.join(ROOT, "rig", "_check", "_typing_triple_film.png")
    film.save(fo)
    print("->", fo)
    gif = os.path.join(ROOT, "rig", "_check", "_typing_triple.gif")
    cells[0].save(gif, save_all=True, append_images=cells[1:], duration=200, loop=0)
    print("->", gif)


if __name__ == "__main__":
    main()
