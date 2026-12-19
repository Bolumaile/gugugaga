# -*- coding: utf-8 -*-
"""
图层自检：
  1) 接触表 —— 每个图层按自身内容框裁切后展示（缩略图里图层会显得很小，看不出问题）
  2) 动作测试 —— 真的把图层转/移起来再合成，专门看接缝与补绘区会不会露馅

用法: python tools/layer_check.py
"""
import json
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "rig")
OUT = os.path.join(ROOT, "rig", "_check")

with open(os.path.join(RIG, "_stack.json"), encoding="utf-8") as f:
    META = json.load(f)
ORDER = META["order_back_to_front"]
W, H = META["canvas"]

L = {k: Image.open(os.path.join(RIG, k + ".png")).convert("RGBA") for k in ORDER}

# 关节点（归一化 -> 像素）
# ★ 这些是**内容框归一化**坐标，2026-09-24 内容框 588x1102 -> 622x1108 后已按
#   x' = 0.069132+0.945338x , y' = 0.002587+0.996022y 折算（真源是 core/rig.py 的 BONES）。
PIVOT = {
    "neck":  (0.5134 * W, 0.5006 * H),
    "sh_l":  (0.2109 * W, 0.5056 * H),
    "sh_r":  (0.8774 * W, 0.5056 * H),
    "base":  (0.5134 * W, 0.9588 * H),
    "face":  (0.5134 * W, 0.3707 * H),
    "eye_l": (0.3556 * W, 0.3651 * H),
    "eye_r": (0.6590 * W, 0.3661 * H),
    # 上睫毛的位置（眼睛椭圆的顶），眨眼绕它压扁
    "eye_top_l": (0.3556 * W, 0.3293 * H),
    "eye_top_r": (0.6590 * W, 0.3293 * H),
}
# 头带动的东西：眼睛、虹膜、嘴都挂头上
HEAD_GROUP = ["head", "eye_l", "eye_r", "iris_l", "iris_r", "mouth"]


def T(im, deg=0.0, dx=0, dy=0, pivot=None, squash=1.0, spivot=None):
    if squash != 1.0:
        w, h = im.size
        px, py = spivot if spivot else (w / 2, h / 2)
        im = im.resize((w, max(1, int(round(h * squash)))), Image.LANCZOS)
        # 让 (px,py) 这个点在压扁前后**留在原地**：把它映射回 py 即可。
        # （早先写成 (h-newh)*(1-py/h) 是错的——那个式子恒等于"固定画布正中"，
        #   传入的 py 完全不起作用。绕上睫毛压扁时会整体飘走。）
        shift = int(round(py * (1 - squash)))
        out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        out.paste(im, (0, shift))
        im = out
    if deg == 0 and dx == 0 and dy == 0:
        return im
    return im.rotate(deg, resample=Image.BICUBIC, center=pivot, translate=(dx, dy))


def compose(moves, bg=(38, 160, 130)):
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for k in ORDER:
        mv = moves.get(k)
        kw = {}
        if mv:
            kw = {"deg": mv[0], "dx": mv[1], "dy": mv[2]}
            if len(mv) > 3:
                kw["pivot"] = PIVOT.get(mv[3])
            if len(mv) > 4:
                kw["squash"] = mv[4]
                kw["spivot"] = PIVOT.get(mv[5]) if len(mv) > 5 else None
        canvas.alpha_composite(T(L[k], **kw))
    back = Image.new("RGB", (W, H), bg)
    back.paste(canvas, (0, 0), canvas)
    return back


def grp(moves, keys, deg, dx, dy, pivot):
    for k in keys:
        moves[k] = (deg, dx, dy, pivot)
    return moves


def blink(moves, sq=0.16):
    """眨眼：眼 + 虹膜一起绕**上睫毛**纵向压扁（绕眼睛中心压会留下一大块浅色鼓包）"""
    for k, p in (("eye_l", "eye_top_l"), ("eye_r", "eye_top_r"),
                 ("iris_l", "eye_top_l"), ("iris_r", "eye_top_r")):
        moves[k] = (0, 0, 0, None, sq, p)
    return moves


POSES = [
    ("原样", {}),
    ("转头 + 帽子抬起", grp(grp({}, HEAD_GROUP, -4.0, 0, -10, "neck"),
                        ["hat"], -4.0, 0, -34, "neck")),
    ("低头", grp({}, HEAD_GROUP + ["hat"], 5.0, 0, 8, "neck")),
    ("睁眼 / 眨眼", blink({}, 0.16)),
    ("双臂外摆", {**{k: (-26, 0, 0, "sh_l") for k in ["arm_l"]},
                **{k: (26, 0, 0, "sh_r") for k in ["arm_r"]}}),
    ("视线左移", {**{k: (-10, 4, 0, "neck") for k in ["iris_l", "iris_r"]}}),
    ("拖拽倾斜", {k: (7.0, 0, 0, "base") for k in ORDER}),
    ("帽抬 + 头顶露空", {**{"hat": (0, 0, -60, "neck")}}),
]


def main():
    os.makedirs(OUT, exist_ok=True)

    # ---------- 1) 接触表：按内容框裁切 ----------
    keys = [k for k in ORDER if k != "body"] + ["body"]
    cell = 260
    cols = 4
    rows = (len(keys) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows * cell), (250, 249, 252))
    d = ImageDraw.Draw(sheet)
    for i, k in enumerate(keys):
        im = L[k]
        bb = im.getbbox()
        if bb is None:
            continue
        t = im.crop(bb)
        t.thumbnail((cell - 26, cell - 26), Image.LANCZOS)
        r_, c_ = divmod(i, cols)
        px = c_ * cell + (cell - t.width) // 2
        py = r_ * cell + (cell - t.height) // 2 + 6
        chk = Image.new("RGB", t.size, (228, 232, 238))
        for yy in range(0, t.height, 12):
            for xx in range(0, t.width, 12):
                if (xx // 12 + yy // 12) % 2:
                    chk.paste((203, 210, 220), (xx, yy, min(xx + 12, t.width),
                                                min(yy + 12, t.height)))
        chk.paste(t, (0, 0), t)
        sheet.paste(chk, (px, py))
        d.text((c_ * cell + 8, r_ * cell + 6), "%s  %dx%d" % (k, t.width, t.height),
               fill=(30, 30, 30))
    sheet.save(os.path.join(OUT, "_sheet.png"))
    print("接触表 -> rig/_check/_sheet.png", sheet.size)

    # ---------- 2) 动作测试 ----------
    cellw, cellh = 330, 620
    cols = 4
    rows = (len(POSES) + cols - 1) // cols
    ms = Image.new("RGB", (cols * cellw, rows * (cellh + 26)), (250, 249, 252))
    dm = ImageDraw.Draw(ms)
    for i, (name, mv) in enumerate(POSES):
        im = compose(mv)
        im.thumbnail((cellw - 16, cellh - 6), Image.LANCZOS)
        r_, c_ = divmod(i, cols)
        x = c_ * cellw + (cellw - im.width) // 2
        y = r_ * (cellh + 26) + 24
        ms.paste(im, (x, y))
        dm.text((c_ * cellw + 8, r_ * (cellh + 26) + 6), name, fill=(20, 20, 20))
    ms.save(os.path.join(OUT, "_motion.png"))
    print("动作测试 -> rig/_check/_motion.png", ms.size)


if __name__ == "__main__":
    main()
