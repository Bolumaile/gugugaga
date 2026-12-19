# -*- coding: utf-8 -*-
"""把一批 AI 生成的整帧 PNG 归一化成 rig 可播放的序列动作素材。

用法：
  python tools/make_seq.py <帧文件夹或glob> <序列名> [--fps 8]

做什么：
  1. 读入所有帧（RGBA，透明底），求**共用内容框**（用并集，防止某帧手脚
     伸出别帧的框被裁掉）；
  2. 全部帧按同一个框裁剪（保证帧间对齐不动）；
  3. 另外记一个 **fit_box = 首尾帧的内容框并集**（默认），它是"和待机接驳的那
     个姿势"的真实身高；
  4. 写 rig/seq/<名字>/f_00.png... + meta.json {box, fit_box, fps, 源说明}；
     Rig 装载时按 fit_box 缩放到角色本体高、脚底对齐、水平居中。

为什么用"共用框"而不是每帧各自的：帧序列的意义在于帧间相对位置，
各自裁框会把每帧都顶格对齐 => 角色在帧间"抖动"。

★ 为什么必须有 fit_box（2026-09-28，坐下小了一号才发现的）：
  `box` 是**全动作并集**，一条"站着→蹲下→站回"的动作里，并集高由最高的那帧
  决定，而 Rig 在没有 fit_box 时拿 `box` 当静息框去凑 `self.h`。坐下素材实测
  并集 611 高、站立帧只有 583 高，于是站立那一帧被缩到 95%，
  动作一结束角色凭空放大 6.6% —— 接缝处一眼看得见。
  fit_box 用**首尾帧**（= 和待机接驳的姿势）定缩放、脚底、水平中心，
  中间帧比它高或矮都是动作本身，不该拿来定比例。
  动作若不以站姿起手/收尾，用 `--fit-frames` 指定该按哪几帧定比例。

★ 长驻循环素材（"趴着打盹"那种只有趴姿的 2~3 张）用 `--fit-from sleep_down`：
  它整沓都是同一个趴着的矮块，默认 first,last 量出来的"静息身高"就是那个矮块，
  Rig 按 `self.h / fit_box 高` 缩放 ⇒ 她凭空放大到站立那么高，和入睡那条序列
  的末帧**接不上**（同一张图两种尺寸）。--fit-from 直接把父序列的 fit_box 按源
  坐标搬过来，两条素材共用同一个比例锚和脚线。
"""
import argparse
import glob
import json
import os
import sys

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from core.rig import frame_key                                  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="帧文件夹或 glob")
    ap.add_argument("name", help="序列名（动作名）")
    ap.add_argument("--fps", type=float, default=8.0)
    ap.add_argument("--alpha", type=int, default=16,
                    help="内容框判定的 alpha 阈值")
    ap.add_argument("--min-body", type=int, default=20000,
                    help="小于这个像素数的连通块不算主体（水印/角标/碎屑）")
    ap.add_argument("--fit-frames", default="first,last",
                    help="定缩放/脚底/水平中心的参照帧：'first,last'（默认，= 和待机接驳"
                         "的那个姿势）、'all'，或逗号分隔的帧号如 '0,30'")
    ap.add_argument("--fit-from", default=None,
                    help="比例锚**从另一条已入库序列借**（源坐标相同的场合）：读 "
                         "rig/seq/<名字>/meta.json 的 fit_box 当本序列的静息框。"
                         "长驻循环素材（趴着打盹这种）整沓都是同一个姿势，里面根本没有"
                         "'和待机接驳的那一站'，用默认 first,last 量出来的静息高就是趴着"
                         "那个矮块，Rig 会把她放大到站立那么高")
    args = ap.parse_args()

    paths = sorted(glob.glob(args.src) if not os.path.isdir(args.src)
                   else glob.glob(os.path.join(args.src, "*.png")),
                   key=frame_key)
    # 允许 1 帧：招牌动作未必要一段视频，一张画好的定格往往比骨骼摆出来的
    # 更自然（见 anim_skel.FrameSeq）。帧数只决定能演多久，管线是同一套。
    if not paths:
        print("!! 没找到任何 PNG：%s" % args.src)
        return 1

    ims = [Image.open(p).convert("RGBA") for p in paths]
    # 共用内容框 = 各帧内容框的并集（在各自画布坐标里；要求各帧同尺寸）
    W, H = ims[0].size
    for im in ims[1:]:
        if im.size != (W, H):
            print("!! 帧尺寸不一致: %s %s vs %s" % (paths[1], im.size, (W, H)))
            return 1
    x0, y0, x1, y1 = W, H, 0, 0
    per = []      # 每帧自己的主体内容框（源坐标），用来挑 fit_box 的参照帧
    junk = []
    for p, im in zip(paths, ims):
        a = np.asarray(im)[..., 3]
        mk = a > args.alpha
        if not mk.any():
            print("!! 空帧 %s" % p)
            return 1
        # 内容框只认**大连通块**。水印/"AI 生成"角标这些碎屑挨着画幅角，会把并集
        # 框从 702x1321 拽到 1084x1428 —— 角色凭空缩到 65%，而且共享取景被错位。
        lab, n = ndimage.label(mk)
        if n > 1:
            sizes = ndimage.sum(mk, lab, np.arange(1, n + 1))
            big = [int(i + 1) for i, s in enumerate(sizes) if s >= args.min_body]
            small = [(int(sizes[i]), i + 1) for i in range(n) if sizes[i] < args.min_body]
            for s, k in small:
                ys, xs = np.nonzero(lab == k)
                junk.append((os.path.basename(p), s,
                             (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)))
            mk = np.isin(lab, big) if big else mk
        ys, xs = np.nonzero(mk)
        fx0, fy0 = int(xs.min()), int(ys.min())
        fx1, fy1 = int(xs.max()) + 1, int(ys.max()) + 1
        per.append((fx0, fy0, fx1, fy1))
        x0, y0 = min(x0, fx0), min(y0, fy0)
        x1, y1 = max(x1, fx1), max(y1, fy1)
    for nm, s, bb in junk:
        print("!! %s 有 %d px 脱离主体的碎块 @%s —— 已排除出内容框；"
              "若它落在框内，得先擦掉再重跑" % (nm, s, bb))

    # ---- fit_box：拿"和待机接驳的那个姿势"定比例，而不是拿全动作并集 ----
    if args.fit_from:
        pmj = os.path.join(ROOT, "rig", "seq", args.fit_from, "meta.json")
        if not os.path.isfile(pmj):
            print("!! --fit-from %s：没有 %s（先把那条做出来）" % (args.fit_from, pmj))
            return 1
        with open(pmj, encoding="utf-8") as f:
            pm = json.load(f)
        if list(pm.get("src_size", [])) != [W, H] or not pm.get("fit_box"):
            print("!! --fit-from %s 借不了：它的源画幅是 %s、fit_box=%s，本批是 %dx%d"
                  "（画幅不同 ⇒ 坐标系不同，借来的锚没意义）"
                  % (args.fit_from, pm.get("src_size"), pm.get("fit_box"), W, H))
            return 1
        psx, psy = pm["src_box"][0], pm["src_box"][1]
        pfx, pfy, pfx1, pfy1 = pm["fit_box"]
        fb = [psx + pfx, psy + pfy, psx + pfx1, psy + pfy1]      # 换到源坐标
        note = "借自 seq/%s" % args.fit_from
    else:
        spec = args.fit_frames.strip().lower()
        if spec in ("all", "*"):
            idxs = list(range(len(paths)))
        else:
            idxs = []
            for tok in spec.split(","):
                tok = tok.strip()
                if not tok:
                    continue
                i = {"first": 0, "last": len(paths) - 1}.get(tok)
                if i is None:
                    i = int(tok)
                idxs.append(i % len(paths))
            idxs = sorted(set(idxs))
        fb = [min(per[i][k] for i in idxs) for k in (0, 1)]
        fb += [max(per[i][k] for i in idxs) for k in (2, 3)]
        note = "参照帧 %s" % idxs
    # ★ 写进 meta 的是**裁剪后**坐标：Rig 是在已裁好的帧图上按 box 再裁一刀的
    fb = [fb[0] - x0, fb[1] - y0, fb[2] - x0, fb[3] - y0]
    rest_h = fb[3] - fb[1]
    print("fit_box %s  静息身高 %d px  = 并集框高 %d px 的 %.1f%%"
          "（缺 fit_box 时角色会小这一号）"
          % (note, rest_h, y1 - y0, 100.0 * rest_h / (y1 - y0)))

    out_dir = os.path.join(ROOT, "rig", "seq", args.name)
    os.makedirs(out_dir, exist_ok=True)
    for i, (p, im) in enumerate(zip(paths, ims)):
        im.crop((x0, y0, x1, y1)).save(os.path.join(out_dir, "f_%02d.png" % i))
    # ⚠ 落到盘上的帧**已经是裁剪过的**，所以 box 必须是"裁剪后画布里的框"= 整幅。
    #   以前这里写的是源坐标 (x0,y0,w,h)，而 Rig 装载时又按 box 在原图上再裁一刀
    #   => 内容被二次裁切、整体左移上移 (x0,y0)（expr_demo 实际偏了 6,48 像素）。
    #   源坐标只作记录，放进 src_box。
    meta = {"box": [0, 0, x1 - x0, y1 - y0], "fps": args.fps,
            "fit_box": fb,
            "count": len(paths), "src": os.path.basename(paths[0]), "src_size": [W, H],
            "src_box": [x0, y0, x1 - x0, y1 - y0]}
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print("序列 %-16s %d 帧  内容框 (%d,%d)-(%d,%d)  %dx%d  -> %s"
          % (args.name, len(paths), x0, y0, x1, y1, x1 - x0, y1 - y0, out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
