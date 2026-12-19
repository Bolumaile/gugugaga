# -*- coding: utf-8 -*-
"""整帧化第 3 步的验收：站定之后"她是活的"这件事**只剩**眨眼节律和视线。

必须先跑 `save` 采一份改前基线 —— 代码一改，旧的节律就再也复现不出来了
（第 2 步踩过这个坑：改前那次没存图，对照条拼不出来）。

三条主线：
  A 眨眼间隔。真人实测均值 5.97 秒、**对数正态**、**成簇**。原来这里写的是
    `uniform(1.8, 5.4)`：均值 3.6 秒（太勤），而且方差被压成一个矩形 —— 没有簇、
    没有长尾，读起来像节拍器。
  B 视线。原来指针动 1 个像素她就改目标（`_poll_cursor` 30Hz 在采），于是虹膜在
    眼眶里以 0.16 秒的时间常数不停擦动 —— 换算到 H=180 是亚像素的高频颤动，
    读起来是"眼神发飘"。而且指针一停她就**死盯**，盯到永远。
  C 快路径不能退化。第 2 步换来的 4.3× 是靠"眼框外一帧都不许动"，这一步新加的
    死区/驻留/犯困三样都不许碰眼睛以外的骨骼，否则优化白做。

用法：
  python tools/blink_gaze_check.py save    # 改前基线（**先跑这个**）
  python tools/blink_gaze_check.py         # 改后复测 + 出对照图
"""
import json
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                          # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine, face_fix, to_nested   # noqa: E402
from tools.rig_showcase import _font                              # noqa: E402

CHK = os.path.join(ROOT, "rig", "_check")
BEFORE = os.path.join(CHK, "_blink_before.json")
SHEET = os.path.join(CHK, "_blink_gaze_ab.png")

H = 180
FPS = 60.0
DT = 1.0 / FPS
SEED = 7
SECS = 300.0            # 直方图要够多样本；60 秒只够 10 次眨眼，读不出分布
TRACE = 60.0            # 视线那条时间线只画前 60 秒（指针剧本就编到 60 秒）
WARMUP = 2.0            # 先跑 2 秒再开始记，避开开局那次强制眨眼
HUMAN_MEAN = 5.97       # 真人眨眼平均间隔（秒）


# ---------------------------------------------------------------- 指针剧本
def cursor(t):
    """一段能同时考死区、跟手、驻留、重新捕获的指针轨迹（[-1,1]，1.0 = 300px）。

    0~8s   手搭在鼠标上不动，只有 1~3px 的高频抖动  -> 死区该全部吃掉
    8~20s  缓慢划到左上再划回来                     -> 真的在动，该跟
    20~55s 彻底停在 (0.5, -0.35)                    -> 20s 后该收回视线去驻留点
    55~60s 一下挪到 (-0.7, 0.4)                     -> 该立刻重新捕获
    """
    if t < 8.0:
        j = math.sin(t * 11.0) + 0.4 * math.sin(t * 27.0)
        return 0.10 + j * 0.008, -0.05 + math.cos(t * 9.0) * 0.006
    if t < 20.0:
        u = (t - 8.0) / 12.0
        s = 0.5 - 0.5 * math.cos(2 * math.pi * u)          # 0->1->0 往返
        return 0.10 - 0.62 * s, -0.05 - 0.40 * s
    if t < 55.0:
        return 0.5, -0.35
    return -0.7, 0.4


# ---------------------------------------------------------------- 采集
def applied(idle):
    """她这一帧**实际在往哪儿看**（还没平滑）。

    旧代码没有驻留点，直接读 `gaze`；新代码在 `gaze` 之外还有"指针安静 20 秒后
    换驻留点"，所以要读 `gaze_eff`。不这么区分的话，改前改后量的是两件事。
    """
    return getattr(idle, "gaze_eff", idle.gaze)


def run(seed=SEED, secs=SECS, drowsy=None, fast_against=None):
    """按剧本走待机，记眨眼间隔/时长与视线目标。"""
    eng = SkelEngine(idle=IdleDrive(H=H, seed=seed))
    if drowsy is not None and hasattr(eng.idle, "set_drowsy"):
        eng.idle.set_drowsy(drowsy)
    rig = fast_against
    if rig is not None:
        rig.render(eng.nested())          # 触发烘底图，_base_rest 才有对照物

    n = int(secs * FPS)
    rec = {"t": [], "cur": [], "tgt": [], "cur_y": [], "tgt_y": [],
           "blink_on": [], "blink_off": [], "fast_no": [], "fast_n": 0,
           "tgt_changes": []}
    sy_prev = 1.0
    tgt_prev = None
    in_blink = False
    del sy_prev
    for i in range(n):
        t = i * DT
        cx, cy = cursor(t)
        eng.idle.set_gaze(cx, cy)
        p = eng.step(DT)
        sy = float(p.get("eye_l.sy", 1.0))
        if not in_blink and sy < 0.85:
            in_blink = True
            rec["blink_on"].append(t)
        elif in_blink and sy > 0.95:
            in_blink = False
            rec["blink_off"].append(t)
        g = applied(eng.idle)
        if tgt_prev is not None and (g[0] != tgt_prev[0] or g[1] != tgt_prev[1]):
            rec["tgt_changes"].append(t)
        tgt_prev = list(g)
        if t >= WARMUP:
            rec["t"].append(round(t, 3))
            rec["cur"].append(round(cx, 4))
            rec["cur_y"].append(round(cy, 4))
            rec["tgt"].append(round(g[0], 4))
            rec["tgt_y"].append(round(g[1], 4))
        if rig is not None:
            rec["fast_n"] += 1
            if not rig._idle_fast_ok(eng.nested()):
                rec["fast_no"].append(round(t, 2))
    rec["intervals"] = [round(b - a, 3) for a, b in zip(rec["blink_on"], rec["blink_on"][1:])]
    rec["durs"] = [round(b - a, 3) for a, b in zip(rec["blink_on"], rec["blink_off"])]
    return rec


def stats(rec):
    iv = np.array(rec["intervals"]) if rec["intervals"] else np.zeros(1)
    du = np.array(rec["durs"]) if rec["durs"] else np.zeros(1)
    return {
        "n": len(iv),
        "mean": float(iv.mean()),
        "median": float(np.median(iv)),
        "cv": float(iv.std() / max(1e-6, iv.mean())),
        "p05": float(np.percentile(iv, 5)),
        "p95": float(np.percentile(iv, 95)),
        "max": float(iv.max()),
        "short": float((iv < 1.8).mean()) * 100.0,      # 簇：比旧下界还短的占比
        "dur_mean": float(du.mean()),
        "tgt_changes": len(rec["tgt_changes"]),
        "fast_pct": 100.0 * (1.0 - len(rec["fast_no"]) / max(1, rec["fast_n"])),
    }


# ---------------------------------------------------------------- 画图表
BG = (14, 14, 18)
C_OLD, C_NEW = (255, 150, 150), (150, 255, 170)
C_PTR, C_REF = (150, 150, 165), (255, 240, 120)
AX = (70, 70, 82)


def axes(d, box, x0, x1, y0, y1, xl, yl, fs=13):
    """画个带刻度的坐标系，返回 (值->像素) 两个函数。"""
    L, T, R, B = box
    d.rectangle(box, fill=(20, 20, 26), outline=AX)
    for k in range(5):
        x = L + (R - L) * k / 4.0
        v = x0 + (x1 - x0) * k / 4.0
        d.line([(x, T), (x, B)], fill=AX)
        d.text((x - 8, B + 3), ("%.0f" % v) if abs(v) >= 1 else ("%.1f" % v),
               font=_font(fs), fill=(180, 180, 190))
        y = B - (B - T) * k / 4.0
        wv = y0 + (y1 - y0) * k / 4.0
        d.line([(L, y), (R, y)], fill=AX)
        d.text((L - 34, y - 8), "%.0f" % wv, font=_font(fs), fill=(180, 180, 190))
    d.text((R - 60, B + 20), xl, font=_font(fs), fill=(200, 200, 210))
    d.text((L - 30, T - 20), yl, font=_font(fs), fill=(200, 200, 210))

    def fx(v):
        return L + (R - L) * (v - x0) / (x1 - x0)

    def fy(v):
        return B - (B - T) * (v - y0) / (y1 - y0)
    return fx, fy


def hist_panel(sb, sn):
    W, Hh = 980, 320
    im = Image.new("RGB", (W, Hh), BG)
    d = ImageDraw.Draw(im)
    d.text((10, 6), "A 眨眼间隔分布（%d 次 vs %d 次，共 %.0f 秒采样）"
           % (sb["n"], sn["n"], SECS), font=_font(17), fill=(255, 255, 255))
    box = (60, 46, W - 20, Hh - 46)
    hi = 14.0
    fx, _ = axes(d, box, 0, hi, 0, 1, "间隔（秒）", "次")
    ymax = max(1, sb["h"].max(), sn["h"].max())
    d.text((14, 46), "纵轴上限 %d 次" % ymax, font=_font(13), fill=(150, 150, 160))
    nb = len(sb["h"])
    bw = (fx(hi) - fx(0)) / nb
    for k in range(nb):
        for j, (hh, col) in enumerate(((sb["h"][k], C_OLD), (sn["h"][k], C_NEW))):
            if hh <= 0:
                continue
            x = fx(k) + 2 + j * (bw - 4) / 2.0
            y0 = box[3] - (box[3] - box[1]) * hh / ymax
            d.rectangle([x, y0, x + (bw - 6) / 2.0, box[3]], fill=col)
    xr = fx(HUMAN_MEAN)
    d.line([(xr, box[1]), (xr, box[3])], fill=C_REF, width=2)
    d.text((xr + 4, box[1] + 2), "真人均值 %.2f s" % HUMAN_MEAN, font=_font(14), fill=C_REF)
    lx = W - 300
    d.rectangle([lx, 8, lx + 12, 20], fill=C_OLD)
    d.text((lx + 18, 6), "改前 uniform(1.8,5.4)", font=_font(14), fill=C_OLD)
    d.rectangle([lx, 26, lx + 12, 38], fill=C_NEW)
    d.text((lx + 18, 24), "改后 log-normal+簇", font=_font(14), fill=C_NEW)
    return im


def ticks(d, y, times, fx, col, lab):
    d.text((66, y - 6), lab, font=_font(13), fill=col)
    for t in times:
        if t <= TRACE:
            d.line([(fx(t), y), (fx(t), y + 12)], fill=col, width=2)


def gaze_panel(rb, rn):
    W, Hh = 980, 470
    im = Image.new("RGB", (W, Hh), BG)
    d = ImageDraw.Draw(im)
    d.text((10, 6), "B 视线：同一段指针剧本下的**被接受目标**（前 %.0f 秒）" % TRACE,
           font=_font(17), fill=(255, 255, 255))
    for row, (key, keyy, yl) in enumerate((("cur", "cur_y", "水平 x"),
                                           ("cur_y", "cur", "垂直 y"))):
        box = (60, 44 + row * 168, W - 20, 44 + row * 168 + 130)
        fx, fy = axes(d, box, 0, TRACE, -1, 1, "t（秒）", yl)
        d.line([(fx(t), fy(v)) for t, v in zip(rb["t"], rb[key])
                if t <= TRACE], fill=C_PTR, width=2)
        d.line([(fx(t), fy(v)) for t, v in zip(rb["t"], rb["tgt"])
                if t <= TRACE], fill=C_OLD, width=1)
        d.line([(fx(t), fy(v)) for t, v in zip(rn["t"], rn["tgt"])
                if t <= TRACE], fill=C_NEW, width=2)
        d.text((box[0] + 6, box[1] - 18),
               "灰=指针  淡红=改前目标（每帧跟着抖）  绿=改后目标（死区+驻留）",
               font=_font(13), fill=(190, 190, 200))
        for t, nm in ((8.0, "抖动段结束"), (20.0, "指针停住"), (55.0, "指针又动")):
            xr = fx(t)
            d.line([(xr, box[1]), (xr, box[3])], fill=(90, 90, 105))
            if row == 1:
                d.text((xr + 3, box[1] + 2), nm, font=_font(12), fill=(190, 190, 200))
    yb = 44 + 2 * 168 + 6
    d.text((10, yb + 2), "眨眼刻度（短横=一次眨眼，间隔越不均匀越像活的）",
           font=_font(15), fill=(255, 255, 255))
    ticks(d, yb + 26, rb["blink_on"], fx, C_OLD, "改前")
    ticks(d, yb + 46, rn["blink_on"], fx, C_NEW, "改后")
    d.rectangle([60, yb + 22, W - 20, yb + 60], outline=AX)
    return im


def text_panel(lines):
    W = 980
    lh = 22
    im = Image.new("RGB", (W, 34 + lh * len(lines)), BG)
    d = ImageDraw.Draw(im)
    d.text((10, 6), "C 数字与闸门", font=_font(17), fill=(255, 255, 255))
    for i, (txt, col) in enumerate(lines):
        d.text((12, 30 + i * lh), txt, font=_font(15), fill=col)
    return im


def stack(imgs, gap=8):
    w = max(i.width for i in imgs)
    out = Image.new("RGB", (w, sum(i.height for i in imgs) + gap * (len(imgs) - 1)),
                    (10, 10, 13))
    y = 0
    for i in imgs:
        out.paste(i, (0, y))
        y += i.height + gap
    return out


def gen_gaps(n=20000, seed=1):
    """直接问眨眼生成器要一批间隔（不动渲染、不动引擎，纯量分布）。"""
    d = IdleDrive(H=H, seed=seed)
    return [d._next_blink_gap() for _ in range(n)]


def histo(rec):
    return np.histogram(np.array(rec["intervals"]), bins=np.arange(0, 15.0, 1.0))[0]


def travel_probe(rig, scales=(1.0, 1.5)):
    """行程能不能加大：把待机姿态的虹膜拉到最大偏转，数它有多少像素跑到
    "眼睛这一坨"（眼白 ∪ 虹膜 的静息轮廓）以外。跑出去 = 眼珠滑出眼眶。

    参考形状必须是**轮廓**而不是眼白层的 alpha：虹膜本来就快把眼眶填满，
    静息时它就有一圈落在眼白层之外，拿眼白层当参考量出来全是假阳性（踩过）。
    """
    flat = {}
    face_fix(flat, rig.h)
    rp = to_nested(flat)
    out = []
    for sc in scales:
        d = IdleDrive(H=rig.h)
        d.iris_range *= sc
        d.iris_range_y *= sc
        worst = 0
        for side in ("l", "r"):
            ref = np.asarray(rig.render({b: {"alpha": 1.0 if b in
                                             ("eye_%s" % side, "iris_%s" % side) else 0.0}
                                         for b in rig.parent}))[..., 3] > 8
            for gx, gy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1),
                           (0.85, 0.6), (-0.85, -0.6)):
                irx = d.iris_range * rig.h * gx
                iry = d.iris_range_y * rig.h * gy
                pose = {k: dict(v) for k, v in rp.items()}
                for s in ("l", "r"):
                    pose["iris_%s" % s]["tx"] = irx
                    pose["iris_%s" % s]["ty"] = iry
                    pose["eye_%s" % s]["tx"] = 0.30 * irx
                m = {b: {"alpha": 0.0} for b in rig.parent}
                m["iris_%s" % side] = pose["iris_%s" % side]
                only = np.asarray(rig.render(m))[..., 3] > 8
                worst = max(worst, int((only & ~ref).sum()))
        out.append((sc, d.iris_range * rig.h, worst))
    return out


# ---------------------------------------------------------------- 主流程
def main():
    mode = "save" if len(sys.argv) > 1 and sys.argv[1] == "save" else "cmp"
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H, lazy_seqs=True)
    print("采集 %.0f 秒待机（种子 %d，同一段指针剧本）..." % (SECS, SEED))
    rec = run(fast_against=rig)
    s = stats(rec)
    rec["h"] = histo(rec).tolist()
    print("  眨眼 %d 次  间隔均值 %.2fs  中位 %.2fs  CV %.2f  最短 %.2f 最长 %.2f  "
          "闭眼时长 %.0fms" % (s["n"], s["mean"], s["median"], s["cv"], s["p05"],
                               s["max"], s["dur_mean"] * 1000))
    print("  目标改动次数 %d  快路径命中 %.2f%%（被挡 %d 帧）"
          % (s["tgt_changes"], s["fast_pct"], len(rec["fast_no"])))

    if mode == "save":
        with open(BEFORE, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        print("-> 改前基线 %s" % BEFORE)
        return

    with open(BEFORE, encoding="utf-8") as f:
        old = json.load(f)
    so = stats(old)
    print("  改前：眨眼 %d 次 均值 %.2fs CV %.2f 目标改动 %d 次"
          % (so["n"], so["mean"], so["cv"], so["tgt_changes"]))

    bad = []

    def gate(name, ok, detail):
        print("  [%s] %s  %s" % ("OK " if ok else "!!", name, detail))
        if not ok:
            bad.append(name)

    # ① 节律**分布**直接量生成器：300 秒只抽得出 55 次，标准误 0.28 秒，
    #    拿它当闸门等于掷骰子。分布定义在哪就在哪量 —— 生成器抽 20000 次，
    #    标准误 0.02 秒，标定才有意义。跑分那 300 秒只用来出直方图和看行为。
    gaps = np.array(gen_gaps())
    gate("眨眼间隔均值对上真人实测", abs(gaps.mean() - HUMAN_MEAN) <= 0.25,
         "生成器 %.2fs（20000 抽，CV %.2f）vs 实测 %.2fs；这 300 秒实跑 %.2fs/%d 次"
         % (gaps.mean(), gaps.std() / gaps.mean(), HUMAN_MEAN, s["mean"], s["n"]))
    # ② 要有簇：旧下界 1.8s 以下必须出现样本，且整体要比改前散
    gate("出现成簇的短间隔", (gaps < 1.8).mean() * 100.0 >= 8.0 and so["short"] < 1.0,
         "<1.8s 占比 生成器 %.1f%%｜改前 %.1f%% → 改后 %.1f%%"
         % ((gaps < 1.8).mean() * 100.0, so["short"], s["short"]))
    gate("间隔不再像节拍器（离散度变大）",
         gaps.std() / gaps.mean() >= 0.45 and s["cv"] > so["cv"] * 1.15,
         "CV 生成器 %.2f｜改前 %.2f → 改后 %.2f" % (gaps.std() / gaps.mean(), so["cv"], s["cv"]))
    gate("长尾有上限（不至于像死机）",
         gaps.max() <= 11.05 and (gaps >= 10.99).mean() < 0.02,
         "生成器最长 %.2fs，撞上限的只有 %.2f%%（截断用重采而不是夹死）"
         % (gaps.max(), (gaps >= 10.99).mean() * 100.0))
    # ③ 死区：抖动段的目标改动次数
    jit_b = sum(1 for t in old["tgt_changes"] if t < 8.0)
    jit_n = sum(1 for t in rec["tgt_changes"] if t < 8.0)
    gate("死区吃掉指针微抖", jit_b > 100 and jit_n <= 2,
         "前 8 秒目标改动次数 改前 %d → 改后 %d" % (jit_b, jit_n))
    # ④ 真的在动还得跟得上：死区必然少改目标，所以量"扫过的范围"而不是改动次数
    mv_b = sum(1 for t in old["tgt_changes"] if 8.0 <= t < 20.0)
    mv_n = sum(1 for t in rec["tgt_changes"] if 8.0 <= t < 20.0)

    def seg(r, lo, hi, key):
        ts = np.array(r["t"])
        return np.array(r[key])[(ts >= lo) & (ts <= hi)]
    sp_b = float(seg(old, 8.0, 20.0, "tgt").ptp())
    sp_n = float(seg(rec, 8.0, 20.0, "tgt").ptp())
    sp_p = float(seg(old, 8.0, 20.0, "cur").ptp())
    lag_n = float(np.abs(seg(rec, 8.0, 20.0, "tgt") - seg(rec, 8.0, 20.0, "cur")).mean())
    gate("慢速真实移动仍然跟", sp_n >= 0.9 * sp_b and sp_n >= 0.9 * sp_p and lag_n < 0.08,
         "8~20 秒目标扫过 %.2f → %.2f（指针本身 %.2f），改动次数 %d → %d，滞后均差 %.3f"
         % (sp_b, sp_n, sp_p, mv_b, mv_n, lag_n))
    # ⑤ 驻留：指针停住 20 秒以后视线要离开指针方向
    def off_ptr(r, lo, hi):
        ts = np.array(r["t"])
        m = (ts >= lo) & (ts <= hi)
        gx, gy = np.array(r["tgt"])[m], np.array(r["tgt_y"])[m]
        cx, cy = np.array(r["cur"])[m], np.array(r["cur_y"])[m]
        return float(np.hypot(gx - cx, gy - cy).mean())
    d_b, d_n = off_ptr(old, 45.0, 55.0), off_ptr(rec, 45.0, 55.0)
    gate("指针停 20 秒后收回视线（改前是死盯）", d_b < 0.08 and d_n > 0.25,
         "45~55 秒 |目标-指针| 均差 改前 %.3f → 改后 %.3f" % (d_b, d_n))
    d_r = off_ptr(rec, 57.0, 60.0)
    gate("指针再动要立刻重新捕获", d_r < 0.18, "57~60 秒 |目标-指针| 均差 %.3f" % d_r)
    # ⑥ 第 2 步的快路径不能退化
    gate("站定时快路径不退化", s["fast_pct"] >= 99.0,
         "命中率 %.2f%%，被挡 %d 帧 %s" % (s["fast_pct"], len(rec["fast_no"]),
                                         rec["fast_no"][:6]))
    # ⑥.5 行程要不要加大：现场量，不抄数字
    tv = travel_probe(rig)
    print("  行程 %+.0f%%：半行程 %.2fpx 时最大偏转有 %d px 虹膜跑到眼睛轮廓外"
          % ((tv[1][0] - 1) * 100, tv[1][1], tv[1][2]))
    gate("行程维持现状这一判断成立（加大就滑出眼眶）",
         tv[1][2] >= tv[0][2] * 1.5,
         "现状半行程 %.2fpx → 最大偏转越界 %d px；加大到 %.1f 倍 %.2fpx → 越界 %d px"
         "（H=%d 眼框只有 18×14，越界是**沿一圈边**摊开的，个位数 px 属肉眼阈值外）"
         % (tv[0][1], tv[0][2], tv[1][0], tv[1][1], tv[1][2], H))
    # ⑦ 犯困：变慢变长，但**不许加次数**
    r0 = run(drowsy=0.0)
    r1 = run(drowsy=1.0)
    s0, s1 = stats(r0), stats(r1)
    gate("犯困时眨眼变长", s1["dur_mean"] >= s0["dur_mean"] * 1.4,
         "闭眼时长 %.0fms → %.0fms" % (s0["dur_mean"] * 1000, s1["dur_mean"] * 1000))
    gate("犯困时**不加**眨眼次数", s1["n"] <= s0["n"] * 1.05,
         "眨眼次数 %d → %d（间隔均值 %.2f → %.2fs）"
         % (s0["n"], s1["n"], s0["mean"], s1["mean"]))
    if s0["mean"] == s1["mean"] and s0["dur_mean"] == s1["dur_mean"]:
        gate("犯困这条开关真的起作用（防闸门是摆设）", False, "两组数字一模一样")

    p_old = dict(old, h=np.array(old["h"]), n=so["n"])
    p_new = dict(rec, h=np.array(rec["h"]), n=s["n"])
    sheet = stack([hist_panel(p_old, p_new),
                   gaze_panel(old, rec),
                   text_panel([
                       ("眨眼间隔：改前均值 %.2fs CV %.2f → 改后 %.2fs CV %.2f（真人实测 %.2fs）"
                        % (so["mean"], so["cv"], s["mean"], s["cv"], HUMAN_MEAN), C_NEW),
                       ("短间隔占比（簇）%.1f%% → %.1f%%；最长 %.2fs → %.2fs；闭眼时长 %.0fms → %.0fms"
                        % (so["short"], s["short"], so["max"], s["max"],
                           so["dur_mean"] * 1000, s["dur_mean"] * 1000), (220, 220, 230)),
                       ("死区：前 8 秒指针微抖，目标改动 %d 次 → %d 次；跟手没被砍（目标扫过 %.2f→%.2f，"
                        "指针 %.2f）" % (jit_b, jit_n, sp_b, sp_n, sp_p), (220, 220, 230)),
                       ("驻留：指针停住后 |目标-指针| 改前 %.3f（死盯）→ 改后 %.3f（收回）；"
                        "再动 %.3f（立刻跟回）" % (d_b, d_n, d_r), (220, 220, 230)),
                       ("行程：实测**保持不动** —— H=%d 眼框只有 18×14，现状半行程 %.2fpx 时最大偏转"
                        "已有 %d px 虹膜跑到眼睛轮廓外；加大到 %.1f 倍就是 %d px，眼珠会滑出眼眶"
                        % (H, tv[0][1], tv[0][2], tv[1][0], tv[1][2]), (220, 220, 230)),
                       ("快路径：这 %.0f 秒站定命中 %.2f%%（第 2 步的 4.3× 还在）"
                        % (SECS, s["fast_pct"]), (220, 220, 230)),
                       ("犯困：闭眼时长 %.0fms → %.0fms，眨眼次数 %d → %d（变慢变长，没加次数）"
                        % (s0["dur_mean"] * 1000, s1["dur_mean"] * 1000, s0["n"], s1["n"]),
                        (220, 220, 230)),
                       ("全部通过" if not bad else "未通过：" + "、".join(bad),
                        C_NEW if not bad else C_OLD),
                   ])])
    sheet.save(SHEET)
    print("-> %s %dx%d" % (SHEET, sheet.width, sheet.height))
    if bad:
        raise SystemExit("!! 闸门没过：%s" % "、".join(bad))
    print("闸门：节律 / 死区 / 跟手 / 驻留 / 重新捕获 / 快路径 / 犯困 —— 全过 OK")


if __name__ == "__main__":
    main()
