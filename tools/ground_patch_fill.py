# -*- coding: utf-8 -*-
"""A 方案：把 body.png 腿缝那块烘焙白底补成炭黑绒毛，写回并出改前/改后对照。

判据与取样全部复用 `ground_patch_options.py`（那张三方案对照图就是它出的，
实测"补炭黑"在深/浅两种桌面底下发白像素都归零，"掏空"换浅色壁纸会整块回来，
"补奶白"和残留本身同色 = 白忙）。

写回前后各查五件事：
  1. 只有掩码（主块 + 外圈浅色描边）内的 RGB 变了，其余逐字节相同
  2. alpha 一个都没动（剪影、抗锯齿软边、内容框全都不变）
  3. 渲染里改动只落在腿缝那一小块，剪影不出现/消失任何像素
  4. 端到端：腿缝框内"发白(>185)"的像素必须归 0，且**现状那一列必须 >0**
     （现状=0 说明取景或判据错了，那满屏的 0 全是恒真）
  5. 补完之后重跑一次掩码，必须再也找不到候选块（幂等）

用法：
  python tools/ground_patch_fill.py --dry   # 只出对照图与数字
  python tools/ground_patch_fill.py         # 写回（原图备份到 rig/_orphan/）
"""
import os
import shutil
import sys
import time

import numpy as np
from PIL import Image
from scipy import ndimage

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import ground_patch_options as O                                  # noqa: E402
import rig_kill_ground_shadow as G                                # noqa: E402

SCREEN_H = O.SCREEN_H
BG_DARK, BG_LIGHT = 30, 235
BRIGHT = 90           # 深桌面底上，腿缝框里亮度高于此的就是"还没压住的浅色"
RING_PAD = 5          # 补丁外扩这么多源像素找"浅色描边"
RING_GREY = 45        # 低于此饱和度才算灰白残留（橙色脚掌 max-min 很大，抓不到）
RING_LUM = 110        # 高于此亮度才处理（炭黑绒毛本身 ~38）


def ring_mask(a, m):
    """补丁外圈那圈**全不透明**的中灰描边（烘焙地面的边缘自己带的）。

    实测：外扩 1 圈就有 226 px、中位 (184,183,169)、alpha 全是 255 —— 不是抗锯齿，
    是残留本体。只补主块会留一圈亮边。
    用"低饱和 + 高亮度"两道闸：脚掌是橙色（max-min 大），绒毛是深色（亮度低），
    都进不来；肚子奶白在 y<1000，被 Y_FLOOR 挡住。
    """
    rgb = a[..., :3].astype(np.int64)
    ring = ndimage.binary_dilation(m, iterations=RING_PAD) & ~m
    ring[:O.Y_FLOOR, :] = False
    return ring & (a[..., 3] > 0) & (rgb.max(2) - rgb.min(2) < RING_GREY) & (rgb.max(2) > RING_LUM)


def sheet_path(name):
    return os.path.join(ROOT, "rig", "_check", name)


def main():
    dry = "--dry" in sys.argv
    path = os.path.join(ROOT, "rig", "body.png")
    a = np.asarray(Image.open(path).convert("RGBA")).astype(np.uint8).copy()
    m, keeps, lines = O.patch_mask(a)
    if not keeps:
        print("腿缝已经没有候选块了（已经补过？）—— 不写文件")
        return 0
    charcoal, nc = O.sample_charcoal(a, m)
    print("== 补色：候选块 %d 个 / %d px，补成炭黑 %s（周围 %d px 深色绒毛的中位色）"
          % (len(keeps), int(m.sum()), charcoal, nc))
    for d in keeps:
        print("   y[%d,%d] x[%d,%d] 原中位 %s" % (d["y"][0], d["y"][1], d["x"][0], d["x"][1], d["rgb"]))

    fixed = O.fill(a, m, charcoal)
    mr = ring_mask(a, m)
    if mr.any():
        ys, xs = np.nonzero(mr)
        print("   外圈浅色描边 %d px  y[%d,%d] x[%d,%d]（一并补成同一个炭黑）"
              % (int(mr.sum()), ys.min(), ys.max(), xs.min(), xs.max()))
    else:
        print("   外圈没有浅色描边（0 px）")
    fixed = O.fill(fixed, mr, charcoal)
    hit = m | mr

    # ---- 1) 只碰掩码内 ----
    outside = int((fixed[~hit] != a[~hit]).sum())
    print("\n== 掩码外被改动的字节 %d（应为 0）" % outside)
    # ---- 2) alpha 不动 ----
    al_same = bool(np.array_equal(fixed[..., 3], a[..., 3]))
    bb0, bb1 = Image.fromarray(a).getbbox(), Image.fromarray(fixed).getbbox()
    print("   alpha 完全未动: %s；内容框 改前 %s 改后 %s" % ("✔" if al_same else "!! 否", bb0, bb1))

    # ---- 3) 渲染层面：改动必须只落在腿缝 ----
    rb = np.asarray(G.rig_with(a, work_h=SCREEN_H).render({}).convert("RGBA")).astype(np.int64)
    ra = np.asarray(G.rig_with(fixed, work_h=SCREEN_H).render({}).convert("RGBA")).astype(np.int64)
    rb_swing = np.asarray(G.rig_with(a, work_h=SCREEN_H).render(G.POSES["摆身"]).convert("RGBA")).astype(np.int64)
    ra_swing = np.asarray(G.rig_with(fixed, work_h=SCREEN_H).render(G.POSES["摆身"]).convert("RGBA")).astype(np.int64)
    moved = int((np.abs(rb_swing - rb).max(2) > 0).sum())
    print("   姿态自检：摆身相对静息 %d px（0 = 姿态键没被认出来，后面都是假通过）" % moved)
    d = np.abs(ra - rb).max(2) > 1
    yy, xx = np.nonzero(d)
    y0, y1, x0, x1 = int(yy.min()), int(yy.max()) + 1, int(xx.min()), int(xx.max()) + 1
    print("   渲染改动 %d px，框 y[%d,%d] x[%d,%d] = %d×%d 真实显示像素"
          % (int(d.sum()), y0, y1 - 1, x0, x1 - 1, y1 - y0, x1 - x0))
    sil_before = rb[..., 3] > 0
    sil_after = ra[..., 3] > 0
    print("   剪影变化 %d px（应为 0，补色不该让任何像素出现或消失）"
          % int((sil_before ^ sil_after).sum()))

    # ---- 4) 端到端发白度量 ----
    # 两档一起看：>185 是"明显发白"，>90 且**低饱和**是"灰蒙蒙的残留"。
    # 亮度档必须加饱和闸：腿缝框是个矩形，两角正好压到橙黄脚掌（max 通道 230），
    # 不加闸会把真内容算成残留（实测 76→86 不降反升，就是这个坑）。
    zone = np.zeros(rb.shape[:2], bool)
    zone[y0:y1, x0:x1] = True
    rows = []
    for tag, img in (("现状", rb), ("补后", ra)):
        pair = []
        for bg in (BG_DARK, BG_LIGHT):
            c = G.composite(img, bg)
            grey = (c.max(2) - c.min(2)) < RING_GREY
            pair.append((int((zone & (c.min(2) > 185)).sum()),
                         int((zone & grey & (c.max(2) > BRIGHT)).sum())))
        rows.append(pair)
    print("   腿缝框（%d px）内：发白(>185) 深底 %3d→%3d  浅底 %3d→%3d；灰亮(>=%d) 深底 %3d→%3d  浅底 %3d→%3d"
          % (int(zone.sum()), rows[0][0][0], rows[1][0][0], rows[0][1][0], rows[1][1][0],
             BRIGHT, rows[0][0][1], rows[1][0][1], rows[0][1][1], rows[1][1][1]))
    if rows[0][0][0] == 0 and rows[0][0][1] == 0:
        raise SystemExit("!! 现状在该框里一个发白/灰亮像素都没有 —— 取景或判据错了，"
                         "上面那些 0 全是恒真，不能当结论")
    # 残留要分清"本次没盖住的"和"本来就在矩形框里的真内容"：腿缝框是矩形，上沿压着
    # 肚皮奶白绒毛（灰、亮），不拆开就会把肚子报成残留。
    comp = G.composite(ra, BG_DARK)
    still = zone & ((comp.max(2) - comp.min(2)) < RING_GREY) & (comp.max(2) > BRIGHT)
    print("   补后仍灰亮 %d px：落在本次改动里 %d px／未动的真内容 %d px"
          % (int(still.sum()), int((still & d).sum()), int((still & ~d).sum())))
    # 改动里剩的这些 px **不算回归**，单独记账：白块底下还接着一段全不透明的灰渐变
    # （x=300 一列实测 y1058→1082 亮度 167→117→181），它是原画接触阴影的梯度，
    # 读起来是"暗下去"而不是"一块地砖"。要连它一起压暗，掩码会顺着连通关系爬到整个
    # 底边（实测整条裙边 6713 px、横向 x117..495），风险是啃掉脚/腿自己的下缘软边。
    print("   记档：白块下方那段灰渐变裙边本轮不动（连通到它会波及整个底边）")

    # ---- 5) 幂等 ----
    m2, keeps2, _ = O.patch_mask(fixed)
    print("   补完重跑掩码：候选块 %d 个（应为 0）" % len(keeps2))

    # ---- 对照图：改前/改后 × 深/浅底 + 腿部放大 ----
    u = (rb[..., 3] > 0) | (ra[..., 3] > 0) | (rb_swing[..., 3] > 0) | (ra_swing[..., 3] > 0)
    uy, ux = np.nonzero(u)
    body_crop = (max(0, ux.min() - 5), max(0, uy.min() - 5),
                 min(rb.shape[1], ux.max() + 6), min(rb.shape[0], uy.max() + 6))
    crop = (max(0, x0 - 18), max(0, y0 - 18),
            min(rb.shape[1], x1 + 18), min(rb.shape[0], y1 + 18))
    zoom = max(2, min(6, 260 // max(1, crop[2] - crop[0])))
    gap = 8
    rows_img = []
    for tag, img in (("改前", rb), ("改后", ra)):
        cells = [(O.tile(img, BG_DARK, crop=body_crop), "%s｜深桌面底" % tag),
                 (O.tile(img, BG_LIGHT, crop=body_crop), "%s｜浅桌面底" % tag),
                 (O.tile(img, BG_DARK, crop=crop, zoom=zoom), "%s｜腿部 %d× 深底" % (tag, zoom)),
                 (O.tile(img, BG_LIGHT, crop=crop, zoom=zoom), "%s｜腿部 %d× 浅底" % (tag, zoom))]
        rows_img.append([(O.label(t, s), s) for t, s in cells])
    W = sum(t.width for t, _ in rows_img[0]) + gap * 3
    H = sum(max(t.height for t, _ in r) + gap for r in rows_img)
    sheet = Image.new("RGB", (W, H), (255, 255, 255))
    y = 0
    for r in rows_img:
        x = 0
        h = max(t.height for t, _ in r)
        for t, _s in r:
            sheet.paste(t, (x, y))
            x += t.width + gap
        y += h + gap
    out = sheet_path("_ground_fill_ab.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    sheet.save(out)
    print("\n对照图 ->", os.path.relpath(out, ROOT), sheet.size)

    bad = ([] if outside == 0 else ["掩码外被改动"]) \
        + ([] if al_same else ["alpha 被动过"]) \
        + ([] if bb0 == bb1 else ["内容框变了"]) \
        + ([] if moved > 0 else ["姿态没动，验证无效"]) \
        + ([] if int((sil_before ^ sil_after).sum()) == 0 else ["剪影出现/消失了像素"]) \
        + ([] if rows[1][0][0] == 0 and rows[1][1][0] == 0 else ["补完还在发白"]) \
        + ([] if not keeps2 else ["掩码没清干净"])
    print("判定:", "通过" if not bad else "!! 有回归，别写回：" + "；".join(bad))
    if bad:
        return 1
    if dry:
        print("(--dry) 未写文件")
        return 0

    os.makedirs(os.path.join(ROOT, "rig", "_orphan"), exist_ok=True)
    bak = os.path.join(ROOT, "rig", "_orphan",
                       "body_pre_groundfill_%s.png" % time.strftime("%Y%m%d_%H%M%S"))
    shutil.copy2(path, bak)
    Image.fromarray(fixed).save(path)
    print("原图备份 ->", os.path.relpath(bak, ROOT))
    print("已写回", os.path.relpath(path, ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
