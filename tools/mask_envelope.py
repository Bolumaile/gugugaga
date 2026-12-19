# -*- coding: utf-8 -*-
"""算「全动作剪影包络」—— 给窗口 mask 用的**静态**区域。

为什么需要它
------------
`gugugaga_skel._apply_mask` 原来把窗口可见区域设成"当前帧的角色剪影"，并在
"剪影长出去了"时重建。逻辑上是对的，但 **Windows 应用窗口 region 是异步的**：
快速抬手时新区域还没生效，新伸出去的那几百个像素已经被旧区域裁掉。
用户看到的就是"像有一个竖屏框，一抬手就被框挡住一部分"。

而且待机剪影只有 96x182（比例 **0.527**）—— 这正是用户说的"9:16 竖屏框"：
他看到的不是窗口尺寸，是**能显示内容的那块区域**。

静态包络把"区域不够用"从时间轴上彻底消除：
任何动作的任何一帧都落在区域内，于是永远不需要动态扩大，也就没有延迟。

产出
----
  rig/_mask_envelope.png    全画布灰度图，255 = 在区域内（即接收鼠标点击）
  rig/_mask_envelope.json   元数据 {h, canvas, dilate, bbox, area_ratio}
  控制台：包络 bbox / 面积占比 / **第二遍独立验证的 0 裁切结论**

面积占比决定了"牺牲多少鼠标穿透"：包络外的像素点得透到桌面，包络内点不到。

用法
----
  python tools/mask_envelope.py                    # H=180 基准，膨胀 6px
  python tools/mask_envelope.py --h 180 --dilate 6

★ 验证到越界时**不写回产物**（除非 `--force`）：库里那张 PNG 是运行时直接读的，
  留一张"刚生成的、盖不住的"比留一张旧的更坏 —— 时间戳会说谎。
"""
import argparse
import json
import os
import sys

import numpy as np
from PIL import Image, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                       # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine               # noqa: E402
from core import actions_skel as A                             # noqa: E402

DT = 1 / 60.0
ALPHA_ON = 24          # 与 gugugaga_skel._apply_mask 的判据保持一致


def collect():
    """把动作库里所有能调到的动作函数收全（菜单 + 交互 + 参数化）。

    与 tools/anim_bench.py 的 collect() 同源——体检覆盖到哪些动作，
    包络就必须覆盖到哪些动作，否则体检全绿而窗口仍会裁。
    """
    out, seen = [], set()

    def add(label, fn, *args, **kw):
        try:
            act = fn(*args, **kw)
        except Exception:
            return
        key = getattr(act, "name", label)
        if key in seen:
            return
        seen.add(key)
        out.append((label, act))

    for grp in (A.MENU_POSE, A.MENU_FACE, A.MENU_EGG, A.MENU_LIVE):
        for lab, fn in grp:
            add(lab, fn)
    # ★ MENU_LIVE 必须扫：那才是右键菜单**真正给出**的那几条（整帧序列），上面三个
    #   分组是历史全库。2026-09-30 补 #51 时才发现这条闸门从 09-26 起就没再重跑，
    #   期间进来的 drag_held（#47）和 yawn（#51）都不在包络里。
    for lab, fn in [("被拎起·整帧", A.drag_held), ("陪打字·常驻", A.typing_loop)]:
        add(lab, fn)
    for lab, fn in [("拖拽·拎起", A.drag_lifted), ("拖拽·探边", A.drag_edge_peek),
                    ("交互·落地", A.drop_land), ("交互·慌张", A.rapid_panic),
                    ("交互·生气", A.rapid_angry), ("交互·头晕", A.rapid_dizzy),
                    ("交互·摸头", A.click_head_pat), ("交互·戳脸", A.click_cheek_puff),
                    ("交互·转圈", A.click_body_spin)]:
        add(lab, fn)
    for d in (1, -1):
        add("侧倾%d" % d, A.lean, d)
        add("转身%d" % d, A.turn_body, d)
        add("歪头%d" % d, A.head_tilt, d)
        add("转头%d" % d, A.head_turn, d)
    for s in ("l", "r", "both"):
        add("摆臂 " + s, A.arm_swing, s)
    add("挥手循环", A.wave_loop)
    return out


def seq_dirs():
    """`rig/seq/` 下的每一条整帧序列名（下划线开头的探针目录不算）。

    ★ 为什么不能只靠 collect()：collect() 枚举的是**菜单里那几条**，而
      `sleep_down` / `doze_loop` 哪张菜单都不指 —— 它们由宿主的入睡链直接 play。
      2026-10-06 台账 #66 就栽在这：包络停在 09-30，趴下的身体有 856 px/帧落在区域外，
      屏幕上表现为"她趴平时左右被切掉一条直线"。
      包络按**素材目录**枚举，菜单只管"能不能点到"，素材才决定"身体占哪几格"。
    """
    d = os.path.join(ROOT, "rig", "seq")
    return sorted(n for n in os.listdir(d)
                  if os.path.isdir(os.path.join(d, n)) and not n.startswith("_"))


def seq_sweep(rig):
    """逐帧渲染每条整帧序列（`only=1.0` = 只画素材本身，不叠骨骼）。"""
    for name in seq_dirs():
        if rig.seqs.get(name) is None:
            rig.load_seq(name)
        for i in range(len(rig.seqs[name])):
            a = np.asarray(rig.render({"__frame": {
                "seq": name, "idx": float(i), "only": 1.0, "wrap": 1.0
            }}))[..., 3]
            yield name, i, a > ALPHA_ON


def sweep(rig, acts, seed, stride=3):
    """跑一遍全部动作，yield 每张抽到的剪影二值图。

    stride=3 与 anim_bench 一致：60fps 模拟下每 3 帧取一张，
    相邻帧剪影差远小于 1px，不会漏掉形状变化。
    """
    for lab, act in acts:
        eng = SkelEngine(IdleDrive(H=rig.h, seed=seed))
        eng.play(act, force=True)
        n = int(act.duration / DT) + 6
        for i in range(n):
            eng.step(DT)
            if i % stride:
                continue
            a = np.asarray(rig.render(eng.nested()))[..., 3]
            yield lab, i, a > ALPHA_ON


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--h", type=int, default=180,
                    help="基准渲染高度（默认 180，即按 1:1 画布设计值定的最小档）")
    ap.add_argument("--dilate", type=int, default=6,
                    help="包络外扩像素数，给缩放取整/浮点抖动留余量")
    ap.add_argument("--force", action="store_true",
                    help="即使验证到越界也写回产物（默认越界就不写，避免库里留一张假新产物）")
    args = ap.parse_args()

    H = args.h
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    print("基准 H=%d  角色 %dx%d  画布 %dx%d  留白 l%d t%d r%d b%d"
          % (H, rig.w, rig.h, rig.canvas_w, rig.canvas_h,
             rig.pad_l, rig.pad_t, rig.pad_r, rig.pad_b))

    acts = collect()
    names = seq_dirs()
    print("动作数 %d   整帧序列 %d 条：%s" % (len(acts), len(names), "、".join(names)))

    # ---- 第一遍：累积并集 ----
    env = np.zeros((rig.canvas_h, rig.canvas_w), bool)
    n = 0
    for lab, i, s in sweep(rig, acts, seed=3):
        env |= s
        n += 1
    for lab, i, s in seq_sweep(rig):          # ★ 逐帧，不抽样：素材是离散的一张张
        env |= s
        n += 1
    print("采样帧数 %d   原始并集 alpha>%d 像素 %d (%.1f%%)"
          % (n, ALPHA_ON, int(env.sum()), 100.0 * env.mean()))

    # ---- 膨胀 ----
    im = Image.fromarray((env * 255).astype(np.uint8))
    for _ in range(args.dilate):
        im = im.filter(ImageFilter.MaxFilter(3))     # 3x3 膨胀一层 = 外扩 1px
    env = np.asarray(im) > 127

    ys, xs = np.nonzero(env)
    bbox = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    print("膨胀 %dpx 后 bbox x[%d,%d] y[%d,%d] = %dx%d (比例 %.3f)  面积占比 %.1f%%"
          % (args.dilate, bbox[0], bbox[2], bbox[1], bbox[3],
             bbox[2] - bbox[0], bbox[3] - bbox[1],
             (bbox[2] - bbox[0]) / max(1.0, bbox[3] - bbox[1]),
             100.0 * env.mean()))

    # ---- 第二遍：换 seed 独立验证 0 裁切 ----
    leak = []
    m = 0
    for lab, i, s in sweep(rig, acts, seed=7, stride=2):
        m += 1
        out = s & ~env
        if out.any():
            leak.append((lab, i, int(out.sum())))
    print("验证遍（seed=7，更密采样 %d 帧）：越界帧 %d" % (m, len(leak)))
    for r in leak[:8]:
        print("    %-14s 帧%-4d 越界 %d px" % r)

    # 整帧序列另算：这里**逐帧**渲染，和第一遍是同一批帧号，所以"越界 0"是构造保证，
    # 它的价值在于"今天库里的每一条都被包络盖住了"——哪天进来一条盖不住的，这一行会红。
    seq_leak = []
    q = 0
    for lab, i, s in seq_sweep(rig):
        q += 1
        out = s & ~env
        if out.any():
            seq_leak.append((lab, i, int(out.sum())))
    print("整帧序列验证（%d 帧，逐帧不抽样）：越界帧 %d" % (q, len(seq_leak)))
    for r in seq_leak[:8]:
        print("    %-14s 帧%-4d 越界 %d px" % r)
    leak += seq_leak

    ok = not leak
    out_png = os.path.join(ROOT, "rig", "_mask_envelope.png")
    if not ok and not args.force:
        # 盖不住就别往库里写：这次的症状正是"库里躺着一张盖不住的产物，而所有文档都说跑过了"。
        # 宁可留旧的那一张（旧的可能更盖不住，但至少有时间戳可查），也别留一张看起来是新的假产物。
        print("\n结论:", "**有越界 → 产物没写回**（加大 --dilate，或先修素材被画布切的问题；"
                        "明知要硬写才加 --force）")
        return 1
    im.save(out_png)
    with open(os.path.join(ROOT, "rig", "_mask_envelope.json"), "w",
              encoding="utf-8") as f:
        json.dump({"h": H, "canvas": [rig.canvas_w, rig.canvas_h],
                   "dilate": args.dilate, "bbox": bbox,
                   "area_ratio": round(float(env.mean()), 4),
                   "seqs": names,
                   "note": "全动作剪影并集（含膨胀）；255=窗口可见/接收鼠标；"
                           "seqs=已逐帧并入的整帧序列",
                   }, f, ensure_ascii=False, indent=2)
    print("saved ->", out_png)
    print("\n结论:", "通过（结构上不可能裁到角色）" if ok
          else "**已按 --force 硬写：仍有越界，窗口 mask 会切到角色**")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
