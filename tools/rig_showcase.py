# -*- coding: utf-8 -*-
"""骨骼版成果预览：导出待机 GIF、动作 GIF、动作总览图。

为什么要有这个工具：
  骨骼动画的**静态截帧**看不出好坏（呼吸差 2px、眨眼 5 帧），
  所以必须导出动图看连贯性；而"哪个动作长什么样"用总览图一次看完最省事。

输出到 rig/_check/：
  _anim_idle.gif    待机 4.5s（呼吸 + 眨眼 + 视线跟随）
  _anim_actions.gif 8 个代表动作的连播
  _anim_sheet.png   菜单里所有动作的关键帧总览（带中文标签）

用法：
  python tools/rig_showcase.py                # 全部
  python tools/rig_showcase.py idle           # 只导待机
  python tools/rig_showcase.py sheet 420      # 总览图，角色高 420px
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                   # noqa: E402
from core.anim import Priority                             # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine           # noqa: E402
from core import actions_skel as A                         # noqa: E402

RIG_DIR = os.path.join(ROOT, "rig")
OUT = os.path.join(RIG_DIR, "_check")
DT = 1 / 60.0

BG_TOP = (245, 243, 248)
BG_BOT = (222, 219, 230)


def desktop_bg(w, h):
    """做个像桌面的浅色渐变背景：透明底在播放器里会变黑，很难看"""
    top = np.array(BG_TOP, dtype=np.float32)
    bot = np.array(BG_BOT, dtype=np.float32)
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    arr = (top[None, None, :] * (1 - t) + bot[None, None, :] * t)
    arr = np.repeat(arr, w, axis=1).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def _font(size):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'msyhbd.ttc'),
              os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _save_gif(frames, path, frame_ms=30, hold_last=0):
    """RGBA 帧 -> 带背景的 GIF。

    ★★ 两个坑（都在这里踩过，改之前先读）：

    1. **采样率必须等于 GIF 的帧间隔**。原来按"每 4 个引擎步取 1 帧"= 15fps，
       手臂一个挥动动作每显示帧要跳 4 度多、像素位移 2~10px；放起来眼睛会把
       前一帧的位置一起留着 —— 看起来就是"残影"。现在按**模拟时间每
       frame_ms 毫秒出一帧**（30ms ≈ 33fps），并让 GIF 的 duration 正好等于
       frame_ms，既不打滑也不会时间加速。
       （GIF 的 duration 只能按 10ms 量化，所以 frame_ms 取 10 的倍数才精确。）

    2. **不要开 Floyd-Steinberg 抖动**。128 色 + 抖色会让渐变背景和毛绒质感
       出现随时间跳动的噪点，看着也像"脏影"，而且文件大一倍。实测关掉抖动后
       静止区域的时间抖动从 0.0185 灰阶降到 0.008，肉眼干净很多。
    """
    w, h = frames[0].size
    base = desktop_bg(w, h)
    bg_frames = []
    for f in frames:
        im = base.copy()
        im.paste(f, (0, 0), f)
        bg_frames.append(im.convert("P", palette=Image.ADAPTIVE,
                                    colors=128, dither=Image.NONE))
    if hold_last:
        bg_frames += [bg_frames[-1]] * hold_last
    bg_frames[0].save(path, save_all=True, append_images=bg_frames[1:],
                      duration=frame_ms, loop=0, optimize=True,
                      disposal=2)
    return os.path.getsize(path)


def _run(engine, rig, seconds, frame_ms=30, hook=None):
    """按**模拟时间**每 frame_ms 毫秒出一帧，保证 GIF 播放速度 = 真实速度。

    用累加而不是 `i % k`：60fps 的引擎步长是 16.67ms，30ms 不是它的整数倍，
    取模会在每帧引入至多 16ms 的抖动（播放起来忽快忽慢）。
    hook(i, t) 每步调用一次，用来推进外部驱动（比如让视线走 8 字）。
    """
    frames = []
    acc = 0.0
    step_ms = DT * 1000.0
    for i in range(int(seconds / DT)):
        if hook is not None:
            hook(i, i * DT)
        engine.step(DT)
        acc += step_ms
        if acc >= frame_ms - 1e-6:
            acc -= frame_ms
            frames.append(rig.render(engine.nested()))
    return frames


# ================================================================ 待机 GIF
def make_idle(H=280):
    rig = Rig(RIG_DIR, work_h=H)
    eng = SkelEngine(IdleDrive(H=H, seed=7))
    eng.idle.poke_blink(True)          # 开局先眨一次，一眼就知道是活的

    def hook(i, t):
        u = t / 4.5
        # 让视线走个 8 字，好看出"追视"这件事
        eng.idle.set_gaze(np.sin(2 * np.pi * u * 0.8) * 0.85,
                          np.sin(2 * np.pi * u * 0.5 + 1.0) * 0.35)

    frames = _run(eng, rig, 4.5, frame_ms=30, hook=hook)
    p = os.path.join(OUT, "_anim_idle.gif")
    n = _save_gif(frames, p, frame_ms=30)
    print(f"待机 GIF  {len(frames)} 帧  {n/1024/1024:.2f} MB  ->  {p}")
    return p


# ================================================================ 动作 GIF
# ★ 用菜单里**真实生效**的动作（"挥手"和"蹦跳"已换成 AI 帧序列版），
#   否则连播图和玩家看到的不一致。
SHOW = [
    ("摸头", A.click_head_pat),
    ("开心", A.emote_happy),
    ("害羞", A.emote_shy),
    ("惊讶", A.emote_surprised),
    ("生气", A.emote_angry),
    ("伸懒腰", A.stretch),
    ("挥手", A.wave_video),
    ("蹦跳", A.jump_video),
    ("帽子抬起", A.hat_lift),
]


def make_actions(H=220):
    rig = Rig(RIG_DIR, work_h=H)
    frames = []
    for label, fn in SHOW:
        eng = SkelEngine(IdleDrive(H=H, seed=3))
        eng.play(fn(), force=True)
        a = eng.action
        dur = a.duration + 0.35
        # 动作本身 + 回落到静息都渲染（回落段能看到跟随滞后的尾巴）
        frames += _run(eng, rig, dur, frame_ms=30)
        # 动作之间停 0.3s 静息，便于分辨
        eng.stop_action()
        frames += _run(eng, rig, 0.3, frame_ms=30)
        print(f"  · {label}")
    p = os.path.join(OUT, "_anim_actions.gif")
    n = _save_gif(frames, p, frame_ms=30, hold_last=4)
    print(f"动作 GIF  {len(frames)} 帧  {n/1024/1024:.2f} MB  ->  {p}")
    return p


# ================================================================ 总览图
def make_sheet(H=300, cols=7):
    rig = Rig(RIG_DIR, work_h=H)
    entries = []
    for grp, tag in ((A.MENU_POSE, "动作"), (A.MENU_FACE, "表情"),
                     (A.MENU_EGG, "彩蛋")):
        for label, fn in grp:
            entries.append((f"{tag}·{label}", fn))
    for label, fn in [("交互·拖拽", A.drag_lifted),
                      ("交互·落地", A.drop_land),
                      ("交互·慌张", A.rapid_panic)]:
        entries.append((label, fn))

    tiles = []
    for label, fn in entries:
        eng = SkelEngine(IdleDrive(H=H, seed=1))
        eng.play(fn(), force=True)
        act = eng.action
        # 取"最有戏"的一帧：全程里偏离静息最远的那帧
        best, best_d, best_pose = None, -1.0, None
        for i in range(int(act.duration / DT) + 2):
            eng.step(DT)
            # ⚠ FrameSeq 动作（整帧序列）会把 __frame.seq 塞成**字符串**，
            #   abs() 直接 TypeError。只累加数值通道。
            d = sum(abs(v) for v in eng.pose.values()
                    if isinstance(v, (int, float)))
            if d > best_d:
                best_d = d
                best_pose = dict(eng.pose)
        im = rig.render(_nested(best_pose))
        tiles.append((label, im))
        print(f"  · {label}")

    tw, th = rig.canvas_w, rig.canvas_h
    pad, lab_h = 6, 30
    rows = (len(tiles) + cols - 1) // cols
    W = cols * (tw + pad) + pad
    Hh = rows * (th + pad + lab_h) + pad
    sheet = desktop_bg(W, Hh)
    d = ImageDraw.Draw(sheet)
    f = _font(17)
    for i, (label, im) in enumerate(tiles):
        r, c = divmod(i, cols)
        x = pad + c * (tw + pad)
        y = pad + r * (th + pad + lab_h)
        sheet.paste(im, (x, y + lab_h), im)
        d.text((x + 2, y + 4), label, font=f, fill=(60, 54, 70))
    p = os.path.join(OUT, "_anim_sheet.png")
    sheet.save(p)
    print(f"总览图  {len(tiles)} 个动作  {sheet.size}  ->  {p}")
    return p


def _nested(flat):
    out = {}
    for k, v in flat.items():
        b, ch = k.split(".", 1)
        out.setdefault(b, {})[ch] = v
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("all", "idle"):
        make_idle()
    if what in ("all", "actions"):
        make_actions()
    if what in ("all", "sheet"):
        make_sheet(int(sys.argv[2]) if len(sys.argv) > 2 else 300)


if __name__ == "__main__":
    main()
