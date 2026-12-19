# -*- coding: utf-8 -*-
"""整帧化第 2 步的"改前/改后"探针：量待机里到底有多少像素在动、动在哪儿。

为什么需要它：第 2 步要删掉呼吸/重心/转头/帽滞后/摆臂这些骨骼微动。
"删掉了"不能靠读代码确认，也不能靠"改后两帧一模一样"来证明 ——
那种"两组一样"恰恰是最该怀疑的结果（可能只是探针压根没在比东西）。
所以**先在改之前跑一遍存档**，量到的必须是"动得很多"，
这个数本身就是探针有效的证据；改后再跑，才能说"少了多少、少的都在哪儿"。

判据（都是逐帧的，60fps 连跑 SECONDS 秒）：
  · 眼框外变化像素  —— 站定时不该有的动静，改前应当是几千、改后应当≈0
  · 眼框内变化像素  —— 视线 + 眨眼，改前改后都应当**存在**（砍错了就看这里）
  · 姿态里被点名的非眼骨骼数 —— 微动是不是真的从源头没了

用法：
  python tools/idle_motion_ab.py save     # 改前跑一次，写 rig/_check/_idle_motion_before.json
  python tools/idle_motion_ab.py          # 改后再跑，出改前/改后并排图
"""
import json
import math
import os
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig, LAYER_BONE                     # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine         # noqa: E402
from tools.rig_showcase import _font                     # noqa: E402

RIG_DIR = os.path.join(ROOT, "rig")
CHK = os.path.join(RIG_DIR, "_check")
BEFORE = os.path.join(CHK, "_idle_motion_before.json")
STRIP_B = os.path.join(CHK, "_idle_motion_strip.png")
SHEET = os.path.join(CHK, "_idle_motion_ab.png")

H = 180
FPS = 60.0
SECONDS = 12.0
SEED = 7                      # 固定随机：两次跑的是同一串眨眼，不然没法比
A_TH = 8                      # alpha 大于这个才算"有东西"
D_TH = 8                      # 通道差大于这个才算"这个像素变了"
EYE_MARGIN = 6

# 待机里**允许**动的骨骼：只有这 4 只眼睛（烘进底图的那些一律不许再动）
EYE_BONES = frozenset(("eye_l", "eye_r", "iris_l", "iris_r"))


def eye_box(rig):
    """4 个睁眼图层在静息时的并集外接框（画布坐标），四周再放 EYE_MARGIN。

    必须是**静息**的框、不能逐帧跟着头跑 —— 要量的正是"眼框之外有没有动静"，
    框跟着动的话转头就被算成"框内"了。
    """
    ys, xs = [], []
    for ln in ("eye_l", "eye_r", "iris_l", "iris_r"):
        crop, (cx, cy) = rig.crops[ln]
        a = np.asarray(crop)[..., 3] > A_TH
        yy, xx = np.nonzero(a)
        ys += [yy.min() + cy, yy.max() + cy]
        xs += [xx.min() + cx, xx.max() + cx]
    return (int(min(xs)) - EYE_MARGIN + rig.pad_l, int(min(ys)) - EYE_MARGIN + rig.pad_t,
            int(max(xs)) + EYE_MARGIN + rig.pad_l, int(max(ys)) + EYE_MARGIN + rig.pad_t)


def sample_gaze(t):
    """脚本化的"指针"：两次跑必须给同一套输入，否则比的不是同一件事。

    周期取得和呼吸/摆动不同频，免得和 sin 驱动的微动撞成同相位。
    """
    return (math.sin(2 * math.pi * t / 5.3) * 0.85,
            math.sin(2 * math.pi * t / 8.1 + 1.1) * 0.6)


def run(rig):
    eng = SkelEngine(idle=IdleDrive(H=H, seed=SEED))
    eng.idle.enabled = True
    n = int(SECONDS * FPS)
    dt = 1.0 / FPS
    box = eye_box(rig)
    mask_out = np.ones((rig.canvas_h, rig.canvas_w), dtype=bool)
    mask_out[box[1]:box[3] + 1, box[0]:box[2] + 1] = False

    prev = None
    out = []
    render_ms = []
    bone_hits = {}
    frames = []                       # 每隔一段留一张整帧做接触表
    for i in range(n):
        t = i * dt
        gx, gy = sample_gaze(t)
        eng.idle.set_gaze(gx, gy)
        pose = eng.step(dt)
        t0 = time.perf_counter()
        im = rig.render(eng.nested())
        render_ms.append((time.perf_counter() - t0) * 1000.0)
        a = np.asarray(im)

        for k in pose:
            b, ch = k.split(".", 1)
            if b in EYE_BONES or b == "__frame":
                continue
            # 只看几何通道。表情补丁的 alpha 待机时恒写 0（= 关），那是"谁在显示"
            # 不是"什么东西在动"，算进来的话改后仍然会列出一串假的名字。
            if ch == "alpha":
                continue
            if abs(float(pose[k])) > 1e-6:
                bone_hits[b + "." + ch] = bone_hits.get(b + "." + ch, 0) + 1

        if prev is not None:
            d = np.abs(a.astype(np.int16) - prev.astype(np.int16)).max(2) > D_TH
            out.append((int(d[mask_out].sum()), int(d[~mask_out].sum())))
        prev = a
        if i % (n // 8) == 0 and len(frames) < 8:
            frames.append(Image.fromarray(a))
    ms = np.array(render_ms)
    return {
        "frames": len(out),
        "eye_box": list(box),
        "outside_mean": float(np.mean([o for o, _ in out])),
        "outside_max": int(max(o for o, _ in out)),
        "outside_p50": float(np.median([o for o, _ in out])),
        "inside_mean": float(np.mean([n_ for _, n_ in out])),
        "inside_max": int(max(n_ for _, n_ in out)),
        "non_eye_channels": bone_hits,
        "non_eye_bones": sorted({k.split(".")[0] for k in bone_hits}),
        "render_ms_p50": float(np.median(ms)),
        "render_ms_p95": float(np.percentile(ms, 95)),
        "render_ms_max": float(ms.max()),
    }, frames


def strip(frames, label):
    """8 张整帧（同一画幅、不裁）横排 + 一行标题"""
    w, h = frames[0].size
    on = [Image.new("RGB", (w, h), (30, 30, 34)) for _ in frames]
    for o, f in zip(on, frames):
        o.paste(f, (0, 0), f)
    band = Image.new("RGB", (w * len(on) + 6 * (len(on) - 1), h + 24), (14, 14, 18))
    d = ImageDraw.Draw(band)
    d.text((6, 4), label, font=_font(15), fill=(255, 240, 120))
    for i, o in enumerate(on):
        band.paste(o, (i * (w + 6), 24))
    return band


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    os.makedirs(CHK, exist_ok=True)
    rig = Rig(RIG_DIR, work_h=H, lazy_seqs=True)
    stats, frames = run(rig)

    if mode == "save":
        with open(BEFORE, "w", encoding="utf-8") as f:
            json.dump(stats, f, ensure_ascii=False, indent=1)
        strip(frames, "改前（骨骼微动还在）：t=0/1.5/3.0... s，同一输入同一随机种子") \
            .save(STRIP_B)
        print("已存改前基线 -> %s" % BEFORE)
        print(json.dumps({k: v for k, v in stats.items()
                          if k != "non_eye_channels"}, ensure_ascii=False, indent=1))
        print("被点名的非眼通道 %d 个：%s" % (len(stats["non_eye_channels"]),
                                              sorted(stats["non_eye_channels"])))
        return 0

    if not os.path.exists(BEFORE):
        raise SystemExit("!! 没有改前基线 %s —— 第 2 步的验收必须是**改之前**先跑 "
                         "`python tools/idle_motion_ab.py save`，"
                         "不然没有东西可以比。" % BEFORE)
    with open(BEFORE, encoding="utf-8") as f:
        old = json.load(f)

    print("                 改前            改后")
    for k, lab in (("outside_mean", "眼框外变化像素 均值"),
                   ("outside_p50", "眼框外变化像素 中位"),
                   ("outside_max", "眼框外变化像素 最大"),
                   ("inside_mean", "眼框内变化像素 均值"),
                   ("render_ms_p50", "单帧渲染 ms 中位"),
                   ("render_ms_p95", "单帧渲染 ms p95")):
        print("%-22s %10.3f %12.3f" % (lab, old[k], stats[k]))
    print("站定时被点名的非眼骨骼：改前 %s / 改后 %s"
          % (old["non_eye_bones"] or "（无）", stats["non_eye_bones"] or "（无）"))

    if stats["inside_max"] <= D_TH:
        raise SystemExit("!! 眼框内**一帧都不变** —— 视线和眨眼被一起砍掉了，"
                         "这不是'只留眼睛'，这是把她弄死了。")
    if stats["outside_p50"] > 20:
        raise SystemExit("!! 站定时眼框外还有 %.0f px 在动（>20）—— "
                         "微动没删干净，底图快路径会一直退回全量渲染"
                         % stats["outside_p50"])
    if stats["render_ms_p50"] >= old["render_ms_p50"]:
        raise SystemExit("!! 改后单帧渲染 %.3fms 不比改前 %.3fms 快 —— "
                         "快路径可能根本没命中，先去看覆盖率"
                         % (stats["render_ms_p50"], old["render_ms_p50"]))
    print("闸门：眼框内仍在动 / 眼框外已静 / 渲染变快 —— 全过 OK")

    if not os.path.exists(STRIP_B):
        raise SystemExit("!! 没有改前的帧条 %s —— 改前那次没存图。" % STRIP_B)
    s1 = Image.open(STRIP_B).convert("RGB")
    s2 = strip(frames, "改后（只剩眼睛）同样 8 张，同一输入同一随机种子")
    cap = ("眼框 %s ｜ 框外变化 px：改前均值 %.0f → 改后均值 %.0f ｜ "
           "框内变化 px：改前 %.0f → 改后 %.0f（视线/眨眼还在）"
           % (stats["eye_box"], old["outside_mean"], stats["outside_mean"],
              old["inside_mean"], stats["inside_mean"]))
    gap, cap_h = 8, 26
    sheet = Image.new("RGB", (max(s1.width, s2.width),
                              s1.height + s2.height + gap + cap_h), (10, 10, 13))
    sheet.paste(s1, (0, 0))
    sheet.paste(s2, (0, s1.height + gap))
    ImageDraw.Draw(sheet).text((6, s1.height + s2.height + gap + 4), cap,
                               font=_font(15), fill=(150, 255, 150))
    sheet.save(SHEET)
    print("-> %s  %dx%d" % (SHEET, sheet.width, sheet.height))
    with open(os.path.join(CHK, "_idle_motion_after.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
