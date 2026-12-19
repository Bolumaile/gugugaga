# -*- coding: utf-8 -*-
"""动作位移单位 A/B：裸像素（旧）vs 按身高换算（新）。

为什么要它：actions_skel 里 tx/ty 写的是裸像素，按 ACTION_REF_H 那档身高调的，
但角色实际跑在 DEFAULT_CONFIG["height"]=180。换算前所有位移相对体型偏大一倍。

**正对照**：H 正好等于 ACTION_REF_H 时 hscale 恒为 1.0，两栏必须逐像素相同。
不同就说明换算写错了，而不是"没效果"。

另外量一个不依赖人眼的判据：瞳孔层平移之后**溢出到眼白外**的像素数。
静止基线必须接近 0，否则"溢出=0"是恒真、不能当通过。
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from core.rig import Rig                                        # noqa
from core.anim_skel import ACTION_REF_H, to_nested              # noqa
from core import actions_skel as A                              # noqa

# 名字 -> (动作工厂, 峰值归一化时间, 特写框[本体比例], 参与位移的通道)
CASES = [
    ("idle_look_around  虹膜", A.idle_look_around, 0.22,
     (0.16, 0.20, 0.88, 0.48), ("iris_l.tx", "iris_r.tx")),
    ("idle_fidget_scarf 抬臂", A.idle_fidget_scarf, 0.35,
     (0.52, 0.28, 1.06, 0.74), ("arm_r.ty",)),
    ("idle_shift_weight 挪胯", A.idle_shift_weight, 0.40,
     (0.06, 0.58, 0.98, 1.04), ("hips.tx",)),
]


def render(rig, act, t, keys, hscale):
    act.hscale = hscale
    pose = act.sample(t)
    only = {k: pose[k] for k in keys if k in pose}
    return rig.render(to_nested(only))


def _shift_x(mask, dx):
    """横向平移、边缘补零（不用 np.roll，它会绕回另一侧）"""
    if dx == 0:
        return mask
    out = np.zeros_like(mask)
    if dx > 0:
        out[:, dx:] = mask[:, :mask.shape[1] - dx]
    else:
        out[:, :mask.shape[1] + dx] = mask[:, -dx:]
    return out


def iris_overflow(rig, act, t, hscale):
    """瞳孔滑出眼眶多少像素（左右各一个数）。

    **眼眶 = eye_l|eye_r|静止瞳孔**，再膨胀 1px。
    为什么不能只拿眼白层当参照：eye_l 是**带瞳孔孔的环**，静止时瞳孔本来就
    画在它的不透明区之外 —— 第一版就是这么算的，静止基线量到 134 px，
    那个"溢出"是恒真的废判据，直接废掉重来。
    现在静止基线必须≈0，否则这个数没有意义（下面会打印出来核对）。

    瞳孔层挂的是 head 骨、动作里又只写 iris_*.tx ⇒ 纯平移，几何算法就够。
    """
    from scipy import ndimage

    def alpha(name):
        return np.asarray(rig.layers[name])[..., 3] > 40

    iris = {s: alpha("iris_" + s) for s in ("l", "r")}
    socket = (alpha("eye_l") | alpha("eye_r") | iris["l"] | iris["r"])
    socket = ndimage.binary_dilation(socket, iterations=1)
    pose = act.sample(t)
    out = []
    for side in ("l", "r"):
        dx = int(round(pose.get("iris_%s.tx" % side, 0.0) * hscale))
        out.append(int((_shift_x(iris[side], dx) & ~socket).sum()))
    return out



def _mismatch(a, b):
    """两张同尺寸图差异超过 24 的像素占比。用来量"像不像参考长相"。"""
    x = np.abs(np.asarray(a, dtype=np.int16) - np.asarray(b, dtype=np.int16))
    return float((x.max(axis=2) > 24).mean())


def main():
    rows = []
    # 先拿参考身高那一档做"标准长相"，后面每个尺寸都跟它比。
    # 这才是真判据：换算对了 ⇒ 小尺寸上看着就是大尺寸等比缩小；
    # 光比"两栏是否相同"是恒真的（hscale 在参考身高本来就等于 1）。
    RH = int(ACTION_REF_H)
    refrig = Rig(os.path.join(ROOT, "rig"), work_h=RH, lazy_seqs=True)
    rox, roy, rW, rH = refrig.pad_l, refrig.pad_t, refrig.w, refrig.h
    ref = {}
    for title, factory, t, box, keys in CASES:
        ref[title] = render(refrig, factory(), t, keys, 1.0).convert("RGB")

    for H in (180, RH, 900):
        rig = Rig(os.path.join(ROOT, "rig"), work_h=H, lazy_seqs=True)
        ox, oy, W, Hh = rig.pad_l, rig.pad_t, rig.w, rig.h
        s_new = H / ACTION_REF_H
        for title, factory, t, box, keys in CASES:
            act = factory()
            raw = {k: round(float(act.tracks[k].at(t)), 1) for k in keys}
            im_old = render(rig, act, t, keys, 1.0)
            im_new = render(rig, act, t, keys, s_new)
            c = (ox + int(box[0] * W), oy + int(box[1] * Hh),
                 ox + int(box[2] * W), oy + int(box[3] * Hh))
            # 统一缩到 200px 宽：三个身高下特写框的物理尺寸差好几倍，
            # 不统一的话拼出来根本没法比。LANCZOS 而不是 NEAREST，
            # 因为这里要看的是"像不像"，不是逐像素结构。
            tw = 200
            th = int(tw * (c[3] - c[1]) / float(c[2] - c[0]))
            old = im_old.convert("RGB").crop(c).resize((tw, th), Image.LANCZOS)
            new = im_new.convert("RGB").crop(c).resize((tw, th), Image.LANCZOS)
            size = (tw, th)
            # 自相似：把参考长相的同一块特写缩到当前尺寸，看两栏各差多少
            rc = (rox + int(box[0] * rW), roy + int(box[1] * rH),
                  rox + int(box[2] * rW), roy + int(box[3] * rH))
            rs = ref[title].crop(rc).resize(size, Image.LANCZOS)
            sim = (_mismatch(old, rs), _mismatch(new, rs))
            over = None
            if "虹膜" in title:
                over = (iris_overflow(rig, act, 0.0, 1.0),        # 静止基线
                        iris_overflow(rig, act, t, 1.0),
                        iris_overflow(rig, act, t, s_new))
            rows.append((H, title, raw, s_new, old, new, sim, over))
            print(f"H={H:4d} {title:24s} 裸值{raw} hscale={s_new:.3f} "
                  f"与参考长相的差异 旧{sim[0]:.1%} 新{sim[1]:.1%}")
            if over:
                bad = "  ← 基线不为 0，这个判据不可信" if sum(over[0]) else ""
                print(f"        瞳孔滑出眼眶  静止基线{over[0]}  旧{over[1]}  新{over[2]}{bad}")

    pad, top = 10, 60
    w = max(max(r[4].width, r[5].width) for r in rows)
    h = max(max(r[4].height, r[5].height) for r in rows)
    cw = w * 2 + pad * 3 + 300
    sheet = Image.new("RGB", (cw, (h + top + pad) * len(rows)), (26, 26, 32))
    d = ImageDraw.Draw(sheet)
    y = 0
    for H, title, raw, s_new, old, new, sim, over in rows:
        d.text((pad, y + 4), f"H={H}  {title}  裸值 {raw}  hscale={s_new:.3f}",
               fill=(255, 230, 150))
        d.text((pad + 2, y + 22),
               f"旧：不换算   与参考长相差 {sim[0]:.1%}", fill=(255, 150, 150))
        d.text((pad * 2 + w + 2, y + 22),
               f"新：按身高换算   与参考长相差 {sim[1]:.1%}", fill=(150, 255, 170))
        d.text((pad + 2, y + 38),
               "判据：H=360 那行两栏必然相同（hscale=1），只有 180/900 能区分对错",
               fill=(150, 150, 165))
        if over:
            d.text((pad * 2 + w * 2 + 20, y + 4),
                   "瞳孔滑出眼眶(基线须为0)\n静止 %d\n旧 %d\n新 %d"
                   % (sum(over[0]), sum(over[1]), sum(over[2])),
                   fill=(180, 200, 255))
        sheet.paste(old, (pad, y + top))
        sheet.paste(new, (pad * 2 + w, y + top))
        y += h + top + pad
    out = os.path.join(ROOT, "rig", "_check", "_hscale_ab.png")
    sheet.save(out)
    print("->", out, sheet.size)



if __name__ == "__main__":
    main()
