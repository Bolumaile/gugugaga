# -*- coding: utf-8 -*-
"""把解出的整帧图转换为透明 PNG 序列，默认存入独立试制批次。

输出默认 assets/gen/animation-v1.2/<名字>/<批次>/；可用 --output 指定
不存在的新目录。拒绝覆盖已有目录，拒绝直接写 rig/。正式导入另行验收。

这是"混合路线"里帧动画那一半的上游：AI 视频给出**带真实体积的大幅肢体动作**
（骨骼切层做不到），但视频没有 alpha 通道，必须自己抠。

用法：
  # 纯绿背景（现有 chroma 算法按绿度处理，不支持洋红抠像）
  python tools/vid_to_seq.py <帧文件夹> <序列名> --start 1 --end 121 \\
      --mode chroma --chroma 0,255,0

  # 浅灰棚拍渐变背景（不推荐，抠不干净浅色帽球；保留作 fallback）
  python tools/vid_to_seq.py <帧文件夹> <序列名> --start 88 --end 109

三种模式：
  --mode chroma   纯色背景 chroma key：背景色已知的硬判定，干净到角区 d≈0。
                  现有算法适用纯绿底。
  --mode fit      未知渐变背景的多项式拟合（默认，向后兼容）：对浅灰棚拍能用，
                  但浅色帽球与背景亮度只差 7~12 级时无解。

  --mode rgba    输入已经带透明通道；逐像素保留 RGB 和 alpha，不抠像、
                 不实心填充、不去地垫，内容框包含 alpha=1 的像素。

fit/chroma 保留旧处理策略：二值清理、背景清理及内部强制实心
（白肚皮/围巾被深色轮廓包住，floodfill 保得住，直接压成 alpha=1 防发灰）
→ bleed_rgb 把不透明色渗进透明区（缩放/旋转时不渗脏色）。
"""
import argparse
import glob
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import uuid

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import bleed_rgb                                  # noqa: E402


def file_identity(path):
    """Portable source identity; never publish a developer's absolute path."""
    path = Path(path)
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return {'name': path.name, 'sha256': digest}


def input_frame_key(path):
    match = re.search(r"(\d+)$", Path(path).stem)
    return (0, int(match.group(1))) if match else (1, Path(path).name)


def _poly_terms(x, y, deg):
    """(x,y) 的二维多项式基，x,y 已归一化到 [-1,1]。返回 N×k"""
    cols = []
    for i in range(deg + 1):
        for j in range(deg + 1 - i):
            cols.append((x ** i) * (y ** j))
    return np.stack(cols, axis=1)


def bg_fit(v, ring=14, deg=3, iters=5, keep_frac=0.65):
    """稳健拟合二维背景曲面。

    为什么不能用"逐行中位数"：角色手臂抬起后身体几乎顶到画布左右边缘，
    边框条带里混进了角色像素，逐行模型整条跟着跑偏。
    这里改成"边框环取样 + 多项式最小二乘 + 迭代剔除离群点"：
    背景是平滑渐变（低阶多项式够用），角色像素在环里是少数，会被逐步剔掉。
    """
    h, w, _ = v.shape
    ys, xs = np.mgrid[0:h, 0:w]
    border = (xs < ring) | (xs >= w - ring) | (ys < ring) | (ys >= h - ring)
    bx = (xs[border] / (w - 1)) * 2 - 1
    by = (ys[border] / (h - 1)) * 2 - 1
    px = v[border]                                   # N×3
    A = _poly_terms(bx, by, deg)
    m = np.ones(len(px), bool)
    coef = None
    for _ in range(iters):
        coef, *_ = np.linalg.lstsq(A[m], px[m], rcond=None)
        r = np.abs(A @ coef - px).max(1)
        thr = np.quantile(r[m], keep_frac)
        m = r <= max(thr, 1.0)
    ax = (xs / (w - 1)) * 2 - 1
    ay = (ys / (h - 1)) * 2 - 1
    return (_poly_terms(ax.ravel(), ay.ravel(), deg) @ coef).reshape(h, w, 3)


def kill_floor(keep, v, white=140, clear_above=6, foot_band=0.25):
    """删掉脚下一摊浅色的"地面反光垫"。

    AI 在绿幕前生成时会在脚下画一圈柔和的浅色反光：实测 RGB≈(191,208,60)，
    greenness≈-1 ⇒ chroma 判定把它当**前景**留下，而且它**和脚相连**，
    所以 `seq_clean.keep_largest`（只删孤立碎块）拿它没办法，渲染出来
    就是角色脚下顶着一块白斑（实测每帧 2~3 万 px）。

    判据直接复用 `make_green_input.kill_shadow`（那张图已验证打不穿白肚子）：
    脚是**琥珀色**（r-b>90 & b<120 & r>150），白垫子是**高 min 通道**；
    于是"脚顶以下 + min(RGB)>white"就是垫子。两条约束缺一不可：
    只看颜色会误伤眼睛的琥珀瞳孔，所以再用"剪影底部 foot_band 比例内"锁位置。

    ⚠⚠ **这条判据对"浅色肚皮的毛绒角色 + 棚拍渐变地"不成立，必须加 `--no-floor`。**
    它假设"脚顶以下是亮中性色 ⇒ 是地面"，但奶白肚皮恰好就是脚顶以上的亮中性色，
    而且会顺着被地光打亮的下摆边缘连到剪影外，所以连通性也救不回来
    （实测只把 31536 降到 31314 px）。wave 素材踩了这个坑：默认 floor=True
    一帧切掉 3.1 万 px，把整个下肚皮和围巾右侧的小熊贴布一起删没，
    角色下半身开一个通到外面的大洞。因为洞口和外部连通，
    `mask_envelope` / `seq_fit_check` 这类**只看外轮廓**的闸门全都查不出来。
    判据：素材本来就没有那摊浅色反光时（地面是暗的、只有投影），直接 --no-floor。
    """
    r, g, b = v[..., 0], v[..., 1], v[..., 2]
    ys = np.nonzero(keep.any(1))[0]
    xs = np.nonzero(keep.any(0))[0]
    if not len(ys) or not len(xs):
        return keep, None
    y0, y1 = int(ys.min()), int(ys.max())
    lo = y1 - int((y1 - y0 + 1) * foot_band)
    foot = (r - b > 90) & (b < 120) & (r > 150)
    foot &= np.arange(v.shape[0])[:, None] >= lo
    foot &= keep
    if not foot.any():
        return keep, None
    top = int(np.nonzero(foot)[0].min())
    band = np.arange(v.shape[0])[:, None] > (top - clear_above)
    kill = band & (v.min(2) > white) & keep
    if kill.any():
        # ★ 外扩 3px 再动手：后面那句 `a * (MaxFilter(5) 里 keep)` 会把"距前景 5px
        #   内"的软 alpha 都捞回来 —— 只删垫子本体的话，边界会留一圈 1~2px 的浅色
        #   描边，洋红底上一眼看就是贴纸轮廓（实测见过）。
        #   但外扩会顺手啃进脚的内侧，啃出一道竖直平口（也实测见过），所以
        #   先把脚（琥珀色）自己膨胀一圈当**保护区**，外扩只往背景方向长。
        grow = lambda m, k: np.asarray(
            Image.fromarray(m.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(k))) > 0
        kill = grow(kill, 7) & ~grow(foot, 5)
    out = keep & ~kill
    return out, kill


def matte(v, lo=6.0, hi=22.0, bin_at=13.0, core_erode=4, watermark=None,
          mode="fit", chroma=None, gn_ref=None, floor=True, stats=None):
    """抠图。mode='chroma' 走纯色 chroma key（背景色已知，干净）；
    mode='fit' 走多项式背景拟合（未知渐变背景，浅色帽球抠不干净）。

    gn_ref：chroma 模式下的**绿度基准**（外圈实测背景的 greenness 中位数）。
            不给就按 255（= 假设背景是纯绿）处理，与原行为一致。
    """
    h, w, _ = v.shape
    if mode == "chroma" and chroma is not None:
        # ---- 纯色 chroma key ----
        # ⚠ 不能用简单的 max|px-bg| 距离：帽顶白球被绿背景反光污染后
        # RGB≈(0,245,3)，跟纯绿 (0,255,0) 的 max 距离只有 10，会落在
        # "全透明"区被抠掉。改用"G 通道占主导"判背景：
        # 背景像素 G 远高于 R 和 B（纯绿 G=255, R=B=0）；角色即使带绿反光，
        # R 或 B 也不会同时极低（白球 R≈0 但 B≈210，黑发 B≈31）。
        bg = np.array(chroma, dtype=np.float32)
        r, g, b = v[..., 0], v[..., 1], v[..., 2]
        # "像不像绿"：G 比 R、B 都高出很多
        greenness = np.minimum(g - r, g - b)          # 背景≈255，角色内部可能 <0
        # ★★ 归一化：AI 视频**会把背景绿逐帧压暗**。实测跳跃视频第 1 帧背景
        #    greenness=246（d=9，正常判透明），到第 30 帧已跌到 213（d=42），
        #    越过 bin_at=30 ⇒ 第 30 帧之后**整片背景被判成前景**（帧 60 有 62%
        #    的像素 alpha=255，边缘一圈全实心），抠图彻底失效。
        #    对策：拿实测背景绿度当基准，把背景拉回 255 再算 d，
        #    这样 `bin_at` / 软过渡 180~210 的原始标定继续成立。
        #    基准由**整段视频**（而非单帧）的外圈中位数给出，避免逐帧阈值抖动。
        if gn_ref:
            greenness = greenness * (255.0 / float(gn_ref))
        # 距离 = 反 greenness（越像绿 → 越透明）
        d = np.clip(255.0 - greenness, 0, 255)
        # 软过渡：d<180 全透明（纯绿背景 greenness≈250），d>210 全不透明
        # （白球带绿反光时 greenness≈30 → d≈225，能保住）
        a = np.clip((d - 180.0) / (210.0 - 180.0), 0.0, 1.0)
        # 二值化阈值：d>30 才算前景。白球中心 d≈250（不像绿），
        # 只有边缘被绿反光污染 d≈13。30 能把白球中心保住，
        # 又不会像 d>10 那样让前景占比飙到 98% 导致 floodfill 失效。
        bin_at = 30.0
    else:
        bg = bg_fit(v)
        d = np.abs(v - bg).max(2)
        a = np.clip((d - lo) / (hi - lo), 0.0, 1.0)

    # ---- 二值清理 ----
    m = Image.fromarray((d > bin_at).astype(np.uint8) * 255)
    m = (m.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))   # 开
          .filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3)))  # 闭

    if mode == "chroma":
        # 纯色背景没有阴影/渐变，颜色阈值就够干净，**不需要 floodfill**。
        # floodfill 反而会把白球内部被绿反光污染的像素（跟边缘连通）误删。
        keep = np.asarray(m) > 0
    else:
        # ---- 抹掉与画布边缘连通的背景（含落地阴影）----
        # ⚠ 680×1348 的图上 PIL floodfill 单帧 ~0.3s，121 帧 = 36s+ 会超时。
        # 降到 1/4 尺度做 floodfill 再放大回来，单帧 <30ms，边界误差 ≤2px 被
        # 后面的 MaxFilter(5) 吸收，不影响抠图质量。
        sc = 4
        small = m.resize((w // sc, h // sc), Image.NEAREST)
        mm = small.copy()
        for xy in ((0, 0), (mm.width - 1, 0), (0, mm.height - 1), (mm.width - 1, mm.height - 1)):
            ImageDraw.floodfill(mm, xy, 128, thresh=0)
        keep = (np.asarray(mm.resize((w, h), Image.NEAREST)) != 128)

    # ---- 脚下那摊地面反光 ----
    floor_kill = None
    if floor and mode == "chroma":
        keep, floor_kill = kill_floor(keep, v)
        if stats is not None and floor_kill is not None:
            stats["floor"] = stats.get("floor", 0) + int(floor_kill.sum())

    # ---- 水印矩形：强制挖掉 ----
    if watermark:
        x0, y0, x1, y1 = watermark
        keep[y0:y1, x0:x1] = False

    # ---- 内部强制实心 ----
    # 白肚皮/白围巾跟浅灰背景只差几级灰度，软阈值会把它们抠成半透明
    # （表现是整体发灰）。既然它们被深色身体轮廓包住、floodfill 一定保得住，
    # 就把"轮廓内部腐蚀掉 core_erode 像素"的区域直接压成 alpha=1，
    # 只在贴边一圈保留软过渡（毛绒边缘的羽化）。
    keepim = Image.fromarray(keep.astype(np.uint8) * 255)
    core = np.asarray(keepim.filter(ImageFilter.MinFilter(2 * core_erode + 1))) > 0
    a = np.where(core, 1.0, a)
    # 轮廓外扩一点点按住软边
    a = a * (np.asarray(keepim.filter(ImageFilter.MaxFilter(5))) > 0)
    # ★ 上面那道外扩会把垫子边界 5px 内的软 alpha 又捞回来 ⇒ 洋红底上留一圈
    #   贴纸状浅色描边。所以删掉的区域要在**最后**把 alpha 也按平，不能只改 keep。
    if floor_kill is not None:
        a = np.where(floor_kill, 0.0, a)

    # ---- 外溢 RGB，避免透明区脏色在缩放时渗出 ----
    rgba = np.dstack([v, a * 255.0]).astype(np.uint8)
    return np.asarray(bleed_rgb(Image.fromarray(rgba, "RGBA")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("srcdir", help="解出来的原始帧文件夹")
    ap.add_argument("name", help="序列名")
    ap.add_argument("--output", help="新的试制目录；拒绝覆盖已有目录")
    ap.add_argument("--reference", help="最终参考图，记录哈希")
    ap.add_argument("--prompt-file", help="本批实际提示词文件，记录哈希")
    ap.add_argument("--source-video", help="本批源视频，记录哈希（本工具不解码视频）")
    ap.add_argument("--start", type=int, required=True, help="起始帧（1 起）")
    ap.add_argument("--end", type=int, required=True, help="结束帧（含）")
    ap.add_argument("--fps", type=float, default=24.0)
    ap.add_argument("--mode", default="fit", choices=["fit", "chroma", "rgba"],
                    help="fit=背景拟合；chroma=实体绿幕抠像；rgba=原样保留已有透明通道")
    ap.add_argument("--chroma", default=None,
                    help="chroma 模式的背景色，如 0,255,0；mode=chroma 时必填")
    ap.add_argument("--auto-bg", action="store_true",
                    help="chroma 模式下自动测外圈背景绿度做归一化基准"
                         "（治 AI 视频逐帧压暗背景绿；见 matte() 注释）")
    ap.add_argument("--bg-ring", type=int, default=10,
                    help="--auto-bg 取样外圈宽度（px），默认 10")
    ap.add_argument("--fit-frame", type=int, default=None,
                    help="把第 N 帧（1 起）当作**静息姿态**，把它的内容框写进 "
                         "meta 的 fit_box，供 Rig 定缩放/脚底锚点（跳跃这类"
                         "整只离地的动作必须给，否则角色会按跳跃弧高度缩水）")
    ap.add_argument("--watermark", default="none",
                    help="水印矩形 x0,y0,x1,y1；默认 none（纯色背景不需要挖水印）")
    ap.add_argument("--alpha", type=int, default=16, help="内容框 alpha 阈值")
    ap.add_argument("--no-floor", action="store_true",
                    help="保留脚下那摊浅色地面反光（默认 chroma 模式会删掉，"
                         "见 kill_floor()）")
    args = ap.parse_args()

    if not re.fullmatch(r"[a-z][a-z0-9_]*", args.name):
        ap.error("name must be a lowercase action ID")
    if not math.isfinite(args.fps) or args.fps <= 0:
        ap.error("fps must be finite and positive")
    if not 0 <= args.alpha < 255 or args.bg_ring < 1:
        ap.error("alpha must be 0..254; bg-ring must be positive")
    if args.start < 1 or args.end <= args.start:
        ap.error("frame range must be 1-based and include at least two frames")
    if args.fit_frame is not None and not 1 <= args.fit_frame <= args.end-args.start+1:
        ap.error("fit-frame outside selected range")
    if args.mode == 'rgba' and (args.auto_bg or args.watermark.lower() != 'none'):
        ap.error("rgba preserves pixels; auto-bg and watermark processing are incompatible")
    out_dir = args.output or os.path.join(ROOT, "assets", "gen", "animation-v1.2",
                                        args.name, uuid.uuid4().hex[:12])
    if os.path.lexists(out_dir):
        ap.error("output exists; choose a new batch: %s" % out_dir)
    if Path(out_dir).resolve().is_relative_to((Path(ROOT)/'rig').resolve()):
        ap.error("trial conversion cannot write into rig; use an independent batch directory")
    try:
        sources = {key: file_identity(path) if path else None for key, path in
                   [('reference', args.reference), ('prompt', args.prompt_file),
                    ('source_video', args.source_video)]}
    except OSError as exc:
        ap.error(str(exc))

    if args.mode == "chroma" and not args.chroma:
        print("!! mode=chroma 需要 --chroma R,G,B")
        return 1
    chroma = None
    if args.chroma:
        try:
            chroma = tuple(float(t) for t in args.chroma.split(","))
            if len(chroma) != 3 or not all(math.isfinite(v) and 0 <= v <= 255 for v in chroma):
                raise ValueError()
        except ValueError:
            ap.error("chroma must be three finite RGB values in 0..255")

    paths = sorted(glob.glob(os.path.join(args.srcdir, "*.png")), key=input_frame_key)
    if len(paths) < 2:
        print("!! 帧不足: %s" % args.srcdir)
        return 1
    sel = paths[args.start - 1:args.end]
    if args.end > len(paths):
        ap.error("end outside available frames")
    if len(sel) < 2:
        print("!! 区间空: %d..%d (共 %d 帧)" % (args.start, args.end, len(paths)))
        return 1

    # Decode all selected inputs before creating any output. Numbered input
    # frames must be contiguous; sorted slicing must not silently hide gaps.
    try:
        numbers = []
        size = None
        for p in sel:
            match = re.search(r"(\d+)$", Path(p).stem)
            if not match:
                raise ValueError("frame filenames must end in a number")
            numbers.append(int(match.group(1)))
            with Image.open(p) as im:
                im.load()
                if args.mode == 'rgba' and 'A' not in im.getbands() and 'transparency' not in im.info:
                    raise ValueError("rgba mode requires an existing alpha channel")
                if min(im.size) < 4 or (size is not None and im.size != size):
                    raise ValueError("frame dimensions must match and be at least 4x4")
                size = im.size
        if any(b != a + 1 for a, b in zip(numbers, numbers[1:])):
            raise ValueError("missing or duplicate numbered frame")
    except (ValueError, OSError) as exc:
        ap.error(str(exc))

    wm = None
    if args.watermark and args.watermark.lower() != "none":
        try:
            wm = tuple(int(t) for t in args.watermark.split(","))
            if len(wm) != 4 or not (0 <= wm[0] < wm[2] and 0 <= wm[1] < wm[3]):
                raise ValueError()
        except ValueError:
            ap.error("watermark must be x0,y0,x1,y1 with positive area")
        if wm[2] > size[0] or wm[3] > size[1]:
            ap.error("watermark outside input canvas")

    # ---- 绿度基准：整段视频外圈的中位数 ----
    gn_ref = None
    if args.mode == "chroma" and args.auto_bg:
        refs = []
        for p in sel:
            arr = np.asarray(Image.open(p).convert("RGB")).astype(np.float32)
            H, W = arr.shape[:2]
            m = args.bg_ring
            ring = np.zeros((H, W), bool)
            ring[:m, :] = ring[-m:, :] = True
            ring[:, :m] = ring[:, -m:] = True
            rr, gg, bb = arr[..., 0][ring], arr[..., 1][ring], arr[..., 2][ring]
            refs.append(float(np.median(np.minimum(gg - rr, gg - bb))))
        gn_ref = float(np.median(refs))
        print("背景绿度基准 gn_ref = %.1f（逐帧 %d~%d，纯绿应为 255）"
              % (gn_ref, min(refs), max(refs)))

    st = {}
    cut = []
    for p in sel:
        with Image.open(p) as im:
            if args.mode == 'rgba':
                cut.append(np.array(im.convert('RGBA')))
            else:
                cut.append(matte(np.asarray(im.convert("RGB")).astype(np.float32),
                                 watermark=wm, mode=args.mode, chroma=chroma,
                                 gn_ref=gn_ref, floor=not args.no_floor, stats=st))
    if args.mode == "chroma":
        print("脚下地面反光垫：共删 %d px（平均每帧 %.0f）"
              % (st.get("floor", 0), st.get("floor", 0) / float(len(sel))))

    # ---- 共用内容框（并集），保证帧间不抖 ----
    H, W = cut[0].shape[:2]
    x0, y0, x1, y1 = W, H, 0, 0
    for arr in cut:
        # Every nonzero alpha pixel matters for translucent effects. The old
        # entity matte retains its established crop threshold.
        ys, xs = np.nonzero(arr[..., 3] > (0 if args.mode == 'rgba' else args.alpha))
        if not len(xs):
            print("!! 抠出空帧，检查阈值/水印框")
            return 1
        x0, y0 = min(x0, int(xs.min())), min(y0, int(ys.min()))
        x1, y1 = max(x1, int(xs.max()) + 1), max(y1, int(ys.max()) + 1)

    meta = {"box": [0, 0, x1 - x0, y1 - y0], "fps": args.fps, "count": len(cut),
            "src": Path(sel[0]).name, "src_size": [W, H],
            "src_box": [x0, y0, x1 - x0, y1 - y0],
            "note": "AI 视频抠图；帧区间 %d-%d" % (args.start, args.end)}
    if args.fit_frame:
        k = args.fit_frame - 1
        if not (0 <= k < len(cut)):
            print("!! --fit-frame %d 越界（本段共 %d 帧）" % (args.fit_frame, len(cut)))
            return 1
        ys2, xs2 = np.nonzero(cut[k][..., 3] > args.alpha)
        if not len(xs2):
            ap.error('fit-frame has no entity above the alpha threshold')
        meta["fit_box"] = [int(xs2.min()) - x0, int(ys2.min()) - y0,
                           int(xs2.max()) + 1 - x0, int(ys2.max()) + 1 - y0]
        # ⚠ 这里算出的 fit_box 是**净化前**的。`seq_clean.py` 会清掉脚下的投影/
        #   碎块（挥手实测脚底从 1319 缩到 1251），所以它会在净化后按 fit_frame
        #   重新算一遍。把帧号记下来供它使用。
        meta["fit_frame"] = int(args.fit_frame)
        b = meta["fit_box"]
        print("fit_box（第 %d 帧当静息） x[%d,%d] y[%d,%d]  静息高 %d"
              % (args.fit_frame, b[0], b[2], b[1], b[3], b[3] - b[1]))
    provenance = dict(schema_version=1, action=args.name, acceptance='pending',
                      conversion='complete', **sources)
    provenance['parameters'] = {key: getattr(args, key) for key in
                                ('start', 'end', 'fps', 'mode', 'chroma', 'auto_bg',
                                 'bg_ring', 'fit_frame', 'watermark', 'alpha', 'no_floor')}
    provenance['parameters']['resolved_gn_ref'] = gn_ref
    provenance['parameters']['crop_alpha_threshold'] = 0 if args.mode == 'rgba' else args.alpha
    provenance['frames'] = [file_identity(path) for path in sel]
    provenance['manual_pending'] = ['reference identity', 'props and body integrity',
                                    'actual-size playback', 'visual acceptance']
    destination = Path(out_dir).resolve()
    stage = destination.with_name('.' + destination.name + '.' + uuid.uuid4().hex + '.incomplete')
    try:
        stage.mkdir(parents=True)
        for i, arr in enumerate(cut):
            Image.fromarray(arr).crop((x0, y0, x1, y1)).save(stage / ("f_%02d.png" % i))
        # Only complete outputs get metadata. Failed staging directories remain
        # visibly incomplete for diagnosis; no old frames are ever removed.
        (stage/'meta.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
        provenance['outputs'] = {p.name: file_identity(p)['sha256'] for p in sorted(stage.iterdir())}
        (stage/'provenance.json').write_text(json.dumps(provenance, ensure_ascii=False, indent=2), encoding='utf-8')
        if destination.exists():
            raise FileExistsError('output exists; choose a new batch')
        stage.rename(destination)
    except OSError as exc:
        print('!! conversion not published: %s; evidence: %s' % (exc, stage))
        return 1
    print("序列 %-12s %d 帧  内容框 (%d,%d)-(%d,%d)  %dx%d  -> %s"
          % (args.name, len(cut), x0, y0, x1, y1, x1 - x0, y1 - y0, out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
