# -*- coding: utf-8 -*-
"""「打哈欠」接线的端到端检查：困了到点先打哈欠、打完顺势闭眼，中途被打断不许睡。

跑法（必须用带 PySide6 的那个 python）：
  QT_QPA_PLATFORM=offscreen <项目 python> tools/yawn_wiring_check.py

为什么单独一个文件（`_maybe_sleep` 已经有 tools/sched_context_check.py 了）：
那条闸门喂的是精力 80（档 3），走的是"不演哈欠直接睡"那一支，天生碰不到新代码。
这条要守的失效方式全都长得像"正常工作"：
  * 哈欠挂上了但 pending 引用每帧被清 → 下一帧重新 `play()`，那个哈欠每帧从头
    重播（画面 = 卡在抬手那一下抽搐），而"她最后睡着了"这条断言照样绿；
  * 用 `loop=True` 建这条素材 → 永不 finished → 哈欠打完她永远睡不下去；
  * 没预热好就 `play()` → `Rig.render` 在主线程同步读 23 张 PNG，整个窗口卡住；
  * 哈欠中途你点她一下 → 哈欠被顶掉，但 pending 还挂着那个**陈对象**，下一帧被
    判成"打完了"，于是点击刚结束她就直接躺平；
  * 哈欠打完那一瞬间电脑又有人用了 → 她该继续醒着，不该顺势闭眼。
这些都只有喂真时间（跑她自己的 `_tick`）、看她**实际挂上的是哪条动作**才看得见。

#62 之后入睡读的是「电脑多久没输入」（`system_idle_seconds`），不再是 `last_*`。
所以这条闸门把那个名字桩成一只可调的假表（`PC`）：`arm()` = 电脑冷下来了，
`PC[0] = 0.2` = 刚刚有人在敲键盘。**动作池（`auto_play`）在这条里关掉** —— 它由
tools/idle_clock_check.py 守，开着只会在被测的哈欠之间塞进 wave/sit_down。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt    # noqa: E402
from PySide6.QtGui import QMouseEvent                   # noqa: E402
from PySide6.QtWidgets import QApplication              # noqa: E402

import gugugaga_skel as D                                   # noqa: E402
from core import actions_skel as A                      # noqa: E402
from core.anim_skel import depth_for_alpha              # noqa: E402
from core.rig import seq_frame_count                    # noqa: E402

TMP = os.path.join(ROOT, "rig", "_check", "_wiring_yawn.json")
FAILS = []
PETS = []              # 每个造出来的宿主收尾都要停预热线程（台账 #48）
CFG = {}               # main() 里填，make_pet() 用它，免得每条场景重抄一遍配置
PC = [0.0]             # 假的那张"电脑多久没输入"表；arm() 拨冷，敲击场景拨回 0.2


def chk(name, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + name + ("   " + detail if detail else ""))
    if not ok:
        FAILS.append(name)


def near(v, target, tol=0.02):
    return v is not None and abs(v - target) <= tol


def drive(app, seconds):
    """只泵事件：让 QTimer.singleShot 那套档位跑起来，不动她的动作。"""
    t0 = time.time()
    while time.time() - t0 < seconds:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


def loop(pet, app, seconds, min_ticks=3):
    """跑**她自己的**主循环：FrameSeq 只有 `engine.step()` 才会往前走。
    手工调一次 step() 也能往前走，但那样"每帧重播"这类失效就被绕过了。

    跑完必须**自查拍数**：一次拍都没落地的话，下面所有"她没睡/还在播同一条"都恒真，
    量的是闸门不是她（台账 #62 里别的宿主定时器把一次 processEvents 拖到 100ms+ 就
    是这个坑）。计数挂在同一个 signal 上多接一个槽 —— 包装 `_tick` 没用，
    `timeout.connect(self._tick)` 在 connect 那一刻就把绑定方法定死了。
    """
    ticks = []

    def slot():
        ticks.append(1)

    pet.timer.timeout.connect(slot)
    pet.timer.start(16)
    try:
        t0 = time.time()
        while True:
            app.processEvents()
            time.sleep(0.005)
            el = time.time() - t0
            if el >= seconds and len(ticks) >= min_ticks:
                break
            if el > max(seconds * 12, seconds + 2.0):
                break
    finally:
        pet.timer.stop()
        pet.timer.timeout.disconnect(slot)
    app.processEvents()
    if len(ticks) < min_ticks:
        chk("★ loop() 真跑了主循环（跑够了才谈得上'她还在播这条'）", False,
            "%.2fs 里只落了 %d 拍" % (time.time() - t0, len(ticks)))
    return len(ticks)


def frame_idx(pet):
    raw = pet.engine.last_raw or {}
    return raw.get("__frame.idx") if raw.get("__frame.seq") else None


def hold_depth(pet):
    """现在挂着的眼皮深度（0=全开，1=闭死）；没挂 hold 返回 None。"""
    h = pet.engine.hold
    return None if h is None or "eye_l.sy" not in h else round(1.0 - h["eye_l.sy"], 3)


def make_pet(app, energy=10.0, warmed=True):
    """一个新宿主。energy=10 → 档 1（会打哈欠）；warmed=False → 素材没预热好。"""
    pet = D.GugugagaSkel(dict(CFG))
    pet.state.energy = energy
    pet._greeted = True                 # 开场挥手会混进被测动作
    pet._poll_input = lambda dt: None   # 真机按键轮询会随机刷新 last_activity，闸门要确定性
    if warmed:
        pet.rig.load_seq("yawn")
    else:
        pet.rig.seqs["yawn"] = None
    # `__init__` 里 `self.timer.start(16)` 就开始了，必须停掉：一只宿主的 `_tick` 要渲
    # 一整帧，前面攒下的几只一起跑会把一次 `processEvents()` 拖到 100ms 以上 ——
    # 那时"第 N 档按 X 秒落地"量的就不是前摇，是闸门自己（见台账 #62 里 loop() 那条）。
    # 被测的那只由 loop() / 第 4 段的 while 显式启动。
    pet.timer.stop()
    drive(app, 0.05)
    PETS.append(pet)
    return pet


def arm(pet, idle=999.0):
    """把**入睡那条线**推到闸门之外，并清掉上一轮的排队和在放的动作。

    #62 之前这里只改 `last_interaction`/`last_activity`；那两个字段现在进不了入睡判据
    （它读的是整桌面的 `system_idle_seconds`），所以这里拨的是假表 `PC`。
    保留 `last_*` 的回拨只服务一件事：万一有人把 `auto_play` 又打开，动作池不会在
    被测的哈欠中间插一条 wave —— 那条线现在仍然归那两个字段管。

    `_yawn_at` 跟着一起归零 = "这一次是一段**新**的闲置"。#58 给哈欠加了 120 s 冷却
    （一段闲置只打一个），不重置的话第二轮到点会跳过哈欠直接闭眼 —— 那是设计如此，
    不是这条闸门要抓的失效。
    """
    PC[0] = float(idle)
    now = time.time()
    pet.last_interaction = now - 999.0
    pet.last_activity = now - 999.0
    pet._yawn_pending = None
    pet._yawn_at = 0.0
    pet.engine.stop_action()
    pet.engine.clear_hold()


def click_body(pet):
    """真 QMouseEvent 点她身体（不是调 `_react_click`）。"""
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
    if not os.path.isdir(os.path.join(ROOT, "rig", "seq", "yawn")):
        print("素材 rig/seq/yawn 不在 —— 这条闸门没测到任何东西，判失败（不是通过）")
        return 1

    # 预热线程静音：负对照要求 rig.seqs["yawn"] 一路是 None，
    # 后台偷偷读进来就会把"没预热所以不演"变成假通过。
    D._SeqWarmer.run = lambda self: None
    D.is_fullscreen_video = lambda: False    # _quiet=True 会把整条睡觉路径短路
    # 入睡/唤醒读的那根线桩成假表：默认 0.0 = 电脑正在被用，谁都不许睡。
    # 桩在**产品读的那个名字**上（不是 pet 的字段），否则测的就不是她走的那条路。
    D.system_idle_seconds = lambda: PC[0]

    if os.path.exists(TMP):
        os.remove(TMP)
    D.STATE_PATH = TMP                       # 别把用户真存档写脏
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    CFG.update(D.load_config())
    # 动作池在这条里关掉：它由 tools/idle_clock_check.py 守，开着只会在被测的哈欠
    # 之间塞进 wave/sit_down，把"还在播这条哈欠吗"变成看运气。
    CFG.update(sleep_after=2.0, bubble=False, companion=False, idle_talk=False,
               auto_play=False)
    drive(app, 0.05)

    # ---- 1. 素材身份：这条必须是"会自己结束"的一次性整帧序列 ----
    y = A.yawn()
    n = seq_frame_count("yawn", os.path.join(ROOT, "rig"))
    chk("A.yawn() 装的是 rig/seq/yawn", y.name == "yawn", y.name)
    chk("★ loop=False（循环版永不 finished，她就永远睡不下去）", y.loop is False)
    chk("snap=True：稀疏帧之间硬切，不要两个姿势互相溶解", y.snap is True)
    chk("帧数跟目录一致（砍过前摇，别把旧数字写死在代码里）", y.count == n,
        "%d vs 目录 %d" % (y.count, n))
    chk("时长 = 帧数/fps + 0.30s 收尾淡化 = %.2fs" % y.duration,
        abs(y.duration - (n / y.fps + 0.30)) < 1e-6)
    labels = [lab for lab, _ in A.MENU_LIVE]
    chk("菜单里有「打哈欠」", "打哈欠" in labels, str(labels))

    # ---- 2. 正对照：困（档 1）+ 预热好 + 到点 → 先演哈欠，这一刻还没睡 ----
    pet = make_pet(app)
    arm(pet)
    pet._maybe_sleep(0.1)
    act = pet.engine.action
    chk("★ 到点先挂上 yawn", getattr(act, "name", None) == "yawn",
        repr(getattr(act, "name", None)))
    chk("挂上哈欠的这一刻还没睡着（睡意是打完才落下来的）", pet.sleeping is False)
    loop(pet, app, 0.1)
    chk("演的是整帧序列，不是 19 层骨骼老皮",
        frame_idx(pet) is not None, str(pet.engine.last_raw.get("__frame.seq")))

    # ---- 3. ★ 排队引用不许每帧被清：清了就等于每帧重播（画面 = 抽搐）----
    loop(pet, app, 1.0)
    chk("★ 又跑了 1 秒，还是**同一个**哈欠对象（没被重新 play 换掉）",
        pet.engine.action is act, repr(getattr(pet.engine.action, "name", None)))
    chk("★ elapsed 往前走（每帧从头重播会一直贴在 0 附近）", act.elapsed > 1.0,
        "%.2f s" % act.elapsed)
    chk("画面在往后走帧（不是卡在抬手那一下）", (frame_idx(pet) or 0) >= 4,
        "idx=%s" % frame_idx(pet))
    chk("这一秒里她还没睡（哈欠没打完不许闭眼）", pet.sleeping is False)

    # ---- 4. 打完顺势接上 #50 的眼睛前摇 ------------------------------------
    # 一直跑到"她睡着"那一刻**再停**：入睡的第一档是 `_fall_asleep` 同步挂上的，
    # 晚一步就被下一档顶掉了，采样点会漂。
    t0 = time.time()
    pet.timer.start(16)
    try:
        while time.time() - t0 < y.duration + 1.5 and not pet.sleeping:
            app.processEvents()
            time.sleep(0.005)
    finally:
        pet.timer.stop()
    app.processEvents()
    chk("★ 哈欠播完 → 睡着", pet.sleeping is True,
        "等了 %.1fs，action=%s" % (time.time() - t0,
                                   repr(getattr(pet.engine.action, "name", None))))
    chk("睡着这一刻排队引用已经交还（留着=下次入睡被陈对象带偏）",
        pet._yawn_pending is None)
    # 档的数字**从 `SLEEP_RAMP` 现推**，不在这里抄一遍：上一版写死 0.30/0.55/0.20/0.94，
    # #50 把那四档换成"看得见的 alpha"之后这条就僵了 —— 红的是"数字变了"，
    # 不是"前摇坏了"。逐档形状由 tools/sched_context_check.py 的 [1b] 守。
    ramp = pet.SLEEP_RAMP
    depths = [depth_for_alpha(a) for a, _ in ramp]
    chk("接上的是前摇**第一档**（还看得出睁着），不是啪一下闭死",
        near(hold_depth(pet), depths[0]),
        "tag=%s depth=%.3f；闭死那一档 depth=%.3f"
        % (pet.engine.hold_tag, hold_depth(pet) or -1, depths[-1]))
    for i in range(len(ramp) - 1):
        gap = ramp[i + 1][1] - ramp[i][1]
        drive(app, gap + 0.05)
        chk("第%d档按 %.2fs 落地" % (i + 2, ramp[i + 1][1]),
            near(hold_depth(pet), depths[i + 1]),
            "depth=%s 期望 %.3f" % (hold_depth(pet), depths[i + 1]))

    # ---- 5. 负对照：素材没预热好 → 直接睡，绝不现场同步读 23 张 PNG ----
    pet2 = make_pet(app, warmed=False)
    arm(pet2)
    chk("开局 yawn 确实没预热", pet2.rig.seqs.get("yawn") is None)
    t0 = time.time()
    pet2._maybe_sleep(0.1)
    dt = time.time() - t0
    chk("没预热 → 不演哈欠、直接睡着（睡觉这件事本身不能被素材卡住）",
        pet2.sleeping is True and getattr(pet2.engine.action, "name", None) != "yawn",
        repr(getattr(pet2.engine.action, "name", None)))
    loop(pet2, app, 0.4)
    chk("★ 跑了一段主循环后仍然没有现场同步加载（真加载会卡住整个窗口）",
        pet2.rig.seqs.get("yawn") is None, "0.4s 窗口实跑 %.2fs" % dt)

    # ---- 6. 不困（档 3）→ 不演哈欠，坐着坐着直接闭眼 ----
    pet3 = make_pet(app, energy=80.0)
    arm(pet3)
    pet3._maybe_sleep(0.1)
    chk("★ 精力档 3 到点直接睡，不硬塞哈欠（她不困，哈欠是在说谎）",
        pet3.sleeping is True and getattr(pet3.engine.action, "name", None) != "yawn",
        repr(getattr(pet3.engine.action, "name", None)))

    # ---- 7. 哈欠中途点她一下 → 顶掉，而且这一轮不睡 ----
    pet4 = make_pet(app)
    arm(pet4)
    pet4._maybe_sleep(0.1)
    y4 = pet4.engine.action
    chk("前提：哈欠挂上了", getattr(y4, "name", None) == "yawn")
    loop(pet4, app, 0.6)
    clicked = click_body(pet4)
    chk("点她一下真顶掉了哈欠", getattr(clicked, "name", None) != "yawn",
        repr(getattr(clicked, "name", None)))
    chk("被打断这一刻她没睡", pet4.sleeping is False)
    # 入睡那条线仍然冷着（arm 拨的 PC=999，`_maybe_sleep` 现在只看它）：
    # 那个没打完的哈欠要是被当成"打完了"，第一次调用就会直接躺平。
    pet4._maybe_sleep(0.1)
    chk("★ 没打完就被顶掉的哈欠不会被判成'打完了'→ 这一刻还不睡",
        pet4.sleeping is False)
    # 同一段闲置里**不该再来一个哈欠**：#58 那道 120 s 冷却就是为这个加的
    # （否则"打一个 → 点一下 → 再打一个"会抽着打）。到点就直接闭眼。
    pet4._maybe_sleep(0.1)
    chk("同一段闲置（冷却内）再到点 → 不重演哈欠，直接闭眼",
        pet4.sleeping is True and getattr(pet4.engine.action, "name", None) != "yawn",
        "sleeping=%s 在放=%s" % (pet4.sleeping,
                                 getattr(pet4.engine.action, "name", None)))
    # 换一段**新**闲置（arm() 连冷却一起重置）才该演一条新哈欠，
    # 而不是把上面那个陈对象从队列里翻出来接着躺下。
    pet4.wake()
    arm(pet4)
    pet4._maybe_sleep(0.1)
    y4b = pet4.engine.action
    chk("★ 新的一段闲置到点演的是**新**哈欠（不是接着陈对象躺下）",
        getattr(y4b, "name", None) == "yawn" and y4b is not y4,
        repr(getattr(y4b, "name", None)))

    # ---- 8. 哈欠刚打完那一下有人在敲键盘 → 继续醒着 ----
    # 把"打完了"这一步摆出来（引擎在 finished 那一帧就是这么把 action 置 None 的），
    # 但**不经过**主循环 —— 主循环会在同一帧替她把觉睡了，那样这条就测不到了。
    def finish_yawn(p):
        p.engine.action.advance(y.duration + 0.05)
        p.engine.action = None
        return p._yawn_pending

    pet5 = make_pet(app)
    arm(pet5)
    pet5._maybe_sleep(0.1)
    chk("前提：哈欠挂上了", getattr(pet5.engine.action, "name", None) == "yawn")
    y5 = finish_yawn(pet5)
    pet5._maybe_sleep(0.1)
    chk("正对照：打完哈欠、没人理她 → 确实顺势睡过去（这条路径是活的）",
        pet5.sleeping is True and pet5._yawn_pending is None)
    pet5.wake()
    arm(pet5)
    pet5._maybe_sleep(0.1)
    y5b = pet5.engine.action
    chk("前提：唤醒后再到点，又挂上一条新哈欠",
        getattr(y5b, "name", None) == "yawn" and y5b is not y5)
    finish_yawn(pet5)
    PC[0] = 0.2                      # 这 4 秒里你在敲键盘/动鼠标：电脑重新热了
    pet5._maybe_sleep(0.1)
    chk("★ 打完哈欠时电脑又有人用了 → 不睡（顺势躺下之前会再读一次时间）",
        pet5.sleeping is False,
        "pc_idle 只有 0.2s，阈值 %.1fs" % pet5.state.sleep_gate(pet5.cfg["sleep_after"]))

    # ---- 9. 强制睡觉不留陈引用 ----
    pet6 = make_pet(app)
    arm(pet6)
    pet6._maybe_sleep(0.1)
    chk("前提：哈欠挂上了", getattr(pet6.engine.action, "name", None) == "yawn")
    pet6._sleep_now()
    chk("强制睡觉 → 立刻躺下", pet6.sleeping is True)
    chk("★ 排队引用被清掉（留着就是个永远等不到 finished 的陈对象）",
        pet6._yawn_pending is None, repr(pet6._yawn_pending))
    pet6.wake()
    arm(pet6)
    pet6._maybe_sleep(0.1)
    chk("唤醒后再到点，走的还是新哈欠而不是陈对象",
        getattr(pet6.engine.action, "name", None) == "yawn" and
        pet6._yawn_pending is pet6.engine.action)

    for p in PETS:
        p.stop_warmup()
    print("\n判定:", "全部通过" if not FAILS else "%d 条失败 -> %s" % (len(FAILS), FAILS))
    if os.path.exists(TMP):
        os.remove(TMP)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
