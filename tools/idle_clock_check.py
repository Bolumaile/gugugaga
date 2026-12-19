# -*- coding: utf-8 -*-
"""两条时间线的接线检查：「没人碰她」和「电脑没人用」是两个不同的数。

跑法（必须用带 PySide6 的那个 python）：
  QT_QPA_PLATFORM=offscreen <项目 python> tools/idle_clock_check.py

为什么加这条（用户原话：正常使用电脑的话 2 分钟不碰她是很正常的事情）：
上一版的困意只读**一根**线 —— `max(last_interaction, last_activity)`，而这两个字段
只被"按键"和"碰她"刷新（`InputWatcher` 用的是 GetAsyncKeyState，**不含鼠标移动**）。
于是"你在用电脑、只是没理她"和"电脑根本没人用"在她身上是同一件事，
正常干活干到第 150 秒她就闭眼。新模型把它们拆开：

  * 电脑整体无输入（`GetLastInputInfo`）→ 才允许犯困/闭眼/睡觉；
  * 电脑在用但没碰她 → 每隔一段时间从整帧动作池随机演一条；
  * 一有输入 → 立刻睁眼活过来。

这条闸门守的都是"代码看起来完全合理但等于没接"的失效：
  * 判据读错通道：电脑正在用（pc_idle=0）她却照样睡 —— 就是被否决的那版；
  * 只改了"睡"没改"醒"：睡着之后你回来动一下鼠标，她还闭着眼；
  * 动作池里混进骨骼动作 ⇒ 一播就过不了 `Rig._idle_fast_ok`，掉回 19 层老皮换脸；
  * 池子里的名字没预热就 play ⇒ `Rig.render` 在主线程同步读几十张 PNG，整个窗口卡住；
  * 每帧重挑一个动作 ⇒ 她抽搐着抬手，而不是"每隔一段时间演一条"。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication              # noqa: E402

import gugugaga_skel as D                               # noqa: E402
from core import watcher as W                            # noqa: E402
from core.anim_skel import FrameSeq                      # noqa: E402

TMP = os.path.join(ROOT, "rig", "_check", "_wiring_idle.json")
FAILS = []
PETS = []
CFG = {}


def chk(name, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + name + ("   " + detail if detail else ""))
    if not ok:
        FAILS.append(name)


def make_pet(app, **over):
    cfg = dict(CFG)
    cfg.update(over)
    pet = D.GugugagaSkel(cfg)
    pet._greeted = True                  # 开场挥手会混进被测动作
    pet._poll_input = lambda dt: None    # 真机按键轮询会随机刷新 last_activity
    # `__init__` 里 `self.timer.start(16)` 就开始了。停掉：一只宿主的 `_tick` 要渲一整帧，
    # 前面攒下的几只一起跑能把一次 `processEvents()` 拖到 145ms 以上（实测），
    # 于是"按墙上时钟泵 0.15 秒"的 loop() 一拍都没轮到被测的这只 —— 见 loop() 的注释。
    pet.timer.stop()
    PETS.append(pet)
    return pet


def drive(app, seconds):
    """只泵事件：让 QTimer.singleShot 那套档位跑起来，不动她的动作。"""
    t0 = time.time()
    while time.time() - t0 < seconds:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


def loop(pet, app, seconds, min_ticks=4, probe=None):
    """跑**她自己的**主循环，并数出真跑了多少拍。
    动作只有 `engine.step()` 才会往前走，手工调一次 step() 也能往前走，
    但那样"每帧重挑动作"这类失效就被绕过了。

    `probe()` 每拍调一次（挂在同一个 `timeout` 上、排在产品那一拍之后），
    用来把"这一帧她实际挂着什么"取出来 —— 判断"每帧重挑"只能靠逐拍采样，
    事后只看最后一帧会把中间那几十条全漏掉。

    ★ 为什么数拍数：上一版只按墙上时钟泵满 `seconds` 就返回，结果 [3] 第一例
    "她没醒"其实是"她压根没跑"——同一进程里前面几只宿主的定时器都在跑，
    一次 `processEvents()` 吃掉 145ms，0.15 秒的循环一轮就到期，被测的这只
    0 拍。断言"坏事没发生"必须先证明"我有机会发生"，所以跑不满拍数就当场红。

    计数给同一个信号**再挂一个槽**：不能包 `_tick` —— `timeout` 连的是 `__init__`
    里取出的那个绑定方法，事后往类上套的包装不在链路上（我拿它数出过假的 0）。
    """
    ticks = []
    obs = []

    def slot():
        ticks.append(1)
        if probe is not None:
            obs.append(probe())

    pet.timer.timeout.connect(slot)
    pet.timer.start(16)
    t0 = time.time()
    try:
        while True:
            app.processEvents()
            time.sleep(0.002)
            el = time.time() - t0
            if el >= seconds and len(ticks) >= min_ticks:
                break
            if el > seconds * 12 + 2.0:
                break
    finally:
        pet.timer.stop()
        pet.timer.timeout.disconnect(slot)
    app.processEvents()
    if len(ticks) < min_ticks:
        chk("★ loop() 真跑了主循环（跑够了才谈得上'她没反应'）", False,
            "墙钟 %.2fs 里只推进 %d 拍（要 %d 拍）—— 上面的断言测的是"
            "'我没让她跑'，不是她的行为" % (time.time() - t0, len(ticks), min_ticks))
    loop.ticks = len(ticks)
    return obs


def collapse(seq):
    """把逐拍采样压成"换了几个对象"的序列（连续同一个只留一次，None 也算一种状态）。"""
    out = []
    for x in seq:
        if not out or out[-1] is not x:
            out.append(x)
    return out



def clocks(pet, pc=0.0, touched_ago=999.0):
    """把两条时间线摆到位。

    `pc` = 电脑整体多久没输入了；`touched_ago` = 多久没碰她。两个数**故意分开给**，
    因为这条闸门要守的就是"它们不再被当成同一个数"。
    `_yawn_at` 推回很久 = "这是一段**新**的闲置"，否则 #58 那道 120s 冷却会让第二轮
    跳过哈欠直接闭眼 —— 那是设计如此，不是这条要抓的失效。
    """
    D.system_idle_seconds = lambda: float(pc)   # 桩在**产品读的那个名字**上
    now = time.time()
    pet.last_interaction = now - touched_ago
    pet.last_activity = now - touched_ago
    pet._yawn_pending = None
    pet._yawn_at = 0.0
    pet.engine.stop_action()
    pet.engine.clear_hold()
    return pet


def click_body(pet):
    """真 QMouseEvent 点她身体（不是调 `_react_click`）—— 唤醒那条路径只有走事件才算接上。"""
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    r = pet.rig
    tl = pet.mapToGlobal(QPoint(0, 0))
    gx = tl.x() + int(r.pad_l + r.w * 0.5)
    gy = tl.y() + int(r.pad_t + r.h * 0.72)
    for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
        ev = QMouseEvent(kind, QPointF(gx - tl.x(), gy - tl.y()), QPointF(gx, gy),
                         Qt.LeftButton,
                         Qt.LeftButton if kind != QEvent.MouseButtonRelease
                         else Qt.NoButton, Qt.NoModifier)
        pet.click_times = []            # 每次都算单击，别落进狂戳分支
        if kind == QEvent.MouseButtonPress:
            pet.mousePressEvent(ev)
        else:
            pet.mouseReleaseEvent(ev)
    return pet.engine.action


def main():
    if not os.path.isdir(os.path.join(ROOT, "rig", "seq", "wave")):
        print("素材 rig/seq/wave 不在 —— 这条闸门没测到任何东西，判失败（不是通过）")
        return 1

    D._SeqWarmer.run = lambda self: None      # 预热线程静音，负对照才可控
    D.is_fullscreen_video = lambda: False     # _quiet=True 会把睡觉和动作池一起短路
    if os.path.exists(TMP):
        os.remove(TMP)
    D.STATE_PATH = TMP                        # 别把用户真存档写脏
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    CFG.update(D.load_config())
    CFG['continuous_play'] = False  # This suite verifies the retained intermittent scheduler.
    CFG.update(bubble=False, companion=False, idle_talk=False,
               # 阈值缩到秒级只为跑得完，判据本身不变；哈欠前摇在 [2] 里先关掉，
               # 它的机制由 tools/yawn_wiring_check.py 守，这里只管"读哪个通道"。
               sleep_after=2.0, yawn_after=0.0, auto_play=False)

    # ---- 1. 系统空闲信号本身 ----------------------------------------------
    print("\n[1] core/watcher.py 的 system_idle_seconds()")
    chk("★ 有 system_idle_seconds 这个入口（这条线现在还没有，下面全部没法测）",
        hasattr(W, "system_idle_seconds"))
    chk("32 位计数回绕要用无符号补码算（有 _idle_from 这个纯函数才谈得上测）",
        hasattr(W, "_idle_from"))
    if hasattr(W, "_idle_from"):
        f = W._idle_from
        chk("正常差值：now=5000 last=0 -> 5.000s", abs(f(5000, 0) - 5.0) < 1e-9,
            "%.3f" % f(5000, 0))
        # 开机 49.7 天之后 GetTickCount 回绕：last 是"离回绕点还差 2048ms 的过去"，
        # now 已经绕回小数字，真值 = 2048+1000 = 3048ms。按 int 直减会算出 -42 亿秒。
        chk("★ 计数回绕：now=1000 last=0xFFFFF800 -> 3.048s（不是负数）",
            abs(f(1000, 0xFFFFF800) - 3.048) < 1e-9, "%.3f" % f(1000, 0xFFFFF800))
        chk("满量程不放大：now=0xFFFFFFFF last=0 -> 4294967.295s",
            abs(f(0xFFFFFFFF, 0) - 4294967.295) < 1e-6, "%.3f" % f(0xFFFFFFFF, 0))
    if hasattr(W, "system_idle_seconds"):
        # 不依赖"这台机器正好没人动"的三条：真机静置那条在下面单独判，量不出来就 SKIP。
        import ctypes                                    # noqa: E402
        import ctypes.wintypes as wt                     # noqa: E402
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        # ★ 这条必须读在**下面那行赋值之前**：`ctypes.windll` 是全局缓存的同一个对象，
        #   闸门自己补了 restype 之后就再也看不出产品有没有补（假通过）。
        #   没设时 ctypes 默认按 c_long（有符号 32 位）收 ⇒ 开机超过 24.8 天后
        #   GetTickCount 读成负数 ⇒ 空闲时间负数 ⇒ 她永远"刚刚才有人动"，再也不睡。
        #   本机开机时长远不到 24.8 天，这失效**用数值抓不到**，所以钉机制。
        chk("★ GetTickCount 按 DWORD 收（产品漏设时这里是 c_long=有符号）",
            ctypes.windll.kernel32.GetTickCount.restype is wt.DWORD,
            repr(ctypes.windll.kernel32.GetTickCount.restype))
        k32.GetTickCount.restype = wt.DWORD
        tick_ms = k32.GetTickCount()
        v = float(W.system_idle_seconds())
        chk("★ 读数在物理范围内：0 ≤ v ≤ 开机至今（返回毫秒/有符号数/读错字段都会越过这条）",
            0.0 <= v <= tick_ms / 1000.0,
            "v=%.3fs，开机 %.0fs" % (v, tick_ms / 1000.0))
        chk("返回有限数（NaN/inf 会让她一会儿'刚有输入'一会儿'一个世纪没输入'）",
            v == v and v < 1e12, "%.3f" % v)

        # 独立复算一遍：闸门自己调一次 Win32，不借产品那份代码。
        # 抓到的是"结构体 cbSize 忘了填 / 字段顺序读反 / 拿 user32 找 GetTickCount"
        # 这类"我抄的那段本来就是错的"—— 只比对产品自己的输出抓不到。
        # ★ 用**夹逼**而不是等值：产品的读数夹在"这之前算的"和"这之后算的"之间。
        #   直接比一次的话，中间只要有人敲一下键，`dwTime` 就被刷新，那条会在
        #   "有人正在用电脑"时假红 —— 而这条闸门恰恰经常在有人用电脑时跑。
        class LII(ctypes.Structure):
            _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]

        def raw_idle():
            # ★ 这里必须接住异常：`ctypes.windll.user32` 是**全局缓存的同一个对象**，
            #   产品要是把 `GetLastInputInfo.argtypes` 写坏（变异矩阵 W3），闸门自己这次
            #   复算会抛 ctypes.ArgumentError —— 让它崩掉的话 rc=1 但一条 FAIL 都没有，
            #   矩阵只能记"对不上"，等于这条判据什么都没钉。接住它，报成红。
            lii = LII()
            lii.cbSize = ctypes.sizeof(LII)
            try:
                if not u32.GetLastInputInfo(ctypes.byref(lii)):
                    return None
            except Exception as e:
                return None
            return ((k32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000.0

        hi = raw_idle()
        v2 = float(W.system_idle_seconds())
        lo = raw_idle()
        chk("★ 读数被闸门独立复算的两次夹住（夹不进去 = 结构体/字段/调用点有一处错）",
            hi is not None and lo is not None and lo - 0.5 <= v2 <= hi + 0.5,
            "闸门 %.3f / 产品 %.3f / 闸门 %.3f" % (hi, v2, lo)
            if hi is not None and lo is not None else
            "闸门自己这次调用就没读出来（产品把 user32 的调用约定写坏了）")

        # 真机行为：什么都不做静置 0.35 秒，读数必须往前走。
        # 这条不能桩化（桩了就只能证明我写的那个数等于我读的那个数）。但它**要求
        # 这台机器没人动** —— 有人在敲键盘时读数会被合法地清零，那时候量不出来不是
        # 代码的错，也不是通过。所以重试若干次，仍然量不出来就明说 SKIP（不计 FAIL，
        # 也不计 PASS；上面那三条已经把"返回的是距今多少秒"钉住了，这条只是加分项）。
        got = None
        for _ in range(6):
            a = float(W.system_idle_seconds())
            time.sleep(0.35)
            b = float(W.system_idle_seconds())
            if b >= a + 0.25:
                got = (a, b)
                break
        if got:
            chk("★ 静置时读数往前走（证明它返回的是「距今多少秒」，不是绝对时间戳）",
                True, "%.2fs -> %.2fs" % got)
        else:
            print("  SKIP  静置时读数往前走：这台机器一直在有输入，量不出来"
                  "（不是通过，也不算失败；由上面三条兜底）")

    # ---- 2. 入睡读的是「电脑没输入」，不是「没人碰她」 ----------------------
    print("\n[2] 入睡判据换通道")
    chk("★ gugugaga_skel 里有可替换的 system_idle_seconds（闸门喂假值走的就是这个名字）",
        hasattr(D, "system_idle_seconds"))
    if hasattr(D, "system_idle_seconds"):
        pet = make_pet(app)
        clocks(pet, pc=0.0, touched_ago=3600.0)
        pet._maybe_sleep(0.1)
        chk("★ 电脑正在被用（pc=0）+ 一小时没碰她 → 不睡"
            "（这条就是被否决的那版：正常干活干到第 150 秒她闭眼）",
            pet.sleeping is False, "sleeping=%s" % pet.sleeping)

        # 下面这一对是**故意凑出来的矛盾输入**（真机上碰一下鼠标就会把 pc 归零）：
        # 只有让它俩对着干，才能证明她读的是 pc_idle 而不是 last_activity。
        pet = make_pet(app)
        clocks(pet, pc=5.0)
        pet.last_activity = time.time()             # "刚刚还在敲键盘"
        pet.last_interaction = time.time() - 3600.0
        pet._maybe_sleep(0.1)
        chk("★ 电脑冷下来了（pc=5 > 阈值 2）→ 睡着，哪怕键盘记录还很新",
            pet.sleeping is True, "sleeping=%s" % pet.sleeping)

        pet = make_pet(app)
        clocks(pet, pc=0.05, touched_ago=3600.0)     # 电脑刚有输入，只是没人碰她
        pet._maybe_sleep(0.1)
        chk("★ 阈值之下的空闲（pc=0.05 < 2.0）不睡：读的是电脑空闲，碰不碰她不进这条判据",
            pet.sleeping is False, "sleeping=%s" % pet.sleeping)

        # 精力只该管"困的程度"和"要不要先打哈欠"，不该把"电脑有没有人用"改成另一回事
        pet = make_pet(app)
        pet.state.energy = 80.0                     # 档 3，精力旺盛
        clocks(pet, pc=5.0)
        pet._maybe_sleep(0.1)
        chk("精力档 3 也照睡（换的是通道，不是把困意判据藏进精力）",
            pet.sleeping is True, "energy=%.0f tier=%d" % (pet.state.energy,
                                                           pet.state.energy_tier))

        pet = make_pet(app)
        pet.state.energy = 5.0                      # 档 0，困得要死 → sleep_gate 砍到 45%
        clocks(pet, pc=0.5)                         # 0.5 < 2.0 但 ≥ 2.0*0.45=0.9？不是：0.5<0.9
        pet._maybe_sleep(0.1)
        chk("精力档 0 时阈值按 sleep_gate 缩短（0.5s 还不够 0.9s）→ 没睡",
            pet.sleeping is False)
        clocks(pet, pc=1.0)
        pet._maybe_sleep(0.1)
        chk("★ 精力档 0：到 0.9s（=2.0×0.45）就睡，比档 3 的 2.0s 提前"
            "（精力改的是'多快睡着'，不再改'电脑有没有人用'）",
            pet.sleeping is True, "阈值 %.2fs" % pet.state.sleep_gate(2.0))

    # ---- 3. 一有输入就活过来 ----------------------------------------------
    print("\n[3] 唤醒读的是同一条线")
    pet = make_pet(app)
    clocks(pet, pc=5.0)
    pet._maybe_sleep(0.1)
    chk("前提：电脑冷了（pc=5 > 2.0），她确实睡着了", pet.sleeping is True)
    D.system_idle_seconds = lambda: 0.3      # 你回来动了一下**鼠标**（一个键都没敲）
    loop(pet, app, 0.15)                     # 必须驱动真主循环：手工调一次不算接上
    chk("★ 动一下鼠标（没有按键）→ 立刻睁眼", pet.sleeping is False,
        "sleeping=%s" % pet.sleeping)
    chk("★ 眼皮前摇被清掉（醒了还挂着闭眼的 hold = 人睁着眼却是张闭眼脸）",
        pet.engine.hold_tag != "sleep", str(pet.engine.hold_tag))
    D.system_idle_seconds = lambda: 5.0
    loop(pet, app, 0.15)
    chk("正对照：电脑重新冷下来 → 她还能再睡（唤醒不是一次性的）",
        pet.sleeping is True)
    D.system_idle_seconds = lambda: 600.0
    loop(pet, app, 0.2)
    chk("人一直不在（pc=600）→ 继续睡，不会过一会儿自己醒", pet.sleeping is True)

    # 睡着期间精力在回血 ⇒ **现算**的 `sleep_gate` 会变长。拿它判醒就是让精力替鼠标
    # 说话：她睡得越久越精神，于是"因为不再困得要死"把自己叫醒，而电脑根本没人动。
    # 所以 `_maybe_wake` 只认入睡那一刻冻结的 `_wake_sec`（两条判据也因此互斥）。
    pet = make_pet(app)
    pet.state.energy = 5.0                       # 档 0 → 入睡阈值 2.0×0.45 = 0.9s
    clocks(pet, pc=1.0)
    pet._maybe_sleep(0.1)
    chk("前提：档 0 在 pc=1.0s（刚过 0.9）确实睡着了", pet.sleeping is True,
        "入睡阈值 %.2fs" % pet.state.sleep_gate(2.0))
    chk("前提：冻结下来的醒阈值 = 0.9s（档 0 那一条，不是档 3 的 2.0s）",
        abs(pet._wake_sec - 0.9) < 1e-6, "%.2fs" % pet._wake_sec)
    pet.state.energy = 80.0                      # 睡了一觉，精力回到档 3
    D.system_idle_seconds = lambda: 1.5          # 电脑仍然没人用：0.9 < 1.5 < 2.0
    loop(pet, app, 0.15)
    chk("★ 睡着时精力回满也不许把自己叫醒（醒只看入睡那一刻冻结的阈值）",
        pet.sleeping is True,
        "现算阈值已涨到 %.2fs > pc 1.5s ⇒ 拿现算的那条判就把她叫醒"
        % pet.state.sleep_gate(2.0))

    # 菜单里"强制睡觉"是你**明确**要她睡，不该被你自己动鼠标打断
    pet = make_pet(app)
    pet._sleep_now()
    chk("前提：菜单强制睡下了", pet.sleeping is True)
    D.system_idle_seconds = lambda: 0.3
    loop(pet, app, 0.2)
    chk("★ 菜单强制睡 + 你在动鼠标 → 不许自动醒（否则那条菜单项一按就等于没按）",
        pet.sleeping is True, "sleeping=%s" % pet.sleeping)
    click_body(pet)
    chk("正对照：这条路径上'点她一下'仍然会醒（唤醒没被整个关掉）",
        pet.sleeping is False)
    # 上面那次是菜单睡的她，`_sleep_forced` 那道豁免必须**一次性**：
    # 忘了清就等于"你用过一次强制睡觉，她从此再也不会自己醒"。
    clocks(pet, pc=5.0)
    pet._maybe_sleep(0.1)
    chk("前提：点醒之后电脑重新冷了，她又自己睡着了", pet.sleeping is True)
    D.system_idle_seconds = lambda: 0.3
    loop(pet, app, 0.2)
    chk("★ 这次她自己醒了（强制睡觉的一次豁免不能长期留在身上）",
        pet.sleeping is False, "sleeping=%s" % pet.sleeping)

    # ---- 4. 电脑在用、没人理她 → 每隔一段时间从整帧池子里随机演一条 ---------
    print("\n[4] 无聊动作池（全部走真主循环）")
    chk("★ 池子常量 AUTO_PLAY_SEQS 在（名字→工厂，和 CLICK_SEQS 同一套写法）",
        hasattr(D.GugugagaSkel, "AUTO_PLAY_SEQS"))
    chk("★ 调度入口 _maybe_idle_play 在", hasattr(D.GugugagaSkel, "_maybe_idle_play"))
    if not (hasattr(D.GugugagaSkel, "AUTO_PLAY_SEQS")
            and hasattr(D.GugugagaSkel, "_maybe_idle_play")):
        print("  动作池还没实现 —— [4] 剩下的判据跳过（实现后自动放开，不算通过）")
        for p in PETS:
            p.stop_warmup()
        print("\n判定:", "%d 条失败 -> %s" % (len(FAILS), FAILS))
        if os.path.exists(TMP):
            os.remove(TMP)
        return 1

    pool_names = tuple(n for n, _ in D.GugugagaSkel.AUTO_PLAY_SEQS)
    chk("★ 池子里每条都是整帧序列（混进骨骼动作 = 一播就过不了 `Rig._idle_fast_ok`，"
        "画面从新底图跳回 19 层老皮：换脸）",
        all(isinstance(f(), FrameSeq) for _, f in D.GugugagaSkel.AUTO_PLAY_SEQS),
        str([type(f()).__name__ for _, f in D.GugugagaSkel.AUTO_PLAY_SEQS]))
    chk("每条的素材目录真的在（写了名字没有目录 = 到点什么都不演，等于没接）",
        all(os.path.isdir(os.path.join(ROOT, "rig", "seq", n)) for n in pool_names),
        str(pool_names))
    chk("★ 每条都是 loop=False 的一次性序列（循环版永不 finished ⇒ 她卡在第一条里，"
        "后面再没有第二条）",
        all(f().loop is False for _, f in D.GugugagaSkel.AUTO_PLAY_SEQS))
    chk("★ hop 不在池子里（帽檐比待机宽 12.2%，自己演一天等于把差值放大几十次，"
        "台账 #45）", "hop" not in pool_names, str(pool_names))
    chk("★ yawn 不在池子里（哈欠是入睡前戏；混进无聊池就变成'每半分钟打一个哈欠'，"
        "而她其实不困）", "yawn" not in pool_names, str(pool_names))

    def warm(p):
        for n in pool_names:
            p.rig.load_seq(n)
        return p

    # 4a/4b：到点演一条，而且**一条就是那一条**（不是每帧换一张重头播）
    pet = warm(make_pet(app, auto_play=True, auto_play_after=0.1))
    clocks(pet, pc=0.5, touched_ago=999.0)     # 电脑在用 + 没人理她
    obs = loop(pet, app, 0.5, probe=lambda: pet.engine.action)
    seen = [a for a in collapse(obs) if a is not None]
    chk("★ 到点挂上了池子里的一条", bool(seen) and seen[0].name in pool_names,
        str([getattr(a, "name", None) for a in seen]))
    chk("★ 0.5 秒里只换了**一个**动作对象（每帧重挑 = 抬手抬到一半抽回去）",
        len(seen) == 1,
        "%d 个：%s" % (len(seen), [getattr(a, "name", None) for a in seen]))
    chk("★ 那个对象的 elapsed 在往前走（真播，不是每帧 reset）",
        bool(seen) and seen[0].elapsed > 0.2,
        "%.2fs" % seen[0].elapsed if seen else "-")

    # 4c：一条演完才会挑下一条。**必须等真时长**：wave 4.04s / sit_down 5.0s；
    # 手工把 action 置 None 也能"看到第二条"，但那样就绕过了"不许插正在演的队"。
    gap = max(f().duration for _, f in D.GugugagaSkel.AUTO_PLAY_SEQS)
    obs = loop(pet, app, gap + 0.8, probe=lambda: pet.engine.action)
    chain = collapse(obs)
    objs = [a for a in chain if a is not None]
    chk("★ 第一条演完之后又挑了第二条（永远只有第一条 = 池子只有一格）",
        len(objs) >= 2, "跑了 %.1fs，挂过 %d 条" % (gap + 0.8, len(objs)))
    if len(objs) >= 2:
        i0, i1 = chain.index(objs[0]), chain.index(objs[-1])
        chk("第二条是**新**对象，且两条之间落回过'没在演'（中间没空档 = 上一条被半路砍掉）",
            objs[0] is not objs[-1] and any(a is None for a in chain[i0:i1 + 1]),
            str([getattr(a, "name", None) for a in chain[i0:i1 + 1]][:8])
            + " ... 共 %d 段" % len(chain))

    # 4d：素材没预热好 → 一条都不演，也**绝不现场同步读几十张 PNG**
    pet2 = make_pet(app, auto_play=True, auto_play_after=0.1)   # 一个都没 load_seq
    clocks(pet2, pc=0.5, touched_ago=999.0)
    obs = loop(pet2, app, 0.5, probe=lambda: pet2.engine.action)
    chk("★ 没预热 → 不演（`Rig.render` 会在主线程同步读整沓 PNG，卡死整个窗口）",
        all(a is None for a in obs), str([getattr(a, "name", None) for a in obs if a]))
    chk("跑完这段主循环后仍然没被现场加载（真加载过就变成下几轮的假通过）",
        all(pet2.rig.seqs.get(n) is None for n in pool_names))

    # 4e：电脑冷了 → 那是"该睡了"的领域，不该拿无聊动作顶掉觉
    pet3 = warm(make_pet(app, auto_play=True, auto_play_after=0.1))
    clocks(pet3, pc=5.0, touched_ago=999.0)
    obs = loop(pet3, app, 0.5, probe=lambda: pet3.engine.action)
    chk("★ 电脑没人用（pc=5 ≥ 睡阈值 2）→ 去睡，不是演动作",
        pet3.sleeping is True and all(a is None for a in obs),
        "sleeping=%s 挂着=%s" % (pet3.sleeping,
                                 [getattr(a, "name", None) for a in obs if a]))

    # 4e2：**哈欠门槛 → 睡阈值**之间那一段。这一段她还没睡着（`sleeping` 还是假），
    # 所以 4e 那条挡不住，而这是真机上最容易看见的一段：电脑冷到 60 s 她打了个哈欠，
    # 哈欠 4 秒演完、离 90 秒入睡还有 26 秒 —— 这期间无聊计数早就够了，
    # 池子一插就是"哈欠 → 挥手 → 坐下 → 闭眼"，那条"我困了"的信号被自己打断。
    pet3b = warm(make_pet(app, auto_play=True, auto_play_after=0.1,
                          yawn_after=1.0, sleep_after=2.0))
    clocks(pet3b, pc=1.5, touched_ago=999.0)      # 冷过了哈欠门槛，还没到睡阈值
    obs = loop(pet3b, app, 0.5, probe=lambda: pet3b.engine.action)
    chk("前提：这一段她确实还没睡（睡阈值 2.0 > pc 1.5，否则 4e 就把它挡了）",
        pet3b.sleeping is False, "sleeping=%s" % pet3b.sleeping)
    chk("★ 电脑冷到该犯困了（哈欠门槛 ≤ pc < 睡阈值）→ 无聊池不插队",
        all(a is None or a.tag == "yawn" for a in obs),
        str([getattr(a, "name", None) for a in obs if a]))
    # 正对照：同样这一只，把电脑拨回"正在用"，池子就必须演得起来
    clocks(pet3b, pc=0.3, touched_ago=999.0)
    pet3b.engine.stop_action()
    obs = loop(pet3b, app, 0.5, probe=lambda: pet3b.engine.action)
    chk("4e2 的前提（正对照）：同一只把电脑拨回'正在用'→ 池子照常演",
        any(a is not None for a in obs),
        str([getattr(a, "name", None) for a in obs]))

    # 4f：刚理过她 → 不该自顾自演（这条读的是"没人碰她"那根线）。
    # 两只各跑一次，**唯一区别是 touched_ago**：间隔取 2.0s（比这段主循环长），
    # 于是"没演"只能是无聊计数没到，不能是"间隔太短所以别的闸门救了它"。
    pet4 = warm(make_pet(app, auto_play=True, auto_play_after=2.0))
    clocks(pet4, pc=0.5, touched_ago=999.0)
    obs = loop(pet4, app, 0.4, probe=lambda: pet4.engine.action)
    chk("4f 的前提（正对照）：同样 2s 的间隔，没人碰她 999s → 演",
        any(a is not None for a in obs), str([getattr(a, "name", None) for a in obs]))
    pet4b = warm(make_pet(app, auto_play=True, auto_play_after=2.0))
    clocks(pet4b, pc=0.5, touched_ago=0.0)
    obs = loop(pet4b, app, 0.4, probe=lambda: pet4b.engine.action)
    chk("★ 一直有人碰她（touched_ago=0）→ 不演（无聊计数被刷新）",
        all(a is None for a in obs), str([getattr(a, "name", None) for a in obs if a]))

    # 4g：总开关关掉 → 一条都不演
    pet5 = warm(make_pet(app, auto_play_after=0.1))             # CFG 里 auto_play=False
    clocks(pet5, pc=0.5, touched_ago=999.0)
    obs = loop(pet5, app, 0.5, probe=lambda: pet5.engine.action)
    chk("cfg.auto_play=False → 完全不演（菜单里那个开关是真接线，不是摆设）",
        all(a is None for a in obs))

    # 4h：全屏看视频时不打扰（`_quiet` 由 `is_fullscreen_video()` 每帧现读）
    pet6 = warm(make_pet(app, auto_play=True, auto_play_after=0.1))
    clocks(pet6, pc=0.5, touched_ago=999.0)
    D.is_fullscreen_video = lambda: True
    obs = loop(pet6, app, 0.5, probe=lambda: pet6.engine.action)
    D.is_fullscreen_video = lambda: False
    chk("★ 前台是全屏视频（_quiet）→ 不演（她在视频上抬手非常碍眼）",
        all(a is None for a in obs))

    # 4i：拎在手里这段时间不该演
    pet7 = warm(make_pet(app, auto_play=True, auto_play_after=0.1))
    clocks(pet7, pc=0.5, touched_ago=999.0)
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt       # noqa: E402
    from PySide6.QtGui import QMouseEvent                        # noqa: E402
    tl = pet7.mapToGlobal(QPoint(0, 0))
    ev_press = QMouseEvent(QEvent.MouseButtonPress, QPointF(30, 30),
                           QPointF(tl.x() + 30, tl.y() + 30),
                           Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    pet7.mousePressEvent(ev_press)                # 按下不放 = 拎起来了
    chk("前提：真的在拖（dragging 为真才谈得上'不插队'）", pet7.dragging is True)
    pet7.last_interaction = pet7.last_activity = time.time() - 999.0
    obs = loop(pet7, app, 0.5, probe=lambda: pet7.engine.action)
    chk("★ 拎在手里很久也不演（身体正被拖着走，插一条挥手是抽风）",
        all(a is None or a.tag == "drag" for a in obs),
        str([getattr(a, "name", None) for a in obs if a]))
    pet7.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, QPointF(30, 30),
                                       QPointF(tl.x() + 30, tl.y() + 30),
                                       Qt.LeftButton, Qt.NoButton, Qt.NoModifier))

    # 4j：打字常驻那条定格挂着的这段时间不许被无聊动作顶掉。
    # 走**真的**陪打字入口（`_poll_input` → `_maybe_companion`），而且按真机的顺序摆：
    # 先让她坐到键盘前，**然后**才把"没人碰她"那根线推过无聊间隔
    # （真机上就是这台电脑先被用了一会儿、她过来陪着，之后你一直在敲、没空理她）。
    # 反过来摆（一开始就既挂着定格又已经无聊够）是她俩抢同一个空位，
    # 谁先抢到都不算 bug —— 那样子测不出"插队"，只会测出 `_tick` 里谁写在前面。
    pet8 = warm(make_pet(app, auto_play=True, auto_play_after=0.1, companion=True))
    pet8.rig.load_seq("typing_still")
    del pet8._poll_input                          # 用回真的按键轮询
    pet8.input_watcher.poll = lambda: (True, time.time())
    pet8.cfg["typing_exit_after"] = 60.0          # 让她一直坐在键盘前
    clocks(pet8, pc=0.5, touched_ago=0.0)         # 刚理过她：先不给她演池子的机会
    loop(pet8, app, 0.3)
    chk("前提：她真的坐到键盘前了（挂着 typing 那条循环）",
        pet8._typing_seq() is not None, repr(getattr(pet8.engine.action, "name", None)))
    stopped = time.time() - 10.0
    pet8.input_watcher.poll = lambda: (True, stopped)   # 停手 10s：定格还挂着
    pet8.last_keypress = stopped
    pet8.last_interaction = pet8.last_activity = stopped   # 但 10s 没人碰她了
    obs = loop(pet8, app, 0.5, probe=lambda: pet8.engine.action)
    names = [getattr(a, "name", None) for a in collapse(obs) if a is not None]
    chk("前提：这一刻她确实又'无聊够'了（间隔 0.1s < 停手 10s，池子在门口等着）",
        time.time() - stopped > 0.1)
    chk("★ 打字定格挂着时不插无聊动作（顶掉它=把人从键盘前的她拽走，一眼看见）",
        set(names) <= {"typing_still"}, str(names))

    # 4k：睡觉整个关掉（sleep_after=0）时电脑再冷也算"没人用"，但那时**没有**睡觉
    # 这条来抢 —— 池子不该因为"读不出睡阈值"就永远沉默（`sec > 0 and ...` 那个短路）。
    pet9 = warm(make_pet(app, auto_play=True, auto_play_after=0.1, sleep_after=0))
    clocks(pet9, pc=600.0, touched_ago=999.0)
    obs = loop(pet9, app, 0.5, probe=lambda: pet9.engine.action)
    chk("★ 关掉睡觉（sleep_after=0）+ 电脑冷 → 无聊动作照演，不是全体沉默",
        any(a is not None for a in obs), str([getattr(a, "name", None) for a in obs]))

    # ---- 5. 出厂默认值（闸门把自己的阈值盖在 cfg 上，默认值写错它不会红） ----
    print("\n[5] 出厂默认值 = 用户批准的那三个数")
    dc = D.DEFAULT_CONFIG
    chk("★ sleep_after 默认 90s（'电脑多久没人用才睡'，用户批准值）",
        dc.get("sleep_after") == 90.0, str(dc.get("sleep_after")))
    chk("yawn_after 默认 60s（入睡前先打一个哈欠）",
        dc.get("yawn_after") == 60.0, str(dc.get("yawn_after")))
    chk("★ 无聊动作池默认**开着**，间隔默认 24s（配上 uniform(gap,2gap) 就是 24~48s）",
        dc.get("auto_play") is True and dc.get("auto_play_after") == 24.0,
        "auto_play=%s gap=%s" % (dc.get("auto_play"), dc.get("auto_play_after")))
    chk("★ 睡阈值必须大于哈欠前戏（`0 < yawn_sec < sec` 不成立的话前戏那条是死代码）",
        0 < dc.get("yawn_after", 0) < dc.get("sleep_after", 0),
        "yawn=%s sleep=%s" % (dc.get("yawn_after"), dc.get("sleep_after")))
    mp = make_pet(app)
    mp._build_menu()
    labels = [a.text() for a in mp.menu.actions() if a.isCheckable()]
    chk("菜单里真有「没人理时自己演动作」这个开关（`auto_play` 不是只能改文件）",
        any("自己演动作" in t for t in labels), str(labels))
    mp.stop_warmup()

    for p in PETS:
        p.stop_warmup()
    print("\n判定:", "全部通过" if not FAILS else "%d 条失败 -> %s" % (len(FAILS), FAILS))
    if os.path.exists(TMP):
        os.remove(TMP)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
