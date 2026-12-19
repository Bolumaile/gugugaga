# -*- coding: utf-8 -*-
"""帧序列动作 demo：左 = 骨骼待机，右 = FrameSeq 播放整帧序列。

用途：向用户证明"帧动画路线"的播放基建已经接进引擎 —— 帧动作走
FrameSeq（绕过骨骼管线），Rig.render 见 __frame 键直接铺整帧图。
序列素材用 tools/make_seq.py 归一化到 rig/seq/<名字>/。

用法：
  python tools/seq_demo.py            # 默认 seq=expr_demo
  python tools/seq_demo.py 挥手 8    # 指定序列名和 fps
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                   # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine, FrameSeq  # noqa: E402
from tools.rig_showcase import _save_gif, desktop_bg, _font  # noqa: E402
from PIL import Image, ImageDraw                            # noqa: E402

DT = 1 / 60.0
OUT = os.path.join(ROOT, "rig", "_check")


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "expr_demo"
    H = 280
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    if name not in rig.seqs:
        print("!! rig/seq/ 里没有序列 %s（现有：%s）"
              % (name, ", ".join(rig.seqs) or "无"))
        return 1
    fps = 6.0
    mp = os.path.join(ROOT, "rig", "seq", name, "meta.json")
    if os.path.exists(mp):
        import json
        fps = float(json.load(open(mp, encoding="utf-8")).get("fps", 6.0))

    # ---- 左：骨骼待机 ----
    eng_l = SkelEngine(IdleDrive(H=H, seed=7))
    eng_l.idle.poke_blink(True)

    # ---- 右：帧序列动作 ----
    eng_r = SkelEngine(IdleDrive(H=H, seed=7))
    seq = FrameSeq(name, count=len(rig.seqs[name]), fps=fps, loop=True)
    eng_r.play(seq, force=True)

    seconds = 4.0
    frames = []
    acc = 0.0
    for _ in range(int(seconds / DT)):
        eng_l.step(DT)
        eng_r.step(DT)
        acc += DT * 1000.0
        if acc >= 30.0 - 1e-6:
            acc -= 30.0
            im_l = rig.render(eng_l.nested())
            im_r = rig.render(eng_r.nested())
            sheet = Image.new("RGBA", (im_l.width * 2 + 24, im_l.height + 8),
                              (0, 0, 0, 0))
            sheet.paste(im_l, (8, 4), im_l)
            sheet.paste(im_r, (im_l.width + 16, 4), im_r)
            frames.append(sheet)

    p = os.path.join(OUT, "_seq_demo.gif")
    n = _save_gif(frames, p, frame_ms=30)
    print("帧序列 demo  %d 帧  %.2f MB  ->  %s" % (len(frames), n / 1048576, p))
    return 0


if __name__ == "__main__":
    sys.exit(main())
