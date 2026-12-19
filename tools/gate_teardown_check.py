# -*- coding: utf-8 -*-
"""闸门自己的闸门：凡是造了宿主的脚本，收尾必须停掉帧序列预热线程。

跑法（系统 python 就够，不碰 Qt）：
  python tools/gate_teardown_check.py

为什么要有这一条：台账 #48 那次，`tools/typing_state_check.py` 打印"判定: 全部通过"
而进程以 0xC0000409 退出 —— 屏幕上全绿、铃却是响的。根因不在被测代码，在**脚本自己的收尾**：
`GugugagaSkel.__init__` 挂了 `QTimer.singleShot(1200, _warm_seqs)`，脚本末尾只要过一次
`processEvents()`，预热线程就点着了；线程还在跑时 Python 先回收它包着的 QThread，
PySide6 直接 abort。取证矩阵在 `tools/_scratch/probe48_teardown.py`：
线程在跑=3221226505，收尾停掉=0，线程没起来=0。

这个坑不看判据、只看文件名，所以任何新闸门都可能重新踩进去，而且症状是"我的判据没问题啊"。
正式入口 `gugugaga_skel.py` 用的是同一条规矩：`app.aboutToQuit.connect(pet.stop_warmup)`。
"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 造宿主的地方 = 需要收尾的地方。assets/tools 之外的根目录入口也算。
SCAN = ["gugugaga_skel.py", "gugugaga.py"]
SCAN_GLOB = ["tools/*.py"]

BUILD = "GugugagaSkel("          # 构造宿主
TEARDOWN = ("stop_warmup", "aboutToQuit")   # 两种合法收尾（手动停 / 挂到退出信号）


def violations(src):
    """一段源码里"造了宿主却没停线程"的证据 —— 纯函数，方便正对照。"""
    if BUILD not in src:
        return []
    if any(t in src for t in TEARDOWN):
        return []
    return ["缺 %s（造了宿主却没停预热线程）" % "/".join(TEARDOWN)]


def main():
    files = []
    for rel in SCAN:
        p = os.path.join(ROOT, rel)
        if os.path.isfile(p):
            files.append(p)
    for pat in SCAN_GLOB:
        d = os.path.join(ROOT, pat[:-4])
        for n in sorted(os.listdir(d)):
            if n.endswith(".py"):
                files.append(os.path.join(d, n))

    bad, ok_n = [], 0
    for p in files:
        v = violations(io.open(p, encoding="utf-8", errors="ignore").read())
        if v:
            bad.append((os.path.relpath(p, ROOT), v[0]))
        elif BUILD in io.open(p, encoding="utf-8", errors="ignore").read():
            ok_n += 1

    print("扫了 %d 个文件，其中 %d 个造宿主" % (len(files), ok_n + len(bad)))
    for name, why in bad:
        print("  FAIL  %s  %s" % (name, why))

    # 判据本身必须能红：同一套规则喂一段"造了宿主没收尾"的合成源码，要报出问题。
    ctl = violations("pet = GugugagaSkel(cfg)\nprint(pet.height_px)\n")
    print("  %s  正对照：合成源码（造宿主、没收尾）%s"
          % ("PASS" if ctl else "FAIL", "被报出来" if ctl else "没报出来 = 这条判据是恒真的"))
    if not ctl:
        bad.append(("(正对照)", "判据恒真"))

    # 空扫描集合也算失败：那意味着规则没测到任何东西。
    if ok_n + len(bad) == 0:
        bad.append(("(覆盖面)", "没有任何文件构造宿主 = 这条闸门在测空气"))

    print("\n判定:", "全部通过" if not bad else "%d 条待修" % len(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
