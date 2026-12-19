# -*- coding: utf-8 -*-
"""把 front.png 的眼/嘴几何按"帧->源"相似变换画回 AI 表情帧，目视校核对齐。

变换怎么来的：
  帧与 front.png **不是同一套全身比例**（内容宽高比差 11~12%，体格更圆、脚更大），
  所以不能整身对齐。但**脸部**很接近：帧的眼距 0.335 vs 源 0.3205，只宽 4.5%。
  于是只用双眼中心解相似变换（两点定等比缩放 + 平移 + 微旋转），
  再拿**嘴**做独立校核：
      帧嘴 (0.500,0.415) --变换--> (0.461,0.426)
      源嘴实测     (0.466,0.425)      -> 吻合，说明相对几何可信。
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.rig_params import EYE_ELL, IRIS_ELL  # noqa

# ---- 帧内容框归一化坐标下的双眼中心（目视读自 10x10 网格）----
FRAME_EYE = {"eye_l": (0.335, 0.350), "eye_r": (0.670, 0.348)}


def solve():
    """解 p_src_norm = s * p_frame_norm + t（含微旋转 R）"""
    a = np.array([EYE_ELL["eye_l"][:2], EYE_ELL["eye_r"][:2]])
    b = np.array([FRAME_EYE["eye_l"], FRAME_EYE["eye_r"]])
    da = a[1] - a[0]
    db = b[1] - b[0]
    s = float(np.linalg.norm(da) / np.linalg.norm(db))
    ang = float(np.arctan2(da[1], da[0]) - np.arctan2(db[1], db[0]))
    c, sn = np.cos(ang), np.sin(ang)
    R = np.array([[c, -sn], [sn, c]])
    t = a[0] - s * (R @ b[0])
    return s, ang, R, t


def content_box(im):
    a = np.array(im.convert("RGBA"))[..., 3]
    ys, xs = np.nonzero(a > 128)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def map_to_frame(px_norm, x0, y0, W, H):
    """源归一化 -> 帧像素（用上面变换的逆）"""
    return x0 + px_norm[0] * W, y0 + px_norm[1] * H


def main():
    S, ANG, R, T = solve()
    print("帧->源：尺度 s=%.4f  旋转 %.2f°  平移 t=(%+.4f,%+.4f)"
          % (S, np.degrees(ANG), T[0], T[1]))
    print("源->帧：放大 %.4f 倍\n" % (1 / S))

    # 源归一化 -> 帧归一化的逆变换
    Rinv = R.T
    def src2frame(p):
        return Rinv @ ((np.array(p) - T) / S)

    for p in (EYE_ELL["eye_l"][:2], EYE_ELL["eye_r"][:2],
              IRIS_ELL["iris_l"][:2], IRIS_ELL["iris_r"][:2], (0.466, 0.425)):
            q = src2frame(p)
            print("  源 %s -> 帧 (%.4f,%.4f)" % (tuple(round(v, 4) for v in p), q[0], q[1]))

    frames = [("out_final/f_000", "笑眼"),
              ("out_final/f_001", "睁大"),
              ("out_final/f_003", "半眯抿嘴"),
              ("out_blink2/f_001", "半眯困倦")]
    tiles = []
    for rel, lab in frames:
        p = os.path.join(ROOT, "frames", rel + ".png")
        im = Image.open(p).convert("RGBA")
        x0, y0, x1, y1 = content_box(im)
        W, H = x1 - x0, y1 - y0
        vis = im.copy()
        d = ImageDraw.Draw(vis)
        for name, ell in (("eye_l", EYE_ELL["eye_l"]), ("eye_r", EYE_ELL["eye_r"]),
                          ("iris_l", IRIS_ELL["iris_l"]), ("iris_r", IRIS_ELL["iris_r"])):
            cx, cy = src2frame(ell[:2])
            rx = ell[2] / S
            ry = ell[3] / S
            px, py = x0 + cx * W, y0 + cy * H
            prx, pry = rx * W, ry * H
            d.ellipse([px - prx, py - pry, px + prx, py + pry],
                      outline=(255, 40, 40, 255) if name.startswith("eye") else (60, 220, 60, 255),
                      width=2)
        # 嘴框
        mx, my = src2frame((0.466, 0.425))
        mw, mh = (0.534 - 0.398) / S / 2, (0.454 - 0.396) / S / 2
        px, py = x0 + mx * W, y0 + my * H
        d.rectangle([px - mw * W, py - mh * H, px + mw * W, py + mh * H],
                    outline=(60, 120, 255, 255), width=2)
        # 裁脸区放大
        crop = (int(x0 + 0.12 * W), int(y0 + 0.24 * H), int(x0 + 0.88 * W), int(y0 + 0.50 * H))
        vis = vis.crop(crop)
        vis = vis.resize((vis.width * 2, vis.height * 2), Image.LANCZOS)
        bg = Image.new("RGB", vis.size, (232, 230, 236))
        bg.paste(vis, (0, 0), vis)
        tiles.append((lab, bg))

    pad = 6
    Wt = sum(t[1].width for t in tiles) + pad * (len(tiles) + 1)
    Ht = max(t[1].height for t in tiles) + pad * 2 + 20
    sheet = Image.new("RGB", (Wt, Ht), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    x = pad
    for lab, im in tiles:
        d.text((x + 2, 3), lab, fill=(250, 225, 120))
        sheet.paste(im, (x, pad + 16))
        x += im.width + pad
    out = os.path.join(ROOT, "rig", "_check", "_expr_align.png")
    sheet.save(out)
    print("\n->", out, sheet.size)


if __name__ == "__main__":
    main()
