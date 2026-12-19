# -*- coding: utf-8 -*-
"""
帧动画生成器 v1 —— 基于原图的"网格变形"(mesh warp)
比简单平移/旋转自然得多: 把角色切成网格, 每个顶点独立位移,
做出呼吸起伏、身体倾斜、四肢摆动等真正的形变效果。

核心思路: 用控制点描述每个关键姿势的形变场, 插值出中间帧。
"""
import math
import os

import numpy as np
from PIL import Image, ImageFilter

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(BASE, "assets")
OUT = os.path.join(BASE, "frames")


# ---------------------------------------------------------------- 网格变形
def mesh_warp(img, ctrl_points, grid=(8, 14), strength=1.0):
    """
    控制点驱动的网格变形。

    ctrl_points: [(x_norm, y_norm, dx_norm, dy_norm), ...]
                 在归一化坐标(0~1, 左下为原点同 PIL)上的位移控制点
    grid: (cols, rows) 网格密度, 越密越平滑但越慢

    用反距离加权(IDW)把控制点的位移扩散到整个网格。
    """
    W, H = img.size
    cols, rows = grid

    # 网格顶点坐标
    xs = np.linspace(0, W, cols + 1)
    ys = np.linspace(0, H, rows + 1)

    # 计算每个顶点的位移
    disp = np.zeros((rows + 1, cols + 1, 2), dtype=np.float64)

    for (px, py, dx, dy) in ctrl_points:
        cx = px * W
        cy = py * H
        # 影响半径: 控制点位移在空间上平滑衰减
        radius = 0.42 * max(W, H)
        for j in range(rows + 1):
            for i in range(cols + 1):
                vx, vy = xs[i], ys[j]
                d = math.hypot(vx - cx, vy - cy)
                if d < 1e-6:
                    w = 1e6
                else:
                    w = 1.0 / (d ** 2.2)
                # 远离控制点的衰减
                falloff = math.exp(-(d / radius) ** 2)
                disp[j, i, 0] += dx * W * w * falloff
                disp[j, i, 1] += dy * H * w * falloff

    # 归一化权重(避免叠加爆炸)
    if ctrl_points:
        norm = np.zeros((rows + 1, cols + 1, 1), dtype=np.float64)
        for (px, py, _, _) in ctrl_points:
            cx, cy = px * W, py * H
            radius = 0.42 * max(W, H)
            for j in range(rows + 1):
                for i in range(cols + 1):
                    d = math.hypot(xs[i] - cx, ys[j] - cy)
                    w = 1e6 if d < 1e-6 else 1.0 / (d ** 2.2)
                    norm[j, i, 0] += w * math.exp(-(d / radius) ** 2)
        disp /= np.maximum(norm, 1e-9)

    disp *= strength

    # 用 PIL 的 QUAD 变换逐格重映射
    src = img.convert("RGBA")
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    px_src = src.load()
    px_out = out.load()

    # 直接做反向映射: 对输出每个像素找源坐标(用双线性插值近似)
    # 为速度考虑, 用网格顶点的正向位移 + 分块仿射
    for j in range(rows):
        for i in range(cols):
            # 该格四角(源)
            x0s, x1s = xs[i], xs[i + 1]
            y0s, y1s = ys[j], ys[j + 1]
            # 四角位移后的位置(目标)
            dx00, dy00 = disp[j, i]
            dx10, dy10 = disp[j, i + 1]
            dx01, dy01 = disp[j + 1, i]
            dx11, dy11 = disp[j + 1, i + 1]

            quad = (x0s + dx00, y0s + dy00,
                    x1s + dx10, y0s + dy10,
                    x1s + dx11, y1s + dy11,
                    x0s + dx01, y1s + dy01)

            # 源子图
            box = (int(x0s), int(y0s),
                   min(W, int(x1s) + 1), min(H, int(y1s) + 1))
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            patch = src.crop(box)
            tw = max(1, int(max(
                math.dist((quad[0], quad[1]), (quad[2], quad[3])),
                math.dist((quad[6], quad[7]), (quad[4], quad[5])))))
            th = max(1, int(max(
                math.dist((quad[0], quad[1]), (quad[6], quad[7])),
                math.dist((quad[2], quad[3]), (quad[4], quad[5])))))

            # PIL QUAD 需要目标四角 -> 源图, 且给的是"放大后"的矩形
            dt = patch.transform(
                (tw, th), Image.QUAD,
                (0, 0, patch.width, 0, patch.width, patch.height, 0, patch.height),
                Image.BILINEAR)
            # 贴到目标位置
            tx = int(quad[0] + disp[j, i, 0] * 0)
            # 简化: 直接把变换后的块贴到该格的目标包围盒
            minx = int(min(quad[0], quad[2], quad[4], quad[6]))
            miny = int(min(quad[1], quad[3], quad[5], quad[7]))
            out.alpha_composite(dt, (max(0, minx), max(0, miny)))

    return out


# ---------------------------------------------------------------- 呼吸帧
def breathe_curve(t):
    """呼吸: 胸腔扩张 -> 收缩的正弦 + 轻微上下"""
    s = math.sin(t * 2 * math.pi)
    return {
        "chest": s * 0.030,          # 胸口横向扩张
        "body": s * 0.022,           # 身体起伏
        "head": s * 0.012,           # 头部微动
    }


def make_breathe_frames(n=8):
    """生成待机呼吸的 n 帧"""
    im = Image.open(os.path.join(ASSETS, "front.png")).convert("RGBA")
    W, H = im.size
    frames = []
    for k in range(n):
        t = k / n
        c = breathe_curve(t)
        # 控制点(归一化坐标, y 向下)
        ctrl = [
            # 胸口(在图像下半部): 横向扩张
            (0.50, 0.72, c["chest"] * 0.5, 0.0),
            (0.32, 0.70, -c["chest"] * 0.35, 0.0),
            (0.68, 0.70, c["chest"] * 0.35, 0.0),
            # 身体整体轻微上抬
            (0.50, 0.85, 0.0, -c["body"] * 0.6),
            # 头部微动
            (0.50, 0.30, 0.0, c["head"]),
        ]
        f = mesh_warp(im, ctrl, grid=(10, 18), strength=1.0)
        frames.append(f)
    return frames


def main():
    os.makedirs(OUT, exist_ok=True)
    print("生成待机呼吸帧...")
    frames = make_breathe_frames(8)
    for i, f in enumerate(frames):
        f.save(os.path.join(OUT, "breathe_%02d.png" % i))
    # 拼成一张对比图
    sheet = Image.new("RGBA", (frames[0].width * len(frames), frames[0].height),
                      (240, 238, 244, 255))
    for i, f in enumerate(frames):
        sheet.alpha_composite(f, (i * f.width, 0))
    sheet = sheet.resize((sheet.width // 3, sheet.height // 3), Image.LANCZOS)
    sheet.save(os.path.join(OUT, "_sheet_breathe.png"))
    print("完成 ->", OUT)


if __name__ == "__main__":
    main()
