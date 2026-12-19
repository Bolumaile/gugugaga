# -*- coding: utf-8 -*-
"""删掉 arm_l/arm_r 图层根部那块**奶白色刀刃** —— 治"手臂抬起来像脱离肩膀 / 黑鳍上有一道白边"。

## 根因（实测，别再去重查）

`tools/_scratch/arm_rim_look.py` 在原生分辨率上量的：
  · arm_l 浅且低饱和 1131 px，最大连通块 983 px，落在源图 x[140,174] y[552,611]
  · arm_r 浅且低饱和 1231 px，最大连通块 1032 px，落在源图 x[482,514] y[583,689]
两块的形状（见 `rig/_check/_arm_rim.png` 左/中/右三联）都是从鳍根**伸出去的一条白刃**，
颜色是肚皮的奶白，不是黑绒毛的高光 —— 高光不会低饱和到 <60 还亮到 >120 并且连成 1000 px 的块。
它是 `rig_detach_arm.py` 切层时把"臂内侧到肚皮/围巾之间"的那片一起划进了臂层。

静息时这块被围巾/身体盖着（或本来就在体内），所以**看不出来**；臂一绕支点转到 -60°
就甩到体外，读作"一根白桨 + 手臂和肩膀断开"（`rig/_check/_arm_who.png` 第 1 列）。

## 做法

只删**大块**浅像素（连通块 >= 20 px），再向"仍偏亮（lum>100）"的方向外扩 1 px 收尾边，
避免留下一圈半亮的毛边。零散的小亮块（抗锯齿、绒毛高光）一律不动。

## 验收闸门

1. 静息合成图逐像素比对，报改动像素数与改前/改后均值 —— 允许不为 0，但必须看清改了什么；
2. **不得新增封闭透明洞**（删的必须是贴着剪影边缘的，删完身体轮廓仍闭合）；
3. -60°/-110° 出改前改后对照图。

用法：
  python tools/rig_fix_arm_bleed.py --dry    # 只出对照图，不写文件
  python tools/rig_fix_arm_bleed.py          # 写回（原图备份到 rig/_orphan/）
"""
import argparse
import os
import shutil
import sys
import time

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.rig import Rig  # noqa: E402
from core import anim_skel as S  # noqa: E402

LAYERS = ("arm_l", "arm_r")
MIN_BLOB = 20
H = 360


def bleed_mask(a):
    """a: (H,W,4) int16 图层数组 -> 要删的 bool 掩码"""
    al = a[..., 3]
    rgb = a[..., :3]
    lum = rgb.mean(axis=2)
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    pale = (al > 200) & (lum > 120) & (sat < 60)
    lab, n = ndimage.label(pale)
    if n:
        sizes = np.bincount(lab.ravel())
        big = np.zeros(n + 1, bool)
        big[1:] = sizes[1:] >= MIN_BLOB
        pale &= big[lab]
        # 向偏亮方向收 1px，把半亮毛边一起带走（只吃非暗像素）
        edge = ndimage.binary_dilation(pale) & ~pale & (al > 200) & (lum > 100)
        pale |= edge
    return pale


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    masks = {}
    for ln in LAYERS:
        p = os.path.join("rig", ln + ".png")
        im = Image.open(p).convert("RGBA")
        a = np.asarray(im).astype(np.int16)
        m = bleed_mask(a)
        masks[ln] = (p, im, a, m)
        ys, xs = np.nonzero(m)
        print("%s：删 %d px（占不透明 %.1f%%），bbox x[%d,%d] y[%d,%d]"
              % (ln, m.sum(), 100.0 * m.sum() / max(1, int((a[..., 3] > 200).sum())),
                 xs.min(), xs.max(), ys.min(), ys.max()))

    # ---- 闸门 1/2：静息合成对比 + 封闭洞
    def comp(apply_fix):
        r = Rig(os.path.join("rig"), work_h=H)
        if apply_fix:
            for ln in LAYERS:
                _, _, a, m = masks[ln]
                b = a.copy()
                b[m, 3] = 0
                r.crops[ln] = (Image.fromarray(np.asarray(b, np.uint8)), r.crops[ln][1])
                r._pre.pop("arm_" + ln[-1], None)
                for k in list(r._cache):
                    if k.startswith(ln):
                        r._cache.pop(k)
        img = r.render({})
        arr = np.asarray(img).astype(np.int16)
        return arr[..., :3], arr[..., 3] > 8

    (before, op_b), (after, op_a) = comp(False), comp(True)
    diff = np.abs(before - after).max(axis=2) > 8
    n = int(diff.sum())
    print("\n[闸门1] 静息合成改动 %d px" % n)
    if n:
        ys, xs = np.nonzero(diff)
        print("         区域 x[%d,%d] y[%d,%d]" % (xs.min(), xs.max(), ys.min(), ys.max()))
        print("         改前中位 rgb(%d,%d,%d) -> 改后 rgb(%d,%d,%d)"
              % tuple([int(v) for v in np.median(before[diff], axis=0)] +
                      [int(v) for v in np.median(after[diff], axis=0)]))
    # 封闭洞 = 不透明掩码里被填上的孔（删掉的必须是贴边的，不能把身体删穿）
    hb = int((ndimage.binary_fill_holes(op_b) & ~op_b).sum())
    ha = int((ndimage.binary_fill_holes(op_a) & ~op_a).sum())
    lost = int((op_b & ~op_a).sum())
    print("[闸门2] 静息剪影：不透明 %d -> %d px；封闭洞 改前 %d -> 改后 %d px（不得变多）"
          % (int(op_b.sum()), int(op_a.sum()), hb, ha))
    print("         静息时真正失去的不透明像素 %d px（>0 说明白刃在静息就露着）" % lost)
    assert ha <= hb, "改后新增了封闭透明洞 —— 会露出桌面背景"

    # ---- 闸门 3：大角度对照图
    Z = 3
    CBOX = (95, 75, 235, 285)

    def shot(rot, fix):
        r = Rig(os.path.join("rig"), work_h=H)
        if fix:
            for ln in LAYERS:
                _, _, a, m = masks[ln]
                b = a.copy()
                b[m, 3] = 0
                r.crops[ln] = (Image.fromarray(np.asarray(b, np.uint8)), r.crops[ln][1])
                r._pre.pop("arm_" + ln[-1], None)
                for k in list(r._cache):
                    if k.startswith(ln):
                        r._cache.pop(k)
        img = r.render(S.to_nested({"arm_r.rot": float(rot)})).convert("RGB")
        w, h = img.size
        big = img.resize((w * Z, h * Z), Image.NEAREST)
        pad = (r.pad_l * Z, r.pad_t * Z)
        return big.crop((CBOX[0] * Z + pad[0], CBOX[1] * Z + pad[1],
                         CBOX[2] * Z + pad[0], CBOX[3] * Z + pad[1]))

    tiles = [(rot, shot(rot, False), shot(rot, True)) for rot in (0, -60, -110, -140)]
    cw, ch = tiles[0][1].size
    sheet = Image.new("RGB", (cw * 2 + 40, ch * len(tiles) + 30), (18, 18, 22))
    d = ImageDraw.Draw(sheet)
    for i, (rot, a_, b_) in enumerate(tiles):
        d.text((4, i * (ch + 4) + 4), "rot=%d" % rot, fill=(255, 255, 0))
        sheet.paste(a_, (34, i * (ch + 4)))
        sheet.paste(b_, (34 + cw + 6, i * (ch + 4)))
    d.text((34, ch * len(tiles) + 12), "左=现状   右=删掉根部白刃", fill=(200, 200, 200))
    path = os.path.join("rig", "_check", "_arm_bleed_ab.png")
    sheet.save(path)
    print("[闸门3] 对照图 ->", path)

    if args.dry:
        print("\n--dry：未写文件")
        return
    os.makedirs(os.path.join("rig", "_orphan"), exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    for ln in LAYERS:
        p, im, a, m = masks[ln]
        bak = os.path.join("rig", "_orphan", "%s.png.bak_bleed_%s" % (ln, stamp))
        shutil.copy2(p, bak)
        b = a.copy()
        b[m, 3] = 0
        Image.fromarray(np.asarray(b, np.uint8)).save(p)
        print("已写回 rig/%s.png（原图备份 %s）" % (ln, os.path.basename(bak)))


if __name__ == "__main__":
    main()
