# -*- coding: utf-8 -*-
"""按权威组件图回补 `rig/hat.png` 的帽球（零积分、纯本地）。

【问题】源立绘把帽球画残了。实测行剖面：
    球宽/帽冠宽   参考 layers/ready/hat.png = 1.078      rig/hat.png ≈ 0.68
    球顶在内容框 y=0 处被平切（x[231,233]），右上还有一块绿底溢色的黄斑
也就是**球只有该有的七成宽，顶还被削平**。设定里写的是"超大白色毛球"。

【为什么必须按帽冠配准，不能按帽檐】两图水平方向确实是同一顶帽子（帽冠宽/帽檐宽
都是 0.361），但**竖直比例不同**：参考帽冠到帽檐最宽行有 916 行，rig 只有 304 行
——rig 的帽冠被压扁了。第一版拿"帽檐最宽行"当竖直锚点，算出来的球心 y=27，比真实
位置高了 57 行，球的下半截悬在帽冠前面，只能靠合成圆盘去补，于是渲染出一截一眼假
的白饼。改成锚在**帽冠顶行**之后：球心 y≈84，球可见部分全部落在参考图的真绒毛里，
一行合成像素都不需要。

【配准链】
    帽冠顶行 yc   ：从上往下第一条 宽度 >= 0.361*帽檐宽 的行（两图同一判据）
    缩比 s        ：rig 帽冠宽 / 参考帽冠宽
    球半径 R      ：参考球半径 * s
    球心          ：参考球心相对"帽冠顶行/帽冠中心"的偏移，按 s 折算到 rig
【贴法】球贴片放在帽子**后面**（先贴片再贴帽子），所以贴片永远盖不住帽冠的明暗；
再把旧残球从帽子层上擦掉（只擦 y<yc 且被贴片完全遮住的地方），保证：
    最终轮廓 = 原轮廓 ∪ 圆盘，且擦掉的每一像素都被不透明贴片接管 → 不会有洞。

【为什么要动引擎】球顶到了内容框上方 ~35 行。`core/rig.py` 支持"单层顶部余量"
（`_lpad`）：图层 PNG 允许比内容框高，多出来的行算长在框上方。**只有 hat 这一张变**，
其余 18 张的尺寸与落点逐字节不变。

跑法：
    python tools/rig_fix_pom.py --dry              # 只出候选对比图
    python tools/rig_fix_pom.py --pick 2           # 写回（原图备份到 rig/_orphan/）
"""
import argparse
import os
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RIG = os.path.join(ROOT, "rig")
sys.path.insert(0, ROOT)

HAT = os.path.join(RIG, "hat.png")
REF = os.path.join(ROOT, "layers", "ready", "hat.png")
MARGIN = 8                    # 球顶离新 canvas 上沿的保底距离（源图行）
CROWN_RATIO = 0.3606          # 帽冠宽 / 帽檐宽，参考图实测，两图一致


def _mask(img):
    return np.asarray(img.convert("RGBA"))[..., 3] > 16


def widths(img):
    """每行的 (最左, 最右, 宽)；空行为 None。"""
    M = _mask(img)
    out = []
    for y in range(M.shape[0]):
        x = np.nonzero(M[y])[0]
        out.append((int(x.min()), int(x.max()), int(x.max() - x.min() + 1))
                   if len(x) > 2 else None)
    return out


def brim(img):
    w = [r[2] for r in widths(img) if r]
    return max(w)


def crown(img, brim_w):
    """帽冠顶行：从上往下第一条宽度达到 0.361*帽檐 的行 → (y, 左, 右, 宽, 中心x)。

    只适用于"球比帽冠窄"的图（rig/hat.png 就是这样，因为球被画残了）。参考图里球
    比帽冠还宽，得用 `ball_circle` 的细腰行当帽冠顶。
    """
    need = CROWN_RATIO * brim_w
    for y, r in enumerate(widths(img)):
        if r and r[2] >= need:
            return y, r[0], r[1], r[2], (r[0] + r[1]) / 2.0
    raise SystemExit("找不到帽冠顶行")


def ball_circle(img):
    """球与帽冠的分界：从顶点往下扫，宽度先增后减，第一个回落点就是细腰。

    返回 (球心x, 球心y, 半径), 细腰y, 球最宽。球顶切圆 → 球心 y = 顶点 + 半径。
    """
    M = _mask(img)
    rows = widths(img)
    top = int(np.nonzero(M)[0].min())
    mx, mxrow, waist = 0, top, None
    for y in range(top, img.height):
        r = rows[y]
        if r is None:
            continue
        if r[2] > mx:
            mx, mxrow = r[2], y
        elif mx > 0 and r[2] < mx * 0.97:
            waist = y
            break
    if waist is None:
        raise SystemExit("找不到球与帽冠的分界（细腰）")
    ww = rows[mxrow][2]
    return ((rows[mxrow][0] + rows[mxrow][1]) / 2.0, top + ww / 2.0,
            ww / 2.0), waist, ww


def make_patch(ref, radius, sc, bottom_pad=10):
    """把参考球按 sc 缩到 rig 坐标系，裁成圆盘贴片。

    参考图的球只画到细腰那一行（再往下就是帽冠），但贴片是**压在帽冠后面**的，
    细腰以下本来就被我们自己的帽冠遮住，所以直接取真绒毛、按圆盘掩膜裁边就够了，
    一行合成像素都不需要 —— 这是按帽冠配准（而不是按帽檐）换来的好处。
    """
    (bcx, bcy, brad), waist, _ = ball_circle(ref)
    box = int(round(radius)) + MARGIN
    s = int(np.ceil(box / sc))
    src = ref.convert("RGBA").crop((int(bcx - s), int(bcy - s),
                                    int(bcx + s), int(bcy + s)))
    src = src.resize((box * 2, box * 2), Image.LANCZOS)
    A = np.asarray(src).astype(np.float64)
    yy, xx = np.mgrid[0:box * 2, 0:box * 2]
    d = np.hypot(xx - (box - 0.5), yy - (box - 0.5))
    # 轮廓半径加低频抖动：参考球的边缘本来就是毛的，硬圆会显得"贴上去的"
    g = np.random.default_rng(11).normal(0, 1, box * 2)
    k = max(1, int(radius * 0.22))
    pad = np.concatenate([g[::-1][:k], g, g[::-1][:k]])
    sm = np.convolve(pad, np.ones(2 * k + 1) / (2 * k + 1), mode="same")[k:k + box * 2]
    jit = (sm / (sm.max() + 1e-9) - 0.5)
    edge = radius + 2.0 + jit[xx] * radius * 0.05 + jit[yy] * radius * 0.02
    disk = np.clip((edge - d) * 90.0, 0.0, 1.0)
    # 只取参考图里真实存在绒毛的行；再往下多留 bottom_pad 行给球与帽冠的交界垫底
    keep = yy <= box + (waist - bcy) * sc + bottom_pad
    A[..., 3] *= disk * keep
    return Image.fromarray(np.round(A).astype(np.uint8), "RGBA"), box


def _over(dst, src, ox, oy):
    """src-over 合成进 dst（float 0..255 的 RGBA），支持负偏移与越界裁切。"""
    ys0, xs0 = max(0, -oy), max(0, -ox)
    ys1 = min(src.shape[0], dst.shape[0] - oy)
    xs1 = min(src.shape[1], dst.shape[1] - ox)
    if ys0 >= ys1 or xs0 >= xs1:
        return
    s = src[ys0:ys1, xs0:xs1]
    d = dst[oy + ys0:oy + ys1, ox + xs0:ox + xs1]
    sa, da = s[..., 3:4] / 255.0, d[..., 3:4] / 255.0
    oa = sa + da * (1.0 - sa)
    d[..., :3] = np.where(oa > 0, (s[..., :3] * sa + d[..., :3] * da * (1 - sa))
                          / np.maximum(oa, 1e-6), 0.0)
    d[..., 3:4] = oa * 255.0


def compose(hat, patch, cx, cy, box, yc, erase=True):
    """贴片压在帽子**后面**，并把旧残球从帽子层上擦掉。返回 (新图, 顶部余量)。

    `erase=False` 只给闸门脚本当**阳性对照**用：不擦旧球会怎样，diff 出来就
    知道擦除到底有没有真的发生（否则"轮廓没有内缩"这种判据是恒真的）。
    """
    need = max(0, -int(round(cy - box))) + MARGIN
    px, py = int(round(cx - box)), int(round(cy - box + need))
    H = np.asarray(hat).astype(np.float64)
    P = np.asarray(patch).astype(np.float64)

    if erase:
        # 擦旧球：只擦 y<帽冠顶行、且贴片在这里完全不透明（>=250）的地方。
        # 这两个条件保证擦完不会留洞，也不会碰到帽冠和帽檐的任何像素。
        pa = np.zeros((hat.height + need, hat.width, 4), np.float64)
        _over(pa, P, px, py)
        e = pa[need:need + hat.height, :, 3] >= 250
        yy = np.arange(hat.height)[:, None]
        H[..., 3] = np.where((yy < yc) & e, 0.0, H[..., 3])

    canvas = np.zeros((hat.height + need, hat.width, 4), np.float64)
    _over(canvas, P, px, py)          # 球在后
    _over(canvas, H, 0, need)         # 帽子在前 —— 帽冠的明暗一点不被盖住
    return Image.fromarray(np.round(canvas).astype(np.uint8), "RGBA"), need


def render_variant(hat_img, need, work_h=360):
    """临时把 hat 层换成 hat_img（带 need 行顶部余量）渲染整只角色。"""
    import core.rig as RM
    r = RM.Rig(RIG, work_h=work_h)
    lp = int(round(need * r.scale))
    im = hat_img.resize((r.w, r.h + lp), Image.LANCZOS)
    r._lpad["hat"] = lp
    r.crops["hat"] = (im, (0, -lp))
    r.layers["hat"] = im
    for k in ("_pre", "_cache", "_axis", "_cbox"):
        getattr(r, k).pop("hat", None)
    return r, r.render({}).convert("RGB")


def measure(hat, ref):
    hb = brim(hat)
    hy, hl, hr, hw, hc = crown(hat, hb)
    rb = brim(ref)
    (bcx, bcy, brad), waist, bww = ball_circle(ref)
    wr = widths(ref)[waist]          # 参考图的帽冠顶就是细腰那一行
    rw, rc = wr[2], (wr[0] + wr[1]) / 2.0
    sc = hw / float(rw)
    R = brad * sc
    cx = hc + (bcx - rc) * sc
    cy = hy - (waist - bcy) * sc
    print("参考  帽檐 %d  帽冠顶(细腰) y=%d 宽 %d 中心 x=%.0f  球半径 %.0f 球心 (%.0f,%.0f)"
          % (rb, waist, rw, rc, brad, bcx, bcy))
    print("rig   帽檐 %d  帽冠顶 y=%d 宽 %d 中心 x=%.0f" % (hb, hy, hw, hc))
    print("缩比 %.4f（按帽冠宽）   球半径 %.0f  球心 (%.0f,%.0f)  球顶 y=%.0f"
          % (sc, R, cx, cy, cy - R))
    print("球宽/帽冠 %.3f（参考 %.3f）  球宽/帽檐 %.3f（参考 %.3f）"
          % (2 * R / hw, 2 * brad / rw, 2 * R / hb, 2 * brad / rb))
    vis = waist - (bcy - brad)         # 参考球可见高度（球顶→细腰）
    print("参考球可见高 %d 行 = %.2f 半径 → rig 真绒毛够用到的 y=%.0f（帽冠顶 y=%d）"
          % (vis, vis / (2 * brad), cy - R + vis * sc, hy))
    return hy, R, cx, cy, sc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--pick", type=int, default=0)
    a = ap.parse_args()

    hat = Image.open(HAT).convert("RGBA")
    ref = Image.open(REF).convert("RGBA")
    hy, R, cx, cy, sc = measure(hat, ref)

    cands = []
    for k, dy in ((0.92, 0.0), (1.00, 0.0), (1.08, 0.0), (1.00, -0.06)):
        rr = R * k
        p, box = make_patch(ref, rr, sc)
        cands.append(("R x%.2f%s" % (k, "  上移" if dy else ""),
                      p, box, cx, cy + dy * rr))

    if not a.dry and a.pick:
        tag, p, box, px, py = cands[min(a.pick, len(cands)) - 1]
        new, need = compose(hat, p, px, py, box, hy)
        ts = time.strftime("%Y%m%d_%H%M%S")
        bak = os.path.join(RIG, "_orphan", "hat.png.bak_pom_%s" % ts)
        hat.save(bak, "PNG")
        new.save(HAT)
        print("已写回 %s：canvas %dx%d（顶部余量 %d 行）  原图备份 %s"
              % (HAT, new.width, new.height, need, bak))
        return

    tiles = [("现状（未改）", None, 0)]
    for tag, p, box, px, py in cands:
        new, need = compose(hat, p, px, py, box, hy)
        tiles.append((tag, new, need))

    TW = 260
    outs = []
    refimg = Image.open(os.path.join(ROOT, "assets", "gen",
                                     "id_front.png")).convert("RGB")
    M = _mask(refimg.convert("RGBA"))
    ys, xs = np.nonzero(M)
    rc = refimg.crop((int(xs.min()), int(ys.min()), int(xs.max()),
                      int(ys.min()) + int((xs.max() - xs.min()) * 0.62)))
    big = rc.resize((TW, max(1, int(TW * rc.height / rc.width))), Image.LANCZOS)
    outs.append(("authoritative ref", big, big))
    for tag, img, need in tiles:
        if img is None:
            r = __import__("core.rig", fromlist=["Rig"]).Rig(RIG, work_h=360)
            full = r.render({}).convert("RGB")
        else:
            _, full = render_variant(img, need, 360)
        f = full.resize((TW, int(TW * full.height / full.width)), Image.LANCZOS)
        z = full.crop((int(full.width * 0.20), 0, int(full.width * 0.80),
                       int(full.height * 0.30)))
        z = z.resize((TW, int(TW * z.height / z.width)), Image.LANCZOS)
        outs.append((tag, f, z))
    # 最后两格：改前/改后的帽子层本体（灰底、含新长出来的顶部余量），
    # 用来看清接缝、并确认没有啃到帽冠和帽檐
    new1, need1 = compose(hat, cands[1][1], cands[1][3], cands[1][4],
                          cands[1][2], hy)
    for tag, im in (("before hat layer", hat), ("after hat layer", new1)):
        c = im.crop((140, 0, 480, 420)).resize((680, 840), Image.LANCZOS)
        bg = Image.new("RGBA", c.size, (40, 40, 46, 255))
        bg.alpha_composite(c)
        g = bg.convert("RGB")
        outs.append((tag, g, g))
    n = len(outs)
    row1 = max(o[1].height for o in outs)
    row2 = max(o[2].height for o in outs)
    sheet = Image.new("RGB", (n * (TW + 8) + 8, row1 + row2 + 40), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    for i, (tag, f, z) in enumerate(outs):
        x = 8 + i * (TW + 8)
        d.text((x + 2, 4), "%d %s" % (i + 1, tag), fill=(255, 255, 0))
        sheet.paste(f.resize((TW, int(TW * f.height / f.width)), Image.LANCZOS),
                    (x, 20))
        zz = z.resize((TW, int(TW * z.height / z.width)), Image.LANCZOS)
        sheet.paste(zz, (x, 20 + row1 + 16))
        d.text((x + 2, 20 + row1 + 1), "zoom", fill=(160, 220, 255))
    p = os.path.join(RIG, "_check", "_pom_candidates.png")
    sheet.save(p)
    print("->", p)


if __name__ == "__main__":
    main()
