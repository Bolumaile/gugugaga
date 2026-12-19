# -*- coding: utf-8 -*-
"""基线（原始臂层，未延伸）全量 43 动作接缝扫描，口径与 `seam_probe.py` 一致。

为什么要单独做：延伸后 `rig/arm_*.png` 已被改写，
直接扫当前素材得不到"延伸前"的对照，只能拿 `rig/_orphan/` 的原始臂层搭一个临时 rig。
"""
import os
import sys
import shutil
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import seam_probe as SP                             # noqa: E402

RIG = os.path.join(ROOT, "rig")


def main():
    tmp = tempfile.mkdtemp(prefix="gugugaga_base_")
    for fn in os.listdir(RIG):
        if fn.endswith(".png") or fn == "_stack.json":
            shutil.copy2(os.path.join(RIG, fn), os.path.join(tmp, fn))
    for side in ("l", "r"):
        src = os.path.join(RIG, "_orphan",
                           "arm_%s_pre_extend_20260923_225728.png" % side)
        shutil.copy2(src, os.path.join(tmp, "arm_%s.png" % side))
    SP.RIG_DIR = tmp
    rows, _ = SP.scan(None, H=300, verbose=False)
    bad = [(r[0], r[2], r[3]) for r in rows if r[2] > 1]
    print("\n【基线 = 原始臂层】parts>1 的动作 %d / %d" % (len(bad), len(rows)))
    for lb, p, h in bad:
        print("   %-14s parts=%d holes=%d" % (lb, p, h))
    print("holes 合计 %d" % sum(r[3] for r in rows))
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
