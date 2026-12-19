# -*- coding: utf-8 -*-
"""删掉 body.png 底边以下那团"悬空的浅色半透明雾" —— 原画烘焙的落地投影。

## 根因（实测，别再去重查）

`rig/body.png` 全不透明内容的最低行是 **y=1090**，但 alpha>0 的内容一直拖到
**y=1106**。这 16 行 518 px 的特征：

  · 全部离最近的不透明像素 **>=3 px**（`distance_transform_edt` 量的）⇒ 一行都不是
    身体自己的抗锯齿边，全是悬空的
  · 越往下越密（1091 行 13 px → 1105 行 108 px）⇒ 不是衰减的边缘，是另一个东西
  · rgb 均值 (231,232,229)、饱和度均值 3.3 ⇒ 近白，跟黑绒毛身体不是一路
  · 横向铺满 x[97,541]（445 px 宽），外接框填充率只有 7.3% ⇒ 一圈软边椭圆
  · 被脚层全不透明盖住的：**0 px** ⇒ 它没藏在脚底下，是露在外面的

结论：原立绘自带的白色落地投影，切层时被并进了 body 层。它跟着身体一起转
（`torso.rot` / 走路摆身都会带着它），而真正的投影应该留在地面上。

可见度按桌面底色算：深色底（30）平均色差 **27.5 / 最大 156**，中灰底（128）14.0，
浅色底（235）只有 0.6 —— 所以"看着没事"的人大概用的是浅色壁纸。

## 做法

两条判据，各治一半，都只碰"浅色 + 半透明"，绒毛边缘的抗锯齿一律不动：

1. **不透明底边以下**、离身体 >=3 px 的近白像素 —— 投影的下半圈。
2. 与身体主域**完全不连通**的浅色半透明小岛 —— 投影的左右两翼。它们在 body.png
   里位于底边以上（脚层旁边），第 1 条管不到；第一轮删完，渲染出来脚两侧仍拖着
   两条白丝（`rig/_check/_ground_shadow_char.png` 实测）。用连通性判最稳：
   抗锯齿一定是身体最外一圈，4-连通，结构上抓不到；深色小岛也不碰（可能是掉出去的零件）。

身体轮廓四周另外那 ~3400 px 浅色半透明像素**不碰** —— 那些是绒毛边缘的抗锯齿，
删了会出锯齿。

改完用同一把尺子复验四件事（`--dry` 也照跑）：
  1. 图层内容框的 x0/y0 不许动（动了图层在画布上的落点就变了）；只允许底边上移
  2. 剪影不许丢全不透明像素、不许新增洞
  3. 静息 + 摆身两个姿态下，深色底渲染的变色必须全部落在半透明区，不透明身体 0 px
  4. 姿态自检：摆身相对静息必须真的改变像素，否则第 3 条是假通过（见 POSES 注释）

用法：
  python tools/rig_kill_ground_shadow.py --dry   # 只出对照图与数字，不写文件
  python tools/rig_kill_ground_shadow.py         # 写回（原图备份到 rig/_orphan/）
"""
import os
import shutil
import sys
import tempfile
import time

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                          # noqa: E402

LAYER = "body"
MIN_DIST = 3          # 离不透明体至少这么远才算"悬空"
GREY_SAT = 40.0       # 低于此饱和度才算浅色雾（身体是黑绒毛，投影是近白）
GREY_LUM = 170.0
WORK_H = 360
# ★ 必须是**嵌套**姿态（`{骨骼: {通道: 值}}`），不是动作库里那种扁平键。
#   `Rig.world_matrices` 读的是 `pose.get("torso").get("rot")`；给它
#   `{"torso.rot": -12}` 它一个都看不见，静默退化成静息姿势 —— 于是"摆身"那行
#   对照数字和静息一模一样，看着像通过其实什么都没测（这坑本项目踩过三次）。
#   扁平→嵌套的转换由 `SkelEngine.nested()` 负责，这里直接手写嵌套。
POSES = {
    "静息": {},
    "摆身": {"torso": {"rot": -12.0}, "head": {"rot": -6.0},
             "hat": {"rot": -4.0}, "arm_r": {"rot": -20.0}},
}


def _pale(a):
    al = a[..., 3]
    rgb = a[..., :3].astype(np.float64)
    return rgb, (rgb.max(2) - rgb.min(2) < GREY_SAT) & (rgb.mean(2) > GREY_LUM), al


def band_mask(a):
    """判据一：不透明底边**以下**、离身体 >=3 px 的浅色悬空带。"""
    rgb, pale, al = _pale(a)
    opaque = al >= 250
    bottom = int(np.nonzero(opaque.any(1))[0].max())
    dist = ndimage.distance_transform_edt(~opaque)
    below = np.zeros_like(opaque)
    below[bottom + 1:, :] = True
    cand = (al > 0) & (al < 250) & (dist >= MIN_DIST) & below
    light = cand & pale
    ys, xs = np.nonzero(light)
    return light, {
        "bottom": bottom,
        "px": int(light.sum()),
        "px_any": int(cand.sum()),
        "y": (int(ys.min()), int(ys.max())) if len(ys) else (0, 0),
        "x": (int(xs.min()), int(xs.max())) if len(xs) else (0, 0),
        "alpha_mean": float(al[light].mean()) if light.any() else 0.0,
        "rgb": tuple(int(round(v)) for v in rgb[light].mean(0)) if light.any() else (0, 0, 0),
    }


def island_mask(a):
    """判据二：与身体主域**完全断开**的浅色小岛（投影被抠剩的碎雾）。

    为什么还要第二条：判据一只管"不透明底边以下"，而落地投影是一圈椭圆，
    它的左右两翼在 body.png 里位于底边**以上**（脚层盖住的那几行旁边），
    第一轮删完，渲染出来脚两侧仍拖着两条白丝。

    用**连通性**而不是距离：绒毛边缘的抗锯齿一定是身体最外一圈，与不透明区
    4-连通，结构上不可能被判据二抓到；飘在剪影外的只能是独立小岛。再叠
    "浅色 + 非全不透明"两道闸，万一有深色小岛（可能是掉出去的零件）也不碰。
    """
    rgb, pale, al = _pale(a)
    nz = al > 0
    lab, n = ndimage.label(nz)
    if not n:
        return np.zeros_like(nz), []
    opaque = (al >= 250).astype(np.uint8)
    ids = np.arange(1, n + 1)
    main_ids = ids[ndimage.maximum(opaque, lab, index=ids) > 0]
    detached = nz & ~np.isin(lab, main_ids) & pale & (al < 250)
    dl, dn = ndimage.label(detached)
    # 必须是 bool 再取反：`opaque` 为了喂 ndimage.maximum 转成了 uint8，
    # 对 uint8 用 `~` 是**按位取反**（0→255、1→254），整片都算前景，
    # 距离变换于是返回"到最近零元素的距离"= 一个没有零元素的数组的假距离（实测 1085）。
    dist = ndimage.distance_transform_edt(opaque == 0)
    info = []
    for i in range(1, dn + 1):
        ys, xs = np.nonzero(dl == i)
        if len(ys) == 0:
            continue
        info.append({"px": int(len(ys)),
                     "y": (int(ys.min()), int(ys.max())),
                     "x": (int(xs.min()), int(xs.max())),
                     "alpha": float(al[ys, xs].mean()),
                     "dist": int(dist[ys, xs].min())})
    info.sort(key=lambda d: -d["px"])
    return detached, info


def rig_with(body_arr, work_h=WORK_H):
    """用一份临时 rig 目录渲染：只有 <LAYER>.png 被换成 body_arr。

    work_h 可覆盖：`ground_patch_options.py` 要按真机 180px 出图。
    rig/ 目录 844 MB，所以这里只挑 *.png/*.json 逐个拷，绝不整目录 copytree。
    """
    src = os.path.join(ROOT, "rig")
    tmp = tempfile.mkdtemp(prefix="gugugaga_rig_")
    try:
        for fn in os.listdir(src):
            p = os.path.join(src, fn)
            if fn.endswith(".png") and fn != "%s.png" % LAYER:
                shutil.copy2(p, os.path.join(tmp, fn))
            elif fn.endswith(".json"):
                shutil.copy2(p, os.path.join(tmp, fn))
        Image.fromarray(body_arr).save(os.path.join(tmp, "%s.png" % LAYER))
        return Rig(tmp, work_h=work_h, lazy_seqs=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def render_set(rig):
    return {tag: np.asarray(rig.render(pose).convert("RGBA")).astype(np.int64)
            for tag, pose in POSES.items()}


def pose_moves(rb):
    """确认 POSES 里除静息外的每个姿态真的动了。

    差异 0 px 意味着姿态键没被 `Rig` 认出来（扁平 vs 嵌套写错），
    这时"改前/改后渲染一致"是假通过，不能当证据。
    """
    rest = rb["静息"]
    return {tag: int((np.abs(img - rest).max(2) > 0).sum())
            for tag, img in rb.items() if tag != "静息"}


def composite(img, bg):
    """把 RGBA 画布压到纯色桌面底上（img 已是 RGBA 数组）。"""
    a = img[..., 3:4] / 255.0
    return img[..., :3] * a + np.full_like(img[..., :3], bg, dtype=np.float64) * (1 - a)


def main():
    dry = "--dry" in sys.argv
    path = os.path.join(ROOT, "rig", "%s.png" % LAYER)
    a = np.asarray(Image.open(path).convert("RGBA")).astype(np.uint8).copy()
    m_band, info = band_mask(a)
    m_isle, isles = island_mask(a)
    mask = m_band | m_isle

    print("== 诊断")
    print("  %s.png 不透明底边 y=%d；判据一（底边以下悬空浅色带）%d px（不限浅色的候选 %d px）"
          % (LAYER, info["bottom"], info["px"], info["px_any"]))
    if info["px"]:
        print("     带内 y[%d,%d] x[%d,%d]  alpha 均值 %.1f  rgb 均值 %s"
              % (*info["y"], *info["x"], info["alpha_mean"], info["rgb"]))
    print("  判据二（与主域断开的浅色小岛）%d 个 / %d px，离身体最近 %s px"
          % (len(isles), int(m_isle.sum()),
             min(d["dist"] for d in isles) if isles else "-"))
    for d in isles[:8]:
        print("     面积 %5d  y[%d,%d] x[%d,%d]  alpha 均值 %5.1f  离身体 %d px"
              % (d["px"], *d["y"], *d["x"], d["alpha"], d["dist"]))
    if len(isles) > 8:
        print("     …其余 %d 个更小" % (len(isles) - 8))
    if not mask.any():
        print("\n已经干净，无需改动")
        return 0

    fixed = a.copy()
    fixed[mask] = 0

    # ---- 1) 图层内容框：只允许底边上移 ----
    bb0 = Image.fromarray(a).getbbox()
    bb1 = Image.fromarray(fixed).getbbox()
    print("\n== 图层内容框  改前 %s  改后 %s" % (bb0, bb1))
    geo_ok = bb0[0] == bb1[0] and bb0[1] == bb1[1] and bb1[3] <= bb0[3]
    print("   x0/y0 未动、只底边上移: %s" % ("✔" if geo_ok else "!! 否"))

    # ---- 2) 剪影：不丢不透明像素、不新增洞 ----
    al0, al1 = a[..., 3], fixed[..., 3]
    lost = int(((al0 >= 250) & (al1 < 250)).sum())
    holes = int((al1 > 0).sum() - (al0 > 0).sum())
    print("   丢掉的全不透明像素 %d px（应为 0）；新增非零像素 %+d px（应为 0 或负）"
          % (lost, holes))

    # ---- 3) 渲染层面前后对照 ----
    print("\n== 渲染对照（H=%d，深色桌面底 30）" % WORK_H)
    rb = render_set(rig_with(a))
    ra = render_set(rig_with(fixed))
    moves = pose_moves(rb)
    static = sorted(t for t, n in moves.items() if n == 0)
    print("   姿态自检 相对静息差异 px %s%s"
          % (moves or "（只有静息）",
             "" if not static else "  !! %s 一动没动，姿态键没被 Rig 认出来" % static))
    worst = 0
    on_body = 0
    for tag in POSES:
        b, af = composite(rb[tag], 30), composite(ra[tag], 30)
        d = np.abs(b - af).max(2)
        hit = d > 1
        semi = (rb[tag][..., 3] > 0) & (rb[tag][..., 3] < 250)
        opaque = rb[tag][..., 3] >= 250
        on_body = max(on_body, int((hit & opaque).sum()))
        print("   %-4s 变色 px %6d  其中半透明区 %d / 不透明身体 %d  平均 %5.3f  最大 %5.1f"
              % (tag, int(hit.sum()), int((hit & semi).sum()), int((hit & opaque).sum()),
                 float(d.mean()), float(d.max())))
        worst = max(worst, float(d.max()))
    print("   最大色差 %5.1f = 这团雾原本在深色桌面上最显眼能到多少（肉眼阈值约 2~3）" % worst)

    # ---- 对照图：改前/改后 × 深色/浅色底 ----
    ys, xs = np.nonzero(mask)
    my0, my1 = int(ys.min()), int(ys.max())
    mx0, mx1 = int(xs.min()), int(xs.max())
    y0 = max(0, my0 - 46)
    y1 = min(a.shape[0], my1 + 14)
    x0, x1 = max(0, mx0 - 26), min(a.shape[1], mx1 + 26)
    tiles = []
    for tag, src in (("改前", a), ("改后", fixed)):
        im = Image.fromarray(src)
        for bg in (30, 245):
            base = Image.new("RGBA", im.size, (bg, bg, bg, 255))
            base.alpha_composite(im)
            c = base.crop((x0, y0, x1, y1)).convert("RGB")
            z = max(1, min(4, 1100 // max(1, c.width)))
            c = c.resize((c.width * z, c.height * z), Image.NEAREST)
            ImageDraw.Draw(c).text((3, 2), "%s 底%d" % (tag, bg),
                                   fill=(255, 70, 70) if bg > 128 else (255, 210, 70))
            tiles.append(c)
    w, h = tiles[0].size
    sheet = Image.new("RGB", (w * 2 + 6, h * 2 + 14), (255, 255, 255))
    for k, t in enumerate(tiles):
        sheet.paste(t, ((k % 2) * (w + 6), (k // 2) * (h + 8)))
    out = os.path.join(ROOT, "rig", "_check", "_ground_shadow_ab.png")
    sheet.save(out)
    print("\n对照图 ->", os.path.relpath(out, ROOT))

    bad = ([] if geo_ok else ["内容框 x0/y0 动了"]) \
        + ([] if lost == 0 else ["丢了 %d px 不透明身体" % lost]) \
        + ([] if holes <= 0 else ["新增 %d px 非零像素" % holes]) \
        + ([] if not static else ["姿态 %s 没动，姿态键写错" % static]) \
        + ([] if on_body == 0 else ["渲染里 %d px 不透明区被改动" % on_body])
    print("判定:", "通过" if not bad else "!! 有回归，别写回：" + "；".join(bad))
    if bad:
        return 1

    if dry:
        print("(--dry) 未写文件")
        return 0

    os.makedirs(os.path.join(ROOT, "rig", "_orphan"), exist_ok=True)
    bak = os.path.join(ROOT, "rig", "_orphan",
                       "%s_pre_groundshadow_%s.png" % (LAYER, time.strftime("%Y%m%d_%H%M%S")))
    Image.fromarray(a).save(bak)
    Image.fromarray(fixed).save(path)
    print("原图备份 ->", os.path.relpath(bak, ROOT))
    print("已写回", os.path.relpath(path, ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
