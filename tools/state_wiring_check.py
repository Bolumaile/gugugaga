# -*- coding: utf-8 -*-
"""状态层接线的端到端检查：不是验 state.py 的算术，是验 gugugaga_skel 真的在用它。

跑法（必须用带 PySide6 的那个 python）：
  QT_QPA_PLATFORM=offscreen <项目 python> tools/state_wiring_check.py

**为什么单独一个文件**：core/state.py 自己测得再干净，也挡着三种接线事故——
① 忘了在某个交互点记账（好感永远不涨）；② 在 play() 里记了账又把
last_interaction 顺手刷了，于是她永远睡不着；③ 状态量算出来了，但消费方
（睡闸、困倦眨眼、台词类别）读的是别的数。这三种只有把真的 GugugagaSkel 立起来才看得见。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication                    # noqa: E402

import gugugaga_skel as D                                         # noqa: E402
from core import actions_skel as A                            # noqa: E402
from core.anim import Priority                                # noqa: E402

TMP = os.path.join(ROOT, "rig", "_check", "_wiring_state.json")
FAILS = []


def chk(name, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + name + ("   " + detail if detail else ""))
    if not ok:
        FAILS.append(name)


def main():
    if os.path.exists(TMP):
        os.remove(TMP)
    D.STATE_PATH = TMP                       # 别把用户真存档写脏
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    cfg = D.load_config()
    cfg['continuous_play'] = False  # Explicitly test intermittent timing/accounting; continuous mode has its own suite.
    cfg["sleep_after"] = 300.0
    cfg["bubble"] = False                    # 探针里不弹气泡窗
    cfg["companion"] = False                 # 否则跑探针时有人在敲键盘就会顶出
    cfg["idle_talk"] = False                 #   typing_loop，把 [5]"她只演动作池"判成失败
    pet = D.GugugagaSkel(cfg)
    # Force-play accounting requires a ready action, never implicit GUI disk decoding.
    assert pet.rig.load_seq("wave") is not None
    app.processEvents()

    st = pet.state
    chk("GugugagaSkel 起来了并挂了个 PetState", hasattr(st, "affection"), repr(st))

    # ---- 1. 点击要真的记账，而且要算"被搭理" ----
    a0, m0, li0 = st.affection, st.mood, st.last_interaction
    for _ in range(20):
        pet._handle_click("head")
        pet.engine.stop_action()
        time.sleep(0.002)
    chk("摸头 20 次 → 好感上涨", st.affection > a0 + 5, f"{a0:.1f} → {st.affection:.1f}")
    chk("摸头 20 次 → 心情上涨", st.mood > m0, f"{m0:.1f} → {st.mood:.1f}")
    chk("摸头刷新了 last_interaction（真交互才算数）", st.last_interaction > li0)

    # ---- 2. 她自己动不能冒充"用户在搭理她" ----
    # 这条最要命：play() 里记账时若顺手 touch 了一下，last_interaction 会被
    # 她自己播的动作一直刷新（自主小动作已删，但陪打字 / 菜单动作同样
    # 走 play()），_maybe_sleep 的阈值永远到不了。
    # 用例换成整帧的「挥手」：骨骼动作 2026-09-29 全下架了，探针该拿运行时
    # 真的会播的那几条当样本。
    li1 = st.last_interaction
    e_before = st.energy
    for _ in range(5):
        pet.play(A.wave_video(), Priority.AUTONOMOUS, force=True)
        pet.engine.stop_action()
    chk("她自己挥手：精力照扣，但 last_interaction 一动不动",
        st.energy < e_before and st.last_interaction == li1,
        f"精力 {e_before:.1f}→{st.energy:.1f}  last_interaction {li1:.3f}→{st.last_interaction:.3f}")

    # ---- 3. 睡觉 / 醒来要改精力 ----
    # 精力先摆到 20 再睡：这条断言要的是"+50"的余量，接着上一段的自然值就变成
    # "上一段扣得够狠"的隐式依赖（换成整帧「挥手」只扣 1.5/次，余量立刻不够）。
    st.energy = 20.0
    pet._sleep_now()
    chk("强制睡觉 → 状态层知道她在睡", st.sleeping and pet.sleeping)
    e0 = st.energy
    for _ in range(60):
        st.tick(30.0)                        # 睡 30 分钟
    chk("睡 30 分钟精力回涨", st.energy > e0 + 50, f"{e0:.1f} → {st.energy:.1f}")
    pet.wake()
    chk("叫醒 → 状态层同步醒来", (not st.sleeping) and (not pet.sleeping))

    # ---- 4. 菜单动作要扣体力（循环闭合的那一半） ----
    # 用例同样换成运行时真在菜单里的那条（A.MENU_LIVE 的「挥手」）。
    pet.state.energy = 80.0
    e1 = pet.state.energy
    pet.do_action(A.wave_video)
    chk("点菜单「挥手」→ 精力被扣掉", pet.state.energy < e1,
        f"{e1:.1f} → {pet.state.energy:.1f}")
    li2 = pet.state.last_interaction
    time.sleep(0.01)
    pet.play(A.blink_double(), Priority.AUTONOMOUS, force=True)
    chk("ACTION_EFFECT 表里没有的动作不产生副作用",
        pet.state.last_interaction == li2)

    # ---- 5. 没人碰她时，她只许演动作池里的整帧序列（#62 换过契约）----
    # 这节的标题以前是"她不该自己动起来"，那是 #38 的契约（自主小动作全删）。
    # #62 把它换窄不换松：电脑还在被用、只是没人碰她 → 每隔一段从一个**只装整帧序列**
    # 的池子里随机演一条。于是这里守的不再是"零动作"，而是三条边：
    #   ① 区间没到不许动（闹钟是她自己排的，不是每帧现算出来的）；
    #   ② 冒出来那条必须出自 AUTO_PLAY_SEQS —— 池外只要有一条骨骼动作，那一帧就过不了
    #     Rig._idle_fast_ok，掉回 19 层骨骼全量渲染，屏幕上就是"新脸/老脸来回跳"；
    #   ③ 一个区间只演一条，不许每帧重挑（画面 = 抽着抬手）。
    # "读的是哪根时间线""为什么把 hop/yawn 排除在池外"由 tools/idle_clock_check.py [4] 守。
    pet._greeted = True                    # 启动招呼是 EMOTE，不算自主动作，别混进来
    pet.engine.stop_action()
    # 环境泄漏必须钉死，否则"她该不该动"量的就是这台机器（台账 #44/#48 同一类坑）：
    #   真机按键轮询每 ~2s 刷一次 last_activity → 无聊计时永远走不到；
    #   真机桌面空闲读数把这条推到入睡那侧 → 动作池自己就不演了。
    pet._poll_input = lambda dt: None
    D.system_idle_seconds = lambda: 0.0
    D.is_fullscreen_video = lambda: False    # _quiet=True 会把动作池整条短路
    pet.cfg["auto_play_after"] = 2.0       # 出厂节拍 24~48s；缩到秒级只为跑得完，判据不变
    # 预热是真后台线程：它没跑完时她**故意**不演（宁可不演也不能在主线程同步读 PNG）。
    # 这里先把池子素材真读一遍，否则 ② 的"她确实自己演了"红在磁盘快慢上。
    for _n, _f in pet.AUTO_PLAY_SEQS:
        pet.rig.load_seq(_n)

    def watch(seconds):
        """跑 seconds 秒真主循环：数挂着动作的帧、见过哪些名字、换过几个动作对象。"""
        pet.timer.start(16)
        t0, n, names, objs = time.time(), 0, [], []
        try:
            while time.time() - t0 < seconds:
                app.processEvents()
                a = pet.engine.action
                if a is not None:
                    n += 1
                    if getattr(a, "name", None) not in names:
                        names.append(a.name)
                    if not objs or objs[-1] is not a:
                        objs.append(a)
                time.sleep(0.005)
        finally:
            pet.timer.stop()
        return n, names, len(objs)

    # 正对照①：这段计数是活的 —— 手动塞一条动作进去，它必须数到东西。
    # 没有这一段的话下面的"0 帧"也可能是因为根本没在跑主循环。
    pet.play(A.wave_video(), Priority.AUTONOMOUS, force=True)
    n_ctl, _, _ = watch(1.5)
    chk("正对照：她自己挥手时这段确实数得到动作", n_ctl > 0, "%d 帧" % n_ctl)

    # 正对照②：池子这条路本身是活的 —— ① 那条"区间没到"红的时候，得能分清
    # 是"闹钟没响"还是"整个功能没接上"。
    pet.engine.stop_action()
    pet._play_next_at = 0.0
    pet.last_interaction = pet.last_activity = time.time() - 999.0
    busy_ctl, pool_names, _ = watch(1.5)
    chk("正对照：无聊够了她确实自己演一条", busy_ctl > 0, "%d 帧 / %s" % (busy_ctl, pool_names))
    chk("★ 演的是动作池里那条（池外=有人绕过白名单塞了动作进来）",
        bool(pool_names) and set(pool_names) <= {n for n, _ in pet.AUTO_PLAY_SEQS},
        str(pool_names))
    # 注：**池子本身只许装整帧序列**这条不在这里判 —— 那是清单定义，
    # 由 tools/idle_clock_check.py [4a] 直接对着 AUTO_PLAY_SEQS 钉（hop/yawn 也在那儿排除）。

    # ---- ① 区间没到不许动 ------------------------------------------------
    pet.engine.stop_action()
    pet._play_next_at = 0.0
    pet.last_interaction = pet.last_activity = time.time()   # "刚刚才理过她"
    busy, seen, swaps = watch(1.2)
    chk("★ 无聊区间（2.0s）没到 → 一条都不许冒（闹钟不是每帧现算的）", busy == 0,
        "%d 帧有动作 / %s" % (busy, seen))

    # ---- ③ 一个区间只演一条，不许每帧重挑 -------------------------------
    pet.engine.stop_action()
    pet._play_next_at = 0.0
    pet.last_interaction = pet.last_activity = time.time() - 999.0
    busy, seen, swaps = watch(1.2)
    chk("★ 这一段里她只换到**一个**动作对象（每帧重挑=抽着抬手）", swaps == 1,
        "%d 个对象 / %s" % (swaps, seen))
    # 反向：菜单里那条开关关掉之后她就该彻底不动（这条也顺手钉住"关"这一半的接线，
    # 旧契约"她什么都不演"到此作废，别再照抄回来）。
    pet.cfg["auto_play"] = False
    pet.engine.stop_action()           # 上一条 wave 还在演（4.04s），不清掉就分不清
                                       #   "开关没接上"和"还在播上一段"
    pet._play_next_at = 0.0
    pet.last_interaction = pet.last_activity = time.time() - 999.0
    busy, seen, _ = watch(1.2)
    chk("★ auto_play=False 时她一条自己演的动作都不冒", busy == 0,
        "%d 帧 / %s" % (busy, seen))

    # ---- 6. 存盘 ----
    chk("save() 写得出、读得回", pet.state.save(force=True) and os.path.exists(TMP))
    import json
    raw = json.load(open(TMP, encoding="utf-8"))
    chk("存档里三个量都在 0..100",
        all(0 <= raw[k] <= 100 for k in ("mood", "energy", "affection")), str(raw))

    # ---- 7. 状态面板不炸 ----
    try:
        pet._say_state()
        chk("右键菜单「她现在的状态」能出字", bool(pet.state.describe()[0]),
            " / ".join(pet.state.describe()))
    except Exception as e:                                   # noqa: BLE001
        chk("右键菜单「她现在的状态」能出字", False, repr(e))

    # ---- 8. 跑 2 秒真主循环，确认 _tick 里没有属性错误 ----
    pet.timer.start(16)
    t0 = time.time()
    while time.time() - t0 < 2.0:
        app.processEvents()
        time.sleep(0.005)
    chk("主循环跑 2 秒不炸", True)

    pet.stop_warmup()
    print("\n判定:", "全部通过" if not FAILS else f"{len(FAILS)} 条失败 -> {FAILS}")
    if os.path.exists(TMP):
        os.remove(TMP)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
