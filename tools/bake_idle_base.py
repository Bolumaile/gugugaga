# -*- coding: utf-8 -*-
"""整帧化第 1 步：烘一张"留出眼睛位置的站立底图"，并验收它贴回眼层后和骨骼静息**逐像素一致**。

为什么要烘这张：站立/待机不再每帧拼 19 层，改成贴一张整图 + 只让眼层动。
底图必须是**眼睛位置不许留着睁开的眼珠**，否则眼珠一动就重影。

为什么不用 `assets/front_hd.png`：那张是**修之前**的原始正视图 —— 脚下带一条烘焙白地面、
帽球偏扁，和骨骼静息的剪影差 29.5% 像素。#9 补地面、#12 回补帽球、#5 清碎屑
全都只写进了 `rig/*.png` 这些切好的层，上游原图一个字没改
（证据 `rig/_check/_front_vs_rig.png`）。所以底图从**骨骼静息那一帧**烘。

★ 静息必须走 `face_fix`，不能直接 `render({})`：
  `world_matrices` 里 alpha 的缺省值是 1.0，`render({})` 会把 ex_smile / ex_smirk
  两块**表情补丁也开满**，烘出来的是一张从没在程序里出现过的脸。

★ 闭眼补丁 eye_shut 是"常驻底"（见 `face_fix` 的 docstring），所以它**留在底图里**，
  不算眼层。真正要留位置、要贴回去的只有 4 层：eye_l / eye_r / iris_l / iris_r。
  眨眼时这 4 层淡出，露出的就是底图里那张闭着眼 —— 和现在骨骼的行为一致。

★ 底图**不落盘当运行时素材**：它是按 `work_h` 渲染出来的，换个显示高度就要重烘，
  存成 PNG 会在缩放时糊掉。这个脚本只负责"烘一次 + 验收 + 出证据图"，
  运行时由 Rig 在构造时按当前 work_h 现烘现用。

四条闸门（任何一条不过就不该进第 2 步）：
  ① 底图在眼层范围内 = head + 闭眼补丁，**不许有第四层在那儿画东西**
     （有了就说明那张图里留着睁开的眼珠，眼珠一动就重影）。
  ② 剪影不变：眼睛是脸内部的洞，去掉它外轮廓一格都不该缩。
  ③ 贴回逐像素一致：底图 + 4 个眼层 == 骨骼静息，最大通道差 ≤1。
  ④ 排在眼层**之后**绘制的层（mouth/scarf/hat）不许压在眼层上 ——
     压了的话"底图 + 眼层"两层就还原不出原来的叠放次序，③ 的通过会是假的。

用法：python tools/bake_idle_base.py
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig, LAYER_BONE                       # noqa: E402
from core.anim_skel import face_fix, to_nested             # noqa: E402
from tools.rig_showcase import _font                       # noqa: E402

RIG_DIR = os.path.join(ROOT, "rig")
OUT = os.path.join(RIG_DIR, "_check", "_idle_base_ab.png")
H = 180
BG_DARK, BG_LIGHT = (30, 30, 34), (235, 235, 235)

# 只有这 4 层要"贴回去"。闭眼补丁 shut_l/shut_r 是常驻底，烘进底图。
EYE_LAYERS = ("eye_l", "eye_r", "iris_l", "iris_r")
EYE_BONES = tuple(LAYER_BONE[k] for k in EYE_LAYERS)
A_TH = 8            # alpha 大于这个才算"有东西"


def solo(rig, keep):
    """只画 keep 里的骨骼，其余 alpha 全压 0。

    ★ 名单必须取 `rig.parent`（全部 22 条骨骼），不能只写要压的那几条：
      pose 里缺席的骨骼走 `c.get("alpha", 1.0)` 默认值 = 照样画出来。
    """
    return {k: {"alpha": 1.0 if k in keep else 0.0} for k in rig.parent}


def minus(rig, drop, base_pose):
    """在 base_pose 之上把 drop 里的骨骼压成透明（= 烘底图时的"留位置"）。"""
    p = {k: dict(v) for k, v in base_pose.items()}
    for b in drop:
        p.setdefault(b, {})["alpha"] = 0.0
    return p


def on(im, bg):
    o = Image.new("RGB", im.size, bg)
    o.paste(im, (0, 0), im)
    return o


def rows_of(im):
    ys = np.nonzero(np.asarray(im)[..., 3] > A_TH)[0]
    return (int(ys.min()), int(ys.max())) if ys.size else (-1, -1)


def cols_of(im):
    xs = np.nonzero(np.asarray(im)[..., 3] > A_TH)[1]
    return (int(xs.min()), int(xs.max())) if xs.size else (-1, -1)


def cell(img, label, zoom=1):
    w, h = img.size
    if zoom != 1:
        img = img.resize((w * zoom, h * zoom), Image.NEAREST)
    tw = int(12 + _font(14).getlength(label))
    out = Image.new("RGB", (max(img.width, tw), img.height + 22), (14, 14, 18))
    ImageDraw.Draw(out).text((6, 4), label, font=_font(14), fill=(255, 240, 120))
    out.paste(img, (0, 22))
    return out


def main():
    rig = Rig(RIG_DIR, work_h=H, lazy_seqs=True)
    idle = to_nested(face_pose())
    full = rig.render(idle)                                # 真正的待机静息
    base = rig.render(minus(rig, EYE_BONES, idle))         # 留出眼睛位置的底图
    eyes = rig.render(solo(rig, EYE_BONES))                 # 只有 4 个眼层

    fa, ba, ea = (np.asarray(x)[..., 3].astype(np.int32) for x in (full, base, eyes))
    order = list(rig.order)

    # ---- 闸门④ 先查叠放次序，它决定③成不成立 ----
    after = order[order.index("iris_r") + 1:]
    efp = ea > A_TH
    clash = 0
    for ln in after:
        bone = LAYER_BONE.get(ln)
        if bone is None:
            continue
        one = np.asarray(rig.render(solo(rig, (bone,))))[..., 3] > A_TH
        clash += int((one & efp).sum())
    print("排在眼层之后的图层 %s；它们压在眼层上的像素 %d" % (after, clash))
    if clash:
        raise SystemExit("!! mouth/scarf/hat 里有 %d px 压在眼层上 —— 两层（底图+眼层）"
                         "还原不出原来的叠放次序，闸门③就算过了也不作数。"
                         "先决定这些层是留在眼层之上还是烘进底图。" % clash)

    # ---- 闸门① 底图眼睛那块只许是 head + 闭眼补丁 ----
    ref = np.asarray(rig.render(solo(rig, ("head", "shut_l", "shut_r"))))
    sub = lambda a: a[..., :3].astype(np.int32)[efp]        # noqa: E731
    gap = int((np.abs(sub(np.asarray(base)) - sub(ref)).max(1) > 1).sum())
    print("闸门① 眼层范围 %d px，底图在该范围内和「head+闭眼补丁」不符的 %d px"
          % (int(efp.sum()), gap))
    if gap:
        raise SystemExit("!! 底图的眼睛位置留着别的东西（%d px）—— 那张图里可能画着睁开的眼珠，"
                         "眼珠一动就会重影，先把画它的层找出来" % gap)

    # ---- 顺带报一个观感数：闭眼补丁露在睁眼外面的边有多少 ----
    shutpx = np.asarray(rig.render(solo(rig, ("shut_l", "shut_r"))))[..., 3] > A_TH
    print("     闭眼补丁 %d px，其中在 4 个眼层之外、会一直露着的边 %d px（现状如此，非新增）"
          % (int(shutpx.sum()), int((shutpx & ~efp).sum())))

    # ---- 闸门② 剪影不许缩 ----
    if rows_of(base) != rows_of(full) or cols_of(base) != cols_of(full):
        raise SystemExit("!! 去掉眼层后外轮廓变了：静息 行%s 列%s / 底图 行%s 列%s —— "
                         "说明有眼层长在脸外面，底图方案要重想"
                         % (rows_of(full), cols_of(full), rows_of(base), cols_of(base)))
    print("闸门② 剪影不变：行%s 列%s OK" % (rows_of(full), cols_of(full)))

    # ---- 闸门③ 贴回逐像素一致 ----
    back = base.copy()
    back.alpha_composite(eyes)
    a = np.asarray(full).astype(np.int32)
    b = np.asarray(back).astype(np.int32)
    d = np.abs(a - b)
    worst = int(d.max())
    bad = int((d.max(2) > 1).sum())
    print("闸门③ 底图+眼层 vs 骨骼静息：最大通道差 %d，差 >1 的像素 %d（占 %.3f%%）"
          % (worst, bad, 100.0 * bad / d[..., 0].size))
    if worst > 1:
        ys, xs = np.nonzero(d.max(2) > 1)
        raise SystemExit("!! 贴回去和原渲染不一样（%d px，范围 行%d..%d 列%d..%d）"
                         "—— 底图方案先别上" % (bad, ys.min(), ys.max(), xs.min(), xs.max()))

    # ---- 证据图 ----
    mark = on(base, BG_DARK).copy()
    md = ImageDraw.Draw(mark)
    hy, hx = np.nonzero(efp)
    for y, x in zip(hy[::2], hx[::2]):
        md.point((x, y), fill=(255, 60, 60))
    amp = Image.fromarray(np.uint8(np.clip(d.max(2) * 32, 0, 255)))
    amp_rgb = Image.merge("RGB", (amp, amp, amp))

    # 网格排版，不要竖着叠一条 1:5 的长带 —— 那种图缩到聊天窗口里等于没给。
    z = 3
    band1 = [
        cell(on(full, BG_DARK), "① 骨骼静息（走 face_fix 的真待机） 深底"),
        cell(on(base, BG_DARK), "② 烘出来的底图 深底（眼睛是闭眼补丁那张）"),
        cell(mark, "③ 底图上要贴眼层的位置（红点）"),
    ]
    band2 = [
        cell(on(full, BG_LIGHT), "④ 骨骼静息 浅底"),
        cell(on(base, BG_LIGHT), "⑤ 底图 浅底"),
        cell(on(back, BG_LIGHT), "⑥ 底图+眼层贴回 浅底（应和④一模一样）"),
    ]
    band3 = [
        cell(on(eyes, BG_DARK), "⑦ 只有 4 个眼层（贴回去的就是这几笔）", z),
        cell(amp_rgb, "⑧ 贴回与原渲染的差值 %d× ×32（全黑 = 逐像素一致）" % z, z),
    ]
    band4 = [
        cell(on(full, BG_DARK), "⑨ 骨骼静息 %d×（整画布，没裁）" % z, z),
        cell(on(base, BG_DARK), "⑩ 底图 %d×（整画布，看眼睛那块）" % z, z),
    ]
    sheet = stack([band1, band2, band3, band4])
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    sheet.save(OUT)
    print("-> %s  %dx%d" % (OUT, sheet.width, sheet.height))
    return 0


def stack(bands, gap=6, bg=(10, 10, 13)):
    """每格守用户同款画幅（整张 245×245 或它的整数倍），横着排成条，条与条竖着叠。
    同一条里格子等宽，图都靠左，标签长短不会把画面挤歪；
    宽度取**所有条共用**，这样上下两条的同一列是对齐的（深底/浅底要逐列比）。"""
    cw = max(c.width for b in bands for c in b)
    rows = []
    for b in bands:
        r = Image.new("RGB", (cw * len(b) + gap * (len(b) - 1),
                              max(c.height for c in b) + gap), bg)
        for i, c in enumerate(b):
            r.paste(c, (i * (cw + gap), 0))
        rows.append(r)
    w = max(r.width for r in rows)
    out = Image.new("RGB", (w, sum(r.height for r in rows) + gap * (len(rows) - 1)), bg)
    y = 0
    for r in rows:
        out.paste(r, (0, y))
        y += r.height + gap
    return out


def face_pose():
    """待机时的扁平姿态：什么都没有，但必须过一遍 face_fix 才拿到正确的 alpha 分配。"""
    p = {}
    face_fix(p, H)
    return p


if __name__ == "__main__":
    sys.exit(main())
