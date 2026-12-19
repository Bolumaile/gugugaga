"""把纯绿背景单视图重排成 1:1 方形的身份参考图。

为什么要这一步：源图是 2496x1664 横图，主体高占 90%、头顶只剩 59px，
拿它直接当首帧，鳍一抬就出画（这就是当初凭空长出黄手掌的那个画幅条件）。
同时源图的绿是带渐变的中等绿（边框环 G 占比 0.45~0.63），不是 #00FF00，
下游 vid_to_seq 的纯色键抠不干净，所以统一重铺成平绿方画布。

做法是**只把背景像素重涂成平绿**，不做 alpha 合成：
软 alpha + 收边 + 羽化 这套旋钮试过两轮，收边会啃掉尾巴和投影，
硬阈值又会把接近中性的暗绒毛（实测 gscore 只有 1.62）判成背景、在身上抠绿洞。
重涂只改背景，主体一个像素不动，形状天然忠实于源图。

自检不是装饰：任何一项不过就退出码 1，不产出。
"""
from __future__ import annotations

from pathlib import Path as _ProjectPath
_PROJECT_DIR = _ProjectPath(__file__).resolve().parents[1]
_LOCAL_ART = _PROJECT_DIR / 'assets' / 'local'
if not _LOCAL_ART.is_dir():
    _LOCAL_ART = (_PROJECT_DIR.parent.parent / '咕咕嘎嘎')

import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hand_color_probe import amber, suspect  # noqa: E402

CANVAS = 1280
CHAR_H = 0.62      # 主体高占画布比例
HEADROOM = 0.20    # 头顶留白占画布比例
GREEN = (0, 255, 0)
CONF = 1.35      # 明确是主体
POSS = 0.92      # 可能是主体
NEAR = 10        # 宽松判据只在贴着确定主体这么近的范围内生效；16 只多收回 1151px 发梢
                 # 却多吞 4556px 脚边灰投影（新增像素 56% 是中亮度灰），实测净亏


def gscore(rgb):
    """绿屏得分：越大越像主体，**和亮度无关**。

    不能用绝对绿溢出 `G-max(R,B)`：地上的投影是暗绿 (37,88,55)，
    绝对溢出只有 33，会被当成主体搬过来（实测侧视图脚下多一条硬边拖影）。
    比值判据下投影 0.77 / 黑绒毛 1.62~1.95 / 脚掌黄 2.46，分得开。
    """
    a = rgb.astype(np.float64)
    g = a[..., 1].clip(1)
    return np.maximum(a[..., 0] / (0.55 * g), a[..., 2] / (0.85 * g))


def fgmask(rgb):
    """两级绿键。

    单一颜色阈值救不回脑后的黑色发梢：实测把阈值从 1.35 一路降到 0.9，
    发梢保留率 0.47→0.83 的同时暗投影误入率 0.36→0.79 同步涨上去 ——
    近黑绒毛和暗绿投影在这套得分里本来就重叠，分不开。
    改成看**邻接**：发梢必然紧贴已经确证的头发，投影铺在开阔地上。
    宽松判据只在距确定主体 10px 内生效，实测发梢保留 0.71、开阔绿底里
    零孤立前景、gscore<0.8 的真绿混入 0 个像素。
    """
    s = gscore(rgb)
    conf = s >= CONF
    return conf | ((s >= POSS) & (ndimage.distance_transform_edt(~conf) <= NEAR))


def excess(rgb):
    a = rgb.astype(np.int16)
    return a[..., 1] - np.maximum(a[..., 0], a[..., 2])


def flatten(rgb):
    """背景像素重涂成平绿，主体原样保留。返回 (图, 前景掩码)。"""
    fg = fgmask(rgb)
    out = rgb.copy()
    out[~fg] = GREEN
    return out, fg


def fill_holes(flat, fg):
    """补**与边框不连通**的孤立绿点，用最近的前景色回填。

    近黑绒毛的色相不可靠（实测 (18,25,20) 的 gscore 只有 1.31），会被误判成
    背景留下绿噪点；而发梢与围巾之间那种敞口绿槽连通到画幅外，不会被碰 ——
    正是要的区分。
    """
    holes = ndimage.binary_fill_holes(fg) & ~fg
    return repaint(flat, fg, holes)


def repaint(flat, fg, add):
    """把 `add` 里的像素涂成最近的前景色，返回 (图, 并入后的前景掩码)。"""
    if add.any():
        idx = ndimage.distance_transform_edt(~fg, return_distances=False, return_indices=True)
        flat[add] = flat[tuple(c[add] for c in idx)]
    return flat, fg | add


def disk(r):
    y, x = np.ogrid[-r:r + 1, -r:r + 1]
    return x * x + y * y <= r * r


def bbox(mask, min_occ=3):
    """稳健外接框：行/列至少要占据 `min_occ` 像素才算数，避免一颗投影碎屑
    把画幅撑大、把角色缩小。"""
    ys, xs = np.nonzero(mask)
    if not len(ys):
        raise ValueError("掩码为空")
    rows = np.bincount(ys, minlength=mask.shape[0])
    cols = np.bincount(xs, minlength=mask.shape[1])
    ry = np.nonzero(rows >= min_occ)[0]
    rx = np.nonzero(cols >= min_occ)[0]
    return int(ry.min()), int(ry.max()) + 1, int(rx.min()), int(rx.max()) + 1


def profile(mask, bins=40):
    """逐行宽度轮廓（按主体 bbox 归一）。缩放无关，能抓到帽球被啃掉一条。

    宽度按**列占用率**取，不用 min-max 跨度：跨度会被一颗杂点撑开 —— 侧视图
    第 37 带源图 0.78 vs 成品 0.39 就是这么来的，实际差的是一两个投影碎屑。
    """
    y0, y1, x0, x1 = bbox(mask)
    h, w = y1 - y0, x1 - x0
    out = np.zeros(bins)
    for b in range(bins):
        m = mask[y0 + int(b * h / bins):y0 + int((b + 1) * h / bins), :]
        cols = np.nonzero(m.sum(0) >= max(2, 0.25 * m.shape[0]))[0]
        out[b] = (cols.max() - cols.min() + 1) / w if len(cols) else 0.0
    return out


def compose(flat, fg):
    """按稳健 bbox 裁出主体，缩放到 CHAR_H，居中贴到 1:1 平绿画布。"""
    y0, y1, x0, x1 = bbox(fg)
    sub = flat[y0:y1, x0:x1]
    h = int(round(CANVAS * CHAR_H))
    w = int(round(sub.shape[1] * h / sub.shape[0]))
    sub = np.asarray(Image.fromarray(sub).resize((w, h), Image.LANCZOS))

    top = int(round(CANVAS * HEADROOM))
    left = (CANVAS - w) // 2
    canvas = np.zeros((CANVAS, CANVAS, 3), np.uint8)
    canvas[:] = GREEN
    canvas[top:top + h, left:left + w] = sub

    # 浅缺口回填放在**输出尺度**做：源尺度的闭运算缩下来只剩两三个像素，
    # 会被重新判成背景，白做；而且那样源图和成品不在同一尺度上比，
    # profile 判据会把一次刻意的修补报成"主体被啃了"。
    # 两脚之间那条投影带就是这种浅缺口，不处理底缘会长出绿锯齿。
    reg = canvas[top:top + h, left:left + w]
    fg_out = fgmask(reg)
    _, fg_out = repaint(reg, fg_out,
                        ndimage.binary_closing(fg_out, structure=disk(3)) & ~fg_out)
    return despill(canvas), (top, top + h, left, left + w)


def is_flat_green(out):
    a = out.astype(np.int16)
    return (np.abs(a[..., 0]) < 24) & (np.abs(a[..., 1] - 255) < 24) & (np.abs(a[..., 2]) < 24)


def despill(out):
    """压掉 LANCZOS 在轮廓上混出来的绿光晕。

    必须在缩放合成**之后**做：之前试过在源图上做，可半透明边缘还要和平绿
    再混一次，绿又回来了。
    也不能不加条件：平绿背景自己就是最大溢出的像素，无脑 clamp 会把整张画布
    压成 (0,6,0) 近黑（第一版就栽在这，判据当时还没管背景色）。
    """
    a = out.astype(np.float64)
    spill = a[..., 1] - np.maximum(a[..., 0], a[..., 2])
    m = (spill > 6) & ~is_flat_green(out)
    a[..., 1] = np.where(m, np.maximum(a[..., 0], a[..., 2]) + 6, a[..., 1])
    return np.clip(a, 0, 255).astype(np.uint8)


def check(out_rgb, src_prof):
    """各项判据，返回问题列表。"""
    bad = []
    a = fgmask(out_rgb)
    if not a.any():
        return ["画面里没有主体"]
    y0, y1, _, _ = bbox(a)

    s, foot, _ = suspect((a * 255).astype(np.uint8), amber(out_rgb.astype(np.int16)))
    if foot == 0:
        bad.append("脚被抠没了（foot=0，嫌疑黄判据会恒真）")
    if s is not None and int(s.sum()) > 0:
        bad.append("残留嫌疑黄 %dpx" % int(s.sum()))

    top_m, bot_m, ch = y0 / CANVAS, (CANVAS - y1) / CANVAS, (y1 - y0) / CANVAS
    if top_m < 0.15:
        bad.append("头顶留白只有 %.1f%%，抬臂放不下" % (top_m * 100))
    if bot_m < 0.10:
        bad.append("脚下留白只有 %.1f%%" % (bot_m * 100))
    if abs(ch - CHAR_H) > 0.03:
        bad.append("主体高 %.1f%% 偏离目标 %.0f%%" % (ch * 100, CHAR_H * 100))

    prof = profile(a)
    d = np.abs(prof - src_prof)
    if float(d.max()) > 0.18:
        b = int(np.argmax(d))
        bad.append("第 %d 行带轮廓宽 %.2f vs 源图 %.2f，主体被啃了" % (b, prof[b], src_prof[b]))

    # 背景必须真的是平绿 #00FF00：下游 vid_to_seq 按纯色键抠，
    # 上一版 despill 把画布压成近黑就是这条没人管。
    pure = float(is_flat_green(out_rgb)[~a].mean())
    if pure < 0.995:
        bad.append("背景只有 %.2f%% 是平绿，下游纯色键抠不干净" % (pure * 100))

    edge = a & ~ndimage.binary_erosion(a, np.ones((3, 3)))
    inner = ndimage.binary_dilation(edge, np.ones((5, 5))) & a & ~edge
    fringe = float(excess(out_rgb)[inner].mean())
    if fringe > 8:
        bad.append("轮廓内侧平均绿溢出 %.1f，还有绿边" % fringe)

    return bad


def main():
    here = Path(__file__).resolve().parent.parent
    jobs = [("front", "黑粉白咕正视图-纯绿背景"), ("side", "黑粉白咕侧视图-纯绿背景"),
            ("back", "黑粉白咕背视图-纯绿背景")]
    fails = 0
    for tag, src in jobs:
        rgb = np.asarray(Image.open(str(_LOCAL_ART / '%s.png') % src).convert("RGB"))
        flat, fg = flatten(rgb)
        flat, fg = fill_holes(flat, fg)
        out, box = compose(flat, fg)
        bad = check(out, profile(fg))
        p = here / "assets" / "gen" / ("id_%s.png" % tag)
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(out).save(p)
        print("%-6s -> %s (%d,%d) 主体y[%d,%d]  %s"
              % (tag, p.relative_to(here), CANVAS, CANVAS, box[0], box[1],
                 "通过" if not bad else "不合格: " + "; ".join(bad)))
        fails += bool(bad)

    tiles = [Image.open(here / "assets" / "gen" / ("id_%s.png" % t)).resize((420, 420))
             for t, _ in jobs]
    sheet = Image.new("RGB", (420 * 3 + 20, 420), (255, 255, 255))
    for i, im in enumerate(tiles):
        sheet.paste(im, (i * 430, 0))
    sheet.save(here / "rig" / "_check" / "_id_square.png")
    print("对比图 rig/_check/_id_square.png")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
