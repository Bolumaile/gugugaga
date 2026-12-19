# -*- coding: utf-8 -*-
"""量化 GIF 导出本身引入的"残影"：

  1. 时间抖动：静止背景像素在帧序列里会不会自己跳色（每帧自适应调色板 + 抖色）
  2. 采样频闪：快动作在 15fps 下相邻帧的位移有多大（时域欠采样 → 眼睛里留残像）
  3. 对照组：同一条动作按 60fps 全采样、关抖色重导一份

输出：rig/_check/_anim_smooth.gif  （对照用的高质量版）
      rig/_check/_diag_gif.png     （量化证据图）

用法：python tools/diag_gif.py
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                  # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine           # noqa: E402
from core import actions_skel as A                        # noqa: E402

OUT = os.path.join(ROOT, "rig", "_check")
DT = 1 / 60.0


def font(sz):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, sz)
            except Exception:
                pass
    return ImageFont.load_default()


def bg_of(w, h):
    top = np.array((245, 243, 248), np.float32)
    bot = np.array((222, 219, 230), np.float32)
    t = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    arr = (top[None, None, :] * (1 - t) + bot[None, None, :] * t)
    return Image.fromarray(np.repeat(arr, w, axis=1).astype(np.uint8), "RGB")


def temporal_noise(path, n=80):
    """量静止区域的时间抖动 + 量化色阶跳变"""
    im = Image.open(path)
    stack = []
    for i in range(min(n, im.n_frames)):
        im.seek(i)
        stack.append(np.asarray(im.convert("RGB")).astype(np.int16))
    S = np.stack(stack)                       # (n, H, W, 3)
    std = S.std(axis=0).mean(axis=2)          # (H, W)
    H, W = std.shape
    # 角色不会碰到的四个角
    corners = np.concatenate([std[0:24, 0:24].ravel(), std[0:24, -24:].ravel(),
                              std[-24:, 0:24].ravel(), std[-24:, -24:].ravel()])
    rng = (S.max(axis=0) - S.min(axis=0)).max(axis=2)      # (H, W) 时间极差
    return dict(shape=(W, H), all=float(std.mean()), peak=float(std.max()),
                corner_mean=float(corners.mean()), corner_peak=float(corners.max()),
                jitter1_12=float(((rng > 0) & (rng <= 12)).mean()),
                jitter_over12=float((rng > 12).mean()))


def sample_jump(frames_rgba):
    """相邻采样帧之间"角色"的平均像素位移（时域欠采样指标）"""
    out = []
    for a, b in zip(frames_rgba[:-1], frames_rgba[1:]):
        Aa = np.asarray(a)[..., 3] > 32
        Bb = np.asarray(b)[..., 3] > 32
        ya, xa = np.nonzero(Aa)
        yb, xb = np.nonzero(Bb)
        if len(xa) == 0 or len(xb) == 0:
            out.append(0.0)
            continue
        out.append(abs(xa.mean() - xb.mean()) + abs(ya.mean() - yb.mean()))
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    H = 300
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    bg = bg_of(rig.canvas_w, rig.canvas_h)

    acts = [("挥手", A.wave_loop), ("惊讶", A.emote_surprised), ("转一圈", A.click_body_spin)]
    rows = []

    for label, fn in acts:
        eng = SkelEngine(IdleDrive(H=H, seed=3))
        eng.play(fn(), force=True)
        n = int((eng.action.duration + 0.4) / DT)
        allf, coarse = [], []
        for i in range(n):
            eng.step(DT)
            f = rig.render(eng.nested())
            allf.append(f)
            if i % 4 == 0:                     # 与 rig_showcase 相同的采样
                coarse.append(f)
        j60 = sample_jump(allf)
        j15 = sample_jump(coarse)
        rows.append((label, np.mean(j15), np.max(j15), np.mean(j60), np.max(j60), len(coarse)))

    # 60fps 无抖色高质量对照（挥手 + 惊讶）
    sm = []
    for label, fn in acts[:2]:
        eng = SkelEngine(IdleDrive(H=H, seed=3))
        eng.play(fn(), force=True)
        for i in range(int((eng.action.duration + 0.3) / DT)):
            eng.step(DT)
            t = bg.copy()
            t.paste(rig.render(eng.nested()), (0, 0), rig.render(eng.nested()))
            sm.append(t.convert("P", palette=Image.ADAPTIVE, colors=255,
                                dither=Image.NONE))
    p_smooth = os.path.join(OUT, "_anim_smooth.gif")
    sm[0].save(p_smooth, save_all=True, append_images=sm[1:],
               duration=17, loop=0, optimize=False, disposal=1)

    old = os.path.join(OUT, "_anim_actions.gif")
    t_old = temporal_noise(old)
    t_new = temporal_noise(p_smooth)

    # ---- 证据图 ----
    f = font(17)
    lines = [
        "一、时域欠采样（每 4 帧取 1 帧 = 15fps）—— 相邻采样帧里角色的平均像素位移",
        "   动作        15fps 均/峰 px        60fps 均/峰 px        倍数",
    ]
    for label, m1, p1, m2, p2, n in rows:
        lines.append("   %-8s  %6.2f / %6.2f      %6.2f / %6.2f      %5.1fx"
                     % (label, m1, p1, m2, p2, (m1 / m2) if m2 else 0))
    lines += [
        "",
        "二、导出文件的时间抖动（静止区域像素自己跳色 = 看片时的\"残影/脏影\"）",
        "                                旧 _anim_actions.gif     新 _anim_smooth.gif",
        "   时间标准差 全图均值            %8.3f              %8.3f" % (t_old["all"], t_new["all"]),
        "   时间标准差 四角静止区          %8.3f              %8.3f" % (t_old["corner_mean"], t_new["corner_mean"]),
        "   色阶跳变 1~12 的像素占比       %8.3f              %8.3f" % (t_old["jitter1_12"], t_new["jitter1_12"]),
        "   色阶跳变 >12  的像素占比       %8.3f              %8.3f" % (t_old["jitter_over12"], t_new["jitter_over12"]),
        "   （旧：128 色 + Floyd 抖色 + optimize   新：255 色 + 不抖色 + 全帧 60fps）",
    ]
    W, Hh = 1180, 26 * len(lines) + 24
    sh = Image.new("RGB", (W, Hh), (252, 252, 255))
    d = ImageDraw.Draw(sh)
    for i, ln in enumerate(lines):
        col = (20, 20, 30)
        if ln.strip().startswith(("一、", "二、")):
            col = (150, 30, 30)
        d.text((12, 12 + i * 26), ln, font=f, fill=col)
    png = os.path.join(OUT, "_diag_gif.png")
    sh.save(png)

    print("时域欠采样:")
    for label, m1, p1, m2, p2, n in rows:
        print("   %-8s 15fps %.2f/%.2f px   60fps %.2f/%.2f px  -> %.1fx"
              % (label, m1, p1, m2, p2, (m1 / m2) if m2 else 0))
    print("旧 gif 时间抖动:", {k: round(v, 4) if isinstance(v, float) else v
                              for k, v in t_old.items()})
    print("新 gif 时间抖动:", {k: round(v, 4) if isinstance(v, float) else v
                              for k, v in t_new.items()})
    print("->", png)
    print("->", p_smooth, "%.2f MB" % (os.path.getsize(p_smooth) / 1048576))
    return png


if __name__ == "__main__":
    main()
