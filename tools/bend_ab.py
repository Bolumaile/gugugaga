# -*- coding: utf-8 -*-
"""同一个动作，bend=0（刚性旋转）vs bend=默认（根部锚定弯曲）并排对照。

专治"归因"：把动作库里现成的动作（默认挥手/拍手/伸懒腰…）拿同一套关键帧
渲染两遍，只有弯曲开关不同，其余逐帧完全一致。左边手臂会脱开身体、右边不会。

用法：
  python tools/bend_ab.py [动作名] [H]
  动作名默认 wave_loop；可用 --list 列出候选
"""
import sys

from PIL import Image, ImageDraw

import os
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
from core.rig import Rig                                    # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine            # noqa: E402
from core import actions_skel as A                          # noqa: E402
from tools.rig_showcase import _save_gif, desktop_bg, _font  # noqa: E402

ROOT = _ROOT
ARMS = ("arm_l", "arm_r")


def strip_bend(pose):
    """把姿态里手臂的 bend 强制成 0（= 旧行为）"""
    p = {}
    for k, v in pose.items():
        if k in ARMS and isinstance(v, dict):
            v = dict(v)
            v["bend"] = 0.0
        p[k] = v
    return p


def main():
    name = "wave_loop"
    H = 340
    if len(sys.argv) > 1 and sys.argv[1] != "--list":
        name = sys.argv[1]
    if len(sys.argv) > 2:
        H = int(sys.argv[2])

    cand = [(lbl, fn) for lbl, fn in A.MENU_POSE]
    if name == "--list":
        for lbl, fn in cand:
            print("  %-16s %s" % (fn.__name__, lbl))
        return 0
    act = getattr(A, name, None)
    if act is None:
        act = dict((fn.__name__, fn) for _, fn in cand).get(name)
    if act is None:
        print("!! 找不到动作 %s，用 --list 看候选" % name)
        return 1

    rig = Rig(ROOT + r"\rig", work_h=H)
    DT = 1.0 / 60.0
    MS = 30.0

    frames = []
    poses = []
    eng = SkelEngine(IdleDrive(H=H, seed=7))
    eng.play(act(), force=True)
    t = 0.0
    acc = 0.0
    # 先预热 0.3s，再按 30ms 采样
    for _ in range(18):
        eng.step(DT)
    while t < 2.2:
        eng.step(DT)
        t += DT
        acc += MS
        if acc >= MS - 1e-9:
            acc -= MS
            poses.append(eng.nested())

    arm_rot = 0.0
    for p in poses:
        left = rig.render(strip_bend(p))
        right = rig.render(p)
        ar = (p.get("arm_r") or {})
        arm_rot = max(arm_rot, abs(float(ar.get("rot", 0.0))))
        lb = desktop_bg(left.width, left.height)
        lb.paste(left, (0, 0), left)
        rb = desktop_bg(right.width, right.height)
        rb.paste(right, (0, 0), right)
        sh = Image.new("RGBA", (left.width * 2 + 16, left.height), (0, 0, 0, 0))
        sh.paste(lb, (0, 0))
        sh.paste(rb, (left.width + 16, 0))
        d = ImageDraw.Draw(sh)
        f = _font(15)
        d.text((8, 4), "bend=0 刚性旋转（旧）", font=f, fill=(60, 60, 60))
        d.text((left.width + 24, 4), "bend=默认 根部锚定弯曲", font=f,
               fill=(60, 60, 60))
        frames.append(sh)

    out = ROOT + r"\rig\_check\_bend_ab_%s.gif" % name
    n = _save_gif(frames, out, frame_ms=int(MS))
    print("动作 %s  采样 %d 帧  臂最大摆角 %.1f°" % (name, len(frames), arm_rot))
    print("对照 GIF -> %s  (%.2f MB)" % (out, n / 1048576.0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
