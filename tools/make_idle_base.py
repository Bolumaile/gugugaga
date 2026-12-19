"""把"画好的站立整帧图"上的眼睛抹平成毛发，产出真正的整帧待机底图。

为什么要抹而不是挖洞：挖出来的是**透明洞**，桌宠头顶着桌面，
洞会漏出桌面背景 = 两个方块。抹成毛发之后，骨骼的眼睛画在上面，
闭眼时露出的也是毛发 —— 这才是"底图整帧化、骨骼只留一双眼"。

顺带解决了位置对不齐：抹的范围 = **「骨骼会画眼睛的地方」向外扩**，
骨骼的眼落在哪儿都不会和原图的眼睛叠影。

用法：
  python tools/make_idle_base.py                     # 默认拿 sit_down 第 0 帧
  python tools/make_idle_base.py <序列名> [--frame N]

产出：
  rig/idle_base.png   与 rig/seq/<序列>/f_NN.png **同一像素网格**（同一裁切框）
  rig/idle_base.json  {"seq": ..., "frame": ...} —— 装载时借用那条序列的
                      box/fit_box/pos/disp，保证和动作**逐像素同比例**
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                    # noqa: E402
from core.anim_skel import face_fix, to_nested              # noqa: E402

MASK_H = 600          # 算眼睛落点用的工作高度：越高越准，最后映回源网格
EYEB = ("eye_l", "eye_r", "iris_l", "iris_r")
BG = np.array([236, 232, 226], np.uint8)     # 假桌面，方便看透明区


def rest_pose(rig):
    flat = {}
    face_fix(flat, rig.h)
    return to_nested(flat)


def eye_footprint(rig, rest):
    """骨骼在画布上真正会画眼睛的区域（睁眼态）。"""
    noeyes = {b: dict(c) for b, c in rest.items()}
    for b in EYEB:
        noeyes[b] = {"alpha": 0.0}
    a = np.asarray(rig.render(rest)).astype(np.int16)
    b = np.asarray(rig.render(noeyes)).astype(np.int16)
    return np.abs(a - b).sum(axis=2) > 12


def shot(a):
    al = a[..., 3:4].astype(np.float32) / 255.0
    o = a[..., :3].astype(np.float32) * al + (1 - al) * BG.astype(np.float32)
    return Image.fromarray(o.clip(0, 255).astype(np.uint8), "RGB")


def place(rig, seq, frame_img):
    """按引擎装载序列的方式，把一张图铺进画布（同一个 box/fit_box 落点）。

    返回 (画布数组, 实际铺上的 (px, py, hh, ww))。hh/ww 可能小于 disp —— 画布装
    不下时被切掉，映射掩码必须用**实际铺上的**那块，不能按 disp 算。
    """
    m = rig._seq_meta[seq]
    fw, fh = m["disp"]
    px, py = m["pos"]
    a = np.asarray(frame_img.resize((fw, fh), Image.LANCZOS))
    canvas = np.zeros((rig.canvas_h, rig.canvas_w, 4), np.uint8)
    hh = min(a.shape[0], rig.canvas_h - py)
    ww = min(a.shape[1], rig.canvas_w - px)
    canvas[py:py + hh, px:px + ww] = a[:hh, :ww]
    return canvas, (px, py, hh, ww)


def fonts():
    for t in ("msyh.ttc", "msyhbd.ttc", "arial.ttf"):
        try:
            return ImageFont.truetype(t, 15), ImageFont.truetype(t, 12)
        except Exception:
            pass
    return ImageFont.load_default(), ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("seq", nargs="?", default="sit_down")
    ap.add_argument("--frame", type=int, default=0)
    ap.add_argument("--grow", type=int, default=4,
                    help="眼睛落点向外扩张的像素（按 180 显示尺度给，再换算到源网格）")
    args = ap.parse_args()

    fp = os.path.join(ROOT, "rig", "seq", args.seq, "f_%02d.png" % args.frame)
    if not os.path.exists(fp):
        print("!! 没有 %s" % fp)
        return 1
    src = Image.open(fp).convert("RGBA")
    sw, sh = src.size

    # ---- 1) 高分辨率下求"骨骼会画眼睛的地方" ----
    rig = Rig(os.path.join(ROOT, "rig"), work_h=MASK_H)
    rest = rest_pose(rig)
    mk = eye_footprint(rig, rest)
    canvas, (px, py, hh, ww) = place(rig, args.seq, src)
    print("MASK_H=%d 画布 %dx%d  底图落点 (%d,%d) 铺上 %dx%d  眼睛落点 %d px"
          % (MASK_H, rig.canvas_w, rig.canvas_h, px, py, ww, hh, int(mk.sum())))

    # ---- 2) 落点映回源网格并外扩 ----
    # ★ 只能裁"底图真正铺上的那块"再缩放。以前把整张 816x816 画布硬压到 340x611，
    #   掩码既错位又只剩一半面积，眼睛根本没抹掉（图上看见两对眼）。
    g = np.zeros((sh, sw), np.uint8)
    cv2.resize((mk[py:py + hh, px:px + ww] * 255).astype(np.uint8), (sw, sh),
               dst=g, interpolation=cv2.INTER_NEAREST)
    fh = rig._seq_meta[args.seq]["disp"][1]
    # 外扩量要在**源网格**上成立，所以按"源 px / 显示 px"换算
    k = max(3, 2 * int(round(args.grow * sh / float(fh))) + 1)
    g = cv2.dilate(g, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    print("源网格 %dx%d  待抹 %d px（%.2f%%）  椭圆核 %d  "
          "= 显示尺度上向外扩约 %d px"
          % (sw, sh, int((g > 0).sum()), 100.0 * (g > 0).mean(), k, args.grow))

    # ---- 3) 抹平。inpaint 只吃 BGR，alpha 原样带过去 ----
    # ★ s[..., :3] 已经是 RGB，只做一次 RGB->BGR。以前先手动 [2,1,0] 翻一遍、
    #   又让 cv2 再翻一遍 = 没翻，红蓝对调，抹出来的脸整个发紫。
    s = np.asarray(src)
    bgr = cv2.cvtColor(s[..., :3], cv2.COLOR_RGB2BGR)
    out = cv2.inpaint(bgr, (g > 0).astype(np.uint8), 5, cv2.INPAINT_TELEA)
    res = np.dstack([cv2.cvtColor(out, cv2.COLOR_BGR2RGB), s[..., 3]])
    Image.fromarray(res, "RGBA").save(os.path.join(ROOT, "rig", "idle_base.png"))
    with open(os.path.join(ROOT, "rig", "idle_base.json"), "w",
              encoding="utf-8") as f:
        json.dump({"seq": args.seq, "frame": args.frame}, f, ensure_ascii=False)
    print("-> rig/idle_base.png  %dx%d  + rig/idle_base.json" % (sw, sh))

    # ---- 4) 证据图：旧待机 vs 新待机，180 实际尺寸 + 脸部放大 ----
    rig2 = Rig(os.path.join(ROOT, "rig"), work_h=180)
    rig2.fast_idle = False
    rest2 = rest_pose(rig2)
    base, _ = place(rig2, args.seq, Image.fromarray(res, "RGBA"))
    rig2._idle_base = Image.fromarray(base, "RGBA")
    rig2._base_rest = {b: dict(c) for b, c in rest2.items() if b not in EYEB}
    for b in EYEB:
        rig2._base_rest[b] = {"alpha": 0.0}
    rig2.fast_idle = True
    new_open = np.asarray(rig2.render(rest2))
    noeyes2 = {b: dict(c) for b, c in rest2.items()}
    for b in EYEB:
        noeyes2[b] = {"alpha": 0.0}
    new_shut = np.asarray(rig2.render(noeyes2))

    rig3 = Rig(os.path.join(ROOT, "rig"), work_h=180)
    rig3.fast_idle = True
    old_open = np.asarray(rig3.render(rest2))
    rig3.bake_idle_base()
    old_shut = np.asarray(rig3.render(noeyes2))

    ys, xs = np.nonzero(mk)
    sc = 180.0 / MASK_H                      # 落点框从 MASK_H 画布换到 180 画布
    face = (max(0, int(xs.min() * sc) - 12), max(0, int(ys.min() * sc) - 12),
            int(xs.max() * sc) + 12, int(ys.max() * sc) + 12)
    Z = 4
    f, fs = fonts()
    row = [("旧待机 烘骨骼·睁眼", old_open), ("旧待机 ·闭眼", old_shut),
           ("新待机 整帧+骨骼眼·睁", new_open), ("新待机 ·闭眼", new_shut)]
    pad = 8
    im0 = shot(old_open)
    W, Hh = im0.size
    face_w, face_h = face[2] - face[0], face[3] - face[1]
    sheet = Image.new("RGB", (pad + 4 * (W + pad), 30 + Hh + 22 + face_h * Z),
                      (240, 238, 243))
    dr = ImageDraw.Draw(sheet)
    dr.text((8, 5), "待机底图整帧化：把站立图上的眼睛抹成毛发，骨骼只画 4 层眼"
                    "  —— 上排 180 实际尺寸，下排脸部 %d 倍" % Z,
            font=f, fill=(40, 36, 50))
    for i, (t, arr) in enumerate(row):
        im = shot(arr)
        x = pad + i * (W + pad)
        sheet.paste(im, (x, 30))
        dr.text((x + 2, 30 + Hh + 2), t, font=fs, fill=(70, 60, 90))
        sheet.paste(im.crop(face).resize((face_w * Z, face_h * Z), Image.NEAREST),
                    (x, 30 + Hh + 22))
    p = os.path.join(ROOT, "rig", "_check", "_idle_base_inpaint.png")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    sheet.save(p)
    print("->", p, sheet.size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
