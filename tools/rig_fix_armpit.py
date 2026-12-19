# -*- coding: utf-8 -*-
"""填掉 body.png 腋窝里那块"静止鳍残留"的灰 —— 治"臂一转就露出一块不像身体的东西"。

## 根因（实测，别再去重查）

`tools/rig_detach_arm.py` 把 body 层里"躯干线之外"的鳍切掉了，但**躯干线以内**那半片
留在原地。静息时它被臂层盖住，臂一转就露出来：一块去饱和的浅灰硬边楔子，正对着
黑绒毛 + 白肚皮的交界。`身体组件/躯干.png` 原图里那个位置是**纯黑绒毛**，所以灰是切层
带进来的，不是原画的腋窝阴影。

量出来的事实（H=340，`tools/_scratch/fin_remnant.py`）：
  · 残留 265 px，画布 bbox x140..165 y304..317，均值 rgb(197,198,197)
  · 剪影在所有角度都闭合（`armpit_hole.py` 新增洞 = 0），所以**不是洞**，是错色
  · 11/14 个菜单动作臂角 >= 15°（`arm_scope.py`），伸懒腰 92°、举手 78°、跳舞 65°

## 做法

在画布空间圈出"臂原本盖住 + 藏臂后呈浅灰"的像素，映射回 body.png 源坐标，
外扩 2px 保证连边一起盖住，然后用**最近暗像素**填充（暗 = 亮度 < 95 且不透明，
即周围的黑绒毛），再对填充边界做 1px 羽化去掉硬缝。alpha 全程不动 ⇒ 剪影不可能变。

静息**不是**逐像素不变（我原先以为会被臂 100% 盖住，实测不成立）：H=340 下有
183 px 在静息时就露着，均值从 rgb(152,152,151) 变成 rgb(62,62,65) —— 鳍根内侧那条
浅灰带本来就看得到，填暗之后直接并进身体，是变好不是回归。改前改后都验过，
对照图 `rig/_check/_rest_diff.png`。alpha 全程不动 ⇒ 剪影一定不变（`armpit_hole.py`
在 0/15/20/30/45/60/90° 新增洞均为 0）。

用法：
  python tools/rig_fix_armpit.py --dry     # 只出对照图，不写文件
  python tools/rig_fix_armpit.py           # 写回（原图备份到 rig/_orphan/）
"""
import os
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
from core.rig import Rig                                          # noqa: E402

ROOT = _ROOT
LAYER = "body"
ARM = "arm_l"
H_PROBE = 340          # 用桌面常见尺寸圈区域：太小会漏，太大会把肚子边缘卷进来
DARK_LUM = 95.0        # 低于此亮度算"黑绒毛"，可用来填
GREY_LUM = (120.0, 245.0)
GREY_SAT = 34.0
GROW = 2               # 源坐标下外扩像素，连残留的硬边一起吃掉


def remnant_mask(rig):
    """画布空间：臂原本盖住、且藏起臂后呈浅灰的像素。"""
    rest = np.asarray(rig.render({}).convert("RGB")).astype(np.int16)
    hide = np.asarray(rig.render({ARM: {"alpha": 0.0}}).convert("RGB")).astype(np.int16)
    covered = np.abs(rest - hide).max(2) > 28
    sat = hide.max(2) - hide.min(2)
    lum = hide.mean(2)
    grey = (sat <= GREY_SAT) & (lum > GREY_LUM[0]) & (lum < GREY_LUM[1])
    m = covered & grey
    lab, n = ndimage.label(m)
    if not n:
        return m, 0
    sizes = ndimage.sum(m, lab, range(1, n + 1))
    keep = [i + 1 for i in np.argsort(sizes)[::-1] if sizes[i] >= 25][:4]
    return np.isin(lab, keep), int(m[np.isin(lab, keep)].sum()) if keep else 0


def canvas_to_layer(rig, mask):
    """画布掩码 -> body.png 源坐标掩码。

    画布 = 缩放后的 (self.w, self.h) 图层再平移 (pad_l, pad_t)，
    图层 = 源图 LANCZOS 缩放到 (self.w, self.h)。反向 = 去 padding + 整块 resize 回源尺寸。
    ★ 不能逐点 round 映射：稀疏点阵各自膨胀会长成互不相连的斑块，
      实测把 525px 的画布区域放大成 5177px 的源掩码。
    """
    src = Image.open(os.path.join(ROOT, "rig", LAYER + ".png")).convert("RGBA")
    sw, sh = src.size
    core = mask[rig.pad_t:rig.pad_t + rig.h, rig.pad_l:rig.pad_l + rig.w]
    up = np.asarray(Image.fromarray(core.astype(np.uint8) * 255)
                    .resize((sw, sh), Image.BILINEAR)) > 40
    if GROW:
        up = ndimage.binary_dilation(up, iterations=GROW)
    return up, src


def fill(a, mask):
    """用最近暗像素填 mask，再对边界 1px 羽化。a: (H,W,4) uint8，就地改 RGB。"""
    rgb = a[..., :3].astype(np.float32)
    lum = rgb.mean(2)
    opaque = a[..., 3] > 250
    dark = opaque & (lum < DARK_LUM)
    if not dark.any():
        raise SystemExit("!! 找不到暗像素参照，拒绝填充（阈值 DARK_LUM 需要复核）")
    _, (iy, ix) = ndimage.distance_transform_edt(~dark, return_indices=True)
    new = rgb.copy()
    new[mask] = rgb[iy[mask], ix[mask]]
    # 只在填充区内部改，边界 1px 用周围平均过渡，避免留下一圈硬边
    edge = mask & ~ndimage.binary_erosion(mask)
    sm = Image.fromarray(new.astype(np.uint8)).filter(ImageFilter.BoxBlur(1))
    s = np.asarray(sm).astype(np.float32)
    new[edge] = 0.55 * s[edge] + 0.45 * new[edge]
    out = a.copy()
    out[..., :3] = np.round(new).astype(np.uint8)
    return out


def main():
    dry = "--dry" in sys.argv
    rig = Rig(ROOT + r"\rig", work_h=H_PROBE)
    m, n = remnant_mask(rig)
    print("画布残留掩码 %d px" % n)
    if n == 0:
        print("没有可填的区域，退出")
        return 0
    mask, src = canvas_to_layer(rig, m)
    a = np.asarray(src)
    print("body.png %s  源坐标掩码 %d px" % (src.size, mask.sum()))
    ys, xs = np.nonzero(mask)
    print("  bbox x %d..%d  y %d..%d" % (xs.min(), xs.max(), ys.min(), ys.max()))
    print("  填前均值 rgb%s" % (tuple(int(v) for v in a[..., :3][mask].mean(0)),))

    fixed = fill(a, mask)
    print("  填后均值 rgb%s" % (tuple(int(v) for v in fixed[..., :3][mask].mean(0)),))
    assert (fixed[..., 3] == a[..., 3]).all(), "alpha 被动过，剪影会变"

    # 对照图：源图局部 / 修后局部 / 臂转 60° 前后
    x0, x1, y0, y1 = xs.min() - 40, xs.max() + 40, ys.min() - 40, ys.max() + 40
    z = 3
    before = Image.fromarray(a[..., :3]).crop((x0, y0, x1, y1))
    after = Image.fromarray(fixed[..., :3]).crop((x0, y0, x1, y1))
    before = before.resize((before.width * z, before.height * z), Image.NEAREST)
    after = after.resize((after.width * z, after.height * z), Image.NEAREST)
    strip = Image.new("RGB", (before.width * 2 + 30, before.height + 34), (245, 245, 245))
    d = ImageDraw.Draw(strip)
    strip.paste(before, (10, 28)); strip.paste(after, (20 + before.width, 28))
    d.text((12, 8), "修前 body.png 腋窝", fill=(0, 0, 0))
    d.text((22 + before.width, 8), "修后（红框区=填充范围）", fill=(0, 0, 0))
    strip.save(ROOT + r"\rig\_check\_armpit_fix.png")

    if dry:
        print("\n--dry：未写文件。对照图 -> rig/_check/_armpit_fix.png")
        return 0

    ts = time.strftime("%Y%m%d_%H%M%S")
    bak = ROOT + r"\rig\_orphan\body_pre_finfix_%s.png" % ts
    os.makedirs(os.path.dirname(bak), exist_ok=True)
    Image.fromarray(a).save(bak)
    Image.fromarray(fixed).save(ROOT + r"\rig\body.png")
    print("\n已写回 rig/body.png（原图备份 %s）" % os.path.basename(bak))
    print("对照图 -> rig/_check/_armpit_fix.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
