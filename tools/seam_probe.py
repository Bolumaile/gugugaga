# -*- coding: utf-8 -*-
"""接缝探针：量"动作里角色有没有散成几块 / 中间有没有露出背景"。

为什么需要它：
  骨骼动画的"贴纸感/散架感"肉眼描述很含糊（"看着不像一整体"），
  必须换成可量化的两个数：

  1. **连通块数 (parts)**：把角色剪影做连通域分析。理想 = 1 块。
     >1 说明有部件**完全脱离**了身体（典型：臂/脚被转开，中间断掉）。
     只统计面积 ≥ 全剪影 0.4% 的块，忽略毛绒边缘的碎点。

  2. **内部空洞 (holes)**：把画布背景从四边 flood-fill 掉，剩下的
     背景像素就是**被角色轮廓包住、但没被填上的洞** = 缝隙露底。
     理想 = 0。

  3. **贴边像素 (clip)**：剪影触到画布边缘的像素数。>0 说明动作被画布裁掉了
     （"抬手被框挡住"就是它）。

用法：
  python tools/seam_probe.py                 # 全动作扫一遍，输出排行
  python tools/seam_probe.py arms_up wave_loop   # 只看指定动作
  python tools/seam_probe.py --sheet arms_up     # 出该动作的洋红底逐帧图
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                    # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine            # noqa: E402
from core import actions_skel as A                          # noqa: E402

RIG_DIR = os.path.join(ROOT, "rig")
OUT = os.path.join(RIG_DIR, "_check")
DT = 1 / 60.0
ALPHA_ON = 100          # 剪影阈值
MIN_PART = 0.004        # 连通块最小占比


def _font(size=16):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def analyze(im):
    """返回 (parts, holes, clip, 可视化标记图)。

    用 PIL 的 floodfill（C 实现）做连通域，比 numpy 迭代快一个量级。
    """
    a = np.asarray(im)[..., 3]
    fg = (a > ALPHA_ON)
    h, w = fg.shape
    # 背景=255，前景=0；从四角 flood 一遍，能填到的就是"外部背景"
    img = Image.fromarray(np.where(fg, 0, 255).astype(np.uint8), "L")
    d = ImageDraw.Draw(img)
    for seed in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if img.getpixel(seed) == 255:
            ImageDraw.floodfill(img, seed, 128)
    arr = np.asarray(img)
    hole_mask = (arr == 255)                      # 被包住却没填上 = 缝
    # 连通块：在剩下的前景(0)上反复 flood
    comp = np.zeros_like(arr, dtype=np.int16)
    nid = 0
    areas = []
    while True:
        # ⚠ 别用 "200+nid" 当填充色：连通块 >55 个时溢出 uint8 绕回 0，
        #   floodfill 填成"背景同色" → arr==0 恒真 → 死循环。统一填 250，
        #   用"填前是 0 / 填后是 250"的差分圈出本块。
        rem = np.argwhere(arr == 0)
        if len(rem) == 0:
            break
        nid += 1
        before = (arr == 0)
        ImageDraw.floodfill(img, (int(rem[0][1]), int(rem[0][0])), 250)
        arr = np.asarray(img)
        sel = before & (arr == 250)
        if not sel.any():
            break
        areas.append(int(sel.sum()))
        comp[sel] = nid
    total = max(1, int(fg.sum()))
    keep = [i for i, ar in enumerate(areas) if ar >= MIN_PART * total]
    parts = len(keep)
    # 可视化：整体灰、脱离块上色、空洞标红
    vis = np.zeros((h, w, 3), np.uint8)
    vis[..., :] = (255, 0, 255)
    base = np.asarray(im)[..., :3].copy()
    vis[fg] = np.clip(base[fg] * 0.35 + 150, 0, 255).astype(np.uint8)
    vis[hole_mask] = (255, 0, 0)
    # ★ 调色板里**不能出现接近纯红 (255,0,0) 的颜色**，否则"洞"和"脱离块"在图上
    #   根本分不出来（原 palette[0] 是 (255,60,60)，肉眼与纯红无异 —— 踩过）。
    palette = [(60, 140, 255), (40, 200, 90), (255, 190, 0),
               (170, 70, 255), (0, 210, 210), (255, 255, 255)]
    for k, i in enumerate(keep):
        vis[comp == i + 1] = palette[k % len(palette)]
    # 贴边
    edge = np.zeros((h, w), bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    clip = int((fg & edge).sum())
    if clip:
        vis[fg & edge] = (255, 255, 0)
    return parts, int(hole_mask.sum()), clip, vis


def scan(names=None, H=300, n=14, verbose=True):
    rig = Rig(RIG_DIR, work_h=H)
    entries = []
    for grp in (A.MENU_POSE, A.MENU_FACE, A.MENU_EGG):
        entries += list(grp)
    entries += [("交互·拖拽", A.drag_lifted), ("交互·落地", A.drop_land),
                ("交互·慌张", A.rapid_panic)]
    rows = []
    worst = []
    for label, fn in entries:
        key = getattr(fn, "__name__", label)
        if names and not any(nm in key or nm in label for nm in names):
            continue
        eng = SkelEngine(IdleDrive(H=H, seed=3))
        eng.play(fn(), force=True)
        dur = eng.action.duration
        step = max(1, int(dur / DT) // n)
        mp = mh = mc = 0
        frame_bad = None
        for i in range(int(dur / DT) + 1):
            eng.step(DT)
            if i % step:
                continue
            im = rig.render(eng.nested())
            p, hh, c, vis = analyze(im)
            score = (p, hh, c)
            if score > (mp, mh, mc):
                mp, mh, mc = p, hh, c
                frame_bad = (i * DT, im, vis)
        rows.append((label, key, mp, mh, mc, dur))
        if frame_bad and (mp > 1 or mh > 60 or mc > 0):
            worst.append((label, frame_bad[0], frame_bad[1], frame_bad[2],
                          mp, mh, mc))
        if verbose:
            flag = "OK "
            if mp > 1:
                flag = "散!"
            elif mh > 60:
                flag = "缝!"
            elif mc > 0:
                flag = "裁!"
            print("  %s %-16s parts=%d holes=%-6d clip=%-5d  dur=%.2fs"
                  % (flag, label, mp, mh, mc, dur))
    return rows, worst


def sheet(items, rig, name="seam_sheet"):
    """把多个动作的最差帧并排画出来（洋红=背景，红=洞，彩=脱离块）。"""
    if not items:
        print("（没有需要展示的问题帧）")
        return None
    tw = 320
    tiles = []
    for label, t, im, vis, p, hh, c in items:
        tiles.append((label, t, Image.fromarray(vis).resize(
            (tw, int(tw * vis.shape[0] / vis.shape[1])), Image.NEAREST)))
    cols = 5
    th = tiles[0][2].height
    rows = (len(tiles) + cols - 1) // cols
    S = Image.new("RGB", (cols * (tw + 8) + 8, rows * (th + 34) + 8),
                  (245, 245, 245))
    d = ImageDraw.Draw(S)
    f = _font(15)
    for i, (label, t, im) in enumerate(tiles):
        r, cc = divmod(i, cols)
        x = 8 + cc * (tw + 8)
        y = 8 + r * (th + 34)
        S.paste(im, (x, y + 22))
        d.text((x + 2, y + 2), "%s  t=%.2f" % (label, t), font=f,
               fill=(30, 30, 30))
    p = os.path.join(OUT, "_%s.png" % name)
    S.save(p)
    print("-> %s  %s" % (p, S.size))
    return p


def main():
    os.makedirs(OUT, exist_ok=True)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    do_sheet = "--sheet" in sys.argv
    H = int(os.environ.get("SEAM_H", "300"))
    names = args or None
    rows, worst = scan(names, H=H)
    rig = Rig(RIG_DIR, work_h=H)
    print("\n画布 %dx%d  (%.3f)   留白 L/R=%d T=%d B=%d"
          % (rig.canvas_w, rig.canvas_h,
             rig.canvas_w / float(rig.canvas_h),
             rig.pad_l, rig.pad_t, rig.pad_b))
    if rows:
        bad = [r for r in rows if r[2] > 1 or r[3] > 60 or r[4] > 0]
        print("有问题 %d / %d 个动作" % (len(bad), len(rows)))
        bg = sorted(rows, key=lambda r: -(r[2] * 10000 + r[3] + r[4] * 10))[:12]
        print("\n最差 12：")
        for label, key, p, hh, c, dur in bg:
            print("  %-16s parts=%-2d holes=%-6d clip=%-5d" % (label, p, hh, c))
    if do_sheet:
        worst.sort(key=lambda x: -(x[4] * 10000 + x[5] + x[6] * 10))
        sheet(worst[:15], rig)


if __name__ == "__main__":
    main()
