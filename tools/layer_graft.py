# -*- coding: utf-8 -*-
"""把"layer_cut 之后的后处理"结果，按精确平移**嫁接**到新切层上。

背景（2026-09-24 重跑素材链）：
  `prepare_assets` 的"格边界内缩"把正面立绘左边切掉 43px，修好后内容框由
  588x1102 变成 622x1108。重跑 `layer_cut` 得到的是**纯切层结果**，而旧 rig 里
  还叠了两步后处理：
    · `arm_ai_apply.py`（aifix）——把臂层内侧那条笔直竖切线改成圆润肩弧；
      它要重新调 ImageGen（花额度、且新生成的形状必然不同）。
    · `fix_armpit.py` ——把 body 上手臂脚印里的中灰补丁刷成身体自己的颜色。
  这两个都不必重跑：**新旧画布只差一个整体平移**，把旧层的后处理结果平移过来即可。

关键前提（已实测，见 `tools/_scratch/layer_shift_check.py`）：
    同一个源像素在新画布上 = 旧画布坐标 + (43, 4)
  实测 arm_l 新切层 vs 旧 `pre_aifix`（纯 layer_cut 输出）在该平移下
  **平均 alpha 差 0.007** ⇒ 重切是等价的，平移是精确的。

嫁接规则（按"后处理改的是什么"分两类）：
  · 改**形状**（臂的 aifix）：整体取旧层 RGBA（含 AI 形状 + AI 采样色），
    只把"新回收的列"（新画布 x < 43）用新切层覆盖 —— 那几列旧画布里根本没有。
  · 只改**颜色**（body 的腋下补色）：几何一律用新切层（避免边界被旧层的
    alpha 抖动啃出缺口），只在旧层"实心区"（alpha>200）内换 RGB。
    平移 4px 对一块扩散填充的补丁来说完全看不出来。

用法：
    python tools/layer_graft.py --dry     # 只出对比图与统计
    python tools/layer_graft.py           # 写回（自动备份到 rig/_orphan/）
"""
import argparse
import os
import shutil
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "rig")
ORPHAN = os.path.join(RIG, "_orphan")
BACKUP = os.path.join(ROOT, "rig_backup_20260924_2325")
CHECK = os.path.join(RIG, "_check")

# 新旧画布之间的精确平移：新坐标 = 旧坐标 + (DX, DY)
DX, DY = 43, 4

# 改形状的层：源 = 旧层在该后处理"之后"的状态
#   arm_*_pre_extend_* = 臂根延伸**之前** = aifix **之后**（顺序 layer_cut -> aifix -> extend）
SHAPE_GRAFT = {
    "arm_l": os.path.join(ORPHAN, "arm_l_pre_extend_20260923_225728.png"),
    "arm_r": os.path.join(ORPHAN, "arm_r_pre_extend_20260923_225728.png"),
}
# 只改颜色的层：源 = 备份里当前有效的层（body 已做过 fix_armpit）
COLOR_GRAFT = {
    "body": os.path.join(BACKUP, "body.png"),
}


def load_rgba(p):
    return np.asarray(Image.open(p).convert("RGBA")).astype(np.float32)


def place(old, new_shape):
    """把旧画布图层按 (DX,DY) 放进新画布（返回 (H,W,4) float32）。"""
    H, W = new_shape
    out = np.zeros((H, W, 4), np.float32)
    h = min(old.shape[0], H - DY)
    w = min(old.shape[1], W - DX)
    out[DY:DY + h, DX:DX + w] = old[:h, :w]
    return out


def graft_shape(fresh, old_placed):
    """形状类：x>=DX 全取旧层（含后处理形状）；x<DX 是新回收区，取新切层。"""
    out = old_placed.copy()
    out[:, :DX] = fresh[:, :DX]
    gain = int((np.asarray(out[..., 3]) > 24).sum())
    return out, gain


def graft_color(fresh, old_placed, solid=200.0):
    """颜色类：alpha 全用新切层；只在旧层实心区内替换 RGB。"""
    out = fresh.copy()
    m = old_placed[..., 3] > solid
    out[..., :3][m] = old_placed[..., :3][m]
    return out, int(m.sum())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()
    os.makedirs(CHECK, exist_ok=True)
    os.makedirs(ORPHAN, exist_ok=True)

    # 新画布尺寸以 rig/arm_l.png 为准（layer_cut 刚写出的就是新尺寸）
    ref = Image.open(os.path.join(RIG, "arm_l.png"))
    NEW_SHAPE = (ref.height, ref.width)
    print("新画布 %dx%d   平移量 (%+d,%+d)" % (NEW_SHAPE[1], NEW_SHAPE[0], DX, DY))

    cells = []
    for kind, table, fn in (("形状", SHAPE_GRAFT, graft_shape),
                            ("颜色", COLOR_GRAFT, graft_color)):
        for name, src in table.items():
            tgt = os.path.join(RIG, name + ".png")
            if not os.path.exists(src):
                print("!! 缺源文件 %s" % src)
                continue
            fresh = load_rgba(tgt)
            old = load_rgba(src)
            if (fresh.shape[0], fresh.shape[1]) != NEW_SHAPE:
                print("!! %s 新切层尺寸 %s != %s" % (name, fresh.shape[:2], NEW_SHAPE))
                continue
            placed = place(old, NEW_SHAPE)
            out, n = fn(fresh, placed)

            fa = np.asarray(fresh[..., 3]) > 24
            oa = np.asarray(out[..., 3]) > 24
            print("  %-6s [%s] 新切 %6d px -> 嫁接后 %6d px  (%+d)   被替换的实心 %d px"
                  % (name, kind, fa.sum(), oa.sum(), oa.sum() - fa.sum(), n))

            if not args.dry:
                ts = time.strftime("%Y%m%d_%H%M%S")
                shutil.copy2(tgt, os.path.join(ORPHAN, "%s_pre_graft_%s.png" % (name, ts)))
                Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGBA").save(tgt)
                print("        已写回 %s（原文件备份到 _orphan/%s_pre_graft_%s.png）"
                      % (tgt, name, ts))

            # 对比图：红=新切层 绿=嫁接后 黄=一致
            H, W = NEW_SHAPE
            rgb = np.zeros((H, W, 3), np.uint8)
            rgb[..., 0] = np.clip(fresh[..., 3], 0, 255)
            rgb[..., 1] = np.clip(out[..., 3], 0, 255)
            im = Image.fromarray(rgb).resize((W // 2, H // 2), Image.LANCZOS)
            ImageDraw.Draw(im).text((6, 4), "%s 红=新切 绿=嫁接后 黄=一致" % name,
                                    fill=(255, 255, 255))
            cells.append(im)

    if cells:
        cw, ch = max(c.width for c in cells), max(c.height for c in cells)
        sheet = Image.new("RGB", (cw * len(cells) + 8 * (len(cells) - 1), ch), (20, 20, 20))
        for i, c in enumerate(cells):
            sheet.paste(c, (i * (cw + 8), 0))
        sheet.save(os.path.join(CHECK, "_graft_check.png"))
        print("->", os.path.join(CHECK, "_graft_check.png"))


if __name__ == "__main__":
    main()
