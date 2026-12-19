# -*- coding: utf-8 -*-
"""
分层部件处理 —— 抠图 + 基准对齐 + 组装预览

核心问题: AI 逐个生成部件时, 每个部件都会"占满画面",
尺寸和位置与参考图不对应, 无法直接叠加。

解法: 每个部件在生成时就声明它对应参考图的哪个区域(锚点规则),
     处理时按该区域的包围盒做缩放定位, 使其回到正确位置。
"""
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from frame_align import cutout, keep_main_blob, content_bbox  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "layers", "src")
PARTS = os.path.join(BASE, "layers", "parts")
REF = os.path.join(BASE, "assets", "front.png")

# 参考图(608x1205)中各部件的归一化区域 (x0, y0, x1, y1)
# 依据: 三视图正面角色的实际布局
REF_ZONES = {
    "head":   (0.13, 0.02, 0.87, 0.46),   # 头部(含帽子区域)
    "hat":    (0.12, 0.01, 0.88, 0.30),   # 帽檐到帽顶
    "body":   (0.10, 0.40, 0.90, 0.98),   # 躯干到脚
    "arm_l":  (0.00, 0.48, 0.22, 0.72),   # 左鳍
    "arm_r":  (0.78, 0.48, 1.00, 0.72),   # 右鳍
    "foot_l": (0.20, 0.86, 0.48, 1.00),   # 左脚
    "foot_r": (0.52, 0.86, 0.80, 1.00),   # 右脚
    "scarf":  (0.08, 0.36, 0.92, 0.72),   # 围巾
    "face":   (0.24, 0.12, 0.76, 0.42),   # 脸部(不含发际外缘)
    "eye_l":  (0.26, 0.20, 0.46, 0.32),
    "eye_r":  (0.54, 0.20, 0.74, 0.32),
    "mouth":  (0.42, 0.33, 0.58, 0.40),
}

CANVAS = (608, 1205)          # 统一画布 = 参考图尺寸


def load_ref():
    return Image.open(REF).convert("RGBA")


def ref_zone_px(name):
    """参考图中某部件的像素包围盒 (x0, y0, x1, y1)"""
    z = REF_ZONES.get(name)
    if z is None:
        return None
    W, H = CANVAS
    return (int(z[0] * W), int(z[1] * H), int(z[2] * W), int(z[3] * H))


def fit_to_zone(part_img, zone_name, anchor="center_bottom",
                allow_upscale=True, margin=1.0):
    """
    把部件图缩放定位到参考图的对应区域。
    anchor: center_bottom / center / center_top
            —— 决定以区域内的哪个位置为对齐基准
    """
    zone = ref_zone_px(zone_name)
    if zone is None:
        return part_img, None

    zx0, zy0, zx1, zy1 = zone
    zw, zh = zx1 - zx0, zy1 - zy0

    bb = content_bbox(part_img)
    if bb is None:
        return part_img, None
    px0, py0, px1, py1 = bb
    pw, ph = px1 - px0, py1 - py0

    # 等比缩放到区域大小(取较小的比例, 保证不超出)
    s = min(zw / max(1, pw), zh / max(1, ph)) * margin
    if not allow_upscale:
        s = min(s, 1.0)

    nw, nh = max(1, int(pw * s)), max(1, int(ph * s))
    crop = part_img.crop(bb).resize((nw, nh), Image.LANCZOS)

    canvas = Image.new("RGBA", CANVAS, (0, 0, 0, 0))

    if anchor == "center_bottom":
        gx = zx0 + (zw - nw) // 2
        gy = zy1 - nh
    elif anchor == "center_top":
        gx = zx0 + (zw - nw) // 2
        gy = zy0
    else:  # center
        gx = zx0 + (zw - nw) // 2
        gy = zy0 + (zh - nh) // 2

    canvas.alpha_composite(crop, (max(0, gx), max(0, gy)))
    info = {"scale": s, "size": (nw, nh), "pos": (gx, gy), "zone": zone}
    return canvas, info


def process_part(filename, zone_name, anchor="center", **kw):
    """处理单个部件: 抠图 -> 对齐到基准画布"""
    p = os.path.join(SRC, filename)
    if not os.path.exists(p):
        print("  缺失:", filename)
        return None, None
    im = Image.open(p).convert("RGB")
    cut = cutout(im)
    cut = keep_main_blob(cut)
    fitted, info = fit_to_zone(cut, zone_name, anchor=anchor, **kw)
    return fitted, info


def composite(parts, path, bg=(246, 244, 248, 255)):
    """按顺序叠加部件, 输出组装预览"""
    canvas = Image.new("RGBA", CANVAS, bg)
    for name, im in parts:
        if im is not None:
            canvas.alpha_composite(im)
    canvas.save(path)
    print("组装预览:", path)
    return canvas


def side_by_side(imgs, path, labels=None):
    """并排对比"""
    if not imgs:
        return
    h = max(i.height for i in imgs)
    total_w = sum(i.width for i in imgs) + 12 * (len(imgs) - 1)
    sheet = Image.new("RGBA", (total_w, h), (240, 238, 244, 255))
    x = 0
    for i, im in enumerate(imgs):
        sheet.alpha_composite(im, (x, (h - im.height) // 2))
        x += im.width + 12
    sheet.save(path)
    print("对比图:", path)


if __name__ == "__main__":
    os.makedirs(PARTS, exist_ok=True)
    ref = load_ref()
    print("参考图:", ref.size)
    print("已定义区域:", len(REF_ZONES))
    for k, z in REF_ZONES.items():
        print("  %-8s %s" % (k, ref_zone_px(k)))
