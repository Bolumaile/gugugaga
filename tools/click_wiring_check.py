# -*- coding: utf-8 -*-
"""点击反馈的端到端检查：点身上真轮换坐下/挥手、点头顶真轮换摸头/捂脸、蹦跳真不再被点击触发。

第 10 节顺手管菜单本身：MENU_LIVE 里每一行整帧序列，磁盘上必须真有帧（指向缺失
素材的那行不报错，只是她站着不演）。

跑法（必须用带 PySide6 的那个 python）：
  QT_QPA_PLATFORM=offscreen <项目 python> tools/click_wiring_check.py

为什么单独一个文件：`_react_click` 是"点她一下有什么反应"的唯一入口，它的失效方式
全都长得像"正常工作"：
  * 点了但序列还没预热好就现场 `play()` → `Rig.render` 在主线程同步读几十张 PNG，
    点一下卡死 3~4 秒（真机上比不演还糟，而且任何渲染闸门都不会红）；
  * 轮换指针在"打算播"时就推进，结果那条被就绪检查跳过 → 下一次错位，读起来像
    "有时候连点两下都是同一个动作"；
  * 把蹦跳从点击路径摘掉时顺手从 `MENU_LIVE` 也删了 → 菜单里再也点不出蹦跳；
  * 改了点击池但没改预热顺序 → 真机开机头几秒点身上只有挥手，坐下永远轮不到。
这些只有喂真 `QMouseEvent`、并且看她**实际挂上的是哪条动作**才看得见。
"""
import os
import sys
import time
from unittest.mock import patch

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
from core.anim_skel import FrameSeq                     # noqa: E402
from core.rig import seq_frame_count                    # noqa: E402

TMP = os.path.join(ROOT, "rig", "_check", "_wiring_click.json")
FAILS = []


def chk(name, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + name + ("   " + detail if detail else ""))
    if not ok:
        FAILS.append(name)


def send(pet, kind, gx, gy):
    """造真 QMouseEvent 喂宿主的重写函数（不是调 _react_click 内部方法）。"""
    tl = pet.mapToGlobal(QPoint(0, 0))
    ev = QMouseEvent(kind, QPointF(gx - tl.x(), gy - tl.y()),
                     QPointF(gx, gy), Qt.LeftButton,
                     Qt.LeftButton if kind != QEvent.MouseButtonRelease else Qt.NoButton,
                     Qt.NoModifier)
    if kind == QEvent.MouseButtonPress:
        pet.mousePressEvent(ev)
    else:
        pet.mouseReleaseEvent(ev)


def click(pet, lx, ly):
    """一次干净的单击：按下再抬起，位移 0（不触发拖拽那条路）。"""
    tl = pet.mapToGlobal(QPoint(0, 0))
    gx, gy = tl.x() + lx, tl.y() + ly
    send(pet, QEvent.MouseButtonPress, gx, gy)
    send(pet, QEvent.MouseButtonRelease, gx, gy)
    return pet.engine.action


def run_loop(pet, app, seconds):
    """跑真主循环：躲猫猫那条是 QTimer.singleShot 驱动的，不跑循环它不发生。"""
    pet.timer.start(16)
    t0 = time.time()
    try:
        while time.time() - t0 < seconds:
            app.processEvents()
            time.sleep(0.005)
    finally:
        pet.timer.stop()


def body_xy(pet):
    r = pet.rig
    return int(r.pad_l + r.w * 0.5), int(r.pad_t + r.h * 0.72)


def head_xy(pet):
    r = pet.rig
    return int(r.pad_l + r.w * 0.5), int(r.pad_t + r.h * 0.18)


def cheek_xy(pet):
    """戳脸颊的落点：必须在"上半身两侧"这条判据里，**还得真打在剪影上**。

    原来取的是 rx=0.06 / ry=0.18 —— 实测那一行她的头只占到 rx 0.208 起，
    那个像素是透明的，`_part_at` 直接返回 None（= 打在空气上，压根没进点击分支）。
    于是第 5 节那条"点脸颊 → 眨眼"一直是**假通过**：它读的是上一次点击剩下的动作。
    现在挪到 ry=0.35 / rx=0.10（实测该列不透明，rx<0.24 落进 cheek）。
    """
    r = pet.rig
    return int(r.pad_l + r.w * 0.10), int(r.pad_t + r.h * 0.35)


def main():
    missing = [n for n in ("sit_down", "wave", "patpat", "shy_peek", "tumble", "walk_left")
               if not os.path.isdir(os.path.join(ROOT, "rig", "seq", n))]
    if missing:
        print("素材缺失 %s —— 这条闸门没测到任何东西，判失败（不是通过）" % missing)
        return 1

    # 预热线程静音：负对照要求 rig.seqs 里那两条一路是 None，
    # 后台偷偷读进来就会把"没预热所以不演"变成假通过。
    D._SeqWarmer.run = lambda self: None

    if os.path.exists(TMP):
        os.remove(TMP)
    D.STATE_PATH = TMP                       # 别把用户真存档写脏
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    cfg = D.load_config()
    # This fixture tests cold clicks with no background loading. Continuous
    # rotation now starts immediately and can independently prefetch wave/sit,
    # which would invalidate the negative control even when clicks are correct.
    cfg.update(sleep_after=600.0, bubble=False, companion=False, idle_talk=False,
               auto_play=False, continuous_play=False)
    pet = D.GugugagaSkel(cfg)
    app.processEvents()
    pet._greeted = True                      # 开场挥手是 EMOTE，会混进被测动作

    played = []
    orig_play = pet.play

    def spy(action, *a, **k):
        if action is not None:
            played.append(action.name)
        return orig_play(action, *a, **k)
    pet.play = spy

    # ---- 1. 四条素材的身份（点击池靠名字取，名字变了这里就得红）----
    chk("A.sit_video() 装的是 rig/seq/sit_down", A.sit_video().name == "sit_down",
        A.sit_video().name)
    chk("A.wave_video() 装的是 rig/seq/wave", A.wave_video().name == "wave",
        A.wave_video().name)
    chk("A.patpat_video() 装的是 rig/seq/patpat", A.patpat_video().name == "patpat",
        A.patpat_video().name)
    chk("A.shy_peek_video() 装的是 rig/seq/shy_peek", A.shy_peek_video().name == "shy_peek",
        A.shy_peek_video().name)
    chk("A.tumble_video() 装的是 rig/seq/tumble", A.tumble_video().name == "tumble",
        A.tumble_video().name)
    chk("A.walk_left_video() 装的是 rig/seq/walk_left",
        A.walk_left_video().name == "walk_left", A.walk_left_video().name)

    # ---- 2. 负对照：四条都没预热好 → 只眨眼，绝不现场加载 ----
    for n in ("sit_down", "wave", "patpat", "shy_peek"):
        chk("开局 %s 确实没预热" % n, pet.rig.seqs.get(n) is None)
    hx, hy = head_xy(pet)
    chk("head_xy 这个坐标真落在头顶（下面那段不然就是测空气）",
        pet._part_at(QPoint(hx, hy)) == "head", repr(pet._part_at(QPoint(hx, hy))))
    bx, by = body_xy(pet)
    chk("body_xy 这个坐标真落在身上", pet._part_at(QPoint(bx, by)) == "body",
        repr(pet._part_at(QPoint(bx, by))))
    pet.click_times = []
    act = click(pet, bx, by)
    chk("没预热 → 点身上退化成眨眼", getattr(act, "tag", None) == "blink",
        repr(getattr(act, "name", None)))
    pet.click_times = []
    act = click(pet, hx, hy)
    chk("没预热 → 点头顶也退化成眨眼", getattr(act, "tag", None) == "blink",
        repr(getattr(act, "name", None)))
    # 必须跑真主循环再查：`Rig.render` 是"engine.step 出的那条姿态里带序列名才去读"，
    # 只点一下不推进引擎，那次同步加载根本撞不到，断言就变成测空气
    # （2026-09-30 变异自证：把就绪检查删掉，单点 + 手搓一帧仍全绿，跑主循环才红）。
    t0 = time.time()
    with patch.object(pet.rig, 'load_seq', side_effect=AssertionError('Click synchronously decoded a sequence')):
        run_loop(pet, app, 0.4)
    dt = time.time() - t0
    chk("★ 演了一段主循环后仍然没有现场同步加载（真加载了会卡主线程 3~4 秒）",
        all(pet.rig.seqs.get(n) is None for n in
            ("sit_down", "wave", "patpat", "shy_peek")),
        "0.4s 窗口实跑 %.2fs" % dt)

    # ---- 3. 正对照：两条都就绪 → 点身上坐下/挥手轮流 ----
    pet.rig.load_seq("sit_down")
    pet.rig.load_seq("wave")
    # hop 也装上：真机里它一定在内存（预热名单有它、菜单能点到），
    # "点击不演蹦跳"这条断言只有在她**能**演的时候才算真的在测。
    pet.rig.load_seq("hop")
    chk("手动装载后三条都在内存",
        all(pet.rig.seqs.get(n) is not None for n in ("sit_down", "wave", "hop")))
    seen = []
    for _ in range(4):
        pet.click_times = []                 # 每次都算"单击"，别落进狂戳分支
        a = click(pet, bx, by)
        seen.append(getattr(a, "name", None))
        app.processEvents()
    chk("第 1 下 = 坐下", seen[0] == "sit_down", str(seen))
    chk("第 2 下 = 挥手", seen[1] == "wave", str(seen))
    chk("第 3 下 = 回到坐下（是轮换不是随机）", seen[2] == "sit_down", str(seen))
    chk("第 4 下 = 又是挥手", seen[3] == "wave", str(seen))

    # ---- 4. 硬断言：整条点击路径不许再出现蹦跳 ----
    chk("★ 点击路径任何一下都不是 hop（蹦跳只留菜单）", "hop" not in seen and "hop" not in played,
        "seen=%s played=%s" % (seen, played))
    labels = [lab for lab, _ in A.MENU_LIVE]
    chk("菜单里「蹦跳」还在（摘点击时别顺手删了菜单项）", "蹦跳" in labels, str(labels))

    # ---- 5. 头顶：摸头反应 / 捂脸偷看 轮换；脸颊仍然只动眼睛（骨骼只留眼睛）----
    for n in ("patpat", "shy_peek"):
        pet.rig.load_seq(n)
    head_seen = []
    for _ in range(4):
        pet.click_times = []
        a = click(pet, hx, hy)
        head_seen.append(getattr(a, "name", None))
        app.processEvents()
    chk("头顶第 1 下 = 摸头反应", head_seen[0] == "patpat", str(head_seen))
    chk("头顶第 2 下 = 捂脸偷看", head_seen[1] == "shy_peek", str(head_seen))
    chk("头顶第 3 下 = 回到摸头反应（是轮换不是随机）", head_seen[2] == "patpat", str(head_seen))
    chk("头顶第 4 下 = 又是捂脸偷看", head_seen[3] == "shy_peek", str(head_seen))
    cx, cy = cheek_xy(pet)
    chk("cheek_xy 这个坐标真落在脸颊", pet._part_at(QPoint(cx, cy)) == "cheek",
        repr(pet._part_at(QPoint(cx, cy))))
    pet.click_times = []
    a = click(pet, cx, cy)
    chk("点脸颊 → 眨眼，不是整帧序列", getattr(a, "tag", None) == "blink",
        repr(getattr(a, "name", None)))

    # ---- 5b. 两个池子各留各的锚点：中间夹一下身上的点击，头顶照样轮换 ----
    # 头顶第 5 下刚演完捂脸偷看 → 第 6 下该回到摸头反应。身上那一下是干扰项：
    # 如果两个池子共用一个"上次演过什么"的锚点，它会被身上的名字覆盖，
    # 于是头顶又选池首 —— 读起来是"摸头永远是同一条，捂脸偷看再也出不来"。
    pet.click_times = []
    h1 = getattr(click(pet, hx, hy), "name", None)
    pet.click_times = []
    click(pet, bx, by)
    pet.click_times = []
    h2 = getattr(click(pet, hx, hy), "name", None)
    chk("★ 头上两下中间隔着一下身上：两条还是换了（锚点别和身上池子共用）",
        h1 != h2 and {h1, h2} == {"patpat", "shy_peek"}, "%s / %s" % (h1, h2))

    # ---- 6. 狂戳（1.1 秒内 3 下）不插长序列 ----
    pet.click_times = []
    pet.rapid_cooldown = 0.0
    tl = pet.mapToGlobal(QPoint(0, 0))
    gx, gy = tl.x() + bx, tl.y() + by
    names = []
    for _ in range(5):
        send(pet, QEvent.MouseButtonPress, gx, gy)
        send(pet, QEvent.MouseButtonRelease, gx, gy)
        names.append(getattr(pet.engine.action, "name", None))
    # 前 2 下还算不出"这是狂戳"（窗口里只有 1、2 个时间戳），演长序列是对的；
    # 从第 3 下起必须一路只眨眼 —— 第 4 下最容易漏，因为 cooldown 已经把它
    # 挡在"喊一次烦"的分支外面，直接落回正常分支就会重新挂上 5 秒序列。
    chk("狂戳从第 3 下起不再挂坐下/挥手（5 秒序列被自己打断会读成抽搐）",
        all(n == "blink_double" for n in names[2:]), str(names))
    # 头顶同样：摸了又摸第 3 下起只眨眼。这条单独测，因为头顶的池子是后来加的，
    # 只按 `part == "body"` 写死的分支会漏掉它（漏了就是"狂摸她头会抽搐"）。
    pet.click_times = []
    pet.rapid_cooldown = 0.0
    gx, gy = tl.x() + hx, tl.y() + hy
    names = []
    for _ in range(5):
        send(pet, QEvent.MouseButtonPress, gx, gy)
        send(pet, QEvent.MouseButtonRelease, gx, gy)
        names.append(getattr(pet.engine.action, "name", None))
    chk("头顶狂戳从第 3 下起也不挂摸头/捂脸",
        all(n == "blink_double" for n in names[2:]), str(names))

    # ---- 7. 就绪推进不能错位：只有 wave 好时，指针不许白走 ----
    pet2 = D.GugugagaSkel(cfg)
    app.processEvents()
    pet2._greeted = True
    pet2.click_times = []
    pet2.rig.load_seq("wave")                # 只装 wave
    bx2, by2 = body_xy(pet2)
    # 每下都清空时间戳：这一段测的是"指针在只有一条就绪时白不白走"，
    # 连点会落进狂戳分支（那一段在第 6 节单独测），混进来就测不到东西。
    only_wave = []
    for _ in range(3):
        pet2.click_times = []
        only_wave.append(getattr(click(pet2, bx2, by2), "name", None))
    chk("只有一条就绪时反复点都演那条（不误演没装的）",
        all(n == "wave" for n in only_wave), str(only_wave))
    pet2.rig.load_seq("sit_down")            # 另一条现在才预热好
    pet2.click_times = []
    nxt = getattr(click(pet2, bx2, by2), "name", None)
    chk("补上第二条后立刻能轮到坐下（指针没被空转推歪）", nxt == "sit_down", repr(nxt))

    # ---- 8. 预热顺序：这两条必须进第一批，否则真机开机头几秒点身上只有挥手 ----
    # 用**全量**名单算：run() 只装"还没装上的"，被测 pet 这里已经手动装过两条了，
    # 拿它当前的 None 名单算第一批会漏掉 sit_down/wave，断言就变成测空气。
    names = list(pet.rig.seqs)
    names.sort(key=lambda n: (D._SeqWarmer.PRIORITY.index(n)
                              if n in D._SeqWarmer.PRIORITY else len(D._SeqWarmer.PRIORITY), n))
    batch1 = names[:D._SeqWarmer.MAX_PARALLEL]
    chk("sit_down 和 wave 都在预热第一批（run() 同一套排序）",
        "sit_down" in batch1 and "wave" in batch1, str(batch1))
    # 头顶那两条是**追加**到 PRIORITY 末尾的：把它们插到前面就会把 drag_held 挤到
    # 第二批，代价是"刚启动那几秒拎起她没反应"（那比摸头晚几秒才响应糟得多）。
    chk("新加的头顶两条没把 drag_held 挤出第一批",
        "drag_held" in batch1 and len(batch1) == D._SeqWarmer.MAX_PARALLEL, str(batch1))

    # ---- 9. 躲猫猫冒出来那一下 ----
    # 它原来播的是蹦跳（`_react_click("body")` 之前也是蹦跳），2026-09-30 一起摘了。
    # 这条不在点击路径上，是 QTimer.singleShot 驱动的，所以必须跑真主循环才看得见。
    played.clear()
    pet._peekaboo()
    run_loop(pet, app, 1.0)                  # 已经隐身，还没到 _show（2.0s）
    pet.rig.seqs["wave"] = None              # 模拟"这条还没预热好"
    run_loop(pet, app, 1.4)
    chk("躲猫猫：wave 没预热时不挂整帧序列，也不现场读 PNG",
        "wave" not in played and "sit_down" not in played and "hop" not in played
        and pet.rig.seqs.get("wave") is None, str(played))
    pet.rig.load_seq("wave")                 # 预热好了，再来一次
    played.clear()
    pet._peekaboo()
    run_loop(pet, app, 2.4)
    chk("躲猫猫：预热好了冒出来是挥手（不是轮换里的坐下，更不是蹦跳）",
        "wave" in played and "sit_down" not in played and "hop" not in played,
        str(played))
    # 招呼那一下走的原来是 `_react_click("head")`：头顶有了长序列之后，那条会在
    # 0.7 秒后被 `hide()` 截断（5.17 秒的摸头反应演了七分之一就消失）—— 这里守住
    # "别把头顶的长序列塞进躲猫猫"，改回去就会红。
    chk("★ 躲猫猫全程不挂头顶的长序列（0.7 秒就隐身，会演成半成品）",
        "patpat" not in played and "shy_peek" not in played, str(played))

    # ---- 10. 菜单每一行都得真有帧可放 ----
    # 指向缺失序列的那一行**不会报错**：`seq_frame_count` 给 0，工厂里 `or 1` 兜住，
    # `load_seq` 返回 None，于是她原地站着什么都不演 —— 真机上读起来像"菜单坏了"，
    # 而任何渲染闸门都不会红。删素材/改名字/把还没到货的动作先写进菜单，都靠这条叫出来。
    hollow = []
    for lab, fn in A.MENU_LIVE:
        act = fn()
        if isinstance(act, FrameSeq) and seq_frame_count(act.name) == 0:
            hollow.append((lab, act.name))
    chk("★ 菜单里没有指向空素材的行（试看那两条也算）", not hollow, str(hollow))
    labels = [lab for lab, _ in A.MENU_LIVE]
    for lab, want in (("小跑绊倒", "tumble"), ("侧身走动", "walk_left")):
        chk("菜单里有「%s」这一行" % lab, lab in labels, str(labels))
        row = [fn for l, fn in A.MENU_LIVE if l == lab]
        chk("「%s」挂的素材名真是 %s（换错素材时标签看不出来）" % (lab, want),
            len(row) == 1 and row[0]().name == want,
            str([getattr(f(), "name", None) for f in row]))

    pet.stop_warmup()
    pet2.stop_warmup()
    print("\n判定:", "全部通过" if not FAILS else f"{len(FAILS)} 条失败 -> {FAILS}")
    if os.path.exists(TMP):
        os.remove(TMP)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
