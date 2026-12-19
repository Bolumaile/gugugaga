# -*- coding: utf-8 -*-
"""整帧化第 2 步的验收：待机快路径（贴底图 + 4 个眼层）必须和全量路径**逐像素一样**。

为什么这是第 2 步最要紧的一条：`tools/idle_motion_ab.py` 只能证明"她不动了"，
证明不了"不动的那张脸就是原来那张脸"。快路径少画了 15 层，底图烘错一点、
或者判据漏掉一条还在动的骨骼，画面上就是残影 / 少一层 —— 而它跑得**更快**、
看上去更"正常"，所以必须用逐像素比对来挡。

四道闸门：
  ① 同一次姿态分别走两条路，最大通道差 ≤1（站桩段、动作段、收尾段都算）。
  ② 覆盖率：站着的帧必须几乎全走快路径；**动作进行中必须有大量帧被挡回去**
     —— 挡不住就是判据失效；动作结束后还得回得来。
  ③ 一组合成姿态逐项判定：眼睛单独动 / 表情补丁 / 闭眼补丁让位 / 拖拽
     (root.rot、root.tx) / 帧序列 (__frame) —— 该放的放、该挡的挡，
     放进来的那几项还要再过一遍①。
  ④ 换个显示高度（H=360）重跑①，证明判据里没有写死的像素。

用法：python tools/idle_fast_check.py
"""
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core.actions_skel as A                                   # noqa: E402
from core.rig import Rig, IDLE_EYE_BONES                        # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine                # noqa: E402
from tools.bake_idle_base import cell, on, stack                # noqa: E402
from tools.idle_motion_ab import sample_gaze                    # noqa: E402

RIG_DIR = os.path.join(ROOT, "rig")
OUT = os.path.join(RIG_DIR, "_check", "_idle_fast_ab.png")
BG_DARK, BG_LIGHT = (30, 30, 34), (235, 235, 235)
FPS = 60.0
DT = 1.0 / FPS
SEED = 7
D_TH = 1          # 允许的最大通道差（底图是 8bit 合成结果，1 个灰阶算取整噪声）


def both(rig, nested):
    """同一姿态分别走快路径和全量路径 -> (快, 全, 这帧该不该走快路径)"""
    want = rig._idle_fast_ok(nested)
    rig.fast_idle = True
    fast = rig.render(nested)
    rig.fast_idle = False
    full = rig.render(nested)
    rig.fast_idle = True
    return fast, full, want


def diff(a, b):
    return np.abs(np.asarray(a).astype(np.int16) - np.asarray(b).astype(np.int16))


def gray(d):
    """差值图放大 32 倍，全黑 = 逐像素一致"""
    a = np.uint8(np.clip(np.asarray(d).max(2) * 32, 0, 255))
    g = Image.fromarray(a, "L")
    return Image.merge("RGB", (g, g, g))


def walk(rig, eng, n, play=None, label="", keep=()):
    """推进 n 帧，逐帧两条路对拍。

    返回 (统计, 差值最大的那帧 (i, 快, 全, 差), {帧号: 姿态})。
    留"差值最大的一帧"而不是留固定帧号：万一哪天不一致了，要拿到的就是最坏证据。
    """
    st = {"n": 0, "fast": 0, "worst": -1, "bad": 0, "last_no": -1}
    worst = None
    poses = {}
    for i in range(n):
        if play is not None and i == 0:
            eng.play(play(), force=True)
        eng.idle.set_gaze(*sample_gaze(eng.idle.t))
        eng.step(DT)
        ne = eng.nested()
        if i in keep:
            poses[i] = {k: dict(v) for k, v in ne.items()}
        fast, full, want = both(rig, ne)
        d = diff(fast, full)
        m = int(d.max())
        st["n"] += 1
        st["fast"] += int(want)
        if not want:
            st["last_no"] = i
        if m > st["worst"]:
            st["worst"], st["bad"], worst = m, int((d.max(2) > D_TH).sum()), (i, fast, full, d)
    print("%-14s %4d 帧  快路径 %4d (%5.1f%%)  最大通道差 %3d  差>%d 的像素 %d"
          % (label, st["n"], st["fast"], 100.0 * st["fast"] / st["n"],
             st["worst"], D_TH, st["bad"]))
    if st["worst"] > D_TH:
        raise SystemExit("!! %s 第 %d 帧两条路不一样（最大通道差 %d）—— "
                         "底图快路径不能上" % (label, worst[0], st["worst"]))
    return st, worst, poses


def rejected_poses(rig):
    """判据逐项判定表：(名字, 姿态, 该不该走快路径)"""
    base = rig._base_rest
    mk = lambda **kw: dict(base, **kw)      # noqa: E731
    return [
        ("眼睛单独动", mk(eye_l={"tx": 2.0, "sy": 0.55}, iris_l={"tx": 1.5}), True),
        ("两眼看着下", mk(eye_l={"sy": 0.95}, eye_r={"sy": 0.95},
                        iris_l={"ty": 1.2}, iris_r={"ty": 1.2}), True),
        ("笑眼补丁开一半", mk(ex_smile_l={"alpha": 0.5}, ex_smile_r={"alpha": 0.5}), False),
        ("闭眼补丁让位", mk(shut_l={"alpha": 0.0}, shut_r={"alpha": 0.0}), False),
        ("拖拽倾斜 root.rot", mk(root={"rot": 6.0}), False),
        ("拖拽横移 root.tx", mk(root={"tx": 12.0}), False),
        ("帽子还在摆", mk(hat={"rot": 3.0, "ty": -1.2}), False),
        ("帧序列整帧替换", dict(base, __frame={"seq": "wave", "idx": 3.0}), False),
    ]


def main():
    rig = Rig(RIG_DIR, work_h=180, lazy_seqs=True)
    # ★ 这条工具量的是**骨骼烘的**底图那一路（整帧化第 2 步的验收）。出货用的
    #   待机底图已经是整帧正视图（rig/idle_front_base.png），那张脸和骨骼静息帧
    #   本来就该差 84%，拿它跟全量路径逐像素对拍会全军覆没 —— 所以这里显式关掉。
    #   正视图那一路的闸门在别处：素材自检 tools/make_front_idle.py、
    #   真机眨眼 tools/_scratch/realscreen_blink.py、真机追视 realscreen_gaze.py、
    #   "没人碰她时到底画的哪张脸" tools/_scratch/idle_path_watch.py。
    #   留着这条的理由：`_idle_fast_ok` 那条判据是两条路共用的，而第 3/4 列
    #   的骨骼残影只有拿骨骼底图才测得出来。
    rig.front_idle = False
    rig.bake_idle_base()
    print("底图 %s（骨骼现烘，front_idle 已关；出货路径用整帧正视图）；"
          "烘它时钉住 %d 个骨骼的非静息值"
          % (rig._idle_base.size, len(rig._base_rest)))
    print("快路径每帧只变换 %s\n" % list(rig._idle_layers))

    # ⓪ 底图里**不许睁着眼**：眼睛那一块必须正好是「head + 闭眼补丁」。
    #    第 1 步量的是 tools/bake_idle_base.py 自己烘的那张，这条量的是运行时
    #    `Rig.bake_idle_base()` —— 两次踩的坑不一样：把眼骨骼从姿态里删掉
    #    等于 alpha 取缺省 1.0，底图会把眼睁着烘进去，眨眼从此闭不上。
    keep = lambda *bs: {b: {"alpha": 1.0 if b in bs else 0.0}   # noqa: E731
                        for b in rig.parent}
    efp = np.asarray(rig._render_full(keep(*IDLE_EYE_BONES)))[..., 3] > 8
    ref = np.asarray(rig._render_full(keep("head", "shut_l", "shut_r")))[..., :3]
    gap = int((np.abs(np.asarray(rig._idle_base)[..., :3].astype(np.int16)
                      - ref.astype(np.int16))[efp].max(1) > D_TH).sum())
    print("闸门⓪ 底图在眼层范围 %d px 内 =「head+闭眼补丁」，不符 %d px"
          % (int(efp.sum()), gap))
    if gap:
        raise SystemExit("!! 运行时烘的底图里留着睁开的眼珠（%d px 不符）—— "
                         "贴回去会重影，闭上时又露不出闭眼补丁" % gap)
    print()

    eng = SkelEngine(idle=IdleDrive(H=180.0, seed=SEED))
    s1, w1, _ = walk(rig, eng, 360, label="站桩 6s")
    s2, w2, p2 = walk(rig, eng, int(1.7 * FPS), play=A.emote_happy,
                      label="骨骼动作 1.7s", keep=(18,))
    s3, w3, _ = walk(rig, eng, 180, label="收尾 3s")

    if s1["fast"] < s1["n"] * 0.99:
        raise SystemExit("!! 站着不动时快路径只命中 %.1f%% —— 微动没删干净，"
                         "还有骨骼在点名" % (100.0 * s1["fast"] / s1["n"]))
    if s2["fast"] > s2["n"] * 0.5:
        raise SystemExit("!! 动作进行中还有 %.1f%% 的帧走了快路径 —— "
                         "判据挡不住正在动的骨骼，会出残影"
                         % (100.0 * s2["fast"] / s2["n"]))
    # 动作结束后要"回得来"。回得慢不是错 —— 平滑器把 11px 的余量收敛到
    # 亚像素本来就要 ~0.4s；要紧的是**收敛完就再也不掉出去**，
    # 否则站着不动还在走全量路径，第 2 步就白做了。
    tail = s3["n"] - 1 - s3["last_no"]
    print("动作结束后 %.0f ms 回到快路径，之后 %d 帧（%.1f s）一路快路径"
          % ((s3["last_no"] + 1) * DT * 1000.0, tail, tail * DT))
    if tail < 60:
        raise SystemExit("!! 动作结束后第 %d 帧还在掉出快路径 —— "
                         "残留没被吸附回静息，站桩时仍会走全量" % s3["last_no"])

    print()
    for label, pose, want in rejected_poses(rig):
        got = rig._idle_fast_ok(pose)
        if got != want:
            raise SystemExit("!! 判据在「%s」上判错了：判成%s，期望%s"
                             % (label, "快路径" if got else "全量",
                                "快路径" if want else "全量"))
        a, b, _ = both(rig, pose)
        m = int(diff(a, b).max())
        note = "最大通道差 %d" % m if got else "已回全量"
        if got and m > D_TH:
            raise SystemExit("!! 「%s」放进了快路径，两条路却差 %d —— 容差给宽了"
                             % (label, m))
        print("  OK  %-16s 走 %s （%s）" % (label, "快路径" if got else "全量路径", note))

    # 判据真的在挡东西：拿动作中段那个姿态**强行**只贴底图 + 眼层，看会画成什么样
    mid = p2[18]
    forced = rig._idle_base.copy()
    rig._draw_layers(forced, rig.world_matrices(mid), rig.pad_l, rig.pad_t,
                     order=rig._idle_layers)
    real = rig._render_full(mid)
    ghost = int(diff(forced, real).max())
    print("\n动作中段强行用快路径：和全量最大通道差 %d（>1 就说明判据非有不可）" % ghost)
    if ghost <= D_TH:
        raise SystemExit("!! 强行快路径也和全量一样 —— 那这条判据是摆设，"
                         "要么取的那个帧根本没动，要么底图把动作也烘进去了")

    print()
    rig2 = Rig(RIG_DIR, work_h=360, lazy_seqs=True)
    rig2.front_idle = False                  # 同上：这条工具全程只量骨骼底图那一路
    eng2 = SkelEngine(idle=IdleDrive(H=360.0, seed=SEED))
    s4, w4, _ = walk(rig2, eng2, 180, label="H=360 站桩 3s")
    if s4["fast"] < s4["n"] * 0.99:
        raise SystemExit("!! H=360 时快路径只命中 %.1f%% —— 判据里有写死的像素"
                         % (100.0 * s4["fast"] / s4["n"]))

    # ---- 证据图（每格都是整张画布，不裁角色；放大格是整画布的 NEAREST 放大）----
    i1, f1a, f1b, d1 = w1
    i4, f4a, f4b, d4 = w4
    z = 3
    bands = [
        [cell(on(f1a, BG_LIGHT), "① 快路径 底图+4 眼层（站桩第 %d 帧 浅底）" % i1),
         cell(on(f1b, BG_LIGHT), "② 全量路径 19 层现拼 同一帧同一姿态"),
         cell(gray(d1), "③ 两条路的差 ×32（全黑 = 逐像素一样）"),
         cell(on(rig._idle_base, BG_LIGHT), "④ 运行时现烘的底图本体")],
        [cell(on(f1a, BG_LIGHT), "⑤ 快路径 %d×（盯眼睛）" % z, z),
         cell(on(f1b, BG_LIGHT), "⑥ 全量 %d×（位置/眯眼幅度要一模一样）" % z, z),
         cell(on(real, BG_DARK), "⑦ 动作中段·全量（判据把它挡住了）"),
         cell(on(forced, BG_DARK), "⑧ 同一帧**强行**只贴底图 = 残影，这就是判据的理由")],
        [cell(on(f4a, BG_DARK), "⑨ H=360 快路径"),
         cell(on(f4b, BG_DARK), "⑩ H=360 全量"),
         cell(gray(d4), "⑪ H=360 差 ×32")],
    ]
    sheet = stack(bands)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    sheet.save(OUT)
    print("\n-> %s  %dx%d" % (OUT, sheet.width, sheet.height))
    return 0


if __name__ == "__main__":
    sys.exit(main())
