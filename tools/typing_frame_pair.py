# -*- coding: utf-8 -*-
"""两张打字定格的并排体检。

输出两张图：
  rig/_check/_typing_frame_pair.png        整身：现有 | 候选 | 变化标红
  rig/_check/_typing_frame_pair_zoom.png   变化最密横条的 2 倍放大

为什么按连通块找主体：候选图右下角带"豆包AI生成"水印。make_seq 求的是**所有
alpha>16 像素的并集框**，水印会把框从 1321 高拽到 1428 高 —— 角色缩小 8%，
而且两帧共享的取景就错位了。所以水印必须单独报，不能混进指标。
"""
from pathlib import Path as _ProjectPath
_PROJECT_DIR = _ProjectPath(__file__).resolve().parents[1]
_LOCAL_ART = _PROJECT_DIR / 'assets' / 'local'
if not _LOCAL_ART.is_dir():
    _LOCAL_ART = (_PROJECT_DIR.parent / '咕嘎素材原图')

import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
A_PATH = os.path.join(ROOT, "assets", "ref", "typing_sit.png")
B_PATH = str(_LOCAL_ART / '抬手打字.png')
OUT = os.path.join(ROOT, "rig", "_check", "_typing_frame_pair.png")
OUT_Z = os.path.join(ROOT, "rig", "_check", "_typing_frame_pair_zoom.png")
H = 440
ALPHA = 16


def body(im):
    """只保留大连通块 => 去掉水印/碎屑，得到真正的角色。"""
    m = np.asarray(im)[..., 3] > ALPHA
    lab, n = ndimage.label(m)
    if n <= 1:
        return m, []
    sizes = ndimage.sum(m, lab, np.arange(1, n + 1))
    stray = [(int(i + 1), int(s)) for i, s in enumerate(sizes) if s < 20000]
    big_ids = [int(i + 1) for i, s in enumerate(sizes) if s >= 20000]
    keep = np.isin(lab, big_ids) if big_ids else m
    return keep, stray


def box(m):
    ys, xs = np.nonzero(m)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def font(sz):
    try:
        return ImageFont.truetype("msyh.ttc", sz)
    except OSError:
        return ImageFont.load_default()


def checker(w, h):
    c = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    d = ImageDraw.Draw(c)
    for yy in range(0, h, 16):
        for xx in range(0, w, 16):
            if (xx // 16 + yy // 16) % 2:
                d.rectangle([xx, yy, xx + 15, yy + 15], fill=(233, 231, 238, 255))
    return c


def main():
    global B_PATH, A_PATH, OUT, OUT_Z
    if len(sys.argv) > 1:
        B_PATH = os.path.abspath(sys.argv[1])
    # 和**已清洗的 f_0** 比，不是原始 typing_sit.png：原始图左爪那块橙色残留已经
    # 补掉了，拿它当基准会把一个不存在的差异算进"动作幅度"。
    cleaned = os.path.join(ROOT, "assets", "ref", "typing_frames", "f_0.png")
    if os.path.exists(cleaned):
        A_PATH = cleaned
    stem = os.path.splitext(os.path.basename(B_PATH))[0][:22].replace(" ", "_")
    OUT = os.path.join(ROOT, "rig", "_check", "_typing_frame_pair_%s.png" % stem)
    OUT_Z = os.path.join(ROOT, "rig", "_check", "_typing_frame_pair_%s_zoom.png" % stem)
    for p in (A_PATH, B_PATH):
        if not os.path.exists(p):
            print("!! 缺文件 %s" % p)
            return 1
    a = Image.open(A_PATH).convert("RGBA")
    b = Image.open(B_PATH).convert("RGBA")
    if a.size != b.size:
        print("!! 尺寸不同（%s vs %s），make_seq 会直接拒绝" % (a.size, b.size))
        return 1
    print("两图同为 %s  RGBA   A %.0fKB  B %.0fKB"
          % (a.size, os.path.getsize(A_PATH) / 1024., os.path.getsize(B_PATH) / 1024.))

    ma, stray_a = body(a)
    mb, stray_b = body(b)
    ba, bb = box(ma), box(mb)
    full_b = box(np.asarray(b)[..., 3] > ALPHA)
    print("A 主体框 %s  %dx%d   碎块 %d" % (ba, ba[2] - ba[0], ba[3] - ba[1], len(stray_a)))
    print("B 主体框 %s  %dx%d   碎块 %d" % (bb, bb[2] - bb[0], bb[3] - bb[1], len(stray_b)))
    if stray_b:
        lab_b, _ = ndimage.label(np.asarray(b)[..., 3] > ALPHA)
        x0s, y0s = 1 << 30, 1 << 30
        x1s, y1s = 0, 0
        for i, s in stray_b:
            ys, xs = np.nonzero(lab_b == i)
            print("   碎块 面积%-6d x%d..%d y%d..%d"
                  % (s, xs.min(), xs.max(), ys.min(), ys.max()))
            x0s, y0s = min(x0s, xs.min()), min(y0s, ys.min())
            x1s, y1s = max(x1s, xs.max()), max(y1s, ys.max())
        print("   => 水印整体 x%d..%d y%d..%d（主体框下方 %d px）"
              % (x0s, x1s, y0s, y1s, y0s - ba[3]))
    print("B 含水印的并集框 %s  <- make_seq 会用这个：角色被缩小到 %.0f%%"
          % (full_b, 100. * (ba[3] - ba[1]) / (full_b[3] - full_b[1])))

    inter, union = (ma & mb).sum(), (ma | mb).sum()
    print("轮廓 IoU = %.1f%%   A 独有 %d px   B 独有 %d px"
          % (100. * inter / union, (ma & ~mb).sum(), (mb & ~ma).sum()))
    same_box = ba == bb
    print("取景逐像素一致: %s" % ("是" if same_box else "否"))

    x0, y0, x1, y1 = ba[0], ba[1], max(ba[2], bb[2]), max(ba[3], bb[3])
    A = np.asarray(a)[y0:y1, x0:x1].astype(np.int16)
    B = np.asarray(b)[y0:y1, x0:x1].astype(np.int16)
    both = (A[..., 3] > ALPHA) & (B[..., 3] > ALPHA)
    diff = np.where(both, np.abs(A[..., :3] - B[..., :3]).max(axis=2), 0)
    big = (diff > 40)
    ys, xs = np.nonzero(big)
    print("身体内部色差>40: %d px = 身体的 %.2f%%" % (len(xs), 100. * len(xs) / both.sum()))

    # "手抬了多少"：每列找该横条内**上边缘**，比较两帧的上边缘高度差。
    # 直接比像素会给出"变了多少"，但回答不了"动了多少" —— 桌宠要看的是位移。
    rows = np.bincount(ys, minlength=diff.shape[0])
    k = min(220, diff.shape[0])
    cs = np.cumsum(np.r_[0, rows])
    gy = int(np.argmax(cs[k:] - cs[:-k])) if len(ys) else 0
    band = slice(gy, gy + k)
    lift = []
    for cx in range(diff.shape[1]):
        col_a = np.nonzero(A[band, cx, 3] > ALPHA)[0]
        col_b = np.nonzero(B[band, cx, 3] > ALPHA)[0]
        if len(col_a) and len(col_b):
            lift.append(int(col_b[0] - col_a[0]))
    lift = np.array(lift) if lift else np.zeros(1, int)
    moved = lift[np.abs(lift) > 2]
    print("该横条 y%d..%d(源) 内有差异像素 %d；上边缘位移: 平均 %+.1f px  "
          "最大上抬 %d px  最大下沉 %d px  有位移的列 %d/%d"
          % (gy + y0, gy + k + y0, int(rows[gy:gy + k].sum()), lift.mean(),
             -int(lift.min()) if lift.min() < 0 else 0,
             int(lift.max()) if lift.max() > 0 else 0,
             len(moved), len(lift)))
    print("   （源图 1321px 高 = 角色 440px，所以 1px 源 ≈ %.3f 显示像素）"
          % (H / float(ba[3] - ba[1])))

    # ---- 图 1：整身三列 ----
    sc = H / float(ba[3] - ba[1])
    w, h = int((x1 - x0) * sc), int((y1 - y0) * sc)

    def small(im):
        return im.resize((w, h), Image.LANCZOS)

    mark = np.asarray(a)[y0:y1, x0:x1].copy()
    mark[big] = (232, 62, 74, 255)
    cols = [("A 现有：双手搭在键盘上", small(a.crop((x0, y0, x1, y1)))),
            ("B 候选：抬手打字", small(b.crop((x0, y0, x1, y1)))),
            ("两帧不同的地方（标红）", small(Image.fromarray(mark, "RGBA")))]
    pad, cap = 12, 34
    strip = Image.new("RGBA", (pad + (w + pad) * 3, cap + h + pad + 22),
                      (246, 243, 250, 255))
    d = ImageDraw.Draw(strip)
    d.text((pad, 6), "打字定格第二帧体检  A=%s  B=%s"
           % (os.path.basename(A_PATH), os.path.basename(B_PATH)),
           font=font(18), fill=(40, 36, 50))
    for i, (lab, im) in enumerate(cols):
        x = pad + i * (w + pad)
        c = checker(w, h)
        c.alpha_composite(im)
        strip.alpha_composite(c, (x, cap))
        d.text((x, cap + h + 4), lab, font=font(14), fill=(40, 36, 50))
    strip.save(OUT)
    print("-> %s  %dx%d" % (OUT, strip.width, strip.height))

    # ---- 图 2：变化横条 2 倍放大 ----
    z = 2
    y_a, y_b = int(gy + y0), int(gy + k + y0)
    zw, zh = (x1 - x0) * z, (y_b - y_a) * z
    za = a.crop((x0, y_a, x1, y_b)).resize((zw, zh), Image.LANCZOS)
    zb = b.crop((x0, y_a, x1, y_b)).resize((zw, zh), Image.LANCZOS)
    zm = Image.fromarray(mark[y_a - y0:y_b - y0], "RGBA").resize((zw, zh), Image.LANCZOS)
    zstrip = Image.new("RGBA", (pad + (zw + pad) * 3, 30 + zh + pad + 22),
                       (246, 243, 250, 255))
    dz = ImageDraw.Draw(zstrip)
    dz.text((pad, 6), "变化最密的横条 y%d..%d 放大 %d 倍" % (y_a, y_b, z),
            font=font(18), fill=(40, 36, 50))
    for i, (lab, im) in enumerate((("A 现有", za), ("B 候选", zb), ("差异", zm))):
        x = pad + i * (zw + pad)
        c = checker(zw, zh)
        c.alpha_composite(im)
        zstrip.alpha_composite(c, (x, 30))
        dz.text((x, 30 + zh + 4), lab, font=font(14), fill=(40, 36, 50))
    zstrip.save(OUT_Z)
    print("-> %s  %dx%d" % (OUT_Z, zstrip.width, zstrip.height))
    return 0


if __name__ == "__main__":
    sys.exit(main())
