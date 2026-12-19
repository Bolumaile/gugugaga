# -*- coding: utf-8 -*-
"""「被拎起」接线的端到端检查：拖起来真挂上、松手真淡出、没预热好真不挂。

跑法（必须用带 PySide6 的那个 python）：
  QT_QPA_PLATFORM=offscreen <项目 python> tools/drag_wiring_check.py

为什么单独一个文件：`tools/state_wiring_check.py` 守的是"她在不在用状态层"，
这条守的是鼠标那三个重写函数。它们各自都有"看起来完全合理但等于没接"的失效方式：
  * 挂在 mouseMoveEvent 里不加转换判断 → 每帧重建 FrameSeq，动画被一直拽回 t=0，
    屏幕上就是"她挂了个定格的姿势被你拖着走"；
  * 不查序列是否预热好 → 拖起来那一下主线程同步读整沓 PNG，卡 3~4 秒；
  * 松手直接换动作而不是 stop_soon → 硬切，"啪"一下位移。
这三种都不会让任何渲染类闸门变红，只有喂真鼠标事件才看得见。
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np                                            # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt        # noqa: E402
from PySide6.QtGui import QMouseEvent                         # noqa: E402
from PySide6.QtWidgets import QApplication                    # noqa: E402

import gugugaga_skel as D                                         # noqa: E402
from core import actions_skel as A                            # noqa: E402
from core.anim import Priority                                # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine              # noqa: E402

SEQ_DIR = os.path.join(ROOT, "rig", "seq", "drag_held")
TMP = os.path.join(ROOT, "rig", "_check", "_wiring_drag.json")
DT = 1 / 60.0
FAILS = []


def chk(name, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + name + ("   " + detail if detail else ""))
    if not ok:
        FAILS.append(name)


def send(pet, kind, gx, gy, button, buttons):
    """造真 QMouseEvent 喂给宿主的重写函数（不是调内部方法）。

    本地坐标 = 全局坐标 - 窗口左上角：拖拽位移读全局，`_part_at` 读本地，
    给错一个就是"探针以为在拖她，其实点在她身上"。
    """
    tl = pet.mapToGlobal(QPoint(0, 0))
    ev = QMouseEvent(kind, QPointF(gx - tl.x(), gy - tl.y()),
                     QPointF(gx, gy), button, buttons, Qt.NoModifier)
    if kind == QEvent.MouseButtonPress:
        pet.mousePressEvent(ev)
    elif kind == QEvent.MouseMove:
        pet.mouseMoveEvent(ev)
    else:
        pet.mouseReleaseEvent(ev)


def press(pet, x, y):
    send(pet, QEvent.MouseButtonPress, x, y, Qt.LeftButton, Qt.LeftButton)


def move(pet, x, y):
    send(pet, QEvent.MouseMove, x, y, Qt.LeftButton, Qt.LeftButton)


def release(pet, x, y):
    send(pet, QEvent.MouseButtonRelease, x, y, Qt.LeftButton, Qt.NoButton)


def run_loop(pet, app, seconds, on_tick=None):
    """跑真主循环（定时器 + processEvents），不是手搓 step。"""
    pet.timer.start(16)
    t0 = time.time()
    n = 0
    try:
        while time.time() - t0 < seconds:
            app.processEvents()
            if on_tick is not None:
                on_tick(n)
            n += 1
            time.sleep(0.005)
    finally:
        pet.timer.stop()
    return n


def main():
    if not os.path.isdir(SEQ_DIR):
        print("素材 rig/seq/drag_held 不在 —— 这条闸门没测到任何东西，判失败（不是通过）")
        return 1
    # 预热线程必须静音：负对照那段要求 rig.seqs["drag_held"] 一路是 None，
    # 后台偷偷读进来就会把"没预热所以不演"这条假通过。
    D._SeqWarmer.run = lambda self: None

    if os.path.exists(TMP):
        os.remove(TMP)
    D.STATE_PATH = TMP                       # 别把用户真存档写脏
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    cfg = D.load_config()
    cfg.update(sleep_after=600.0, bubble=False, companion=False, idle_talk=False)
    pet = D.GugugagaSkel(cfg)
    app.processEvents()
    pet._greeted = True                      # 开场挥手是 EMOTE，会顶掉被测动作，别混进来

    # ---- 1. 动作工厂的参数 ----
    disk = len([f for f in os.listdir(SEQ_DIR) if f.endswith(".png")])
    fs = A.drag_held()
    chk("帧数从素材目录现算（不写死）", fs.count == disk,
        "工厂 %d / 磁盘 %d" % (fs.count, disk))
    chk("loop=True：演多久由松手决定，事先没有秒数可给", fs.loop is True)
    chk("snap=True：稀疏关键帧之间硬切，不做互相溶解", fs.snap is True)
    chk("fps≈6.13 = 源片抽帧后的真实节拍（31→23 帧同一节拍）", abs(fs.fps - 6.13) < 0.01, "%.4f" % fs.fps)
    chk("tag='drag'（play() 靠它挡住拖拽期间的插队动作）", fs.tag == "drag", fs.tag)
    chk("priority=DRAG", fs.priority == Priority.DRAG, str(int(fs.priority)))

    # ---- 2. 负对照：序列没预热好，拖起来必须什么都不演 ----
    chk("开局确实没预热", pet.rig.seqs.get("drag_held") is None)
    x0, y0 = pet.mapToGlobal(QPoint(0, 0)).x() + 40, \
        pet.mapToGlobal(QPoint(0, 0)).y() + 40
    press(pet, x0, y0)
    for i in range(1, 7):
        move(pet, x0 + i * 25, y0 + i * 9)
    neg = pet._drag_seq()
    release(pet, x0 + 150, y0 + 60)
    chk("没预热 → 拖起来不挂载（挂了就会在主线程同步读整沓 PNG，卡 3~4 秒）",
        neg is None, repr(getattr(neg, "name", None)))

    # ---- 3. 正对照：预热好了，拖起来必须挂上 ----
    pet.rig.load_seq("drag_held")
    chk("手动装载成功", pet.rig.seqs.get("drag_held") is not None)
    press(pet, x0, y0)
    move(pet, x0 + 30, y0 + 12)
    seq = pet._drag_seq()
    chk("预热后拖过 5px 阈值 → 挂上 drag_held",
        seq is not None and seq.name == "drag_held", repr(seq))
    chk("挂的是 engine 当前那条（没被别的动作顶掉）", seq is pet.engine.action)

    # ---- 4. 连续移动不许把动画一直拽回 t=0 ----
    # 挂在 mouseMoveEvent 里不加转换判断的失效方式就是这个：动作每帧重建，
    # 屏幕上"她挂着第一个姿势被你拖着走"。查实例身份 + elapsed 是否推进。
    n = run_loop(pet, app, 0.6, lambda i: move(pet, x0 + 30 + i * 2, y0 + 12 + (i % 7)))
    chk("每帧都在拖，动画照样在推进（是同一个实例，没被反复重建）",
        seq is pet.engine.action and seq is pet._drag_seq() and seq.elapsed > 0.25,
        "%d 次拖拽 tick，elapsed=%.3fs" % (n, seq.elapsed))

    # ---- 5. 松手 = 淡出，不是硬切也不是永远挂着 ----
    release(pet, x0 + 200, y0 + 90)
    chk("松手后进入淡出期（_out_at 已锚）", seq._out_at is not None)
    run_loop(pet, app, 0.6)
    chk("淡出走完，动作真的没了（回落到整帧站姿底图）",
        pet.engine.action is None or pet.engine.action is not seq,
        repr(pet.engine.action))
    chk("不会再无限挂着", pet._drag_seq() is None)

    # ---- 6. 淡出途中又拎起来：撤销淡出，别"啪"一下重挂 ----
    # 必须在淡出还没走完时测：FADE=0.16s，上一段已经跑了 0.6s，那条早就没了，
    # 这时重拖拿到新实例是**正确**行为，拿它当 resume 的证据就是假通过。
    press(pet, x0, y0)
    move(pet, x0 + 30, y0 + 12)
    s2 = pet._drag_seq()
    release(pet, x0 + 30, y0 + 12)
    out_at = getattr(s2, "_out_at", None)
    chk("松手后确实进入淡出期", s2 is not None and out_at is not None)
    press(pet, x0, y0)
    move(pet, x0 + 30, y0 + 12)
    again = pet._drag_seq()
    chk("淡出途中重新拖起来 → 同一条序列 resume，没换新实例",
        again is s2 and again._out_at is None, repr(again))

    # ---- 7. 只点不拖（单击摸头/戳脸那条路）绝不能挂上 ----
    release(pet, x0 + 30, y0 + 12)
    run_loop(pet, app, 0.5)
    press(pet, x0 + 30, y0 + 12)
    release(pet, x0 + 30, y0 + 12)
    chk("点一下不拖 → 不挂 drag_held（那是摸头/戳脸，不是拎起来）",
        pet._drag_seq() is None)

    # ---- 8. 窗口静态包络盖得住全部帧吗（盖不住 = 真机被切）----
    # 内容被裁在离屏渲染里看不见：窗口能显示的区域是 rig/_mask_envelope.png。
    shape = (pet.rig.canvas_h, pet.rig.canvas_w)
    env = pet._load_envelope(shape)
    if env is None:
        print("  SKIP  没有 rig/_mask_envelope.png（运行时会 clearMask，不裁内容）")
    else:
        eng = SkelEngine(IdleDrive(H=pet.rig.h, seed=1))
        eng.play(A.drag_held(), force=True)
        worst, worst_i, union = 0, 0, np.zeros(shape, bool)
        for i in range(int(A.drag_held().duration / DT) + 6):
            eng.step(DT)
            a = np.asarray(pet.rig.render(eng.nested()))[..., 3] > 24
            union |= a
            out = int(np.count_nonzero(a & ~env))
            if out > worst:
                worst, worst_i = out, i
        chk("每一帧都在窗口包络内（伸出 = 真机被切一块）",
            worst == 0, "最坏第 %d tick 伸出 %d px" % (worst_i, worst))
        # 判据必须能失败：把包络换成左上四分之一，同一批帧必须数出东西来。
        half = env.copy()
        half[shape[0] // 4:, shape[1] // 4:] = False
        ctl = int(np.count_nonzero(union & ~half))
        chk("正对照：包络削掉四分之三后这段确实数得到伸出", ctl > 0, "%d px" % ctl)

    pet.stop_warmup()
    print("\n判定:", "全部通过" if not FAILS else f"{len(FAILS)} 条失败 -> {FAILS}")
    if os.path.exists(TMP):
        os.remove(TMP)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
