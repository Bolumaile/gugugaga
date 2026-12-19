# -*- coding: utf-8 -*-
"""眼睛/虹膜掩码调参台。

不看颜色分类（这个角色的刘海阴影和睫毛颜色太接近，分类法会连带把刘海阴影抓走），
改成**看抠出来的结果**：把掩码作用后的图层贴到品红底上，吃没吃进刘海一眼可见。

用法:
    python tools/eye_fit.py                     # 用 rig_params.py 当前参数
    python tools/eye_fit.py l 0.328 0.372 0.078 0.037    # 临时试左眼椭圆
    python tools/eye_fit.py r 0.630 0.374 0.078 0.037

输出: rig/_check/_eye_fit.png
  上排 = 左眼（原图虚线椭圆 | 品红底上的抠图结果）
  下排 = 右眼（同）
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rig_params import EYE_ELL, IRIS_ELL  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "assets", "front.png")
OUT = os.path.join(ROOT, "rig", "_check")
Z = 5


def load():
    sub = Image.open(SRC).convert("RGBA")
    a = np.asarray(sub)
    ys, xs = np.where(a[:, :, 3] > 60)
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    return sub, box, box[2] - box[0], box[3] - box[1]


def ellipse_mask(W, H, cx, cy, rx, ry):
    xx = (np.arange(W, dtype=np.float32) + 0.5) / W
    yy = (np.arange(H, dtype=np.float32) + 0.5) / H
    X, Y = np.meshgrid(xx, yy)
    return ((X - cx) / rx) ** 2 + ((Y - cy) / ry) ** 2 <= 1.0


def disc_mask(W, H, cx, cy, r):
    """r 按宽度占比；归一化 y 半径 = r*W/H，才是真正圆。"""
    return ellipse_mask(W, H, cx, cy, r, r * W / H)


def main():
    sub, box, W, H = load()
    img = np.asarray(sub.crop(box)).astype(np.float32)
    op = img[..., 3] > 128

    ell = {k: list(v) for k, v in EYE_ELL.items()}
    dis = {k: list(v) for k, v in IRIS_ELL.items()}
    if len(sys.argv) == 6:
        side = sys.argv[1].lower()
        key = "eye_l" if side == "l" else "eye_r"
        ell[key] = [float(v) for v in sys.argv[2:]]

    # 每只眼睛的取景框
    VIEW = {"eye_l": (0.17, 0.48, 0.29, 0.45), "eye_r": (0.50, 0.79, 0.29, 0.45)}
    panels = []
    for key, iris in (("eye_l", "iris_l"), ("eye_r", "iris_r")):
        cx, cy, rx, ry = ell[key]
        me = ellipse_mask(W, H, cx, cy, rx, ry) & op
        icx, icy, irx, iry = dis[iris]
        mi = ellipse_mask(W, H, icx, icy, irx, iry) & op
        # 抠出的"眼睛层"= 全部眼睛；虹膜单独看
        print("%s 椭圆面积%.2f%%  (cx=%.3f cy=%.3f rx=%.3f ry=%.3f)" % (key, 100 * me.mean(), cx, cy, rx, ry))
        print("    %s 盘面%.2f%% (cx=%.3f cy=%.3f rx=%.3f ry=%.3f)" % (iris, 100 * mi.mean(), icx, icy, irx, iry))

        fx0, fx1, fy0, fy1 = VIEW[key]
        c = (int(fx0 * W), int(fy0 * H), int(fx1 * W), int(fy1 * H))
        cw, ch = c[2] - c[0], c[3] - c[1]

        # 面板1：原图 + 椭圆/盘面轮廓
        p1 = Image.fromarray(img[c[1]:c[3], c[0]:c[2]].astype(np.uint8), "RGBA")
        p1 = p1.resize((cw * Z, ch * Z), Image.LANCZOS).convert("RGB")
        d = ImageDraw.Draw(p1)
        d.ellipse([((cx - rx) * W - c[0]) * Z, ((cy - ry) * H - c[1]) * Z,
                   ((cx + rx) * W - c[0]) * Z, ((cy + ry) * H - c[1]) * Z],
                  outline=(255, 255, 0), width=3)
        d.ellipse([((icx - irx) * W - c[0]) * Z, ((icy - iry) * H - c[1]) * Z,
                   ((icx + irx) * W - c[0]) * Z, ((icy + iry) * H - c[1]) * Z],
                  outline=(0, 220, 255), width=3)
        d.text((6, 4), "%s  cx%.3f cy%.3f rx%.3f ry%.3f" % (key, cx, cy, rx, ry), fill=(255, 255, 0))

        # 面板2：品红底上的抠图结果（吃进刘海就会看见头发）
        lay = img[c[1]:c[3], c[0]:c[2]].copy()
        lay[..., 3] = lay[..., 3] * me[c[1]:c[3], c[0]:c[2]]
        mg = Image.new("RGB", (cw, ch), (255, 0, 255))
        mg.paste(Image.fromarray(lay.astype(np.uint8), "RGBA"), (0, 0),
                 Image.fromarray(lay.astype(np.uint8), "RGBA"))
        p2 = mg.resize((cw * Z, ch * Z), Image.NEAREST)
        ImageDraw.Draw(p2).text((6, 4), "抠出结果(品红=空)", fill=(255, 255, 255))
        panels.append((p1, p2))

    w = max(p[0].width + p[1].width + 12 for p in panels)
    h = sum(p[0].height for p in panels) + 12
    sheet = Image.new("RGB", (w, h), (245, 244, 248))
    y = 0
    for p1, p2 in panels:
        sheet.paste(p1, (0, y))
        sheet.paste(p2, (p1.width + 12, y))
        y += p1.height + 0
    os.makedirs(OUT, exist_ok=True)
    sheet.save(os.path.join(OUT, "_eye_fit.png"))
    print("-> rig/_check/_eye_fit.png", sheet.size)


if __name__ == "__main__":
    main()
