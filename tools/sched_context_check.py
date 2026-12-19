# -*- coding: utf-8 -*-
"""调度器读语境的端到端检查（#23 的两条实锤 + 自主动作不许复活的钉子）。

跑法（必须用带 PySide6 的那个 python）：
  QT_QPA_PLATFORM=offscreen <项目 python> tools/sched_context_check.py

**为什么每条都要带对照组**：这几条全是"该发生的事没发生 / 不该发生的事发生了"。
只断言"修好了"的测试有个经典失效模式 —— 闸门条件根本就没被触发过，于是
`not sleeping` 永远为真、`greeted` 永远为假，测试绿得很稳定但什么也没验。
所以每条都配一个"旧行为必须失败"的正对照，先证明这台机器是活的。

**#62 之后这里的"闲置"怎么喂**：入睡/唤醒读的是整桌面空闲 `system_idle_seconds`，
不再是 `last_interaction`/`last_activity`。本文件把它桩成一只可调的假表 `PC`
（默认 0.0 = 电脑正在被用，谁都不许睡），`arm_pc()` 拨表。
`last_*` 现在只归动作池那条线管（`auto_play` 在这份配置里是关的）。

**#66 之后的分工**：这条只管到"她闭上眼"为止。闭上眼**之后**的身体（趴下 → 趴着打盹 →
被叫醒怎么起身）是另一条链，判据在 tools/sleep_chain_check.py；这里每个宿主都把
`_sleep_chain_step` 按住，理由见 `make_pet()` 里那段注释。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Signal                                # noqa: E402
from PySide6.QtCore import QObject                                # noqa: E402
from PySide6.QtWidgets import QApplication                              # noqa: E402

import gugugaga_skel as D                                              # noqa: E402

TMP = os.path.join(ROOT, "rig", "_check", "_sched_state.json")
FAILS = []
PETS = []          # 每个造出来的宿主要收尾停预热线程，见台账 #48
PC = [0.0]         # 假的"电脑距最后一次输入多少秒"；0 = 正在被用


def arm_pc(seconds):
    """拨那张假表。给个明确的名字，是为了让"这一条靠哪根线睡着"在代码里读得出来。"""
    PC[0] = float(seconds)


def chk(name, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + name + ("   " + detail if detail else ""))
    if not ok:
        FAILS.append(name)


def drive(app, seconds):
    """跑真实事件循环 seconds 秒（singleShot 只有在这种时候才会触发）"""
    t0 = time.time()
    while time.time() - t0 < seconds:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def make_pet(app):
    if os.path.exists(TMP):
        os.remove(TMP)
    cfg = D.load_config()
    cfg["bubble"] = False                 # 探针里不弹气泡窗
    cfg["sleep_after"] = 60.0
    # 动作池关掉：这条闸门守的是睡觉与招呼，开着会让 `drive()` 那几秒里
    # 冒出一条 sit_down —— 于是"睡着时眼睛挂上了前摇"读到的是帧序列的 NaN
    # （实测 2026-10-02 就是这么红的）。池本身由 tools/idle_clock_check.py 守。
    cfg["auto_play"] = False
    pet = D.GugugagaSkel(cfg)
    pet.state.energy = 80.0               # 别让 sleep_gate 把阈值砍到 45%，干扰判断
    pet.state.set_sleeping(False)
    # 新宿主默认"电脑正在被用"。不拨这张表的话，[4] 收尾时假表还停在 160s（冷），
    # [2] 里刚造出来的她第一拍就睡着，于是"wave 装好后 1.5s 内招呼送出"红在睡觉上
    # ——实测 2026-10-02。要她睡的节自己调 arm_pc(冷)。
    arm_pc(0.0)
    # 真机按键轮询会**随机**刷新 last_activity：[4] 里那 5 秒 drive 只要撞上一次
    # 环境按键，"哈欠打完顺势睡着"就红了 —— 红的是这台机器当时有人在敲键盘，不是产品。
    # 同一条处理在 tools/yawn_wiring_check.py 里早就有，这节新写时漏了（2026-10-02 补）。
    pet._poll_input = lambda dt: None
    # ---- 把"趴下 → 打盹"这条链按住在门口（台账 #66）----
    # [1b]/[1c] 量的是**眼睛前摇本身**：四档 alpha 的形状、以及"每一档都留在整帧底图上"。
    # 而那条链的第一拍就排在前摇走完的同一刻（2.90s），两者抢读同一个通道：帧序列在播时
    # `eye_l.alpha` 根本没有值（见 `live_alpha` 返回 NaN），`_idle_fast_ok` 也恒 False。
    # 不 stub 的话红的是"她把趴下的素材演出来了"，不是前摇坏了。
    # ★ 这是**分工**不是后门：链子本身由 tools/sleep_chain_check.py 逐条守着，那边跑的是
    #   没被 stub 的真 `_sleep_chain_step`。哪天这个方法被改名，这里这句赋值就会造出一个
    #   没人调用的新属性、真链子照样在 [1b] 里演出来 ⇒ 那四条立刻红，stub 藏不住失效。
    pet._sleep_chain_step = lambda: None
    app.processEvents()
    PETS.append(pet)
    return pet


def wake_up(pet):
    """走真 `pet.wake()`（生产路径），再多停一次动作。
    ★ 别再手工 `pet.sleeping = False` + `clear_hold()`：入睡前摇的作废代号只在
      `wake()` 里换，手工那套会让"醒来后眼睛必须睁开"这条断言测到空气。"""
    if pet.sleeping:
        pet.wake()
    pet.engine.stop_action()


def hold_depth(pet):
    """现在挂着的眼皮深度（0=全开，1=闭死）；没挂 hold 返回 None。"""
    h = pet.engine.hold
    return None if h is None or "eye_l.sy" not in h else round(1.0 - h["eye_l.sy"], 3)


def live_alpha(pet):
    """rig 的整帧待机路径**真正读走**的那个值（`eye_l.alpha`）。

    ★ 为什么判据必须落在这里而不是 hold 深度：`Rig._render_idle_front` 只贴底图 +
      4 只眼层，压扁（`sy`）根本不接，眼睛"闭没闭"完全由 alpha 决定；而
      深度→alpha 的曲线（`anim_skel.lid_alpha`）在深度 0.375 就饱和。
      旧版这条闸门断言的是 hold 里的 0.30/0.55/0.20/0.94，四档"目标"全对、
      画出来却是 0.20/0.0/0.47/0.0（台账 #50）—— 判据盯错了通道。
    """
    pose = pet.engine.nested()
    if "__frame" in pose:
        # 整帧序列在播：`SkelEngine.step` 遇到 FrameSeq 会跳过 `face_fix`（眼睛画在帧图
        # 里），这个通道此刻根本没有值。返回 NaN 而不是抛异常 —— 判据照样红
        # （任何和 NaN 的比较都是 False），但闸门不会中途死掉，后面的节还能跑完。
        # 开机那声招呼由 [0] 的 wait_settled 等掉，正常不该走到这里。
        return float("nan")
    return round(float(pose["eye_l"]["alpha"]), 4)


def wait_settled(pet, app, cap=25.0):
    """等开场那声招呼（`wave` 整帧序列）播完再开始测。

    两个理由：① 序列在播时 pose 里根本没有 `eye_l.alpha`（见 `live_alpha`）；
    ② `Rig._idle_fast_ok` 见到 `__frame` 恒返回 False，"睡着不许换脸"那条会被它误判。
    生产里这段只在开机跑一次，所以等掉它比给每条判据开后门干净。
    """
    t0 = time.time()
    while time.time() - t0 < cap:
        drive(app, 0.20)
        if pet._greeted and "__frame" not in pet.engine.nested():
            return True
    return False


def on_base(pet):
    """这一帧走的是整帧底图快路径吗（False = 掉回 19 层骨骼老皮 = 换脸）。"""
    return bool(pet.rig._idle_fast_ok(pet.engine.nested()))


def max_alpha(pet, app, secs=0.6):
    """这段时间里眼睛**最睁**的那一帧。

    为什么取最大值而不是某个采样点的瞬时值：醒着的待机自己会眨眼（一次约 0.155s、
    间隔 1.2~5s），单点读数可能正好落在眨眼里 —— 那是生理，不是陈档落地（实测踩过：
    唤醒后单点读到 0.867，判据以为自己红了）。取最大值照样挡得住守卫 ① 失效：
    陈档一旦把 hold 挂回来，读数就被钉在那一档的 alpha（0.70/0.38/0.62）上，
    最大也上不了 0.9。
    """
    best = -1.0
    t0 = time.time()
    while time.time() - t0 < secs:
        app.processEvents()
        time.sleep(0.01)
        best = max(best, live_alpha(pet))
    return best


def near(v, target, tol=0.02):
    """深度按容差判。浮点相等太脆（round 前是 1-0.7 这种数）。"""
    return v is not None and abs(v - target) <= tol


# ================================================================ 1. 电脑在用不该睡着
def test_sleep(pet, app):
    print("\n[1] 电脑还在被用，她不该睡着（入睡读整桌面空闲，不再读『没人碰她』）")
    sec = pet.state.sleep_gate(pet.cfg["sleep_after"])
    chk("闸门本身是活的：sleep_after 生效", sec > 0, "阈值 %.0fs" % sec)

    # ---- 正对照：电脑冷下来 → 必须睡着。不睡着说明这条测试是恒真的 ----
    wake_up(pet)
    arm_pc(300.0)
    pet.last_interaction = pet.last_activity = time.time() - 300.0
    pet._maybe_sleep(0.1)
    chk("正对照：电脑 300s 没输入 → 确实睡着", pet.sleeping)
    if not pet.sleeping:
        chk("（后续判定失去意义，先修这条）", False)
        return

    # ---- #62 的正主：正常用电脑、只是没理她 ----
    # 这一条以前是"你打字打到一半 → 不睡"，靠的是 `last_activity`；#62 之后判据换了
    # 通道，同一个观感缺陷现在长这样：你在敲键盘（鼠标也在动），一小时没碰她。
    wake_up(pet)
    arm_pc(0.0)                              # 整桌面刚刚还有输入
    pet.last_interaction = time.time() - 300.0
    pet.last_activity = time.time() - 3.0
    pet._maybe_sleep(0.1)
    chk("★ 你正在用电脑（pc_idle=0）+ 一小时没碰她 → 不睡着", not pet.sleeping,
        "旧写法会睡=%s（读 last_interaction，300s ≥ %.0fs）"
        % ((time.time() - pet.last_interaction) >= sec, sec))
    wake_up(pet)

    # ---- [1b] 入睡前摇（台账 #50）：眼睛分档沉下去，不是啪一下闭死 ----
    # 全部判据都要 drive() 跑真事件循环：分档是 QTimer.singleShot 排的，
    # 不跑循环就只看到第一档，那等于什么都没测（同一个坑在 #49 犯过两次）。
    # ★ 断言读的是 `live_alpha`（rig 真读走的那个数），不是 hold 里的深度 ——
    #   旧版只断深度，四档目标全对、画出来塌成两档，闸门照样全绿（#50 的根因）。
    print("\n[1b] 入睡前摇：半闭 → 再沉 → 撑回去 → 闭上，全程只动眼通道")
    arm_pc(300.0)                       # 这一节要她**留在**睡着：电脑必须一直读着冷
    t0 = time.time()
    pet._fall_asleep()
    ramp = [(0.70, 0.30), (0.38, 0.70), (0.62, 0.80), (0.00, 1.40)]
    acts, base_flags = [], []
    for want, settle in ramp:
        drive(app, settle)
        acts.append(live_alpha(pet))
        base_flags.append(on_base(pet))
    a0, a1, a2, a3 = acts
    chk("第1档还看得出**睁着**（alpha ≥ 0.55）", a0 >= 0.55,
        "实测 %.3f（旧版这里已经是 0.20 = 一上来就快闭死）" % a0)
    chk("第2档比第1档更沉", a1 < a0 - 0.08, "%.3f → %.3f" % (a0, a1))
    chk("第3档：她撑回去一下（比第2档更开）", a2 > a1 + 0.08, "%.3f → %.3f" % (a1, a2))
    chk("第4档真的闭上（≤ 0.02）", a3 <= 0.02, "%.3f" % a3)
    chk("四档互不相同（旧版第 2、4 档是同一张图 0.0/0.0）",
        len(set(acts)) == 4, str(acts))
    chk("整条链落在 2.6~3.6s（要慢得过'啪一下'，又不能拖成卡住）",
        2.6 <= time.time() - t0 <= 3.6, "%.2fs" % (time.time() - t0))
    keys = sorted(pet.engine.hold or {})
    chk("前摇全程只动眼/瞳通道（动到别的骨骼=睡着换脸）",
        all(k.split("_")[0] in ("eye", "iris") for k in keys), str(keys))
    chk("每一档都留在整帧底图上（睡着不许掉回老皮）", all(b for b in base_flags),
        str(base_flags))

    # ---- 中途被唤醒：剩下的档位不许再落地（守卫 ①：`sleeping`）----
    pet._fall_asleep()
    drive(app, 0.50)
    arm_pc(0.0)                         # "她醒了"= 你回到了键盘前；不拨这张表的话
                                        #   下一拍 `_maybe_sleep` 就因为她"电脑还冷着"再躺回去，
                                        #   量的就不是守卫 ① 而是入睡判据
    pet.wake()
    chk("唤醒当场 hold 已清空", pet.engine.hold is None)
    drive(app, 2.90)
    peak = max_alpha(pet, app)
    chk("唤醒 2.9s 内后几档没落地（眼睛必须重新睁得开）",
        pet.engine.hold is None and peak > 0.90,
        "深度 %s / 最睁 alpha %.3f（删掉守卫 ① → 陈档落回闭上）"
        % (hold_depth(pet), peak))
    chk("唤醒后没偷偷再睡着", not pet.sleeping)
    wake_up(pet)

    # ---- [1c] 睡→醒→马上再睡：单独验守卫 ②（作废代号）----------------
    # 为什么 [1b] 那四条测不到守卫 ②：唤醒之后不再睡的话，守卫 ① 一个人就把
    # 陈档全挡了 —— 把 `wake()` 里换代号那行删掉照样全绿（实测红 0 条），所以
    # 那行本身是死代码（已删，见 gugugaga_skel.py 里的注）。要单独验守卫 ②，必须让
    # `sleeping` 重新为真 ⇒ 让两沓前摇叠在一起：第二沓从第一沓的 t=0.30 起跑，
    # 两沓的时刻因此错开（绝对时刻，第一沓 0/0.70/1.50/2.90、第二沓 0.30/1.00/1.80/3.20）：
    #   本沓该读到   0.70 / 0.38 / 0.62 / 0.00
    #   陈档会顶成  0.38 / 0.62 / 0.00
    # 三个采样点各取"陈档已过、本档未到"的窗正中，删掉守卫 ② 就会读到陈档的 alpha。
    print("\n[1c] 睡→醒→马上再睡：上一次前摇的陈档不许插队")
    arm_pc(300.0)                       # 两沓前摇都得在她睡着的状态下跑，理由见 [1b]
    pet._fall_asleep()
    drive(app, 0.30)
    pet.wake()
    pet._fall_asleep()
    drive(app, 0.65)
    s1 = live_alpha(pet)
    chk("t≈0.95 还停在第一档 0.70（陈档没抢跑）", near(s1, 0.70, 0.08),
        "实测 %.3f；删掉守卫 ② → 0.38" % s1)
    drive(app, 0.80)
    s2 = live_alpha(pet)
    chk("t≈1.75 第二档 0.38 正常落地", near(s2, 0.38, 0.08),
        "实测 %.3f；删掉守卫 ② → 0.62" % s2)
    drive(app, 1.40)
    s3 = live_alpha(pet)
    chk("t≈3.15 第三档 0.62 没被顶成闭死", near(s3, 0.62, 0.08),
        "实测 %.3f；删掉守卫 ② → 0.00" % s3)
    drive(app, 0.45)
    s4 = live_alpha(pet)
    chk("叠睡这一沓自己也会走到闭上", s4 <= 0.02, "实测 %.3f" % s4)
    chk("叠睡期间没被唤醒弄醒", pet.sleeping)
    wake_up(pet)


# ================================================================ 4. 困的时间线（台账 #58）
def test_timeline(pet, app):
    """电脑 60s 没人用 → 自己打个哈欠（不睡）；到 sleep_after → 顺势闭上。一段闲置只打一个。

    为什么要有这一节：#50/#51 把"困"演出来了，但**默认参数下根本走不到** ——
    入睡要停手 300s、哈欠还要精力 ≤50，而醒着每小时只掉 25 点，两个条件互斥。
    这一节钉的是"演得到"，[1b] 钉的是"演得好"。
    #62 之后这里的"闲"读的是整桌面空闲（`arm_pc`），不是"没碰她"。
    """
    from core import state as S
    print("\n[4] 困的时间线：先打哈欠再睡，一段闲置只打一个")
    chk("默认阈值 yawn_after < sleep_after，且都在 3 分钟内",
        0 < D.DEFAULT_CONFIG["yawn_after"] < D.DEFAULT_CONFIG["sleep_after"] <= 180,
        "%.0fs / %.0fs（原来是 没有 / 300s）"
        % (D.DEFAULT_CONFIG["yawn_after"], D.DEFAULT_CONFIG["sleep_after"]))
    mins = (80.0 - 50.0) / S.ENERGY_AWAKE
    chk("醒着从 80 掉到'困得要打哈欠'(<50) 不超过 45 分钟", mins <= 45.0,
        "%.0f 分钟（原来 0.42/分 ⇒ 71 分钟，一整个下午都进不去）" % mins)

    # 前面几节为了快进把 sleep_after 压到 60s，这一节要验的就是**出厂那组数**，
    # 所以把默认值装回去（yawn_after 60 < sleep_after 150，70s 闲置才落在中间）。
    old = dict(pet.cfg)
    pet.cfg["sleep_after"] = float(D.DEFAULT_CONFIG["sleep_after"])
    pet.cfg["yawn_after"] = float(D.DEFAULT_CONFIG["yawn_after"])
    pet.rig.load_seq("yawn")
    chk("前提：yawn 序列真的装好了（没装好她会跳过哈欠直接睡）",
        pet.rig.seqs.get("yawn") is not None)

    # ---- 正对照：把 yawn_after 关掉，同样的闲置时长就不该打哈欠 ----
    # 没有这条，下面的"打了个哈欠"可能只是恒真（阈值判断写死成 play 也照样绿）。
    wake_up(pet)
    pet.state.energy = 80.0
    pet.cfg["yawn_after"] = 0.0
    pet._yawn_at = 0.0
    arm_pc(70.0)                        # 电脑冷了 70s：够哈欠（60s），不够睡（90s）
    pet._maybe_sleep(0.1)
    chk("正对照：yawn_after=0 时 70s 闲置不打哈欠",
        getattr(pet.engine.action, "tag", "") != "yawn",
        "在放=%s" % getattr(pet.engine.action, "name", "None"))
    chk("同一组数据下她也还没睡着（证明 70s 只够哈欠、不够睡）", not pet.sleeping)
    pet.cfg["yawn_after"] = float(D.DEFAULT_CONFIG["yawn_after"])

    # ---- 数一遍真的播了几次 yawn（不是"看起来在放"）----
    wake_up(pet)
    plays, real_play = [], pet.play

    def counted(act, *r, **k):
        plays.append(getattr(act, "name", "?"))
        return real_play(act, *r, **k)

    pet.play = counted
    try:
        pet._yawn_at = 0.0
        arm_pc(70.0)
        pet._maybe_sleep(0.1)
        now = pet.engine.action
        chk("闲到 60s 她自己打个哈欠（**真挂在她身上**，不只是调了一次 play）",
            getattr(now, "tag", "") == "yawn",
            "在放=%s / plays=%s" % (getattr(now, "name", "None"), plays))
        chk("只是打个哈欠，**还没睡**", not pet.sleeping)

        act1 = pet.engine.action
        for _ in range(30):
            pet._maybe_sleep(0.1)
        chk("连调 30 次仍是同一个哈欠对象（没被每帧从头重播）",
            pet.engine.action is act1, str(plays))

        # 哈欠还在演就到点了：不许从半路砍掉（`_fall_asleep()` 开头会 stop_action）
        arm_pc(160.0)
        pet._maybe_sleep(0.1)
        chk("哈欠演到一半就跨过入睡阈值 → 不砍，等它收尾",
            not pet.sleeping and pet.engine.action is act1,
            "sleeping=%s 在放=%s" % (pet.sleeping, getattr(pet.engine.action, "name", "None")))

        drive(app, 5.0)                       # 让哈欠自己播完，_tick 会接上入睡
        why = ("pc_idle %.0fs / 阈值 %.0fs / _quiet=%s / 精力 %.0f / 在放=%s"
               % (PC[0], pet.state.sleep_gate(pet.cfg["sleep_after"]), pet._quiet,
                  pet.state.energy,
                  getattr(pet.engine.action, "name", "None")))
        chk("哈欠打完顺势睡着", pet.sleeping, why)
        chk("整段闲置只播了**一个**哈欠（前戏和预戏不重复）",
            plays.count("yawn") == 1, str(plays))
        chk("睡着时眼睛确实挂上了前摇的 hold", pet.engine.hold is not None,
            "alpha %s ／ %s" % (live_alpha(pet), why))
    finally:
        pet.play = real_play
        pet.cfg.update(old)
    wake_up(pet)


# ================================================================ 2. 招呼不等帧序列
class _NeverDone(QObject):
    """一个永远不 finished 的预热线程替身（模拟慢盘 / 被卡住）"""
    finished = Signal()
    MAX_PARALLEL = 4

    def __init__(self, rig, loader=None):
        super().__init__()

    def start(self):
        pass

    def isRunning(self):
        return False

    def request_stop(self):
        pass

    def wait(self, ms=0):
        return True


def test_greet(app):
    """招呼的新契约（2026-09-29 改）：押在「wave 序列真的装好了」上。

    原来这条测的是"不等预热也要准时打招呼"，因为那会儿播的是骨骼 `wave_loop`。
    现在骨骼触发全下架了：没装好就播 = `Rig.render` 在主线程同步读 121 张 PNG，
    开场卡死 3~4 秒；播骨骼版 = 开场先换一次脸。所以判定反过来 ——
    **序列没就绪时她必须按着不动**，就绪后 600ms 内送出，而且播的是整帧序列。
    """
    print("\n[2] 见面招呼等 wave 就绪，播整帧序列，预算用完就收手")
    real = D._SeqWarmer
    D._SeqWarmer = _NeverDone
    try:
        pet = make_pet(app)
        # Hold the actual async decoder as well as the compatibility prewarm facade.
        import threading
        loading_gate = threading.Event()
        decode = pet._loader.decoder
        def held(meta, cancelled):
            loading_gate.wait()
            return None if cancelled() else decode(meta, cancelled)
        pet._loader.decoder = held
        chk("前提：预热线程被替身挡住，wave 确实没装",
            pet.rig.seqs.get("wave") is None)

        t0 = time.time()
        drive(app, 6.0)
        chk("序列没就绪 → 6s 内绝不播（不让主线程同步读 121 张 PNG）",
            not pet._greeted, "%.2fs，在放=%s"
            % (time.time() - t0, getattr(pet.engine.action, "name", "None")))
        chk("等待期间在烧重试预算而不是白挂着", pet._greet_left < 40,
            "剩余 %d" % pet._greet_left)

        # ---- 就绪 → 下一轮轮询就该招呼 ----
        pet.rig.load_seq("wave")          # 真的读一遍，顺带验证帧路径通
        drive(app, 1.5)
        cur = pet.engine.action
        chk("wave 装好后 1.5s 内招呼送出", pet._greeted)
        chk("播的是整帧序列 wave（不是骨骼 wave_loop）",
            cur is not None and cur.name == "wave",
            "%s / %s" % (getattr(cur, "name", "None"), type(cur).__name__))

        # ---- 正对照：旧接线（挂 _warmer.finished）在这儿永远不触发 ----
        pet._greeted = False
        pet._greet_left = 6
        w = _NeverDone(pet.rig)
        w.finished.connect(pet._greet_once)      # ← 这一行就是原来的 bug
        drive(app, 3.0)
        chk("正对照：挂在 warmer.finished 上时不会招呼", not pet._greeted)

        # ---- 预算用完：认输，但别在她身上永远挂定时器 ----
        pet._greeted = False
        pet._greet_left = 0
        pet._greet_once()
        chk("重试预算用完 → 认了，_greeted 置真，不再挂定时器", pet._greeted)
        pet.timer.stop()
    finally:
        if 'loading_gate' in locals():
            loading_gate.set()
        D._SeqWarmer = real


# ================================================================ 3. 自发动作的边界
def test_still(pet):
    print("\n[3] 自发动作只剩动作池那一条路（老的那三个方法不许长回来）")
    # 这一节的标题以前是"主循环里已经没有自主动作"。#62 把它改窄了：现在**允许**她
    # 自己动（电脑还在用、只是没人碰她时从池里随机演一条整帧序列），
    # "该不该自己动、动的是哪条"由 tools/idle_clock_check.py 的 [4] 守；
    # 这里只钉接口：被砍掉的那三个**骨骼**方法和 autonomous 配置项不许悄悄长回来——
    # 长回来一次，屏幕上就是新脸/老脸来回跳（原因见 gugugaga_skel 的「自主行为」注释）。
    chk("GugugagaSkel 不再有 _maybe_autonomous / _start_walk / _walk_step",
        not any(hasattr(pet, m) for m in
                ("_maybe_autonomous", "_start_walk", "_walk_step")))
    chk("配置里已经没有 autonomous 这一项",
        "autonomous" not in D.DEFAULT_CONFIG, str(sorted(D.DEFAULT_CONFIG)))


def main():
    if os.path.exists(TMP):
        os.remove(TMP)
    D.STATE_PATH = TMP                     # 别把用户真存档写脏
    # 睡觉路径开头就被 `_quiet` 短路（`gugugaga_skel.py:605`），而 `_quiet` 每 tick 现读
    # Win32 前台窗口。不钉死的话，这台机器上恰好有个全屏窗口 ⇒ [4] 那两条"她该睡了"
    # 判据就红，红的是环境，不是代码。第一版就是这么红的（2026-10-02）。
    D.is_fullscreen_video = lambda: False
    # 入睡/唤醒那根线桩成假表（默认 0 = 电脑正在被用）：不钉死的话 [1] 读的是这台
    # 机器此刻真有多忙，红的是环境不是代码。桩在**产品读的那个名字**上。
    D.system_idle_seconds = lambda: PC[0]
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)

    pet = make_pet(app)
    print("\n[0] 前提")
    chk("开场招呼播完了，接下来读到的是待机管线（不是帧序列）",
        wait_settled(pet, app))
    test_sleep(pet, app)
    test_timeline(pet, app)
    test_greet(app)
    pet2 = make_pet(app)
    test_still(pet2)
    pet.timer.stop()
    pet2.timer.stop()

    print("\n判定:", "全部通过" if not FAILS else "失败 %d 条: %s" % (len(FAILS), FAILS))
    # 收尾必须停预热线程：drive() 里跑过事件循环，`singleShot(1200, _warm_seqs)` 已经点火。
    # 线程还在跑时 Python 先回收它包着的 QThread，PySide6 直接 abort => 判据全绿但退出码
    # 0xC0000409。同一条收尾正式入口用的是 aboutToQuit→stop_warmup，见台账 #48。
    for p in PETS:
        p.stop_warmup()
    if os.path.exists(TMP):
        os.remove(TMP)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
