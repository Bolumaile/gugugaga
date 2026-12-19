# -*- coding: utf-8 -*-
"""量一件事：帧序列里，**上半身**出现了一块"脚掌色"的肉（= 视频模型凭空画的手）。

为什么这么量：角色的手是**黑色绒毛鳍状翼**，末端没有手指、没有黄色掌。
而脚是黄色的蹼。所以只要量到"和脚同色相、又不长在脚上的一团像素"，
基本就能断定那里被画了一只不该存在的手 —— 用色相找，比在一百多帧里用眼睛翻可靠。

★ 不要用"水平切一刀"来分上身/下身。第一版就是这么写的（内容 bbox 上 70%），
  结果 hop 的"峰值"帧外接框正好压在切线上（y[328,597]，cut=597）—— 那根本不是手，
  是**脚被切线腰斩**。对照组当场不干净，判据直接作废。
  现在改成按**连通性**：贴着内容底边的那几块黄是脚，其余的黄才是嫌疑手。
  脚和手在空间上必然断开（手长在抬起的翅膀尖上），所以这个划分不依赖任何拍脑袋的比例。

用法：
    python tools/hand_color_probe.py                # 默认查 wave 和 hop
    python tools/hand_color_probe.py --seq wave     # 只查一条
    python tools/hand_color_probe.py --curve        # 逐帧打印，找峰值帧
    python tools/hand_color_probe.py --png out.png  # 顺带存一张峰值帧标注图
"""
import os
import sys
import argparse

import numpy as np
from PIL import Image
from scipy import ndimage

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BAND = 0.12    # 底锚带占**身体高度**的比例：底边往上这么多范围内的黄块都算脚
MIN_HAND = 120  # 小于这个面积的孤立黄是腮红/围巾星星扣一类的小装饰，不算手


def load(path):
    return np.asarray(Image.open(path).convert("RGBA"), dtype=np.uint8)


def amber(rgb):
    """脚掌黄：红明显高于蓝、绿在中间。黑色鳍状翼进不来（r 太低）。"""
    r = rgb[..., 0].astype(np.int16)
    g = rgb[..., 1].astype(np.int16)
    b = rgb[..., 2].astype(np.int16)
    return (r > 120) & (r - b > 60) & (g - b > 20) & (r - g > 20)


def suspect(alpha, am):
    """从黄色掩码里剔掉"脚"，返回 (嫌疑掩码, 脚的像素数, 内容bbox)。

    脚怎么认：以**内容底边**为锚，往上 `BAND * 身体高` 的那条带里，凡是底边落进
    带子的黄块都算脚。注意锚点是内容底边，不是黄块自己的底边 —— 第一版用黄块
    范围，hop 起跳时脚会蜷到半空，整片脚都被当成嫌疑手（实测 f_00 误报 2012 px）。
    也不是一条绝对高度的横线 —— 角色在画面里会上上下下，横线必然腰斩脚。
    """
    ys, xs = np.nonzero(alpha > 32)
    if not len(ys):
        return None, 0, None
    y0, y1 = int(ys.min()), int(ys.max())
    band = y1 - max(1, int(BAND * (y1 - y0)))
    lab, n = ndimage.label(am, structure=np.ones((3, 3)))
    if not n:
        return np.zeros_like(am), 0, (y0, y1, int(xs.min()), int(xs.max()))
    ids = np.arange(1, n + 1)
    rows = np.arange(alpha.shape[0])[:, None]
    bottoms = ndimage.maximum(np.where(am, rows, 0), lab, index=ids)
    sizes = ndimage.sum(am, lab, index=ids)
    feet = ids[bottoms >= band]
    foot_px = int(np.isin(lab, feet).sum()) if len(feet) else 0
    bg = alpha < 32
    keep = []
    for i in ids:
        if i in feet or sizes[i - 1] < MIN_HAND:
            continue
        b = lab == i
        # ★ 必须**贴着背景**。围巾上那两枚小熊挂饰、星星扣、腮红都是同一个色相，
        #   但它们画在身体内部，四周被白绒毛包住；凭空多出来的手长在抬起的翅膀尖上，
        #   必然凸出到背景里。少了这一条，hop 的对照组会被挂饰刷出 872 px 的中位，
        #   整条曲线就没有可比性了（实测 f_00 误报 2012 px）。
        if (ndimage.binary_dilation(b, np.ones((3, 3))) & bg).any():
            keep.append(i)
    return am & np.isin(lab, np.array(keep, dtype=ids.dtype)), foot_px, \
        (y0, y1, int(xs.min()), int(xs.max()))


def extent(mask):
    """掩码的非零个数 + 外接框。外接框只用来定位那团黄在哪，不做连通性判断。"""
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return 0, None
    return int(len(ys)), (int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max()))


def measure_dir(d, curve=False):
    files = sorted(f for f in os.listdir(d) if f.lower().endswith(".png"))
    if not files:
        return None
    rows = []
    for i, f in enumerate(files):
        a = load(os.path.join(d, f))
        al = a[..., 3]
        am = amber(a[..., :3]) & (al > 32)
        sus, foot_px, _ = suspect(al, am)
        n_sus, box = extent(sus)
        rows.append((f, n_sus, foot_px, box))
        if curve and (i % 5 == 0 or i == len(files) - 1):
            print(f"  {f:>10}  嫌疑黄 {n_sus:>5}  脚 {foot_px:>6}  {box if box else ''}")
    return rows


def summarize(tag, rows, curve=False):
    if rows is None:
        print(f"{tag}: 目录为空")
        return 0
    sus = np.array([r[1] for r in rows])
    feet = np.array([r[2] for r in rows])
    peak = int(sus.argmax())
    print(f"\n=== {tag} · {len(rows)} 帧 ===")
    print(f"  脚（对照，应当一直很大）  中位 {int(np.median(feet)):>6}")
    print(f"  嫌疑黄（=凭空多出的手）    中位 {int(np.median(sus)):>6}   "
          f"峰值 {sus[peak]:>5} @ {rows[peak][0]}  {rows[peak][3]}")
    for th in (120, 400, 800):
        print(f"    > {th:>4} px 的帧数: {(sus > th).sum():>3} / {len(rows)}")
    if curve:
        measure_dir(os.path.join(ROOT, "rig", "seq", tag), curve=True)
    return int((sus > 400).sum())


def annotate(d, fname, out):
    """把嫌疑黄描红，存一张肉眼可核对的图。"""
    a = load(os.path.join(d, fname)).copy()
    al = a[..., 3]
    am = amber(a[..., :3]) & (al > 32)
    sus, _, _ = suspect(al, am)
    vis = a[..., :3].copy()
    vis[sus] = (255, 0, 0)
    Image.fromarray(vis).save(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seq", action="append", help="只查指定序列，可重复")
    ap.add_argument("--curve", action="store_true", help="逐帧打印")
    ap.add_argument("--png", help="存一张峰值帧标注图到该路径")
    args = ap.parse_args()
    tags = args.seq or ["wave", "hop"]
    hits = {}
    for t in tags:
        d = os.path.join(ROOT, "rig", "seq", t)
        rows = measure_dir(d)
        hits[t] = rows
        summarize(t, rows, curve=args.curve)
        if args.png and rows:
            peak = max(rows, key=lambda r: r[1])[0]
            out = args.png if len(tags) == 1 else \
                os.path.splitext(args.png)[0] + f"_{t}.png"
            annotate(d, peak, out)
            print(f"  标注图（{peak}）→ {out}")

    # ★ 对照组闸门：hop 里两只翅膀会举到最高，如果它也被判成"有手"，
    #   说明判据在量别的东西（第一版就是这样，把脚腰斩成了"上身黄"），
    #   这时 wave 那行的数字一个都不能信。
    if "hop" in hits and hits["hop"]:
        h = np.array([r[1] for r in hits["hop"]])
        ok = int(np.median(h)) < 120 and (h > 400).sum() == 0
        print(f"\n对照组 hop: 嫌疑黄中位 {int(np.median(h))} px，"
              f">400 px 的帧 {(h > 400).sum()} 张 → {'干净，判据可用' if ok else '!! 不干净，本次测量作废'}")
        if not ok:
            return 2
    # 退出码：0 = 全部干净，1 = 至少一条序列中位就有嫌疑黄，2 = 对照组失效（测量作废）
    return 1 if any(int(np.median([r[1] for r in rows])) >= 120
                    for rows in hits.values() if rows) else 0


if __name__ == "__main__":
    sys.exit(main())
