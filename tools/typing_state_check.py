# -*- coding: utf-8 -*-
"""陪打字状态机的断言探针：她什么时候坐下、什么时候走、中间不许闪。

跑法：python tools/typing_state_check.py        （需要 项目那个带 PySide6 的解释器）

为什么值得单独一个脚本：这个功能的**失败模式全是"看起来对但节奏错"**——
每 4 秒重播一次、你停手她赖着不走、你刚停 0.5 秒她就跑、抬头看你的那一下硬切。
这些用眼睛看十分钟不一定抓得住，用假时钟跑 30 秒只要两秒。

假时钟：把 gugugaga_skel.time 换成可控的钟，`pet._tick()` 手动推进。
不跑真 Qt 循环 ⇒ 30 秒模拟不用等 30 秒。渲染整个 stub 掉（一条 12ms，
两千条要 24 秒），只在最后**真渲一张**证明帧路径真的通。
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PySide6.QtWidgets import QApplication                    # noqa: E402
from core.anim_skel import FrameSeq                           # noqa: E402
from core import actions_skel as A                            # noqa: E402
import gugugaga_skel as D                                         # noqa: E402

DT = 1 / 60.0
FAILS = []
PETS = []          # 每个 new_pet() 登记的宿主，收尾要逐个停掉帧序列预热线程（见 main 末尾）


class Clock:
    def __init__(self, t=10000.0):
        self.t = t

    def time(self):
        return self.t

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakeWatcher:
    """替掉 core.watcher.InputWatcher：poll() 由测试直接喂 (在打字, 最后按键时刻)"""

    def __init__(self, clock):
        self.clock = clock
        self.typing = False
        self.last = 0.0

    def poll(self):
        return self.typing, self.last


def check(name, ok, detail=""):
    print("  %s  %s%s" % ("PASS" if ok else "!! FAIL", name,
                          ("   " + detail) if detail else ""))
    if not ok:
        FAILS.append(name)


def new_pet(**cfg_over):
    cfg = D.load_config()
    cfg.update({"idle_talk": False, "sleep_after": 0,
                "companion": True, "bubble": False})
    cfg.update(cfg_over)
    # 钟必须在**构造之前**换掉：GugugagaSkel.__init__ 里就取了 last_tick，
    # 拿真实时间戳（1.79e9）配假钟（1e4）会让第一帧 dt 是个巨大负数，
    # Smoother 的 exp(-dt/t) 直接 OverflowError —— 报错信息和功能本身毫无关系。
    clock = Clock()
    D.time = clock
    # This fake-input test starts in an ordinary desktop context. Reading the
    # real foreground window makes it fail whenever the operator is fullscreen.
    # Fullscreen transitions are driven explicitly below through the real tick.
    D.is_fullscreen_video = lambda: False
    pet = D.GugugagaSkel(cfg)
    # These assertions measure the typing state machine after its resource is ready.
    # Resource latency/cancellation is covered by sequence_loading_check.py.
    assert pet.rig.load_seq("typing_still") is not None
    pet.last_tick = clock.t
    pet.state.save = lambda *a, **k: None       # 别把测试值写进用户的存档
    pet._render = lambda: None
    pet._apply_mask = lambda: None
    pet.update = lambda: None
    pet._reposition_bubble = lambda: None
    w = FakeWatcher(clock)
    pet.input_watcher = w
    PETS.append(pet)                 # 见 main() 末尾的收尾：预热线程必须停
    return pet, w, clock


def run(pet, clock, secs):
    for _ in range(int(round(secs / DT))):
        clock.t += DT
        pet._tick()


def type_on(pet, w, clock, secs):
    for _ in range(int(round(secs / DT))):
        clock.t += DT
        w.typing = True
        w.last = clock.t
        pet._tick()


def seq_state(pet):
    a = pet.engine.action
    in_typing = isinstance(a, FrameSeq) and a.tag == "typing"
    alpha = pet.engine.pose.get("__frame.alpha", 1.0) if in_typing else None
    return a, in_typing, alpha


def main():
    app = QApplication([sys.argv[0]])
    random.seed(7)

    # ---- 1. 开始打字 → 她坐下，而且是淡入不是硬切 ------------------------
    pet, w, clock = new_pet()
    w.typing, w.last = True, clock.t
    for _ in range(3):
        clock.t += DT
        pet._tick()
    a0, in0, alpha0 = seq_state(pet)
    check("打字 3 帧内她就进入打字态", in0, "action=%s" % getattr(a0, "name", None))
    check("入场是淡入（第一帧 alpha<1）", alpha0 is not None and alpha0 < 1.0,
          "alpha=%s" % alpha0)
    type_on(pet, w, clock, 0.5)
    a1, in1, alpha1 = seq_state(pet)
    check("0.5s 后完全显形", in1 and alpha1 == 1.0, "alpha=%s" % alpha1)

    # ---- 2. 连续打字 30s：同一条实例、alpha 恒 1、不许每几秒重来一次 -----
    same, alphas, idxs = True, set(), set()
    for _ in range(int(30.0 / DT)):
        clock.t += DT
        w.typing, w.last = True, clock.t
        pet._tick()
        a, in_t, al = seq_state(pet)
        if a is not a1 or not in_t:
            same = False
        alphas.add(round(al if al is not None else -1, 3))
        idxs.add(round(pet.engine.pose.get("__frame.idx", -1), 2))
    check("30s 里没重播（实例始终是同一条）", same)
    check("30s 里 alpha 恒为 1（不闪回骨骼）", alphas == {1.0}, "取到 %s" % sorted(alphas))
    # 轮播这条要**真的有多帧**才有意义：只有 1 帧时 idx 恒为 0，断言"出现 >3 个
    # 不同 idx"会**恒假**、断言">1 个"会**恒真**，两种都是假通过。所以帧数从素材读。
    n = A.seq_frame_count("typing_still")
    if n > 1:
        check("每张定格都轮到过（%d 帧轮播）" % n,
              set(range(n)) <= {int(i) for i in idxs}, "%s" % sorted(idxs))
    else:
        print("  --    SKIP  轮播检查：rig/seq/typing_still 只有 1 帧，"
              "等第二张定稿丢进去再测")

    # ---- 3. 停手 2s 之内不许走，之后淡出走人 ----------------------------
    stop_t = clock.t
    w.typing = False
    clock.t += 1.0
    w.last = stop_t
    run(pet, clock, 1.0)
    _, in_t, _ = seq_state(pet)
    check("停手 1s 她还在敲（不许提前消失）", in_t)
    # 淡出**起点**要量出来，不是在某个猜测的时刻采样一次：FADE 只有 0.16s，
    # 断言"2.2s 时 alpha<1"会因为浮点累积误差正好落在窗口外，测的是探针不是功能。
    fade_seen = gone_at = None
    for _ in range(int(3.0 / DT)):
        clock.t += DT
        pet._tick()
        a, in_t, al = seq_state(pet)
        el = clock.t - stop_t
        if fade_seen is None and in_t and al is not None and al < 1.0:
            fade_seen = el
        if gone_at is None and fade_seen is not None and a is None and not in_t:
            gone_at = el
    check("停手满 2s 才开始退场（不早不晚）",
          fade_seen is not None and 1.95 <= fade_seen <= 2.2,
          "淡出起于 %s" % (("%.2fs" % fade_seen) if fade_seen else "从未"))
    check("退场是淡出不是硬切", fade_seen is not None)
    check("淡出跑完，动作让回给待机", gone_at is not None and gone_at <= 2.6,
          "收干净于 %s" % (("%.2fs" % gone_at) if gone_at else "从未"))

    # ---- 4. 淡出期间不许被立刻重新拉回键盘 -----------------------------
    w.typing, w.last = True, clock.t
    run(pet, clock, 0.3)
    _, in_t, _ = seq_state(pet)
    check("你接着敲，她就重新坐下", in_t)

    # ---- 5. 睡着 / 拖拽时不打扰 ---------------------------------------
    pet, w, clock = new_pet()
    pet.sleeping = True
    w.typing, w.last = True, clock.t
    run(pet, clock, 1.0)
    check("睡着时不陪打字", seq_state(pet)[1] is False)
    pet, w, clock = new_pet()
    pet.dragging = True
    w.typing, w.last = True, clock.t
    run(pet, clock, 1.0)
    check("被拖着时不陪打字", seq_state(pet)[1] is False)

    # Fullscreen is a separate input to the state machine, not a reason to
    # weaken the ordinary-typing assertions above. Exercise both transitions.
    pet, w, clock = new_pet()
    D.is_fullscreen_video = lambda: True
    type_on(pet, w, clock, 0.6)
    check("全屏时不进入陪打字", pet._quiet and not seq_state(pet)[1])
    D.is_fullscreen_video = lambda: False
    type_on(pet, w, clock, 0.7)
    check("退出全屏后重新进入陪打字", not pet._quiet and seq_state(pet)[1])
    D.is_fullscreen_video = lambda: True
    type_on(pet, w, clock, 0.8)
    check("再次全屏后陪打字正常退场", pet._quiet and pet.engine.action is None)

    # ---- 6. 「托腮看你」已经下架：敲多久都不许冒出来（骨骼触发回归钉子） --
    # 原来这条测的是"连续敲满 typing_glance_after 会抬头看你一次，且先淡出再切"。
    # 2026-09-29 那条动作整个删了：它抬 arm_r 托腮 + 歪头，全是眼睛以外的骨骼，
    # 一插就把她从整帧底图拽回 19 层老皮。所以判定反过来 —— 敲 20 秒也必须一直
    # 挂在同一条整帧序列上。断言写反一次，屏幕上的表现就是打字打到一半换脸。
    pet, w, clock = new_pet()
    w.typing, w.last = True, clock.t
    run(pet, clock, 1.0)
    a0, saw_typing, _ = seq_state(pet)
    names, alphas, same = set(), set(), True
    for _ in range(int(20.0 / DT)):
        clock.t += DT
        w.typing, w.last = True, clock.t
        pet._tick()
        a, in_t, al = seq_state(pet)
        names.add(getattr(a, "name", "None"))
        if al is not None:
            alphas.add(round(al, 3))
        if a is not a0 or not in_t:
            same = False
    check("敲 20 秒也不会切到「托腮看你」", "auto_typing_watch" not in names,
          "20s 里出现过的动作 %s" % sorted(names))
    check("前提：这 20 秒确实在打字态里（不是恒真通过）", saw_typing and same,
          "动作实例没换=%s" % same)
    check("全程 alpha 恒 1（没有淡出→骨骼→淡回的往返）", alphas == {1.0},
          "取到 %s" % sorted(alphas))

    # ---- 7. 真渲一张：帧路径确实通，不是只改了姿态字典 ----------------
    pet, w, clock = new_pet()
    w.typing, w.last = True, clock.t
    run(pet, clock, 1.0)
    pet._render = object            # 临时还原，走真的渲染
    try:
        import numpy as np
        img = pet.rig.render(pet.engine.nested())
        arr = np.asarray(img)[:, :, 3]
        ys, xs = np.nonzero(arr > 16)
        # 期望尺寸按 rig 自己算出来的显示尺寸对（别写死 234x440 —— 那是 H=440 的数，
        # 而 cfg 默认身高 180，写死就等于"永远测不过"）
        dw, dh = pet.rig._seq_meta["typing_still"]["disp"]
        got = (xs.max() - xs.min() + 1, ys.max() - ys.min() + 1)
        check("真渲出来的是那张整帧图（内容框对得上）",
              abs(got[0] - dw) <= 3 and abs(got[1] - dh) <= 3,
              "内容 %dx%d  期望 %dx%d" % (got[0], got[1], dw, dh))
    except Exception as e:
        check("真渲一张", False, repr(e))

    # ---- 7b. 淡化中间那几帧的垫底：必须是整帧底图，不许是 19 层骨骼 ------
    # `Rig._render_full` 在 alpha<1 时会先画一层垫底再叠帧图。原来垫的是骨骼
    # 静息帧，而它和整帧底图差 84% 的实心像素 —— 等于每条序列进出场那 0.16s
    # 先 dissolve 到老脸上、动作一结束又"啪"切回新脸。换脸没消失，只是被淡化
    # 包了一层。2026-09-29 把垫底换成整帧底图，这条钉子守着它别改回去。
    # 取 alpha=0.01：帧图只贡献 1%，这一帧几乎就是垫底本底，判据不会被
    # "序列图本来就和底图不一样"污染。
    try:
        import numpy as np
        # 先真的"停手"：只 stop_action() 的话下一拍 _maybe_companion 会因为
        # 还在 2s 退出窗口内而把打字态顶回来，参照姿态里就一直挂着 __frame。
        w.typing, w.last = False, 0.0
        run(pet, clock, 3.0)
        pet.engine.stop_action()
        run(pet, clock, 0.2)
        rest = pet.engine.nested()
        rig = pet.rig
        if "__frame" in rest:
            raise AssertionError("参照姿态里还挂着 __frame，三条断言会退化成恒等")
        if not rig._idle_fast_ok(rest):
            raise AssertionError("参照姿态过不了快路径判据，base 参照物就不是整帧底图")
        fade = dict(rest, __frame={"seq": "typing_still", "idx": 0.0,
                                   "alpha": 0.01, "only": 0.0})
        got = np.asarray(rig.render(fade), dtype=np.int16)
        base = np.asarray(rig.render(rest), dtype=np.int16)   # 出货待机：整帧底图
        # ★ 骨骼那张参照物怎么取：`load_front_idle()` 会把 `_idle_base` 也指到
        #   整帧底图（core/rig.py:983），只关 `front_idle` + 清 `_front` 拿到的
        #   还是整帧底图 —— 两条距离一模一样，看着像"断言恒假"，其实是参照物错了。
        #   必须连缓存一起清掉、重烘一遍。
        rig.front_idle = False
        rig._front = None
        rig._idle_base = None
        skel = np.asarray(rig.render(rest), dtype=np.int16)
        # 正对照：`_front=None` 时淡化垫底自动退回 `_draw_layers`（= 改之前的
        # 行为），这一帧就必须判"离骨骼近"。判不出来的话下面那条是恒真。
        old_fade = np.asarray(rig.render(fade), dtype=np.int16)
        # ---- 7c. 淡化走到 alpha=0 的那一拍（真机 2026-09-29 抓到 2 帧老皮）----
        # alpha≈0 时帧图一个像素都不画，`_render_full` 原来会一路掉到 `_draw_layers`
        # = 19 层骨骼。姿态本身在静息位 ⇒ 屏幕上就是骨骼静息那张脸，闪 1~2 帧。
        # 取 `_front=None` 的现在这一下 = 改之前的行为，当 7c 的正对照。
        zero = dict(rest, __frame={"seq": "typing_still", "idx": 0.0,
                                   "alpha": 0.0, "only": 0.0})
        old_zero = np.asarray(rig.render(zero), dtype=np.int16)
        rig.front_idle = True
        rig._idle_base = None
        rig.bake_idle_base()                 # 还原，别让后面的段落接着踩
        got_zero = np.asarray(rig.render(zero), dtype=np.int16)

        m = (base[..., 3] > 16) | (skel[..., 3] > 16)
        dist = lambda x, y: float(np.abs(x[..., :3] - y[..., :3])[m].mean())
        d_base, d_skel, d_ref = dist(got, base), dist(got, skel), dist(base, skel)
        check("两张垫底互相差得远（不然这条是恒真）", d_ref > 8.0,
              "整帧 vs 骨骼 平均色差 %.1f" % d_ref)
        check("正对照：垫底退回骨骼那一路时确实判成'离骨骼近'",
              dist(old_fade, skel) * 3.0 < dist(old_fade, base),
              "改前那帧 离骨骼 %.2f  离整帧 %.2f"
              % (dist(old_fade, skel), dist(old_fade, base)))
        check("淡化帧的垫底是整帧底图，不是骨骼", d_base * 3.0 < d_skel,
              "离整帧底图 %.2f  离骨骼 %.2f" % (d_base, d_skel))
        d0b, d0s = dist(got_zero, base), dist(got_zero, skel)
        check("正对照：alpha=0 那帧在改前确实露老皮",
              dist(old_zero, skel) * 3.0 < dist(old_zero, base),
              "改前那帧 离骨骼 %.2f  离整帧 %.2f"
              % (dist(old_zero, skel), dist(old_zero, base)))
        check("alpha=0（序列收尾那一两帧）不露老皮", d0b * 3.0 < d0s,
              "离整帧底图 %.2f  离骨骼 %.2f" % (d0b, d0s))
    except Exception as e:
        check("淡化垫底对拍", False, repr(e))

    # ---- 8. 回归：非循环序列（wave/hop）行为一字没变 ------------------
    wv = A.wave_video()
    mid = wv.sample(0.5)
    check("wave 时长没被 hold/loop 改动带跑",
          abs(wv.duration - (wv.count / wv.fps + 0.30)) < 1e-9,
          "%.4fs (%d 帧 @ %.0f fps)" % (wv.duration, wv.count, wv.fps))
    check("wave 中段不写 alpha（帧独占，和以前一样）", "__frame.alpha" not in mid)
    check("wave 没被叫停就永远不算 finished", wv.finished is False)
    wv.advance(9.9)
    check("wave 超时后 finished 成立（能正常结束）", wv.finished is True)

    # ---- 9. snap：定格之间必须硬切，不许线性插值 ------------------------
    # 帧数从**素材**读，不写死：写死成 2 的话，目录里换成 3 帧之后这条照样"通过"，
    # 但它测的就不再是屏幕上真的会跑出来的那条序列了。
    n = A.seq_frame_count("typing_still")
    two = FrameSeq("typing_still", count=n, fps=5.0, loop=True,
                   snap=True, tag="typing")
    raw = []
    for _ in range(60):
        two.advance(DT)
        raw.append(two.sample()["__frame.idx"])
    dwell0 = sum(1 for v in raw if v == 0.0)
    check("snap 序列只出整数帧号", all(v == int(v) for v in raw),
          "%s" % sorted(set(raw)))
    check("snap %d 帧各占约 1/%d（5Hz 硬切轮播）" % (n, n),
          set(raw) == {float(i) for i in range(n)}
          and 0.6 * 60 / n <= dwell0 <= 1.4 * 60 / n,
          "帧0 占 %d/60，期望约 %.0f" % (dwell0, 60.0 / n))
    soft = FrameSeq("typing_still", count=n, fps=5.0, loop=True, tag="typing")
    raw2 = []
    for _ in range(60):
        soft.advance(DT)
        raw2.append(soft.sample()["__frame.idx"])
    check("正对照：不 snap 就会出半帧（这条断言真的在区分两种行为）",
          any(v != int(v) for v in raw2))

    print("\n判定: %s" % ("全部通过" if not FAILS else "!! %d 条失败: %s"
                          % (len(FAILS), "、".join(FAILS))))
    app.processEvents()
    # 收尾必须停预热线程：`GugugagaSkel.__init__` 挂了 `QTimer.singleShot(1200,
    # _warm_seqs)`，上面那次 processEvents 就是它点火的地方。线程还在跑时 Python
    # 先把它包着的 QThread 回收掉，PySide6 直接 abort => 退出码 0xC0000409，
    # 屏幕上"判定: 全部通过"和"闸门失败"同时发生（台账 #48）。
    # 对照实验（tools/_scratch/probe48_teardown.py）：不停=3221226505，停掉=0，
    # 线程没起来=0。正式入口 `gugugaga_skel.py:1107` 用的是同一条：aboutToQuit→stop_warmup。
    for p in PETS:
        p.stop_warmup()
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
