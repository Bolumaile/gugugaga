# -*- coding: utf-8 -*-
"""**抠图之前**先体检一段视频帧：角色有没有被视频自己的画框切掉。

为什么需要它（教训实录）：挥手那条链一路跑到 rig/seq 才发现 121 帧里有 18 帧
的帽子/手被切 —— 而切它的不是咕咕嘎嘎的方形画布（实测 0 帧越出窗口掩码包络），
是**源视频自己的取景**：输入图 608x1205 竖构图，图生视频照抄长宽比，
角色占了 98% 的画面高，头顶只剩 28px。等发现时抠图/净化/对齐全跑完了，白烧一遍。

所以顺序必须是：抽帧 → **本脚本** → 通过才进 vid_to_seq。

看五件事：
  1. 贴边：角色剪影顶到画面四边（离边 ≤ --edge px）⇒ 那一帧必然被切。
  2. 余量：全片并集剪影离四边各留了多少，换算成"还能伸多少"。不够 2% 就喊 !!。
  3. 地垫：脚下有没有一摊浅色反光（AI 在绿幕前的老毛病，vid_to_seq.kill_floor 治）。
  4. 抖动：逐帧剪影高的最大/最小，比例太离谱说明姿态跨度大或抠早期噪声重。
  5. 背景类型：绿幕才可靠；非绿幕只能粗筛（见下面 ⚠ 那段）。

坑记录（都是量出来的，不是猜的）：
  * 前景阈值最初用 greenness<225，结果 H.264 色度振铃（218~232）被当成角色，
    已知被切的 raw2 报 34 帧、其中 26 帧边带里零个强非绿像素。65% 误报率的
    工具等于没有工具 —— 见 GREEN_CUT。
  * 脚下地垫必须在贴边判定**之前**删掉，它横向铺得很宽，会冒充"角色碰到左右画框"。
  * 沿边投影的 axis 写反过一次（上/下的带子是 (edge,W)，要压掉 axis=0 才得到列），
    写反等于统计"非空的行数"，永远 ≤2 ⇒ 一帧都不报，**静默放行坏素材**。
    所以判据带 --selftest，改完必跑。

用法：
  # 先从 mp4 抽帧（本脚本只吃图片，不吃视频）
  ffmpeg -i in.mp4 -vsync 0 assets/gen/new/raw/%%04d.png
  python tools/seq_frame_check.py assets/gen/new/raw
      [--edge 2] [--start 1] [--end N] [--sheet out.png] [--quiet]
  python tools/seq_frame_check.py --selftest   # 合成帧自检，改判据后必跑

退出码 0 = 可以进抠图流水线；1 = 有帧被切，**回去重生成**，别往下走。
"""
import argparse
import glob
import os
import shutil
import sys
import tempfile

import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.rig import frame_key                                 # noqa: E402
from vid_to_seq import kill_floor                              # noqa: E402

EDGES = ("上", "下", "左", "右")

# 绿幕判据：greenness = min(g-r, g-b)，纯绿≈255。
# 为什么是 150 而不是"贴近一点"的 225：H.264 在角色这种高对比轮廓周围会打出
# 色度振铃，实测 greenness 218~232 —— 卡在 225 上就等于把压缩噪声当成角色。
# 拿已知被切的 raw2 量过：阈值 225 时报 34 帧被切，其中 26 帧边带里**一个**
# 强非绿像素都没有（全是振铃），真正被切的是 8 帧帽球 + 3 帧手臂。误报率 65%
# 的工具等于没有工具，角色稍一挥手就天天喊狼来了。
# 150 这头也安全：白围巾被绿幕冲淡到 50% 仍有 greenness≈128，仍在阈值内；
# 冲淡到 70% 才掉出去，而那层只是 1~2px 的溢色光晕，不是角色本体。
# 本脚本只关心"身体有没有顶到画框"，光晕被砍掉不影响结论。
GREEN_CUT = 150.0
# 非绿幕背景（白/灰底）同理，30 太紧会被 JPEG 噪声顶穿
RGB_CUT = 60.0
# 沿边**连续**多少像素才算"被切"。项目里量出来的稳判据（见 .workbuddy 记忆）：
# 单点/两三像素的擦边多半是抗锯齿光晕或压缩噪声，连续 ≥6 行贴到 0/W-1 才是
# 身体真的顶出画框。有了它，即使哪天阈值又被调松也不会退回"狼来了"。
MIN_RUN = 6


def fg_mask(v, bg, col=None):
    """前景掩码。绿幕走 greenness 判定，其它背景退回"离角点主色多远"。"""
    r, g, b = v[..., 0], v[..., 1], v[..., 2]
    if bg == "green":
        m = np.minimum(g - r, g - b) < GREEN_CUT
    else:
        m = np.abs(v - col).max(2) > RGB_CUT
    im = Image.fromarray((m.astype(np.uint8)) * 255)
    im = (im.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
          .filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3)))
    return np.asarray(im) > 0


def bg_kind(paths, ring=12):
    """看四角判定背景类型：返回 ("green", None) 或 ("rgb", 背景色)。"""
    a = np.asarray(Image.open(paths[0]).convert("RGB")).astype(np.float32)
    H, W = a.shape[:2]
    m = np.zeros((H, W), bool)
    m[:ring, :] = m[-ring:, :] = True
    m[:, :ring] = m[:, -ring:] = True
    med = np.median(a[m], axis=0)
    if min(med[1] - med[0], med[1] - med[2]) > 60:
        return "green", None
    return "rgb", med


def _longest_run(idx):
    """一维下标数组里最长的一段连续游程。"""
    if not len(idx):
        return 0
    brk = np.nonzero(np.diff(idx) > 1)[0]
    starts = np.concatenate(([0], brk + 1))
    ends = np.concatenate((brk, [len(idx) - 1]))
    return int((ends - starts + 1).max())


def check(kp, edge):
    """返回这一帧贴了哪几条边。沿边方向连续 ≥ MIN_RUN 才算真被切。

    ★ axis 是"要压掉的那条轴"，别搞反：上/下的带子是 (edge, W)，沿边轴是 x，
      所以要压掉 axis=0；左/右的带子是 (H, edge)，沿边轴是 y，压掉 axis=1。
      写成反的会得到"这 2 行里非空的行数"（永远 ≤2），MIN_RUN=6 直接把所有
      真被切的帧判成干净 —— 差点放走了 raw2 那 12 帧。
    """
    h, w = kp.shape
    hit = []
    for i, (band, axis) in enumerate(
            ((kp[:edge, :], 0), (kp[h - edge:, :], 0),
             (kp[:, :edge], 1), (kp[:, w - edge:], 1))):
        if _longest_run(np.nonzero(band.any(axis))[0]) >= MIN_RUN:
            hit.append(i)
    return hit


def selftest():
    """三块合成帧，把判据的三个方向都钉住。

    为什么值得写：check() 的 axis 曾经写反，结果**所有**真被切的帧都判成干净
    （退出码 0，放行了坏素材）而脚本看起来完全正常。这种"静默失效"只有
    拿已知答案的输入去撞才撞得出来。
    """
    ok = True
    for name, y0, wdt, want in (("贴边长条(该报)", 0, 200, True),
                                ("居中方块(不该报)", 40, 200, False),
                                ("擦边 3px(不该报)", 0, 3, False)):
        v = np.zeros((400, 400, 3), np.float32)
        v[..., 1] = 255.0                                    # 纯绿底
        v[y0:y0 + 200, 100:100 + wdt] = (200, 205, 200)      # 浅灰"角色"
        got = 0 in check(fg_mask(v, "green"), 2)
        if got != want:
            ok = False
        print("  [%s] %-16s 期望被报=%s 实际=%s"
              % ("OK " if got == want else "FAIL", name, want, got))

    # 背景判定：纯绿底必须走 green 支路，否则 fg_mask 会拿 None 去减、直接崩
    d = tempfile.mkdtemp()
    try:
        paths = []
        for i in range(2):
            a = np.zeros((400, 400, 3), np.uint8)
            a[..., 1] = 255
            p = os.path.join(d, "x_%04d.png" % (i + 1))
            Image.fromarray(a).save(p)
            paths.append(p)
        kind, _ = bg_kind(paths)
        if kind != "green":
            ok = False
        print("  [%s] 纯绿底识别为 %s" % ("OK " if kind == "green" else "FAIL", kind))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("自检 %s" % ("通过" if ok else "**失败**"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("srcdir", nargs="?", default=None)
    ap.add_argument("--edge", type=int, default=2, help="离边 ≤ 这么多 px 算贴边")
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=None)
    ap.add_argument("--sheet", default=None, help="把被切的帧拼一张对照图")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--selftest", action="store_true",
                    help="跑合成帧自检（不需要 srcdir）")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.srcdir:
        print("!! 要给帧文件夹；或先跑 --selftest")
        return 2

    paths = sorted(glob.glob(os.path.join(args.srcdir, "*.png")), key=frame_key)
    paths += sorted(glob.glob(os.path.join(args.srcdir, "*.jpg")), key=frame_key)
    if len(paths) < 2:
        print("!! 找不到帧：%s" % args.srcdir)
        return 2
    sel = paths[args.start - 1:args.end]
    kind, col = bg_kind(sel)
    print("帧 %d 张  背景=%s%s  贴边阈值 ≤%dpx"
          % (len(sel), kind,
             "" if kind == "green" else " RGB=%s" % np.round(col).tolist(), args.edge))
    if kind != "green":
        # 非绿幕时"前景 = 离背景色够远"，暗背景上的压暗渐变、水印条、地面反光
        # 全都会被判成前景，剪影直接铺满画框（实测旧的纯黑底挥手源报 99/121 帧
        # 被切，全是假阳性）。所以这条支路只当粗筛，别拿它的数字下结论。
        print("   ⚠ 非绿幕背景：前景判定很粗，下面的数字只能当**上限**看，"
              "真要被切了自己翻几帧确认")

    W, H = Image.open(sel[0]).size
    bad = {i: [] for i in range(4)}
    floor_px = 0
    ux0, uy0, ux1, uy1 = W, H, 0, 0
    hs = []
    worst = []
    for n, p in enumerate(sel):
        v = np.asarray(Image.open(p).convert("RGB")).astype(np.float32)
        kp = fg_mask(v, kind, col)
        if not kp.any():
            print("!! 第 %d 帧前景为空，检查背景判定" % n)
            return 2
        # ★ 先当地垫再谈贴边：垫子是"前景"但**不是角色**，它横向铺得很宽，
        #   不先删就会冒充成"角色碰到左右画框"，把好的视频判成坏的（实测 34 帧
        #   里一大半是它贡献的假阳性）。删完剩下的贴边才是真的被切。
        kp2, kill = kill_floor(kp, v)
        if kill is not None:
            kp, floor_px = kp2, floor_px + int(kill.sum())
        hit = check(kp, args.edge)
        for i in hit:
            bad[i].append(n)
        ys, xs = np.nonzero(kp)
        x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())
        ux0, uy0 = min(ux0, x0), min(uy0, y0)
        ux1, uy1 = max(ux1, x1), max(uy1, y1)
        hs.append(y1 - y0 + 1)
        if hit and len(worst) < 24:
            worst.append((n, p, hit, kp))

    print("并集剪影 x[%d,%d] y[%d,%d]  %dx%d  (画面 %dx%d)"
          % (ux0, ux1, uy0, uy1, ux1 - ux0 + 1, uy1 - uy0 + 1, W, H))
    print("余量  上 %dpx(%.1f%%)  下 %dpx(%.1f%%)  左 %dpx(%.1f%%)  右 %dpx(%.1f%%)"
          % (uy0, 100 * uy0 / H, H - 1 - uy1, 100 * (H - 1 - uy1) / H,
             ux0, 100 * ux0 / W, W - 1 - ux1, 100 * (W - 1 - ux1) / W))
    print("逐帧剪影高  min %d  max %d  比 %.2f" % (min(hs), max(hs), max(hs) / min(hs)))
    print("脚下反光垫  共 %d px（平均每帧 %.0f）%s"
          % (floor_px, floor_px / float(len(sel)),
             "  ← vid_to_seq 会自动删" if floor_px else ""))

    # 余量告警：一帧没贴边不代表取景能用。上面那份 raw2 左边只剩 6px，
    # 换个稍微大一点的动作就切上了 —— 抽帧时"没切"是这一批的运气，
    # 余量才是下一批的预算，所以按画面短边的 2% 划线提醒。
    tight = [(EDGES[i], v, p) for i, v, p in
             ((0, uy0, H), (1, H - 1 - uy1, H), (2, ux0, W), (3, W - 1 - ux1, W))
             if 0 < v < p * 0.02]
    for name, v, p in tight:
        print("  !! %s边只剩 %dpx（%.1f%%）—— 没贴边但余量不够做动作"
              % (name, v, 100 * v / p))

    ncut = len(set(sum(bad.values(), [])))
    for i in range(4):
        if bad[i]:
            print("  %s边被切 %d 帧: %s" % (EDGES[i], len(bad[i]), _runs(bad[i])))
    if ncut:
        print("\n结论: **%d/%d 帧被视频画框切到** —— 别进抠图，回去重生成"
              "（角色占高压到 ≤70%%，四周留白）" % (ncut, len(sel)))
    elif tight:
        print("\n结论: 没有帧被切，但余量偏紧（见上面 !! 行）—— 这批能用，"
              "下一批重生成时把角色再缩小一点")
    else:
        print("\n结论: 没有任何一帧贴边，取景安全，可以进 vid_to_seq")

    if args.sheet and worst:
        _sheet(worst, H, W, args.sheet)
        print("被切帧对照图 -> %s" % args.sheet)
    return 1 if ncut else 0


def _runs(idxs):
    """把 [39,40,41,46,47] 压成 '39-41, 46-47' 好读。"""
    out, s, e = [], idxs[0], idxs[0]
    for i in idxs[1:]:
        if i == e + 1:
            e = i
        else:
            out.append("%d-%d" % (s, e) if e > s else "%d" % s)
            s = e = i
    out.append("%d-%d" % (s, e) if e > s else "%d" % s)
    return ", ".join(out)


def _sheet(worst, H, W, path, cols=6, th=230):
    rows = (len(worst) + cols - 1) // cols
    sc = th / float(H)
    tw, tl = int(W * sc), int(H * sc) + 14
    sh = Image.new("RGB", (cols * tw + 6, rows * tl + 6), (28, 28, 28))
    from PIL import ImageDraw
    d = ImageDraw.Draw(sh)
    for k, (n, p, hit, kp) in enumerate(worst):
        im = Image.open(p).convert("RGB").resize((tw, th), Image.LANCZOS)
        x = (k % cols) * tw + 3
        y = (k // cols) * tl + 3
        sh.paste(im, (x, y))
        for i, (dx, dy, dw, dh) in enumerate(((0, 0, tw, 4), (0, th - 4, tw, 4),
                                              (0, 0, 4, th), (tw - 4, 0, 4, th))):
            if i in hit:
                d.rectangle([x + dx, y + dy, x + dx + dw - 1, y + dy + dh - 1],
                            fill=(255, 40, 40))
        d.text((x + 2, y + th + 1), "f%d %s" % (n, "".join(EDGES[i] for i in hit)),
               fill=(255, 255, 0))
    sh.save(path)


if __name__ == "__main__":
    sys.exit(main())
