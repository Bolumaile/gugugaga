# -*- coding: utf-8 -*-
"""内在状态层体检：core/state.py 的数值推进 + 存盘 + 台词路由。

跑法：python tools/state_probe.py        （系统 python，不需要 PySide6）
出图：rig/_check/_state_probe.png

**为什么每条都要带对照**：这一层全是"看起来在动"的数，一个恒真的判据
（比如"权重变了"——乘了个不等于 1 的系数当然会变）证明不了任何东西。所以
正对照专挑"不该变的时候必须不变"（sleep_after=0 时阈值仍是 0、状态平常时
台词类别原样保留）和"能先算一遍再比"（离线 7 天的心情
= MOOD_BASE + 精力/好感两项加权，误差 <3）。

2026-09-29：无人干预时的自主小动作整条删掉了（原因见 gugugaga_skel 的
「自主行为（已删）」），原先占走三节的选片权重体检（`weight_scale`、
`AUTO_POOL` 表、档位概率分布）跟着删——被检的那个功能已经不在了，
留一条永远无人执行的判据只会骗到假绿。
"""
import json
import math
import os
import random
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import actions_skel as A                                  # noqa: E402
from core import state as S                                         # noqa: E402
from core.state import EVENTS, PetState, line_category              # noqa: E402
from core.state import ACTION_EFFECT                                # noqa: E402

OUT_PNG = os.path.join(ROOT, "rig", "_check", "_state_probe.png")
FAILS = []


def chk(name, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + name + ("   " + detail if detail else ""))
    if not ok:
        FAILS.append(name)


# ================================================================ 1. 表里的键都得是真的
print("\n[1] 事件表 / 动作后果表体检")

# 事件表和动作后果表的键必须真的存在，写错一个字母就是静默不生效
ev_bad = [k for k in EVENTS if k not in
          ("click_head", "click_cheek", "click_body", "rapid", "drag_lift", "drop",
           "menu", "companion", "idle_talk", "wake", "fell_asleep", "greet")]
chk("EVENTS 键都在预期集合内", not ev_bad, str(ev_bad))

names = set()
for fn in (getattr(A, n) for n in dir(A) if n.startswith(("auto_", "emote_", "click_",
                                                          "jump_", "wave", "stretch",
                                                          "squat", "hop", "idle_"))):
    try:
        names.add(fn().name)
    except Exception:                            # noqa: BLE001
        pass
ae_bad = [k for k in ACTION_EFFECT if k not in names]
chk("ACTION_EFFECT 的键都是真实动作名（不是工厂名）", not ae_bad,
    "对不上: " + str(ae_bad) + "  可选: " + str(sorted(names))[:200])


# ================================================================ 2. 真实时间漂移
print("\n[2] 真实时间漂移")
st = PetState(os.devnull)
st.energy, st.mood, st.affection = 90, 80, 60
st.tick(10 * 3600)
chk("醒着 10 小时精力见底（档 0）", st.energy_tier == 0, f"energy={st.energy:.1f}")
st.set_sleeping(True)
st.tick(3 * 3600)
chk("睡 3 小时后精力回满", st.energy > 99, f"energy={st.energy:.1f}")

st = PetState(os.devnull)
e0, a0 = st.energy, st.affection
for _ in range(60):
    st.tick(60.0)                       # 纯挂机一小时，没有任何交互
chk("挂机一小时：精力下降、好感只降不涨（旧版是打字把好感喂满）",
    st.energy < e0 and st.affection < a0,
    f"精力 {e0:.0f}→{st.energy:.0f}  好感 {a0:.0f}→{st.affection:.0f}")

st = PetState(os.devnull)
st.energy, st.mood, st.affection = 100, 80, 60
g0 = st.sleep_gate(300.0)
st.energy = 10.0
chk("困到档 0 时睡眠阈值缩短", st.sleep_gate(300.0) < g0,
    f"{g0:.0f}s → {st.sleep_gate(300.0):.0f}s")
chk("sleep_after=0（关掉睡觉）时阈值仍是 0", st.sleep_gate(0.0) == 0.0)


# ================================================================ 3. 离线补算
print("\n[3] 关掉一周再打开")
tmp = os.path.join(ROOT, "rig", "_check", "_state_offline.json")
st = PetState(tmp)
st.mood, st.energy, st.affection = 80, 80, 90
st.save(force=True, now=time.time() - 7 * 86400)
raw = json.load(open(tmp, encoding="utf-8"))
raw["ts"] = time.time() - 7 * 86400
json.dump(raw, open(tmp, "w", encoding="utf-8"))
st2 = PetState(tmp)
pred_mood = S.MOOD_BASE + S.MOOD_W_ENERGY * 100 + S.MOOD_W_AFFECTION * S.AFFECTION_FLOOR
chk("离线 7 天：精力回满", st2.energy > 99, f"{st2.energy:.1f}")
chk("离线 7 天：好感淡到地板", abs(st2.affection - S.AFFECTION_FLOOR) < 0.5,
    f"{st2.affection:.1f} vs 地板 {S.AFFECTION_FLOOR}")
chk("离线 7 天：心情停在档 2（歇够了但生分，不是最差档）",
    st2.mood_tier == 2 and abs(st2.mood - pred_mood) < 3.0,
    f"mood={st2.mood:.1f} 目标={pred_mood:.1f}")
os.remove(tmp)


# ================================================================ 4. 存盘健壮性
print("\n[4] 存盘 / 坏文件")
tmp = os.path.join(ROOT, "rig", "_check", "_state_rt.json")
st = PetState(tmp)
st.add("click_head")
n = sum(1 for _ in range(50) if st.save())
chk("同一瞬间连存 50 次只落 1 次盘（限流生效）", n == 1, f"写盘 {n} 次")
snap = (st.mood, st.energy, st.affection)
st.save(force=True)
st3 = PetState(tmp)
chk("存了再读回来数值一致",
    all(abs(a - b) < 0.01 for a, b in zip(snap, (st3.mood, st3.energy, st3.affection))),
    f"{snap} -> {st3}")
os.remove(tmp)
with open(tmp, "w", encoding="utf-8") as f:
    f.write("{ 这不是 json")
chk("坏文件当第一次见面，不抛异常", isinstance(PetState(tmp), PetState))
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"mood": float("nan"), "energy": 1e9, "affection": -5}, f)
st4 = PetState(tmp)
chk("NaN / 越界数值被挡在 0..100 内",
    st4.mood == st4.mood and 0 <= st4.energy <= 100 and 0 <= st4.affection <= 100,
    repr(st4))
os.remove(tmp)


# ================================================================ 5. 台词路由
print("\n[5] 台词类别路由（接上六条死类别里的三条）")
rng = random.Random(7)
cases = [("低落(A=0,E=0)", 5.0, 5.0, 5.0), ("开心(E=90,A=90)", 95.0, 90.0, 90.0),
         ("生分(A=10)", 60.0, 60.0, 10.0), ("平常", 50.0, 50.0, 50.0)]
hit = {}
for tag, m, e, a in cases:
    st = PetState(os.devnull)
    st.mood, st.energy, st.affection = m, e, a
    cats = [line_category(st, "idle", rng) for _ in range(400)]
    cnt = {c: cats.count(c) for c in set(cats)}
    hit[tag] = cnt
    print(f"    {tag:16s} {cnt}")
chk("心情差 → 会说 sad", hit["低落(A=0,E=0)"].get("sad", 0) > 50)
chk("心情好 → 会说 happy", hit["开心(E=90,A=90)"].get("happy", 0) > 50)
chk("不熟 → 会说 shy", hit["生分(A=10)"].get("shy", 0) > 50)
chk("状态平常 → 保持原类别 idle", hit["平常"].get("idle", 0) > 350)
chk("路由不会吐出 LINES 里不存在的键",
    set().union(*[set(v) for v in hit.values()]) <=
    {"idle", "sad", "happy", "shy", "sleep", "angry", "surprise", "drag"})


# ================================================================ 6. 出图
print("\n[6] 出图")
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False
except Exception as e:                                   # noqa: BLE001
    print("  跳过（matplotlib 不可用：%s）" % e)
    plt = None

if plt is not None:
    fig = plt.figure(figsize=(15, 9.5))
    gs = fig.add_gridspec(2, 1, height_ratios=[1.25, 1])

    # (a) 一天推演：脚本事件 + 真实漂移。这是**脚本场景**，不是实测录屏。
    ax = fig.add_subplot(gs[0, :])
    st = PetState(os.devnull)
    st.mood, st.energy, st.affection = 55, 85, 40
    ts, E, M, A_, evs = [], [], [], [], []
    t, day = 8.0 * 3600, 22.0 * 3600
    step = 30.0
    script = {}
    for h in range(9, 18):                               # 上班：每分钟敲几下
        for m in range(0, 60, 3):
            script[h * 3600 + m * 60] = "companion"
    for m in range(0, 60, 7):                            # 晚上一直摸头
        script[int(19.5 * 3600) + m * 60] = "click_head"
    asleep = False
    while t < day:
        e = script.get(int(t))
        if e:
            st.add(e)
            evs.append((t, 100))
        # 主机那套判定：无交互超过 sleep_gate 就躺下，一有交互就醒
        idle_for = t - st.last_interaction
        if not asleep and idle_for > st.sleep_gate(300.0):
            st.set_sleeping(True)
            asleep = True
            evs.append((t, 0))
        elif asleep and (e or idle_for < 60):
            st.set_sleeping(False)
            asleep = False
        st.tick(step)
        ts.append(t / 3600)
        E.append(st.energy)
        M.append(st.mood)
        A_.append(st.affection)
        t += step
    for band, c in ((range(25), "#f6d0d0"), (range(25, 50), "#f3e6c8"),
                    (range(50, 75), "#dcecd6"), (range(75, 101), "#cfe3f2")):
        ax.axhspan(band[0], band[-1], color=c, zorder=0)
    ax.plot(ts, E, lw=2.2, color="#2b6cb0", label="精力")
    ax.plot(ts, M, lw=2.2, color="#c05621", label="心情")
    ax.plot(ts, A_, lw=2.2, color="#805ad5", label="好感")
    for x, y in evs:
        ax.plot(x / 3600, y, "kv", ms=4, alpha=.55)
    ax.set_xlim(8, 22)
    ax.set_ylim(0, 100)
    ax.set_title("(a) 一天推演：9:00-18:00 每 3 分钟敲一次键盘，19:30 起每 7 分钟摸一次头。"
                 "背景四色带 = 档位 0/1/2/3；▼ = 一次交互事件。脚本场景，不是录屏。",
                 fontsize=9.5)
    ax.set_xlabel("时刻（小时）")
    ax.legend(loc="lower left", fontsize=9)

    # (b) 好感对台词类别的影响（实测抽样计数）
    ax2 = fig.add_subplot(gs[1, 0])
    affs = np.arange(0, 101, 10.0)
    tally = {c: [] for c in ("idle", "shy", "sad", "happy", "sleep")}
    r2 = random.Random(3)
    for a in affs:
        st = PetState(os.devnull)
        st.mood, st.energy, st.affection = 55, 55, a
        cats = [line_category(st, "idle", r2) for _ in range(600)]
        for c in tally:
            tally[c].append(cats.count(c) / 6.0)
    for c, col in zip(tally, ("#666", "#805ad5", "#c53030", "#2f855a", "#2b6cb0")):
        ax2.plot(affs, tally[c], lw=2, color=col, marker="o", ms=3, label=c)
    ax2.set_xlabel("好感 0..100")
    ax2.set_ylabel("说这一类台词的比例 %")
    ax2.set_title("(b) 台词类别按状态分流（每点 600 次抽样）", fontsize=9.5)
    ax2.legend(fontsize=8, ncol=5)

    fig.tight_layout()
    fig.savefig(OUT_PNG, dpi=105)
    print("  ->", OUT_PNG)

print("\n判定:", "全部通过" if not FAILS else f"{len(FAILS)} 条失败 -> {FAILS}")
sys.exit(1 if FAILS else 0)
