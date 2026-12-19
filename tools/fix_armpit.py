# -*- coding: utf-8 -*-
"""把 body 层上"手臂脚印"里的灰补丁补成身体自己的颜色。

为什么需要：单图切层时手臂是从 body 上抠走的，被挖走的那块由 inpaint 用
**全局均值**填成了中灰（实测 RGB 中位 120,121,121）。手臂一抬走（刚性转
也好、根部锚定弯曲也好），露出的就是这块灰 —— 看起来像"身体破了个洞"。

做法：以脚印**外圈的已知像素**为源，做各向同性扩散填充（热方程式，
新像素取已知邻居的均值），只在 body 范围内扩散。这样填出来的颜色天然
和边界连续（不需要额外羽化），围巾处填围巾色、身体处填身体色。

安全：只写 `rig/body.png`，先把原图备份到 `rig/_orphan/body_pre_armpit.png`
（该目录不进打包）。

用法：
  python tools/fix_armpit.py [--dry]     # --dry 只出预览图不写盘
"""
import argparse
import os
import shutil
import sys

import numpy as np
from PIL import Image, ImageDraw

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

ROOT = _ROOT
RIG = os.path.join(ROOT, "rig")
ORPHAN = os.path.join(RIG, "_orphan")
CHECK = os.path.join(RIG, "_check")
ARMS = ("arm_l", "arm_r")
ALPHA_ON = 200          # body 的"实心"阈值
FOOT_ON = 16            # 手臂脚印的阈值（用来圈出"要填哪一块"）
WRITE_LO = 200          # 写入羽化下沿：手臂覆盖度低于它就不写
ITERS = 400


def load(n):
    return np.asarray(Image.open(os.path.join(RIG, n + ".png"))
                      .convert("RGBA")).astype(np.float32)


def diffuse_fill(rgb, known, todo, iters=ITERS):
    """各向同性扩散填充：每轮把"未知但挨着已知"的像素填成已知邻居均值。

    在**脚印外接框（外扩 margin）**里做，不铺全画布 —— 648k 像素铺 400 轮
    要几十秒，而脚印撑死 180x330。
    """
    ys, xs = np.nonzero(todo)
    if len(ys) == 0:
        return rgb, np.zeros_like(todo)
    m = 24
    y0, y1 = max(0, ys.min() - m), min(rgb.shape[0], ys.max() + m + 1)
    x0, x1 = max(0, xs.min() - m), min(rgb.shape[1], xs.max() + m + 1)
    sub_v = rgb[y0:y1, x0:x1].copy()
    sub_k = known[y0:y1, x0:x1].copy()
    sub_t = todo[y0:y1, x0:x1]
    sub_f = np.zeros_like(sub_k)
    H, W = sub_k.shape
    for _ in range(iters):
        if not (sub_t & ~sub_k).any():
            break
        pv = np.pad(sub_v * sub_k[..., None], ((1, 1), (1, 1), (0, 0)))
        pk = np.pad(sub_k.astype(np.float32), 1)
        acc = np.zeros_like(sub_v)
        cnt = np.zeros((H, W), np.float32)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            acc += pv[1 + dy:1 + dy + H, 1 + dx:1 + dx + W] * \
                pk[1 + dy:1 + dy + H, 1 + dx:1 + dx + W][..., None]
            cnt += pk[1 + dy:1 + dy + H, 1 + dx:1 + dx + W]
        new = (cnt > 0) & sub_t & ~sub_k
        if not new.any():
            break
        sub_v[new] = acc[new] / cnt[new][:, None]
        sub_k |= new
        sub_f |= new
    out = rgb.copy()
    out[y0:y1, x0:x1] = sub_v
    fill = np.zeros_like(todo)
    fill[y0:y1, x0:x1] = sub_f
    return out, fill


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--darken", type=float, default=0.90,
                    help="填出来的区域整体压暗系数（显出'腋下'的凹陷感）")
    args = ap.parse_args()
    os.makedirs(ORPHAN, exist_ok=True)
    os.makedirs(CHECK, exist_ok=True)

    body = load("body")
    rgb = body[..., :3].copy()
    ba = body[..., 3]
    solid = ba > ALPHA_ON

    # 手臂覆盖度（0..1）。两侧臂不会重叠，取 max 即可。
    cover = np.zeros(ba.shape, np.float32)
    for a in ARMS:
        cover = np.maximum(cover, load(a)[..., 3] / 255.0)
    foot = (cover > FOOT_ON / 255.0) & solid
    print("手臂脚印像素: %d (占 body 实心区 %.1f%%)"
          % (foot.sum(), 100.0 * foot.sum() / max(1, solid.sum())))
    print("脚印内 RGB 中位: %s" % np.median(rgb[foot], 0).round(1))

    val, fill = diffuse_fill(rgb, solid & ~foot, foot)
    print("扩散填充像素: %d" % fill.sum())
    print("填充后脚印内 RGB 中位: %s" % np.median(val[foot], 0).round(1))

    # 压暗一点点，读起来像"藏在手臂下面的那一面"
    val[fill] *= args.darken

    # ★ 按手臂覆盖度**羽化写入**：覆盖满的地方（臂完全不透明）才整块换掉，
    #   手臂半透明的软边**不碰**。否则等于给手臂描了一道暗边 ——
    #   实测不羽化时静息画面会差出 200 多个像素、最大 255 级。
    cw = np.clip((cover * 255.0 - WRITE_LO) / (255.0 - WRITE_LO), 0.0, 1.0)
    val = rgb + (val - rgb) * cw[..., None]
    print("写入羽化: 全量写入 %d 像素, 部分写入 %d 像素"
          % ((cw >= 0.999).sum(), ((cw > 0.001) & (cw < 0.999)).sum()))

    out = body.copy()
    out[..., :3] = val

    # ---- 预览：脚印区域裁一块出来对比 ----
    ys, xs = np.nonzero(foot)
    y0, y1 = max(0, ys.min() - 30), min(ba.shape[0], ys.max() + 30)
    x0, x1 = max(0, xs.min() - 30), min(ba.shape[1], xs.max() + 30)
    a = Image.new("RGB", (x1 - x0, y1 - y0), (255, 255, 255))
    a.paste(Image.fromarray(rgb[y0:y1, x0:x1].astype(np.uint8)), (0, 0))
    b = Image.new("RGB", (x1 - x0, y1 - y0), (255, 255, 255))
    b.paste(Image.fromarray(val[y0:y1, x0:x1].astype(np.uint8)), (0, 0))
    w, h = a.size
    sh = Image.new("RGB", (w * 2 + 18, h + 26), (245, 245, 245))
    sh.paste(a, (6, 20))
    sh.paste(b, (w + 12, 20))
    d = ImageDraw.Draw(sh)
    d.text((8, 4), "before (inpaint 留下的灰)", fill=(0, 0, 0))
    d.text((w + 14, 4), "after (边界色扩散填充)", fill=(0, 0, 0))
    pv = os.path.join(CHECK, "_armpit_fix.png")
    sh.save(pv)
    print("预览 -> %s" % pv)

    if args.dry:
        print("--dry：不写盘")
        return 0

    bak = os.path.join(ORPHAN, "body_pre_armpit.png")
    if not os.path.exists(bak):
        shutil.copy2(os.path.join(RIG, "body.png"), bak)
        print("已备份 -> %s" % bak)
    else:
        print("备份已存在，保留原备份 -> %s" % bak)
    Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGBA").save(
        os.path.join(RIG, "body.png"))
    print("已写回 rig/body.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
