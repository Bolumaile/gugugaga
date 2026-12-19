# -*- coding: utf-8 -*-
"""「自己打字」的两条路线并排看：骨骼现搭 vs 一张画好的静图。

左边那条是 auto_typing_self（19 层骨骼，tools/typing_self_solve.py 反解出来的
手位）；右边那条是 typing_still（rig/seq/typing_still，就 assets/ref/typing_sit.png
一张图，AI 一次画完）。同身高、同底色、同一套 IdleDrive 种子，只差在动作本身。

第三行是**叠影**：骨骼轮廓走红、静图轮廓走绿，重合处发暗。用来把"淡入淡出那
一下会不会穿帮"变成可量的东西，而不是靠眼睛猜。右边还印了两条路的实测外框。

  python tools/typing_ab.py
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig                                    # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine            # noqa: E402
from core import actions_skel as A                          # noqa: E402

OUT = os.path.join(ROOT, "rig", "_check")
H = int(os.environ.get("ACT_H", "440"))
DT = 1 / 60.0
ALPHA_ON = 16

# 两条路都是 4.0s（静图靠 FrameSeq 的 hold），所以**同一组时刻**直接对齐，
# 每格都是同一秒的两种做法。
SKELETON_AT = (0.05, 0.60, 2.00, 3.60)
STILL_AT = SKELETON_AT
# hold 写死在这里：A/B 之后 typing_still 的默认时长改成了 6.0s（菜单预览用），
# 不钉住的话下面那组 fade_t 会全部落在中段，淡入淡出行就白画了。
STILL = lambda: A.typing_still(hold=4.0)

BG_A = (244, 242, 247)
BG_B = (216, 214, 224)


def backdrop(w, h):
    top = np.array(BG_A, dtype=np.float32)
    bot = np.array(BG_B, dtype=np.float32)
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    arr = top[None, None, :] * (1 - t) + bot[None, None, :] * t
    return Image.fromarray(np.repeat(arr, w, axis=1).astype(np.uint8), "RGB")


def flatten(im):
    bg = backdrop(*im.size)
    bg.paste(im, (0, 0), im)
    return bg


def font(size):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def shoot(rig, factory, times):
    """按绝对时刻抽帧。返回 [(秒, RGBA 原图, 叠好底色的图, 内容外框)]。

    必须留住 RGBA：flatten 之后 alpha 全是 255，拿它做轮廓差分会得到
    "整幅都是内容" ⇒ 重合率恒等于 100%（第一版就这么把叠影行做废了）。
    """
    eng = SkelEngine(IdleDrive(H=H, seed=3))
    act = factory()
    eng.play(act, force=True)
    want = sorted(set(round(t / DT) for t in times))
    got, out = set(), []
    n = want[-1] + 1
    for i in range(n):
        eng.step(DT)
        if i in want:
            im = rig.render(eng.nested())
            a = np.asarray(im)[:, :, 3]
            ys, xs = np.nonzero(a > ALPHA_ON)
            box = None if not len(xs) else (int(xs.min()), int(ys.min()),
                                            int(xs.max()) + 1, int(ys.max()) + 1)
            out.append((i * DT, im, flatten(im), box))
            got.add(i)
    missing = [round(i * DT, 2) for i in want if i not in got]
    if missing:
        print("!! 取不到这些时刻（超出动作时长？）", missing)
    return out


def mask(im):
    a = np.asarray(im)[:, :, 3]
    return a > ALPHA_ON


def overlay(rig, fa, fb, ta, tb):
    """骨骼走红、静图走绿。两边走**同一套 IdleDrive 种子**，差异只剩动作本身。"""
    a = mask(shoot(rig, fa, [ta])[0][1])
    b = mask(shoot(rig, fb, [tb])[0][1])
    h, w = a.shape
    # 闸门：轮廓要真的是轮廓。哪一边盖住大半画布，说明喂进来的图不对，
    # 这张叠影就没有任何信息量 —— 宁可报错也不要把 100% 当成"完全对齐"。
    for tag, m in (("骨骼", a), ("静图", b)):
        r = float(m.mean())
        if not 0.05 < r < 0.60:
            raise SystemExit("!! %s 轮廓占画布 %.1f%%，叠影无效（图错/全不透明？）"
                             % (tag, 100 * r))
    out = np.zeros((h, w, 3), np.uint8)
    out[..., 0] = np.where(a, 232, 250)
    out[..., 1] = np.where(b, 200, 250)
    out[..., 2] = np.where(a | b, 150, 250)
    inter = int((a & b).sum())
    union = int((a | b).sum())
    print("   轮廓占比 骨骼 %.1f%%  静图 %.1f%%  重合 %.1f%%"
          % (100 * a.mean(), 100 * b.mean(), 100 * inter / max(1, union)))
    return Image.fromarray(out, "RGB"), inter / max(1, union)


def main():
    rig = Rig(os.path.join(ROOT, "rig"), work_h=H)
    CW, CH = rig.canvas_w, rig.canvas_h
    f, fs = font(17), font(13)

    sk = shoot(rig, A.auto_typing_self, SKELETON_AT)
    st = shoot(rig, STILL, STILL_AT)
    n = min(len(sk), len(st))

    ov, iou = overlay(rig, A.auto_typing_self, STILL,
                       SKELETON_AT[2], STILL_AT[2])

    pad, labw = 6, 96
    cell = (CW, CH)
    cols = n + 1                       # +1 给叠影
    W = labw + cols * (cell[0] + pad) + pad
    Hh = 3 * (cell[1] + pad) + 30 + pad
    sheet = Image.new("RGB", (W, Hh), (240, 238, 243))
    d = ImageDraw.Draw(sheet)
    d.text((labw, 4), "骨骼现搭 vs 一张静图   · 红=骨骼轮廓 绿=静图轮廓 重合发暗"
                      "   重合率 %.1f%%" % (100 * iou), font=f, fill=(40, 36, 50))

    rows = [("骨骼", [im for _, _, im, _ in sk]),
            ("静图", [im for _, _, im, _ in st])]
    for ri, (lab, ims) in enumerate(rows):
        y = 30 + pad + ri * (cell[1] + pad)
        d.text((6, y + cell[1] // 2), lab, font=f, fill=(40, 36, 50))
        for ci, im in enumerate(ims):
            sheet.paste(im, (labw + ci * (cell[0] + pad), y))
            t = (SKELETON_AT if ri == 0 else STILL_AT)[ci]
            d.text((labw + ci * (cell[0] + pad) + 6, y + cell[1] - 22),
                   "t=%.2fs" % t, font=fs, fill=(70, 60, 90))
    y = 30 + pad + 2 * (cell[1] + pad)
    d.text((6, y + cell[1] // 2), "叠影", font=f, fill=(40, 36, 50))
    sheet.paste(ov, (labw, y))

    for tag, box in (("骨骼", sk[2][3]), ("静图", st[2][3])):
        print("%s 内容外框 %s  尺寸 %dx%d  脚底线 y=%d"
              % (tag, box, box[2] - box[0], box[3] - box[1], box[3]))
    p = os.path.join(OUT, "_typing_ab.png")
    sheet.save(p)
    print("->", p, sheet.size)

    # 手部放大：整张 599² 缩进聊天窗就糊了，而"读不读得出打字"全看这一块。
    # 骨骼版这里没有键盘（任务 #26），静图版有 —— 这一格才是两条路的分水岭。
    Z, BOX = 2, (150, 370, 450, 530)
    cells = [("骨骼 %ss" % SKELETON_AT[2], sk[2][1]),
             ("静图 %ss" % STILL_AT[2], st[2][1])]
    zoom = Image.new("RGB", ((BOX[2] - BOX[0]) * Z * 2 + pad * 3,
                             (BOX[3] - BOX[1]) * Z + pad * 2), (240, 238, 243))
    zd = ImageDraw.Draw(zoom)
    for i, (lab, im) in enumerate(cells):
        c = im.convert("RGBA").crop(BOX).resize(((BOX[2] - BOX[0]) * Z,
                                                 (BOX[3] - BOX[1]) * Z), Image.LANCZOS)
        x = pad + i * ((BOX[2] - BOX[0]) * Z + pad)
        bg = backdrop(*c.size)
        bg.paste(c, (0, 0), c)
        zoom.paste(bg, (x, pad))
        zd.text((x + 4, pad + 2), lab, font=fs, fill=(40, 36, 50))
    zoom.save(os.path.join(OUT, "_typing_ab_zoom.png"))
    print("->", os.path.join(OUT, "_typing_ab_zoom.png"), zoom.size)

    # 交叉淡化带：静图版"进场/退场"各约 0.15s，这期间帧和骨骼是**叠在一起**的，
    # 两套几何不一致就在这里穿帮。单独排一条，别混在主行里看不出来。
    # hold=4.0 ⇒ duration=4.3：淡入 0..0.15s，淡出 3.84..4.0s，4.0s 之后已经退回骨骼。
    fade_t = [0.02, 0.06, 0.10, 0.16, 3.86, 3.92, 3.98, 4.04]
    s = STILL()
    for t in fade_t:
        s.reset()
        s.advance(t)
        print("  t=%.2fs  alpha=%.2f" % (t, s.sample().get("__frame.alpha", 1.0)))
    s.reset()
    fade = shoot(rig, STILL, fade_t)
    fw, fh = CW // 3, CH // 3
    fstrip = Image.new("RGB", (fw * len(fade) + pad, fh + 40), (240, 238, 243))
    fd = ImageDraw.Draw(fstrip)
    fd.text((4, 2), "静图版进场/退场（各约 0.15s，与骨骼叠合）", font=fs, fill=(40, 36, 50))
    for i, (t, _, im, _) in enumerate(fade):
        x = pad + i * (fw + pad)
        fstrip.paste(im.resize((fw, fh), Image.LANCZOS), (x, 20))
        s.reset()
        s.advance(t)
        fd.text((x + 2, fh + 18), "%.2fs α=%.2f" % (t, s.sample().get("__frame.alpha", 1.0)),
                font=fs, fill=(70, 60, 90))
    fstrip.save(os.path.join(OUT, "_typing_ab_fade.png"))
    print("->", os.path.join(OUT, "_typing_ab_fade.png"), fstrip.size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
