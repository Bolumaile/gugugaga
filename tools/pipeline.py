# -*- coding: utf-8 -*-
"""
帧序列处理流水线:
  生成图(白底, 尺寸不一) → 抠图 → 对齐归一化 → 输出标准帧 → 合成 GIF 预览

用法:
  python tools/pipeline.py <输入目录> <输出目录> [--fps 12] [--order 文件名前缀列表]
"""
import argparse
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from frame_align import FrameNormalizer, load_and_prepare, make_sheet  # noqa: E402


def process(indir, outdir, fps=12, order=None, target_h=760,
            canvas=(460, 820), prefix="f"):
    os.makedirs(outdir, exist_ok=True)
    files = [f for f in os.listdir(indir)
             if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]

    if order:
        # 按给定关键词顺序排
        def key(f):
            for i, kw in enumerate(order):
                if kw in f:
                    return i
            return len(order)
        files.sort(key=key)
    else:
        files.sort()

    print("共 %d 张待处理" % len(files))
    frames = []
    for f in files:
        p = os.path.join(indir, f)
        try:
            fr = load_and_prepare(p)
            frames.append(fr)
            print("  载入 ok:", f[:56])
        except Exception as e:
            print("  载入失败:", f[:56], e)

    if not frames:
        print("没有可用帧")
        return []

    norm = FrameNormalizer(target_h=target_h,
                           canvas_w=canvas[0], canvas_h=canvas[1])
    frames = norm.normalize(frames)

    for i, fr in enumerate(frames):
        fr.save(os.path.join(outdir, "%s_%03d.png" % (prefix, i)))
    print("已输出 %d 帧 ->" % len(frames), outdir)

    make_sheet(frames, os.path.join(outdir, "_sheet.png"),
               cols=min(6, len(frames)))
    return frames


def to_gif(frames, path, fps=12, loop=0, scale=0.45):
    """合成 GIF 便于快速预览(实际程序用 PNG 序列)"""
    if not frames:
        return
    ims = []
    for f in frames:
        w = int(f.width * scale)
        h = int(f.height * scale)
        ims.append(f.resize((w, h), Image.LANCZOS))
    dur = int(1000 / fps)
    ims[0].save(path, save_all=True, append_images=ims[1:],
                duration=dur, loop=loop, disposal=2)
    print("GIF:", path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("indir")
    ap.add_argument("outdir")
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--gif", default="")
    ap.add_argument("--order", default="")
    a = ap.parse_args()

    order = [s for s in a.order.split(",") if s] if a.order else None
    frames = process(a.indir, a.outdir, fps=a.fps, order=order)
    if a.gif and frames:
        to_gif(frames, a.gif, fps=a.fps)
