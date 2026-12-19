# -*- coding: utf-8 -*-
"""验证：① 启动多久出窗口 ② 帧序列是否被后台预热 ③ 见面挥手真的放出来了 ④ 退出是否干净。

跑法：python tools/_probe_startup.py            # 正常启动
      python tools/_probe_startup.py --busy    # 预热完那一刻假装用户正拖着她
                                               # （打招呼必须改期重试，不能被自主动作顶掉）
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from PySide6.QtCore import QTimer                      # noqa: E402
from PySide6.QtWidgets import QApplication             # noqa: E402

import gugugaga_skel as D                                  # noqa: E402

T0 = time.time()


def main():
    busy = "--busy" in sys.argv
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)

    t = time.time()
    pet = D.GugugagaSkel(D.load_config())
    t_ctor = time.time() - t
    pet.show()
    app.processEvents()
    t_show = time.time() - T0

    print("构造 GugugagaSkel        %.2fs%s" % (t_ctor, "   [--busy] 预热完时假装在拖她" if busy else ""))
    print("窗口可显示（累计）   %.2fs" % t_show)
    print("  rig.seqs 初始状态  %s"
          % {k: (len(v) if v else None) for k, v in pet.rig.seqs.items()})

    # 每 200ms 记一次在放的动作 tag：打招呼只播 5.3s，靠 2/5/9/13s 四个点采样
    # 很容易整段错过，那样"没挥手套"和"探针没赶上"就分不开了。
    seen = []
    greet_at = [None]      # 打招呼**发出去**的时刻：只认 _greeted 翻 True，
                           # 不能用 tag=="wave"（hover_wave 顶上来时也叫 wave）

    def sample():
        if pet._greeted and greet_at[0] is None:
            greet_at[0] = time.time() - T0
        act = pet.engine.action
        if act is not None:
            tag = getattr(act, "tag", None) or type(act).__name__
            if not seen or seen[-1] != tag:
                seen.append(tag)
    sampler = QTimer()
    sampler.timeout.connect(sample)
    sampler.start(200)

    if busy:
        def grab():
            pet.dragging = True
            print("  t=%.1fs  假装开始拖她" % (time.time() - T0))
        def release():
            pet.dragging = False
            print("  t=%.1fs  松手" % (time.time() - T0))
        QTimer.singleShot(4000, grab)
        QTimer.singleShot(6500, release)

    marks = {}

    def at(sec, tag):
        def go():
            marks[tag] = {k: (len(v) if v else None)
                          for k, v in pet.rig.seqs.items()}
            w = getattr(pet, "_warmer", None)
            act = pet.engine.action
            print("  t=%.1fs  seqs=%s  warmer=%s  greeted=%s  在放=%s"
                  % (time.time() - T0, marks[tag],
                     bool(w and w.isRunning()), pet._greeted,
                     (getattr(act, "tag", None) or type(act).__name__) if act else None))
        QTimer.singleShot(int(sec * 1000), go)

    for s in (2, 5, 9, 13):
        at(s, "t%d" % s)

    def finish():
        t = time.time()
        sampler.stop()
        pet.stop_warmup()
        print("stop_warmup 耗时     %.2fs" % (time.time() - t))
        w = getattr(pet, "_warmer", None)
        print("线程已结束           %s" % (not (w and w.isRunning())))
        print("最终 seqs            %s"
              % {k: (len(v) if v else None) for k, v in pet.rig.seqs.items()})
        print("放过哪些动作         %s" % (" → ".join(seen) or "（整个 14s 一个都没放）"))
        print("打招呼发出去于       %s"
              % ("%.2fs" % greet_at[0] if greet_at[0] is not None else "从未"))
        # 打招呼只在**非循环**时才会结束；这里同时验它出现过、且没有卡住不放
        ok = "wave" in seen and greet_at[0] is not None
        print("判定: %s（见面挥手%s）"
              % ("通过" if ok else "!! 失败",
                 "出现过" if ok else "从未出现"))
        app.quit()

    app.aboutToQuit.connect(pet.stop_warmup)
    QTimer.singleShot(14000, finish)
    rc = app.exec()
    print("app.exec 返回 %s   总耗时 %.1fs" % (rc, time.time() - T0))
    return 0 if ("wave" in seen and greet_at[0] is not None) else 1


if __name__ == "__main__":
    sys.exit(main())
