# -*- coding: utf-8 -*-
"""为 AI 视频生成准备"纯绿底立绘输入图"（图生视频的第一帧）。

为什么需要它：`assets/gen/front_green.png` 是静息立绘，头顶只有 24px 留白
（角色的 2.2%）。要生成**跳跃**这类会整体离地的动作，角色在最高点必然顶出
画面 → 被裁头。所以先把角色按比例缩小并下移，留出头顶余量。

★ 画布长宽比**必须由这里显式定死**，不要沿袭源图。踩过的坑：
  `front_green.png` 是 608x1205（1:1.98 竖构图），图生视频会**照抄输入图的长宽比**
  （实测输出 680x1348，还是 1:1.98），于是角色在视频里占了 98% 的高度，
  头顶只剩 28px ⇒ 挥手 121 帧里 18 帧的帽子/手被视频自己的画框切掉，事后无从恢复。
  ⇒ 现在默认出 **1:1 方形**画布，并用 `--char-height` 把角色压到画幅高的 66%，
     四周留够摆幅（上 20% / 下 14% / 左右各 32%）。
  ⇒ 缩放比例不再靠手填 `-s`：改成量出源图里角色的**实测剪影框**，
     由"角色高 -> 画幅高的 66%"反推，再按 `--baseline` 把脚底钉在指定高度上。
     手填 -s 依然可用（显式给了就按它，只是不再保证留白比例）。
★ 之所以整幅等比缩小后贴到绿底画布上，而不是把角色抠出来重新摆：
  前后背景都是纯绿，角色边缘那圈抗锯齿的绿-角色混合像素就**不需要处理**
  （抠出来再合成反而会留一圈绿边）。一行 resize + 一行 paste 就够。
★ 视频里的角色多大都无所谓，成品的屏幕尺寸恒定 —— `make_seq.py` 会把**实测**的
  静息帧角色高映射到角色本体高（见 fit_box）。缩小只影响"有效分辨率"：
  1024 方图里角色 676px 高，够用；生成器吃得下更大就给 1280/1536。

用法：
  python tools/make_green_input.py <源图> <输出图> [--canvas 1024x1024]
                                    [--char-height 0.66] [--baseline 0.86]
                                    [-s 0.76] [-t 229] [-g 0,255,0]
                                    [--kill-shadow] [--white 140]
      --canvas        输出画幅（宽x高）。给 0 或不给 = 沿用源图尺寸（旧行为）
      --char-height   角色高占画幅高的比例（需实测剪影，缺省 0.66）
      --baseline      脚底放在画幅高度的几分位（0.86 = 底下留 14%）
      -s              直接指定整幅缩放比，给了就覆盖 --char-height 的反推
      -t              缩放后整幅图贴在画布上的上边距；缺省自动按 baseline 算
      --kill-shadow  抹掉脚下一摊自带的白影（见下）
      --white        判"近白"的阈值（min 通道，默认 140）

★ 为什么要 `--kill-shadow`：源立绘脚底**自带一摊白色投影**（不是绿背景），
  它一部分与脚相连、一部分是独立的 2341px 白块。静息看不出来，但一旦让 AI
  做**离地跳跃**，这摊白影会被留在原地 → 空中出现一块无主的白斑。
  判定法：脚是**黄色**（min 通道 ~60），白影与白肚子都是高 min 通道；所以在
  "脚顶以下"的横带里，把 `min(RGB) > 阈值` 的像素换成背景绿即可 ——
  脚（低 min）和黑身体（更低 min）都保得住，白肚子在脚顶以上，不受影响。
"""
import argparse
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SRC = os.path.join(ROOT, "assets", "gen", "front_green.png")
BOTTOM = 60                     # 缩放后整幅图的底边距（留出脚下一小条绿）
CLEAR_ABOVE = 6                 # 从"脚顶以上"多少像素开始清（给抗锯齿留余量）


def kill_shadow(arr, white=140, clear_above=6, foot_band=0.25):
    """抹掉脚顶以下的近白像素。arr 是 int 数组（原图坐标），原地改。返回 (杀掉数, 脚顶 y)。

    ★ 黄色脚丫的判据必须**紧盯琥珀色 + 限制在剪影底部**，两条缺一不可：
      - 颜色：实测脚是 (214,160,66)/(170,116,36) 一类，r-b≈150、b<120。
        最初写成 `r>150 & g>110 & b<140 & r-b>70` 时，围巾上米色小熊的边缘像素会中
        ⇒ 脚顶被认到胸口，整条"脚顶以下"的带子罩住白肚子和白围巾，
          一刀打穿 179k px（角色的 38%）。看图才发现。
      - 位置：收紧颜色后**眼睛的琥珀色瞳孔**仍然中（r-b≈100、b≈60），
        脚顶被认到 y=479（眼睛的高度），结果一样。光靠颜色分不开"琥珀瞳孔"和
        "琥珀脚丫"——它们本来就是同一个色系。所以在剪影底部 foot_band 比例内才认。
      ⇒ 颜色 `r-b>90 & b<120 & r>150` + 位置 `y > 剪影底 - foot_band*剪影高`。
    """
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    green = (g - r > 40) & (g - b > 40)
    sil = ~green
    ys = np.nonzero(sil.any(1))[0]
    if not len(ys):
        return 0, None
    y0, y1 = int(ys.min()), int(ys.max())
    lo = y1 - int((y1 - y0 + 1) * foot_band)

    foot = (r - b > 90) & (b < 120) & (r > 150)
    foot &= np.arange(arr.shape[0])[:, None] >= lo
    if not foot.any():
        return 0, None
    top = int(np.nonzero(foot)[0].min())
    band = np.arange(arr.shape[0])[:, None] > (top - clear_above)
    pale = arr.min(2) > white
    kill = band & pale
    arr[kill] = (0, 255, 0)
    return int(kill.sum()), top


def silhouette_box(arr):
    """纯绿底上角色的实测剪影框，返回 (x0, y0, x1, y1) 闭区间（像素下标）。"""
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    sil = ~((g - r > 40) & (g - b > 40))
    ys = np.nonzero(sil.any(1))[0]
    xs = np.nonzero(sil.any(0))[0]
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?", default=DEFAULT_SRC)
    ap.add_argument("dst", nargs="?")
    ap.add_argument("--canvas", default=None, help="输出画幅 WxH，如 1024x1024")
    ap.add_argument("--char-height", type=float, default=0.66,
                    help="角色高占画幅高的比例（需实测剪影）")
    ap.add_argument("--baseline", type=float, default=0.86,
                    help="脚底放在画幅高度的几分位")
    ap.add_argument("-s", "--scale", type=float, default=None)
    ap.add_argument("-t", "--top", type=int, default=None,
                    help="缺省自动：给 --canvas 时按 --baseline 放脚底，否则底边距 BOTTOM")
    ap.add_argument("-g", "--green", default="0,255,0")
    ap.add_argument("--kill-shadow", action="store_true")
    ap.add_argument("--white", type=int, default=140)
    args = ap.parse_args()

    if not args.dst:
        base = os.path.splitext(os.path.basename(args.src))[0]
        args.dst = os.path.join(ROOT, "assets", "gen",
                                "%s_pad.png" % base)

    src = Image.open(args.src).convert("RGB")
    W, H = src.size
    green = tuple(int(v) for v in args.green.split(","))

    if args.kill_shadow:
        a = np.asarray(src).astype(np.int16).copy()
        n, top = kill_shadow(a, args.white)
        src = Image.fromarray(a.astype(np.uint8), "RGB")
        print("抹掉脚底白影 %d px（脚顶 y=%s）" % (n, top))

    if args.canvas:
        TW, TH = [int(v) for v in args.canvas.lower().split("x")]
    else:
        TW, TH = W, H

    x0, y0, x1, y1 = silhouette_box(np.asarray(src).astype(np.int16))
    ch = y1 - y0 + 1
    if args.scale:
        s = args.scale
    elif args.canvas:
        s = args.char_height * TH / float(ch)
    else:
        s = 0.76                                    # 旧默认（-s 的历史缺省值）
    # 缩放后整幅图必须放得进画布，否则贴出去就等于又被裁了
    fit = min(1.0, TW / (W * s), TH / (H * s))
    if fit < 1.0:
        print("!! 缩放后 %dx%d 放不进 %dx%d，整体再乘 %.3f"
              % (W * s, H * s, TW, TH, fit))
        s *= fit
    nw, nh = max(1, int(round(W * s))), max(1, int(round(H * s)))
    small = src.resize((nw, nh), Image.LANCZOS)

    if args.top is not None:
        top = max(0, min(TH - nh, args.top))
    elif args.canvas:
        top = int(round(args.baseline * TH - y1 * s))
    else:
        top = max(0, min(TH - nh, TH - nh - BOTTOM))
    left = int(round(TW / 2.0 - ((x0 + x1) / 2.0) * s))
    if args.scale and not args.canvas:
        left = (TW - nw) // 2                      # 旧行为：整幅居中

    canvas = Image.new("RGB", (TW, TH), green)
    ImageDraw.Draw(canvas)          # 触碰一次让内部 buffer 可写（Pillow 12 只读坑）
    canvas.paste(small, (left, top))

    head = top + y0 * s
    feet = top + y1 * s
    kl = left + x0 * s
    kr = left + x1 * s
    os.makedirs(os.path.dirname(os.path.abspath(args.dst)), exist_ok=True)
    canvas.save(args.dst)
    print("源 %dx%d  角色剪影 %dx%d (y%d..%d)  缩放 %.4f -> 整幅 %dx%d"
          % (W, H, x1 - x0 + 1, ch, y0, y1, s, nw, nh))
    print("画布 %dx%d  角色高占 %.0f%%  脚底在 %.0f%%" % (TW, TH, 100 * ch * s / TH,
                                                    100 * feet / TH))
    print("  留白 上 %d(%.0f%%)  下 %d(%.0f%%)  左 %d(%.0f%%)  右 %d(%.0f%%)"
          % (head, 100 * head / TH, TH - feet, 100 * (TH - feet) / TH,
             kl, 100 * kl / TW, TW - kr, 100 * (TW - kr) / TW))
    print("-> %s  (%dx%d)" % (args.dst, TW, TH))
    return 0


if __name__ == "__main__":
    sys.exit(main())

