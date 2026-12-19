# -*- coding: utf-8 -*-
"""「趴下睡觉」这条链的端到端检查：闭上眼之后的身体戏，以及怎么起身。

跑法（必须用带 PySide6 的那个 python）：
  QT_QPA_PLATFORM=offscreen <项目 python> tools/sleep_chain_check.py [节号...]
  例：`... sleep_chain_check.py 6` 只跑几何那一节（全跑约 90 秒，节号见 main() 的 TESTS）。

#66 加的三段：`sleep_down`（站着闭眼 → 趴下，一次性）+ `doze_loop`（趴着打盹，
loop=True 常驻）+ 唤醒时把这两段**淡出**交还给站姿。为什么不并进
`tools/sched_context_check.py`：那份闸门管到"她闭上眼"为止，而且它每个宿主都把
`_sleep_chain_step` 按住了（量前摇的形状时不能让素材抢读同一个通道，见那边的注释）。

这条要守的失效方式，每一条在屏幕上都长得像"她在正常睡觉"：
  * 交接排在她自己淡出**之后** → 先露回站着闭眼的骨骼、再啪一下换成趴着 = 抖一下；
  * 忘了跳过 doze 的进场淡入 → 趴好的那一瞬间透出一层站姿；
  * doze 建成 `loop=False` → 三帧播完她就"站起来站着睡"，几秒后动作池还能把她顶走；
  * 动作池在睡着期间插一条 wave → 她从桌上弹起来挥手，然后接着趴（真机=夜里自己动）；
  * 叫她用**硬切**起身 → 帧几何和骨骼几何差 20px 宽、5px 脚低，就是"啪"；
  * 素材没预热就 play → `Rig.render` 在主线程同步读 16+3 张 PNG，整个窗口卡死；
  * 只查 `sleep_down` 一素材齐不齐 → doze 没进来时她每 3 秒重趴一次；
  * 菜单"强制睡觉"也被"电脑有输入"叫醒 → 你点名要她睡，自己动一下鼠标她就站起来了；
  * 画布下留白不够 → 安全缩比把整条链压到 90%/87%，她一开口趴下就小一号（台账 #66
    当真踩过：`pad_b` 从 0.090 退回 0.070 时没有任何一条几何闸门变红）。
所以这里全部喂**真时间**（跑她自己的 `_tick`），判据读的是**屏幕上那一拍到底在放哪条
序列的第几帧、alpha 是多少**（`engine.last_raw`），不是"她有没有睡着"这种恒真话。
"""
import json
import os
import sys
import time
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np                                        # noqa: E402
from PySide6.QtWidgets import QApplication                # noqa: E402

import gugugaga_skel as D                                 # noqa: E402
from core.rig import seq_frame_count                      # noqa: E402

TMP = os.path.join(ROOT, "rig", "_check", "_chain_state.json")
FAILS = []
PETS = []
CFG = {}
PC = [0.0]               # 假的那张"电脑多久没输入"表
CHAIN = ("sleep_down", "doze_loop")


def chk(name, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + name + ("   " + detail if detail else ""))
    if not ok:
        FAILS.append(name)


def drive(app, seconds):
    t0 = time.time()
    while time.time() - t0 < seconds:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


LOADING_GATES = []


def hold_sequence_loading(pet, names):
    """Keep the negative readiness condition real while asynchronous workers are active."""
    gate = threading.Event()
    LOADING_GATES.append(gate)
    decode = pet._loader.decoder
    def held(meta, cancelled):
        if os.path.basename(meta['dir']) in names:
            gate.wait()
        return None if cancelled() else decode(meta, cancelled)
    pet._loader.decoder = held


def make_pet(app, warmed=True, auto_play=False):
    """一个新宿主。warmed=False → 睡链素材没进内存；auto_play=True → 开动作池。

    `yawn_after=0`：哈欠那条素材（4 秒整帧）会在被测的这三秒里插进来，把
    "屏幕上出现 sleep_down"变成看运气。它本身由 tools/yawn_wiring_check.py 守。
    """
    pet = D.GugugagaSkel(dict(CFG))
    if not warmed:
        hold_sequence_loading(pet, CHAIN)
    pet.state.energy = 10.0               # 档 1：别让 sleep_gate 把阈值砍成 45% 干扰读数
    pet._greeted = True                   # 开场挥手会混进被测动作
    pet._poll_input = lambda dt: None     # 真机按键轮询会随机刷新 last_activity
    pet.cfg["yawn_after"] = 0.0
    pet.cfg["auto_play"] = auto_play
    pet.cfg["auto_play_after"] = 1.0
    for n in CHAIN:
        if warmed:
            pet.rig.load_seq(n)
        else:
            pet.rig.seqs[n] = None
    if auto_play:
        pet.rig.load_seq("wave")
        pet.rig.load_seq("sit_down")
    # 必须停：一只宿主的 `_tick` 要渲一整帧，攒几只一起跑会把一次 processEvents 拖到
    # 100ms 以上，那时量的就不是链子而是闸门自己（台账 #62）。被测那只由 watch() 启动。
    pet.timer.stop()
    drive(app, 0.05)
    PETS.append(pet)
    return pet


def arm(pet, idle=999.0):
    """把入睡那条线拨到"电脑冷了"，并清掉上一轮的在放/排队。"""
    PC[0] = float(idle)
    now = time.time()
    pet.last_interaction = now - 999.0
    pet.last_activity = now - 999.0
    pet._yawn_pending = None
    pet._yawn_at = 0.0
    pet.engine.stop_action()
    pet.engine.clear_hold()


def do_sleep(pet, forced=False):
    """让她睡着，返回"睡没睡成"。

    默认走**正常入睡**那条路（`_maybe_sleep`）：只有这条路 `_sleep_forced` 是假，
    才参与"电脑一动就醒"（#62）。用 `_fall_asleep(forced=True)` 测唤醒是测不出来的
    —— 第一版就把这两条混了，结果 [3] 整节"她没醒"红成一片（那是设计如此，不是缺陷）。
    菜单"强制睡觉"那条另起一节单独验（[8]：它也要趴下，但只能由"点她"叫醒）。
    """
    arm(pet)
    PC[0] = 999.0                          # 电脑冷着：入睡阈值过了
    pet.last_interaction = pet.last_activity = -1e9
    if forced:
        pet._sleep_now()
        return pet.sleeping and pet._sleep_forced
    pet._maybe_sleep(0.1)
    return pet.sleeping and not pet._sleep_forced


def watch(pet, app, secs):
    """跑她**自己的**主循环，把每一拍屏幕上的东西记成一行。

    只泵事件不跑 `_tick` 的话 `FrameSeq` 一步都不走（只有 `engine.step()` 会 advance），
    那"她趴下了""交接了"全是恒真的空话。跑完自查拍数，一次都没落地就直接红。
    """
    rows = []
    t0 = time.time()

    def slot():
        raw = pet.engine.last_raw or {}
        seq = raw.get("__frame.seq")
        rows.append({
            "t": time.time() - t0, "seq": seq, "idx": raw.get("__frame.idx"),
            "alpha": raw.get("__frame.alpha") if seq else None,
            "act": getattr(pet.engine.action, "name", None),
            "sleeping": pet.sleeping,
            "hold": pet.engine.hold is not None,
        })

    pet.timer.timeout.connect(slot)
    pet.timer.start(16)
    try:
        while time.time() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)
    finally:
        pet.timer.stop()
        pet.timer.timeout.disconnect(slot)
    app.processEvents()
    chk("前提：watch() 真跑了主循环（%.1fs 里落了 %d 拍）" % (secs, len(rows)),
        len(rows) >= max(6, int(secs * 20)), "拍数太少=这条时间线是空的，判据全恒真")
    return rows


def first(rows, seq):
    for r in rows:
        if r["seq"] == seq:
            return r
    return None


def last(rows, seq):
    hit = [r for r in rows if r["seq"] == seq]
    return hit[-1] if hit else None


def fading(rows, seq):
    """这条序列在屏上期间**有淡入/淡出**的那些拍。"""
    return [r for r in rows if r["seq"] == seq and r["alpha"] is not None
            and r["alpha"] < 0.999]


def opaque(r):
    """屏幕上这一拍素材是不是**完全不透明**。

    ★ 为什么不是 `r["alpha"] == 1.0`：`FrameSeq.sample()` 只在淡入/淡出期间**写**
    `__frame.alpha` 这个键，完全实的时候它压根不存在，`watch()` 记下来就是 None。
    也就是说 None = 1.0。第一版按 `== 1.0` 判"交接不透底"，把每一次正常交接都判成了
    失败 —— 报的是"alpha=None"，看着像探针坏了，其实是判据读错了缺省值。
    """
    return r["alpha"] is None or r["alpha"] > 0.999


def others(rows, keep):
    """这些拍里「不是 `keep`」的那些是什么序列 —— 报错文案用的集合。

    ★ 为什么要 `str()` 包一层：`seq` 为 None 的拍 = 屏幕上根本没有整帧素材（她把身体
    交还给骨骼层了）。`sorted({None, "sleep_down"})` 是 TypeError，而它正好崩在**判据的
    detail 表达式**里：变异矩阵第一次把 `doze_loop` 建成 `loop=False` 时，闸门就是这么
    崩掉的 —— rc=1、前面还挂着一条 FAIL，看上去像"这条维度测过了"。
    """
    return sorted({str(r["seq"]) for r in rows if r["seq"] != keep})


def fit_anchor(name):
    """这条素材的比例锚 `fit_box` 的 (宽, 高)，单位是**源 px**。读不到返回 None。

    为什么从 `meta.json` 现读而不问运行时对象：`rig._seq_meta[name]["box"]` 存的是
    **全动作并集**框（sleep_down 584 高、doze_loop 387 高 —— 躺姿的并集框量的是她
    趴开的那一下，跟静息姿势没关系），而真正决定缩放系数和脚线的 `fit_box` 只在落盘
    的 meta 里（`core/rig.py:647` 就是直接拿它算 `s = self.h / fit_box 高`）。
    两条素材锚高相等 ⇒ 缩比逐像素相等 ⇒ 接在同一条脚线上，这是"交接不跳号"唯一的凭据。
    """
    path = os.path.join(ROOT, "rig", "seq", name, "meta.json")
    try:
        with open(path, encoding="utf-8") as f:
            fb = json.load(f).get("fit_box")
    except (OSError, ValueError):
        return None
    if not fb:
        return None
    return (fb[2] - fb[0], fb[3] - fb[1])


def solid(img):
    a = np.asarray(img.convert("RGBA"))[:, :, 3] > 16
    ys, xs = np.nonzero(a)
    if not ys.size:
        return None
    return (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()), int(a.sum()))


# ================================================================ 1. 一条链走完
def test_chain(app):
    print("\n[1] 闭上眼 → 趴下 → 趴着打盹：一条链走到底")
    pet = make_pet(app)
    arm(pet)
    do_sleep(pet)
    chk("正对照：她确实睡着了（否则下面全是恒真）", pet.sleeping)
    rows = watch(pet, app, 9.0)

    lie = first(rows, "sleep_down")
    chk("★ 前摇走完（2.90s）之后屏幕上出现了 sleep_down", lie is not None,
        "没出现=链子根本没接上或素材名错了")
    if lie is None:
        return
    chk("趴下不早于闭上眼那一档（t ≥ 2.80s）", lie["t"] >= 2.80, "%.2fs" % lie["t"])
    early = [r for r in rows if r["seq"] == "sleep_down" and r["t"] < 2.80]
    chk("前摇期间不许提前趴下（否则'撑回去一下'那档看不见）", not early,
        "%d 拍" % len(early))

    n = seq_frame_count("sleep_down", D.RIG_DIR)
    hit = [r for r in rows if r["seq"] == "sleep_down"]
    # ★ 只量**末段**：趴下第 0 帧是从站姿淡入进来的，那 0.16s 本来就该透底，
    #   把它算成"淡出"是判据写错（第一版整条序列一起查，永远红）。
    #   真正要守的是末段：交接排在 her 自己开始淡出**之前**，所以她 never 露出站姿。
    tail = [r for r in hit if r["idx"] is not None and r["idx"] >= n - 2]
    chk("★ 趴下演到末段不淡出（一淡出就把站着闭眼的骨骼露回来了）",
        bool(tail) and not fading(tail, "sleep_down"),
        "末段 %d 拍，其中 %d 拍在淡" % (len(tail), len(fading(tail, "sleep_down"))))
    chk("趴下这条演到了末帧（idx %d）" % (n - 1),
        any(r["idx"] is not None and r["idx"] >= n - 1 for r in hit),
        "实测 idx 到 %s" % max([r["idx"] for r in hit if r["idx"] is not None] or [None]))

    doz = first(rows, "doze_loop")
    chk("★ 末帧交给 doze_loop（交接发生了）", doz is not None)
    if doz is None:
        return
    chk("交出去的是打盹的第 0 帧（=趴下末帧同一张姿势）", doz["idx"] == 0.0,
        repr(doz["idx"]))
    chk("★ 交接那一拍不透底（doze 的进场淡入被跳过了）", opaque(doz),
        "alpha=%s（None 才是实；报出小数就是淡入没跳）" % (doz["alpha"],))
    chk("趴好之后不再有淡出（她该一直趴着）",
        not fading(rows, "doze_loop"), "%d 拍在淡" % len(fading(rows, "doze_loop")))
    after = [r for r in rows if r["t"] > doz["t"]]
    chk("打盹期间一直是 doze（引擎没把她交回骨骼层）",
        all(r["seq"] == "doze_loop" for r in after),
        "跑偏到 %s" % others(after, "doze_loop"))
    idxs = sorted({r["idx"] for r in after if r["idx"] is not None})
    chk("★ 三帧真的在轮播（1.2fps 的呼吸，不是钉在一张上）",
        len(idxs) >= 2, "看到的帧号 %s" % idxs)
    chk("睡着的 6 秒里动作没断（doze 是 loop，不会自己 finished）",
        pet.engine.action is not None and pet._doze is pet.engine.action,
        "在放=%s" % getattr(pet.engine.action, "name", None))
    return pet, rows


# ================================================================ 2. 睡着不许被池子插队
def test_pool_yields(app):
    print("\n[2] 开着无聊动作池：睡着之后不许从桌上弹起来挥手")
    pet = make_pet(app, auto_play=True)
    arm(pet)
    now = time.time()
    pet.last_interaction = pet.last_activity = now - 99.0   # 早过了一轮间隔
    do_sleep(pet)
    rows = watch(pet, app, 8.0)
    pool = [r for r in rows if r["seq"] in ("wave", "sit_down")]
    chk("★ 睡链期间没出现 wave/sit_down", not pool,
        "%d 拍在演 %s" % (len(pool), sorted({r["seq"] for r in pool})))
    chk("前提：这条时间线上她真的趴下了（否则上面那条是恒真）",
        first(rows, "doze_loop") is not None)

    # 正对照：醒着、同样拨好时间，池子必须演得出来 —— 不然"没插队"是池子坏了
    pet2 = make_pet(app, auto_play=True)
    PC[0] = 0.0                                    # 电脑正在被用（池子的前提）
    pet2.last_interaction = pet2.last_activity = time.time() - 99.0
    rows2 = watch(pet2, app, 5.0)
    played = sorted({r["seq"] for r in rows2 if r["seq"] in ("wave", "sit_down")})
    chk("正对照：醒着没人理她时池子确实会演（%s）" % played, bool(played),
        "池子是死的 ⇒ 上面那条'没插队'什么也没验")


# ================================================================ 3. 被叫醒怎么起身
def test_wake(app):
    print("\n[3] 电脑一有输入 → 淡出起身，不许硬切")
    pet = make_pet(app)
    arm(pet)
    do_sleep(pet)
    rows = watch(pet, app, 6.5)
    if first(rows, "doze_loop") is None:
        chk("（前提不成立：她没趴下，第 3 段判不了）", False)
        return
    PC[0] = 0.2                                    # 你回到了键盘前
    t0 = time.time()
    pet._maybe_wake()
    chk("正对照：有输入 → 立刻走唤醒（sleeping 变假）", not pet.sleeping,
        "%.0fms" % ((time.time() - t0) * 1000))
    chk("★ 叫停用 stop_soon 淡出，不当场把 doze 扔掉", pet._doze is None)
    rows2 = watch(pet, app, 1.6)
    outs = [r for r in rows2 if r["seq"] == "doze_loop" and r["alpha"] is not None
            and r["alpha"] < 0.999]
    chk("起身途中看得见一次淡出（0.16s 交叉淡化，不是啪一下）", bool(outs),
        "%d 拍在淡，alpha %s" % (len(outs), [round(r["alpha"], 2) for r in outs][:4]))
    chk("淡出之后回到站姿（屏幕上不再有整帧素材）",
        not [r for r in rows2 if r["t"] > (outs[-1]["t"] if outs else 0) + 0.10
             and r["seq"]],
        "还挂着 %s" % sorted({r["seq"] for r in rows2 if r["seq"]}))
    blink = [r for r in rows2 if r["act"] == "blink_double"]
    chk("★ 醒了：眨两下眼宣布（不是挂着闭眼当没事）", bool(blink),
        "t=%s" % ([round(r["t"], 2) for r in blink][:3]))
    chk("闭眼档位已撤（hold 清空）", pet.engine.hold is None, str(pet.engine.hold))
    late = [r for r in rows2 if r["seq"] in CHAIN]
    chk("醒干净了：之后 1.6 秒里没再自己趴下",
        all(not opaque(r) for r in late),
        "%d 拍还趴在桌上（其中清醒可见的 %d 拍）"
        % (len(late), len([r for r in late if opaque(r)])))


def test_wake_midlie(app):
    print("\n[4] 趴到一半被叫醒：也走淡出，不许从半路硬切")
    pet = make_pet(app)
    arm(pet)
    do_sleep(pet)
    rows = watch(pet, app, 3.6)                  # 停在 sleep_down 演到一半
    lie = last(rows, "sleep_down")
    chk("前提：正好停在趴下的中途", lie is not None and lie["idx"] is not None
        and 0 < lie["idx"] < seq_frame_count("sleep_down", D.RIG_DIR) - 1,
        "末拍 idx=%s" % (lie and lie["idx"]))
    if lie is None:
        return
    PC[0] = 0.2                # 叫醒她的从来都是"有人回来了"；不拨这张表的话下一拍
    #                              `_maybe_sleep` 会因为她"电脑还冷着"立刻躺回去，
    #                              量到的红是入睡判据红，不是起身硬切
    pet.wake()
    rows2 = watch(pet, app, 1.2)
    outs = [r for r in rows2 if r["seq"] == "sleep_down" and r["alpha"] is not None
            and r["alpha"] < 0.999]
    chk("★ 中途叫停看得见淡出（把 elapsed 推到淡出起点，不是直接换动作）",
        bool(outs), "%d 拍在淡" % len(outs))
    chk("淡出在 0.5 秒内走完（不会挂着一张趴着的图不动）",
        bool(outs) and all(r["t"] < 0.5 for r in outs),
        "最后一拍淡出在 t=%.2f" % outs[-1]["t"] if outs else "没有淡出拍")
    chk("趴到一半被叫醒之后，睡链引用是干净的",
        pet._lie_pending is None and pet._doze is None,
        "lie=%s doze=%s" % (pet._lie_pending, pet._doze))


# ================================================================ 5. 素材没预热
def test_cold_start(app):
    print("\n[5] 素材还没预热好：宁可站着睡，也不许现场同步读 PNG")
    pet = make_pet(app, warmed=False)
    arm(pet)
    do_sleep(pet)
    rows = watch(pet, app, 6.0)
    chk("★ 没预热 → 屏幕上不出现睡链素材（play 会让主线程同步读 16+3 张 PNG）",
        not [r for r in rows if r["seq"] in CHAIN])
    chk("她仍然算睡着了（这条链是**加戏**，不是入睡的前提）", pet.sleeping)
    chk("引擎里没有半挂的动作", pet.engine.action is None,
        repr(getattr(pet.engine.action, "name", None)))
    chk("闭眼档位还在（站着睡 = #62 的老行为）", pet.engine.hold is not None)

    # 只缺 doze：这是"两条一起查"那道闸的正主。缺它还要演趴下 = 她每 3 秒重趴一次
    pet2 = make_pet(app)
    pet2.rig.seqs["doze_loop"] = None
    hold_sequence_loading(pet2, ("doze_loop",))
    arm(pet2)
    do_sleep(pet2)
    rows2 = watch(pet2, app, 8.0)
    chk("★ 只缺 doze_loop 时连 sleep_down 也不演（否则末帧交给空气，她反复趴下）",
        not [r for r in rows2 if r["seq"] == "sleep_down"],
        "%d 拍" % len([r for r in rows2 if r["seq"] == "sleep_down"]))


# ================================================================ 6. 三段几何接得上
def test_geometry(app):
    print("\n[6] 几何：进场不缩号、交接不跳号（台账 #66 的 pad_b 那一步）")
    pet = make_pet(app)
    rig = pet.rig
    # ★ 尺子必须先站直：`engine.nested()` 在**第一次 step 之前是空的**，拿空姿态去
    #   render 得到的是各通道缺省值拼出来的人（实测 185px 高），于是"素材首帧 180px"
    #   这条一量就红 —— 红的是尺子。跑 60 拍让平滑器收敛到真待机，底图才是她的真身高。
    for _ in range(60):
        pet.engine.step(0.016)
    rest = pet.engine.nested()
    base = solid(rig.render(rest))
    n = seq_frame_count("sleep_down", D.RIG_DIR)
    f0 = solid(rig.render(dict(rest, __frame={"seq": "sleep_down", "idx": 0.0,
                                             "alpha": 1.0, "only": 1.0})))
    fl = solid(rig.render(dict(rest, __frame={"seq": "sleep_down", "idx": float(n - 1),
                                             "alpha": 1.0, "only": 1.0})))
    d0 = solid(rig.render(dict(rest, __frame={"seq": "doze_loop", "idx": 0.0,
                                             "alpha": 1.0, "only": 1.0})))
    chk("前提：四张都量得出来（量不到=探针在量空气）",
        all(x for x in (base, f0, fl, d0)), "%s %s %s %s" % (base, f0, fl, d0))
    if not all(base and f0 and fl and d0):
        return
    H = rig.h                        # 画布上"角色本体高"的定义值，尺子的尺子
    hb = base[3] - base[1] + 1
    h0 = f0[3] - f0[1] + 1
    chk("前提：站姿底图量出来就是本体高（±4px）——尺子自己得先对",
        abs(hb - H) <= 4, "底图 %d px vs rig.h=%d" % (hb, H))
    chk("★ 趴下第 0 帧和站姿底图**同高**（±3px）：被画布下钳过就会在这里红",
        abs(h0 - hb) <= 3, "底图 %d px，素材首帧 %d px（下留白 pad_b=%d = %.3f·H）"
        % (hb, h0, rig.pad_b, rig.pad_b / float(rig.h)))
    chk("趴下末帧与打盹首帧的框一致（±1px）：交接不跳号",
        all(abs(a - b) <= 1 for a, b in ((fl[0], d0[0]), (fl[1], d0[1]),
                                         (fl[2], d0[2]), (fl[3], d0[3]))),
        "末帧 %s vs 打盹首帧 %s" % (fl[:4], d0[:4]))
    chk("两条躺姿素材的实心面积差 <1%（同一张姿势）",
        abs(fl[4] - d0[4]) < 0.01 * max(fl[4], d0[4]),
        "%d vs %d px" % (fl[4], d0[4]))
    anchors = [fit_anchor(k) for k in CHAIN]
    chk("★ 两条的静息框(宽,高)一致（源 px）——缩比与脚线相同才是'交接不跳号'的凭据",
        all(anchors) and abs(anchors[0][0] - anchors[1][0]) <= 1
        and abs(anchors[0][1] - anchors[1][1]) <= 1,
        "fit_box 宽高 %s（读不到=素材 meta 没写 fit_box，那两条各自缩放）" % (anchors,))
    for k in CHAIN:
        print("     %s: disp=%s box=%s fit_box=%s" % (k, rig._seq_meta[k]["disp"],
                                                      rig._seq_meta[k]["box"],
                                                      fit_anchor(k)))


# ================================================================ 7. 再睡一次
def test_second_sleep(app):
    print("\n[7] 睡 → 醒 → 再睡：上一次的对象不许留下来")
    pet = make_pet(app)
    arm(pet)
    do_sleep(pet)
    rows = watch(pet, app, 6.5)
    if first(rows, "doze_loop") is None:
        chk("（前提不成立：第一轮没趴下）", False)
        return
    old = pet._doze
    PC[0] = 0.2
    pet._maybe_wake()
    drive(app, 0.5)
    arm(pet)
    do_sleep(pet)
    rows2 = watch(pet, app, 7.0)
    chk("第二轮也走到了趴下（引用清了才会重新排）",
        first(rows2, "sleep_down") is not None)
    d2 = first(rows2, "doze_loop")
    chk("★ 交上来的 doze 是**新**对象（接着陈对象放会停在上一轮的相位）",
        d2 is not None and pet._doze is not old,
        "old=%s new=%s" % (getattr(old, "elapsed", None),
                           getattr(pet._doze, "elapsed", None)))
    chk("第二轮交接照样不透底（进场淡入也被跳过）",
        d2 is not None and opaque(d2), "alpha=%s" % (d2 and d2["alpha"]))


# ================================================================ 8. 菜单"强制睡觉"
def test_forced(app):
    print("\n[8] 菜单·强制睡觉：照样趴下，但鼠标叫不醒她（只有点她才行）")
    pet = make_pet(app)
    ok = do_sleep(pet, forced=True)
    chk("前提：走的是菜单那条路（_sleep_forced 为真，才和 [3] 不是同一条）", ok,
        "sleeping=%s forced=%s" % (pet.sleeping, pet._sleep_forced))
    rows = watch(pet, app, 6.5)
    chk("★ 强制睡觉也走这条链（用户要的是'她睡了'，不是'她闭上眼站着'）",
        first(rows, "doze_loop") is not None)

    PC[0] = 0.2                    # 你回到键盘前噼里啪啦打字
    rows2 = watch(pet, app, 2.0)
    chk("★ 电脑有输入也不醒（这是你点名要的觉，#52 定的规矩）",
        all(r["sleeping"] for r in rows2),
        "%d/%d 拍醒着（醒了=强制睡觉被鼠标打断了）"
        % (len([r for r in rows2 if not r["sleeping"]]), len(rows2)))
    chk("而且没半路站起来（屏幕上一直是 doze，没交回骨骼）",
        all(r["seq"] == "doze_loop" for r in rows2),
        "跑偏到 %s" % others(rows2, "doze_loop"))
    PC[0] = 0.2                    # 继续"有人在用电脑"
    pet.wake()                     # 只有"点她"这一条路能叫醒
    # ★ 这里**不能**把表拨回 999：真机上"点她"这一下本身就是鼠标输入，`GetLastInputInfo`
    #   当场归零，所以她醒来之后不可能立刻又够到入睡阈值。第一版留着 999 测，下一拍
    #   `_maybe_sleep` 就把她又按回去了（淡出被 `stop_action()` 硬切，[8] 最后一条红），
    #   红的是这张假表摆出来的**不可能状态**，不是产品。和 [4] 同一条坑。
    chk("点她 → 醒了", not pet.sleeping)
    rows3 = watch(pet, app, 1.2)
    chk("★ 醒完就一直是醒的（立刻躺回去 = 淡出被硬切、看着像抽了一下）",
        not pet.sleeping, "1.2 秒里又睡过去了")
    chk("起身走淡出（和自然醒同一条路，不是硬切）",
        bool([r for r in rows3 if r["seq"] in CHAIN and not opaque(r)]))
    chk("★ 强制睡觉醒来后引用干净（陈 doze 会让下一觉停在上一轮的相位）",
        pet._doze is None and pet._lie_pending is None,
        "doze=%s lie=%s" % (pet._doze, pet._lie_pending))


TESTS = (("1", test_chain), ("2", test_pool_yields), ("3", test_wake),
         ("4", test_wake_midlie), ("5", test_cold_start), ("6", test_geometry),
         ("7", test_second_sleep), ("8", test_forced))


def main():
    # 可以只点几节跑：`... tools/sleep_chain_check.py 6`。全跑约 90 秒，而变异矩阵
    # 一次只改一个维度、只需要看它该红的那一节 —— 不缩短的话 15 个维度就是半小时。
    want = sys.argv[1:]
    bad = [a for a in want if a not in dict(TESTS)]
    if bad:
        print("不认识的分节号 %s（可选 %s；不填=全跑）"
              % (bad, " ".join(k for k, _ in TESTS)))
        return 2
    for n in CHAIN:
        if not os.path.isdir(os.path.join(ROOT, "rig", "seq", n)):
            print("素材 rig/seq/%s 不在 —— 这条闸门没测到任何东西，判失败（不是通过）" % n)
            return 1
    # 预热线程静音：负对照要求那两条一路是 None，后台偷偷读进来就是假通过。
    D._SeqWarmer.run = lambda self: None
    D.is_fullscreen_video = lambda: False        # _quiet=True 会把整条睡觉路径短路
    D.system_idle_seconds = lambda: PC[0]        # 桩在**产品读的那个名字**上
    if os.path.exists(TMP):
        os.remove(TMP)
    D.STATE_PATH = TMP                           # 别把用户真存档写脏
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    CFG.update(D.load_config())
    CFG.update(sleep_after=90.0, bubble=False, companion=False, idle_talk=False,
               auto_play=False, continuous_play=False)  # This positive control watches the intermittent pool.

    for key, fn in TESTS:
        if want and key not in want:
            continue
        fn(app)

    for gate in LOADING_GATES:
        gate.set()
    for p in PETS:
        p.stop_warmup()
    if os.path.exists(TMP):
        os.remove(TMP)
    print("\n判定:", "全部通过" if not FAILS else "失败 %d 条 -> %s" % (len(FAILS), FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
