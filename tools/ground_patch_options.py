# -*- coding: utf-8 -*-
"""两腿之间那块烘焙进 body.png 的"近白底色"—— 三种补法各渲一张真机 180px 图，供挑选。

背景：`rig/body.png` 里两腿之间的缝隙不是透明，也不是黑绒毛，而是一块**全不透明的
近白**（原立绘的白底残留）。它跟身体 4-连通、又全不透明，所以
`rig_kill_ground_shadow.py`（只管悬空的半透明雾）结构上抓不到它，删它必然改剪影 ——
这是个"补什么颜色"的决定，不是"清不清理"的决定，得先看再定。

只诊断、只出图，**不写回任何文件**。

用法：
  python tools/ground_patch_options.py
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import rig_kill_ground_shadow as G                                # noqa: E402

SCREEN_H = 180          # DEFAULT_CONFIG["height"]，桌宠真实显示高度
Y_FLOOR = 1000          # 肚子奶白绒毛大约在 y665..926，再往下才是腿缝那截
WHITE_MIN = 185         # 三通道都高于此才算"近白"
MIN_H = 8               # 连通块高度低于此 = 细线，不并入本轮方案
MIN_AREA = 200


def patch_mask(a):
    """全不透明 + 近白 + 位于腿缝以下 —— 按连通块报出来，别一把梭覆盖到肚子。"""
    al = a[..., 3]
    rgb = a[..., :3].astype(np.int64)
    cand = (al >= 250) & (rgb.min(2) > WHITE_MIN)
    cand[:Y_FLOOR, :] = False
    lab, n = ndimage.label(cand)
    ids = np.arange(1, n + 1)
    areas = ndimage.sum(np.ones_like(lab), lab, index=ids)
    ymin = ndimage.minimum(np.where(cand, np.arange(a.shape[0])[:, None], 1 << 20), lab, index=ids)
    ymax = ndimage.maximum(np.where(cand, np.arange(a.shape[0])[:, None], -1), lab, index=ids)
    keeps, lines, good = [], [], []
    for k, i in enumerate(ids):
        if areas[k] < MIN_AREA:
            continue
        ys, xs = np.nonzero(lab == i)
        h = int(ymax[k] - ymin[k] + 1)
        d = {"px": int(areas[k]), "y": (int(ymin[k]), int(ymax[k])),
             "x": (int(xs.min()), int(xs.max())), "h": h,
             "rgb": tuple(int(v) for v in np.median(rgb[ys, xs], 0))}
        (keeps if h >= MIN_H else lines).append(d)
        if h >= MIN_H:
            good.append(int(i))
    keeps.sort(key=lambda d: -d["px"])
    lines.sort(key=lambda d: -d["px"])
    return np.isin(lab, good), keeps, lines


def sample_charcoal(a, m):
    """补丁四周 12px 环带里的深色绒毛中位色 —— 补色直接从它自己身上取。"""
    ring = ndimage.binary_dilation(m, iterations=12) & ~ndimage.binary_dilation(m, iterations=3)
    rgb = a[..., :3].astype(np.int64)
    dark = ring & (rgb.max(2) < 110) & (a[..., 3] >= 250)
    if dark.sum() < 500:
        raise SystemExit("!! 补丁周围只有 %d px 深色绒毛，取不到补色，判据得重定" % int(dark.sum()))
    return tuple(int(v) for v in np.median(rgb[dark], 0)), int(dark.sum())


def sample_cream(a):
    """肚子奶白绒毛中位色：身体上半部（y<900）里的高亮暖白。"""
    rgb = a[..., :3].astype(np.int64)
    lum = rgb.mean(2)
    warm = (np.arange(a.shape[0])[:, None] < 900) & (a[..., 3] >= 250)
    sel = warm & (lum > 200) & (rgb[..., 0] >= rgb[..., 2])
    if sel.sum() < 5000:
        raise SystemExit("!! 只取到 %d px 奶白绒毛，肚子取样区要重定" % int(sel.sum()))
    return tuple(int(v) for v in np.median(rgb[sel], 0)), int(sel.sum())


def fill(a, m, col):
    b = a.copy()
    b[m, 0], b[m, 1], b[m, 2] = col
    return b


def punch(a, m):
    b = a.copy()
    b[m, 3] = 0
    return b


def tile(img_rgba, bg, crop=None, zoom=1):
    im = Image.fromarray(img_rgba.astype(np.uint8))
    base = Image.new("RGBA", im.size, (bg, bg, bg, 255))
    base.alpha_composite(im)
    im = base.convert("RGB")
    if crop:
        im = im.crop(crop)
    if zoom > 1:
        im = im.resize((im.width * zoom, im.height * zoom), Image.NEAREST)
    return im


def _font(size=13):
    """PIL 的默认位图字体没有汉字，标签会糊成一排方框。"""
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def label(im, text):
    d = ImageDraw.Draw(im)
    f = _font()
    b = d.textbbox((3, 3), text, font=f)
    d.rectangle([0, 0, b[2] + 3, b[3] + 3], fill=(0, 0, 0))
    d.text((3, 3), text, fill=(255, 240, 120), font=f)
    return im


def main():
    path = os.path.join(ROOT, "rig", "body.png")
    a = np.asarray(Image.open(path).convert("RGBA")).astype(np.uint8).copy()
    m, keeps, lines = patch_mask(a)
    print("== 腿缝近白残留（全不透明，y>=%d，面积>=%d）" % (Y_FLOOR, MIN_AREA))
    for d in keeps:
        print("   入选 面积 %5d  y[%d,%d] x[%d,%d] 中位 rgb %s"
              % (d["px"], *d["y"], *d["x"], d["rgb"]))
    for d in lines[:6]:
        print("   细线 面积 %5d  y[%d,%d] x[%d,%d] 中位 rgb %s  —— 高 %dpx < %d，本轮不动"
              % (d["px"], *d["y"], *d["x"], d["rgb"], d["h"], MIN_H))
    if len(lines) > 6:
        print("   …其余 %d 条更小" % (len(lines) - 6))
    if not keeps:
        print("!! 没找到候选块 —— 判据（Y_FLOOR/WHITE_MIN/MIN_AREA）得先复核，别当成已经修好了")
        return 1
    ys, xs = np.nonzero(m)
    print("   合计 %d px，外接框 y[%d,%d] x[%d,%d]"
          % (m.sum(), ys.min(), ys.max(), xs.min(), xs.max()))

    charcoal, nc = sample_charcoal(a, m)
    cream, ncr = sample_cream(a)
    print("   取样：周围深色绒毛中位 %s（%d px）｜肚子奶白中位 %s（%d px）"
          % (charcoal, nc, cream, ncr))
    # 反证：奶白取样区（y<900）不许碰到补丁，否则"补色"是拿病灶自己调出来的。
    # 环带那一侧不必查 —— 构造时就 & ~m 了，查它是恒真。
    belly = np.zeros_like(m)
    belly[:900, :] = True
    print("   反证：奶白取样区与补丁重叠 %d px（应为 0）" % int((belly & m).sum()))
    assert not (belly & m).any()

    variants = [("现状", a), ("A 补炭黑绒毛", fill(a, m, charcoal)),
                ("B 直接掏空", punch(a, m)), ("C 补奶白绒毛", fill(a, m, cream))]

    # ---- 渲染：真机 180px，深/浅两种桌面底 ----
    shots = []
    for name, arr in variants:
        full = np.asarray(G.rig_with(arr, work_h=SCREEN_H).render({}).convert("RGBA")).astype(np.int64)
        rest = np.asarray(G.rig_with(arr, work_h=SCREEN_H).render(G.POSES["摆身"]).convert("RGBA")).astype(np.int64)
        shots.append((name, full, rest))
        print("   渲染 %s -> %s" % (name, full.shape[:2]))

    base_full = shots[0][1]
    # 先确认 work_h 就是"真机显示高"：静息剪影量出来必须约等于 SCREEN_H，
    # 否则下面所有"多少屏幕像素"的数字都要再乘一个系数，等于没量。
    sil = base_full[..., 3] > 0
    sy, sx = np.nonzero(sil)
    sil_h = int(sy.max() - sy.min() + 1)
    print("   剪影 %d 高 × %d 宽（画布 %s），期望高≈%d"
          % (sil_h, int(sx.max() - sx.min() + 1), base_full.shape[:2], SCREEN_H))
    if abs(sil_h - SCREEN_H) > 0.08 * SCREEN_H:
        raise SystemExit("!! 渲染出来的角色高 %d px，不是真机 %d px —— work_h 没传到底，"
                         "这张图上的所有像素数都要重算" % (sil_h, SCREEN_H))
    # 全身 tile 的取景：按**所有方案剪影的并集**裁，一张都不许多切掉内容。
    u = np.zeros_like(sil)
    for _, f, sw in shots:
        u |= (f[..., 3] > 0) | (sw[..., 3] > 0)
    uy, ux = np.nonzero(u)
    body_crop = (max(0, ux.min() - 5), max(0, uy.min() - 5),
                 min(base_full.shape[1], ux.max() + 6), min(base_full.shape[0], uy.max() + 6))
    print("   全身 tile 取景 %s（并集，未裁任何方案的内容）" % (body_crop,))

    moved = {nm: int((np.abs(sw - f).max(2) > 0).sum()) for nm, f, sw in shots}
    print("   姿态自检（摆身相对静息，逐方案）%s" % moved)
    static = sorted(nm for nm, v in moved.items() if v == 0)

    print("   反证：每个方案必须真的改变渲染像素（0 = 掩码或姿态没接上，图是假的）")
    boxes = []
    for name, full, _ in shots[1:]:
        d = np.abs(full - base_full).max(2) > 1
        if not d.any():
            raise SystemExit("!! 方案「%s」渲染后与现状完全一致 —— 掩码 0 px 命中或被上层挡住了，"
                             "这不是'看不出差别'，是没测到" % name)
        yy, xx = np.nonzero(d)
        print("      %-12s 变色 %5d px  y[%d,%d] x[%d,%d]"
              % (name, int(d.sum()), yy.min(), yy.max(), xx.min(), xx.max()))
        boxes.append((int(xx.min()), int(yy.min()), int(xx.max()) + 1, int(yy.max()) + 1))
    x0 = min(b[0] for b in boxes); y0 = min(b[1] for b in boxes)
    x1 = max(b[2] for b in boxes); y1 = max(b[3] for b in boxes)
    print("   变色区合并（真实显示像素）y[%d,%d] x[%d,%d] = %d 高 × %d 宽"
          % (y0, y1, x0, x1, y1 - y0, x1 - x0))

    crop = (max(0, x0 - 18), max(0, y0 - 18),
            min(base_full.shape[1], x1 + 18), min(base_full.shape[0], y1 + 18))
    zoom = max(2, min(6, 260 // max(1, crop[2] - crop[0])))
    print("   腿部放大取景 %s → %d×%d @%d×" % (crop, crop[2] - crop[0], crop[3] - crop[1], zoom))

    # ---- 端到端指标：补丁那块位置到底还剩多少"看着发白"的像素 ----
    # 判据压在**合成后的桌面底**上，不压 alpha —— 掏空方案在深色桌面上是 0，
    # 换浅色壁纸就整块回来，只看 alpha 会把它误判成"已经干净"。
    # 区域取**变色框本身**、不外扩：外扩 4px 会圈进肚皮下缘的奶白绒毛，浅色底那一列
    # 就被真实内容填满，四个方案的区别被冲掉（实测 现状 128 / A 71 —— 反而看不出好坏）。
    zone = np.zeros(base_full.shape[:2], bool)
    zone[y0:y1, x0:x1] = True
    print("   补丁位置在屏幕上 %d×%d，逐方案数'看着发白'的像素（该框共 %d px）："
          % (x1 - x0, y1 - y0, int(zone.sum())))
    white = {}
    for nm, full, _ in shots:
        row = []
        for bg in (30, 235):
            c = G.composite(full, bg)
            row.append(int((zone & (c.min(2) > 185)).sum()))
        white[nm] = row
        print("      %-12s 深底 %4d px  浅底 %4d px" % (nm, row[0], row[1]))
    if white[shots[0][0]][0] == 0:
        raise SystemExit("!! 现状在该框里一个发白像素都没有 —— 取景或判据错了，"
                         "上面这组 0 全是恒真")

    rows = []
    for name, full, _ in shots:
        t_dark = tile(full, 30, crop=body_crop)
        t_light = tile(full, 235, crop=body_crop)
        t_zoom = tile(full, 30, crop=crop, zoom=zoom)
        h = max(t_dark.height, t_light.height, t_zoom.height) + 6
        w = t_dark.width + t_light.width + t_zoom.width + 18
        row = Image.new("RGB", (w, h), (255, 255, 255))
        x = 0
        for t, lab in ((t_dark, "%s｜桌面深底" % name), (t_light, "%s｜桌面浅底" % name),
                       (t_zoom, "腿部 %d×（深底）" % zoom)):
            t = t.copy()
            label(t, lab)
            row.paste(t, (x, 0))
            x += t.width + 9
        rows.append(row)
    W = max(r.width for r in rows)
    H = sum(r.height + 6 for r in rows)
    sheet = Image.new("RGB", (W, H), (250, 250, 250))
    y = 0
    for r in rows:
        sheet.paste(r, (0, y))
        y += r.height + 6
    out = os.path.join(ROOT, "rig", "_check", "_ground_opt.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    sheet.save(out)
    print("\n方案图 ->", os.path.relpath(out, ROOT), sheet.size)
    if static:
        print("!! 警告：方案 %s 的摆身渲染一动没动，姿态键可能没被认出来" % static)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
