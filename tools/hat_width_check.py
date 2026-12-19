# -*- coding: utf-8 -*-
"""量一条整帧序列的"画风比例"和待机底图差多少 —— 帽檐那一档刚体宽度。

为什么只量身高不够：`meta.json` 的 `fit_box` 会把静息帧的**总高**拉回 `self.h`，
所以任何素材接上待机都是 180 px 高，看上去对得上。但比例拉不回来 ——
蹦跳（hop）实测站立帧身高 181 vs 底图 180，帽檐却宽 **12.2%**（= 屏幕上多 10 px），
用户在屏幕上读出来的就是"大小不一样"（见 docs/工作台账.md #45）。
身高能被参数修，头大一圈只能重生成，所以这条要在**花钱抠图之前**量。

量的是帽檐：头是刚体，摆动时不变形，而"顶下固定偏移"那种量法会被帽球和
抬起来的鳍污染（同一张站立帧能读出 +25%），所以取**剪影上部 30% 区间里最宽
的那一行**。只在**站得最直的那一帧**判，其余帧只报数：悬空/挥手时头会歪，
歪了就投影更宽，拿它判等于判姿势。

用法：
    python tools/hat_width_check.py <序列名> [<序列名2> ...]
    python tools/hat_width_check.py hop wave sit_down

退出码：0 = 没有素材越过拒收线 8%（3%~8% 只打印"记一笔"，不拦）；
1 = 有素材超线，或有序列读不到帧数。
阈值是**按真机感知标定**的，不是拍的：hop +12.2%（帽檐宽 10 屏 px）用户读成"大小不一样"，
wave +4.9%（4 屏 px）用户读的是"其他大小都一样了"⇒ 3% 以下不算事，8% 才要重生成。

★ 2026-10-06 补的第二条判据（"躺姿素材"）：`sleep_down`/`doze_loop` 这种**收尾是趴着**
的素材，整沓里找不到"站直"那一帧（最直帧实心高只有底图的 71%），拿帽檐比宽度就是在
比她的身体横躺长度 —— 量出来 +17.1% 是假警报。原来这里直接 KeyError 崩掉（新素材
一进 KNOWN 就炸），崩掉不等于红，所以改成：站得起来的照常比帽檐；站不起来的必须
**在 rig/seq 里找到第二条共用同一个比例锚（fit_box 高，源 px）且站得起来的素材**，
否则红。共用锚 = 两者缩放系数逐像素相同 = 接在同一条脚线上，这是躺姿素材唯一能拿
出来的比例凭据。找不到锚、或者被画布的安全缩比压小了一号（`core/rig.py` 里 pad_b
不够时会发生，实测压到 90%），都判 FAIL 并把"理想 s / 实际 s"印出来分诊。
"""
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.anim_skel import IdleDrive, SkelEngine                  # noqa: E402
from core.rig import Rig, seq_frame_count                         # noqa: E402

H = 180                    # 用户实际显示高度；比例在别的尺寸上一样，但报数按这个
HARD = 8.0                 # 拒收线。按真机感知标的：hop +12.2%（帽檐宽 10 屏 px）用户
NOTE = 3.0                 # 一眼看出"大小不一样"；wave +4.9%（4 屏 px）用户说"其他都一样"
STAND_REACH = 0.97         # 最直帧实心高 ÷ 底图。低于它 ⇒ 这沓里根本没有"站直"那一帧
# 已知且**用户定夺过**的超线项：写在这里才允许它报"超线"而不把退出码按下去。
# 默认必须是空的 —— 往这里加一条，等于把一条红灯改成黄灯，所以要带台账编号。
# 不这么设计的话这条闸门会永远红（hop 就是），而永远红的闸门等于没有闸门。
KNOWN = {
    "hop": "#45 2026-09-30 定「不想再生成一次，先不动」",
    "tumble": "#76 2026-10-07 只挂菜单「小跑绊倒（试看）」给你看真机观感；"
              "#73 的拒收判定没改，要不要花积分重生成还等你说",
    "walk_left": "#76 2026-10-07 同上，挂的是「侧身走动（试看）」。这条比 tumble 还多两条硬伤"
                 "（首末重合 0.854 接不上循环、f21/f24 帽球在源里就被切），拒收判定没改",
    "expr_demo": "早期表情演示素材：不在 MENU_LIVE、不在预热名单，运行时没有触发路径",
}
                           # ⇒ 3% 以下不算事，3~8% 记一笔不拦，超 8% 才要重生成
TOP_BAND = 0.30            # 帽檐一定落在剪影上部三成里，往下找就找到围巾了
SAMPLES = 24               # 每条素材采这么多帧，够看出分布，又不用读满 121 张


def widest_row(img):
    """剪影上部 30% 区间里最宽那一行的宽度；没有内容返回 0。"""
    a = np.asarray(img)[:, :, 3] > 16
    ys = np.nonzero(a.any(axis=1))[0]
    if not ys.size:
        return 0, 0, 0
    top, bot = int(ys.min()), int(ys.max())
    lim = min(top + int(TOP_BAND * (bot - top + 1)), a.shape[0] - 1)
    best = (0, 0, top)
    for y in range(top, lim + 1):
        xs = np.nonzero(a[y])[0]
        if xs.size:
            w = int(xs.max() - xs.min() + 1)
            if w > best[0]:
                best = (w, int(ys.max() - ys.min() + 1), y)
    return best


def fit_height(name):
    """这条素材的比例锚高（fit_box 高，**源 px**）；读不到返回 0。

    为什么用源 px 而不是屏 px：`Rig` 的缩比是 `s = 屏角色高 / (fit_box 高)`，所以两条
    素材的 fit_box 高相等 ⇒ 缩放系数逐像素相等 ⇒ 接在同一条脚线上。这是躺姿素材
    （整沓都没有站立帧）唯一能拿出来的比例凭据。
    """
    mp = os.path.join(ROOT, "rig", "seq", name, "meta.json")
    try:
        with open(mp, encoding="utf-8") as f:
            sm = json.load(f)
    except (OSError, ValueError):
        return 0.0
    fb = sm.get("fit_box")
    return float(fb[3] - fb[1]) if fb else 0.0


def applied_scale(rig, name):
    """`Rig` 真正用上的一次缩放（含画布安全缩比的下钳）；理想值由调用方按 fit 高算。"""
    m = rig._seq_meta.get(name) or {}
    disp, box = m.get("disp"), m.get("box")
    if not disp or not box or not box[3]:
        return 0.0
    return float(disp[1]) / float(box[3])


def main(names):
    # 只建一次 rig，底图和序列都按同一套缩放量，换尺寸的那些差异不会混进来
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H, lazy_seqs=True)
    rig.load_front_idle()
    eng = SkelEngine(idle=IdleDrive(H=float(H), seed=7))
    rest = eng.nested()
    base = widest_row(rig.render(rest))
    if not base[0]:
        print("!! 待机底图量不出内容，探针没在量东西")
        return 2
    print("待机底图      帽檐 %d px（实心高 %d）" % (base[0], base[1]))

    # ---- 第一趟：逐条采样。判读要跨素材找"共用比例锚的站立兄弟"，所以先收齐 ----
    stats, missing = {}, []
    for name in names:
        n = seq_frame_count(name, os.path.join(ROOT, "rig"))
        if not n:
            print("\n%s  读不到帧数" % name)
            missing.append(name)
            continue
        if rig.seqs.get(name) is None:
            rig.load_seq(name)          # 离线脚本，卡一下无所谓
        rows = []
        for k in range(SAMPLES):
            i = int(round(k * (n - 1) / max(1, SAMPLES - 1)))
            w, hh, y = widest_row(
                rig.render(dict(rest, __frame={"seq": name, "idx": float(i),
                                               "alpha": 1.0, "only": 1.0})))
            if w:
                rows.append((i, w, hh))
        if not rows:
            print("\n%s  一帧都没量出来" % name)
            missing.append(name)
            continue
        # 站得最直 = 实心高最接近底图那一帧。拿它判，其余只报分布。
        i, w, hh = min(rows, key=lambda r: abs(r[2] - base[1]))
        stats[name] = {"n": n, "rows": rows, "i": i, "w": w, "hh": hh,
                       "tall": max(r[2] for r in rows),
                       "fit_h": fit_height(name), "s": applied_scale(rig, name)}

    rc = 1 if missing else 0
    offenders, known_ok = set(), []
    for name in sorted(stats):
        st = stats[name]
        ratios = [100.0 * (r[1] / base[0] - 1.0) for r in st["rows"]]
        ideal = H / st["fit_h"] if st["fit_h"] else 0.0
        known = KNOWN.get(name)
        print("\n%s  %d 帧" % (name, st["n"]))

        if st["tall"] < STAND_REACH * base[1]:
            # 站不起来有两种成因，输出长得一样、修法完全相反，必须分开报：
            #   (a) 被画布的安全缩比整体压小（core/rig.py 的 pad 留白不够）
            #   (b) 素材自己就没有站立帧（躺姿、被拎起）—— 去找共用比例锚的兄弟
            if ideal and st["s"] < ideal * 0.995:
                print("   最直帧 f%-3d 实心高 %d（底图 %d）⇒ **被画布压小一号**：理想 "
                      "s=%.4f 被下钳到 %.4f（-%.1f%%）"
                      % (st["i"], st["hh"], base[1], ideal, st["s"],
                         100.0 * (1.0 - st["s"] / ideal)))
                print("   ⇒ 内容伸到了脚线以下，而下方留白只按骨骼摆幅定过。和头宽无关，"
                      "改素材无效：要么加 `core/rig.py` 的 pad_b，要么缩取景。"
                      "同一条链的几份素材要一起改，否则两条缩比不同、接缝处跳一号。")
                rc = 1
                continue
            sib = sorted(o for o, t in stats.items()
                         if o != name and t["fit_h"] and st["fit_h"] and
                         abs(t["fit_h"] - st["fit_h"]) < 0.5 and
                         t["tall"] >= STAND_REACH * base[1])
            if sib:
                print("   最直帧 f%-3d 实心高 %d（底图 %d，%.0f%%）⇒ 帽檐判据**不适用**："
                      "这沓里没有站立帧，上部三成量到的是横躺的身体长轴"
                      % (st["i"], st["hh"], base[1],
                         100.0 * st["tall"] / base[1]))
                print("   比例凭据：与 %s 共用同一个 fit_box 高 %.0f 源 px ⇒ 缩比同为 "
                      "s=%.4f，脚线同一条" % ("、".join(sib), st["fit_h"], ideal))
                continue
            print("   最直帧 f%-3d 实心高 %d（底图 %d）⇒ 站不起来，**且 rig/seq 里没有"
                  "第二条同锚（fit 高 %.0f 源 px）的站立素材可比对**"
                  % (st["i"], st["hh"], base[1], st["fit_h"]))
            print("   ⇒ 缩比没有凭据。用 `make_seq.py --fit-from <那条站立素材>` 重做，"
                  "别手改 meta.json。")
            rc = 1
            continue

        d = 100.0 * (st["w"] / base[0] - 1.0)
        px = st["w"] - base[0]
        ok = abs(d) <= HARD
        if ok:
            if known:
                known_ok.append(name)
        else:
            offenders.add(name)
        verdict = ("OK" if abs(d) <= NOTE else
                   ("记一笔（没到拒收线）" if ok else
                    ("超线·已知" if known else "超线")))
        print("   最直帧 f%-3d  实心高 %d（底图 %d）  帽檐 %+d px = %+.1f%%  %s%s"
              % (st["i"], st["hh"], base[1], px, d, verdict,
                 "（%s）" % known if known else ""))
        print("   全片分布  最窄 %+.1f%%  中位 %+.1f%%  最宽 %+.1f%%"
              % (min(ratios), sorted(ratios)[len(ratios) // 2], max(ratios)))
        if not ok and not known:
            print("   ⇒ 这条和待机底图不是一套画风。身高能被 fit_box 拉回来，"
                  "头宽不能；改播放参数无效，只能换参考图重生成。")
            print("   ⇒ 没写在 KNOWN 里 = 这就是本轮要你定夺的那一条"
                  "（收下就记台账编号，不收就重生成）。")
            rc = 1
    for name in sorted(known_ok):
        print("\n★ %s 现在没超线了 ⇒ 把 KNOWN 里那条划掉。"
              "留着它，下次这条真变胖就没人看见了。" % name)
    for name in sorted(offenders):
        why = KNOWN.get(name)
        if why:
            print("   已知超线：%s —— %s" % (name, why))
    return rc


def default_names():
    """默认查 rig/seq/ 下的全部序列 —— 不写死清单。

    这里原来是一行手写的 `["hop", "wave", "sit_down", "typing_still"]`，于是
    #47 的 drag_held 和 #51 的 yawn 进来之后谁都没被测过（和 #51 里
    `mask_envelope.collect()` 漏扫 `MENU_LIVE` 是同一个病：**覆盖清单一旦手写，
    新素材就不会自动进去，而闸门还是天天全绿**）。扫不到东西必须报错，
    不然这条判据就成了恒真的空气。
    """
    root = os.path.join(ROOT, "rig", "seq")
    names = sorted(n for n in os.listdir(root)
                   if os.path.isdir(os.path.join(root, n)) and not n.startswith("_"))
    if not names:
        raise SystemExit("!! %s 下一条序列都没有 —— 这条闸门在测空气" % root)
    return names


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or default_names()))
