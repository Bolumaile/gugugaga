# -*- coding: utf-8 -*-
"""把用户给的打字定格整理成 make_seq 能直接吃的两帧。

用法：
  python tools/typing_frames_prep.py <新帧.png>

为什么要这个脚本（两件事都是实测出来的，不是预防性洁癖）：

1) **水印**：AI 站点在右下角盖"豆包AI生成"。它整个落在角色框**外面**
   （主体框右缘 x1120、底缘 y1401；水印 x1263..1501 y1452..1507），所以去水印
   = 丢掉小连通块，不需要补绘。但**必须去**：make_seq 求的是所有 alpha>16 像素
   的并集框，水印会把框从 1321 高拽到 1428 高，角色缩小到 93%。

2) **单帧独有的残留**：现有帧左爪右缘卡着一块 338px 的橙色（x695..713 y956..985），
   新帧同位置是奶白肚皮。角色设定里前肢是**黑色**毛绒，橙色只有脚掌和围巾金星，
   所以那是模型画错的多余色块。两帧轮播时它会一闪一闪 —— 闪烁比动作本身显眼得多。
   判据用"只在一帧出现、另一帧没有"，不靠人眼猜：这种块必然 blink。
   补法用**另一帧同坐标**的像素：同一角色同一光照，那块本来该长什么样它自己知道。
"""
import argparse
import os
import sys

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
BASE = os.path.join(ROOT, "assets", "ref", "typing_sit.png")
OUT_DIR = os.path.join(ROOT, "assets", "ref", "typing_frames")
BODY_MIN = 20000          # 主体连通块面积下限；小于这个的都是水印/碎屑
ALPHA = 16


def orange_mask(arr):
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    return (arr[..., 3] > ALPHA) & (r > 200) & (g > 120) & (g < 215) & (b < 140) \
        & ((r - b) > 60)


def body_mask(arr):
    m = arr[..., 3] > ALPHA
    lab, n = ndimage.label(m)
    if n <= 1:
        return m, []
    sizes = ndimage.sum(m, lab, np.arange(1, n + 1))
    ids = [int(i + 1) for i, s in enumerate(sizes) if s >= BODY_MIN]
    return (np.isin(lab, ids) if ids else m), [int(s) for s in sizes if s < BODY_MIN]


def comps(m):
    lab, n = ndimage.label(m)
    out = []
    if not n:
        return out
    sizes = ndimage.sum(m, lab, np.arange(1, n + 1))
    for i in range(n):
        if sizes[i] < 60:
            continue
        ys, xs = np.nonzero(lab == i + 1)
        out.append((int(sizes[i]), int(xs.min()), int(xs.max()),
                    int(ys.min()), int(ys.max())))
    return sorted(out, reverse=True)


def blinkers(m, other, gap=16, min_area=200):
    """本帧有、另一帧**附近也没有**的同色块 —— 那才会凭空一闪。

    不能只比"重叠率"：脚掌在另一帧多露一截、块被阴影切开，都会让重叠率很难看，
    但那是同一团绒毛变大变小，读起来是动，不是闪。所以先按 gap 膨胀另一帧的
    橙色，再判重叠 —— 挨着的算同一团，隔得远的才是多出来的东西。
    """
    near = ndimage.binary_dilation(other, iterations=gap)
    lab, n = ndimage.label(m)
    out = []
    if not n:
        return out
    sizes = ndimage.sum(m, lab, np.arange(1, n + 1))
    for i in range(n):
        if sizes[i] < min_area:
            continue
        one = lab == i + 1
        if float((one & near).sum()) / max(1., float(sizes[i])) < 0.15:
            ys, xs = np.nonzero(one)
            out.append({"area": int(sizes[i]), "mask": one,
                        "box": (int(xs.min()), int(xs.max()),
                                int(ys.min()), int(ys.max()))})
    return out


def brief(hits):
    return [(h["area"],) + h["box"] for h in hits]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="新帧（第二张打字定格）PNG 路径")
    ap.add_argument("--min-area", type=int, default=BODY_MIN)
    args = ap.parse_args()

    for p in (BASE, args.src):
        if not os.path.exists(p):
            print("!! 缺文件 %s" % p)
            return 1
    a = Image.open(BASE).convert("RGBA")
    b = Image.open(args.src).convert("RGBA")
    if a.size != b.size:
        print("!! 两帧尺寸不同 %s vs %s，make_seq 会拒绝" % (a.size, b.size))
        return 1
    A = np.asarray(a).astype(np.int16)
    B = np.asarray(b).astype(np.int16)
    print("两帧同为 %s RGBA" % (a.size,))

    # ---- 1) 去水印：只保留大连通块 ----
    mb, stray = body_mask(B)
    bb = np.asarray(b).copy()
    bb[~mb] = (0, 0, 0, 0)
    b_clean = Image.fromarray(bb, "RGBA")
    print("B 小连通块 %d 个 %s -> 已丢弃" % (len(stray), stray))

    ma, stray_a = body_mask(A)
    if stray_a:
        print("!! A 也有碎屑 %s" % stray_a)

    def box(m):
        ys, xs = np.nonzero(m)
        return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    ba, bbx = box(ma), box(mb)
    print("A 主体框 %s   B 主体框 %s   %s" % (ba, bbx, "一致" if ba == bbx else "!! 不一致"))

    # ---- 2) 单帧独有的橙色残留 ----
    oa, ob = orange_mask(A), orange_mask(B)
    repair = np.zeros_like(oa)
    hits = blinkers(oa, ob, min_area=60)
    print("只存在于 A 的橙色块（会闪）: %s" % brief(hits))
    if not hits:
        print("  -> 无需修复")

    a2 = np.asarray(a).copy()
    if hits:
        for h in hits:
            # 膨胀 3px 是为了吃掉橙色到奶白之间那圈抗锯齿过渡；但**绝不能吃掉
            # 爪子本身** —— 上一版直接并了 4px 膨胀，把前肢右缘啃出一个缺口，
            # 补出来的奶白和绒毛边界对不上，比原来的橙色块还显眼。
            repair |= ndimage.binary_dilation(h["mask"], iterations=3)

    a2 = np.asarray(a).copy()
    if hits:
        dark = A[..., :3].astype(np.int16).max(2) < 110      # 炭黑前肢本体
        blocked = int((repair & dark).sum())
        repair &= ~dark
        # 用 B 同坐标补；B 那里若是爪子或透明，退回邻近奶白
        src = np.asarray(b_clean)
        bad = (src[..., 3] < 40) | (src[..., :3].astype(np.int16).max(2) < 110)
        fill = np.where(bad[..., None], np.array([238, 226, 214, 255], np.uint8), src)
        a2[repair] = fill[repair]
        # 边界 1px 羽化，避免"贴一块过去"的生硬感
        edge = ndimage.binary_dilation(repair, iterations=1) & ~repair & ~dark
        sm = ndimage.gaussian_filter(a2[..., :3].astype(np.float32), (1.2, 1.2, 0))
        a2[..., :3][edge] = sm[edge].astype(np.uint8)
        print("  修复 %d px（膨胀想覆盖但被爪子本体挡回 %d px）"
              % (int(repair.sum()), blocked))
    a_clean = Image.fromarray(a2, "RGBA")

    # ---- 3) 落盘 ----
    if not os.path.isdir(OUT_DIR):
        os.makedirs(OUT_DIR)
    a_clean.save(os.path.join(OUT_DIR, "f_0.png"))
    b_clean.save(os.path.join(OUT_DIR, "f_1.png"))
    print("-> %s/f_0.png, f_1.png" % OUT_DIR)

    # ---- 4) 自检闸门 ----
    rc = 0
    for nm, p in (("f_0", "f_0.png"), ("f_1", "f_1.png")):
        x = np.asarray(Image.open(os.path.join(OUT_DIR, p)).convert("RGBA")).astype(np.int16)
        m, st = body_mask(x)
        c = comps(orange_mask(x))
        bx = box(m)
        print("  %s 主体框%s 碎屑%d 橙色块%s" % (nm, bx, len(st), c))
        if st:
            print("   !! 还有碎屑"); rc = 1
        if bx != ba:
            print("   !! 取景和 A 不一致，轮播会抖"); rc = 1
    # 残留必须清掉，但**星星和脚掌必须还在**（清过头会把设定元素一起抹了）
    f0 = np.asarray(Image.open(os.path.join(OUT_DIR, "f_0.png")).convert("RGBA")).astype(np.int16)
    f1 = np.asarray(Image.open(os.path.join(OUT_DIR, "f_1.png")).convert("RGBA")).astype(np.int16)
    big = [c for c in comps(orange_mask(f0)) if c[0] > 300]
    if len(big) < 3:
        print("   !! 橙色块少于 3 个（左/右脚掌 + 围巾金星），疑似补过头了"); rc = 1
    # 闪烁是**对称**的：B 有 A 没有的块一样会闪。上面只修了 A→B 一个方向，
    # 这里把两个方向都查一遍，否则"通过"只代表我查过的那半边。
    o0, o1 = orange_mask(f0), orange_mask(f1)
    for nm, m, other in (("f_0", o0, o1), ("f_1", o1, o0)):
        for h in blinkers(m, other):
            xa, xb, ya, yb = h["box"]
            print("   !! %s 有面积 %d 的橙色块 x%d..%d y%d..%d，另一帧 16px 内"
                  "没有同色 —— 会闪" % (nm, h["area"], xa, xb, ya, yb))
            rc = 1
    print("自检 %s" % ("通过" if rc == 0 else "有失败项"))
    print("下一步：python tools/make_seq.py assets/ref/typing_frames typing_still --fps 5")
    return rc


if __name__ == "__main__":
    sys.exit(main())
