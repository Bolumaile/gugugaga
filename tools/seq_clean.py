# -*- coding: utf-8 -*-
"""清理整帧序列素材（rig/seq/*）的三个抠图后遗症。

## 1. 绿边（disp）

视频是在**纯绿幕**上生成的，抠图只把 alpha 置 0，**没动 RGB**：
    rig/seq/wave/f_00.png 的角落像素 = RGBA(0, 252, 3, 0)
于是两处出问题：
  · 角色轮廓上留了一圈**不透明的浅绿边**（实测每帧 ~8600 px，
    greenness>18、中位 alpha 255、RGB 均值 (148,209,144)，89% 贴在剪影外缘）；
  · `Rig.__init__` 装载序列帧时用 LANCZOS 缩放 RGBA，**插值会把透明区的
    绿色 RGB 混进可见边缘** —— 就算轮廓本来是干净的，缩放后又长出一圈绿。

## 2. 残留碎块

帧里还留着抠图没去掉的浅灰小块（地面/阴影残渣），渲染出来是浮在脚边的
小灰斑，`seam_probe` 会把它算成"脱离了身体的第 2 块"。

## 3. 脚下的"地面反光垫"

AI 在绿幕前会在脚下画一圈柔和的浅色反光（实测 RGB≈(191,208,60)，greenness≈-1
⇒ chroma 判成前景）。它**和脚相连**，所以第 2 条的 `keep_largest` 治不了它，
实测每帧留 2~3 万 px 顶在脚底，渲染出来就是角色踩着一块白斑。
判据在 `vid_to_seq.kill_floor`（脚是琥珀色、垫子是高 min 通道），这里复用同一份，
不另抄一遍。★ 必须排在 despill/bleed **前面**。

## 做法

  a. **去地垫**：见第 3 条，按颜色删（在去绿/外渗之前）。
  b. **去绿**：对 greenness = G − max(R,B) > TH 的像素，把绿压回
     G = min(G, (R+B)/2 + 6)；只改 G，不动亮度关系，黑毛绒/白肚子都不受影响。
  c. **外渗**：把不透明像素的 RGB 往透明区渗 BLEED 像素（只改 RGB 不改 alpha），
     之后无论怎么缩放都不会再拖出绿边。
  d. **去碎块**：按 alpha 做连通域，只保留面积最大的那一块
     （在 1/4 分辨率上做，Pillow 的 floodfill 是 Python 实现，全分辨率太慢）。

用法：
  python tools/seq_clean.py --dry wave     # 只处理第一帧出对照图
  python tools/seq_clean.py wave           # 全部帧（原帧备份到 _orig/）
  python tools/seq_clean.py                # 所有序列
"""
import json
import os
import shutil
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
from core.rig import frame_key                        # noqa: E402
from vid_to_seq import kill_floor                     # noqa: E402
SEQ = os.path.join(ROOT, "rig", "seq")
CHECK = os.path.join(ROOT, "rig", "_check")

GREEN_TH = 12        # greenness 超过它就算绿污染
BLEED = 4            # RGB 外渗像素数
MIN_KEEP = 0.002     # 连通块小于总面积 0.2% 的丢掉


def _font(size=16):
    for p in (os.path.join(os.environ["SystemRoot"], "Fonts", 'msyh.ttc'), os.path.join(os.environ["SystemRoot"], "Fonts", 'simhei.ttf')):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def despill(rgb, alpha):
    """把绿色压回去，只改 G 通道。"""
    r = rgb[..., 0].astype(np.float32)
    g = rgb[..., 1].astype(np.float32)
    b = rgb[..., 2].astype(np.float32)
    green = g - np.maximum(r, b)
    hit = (green > GREEN_TH) & (alpha > 8)
    if hit.any():
        cap = (r + b) * 0.5 + 6.0
        g = np.where(hit, np.minimum(g, cap), g)
    out = rgb.copy()
    out[..., 1] = np.clip(g, 0, 255).astype(np.uint8)
    return out, int(hit.sum())


def _shift(a, dy, dx):
    """带零填充的平移（不用 np.roll，避免从对边卷回脏色）。"""
    out = np.zeros_like(a)
    h, w = a.shape[:2]
    yd0, yd1 = max(0, dy), min(h, h + dy)
    xd0, xd1 = max(0, dx), min(w, w + dx)
    ys0, ys1 = max(0, -dy), min(h, h - dy)
    xs0, xs1 = max(0, -dx), min(w, w - dx)
    if yd1 > yd0 and xd1 > xd0:
        out[yd0:yd1, xd0:xd1] = a[ys0:ys1, xs0:xs1]
    return out


def bleed_rgb(rgb, alpha, iters=BLEED):
    """把不透明处的 RGB 向外渗进透明区（只改 RGB）。"""
    rgb = rgb.astype(np.float32).copy()
    valid = alpha > 8
    for _ in range(iters):
        acc = np.zeros_like(rgb)
        cnt = np.zeros(alpha.shape, np.float32)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                acc += _shift(rgb * valid[..., None], dy, dx)
                cnt += _shift(valid.astype(np.float32), dy, dx)
        new = (~valid) & (cnt > 0)
        rgb[new] = acc[new] / cnt[new][:, None]
        valid = valid | new
    return np.clip(rgb, 0, 255).astype(np.uint8)


def keep_largest(alpha, stride=4):
    """只保留面积最大的连通域（在降采样上做，再放大回来）。"""
    h, w = alpha.shape
    sm = alpha[::stride, ::stride] > 40
    img = Image.fromarray(np.where(sm, 0, 255).astype(np.uint8), "L")
    # ★ Pillow 12 的 fromarray 是只读图，floodfill 会静默失效；
    #   建一个 ImageDraw 触发内部 _copy() 变成可写。
    ImageDraw.Draw(img)
    sh, sw = sm.shape
    best = None
    nid = 0
    arr = np.asarray(img)
    while True:
        rem = np.argwhere(arr == 0)
        if len(rem) == 0:
            break
        nid += 1
        before = (arr == 0)
        ImageDraw.floodfill(img, (int(rem[0][1]), int(rem[0][0])), 250)
        arr = np.asarray(img)
        sel = before & (arr == 250)
        if not sel.any():
            break
        n = int(sel.sum())
        if best is None or n > best[0]:
            best = (n, sel)
    if best is None:
        return alpha
    keep = Image.fromarray((best[1] * 255).astype(np.uint8), "L").resize(
        (w, h), Image.NEAREST)
    m = np.asarray(keep) > 0
    return np.where(m, alpha, 0).astype(np.uint8)


def clean_frame(path, floor=True):
    im = Image.open(path).convert("RGBA")
    a = np.asarray(im)
    alpha = a[..., 3].copy()
    # ★ 脚下那摊"地面反光垫"和脚是**连着的**，下面的 keep_largest（只删孤立碎块）
    #   拿它没办法，实测每帧留 2~3 万 px 的白斑顶在脚底。必须按颜色删，而且要
    #   赶在 despill / bleed_rgb **之前** —— 否则垫子的浅色 RGB 会渗进脚的边缘，
    #   事后再分就分不开"脚的高光"和"垫子"了。判据复用 vid_to_seq.kill_floor。
    #
    # ⚠ 这条判据会把**奶白肚皮**一起删掉（对浅色肚皮的毛绒角色必然踩中，
    #   详见 `vid_to_seq.kill_floor` 的 docstring），所以素材本身没有那摊反光时
    #   要传 `--no-floor`。而且**这里删的比 vid_to_seq 那步更狠**：帧已经裁紧、
    #   脚贴着底边，`foot_band=0.25` 覆盖到的相对面积大得多，实测 wave 一次
    #   删掉 1107277 px（97 帧、平均 1.1 万/帧）。上游 `--no-floor` 挡不住这里，
    #   两边都要关。
    kill = kill_floor(alpha > 40, a[..., :3].astype(np.float32))[1] if floor else None
    n_floor = 0
    if kill is not None:
        alpha = np.where(kill, 0, alpha)
        n_floor = int(kill.sum())
    rgb, n_green = despill(a[..., :3], alpha)
    alpha2 = keep_largest(alpha)
    n_kill = int(((alpha > 40) & (alpha2 == 0)).sum())
    rgb = bleed_rgb(rgb, alpha2)
    out = np.dstack([rgb, alpha2])
    return Image.fromarray(out, "RGBA"), n_green, n_kill, n_floor


def show(im, bgc):
    b = Image.new("RGB", im.size, bgc)
    b.paste(im, (0, 0), im)
    return b


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry" in sys.argv
    floor = "--no-floor" not in sys.argv
    names = args or sorted(os.listdir(SEQ))
    for name in names:
        d = os.path.join(SEQ, name)
        if not os.path.isdir(d):
            continue
        pngs = sorted((f for f in os.listdir(d) if f.endswith(".png")),
                      key=frame_key)
        if not pngs:
            continue
        if dry:
            src = os.path.join(d, pngs[0])
            old = Image.open(src).convert("RGBA")
            new, ng, nk, nf = clean_frame(src, floor)
            tiles = [("旧 · 浅底", show(old, (245, 243, 248))),
                     ("新 · 浅底", show(new, (245, 243, 248))),
                     ("旧 · 深底", show(old, (18, 18, 22))),
                     ("新 · 深底", show(new, (18, 18, 22)))]
            H = 620
            tiles = [(l, t.resize((int(t.width * H / t.height), H),
                                  Image.LANCZOS)) for l, t in tiles]
            # 只截上半身看得清
            cw = tiles[0][1].width
            sy = int(H * 0.05)
            sh = Image.new("RGB", ((cw + 8) * len(tiles) + 8, 560 + 34),
                           (250, 250, 250))
            dr = ImageDraw.Draw(sh)
            f = _font(16)
            for i, (l, t) in enumerate(tiles):
                x = 8 + i * (cw + 8)
                sh.paste(t.crop((0, sy, cw, sy + 560)), (x, 30))
                dr.text((x + 2, 8), l, font=f, fill=(20, 20, 20))
            p = os.path.join(CHECK, "_seq_clean_%s.png" % name)
            sh.save(p)
            print("%s: 去绿 %d px  去碎块 %d px  去地垫 %d px -> %s  %s"
                  % (name, ng, nk, nf, p, sh.size))
            continue
        orig = os.path.join(d, "_orig")
        os.makedirs(orig, exist_ok=True)
        tot_g = tot_k = tot_f = 0
        ux0, uy0, ux1, uy1 = 10 ** 9, 10 ** 9, -1, -1
        for fn in pngs:
            p = os.path.join(d, fn)
            bp = os.path.join(orig, fn)
            if not os.path.exists(bp):
                shutil.copy2(p, bp)          # 首次运行时才备份原始帧
            # ★★ 必须清洗**当前帧**（p），不能清洗备份（bp）。
            #    写成 clean_frame(bp) 会导致这个工具**不幂等**：对已经清洗过的
            #    序列再跑一次，会把 `_orig` 里的旧帧重新清洗一遍再写回去 ——
            #    等于"悄悄回退到上一次的上游版本"。实测踩过：重新扣图（新尺寸
            #    + fit_box）后跑 seq_clean，帧被换回了旧尺寸的旧版本，查了半天
            #    才发现是这里读错了源。
            new, ng, nk, nf = clean_frame(p, floor)
            new.save(p)
            tot_g += ng
            tot_k += nk
            tot_f += nf
            # 顺带量"净化后"的真实内容并集（用的是刚清洗完的图，不额外读盘）
            ys, xs = np.nonzero(np.asarray(new)[..., 3] > 16)
            if len(ys):
                ux0, uy0 = min(ux0, int(xs.min())), min(uy0, int(ys.min()))
                ux1, uy1 = max(ux1, int(xs.max()) + 1), max(uy1, int(ys.max()) + 1)
        print("%s: %d 帧  去绿 %d px  去碎块 %d px  去地垫 %d px（原帧在 _orig/）"
              % (name, len(pngs), tot_g, tot_k, tot_f))
        if ux1 > ux0:
            fb = refresh_fitbox(d, pngs, (ux0, uy0, ux1, uy1))
            if fb:
                print("      box 收紧到真实内容 %dx%d，fit_box 重算 -> x[%d,%d] y[%d,%d]"
                      "  静息高 %d"
                      % (ux1 - ux0, uy1 - uy0, fb[0], fb[2], fb[1], fb[3],
                         fb[3] - fb[1]))


def refresh_fitbox(d, pngs, tight=None):
    """净化后重算 meta 的 fit_box；给了 tight 就顺带把 box 收紧到真实内容并集。

    ★ 为什么要重算 fit_box：`vid_to_seq.py` 是在**净化前**算 fit_box 的（那时帧上
      还带着脚下的投影/碎块）。`keep_largest` 会把投影整块删掉 —— 挥手实测脚底从
      源帧的 y=1319 变成 1251，差 69px。若沿用旧 fit_box，脚底锚点会偏低 69 源像素，
      角色会**悬空 ~17px（H=300）**，而且缩放比也偏（角色只有静息的 95%）。
    ★ 为什么要收紧 box：`box` 是 Rig 的**裁剪框**，也是"内容不得越出画布"这条
      自动缩放规则的依据。扣图时的 box 含被净化掉的边缘杂点/投影 ⇒ 偏松 ⇒
      规则会误判"内容伸到很下面"而把整段序列缩得极小。收紧后 box = 真实并集。
    """
    mp = os.path.join(d, "meta.json")
    if not os.path.exists(mp):
        return None
    with open(mp, encoding="utf-8") as f:
        m = json.load(f)
    if tight:
        ox, oy = int(tight[0]), int(tight[1])
        if "fit_box" in m:      # fit_box 与 box 同坐标系，收紧后要一起平移
            m["fit_box"] = [m["fit_box"][0] - ox, m["fit_box"][1] - oy,
                            m["fit_box"][2] - ox, m["fit_box"][3] - oy]
        m["box"] = [ox, oy, int(tight[2]) - ox, int(tight[3]) - oy]
    k = m.get("fit_frame")
    if not k:
        if tight:
            with open(mp, "w", encoding="utf-8") as f:
                json.dump(m, f, ensure_ascii=False, indent=1)
        return m.get("fit_box")
    k = int(k) - 1
    if not (0 <= k < len(pngs)):
        return m.get("fit_box")
    bx, by = m["box"][0], m["box"][1]
    a = np.asarray(Image.open(os.path.join(d, pngs[k])).convert("RGBA"))
    ys, xs = np.nonzero(a[..., 3] > 16)
    if not len(ys):
        return m.get("fit_box")
    m["fit_box"] = [int(xs.min()) - bx, int(ys.min()) - by,
                    int(xs.max()) + 1 - bx, int(ys.max()) + 1 - by]
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    return m["fit_box"]


if __name__ == "__main__":
    main()
