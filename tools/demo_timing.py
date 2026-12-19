# -*- coding: utf-8 -*-
"""
演示: 帧率(播放平滑度) 与 动作时长(节奏) 是两件事
同一个帧序列, 不同的时间分配, 观感完全不同。
"""
import os
import sys

from PIL import Image

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
from core.rig import frame_key                                  # noqa: E402
SRC = os.path.join(BASE, "frames", "out_final")


def load_frames():
    fs = sorted((f for f in os.listdir(SRC) if f.startswith("f_")),
                key=frame_key)
    return [Image.open(os.path.join(SRC, f)).convert("RGBA") for f in fs]


def hold_loop(frames, unit_ms, path, total_ms=3600, scale=0.42):
    """在帧之间按 unit_ms 均分, 循环填满 total_ms(模拟固定帧率播放)"""
    ims, durs = [], []
    ims.append(frames[0])
    timers = []
    acc = 0
    i = 0
    while acc < total_ms:
        timers.append(i % len(frames))
        acc += unit_ms
        i += 1
    ims = [frames[t] for t in timers]
    ims = [f.resize((int(f.width * scale), int(f.height * scale)),
                    Image.LANCZOS) for f in ims]
    ims[0].save(path, save_all=True, append_images=ims[1:],
                duration=unit_ms, loop=0, disposal=2)
    print("  %s  (%d 帧 @ %dms = %.1fs)" % (
        os.path.basename(path), len(ims), unit_ms, len(ims) * unit_ms / 1000.0))


def timed_blink(frames, path, scale=0.42):
    """
    正确的眨眼节奏:
      睁眼静置 -> 半闭 -> 全闭 -> 半闭 -> 睁眼 -> 静置
    用每帧独立 duration 精确控制
    """
    order = [2, 3, 1, 3, 2, 0, 0, 0, 0]     # 索引: 0=笑 1=半闭 2=睁 3=闭
    durs = [400, 70, 90, 70, 60, 120, 900, 1400, 1100]
    ims = []
    for idx, d in zip(order, durs):
        f = frames[idx % len(frames)]
        ims.append(f.resize((int(f.width * scale), int(f.height * scale)),
                            Image.LANCZOS))
    ims[0].save(path, save_all=True, append_images=ims[1:],
                duration=durs, loop=0, disposal=2)
    total = sum(durs) / 1000.0
    print("  %s  (正确节奏: 总时长 %.1fs, 眨眼一次占 %.2fs)" % (
        os.path.basename(path), total, (durs[1] + durs[2] + durs[3] + durs[4]) / 1000.0))


def main():
    frames = load_frames()
    print("载入 %d 帧" % len(frames))
    out = os.path.join(BASE, "frames")

    print("\n[对比 A] 全部帧按固定间隔循环(帧率=节奏, 错误做法)")
    hold_loop(frames, 42, os.path.join(out, "_demo_fast.gif"), total_ms=3600)
    hold_loop(frames, 150, os.path.join(out, "_demo_slow.gif"), total_ms=3600)

    print("\n[对比 B] 独立控制每帧时长(帧率与节奏分离, 正确做法)")
    timed_blink(frames, os.path.join(out, "_demo_correct.gif"))

    print("\n结论: 同样 4 张关键帧, 时间分配不同 → 观感完全不同")


if __name__ == "__main__":
    main()
