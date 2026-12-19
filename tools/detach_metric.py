# -*- coding: utf-8 -*-
"""切鳍前/后：用接缝指标（连通块 / 内部空洞 / 贴边）客观比一遍。

不靠肉眼："到底改善没有"必须落到数上。旧 body 从 rig/_orphan 的备份取，
在临时目录里各建一个 Rig，同一批动作、同一套采样点跑 `seam_probe.analyze`。

用法：python tools/detach_metric.py
"""
import glob
import os
import shutil
import sys
import tempfile

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                      # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine              # noqa: E402
from core import actions_skel as A                            # noqa: E402
from tools.seam_probe import analyze                          # noqa: E402

RIG = os.path.join(ROOT, "rig")
DT = 1 / 60.0
CASES = ["arms_up", "salute", "wave", "hop", "auto_sit", "auto_dance",
         "hug_self", "stretch", "click_body_spin", "rapid_panic",
         "drop_land", "auto_salute"]


def build_old():
    tmp = tempfile.mkdtemp(prefix="gugugaga_oldbody_")
    for fn in os.listdir(RIG):
        if fn.endswith(".png"):
            shutil.copy2(os.path.join(RIG, fn), os.path.join(tmp, fn))
    shutil.copy2(os.path.join(RIG, "_stack.json"),
                 os.path.join(tmp, "_stack.json"))
    seq = os.path.join(RIG, "seq")
    if os.path.isdir(seq):
        shutil.copytree(seq, os.path.join(tmp, "seq"))
    bak = sorted(glob.glob(os.path.join(RIG, "_orphan", "body_pre_detach_*.png")))
    if not bak:
        print("!! 找不到 body 备份，无法对比")
        sys.exit(1)
    shutil.copy2(bak[-1], os.path.join(tmp, "body.png"))
    return tmp, os.path.basename(bak[-1])


def main():
    tmp, bak = build_old()
    print("旧 body = %s\n" % bak)
    H = 300
    rig_old = Rig(tmp, work_h=H)
    rig_new = Rig(RIG, work_h=H)

    entries = {}
    for grp in (A.MENU_POSE, A.MENU_FACE, A.MENU_EGG):
        for label, fn in grp:
            entries[getattr(fn, "__name__", label)] = (label, fn)
    entries["drop_land"] = ("交互·落地", A.drop_land)
    entries["rapid_panic"] = ("交互·慌张", A.rapid_panic)

    print("%-14s %-22s %-22s %s" % ("动作", "旧(切鳍前)", "新(切鳍后)", "判定"))
    print("-" * 78)
    tot = {"旧": [0, 0, 0], "新": [0, 0, 0]}
    for key in CASES:
        if key not in entries:
            continue
        label, fn = entries[key]
        out = {}
        for tag, rig in (("旧", rig_old), ("新", rig_new)):
            eng = SkelEngine(IdleDrive(H=H, seed=3))
            eng.play(fn(), force=True)
            dur = eng.action.duration
            step = max(1, int(dur / DT) // 14)
            mp = mh = mc = 0
            for i in range(int(dur / DT) + 1):
                eng.step(DT)
                if i % step:
                    continue
                p, h, c, _ = analyze(rig.render(eng.nested()))
                if (p, h, c) > (mp, mh, mc):
                    mp, mh, mc = p, h, c
            out[tag] = (mp, mh, mc)
            tot[tag][0] += mp
            tot[tag][1] += mh
            tot[tag][2] += mc
        o, n = out["旧"], out["新"]
        verdict = "→ 一样"
        if (n[0], n[1]) < (o[0], o[1]):
            verdict = "★ 变好"
        elif (n[0], n[1]) > (o[0], o[1]):
            verdict = "!! 变差"
        print("%-14s parts%d holes%-5d clip%-4d parts%d holes%-5d clip%-4d %s"
              % (label, o[0], o[1], o[2], n[0], n[1], n[2], verdict))
    print("-" * 78)
    print("合计  旧 parts%d holes%d clip%d   新 parts%d holes%d clip%d"
          % (tot["旧"][0], tot["旧"][1], tot["旧"][2],
             tot["新"][0], tot["新"][1], tot["新"][2]))
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
