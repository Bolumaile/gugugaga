# -*- coding: utf-8 -*-
"""从现有的坏帧里造一张**正确姿势参考图**：把凭空多出的黄手改成鳍状翼黑绒毛，
再把脚趾的凹凸糊成一个圆润鳍尖，最后按 sq_wave 的取景放到纯绿底上。

为什么要它：`first_last_frame` 只能挂首/尾两张图，塞不进身份参考；改走 `m2v`
（0–30 张图）才能把三视图和姿势参考一起喂进去。而"举起手臂长什么样"这件事
**三视图回答不了**（三格里手臂全是垂着的），骨骼也回答不了 —— 实测 `arm_l`
转到 135° 只是胸口高度的一根水平黑短桩，完全不读作"挥手"（见
`rig/_check/_arm_angles.png`）。所以只能从现有帧里取一个真实的抬起姿势，
再把它身上错的部分改掉。

★ 这张图只是**参考**，不是成品资产。它不覆盖 `rig/seq/wave`，只喂给生成器。

自检：产出后立刻用 `hand_color_probe.suspect()` 复查 —— 参考图自己必须
量出 0 个嫌疑黄像素，否则说明改色没改干净，拿一张还带黄手的图去当参考，
等于把错误又教给模型一遍。

用法：
    python tools/make_pose_ref.py                      # 默认取 f_64
    python tools/make_pose_ref.py --frame f_30.png     # 换一帧
    python tools/make_pose_ref.py --close 9            # 鳍尖圆化强度
"""
import os
import sys
import argparse

import numpy as np
from PIL import Image
from scipy import ndimage

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.hand_color_probe import amber, suspect, extent, load   # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEQ = os.path.join(ROOT, "rig", "seq", "wave")
OUT = os.path.join(ROOT, "assets", "gen", "ref_wave_up.png")

# sq_wave.png 的取景，参考图要跟它对齐，否则模型会当成两个不同的角色
CANVAS = 1024
CHAR_H = 676          # 角色身高占 66%
BASELINE_Y = 880      # 脚底所在行
GREEN = (0, 255, 0)


def fur_color(rgb, alpha, hand):
    """取手**周围**的鳍状翼颜色，而不是全局黑 —— 阴影里的绒毛和受光的不是一个值。"""
    ring = ndimage.binary_dilation(hand, np.ones((15, 15))) & ~hand & (alpha > 200)
    lum = rgb.astype(np.int32).sum(2)
    dark = ring & (lum < 330)                      # 黑绒毛，排除白肚皮/围巾
    px = rgb[dark]
    if len(px) < 50:                              # 周围没采到足够的黑，退回保守值
        return np.array([42.0, 36.0, 40.0]), 0
    return px.mean(0), len(px)


def recolour(rgb, hand, target):
    """保明暗、换色相：手的自身光影留着（否则变成一块死黑），
    只把"它是黄的"这件事抹掉。

    做法：把每个像素的**平均亮度**整体线性缩放到目标绒毛的平均亮度，
    再乘上目标色的色度方向。之前写成 `sum*k/3 * target/sum(target) * 3`，
    系数互相抵消错了 3 倍，改出来的鳍尖是灰的而不是黑的。
    """
    out = rgb.astype(np.float64)
    lum = out.sum(2) / 3.0
    hand_lum = lum[hand]
    tgt = np.asarray(target, dtype=np.float64)
    k = float(tgt.mean()) / max(float(hand_lum.mean()), 1e-3)
    direction = tgt / max(tgt.mean(), 1e-3)
    new = (lum * k)[..., None] * direction[None, None, :]
    # 边界羽化：硬切会在鳍尖和翅膀之间留一条可见的接缝
    m = ndimage.gaussian_filter(hand.astype(np.float64), 1.6)[..., None]
    return np.clip(out * (1 - m) + new * m, 0, 255).astype(np.uint8)


def round_tip(body, hand, close):
    """把脚趾缝糊平：对整块剪影做闭运算，但**只采纳落在手附近的新增像素**，
    免得把围巾、脚指头之类无关的缝隙一起糊掉。返回要补画的掩码。"""
    disk = ndimage.generate_binary_structure(2, 2)
    closed = ndimage.binary_closing(body, structure=disk,
                                    iterations=max(1, close // 2))
    near = ndimage.binary_dilation(hand, np.ones((close * 4, close * 4)))
    return closed & ~body & near


def place(frag_rgb, frag_a, box):
    """按 sq_wave 的取景把角色放到 1024 绿底上：身高 676px、脚底 y=880、水平居中。"""
    x0, y0, x1, y1 = box
    sc = CHAR_H / float(y1 - y0)
    im = Image.fromarray(np.dstack([frag_rgb, frag_a]))
    im = im.resize((max(1, int(round(im.width * sc))),
                    max(1, int(round(im.height * sc)))), Image.LANCZOS)
    cv = Image.new("RGBA", (CANVAS, CANVAS), GREEN + (255,))
    # 裁片里"内容左边缘"落在 x0，缩放后仍要居中 ⇒ 先按裁片自身居中再整体平移
    left = (CANVAS - im.width) // 2
    # 缩放后内容底边落在 (y1*sc) 这一行，把它挪到 BASELINE_Y
    top = int(round(BASELINE_Y - y1 * sc))
    cv.alpha_composite(im, (left, top))
    return cv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frame", default="f_64.png")
    ap.add_argument("--close", type=int, default=7, help="鳍尖圆化半径(px)")
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    src = os.path.join(SEQ, args.frame)
    a = load(src)
    al = a[..., 3]
    rgb = a[..., :3]
    am = amber(rgb) & (al > 32)
    hand, foot_px, _ = suspect(al, am)
    n, box = extent(hand)
    if n == 0:
        print(f"!! {args.frame} 里没有嫌疑黄 —— 这一帧本来就是对的，不需要当参考")
        return 1
    tgt, sampled = fur_color(rgb, al, hand)
    print(f"{args.frame}: 手 {n}px bbox={box}  周围采到 {sampled} 个绒毛像素  "
          f"目标色 {tuple(tgt.round(0).astype(int))}")

    new_rgb = recolour(rgb, hand, tgt)
    grown = round_tip(al > 200, hand, args.close)
    new_rgb = np.where(grown[..., None],
                       tgt[None, None, :].round().astype(np.uint8), new_rgb)
    new_al = np.clip(al.astype(np.int16) + grown.astype(np.int16) * 255,
                     0, 255).astype(np.uint8)

    ys, xs = np.nonzero(new_al > 32)
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    out = place(new_rgb[y0:y1, x0:x1], new_al[y0:y1, x0:x1],
                (0, 0, x1 - x0, y1 - y0))
    out.save(args.out)

    # ★ 自检：参考图自己必须干净。
    #   注意产出是**不透明的纯绿画布**，直接拿 alpha 找背景会一片空白 ——
    #   `bg = alpha < 32` 永远为空，任何连通块都过不了"必须贴背景"这一关，
    #   于是嫌疑黄恒为 0，闸门变成假通过（本项目栽过第三次的那个坑）。
    #   必须先把纯绿 #00FF00 抠成透明，再喂给同一个判据。
    b = np.asarray(out.convert("RGB")).astype(np.int16)
    bal = np.where((np.abs(b - np.array(GREEN)).sum(2) < 30), 0, 255).astype(np.uint8)
    bam = amber(b.astype(np.uint8)) & (bal > 32)
    sus2, foot2, _ = suspect(bal, bam)
    n2, box2 = extent(sus2)
    print(f"产出 {os.path.relpath(args.out, ROOT)} {out.size}  "
          f"抠像后不透明 {int((bal > 32).sum())}px  脚 {foot2}px  "
          f"残留嫌疑黄 {n2}px {box2 if box2 else ''}")
    if foot2 == 0:
        print("!! 连脚都没识别到 ⇒ 抠像或判据没吃到真内容，这个 0 不作数")
        return 2
    if n2 > 0:
        print("!! 参考图自己还带黄手，不能拿去当参考 —— 先调 --close / 换帧")
        return 1
    print("判定: 通过，可用作 m2v 姿势参考")
    return 0


if __name__ == "__main__":
    sys.exit(main())
