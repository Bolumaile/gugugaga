# -*- coding: utf-8 -*-
"""整帧素材验收闸门 —— 计划第 5 步的交付物 B。

用法：
  抽帧**前**（对着 ffmpeg 出来的原始帧目录，通过才准进 vid_to_seq）：
      python tools/seq_accept_check.py --raw assets/gen/new/raw --name new
  抽帧**后**（对着已入库的 rig/seq/<名字>/）：
      python tools/seq_accept_check.py wave
  只量数不判定（给阈值定标时用）：
      python tools/seq_accept_check.py wave --no-gate
  自检：给每条闸门造一个人造反例，证明它真能被打挂：
      python tools/seq_accept_check.py --selftest
  退出码 0 = 可以入库；1 = 有 FAIL，回去按提示词卡重生成。

为什么要再来一个脚本，而不是复用已有的：
  · seq_frame_check 只判"有没有被切到边"，余量不足 2% 才喊一声、**不拦**；
    这里把四边 ≥10% 变成硬闸门，并且**直接调用**它那套剪影判据
    （greenness<150 / 先删地面反光 / 沿边连续 ≥6 px 才算真贴边），不另起炉灶；
  · seq_check / seq_fit_check 把数字打出来给人自己看，**没有退出码**，
    新动作进来时没人会逐帧盯；
  · seq_body_loss_check 管"肚皮被抠穿"这类**持续**的洞，管不到"帽球在某几帧凭空消失"；
  · 首末帧有没有真落回站姿、脚有没有平移、绿幕底色和已入库的一致不一致 —— 以前没人查。
  这个脚本把提示词卡上那几条写在纸上做不到的纪律，变成能拒收的闸门。

★ 阈值是拿手上的料量出来的（每个常量后面注了实测值）。注意已入库 wave/hop 的
  **源视频**按新纪律本来就不合格（wave 源背景是 (41,136,82) 的脏绿、
  hop 源三边只剩 1.6~1.8%），所以抽帧前闸门拒收它们是对的，不是阈值定死了。
★ 每条闸门都在 --selftest 里有人造反例；打不出反例的闸门等于没写。
★ 结构上无从判断的项打成 `--`（不适用），不打 OK。
"""
import argparse
import glob
import json
import os
import re
import shutil
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (ROOT, os.path.dirname(os.path.abspath(__file__))):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# 抽帧前的剪影**不另起炉灶**：seq_frame_check 里那套判据是拿"已知被切的 raw2"
# 校准出来的（GREEN_CUT=150 治 H.264 色度振铃的 65% 误报、MIN_RUN=6 才叫真贴边、
# 贴边判定之前先删地面反光），还带自己的 --selftest。重造一套只会重犯它治过的错。
from seq_frame_check import EDGES, bg_kind, check, fg_mask   # noqa: E402
from vid_to_seq import kill_floor                             # noqa: E402

A_TH = 40                 # 和 seq_check 一致：alpha>40 才算剪影
EDGE_MARGIN = 0.10        # 抽帧前四边安全区（占画幅比例）。定标实测（seq_frame_check 口径）：
                          #   wave2/raw 上18.4 下16.9 左23.4 右29.4 % ⇒ 合格
                          #   jump2/raw(hop 源) 上23.0 下1.6 左1.8 右1.8 % ⇒ 三条边不合格
                          #   wave3/raw(wave 源) 上1.2 下2.1 左22.0 右21.2 % ⇒ 上下不合格
EDGE_PROBE = 2            # 离边 ≤ 这么多 px 算贴边（和 seq_frame_check --edge 同一条）
GN_FLOOR = 180.0          # 外圈绿度基准下限。定标：wave2 215／jump2 213／jump 208 合格，
                          #   wave3 只有 50。为什么按"够不够亮"划线：抠图会把背景绿度
                          #   归一化回 255，二值窗 bin_at=30 换算到原始绿度是 ±30·基准/255
                          #   —— 基准 213 时窗 ±25，基准 50 时只剩 ±5.9，一点渐层就整片翻白。
FOOT_MAX = 0.025          # 双脚水平漂移上限（占角色高比例）。定标实测：
                          #   wave 0.004（0.7 显示 px）、hop 0.017（3.0 显示 px，腾空时被挪）
LOOP_IOU_MIN = 0.88       # 首末帧剪影重合度下限（wave 0.995、hop 0.914）
LOOP_DX_MAX = 0.030       # 首末帧水平中心差上限（占角色高比例，hop 实测 0.020）
SPIKE_GEO = 0.020         # 几何尖峰：轮廓缘/脚位只在一帧里跳这么多（占角色高 ≈ 3.6 显示 px）
SPIKE_AREA = 0.060        # 面积尖峰：凭空多/少一大块
SPIKE_MOTION = 3.0        # 前后两帧彼此自差必须 ≤ 尖峰/3，否则那叫动作不叫闪烁
AREA_FLOOR = 0.50         # 单帧面积不得掉到中位的这么以下（整块没了）
GREEN_TOL = 24            # 底色通道偏差容差（自检反例用的那把尺）
GN_SPREAD = 15.0          # 跨视频绿度基准允许差这么多
                          #   （定标：wave2 215 / jump2 213 / jump 208 互相偏 ≤7；wave3 50 偏 163）
RGB_SPREAD = 40           # 跨视频底色**单通道**允许差这么多。定标：wave2 (34,252,36) 和
                          #   jump2 (16,234,9) 是两次生成，最大偏 27；wave3 (45,138,85) 偏 100。
                          #   线画在 40 = 放过"同一种亮绿但明度略不同"，拦住"根本不是同一种背景"。

FOOT_BAND = 0.22          # 脚位带取角色下缘这么多比例（和 vid_to_seq 的 kill_floor 一致）
RING_W = 10               # 量背景用的外圈宽度（和 vid_to_seq --bg-ring 默认一致）
HEAD_PROBE = 12           # 只在前这么多帧里找"绿闪/还没成形"的前导坏帧

# 提示词卡上的取景规格（= README「画幅铁律」里那张输入图表的站立类一行，
# 也是 tools/make_green_input.py 的默认 0.66/0.86），写在这儿让拒收的人一眼
# 知道该改成什么样。
CHAR_H = 0.66             # 角色高占画幅比例（离地跳类要压到 0.58）
HEADROOM = 0.20           # 头顶留白
# 脚底位置**必须由上面两个推出来**：原先手写 0.86 是巧合对上，一旦有人单独
# 调 CHAR_H 就会露出矛盾 —— 拒收文案把三个数一起抄给用户当重生成规格，
# 自相矛盾的数字等于让人画一张画不出来的图。
BASELINE = HEADROOM + CHAR_H

FEATS = ("面积", "顶 y", "底 y", "左 x", "右 x", "脚心 x")


# ---------------------------------------------------------------- 通用小工具
def frame_key(p):
    m = re.search(r"(\d+)", os.path.basename(p))
    return (0, int(m.group(1))) if m else (1, 0)


def files_of(d):
    fs = [p for p in glob.glob(os.path.join(d, "*"))
          if p.lower().endswith((".png", ".jpg", ".jpeg", ".bmp"))]
    return sorted(fs, key=frame_key)


def load_alpha(path):
    return np.asarray(Image.open(path).convert("RGBA"))[..., 3] > A_TH


def load_rgb(path):
    return np.asarray(Image.open(path).convert("RGB")).astype(np.int16)


def bbox(mask):
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def iou(a, b):
    u = a | b
    return float((a & b).sum()) / float(u.sum()) if u.any() else 0.0


def foot_x(mask):
    """脚位带（下缘 FOOT_BAND）里所有前景像素的水平重心；没有前景返回 nan。"""
    bb = bbox(mask)
    if not bb:
        return float("nan")
    top = bb[3] - int((bb[3] - bb[1] + 1) * FOOT_BAND) + 1
    band = mask.copy()
    band[:top] = False
    ys, xs = np.nonzero(band)
    return float(xs.mean()) if len(xs) else float("nan")


def greenness(v):
    """和 vid_to_seq 抠图同一个定义：G 比 R、B 都高出多少 —— 纯绿≈255，角色内部可能为负。"""
    return np.minimum(v[..., 1] - v[..., 0], v[..., 1] - v[..., 2])


def ring_mask(shape, w=RING_W):
    m = np.zeros(shape[:2], bool)
    m[:w] = True
    m[-w:] = True
    m[:, :w] = True
    m[:, -w:] = True
    return m


def disp(px, char_h, H=180):
    """换算到真实显示尺寸（角色高在屏上 180 px）下是多少像素。
    报缺陷先过肉眼阈值：几个显示像素以下的东西不该升级成决策项。"""
    return px * (float(H) / char_h)


def gate(results, name, ok, detail, fail_txt=None):
    """ok=True/False 是判定；**None = 这条这次无从判断**。
    为什么要有第三种：登记表里只有一条素材时"跨视频一致"结构上不可能失败，
    把它打成 OK 就是假绿灯（这个项目被这类"必然通过的自检"坑过好几次）。"""
    if ok is None:
        results.append((None, name, detail))
        return True
    ok = bool(ok)
    results.append((ok, name, detail if ok else (fail_txt or detail)))
    return ok


def show(results):
    allok = True
    for ok, name, txt in results:
        if ok is not None:
            allok &= ok
        print("  [%s] %s  %s" % ("OK " if ok else ("-- " if ok is None else "FAIL"),
                                 name, txt))
    return allok


# ---------------------------------------------------------------- 抽帧后
def feature_series(masks):
    """逐帧量 6 个标量特征：面积、轮廓上/下/左/右缘、脚位重心。"""
    rows = []
    for m in masks:
        bb = bbox(m)
        if not bb:
            rows.append((0.0, np.nan, np.nan, np.nan, np.nan, np.nan))
            continue
        x0, y0, x1, y1 = bb
        rows.append((float(m.sum()), y0, y1, x0, x1, foot_x(m)))
    return np.array(rows, float)


def spike_scan(vals, scale):
    """找"只有一帧不对劲"的尖峰。

    ★ 为什么不能直接量"这帧和邻帧的像素差"：那个数在**动作本身**上就很大
      （定标实测：wave 2.4%、hop 28% —— 抬手臂、蜷腿都会改轮廓），
      拿它当闸门会把好素材全拒了。真闪烁的特征是：
      **前后两帧彼此一致，中间这帧却和两边都差得远**；
      所以除了"中间这帧和两边都差 n"，还要求"前后两帧自差 ≤ n/3"。

    ★ 要分两路记：`n` 只在**够格当闪烁**的那些里取最大，`any_n` 才是不管够不够格的最大值。
      第一版只留了后者，于是 hop 那种大幅度动作（n=0.072、前后自差 0.158）会把
      夹在中间的一个小闪烁（n=0.05、前后一致）整个盖掉 —— 闸门当场变成摆设。
      自检里有一条专门造这种"大动作 + 小闪烁"的素材。
    """
    glitch = dict(n=0.0, gap=0.0, i=0)
    anyn = dict(n=0.0, gap=0.0, i=0)
    for j in range(len(vals) - 2):
        a, b, c = vals[j], vals[j + 1], vals[j + 2]
        if not (np.isfinite(a) and np.isfinite(b) and np.isfinite(c)):
            continue
        n = min(abs(b - a), abs(b - c)) / scale
        gap = abs(a - c) / scale
        if n > anyn["n"]:
            anyn = dict(n=n, gap=gap, i=j + 1)
        if gap <= n / SPIKE_MOTION and n > glitch["n"]:
            glitch = dict(n=n, gap=gap, i=j + 1)
    glitch["any_n"] = anyn["n"]
    glitch["any_i"] = anyn["i"]
    glitch["any_gap"] = anyn["gap"]
    glitch["motion"] = not (glitch["n"] > 0.0)
    return glitch


def post_metrics(seq_dir):
    fs = files_of(seq_dir)
    if len(fs) < 3:
        raise SystemExit("帧数太少：%s（%d 帧）" % (seq_dir, len(fs)))
    masks = [load_alpha(p) for p in fs]
    feat = feature_series(masks)
    hs = [bbox(m)[3] - bbox(m)[1] + 1 for m in masks if bbox(m)]
    char_h = float(np.median(hs)) or 1.0
    med_area = float(np.median(feat[:, 0])) or 1.0
    spikes = []
    for j, nm in enumerate(FEATS):
        s = spike_scan(feat[:, j], med_area if j == 0 else char_h)
        s["feat"] = nm
        spikes.append(s)
    fx = feat[:, 5]
    b0, bl = bbox(masks[0]), bbox(masks[-1])
    return dict(fs=fs, masks=masks, feat=feat, char_h=char_h, med_area=med_area,
                spikes=spikes, foots=fx,
                drift=float(np.nanmax(fx) - np.nanmin(fx)) if np.isfinite(fx).any() else 0.0,
                loop=iou(masks[0], masks[-1]),
                dx=abs((b0[0] + b0[2] - bl[0] - bl[2]) / 2.0),
                dy=abs((b0[1] + b0[3] - bl[1] - bl[3]) / 2.0))


def worst_spike(m, want_area):
    sel = [s for s in m["spikes"] if (s["feat"] == "面积") == want_area]
    if not sel:
        return dict(n=0.0, i=0, gap=0.0, feat="-", any_n=0.0, any_i=0, any_gap=0.0)
    return max(sel, key=lambda s: s["n"])


def post_gates(m, name, results):
    h = m["char_h"]
    geo = worst_spike(m, want_area=False)
    ar = worst_spike(m, want_area=True)
    drift_rel = m["drift"] / h
    print("  量数：角色高 %.0f px｜面积中位 %.0f｜脚位漂移 %.1f px（显示 %.1f px）"
          "｜首末重合 %.3f 水平差 %.1f px"
          % (h, m["med_area"], m["drift"], disp(m["drift"], h), m["loop"], m["dx"]))
    print("  闪烁级尖峰：几何 %.4f（%s 第 %d 帧）｜面积 %.4f（第 %d 帧）"
          % (geo["n"], geo["feat"], geo["i"] + 1, ar["n"], ar["i"] + 1))
    print("  （同一段里最大的原始尖峰：几何 %.4f 第 %d 帧，前后两帧自差 %.4f —— "
          "前后对不上就只当动作，不算闪烁）" % (geo["any_n"], geo["any_i"] + 1, geo["any_gap"]))
    ok = True
    ok &= gate(results, "首末帧真落回同一站姿",
               m["loop"] >= LOOP_IOU_MIN and (m["dx"] / h) <= LOOP_DX_MAX,
               "重合 %.3f、水平差 %.4f 倍角色高（显示 %.1f px）"
               % (m["loop"], m["dx"] / h, disp(m["dx"], h)),
               "首末帧重合只有 %.3f（需 ≥%.2f）或水平差 %.4f（需 ≤%.3f）⇒ 播完会跳一下、接不上待机"
               % (m["loop"], LOOP_IOU_MIN, m["dx"] / h, LOOP_DX_MAX))
    ok &= gate(results, "双脚水平零平移", drift_rel <= FOOT_MAX,
               "漂移 %.3f 倍角色高（显示 %.1f px）" % (drift_rel, disp(m["drift"], h)),
               "脚在水平滑 %.3f 倍角色高（显示 %.1f px，上限 %.3f）⇒ 原地滑步。"
               "真要走路/滑步的动作请改阈值并在卡里写清理由"
               % (drift_rel, disp(m["drift"], h), FOOT_MAX))
    ok &= gate(results, "轮廓缘没有只在一帧里突跳", geo["n"] <= SPIKE_GEO,
               "最大闪烁级几何尖峰 %.4f ≤ %.3f" % (geo["n"], SPIKE_GEO),
               "第 %d 帧的%s比前后两帧跳开 %.4f 倍角色高（显示 %.1f px，上限 %.3f），"
               "而前后两帧彼此对得上 ⇒ 那一带有东西凭空出现或消失，看证据图"
               % (geo["i"] + 1, geo["feat"], geo["n"], disp(geo["n"] * h, h), SPIKE_GEO))
    ok &= gate(results, "面积没有只在一帧里突跳", ar["n"] <= SPIKE_AREA,
               "最大闪烁级面积尖峰 %.4f ≤ %.3f" % (ar["n"], SPIKE_AREA),
               "第 %d 帧面积比前后两帧少/多 %.1f%%（前后两帧却一致，上限 %.0f%%）"
               "⇒ 整块部件在某一帧没了或多出来"
               % (ar["i"] + 1, ar["n"] * 100, SPIKE_AREA * 100))
    amin = float(m["feat"][:, 0].min())
    ok &= gate(results, "没有任何一帧整块身体消失", amin >= m["med_area"] * AREA_FLOOR,
               "最瘦一帧 %.0f = 中位的 %.1f%%" % (amin, amin / m["med_area"] * 100),
               "最瘦一帧只剩中位面积的 %.1f%%（下限 %.0f%%）⇒ 有整块身体被抠丢，"
               "持续性的洞再用 seq_body_loss_check 定位"
               % (amin / m["med_area"] * 100, AREA_FLOOR * 100))
    return ok


def evidence(name, m):
    """证据图：首/中/末 + 尖峰帧，满画幅绿底；红线=脚位带，红=邻帧有此帧没，蓝=此帧多出来。"""
    from tools.rig_showcase import _font
    geo = worst_spike(m, want_area=False)
    wi = geo["i"] if geo["n"] > 0 else len(m["fs"]) // 2
    picks = [(0, "第 1 帧"), (len(m["fs"]) // 2, "中间"), (len(m["fs"]) - 1, "末帧")]
    if 0 < wi < len(m["fs"]) - 1 and wi not in [p[0] for p in picks]:
        picks.append((wi, "尖峰帧 第%d" % (wi + 1)))
    rows = []
    for idx, lab in picks:
        im = Image.open(m["fs"][idx]).convert("RGBA")
        bg = Image.new("RGBA", im.size, (26, 90, 40, 255))
        bg.alpha_composite(im)
        if lab.startswith("尖峰"):
            cur = m["masks"][idx]
            nb = m["masks"][idx - 1] | m["masks"][idx + 1]
            arr = np.asarray(bg.convert("RGBA")).copy()
            arr[nb & ~cur] = [255, 60, 60, 255]
            arr[cur & ~nb] = [80, 160, 255, 255]
            bg = Image.fromarray(arr, "RGBA")
        c = bg.convert("RGB")
        z = max(1, int(round(180.0 / c.height)))
        c = c.resize((c.width * z, c.height * z), Image.NEAREST)
        d = ImageDraw.Draw(c)
        bb = bbox(m["masks"][idx])
        if bb:
            y = (bb[3] - int((bb[3] - bb[1] + 1) * FOOT_BAND) + 1) * z
            d.line([(0, y), (c.width, y)], fill=(255, 110, 110), width=2)
        d.text((6, 6), lab, font=_font(14), fill=(255, 240, 120))
        rows.append(c)
    w = max(r.width for r in rows)
    sheet = Image.new("RGB", (w, sum(r.height for r in rows) + 30), (12, 12, 15))
    ImageDraw.Draw(sheet).text(
        (6, 8), "%s  红线=脚位带｜尖峰帧：红=邻帧有这帧没了，蓝=这帧多出来" % name,
        font=_font(14), fill=(255, 255, 255))
    y = 30
    for r in rows:
        sheet.paste(r, (0, y))
        y += r.height
    out = os.path.join(ROOT, "rig", "_check", "_seq_accept_%s.png" % name)
    sheet.save(out)
    print("  证据图 -> %s  %dx%d" % (os.path.relpath(out, ROOT).replace("\\", "/"),
                                     sheet.width, sheet.height))


# ---------------------------------------------------------------- 抽帧前
def corner_mask(shape, frac=0.09):
    """四角各取一块当**纯背景**采样区。角色按纪律永远不占角，所以这块不会被
    贴边的剪影污染；整条外圈就不行（jump2 就有帧顶到左边）。"""
    H, W = shape[:2]
    w = max(8, int(W * frac))
    h = max(8, int(H * frac))
    m = np.zeros((H, W), bool)
    for y0, x0 in ((0, 0), (0, W - w), (H - h, 0), (H - h, W - w)):
        m[y0:y0 + h, x0:x0 + w] = True
    return m


def pre_metrics(raw_dir):
    """抽帧前对**原始视频帧**量：背景是什么、四边余量、逐帧绿度稳不稳。

    ★ 剪影**不自己发明判据**，直接调 seq_frame_check 那套（greenness<150 判前景
      → 开闭运算 → 先删地面反光 → 沿边连续 ≥6 px 才算真贴边）。为什么重要：
      这一版脚本最初用抠图那个 `d>30` 当剪影，拿 jump2 量出"四边余量 0.0%"，
      而 seq_frame_check 量到的是左/右 1.8%、下 1.6% —— 那个 0 是背景雾里的
      碎屑碰到边得到的假号。误报的闸门等于没有闸门。
    """
    fs = files_of(raw_dir)
    if not fs:
        raise SystemExit("目录里没有帧图片：%s" % raw_dir)
    v0 = load_rgb(fs[0])
    H, W = v0.shape[:2]
    ring, corner = ring_mask(v0.shape), corner_mask(v0.shape)
    kind, col = bg_kind(fs)
    gns, cga, pur, bgv, hs, touch = [], [], [], [], [], []
    ux = [W, H, 0, 0]
    for p in fs:
        v = load_rgb(p)
        g = greenness(v)
        gns.append(float(np.median(g[ring])))
        cg = g[corner]
        cga.append(cg.astype(np.float32))
        pur.append(float(((np.abs(v[ring][..., 0]) <= GREEN_TOL)
                          & (np.abs(v[ring][..., 1] - 255) <= GREEN_TOL)
                          & (np.abs(v[ring][..., 2]) <= GREEN_TOL)).mean()))
        bgv.append([float(np.median(v[ring][..., i])) for i in range(3)])
        kp = fg_mask(v, kind, col)
        kp2, kill = kill_floor(kp, v)
        if kill is not None:
            kp = kp2
        touch.append(check(kp, EDGE_PROBE))
        bb = bbox(kp)
        if bb:
            x0, y0, x1, y1 = bb
            ux[0], ux[1] = min(ux[0], x0), min(ux[1], y0)
            ux[2], ux[3] = max(ux[2], x1), max(ux[3], y1)
            hs.append(y1 - y0 + 1)
        else:
            hs.append(0)
    ref = float(np.median(gns))
    # 只当**留档诊断**：四角里有多少背景像素会被抠图判成前景。量出来 wave2 0.0%、
    # jump 2~3%、jump2 最多 22%（第 120 帧），但入库的 hop 里残留碎块最多 4 px
    # —— 雾被 seq_clean 吃掉了。所以这条**不判**，只提醒"这批抠图会有雾要过 seq_clean"。
    ca = np.stack(cga)
    flip = (np.clip(255.0 - ca * (255.0 / ref), 0, 255) > 30.0).mean(1)
    hm = float(np.median([h for h in hs if h]) or 1)
    # 前导检测只在"背景本该是绿幕且确实是"时才做。为什么加这道闸：wave3（脏绿底）
    # 每条绝对判据都命中，于是一路数到探针上限 12，提示语叫人 --start 13 ——
    # 那不是绿闪，是背景本来就不是绿幕，上面『明亮绿幕』那条已经判过它了。
    bad_head = -1
    if kind == "green" and ref >= GN_FLOOR:
        bad_head = 0
        for i in range(min(len(fs), HEAD_PROBE)):
            # 判"这几帧还不能要"用两条：**绝对**绿度没到位，或和下一帧比突然不一样
            # （绿度跳 > GN_SPREAD、或者比后一帧矮 15% 以上 —— 开头在抖/还没成形）。
            # ★ 绝不用"离整段中位多远"这种相对判据：jump2 前 16 帧剪影高 726~754、
            #   整段中位 856，那是起跳前的下蹲预备**本身就是动作**，相对判据会把
            #   它数成 12 帧坏前导、叫人 --start 13，等于把动作开头删了（实测踩过）。
            #   同样地，只在**连续的前导**段里数，一遇到正常帧就停。
            nxt_g = gns[i + 1] if i + 1 < len(gns) else gns[i]
            nxt_h = hs[i + 1] if i + 1 < len(hs) else hs[i]
            if gns[i] < GN_FLOOR or abs(nxt_g - gns[i]) > GN_SPREAD or nxt_h > hs[i] * 1.15:
                bad_head = i + 1
            else:
                break
    return dict(fs=fs, size=(W, H), kind=kind, col=col,
                gns=np.array(gns), pur=np.array(pur), bgv=np.array(bgv),
                bg_med=np.array(bgv).mean(0), gn_ref=ref,
                flip_med=float(np.median(flip)), flip_max=float(flip.max()),
                marg={"上": ux[1] / float(H), "下": (H - 1 - ux[3]) / float(H),
                      "左": ux[0] / float(W), "右": (W - 1 - ux[2]) / float(W)},
                marg_px={"上": ux[1], "下": H - 1 - ux[3], "左": ux[0], "右": W - 1 - ux[2]},
                union=tuple(ux), hs=np.array(hs), hm=hm,
                char_h=hm, bad_head=bad_head, touch=touch)


def pre_gates(m, name, results, record=True, refs_p=None):
    """record=False 时**不写**绿幕登记表 —— 自检造的那些假件不能污染真记录。"""
    ok = True
    W, H = m["size"]
    ch = m["char_h"]
    side = "、".join("%s %.1f%%(%dpx)" % (k, m["marg"][k] * 100, m["marg_px"][k])
                     for k in ("上", "下", "左", "右"))
    bg = m["bg_med"]
    ncut = sum(1 for t in m["touch"] if t)
    print("  量数：帧 %d｜画幅 %dx%d｜背景 %s｜外圈底色 (%.0f,%.0f,%.0f)"
          "｜绿度基准 %.1f｜四边余量 %s｜被切 %d 帧｜前导不可用 %s 帧"
          % (len(m["fs"]), W, H, m["kind"], bg[0], bg[1], bg[2], m["gn_ref"],
             side, ncut, m["bad_head"] if m["bad_head"] >= 0 else "不适用"))
    print("  留档：外圈确实是 #00FF00±%d 的占比中位 %.4f｜四角会被抠图判成前景的占比"
          "中位 %.1f%% 最大 %.1f%%（有雾就得过 seq_clean，这条不判）"
          % (GREEN_TOL, float(np.median(m["pur"])),
             m["flip_med"] * 100, m["flip_max"] * 100))

    gn_ok = m["kind"] == "green" and m["gn_ref"] >= GN_FLOOR
    ok &= gate(results, "背景是明亮的绿幕",
               gn_ok,
               "背景=%s｜绿度基准 %.1f ≥ %.0f" % (m["kind"], m["gn_ref"], GN_FLOOR),
               "背景判成 %s，底色 (%.0f,%.0f,%.0f)、绿度基准只有 %.1f（需 ≥%.0f）。"
               "⇒ 抠图会把背景绿度归一化回 255，基准 %.1f 意味着容差窗只剩 ±%.1f 绿度，"
               "视频里一点点渐层/暗角就整片翻成前景。这种素材只能走背景拟合，"
               "而浅色绒毛（帽顶白球、奶白肚皮）最容易被啃掉 —— 回去按提示词卡重生成"
               % (m["kind"], bg[0], bg[1], bg[2], m["gn_ref"], GN_FLOOR, m["gn_ref"],
                  30.0 * m["gn_ref"] / 255.0))
    worst = min(m["marg"], key=lambda k: m["marg"][k])
    ok &= gate(results, "四边安全区 ≥%.0f%%" % (EDGE_MARGIN * 100),
               min(m["marg"].values()) >= EDGE_MARGIN,
               "最紧的 %s边余量 %.1f%%" % (worst, m["marg"][worst] * 100),
               "四边余量 %s，要求每边 ≥%.0f%%（%s边不够）。"
               "⇒ 这条必须在抽帧**前**查：抽完已经按内容裁过，事后看不出来。"
               "按现在的取景，%s边只剩 %d px = 显示 %.1f px 的可伸空间，"
               "动作幅度一大就被切 —— 提示词卡的取景是"
               "「角色高占画幅 %.0f%%、头顶留 %.0f%%、脚底在 %.0f%%」，按这个重生成"
               % (side, EDGE_MARGIN * 100, worst, worst, m["marg_px"][worst],
                  disp(m["marg_px"][worst], ch),
                  CHAR_H * 100, HEADROOM * 100, BASELINE * 100))
    cut = {}
    for i, t in enumerate(m["touch"]):
        for e in t:
            cut.setdefault(EDGES[e], []).append(i + 1)
    ok &= gate(results, "没有帧被视频画框切到", ncut == 0,
               "0 帧贴边",
               "%d 帧身体顶到画框：%s ⇒ 这些帧的角色必然不完整，"
               "重生成（按提示词卡：角色高占画幅 %.0f%%、头顶留 %.0f%%、四周留白 ≥%.0f%%）"
               % (ncut, "；".join("%s边第 %s 帧" % (k, _runs(v)) for k, v in cut.items()),
                  CHAR_H * 100, HEADROOM * 100, EDGE_MARGIN * 100))
    _consistency(results, m, name, record and gn_ok, refs_p)
    if m["bad_head"] < 0:
        print("  提示：背景不是明亮绿幕，前导绿闪检测不适用（上面那条已判）")
    elif m["bad_head"]:
        print("  提示：前 %d 帧背景或剪影还没稳定，抽帧请加 --start %d"
              "（帧号从 1 起，和这里报的\"第 N 帧\"同一套编号）"
              % (m["bad_head"], m["bad_head"] + 1))
    else:
        print("  提示：前导帧干净，--start 1 即可")
    return ok


def _consistency(results, m, name, record, refs_p=None):
    """跨视频绿幕色值一致。vid_to_seq 每条自己会归一化，所以偏了**不会**让抠图失败，
    但两段素材并排放会看出底色不一样 —— 提示词卡要求"跨视频绿幕色值必须一致"。
    ★ 登记表里只有一条时这条**无从判断**：那种情况打成 `--`（不适用），
      不能打 OK —— "结构上不可能失败的闸门"报成绿灯等于骗自己。"""
    p = refs_p or os.path.join(ROOT, "rig", "seq", "_green_refs.json")
    d = _load_refs(p)
    others = {k: v for k, v in d.items() if k != name}
    gn = m["gn_ref"]
    if record and name:
        # ★ 先登记再判定：曾经写成"只在能比较的分支里登记"，于是第一条素材
        #   根本不会进登记表，一致性永远停在"无从比较" —— 闸门自己把自己饿死。
        _save_refs(p, d, name, gn, m["bg_med"])
    if not others:
        gate(results, "跨视频绿幕色值一致", None,
             "已登记 %s（绿度 %.1f）；登记表里还没有别的视频，无从比较"
             % (name, gn) if record else "（自检件，不写登记表）")
        return
    ref = float(np.median([v["gn"] for v in others.values()]))
    dev = abs(gn - ref)
    rgb_ref = np.median([v["rgb"] for v in others.values()], axis=0)
    rgb_dev = float(np.abs(m["bg_med"] - rgb_ref).max())
    why = []
    if dev > GN_SPREAD:
        why.append("绿度基准偏 %.1f（上限 %.0f）" % (dev, GN_SPREAD))
    if rgb_dev > RGB_SPREAD:
        why.append("底色单通道偏 %.0f（上限 %d）" % (rgb_dev, RGB_SPREAD))
    gate(results, "跨视频绿幕色值一致", not why,
         "本次绿度 %.1f／底色 (%.0f,%.0f,%.0f)｜已登记 %d 条（%s）中位 %.1f／(%s)"
         "｜偏 %.1f 与 %.0f（上限 %.0f/%d）"
         % (gn, m["bg_med"][0], m["bg_med"][1], m["bg_med"][2], len(others),
            "、".join(sorted(others)), ref,
            ",".join("%.0f" % x for x in rgb_ref), dev, rgb_dev, GN_SPREAD, RGB_SPREAD),
         "底色和已登记的偏了：%s。⇒ 抠完底是透明的，所以这不会让抠图当场失败；"
         "它伤的是**边缘溢色**：白帽球/奶白肚皮会带上背景绿的一层 tint，"
         "底色不同的一批动作并排看就不像同一个人（本项目真为这个返工过）。"
         "按登记表的色值重生成，或以后把这批一起重抠" % "、".join(why))


def _load_refs(p):
    if not os.path.exists(p):
        return {}
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}
    return {k: ({"gn": float(v), "rgb": [0.0, 255.0, 0.0]} if isinstance(v, (int, float))
                else v) for k, v in d.items()}


def _save_refs(p, d, name, gn, bg_med):
    d[name] = {"gn": round(gn, 1), "rgb": [round(float(x), 1) for x in bg_med]}
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def _runs(idxs):
    out, s, e = [], idxs[0], idxs[0]
    for i in idxs[1:]:
        if i == e + 1:
            e = i
        else:
            out.append("%d-%d" % (s, e) if e > s else "%d" % s)
            s = e = i
    out.append("%d-%d" % (s, e) if e > s else "%d" % s)
    return ",".join(out)



# ---------------------------------------------------------------- 自检
def _fixture(tag):
    d = os.path.join(ROOT, "tools", "_scratch", "_accept_selftest", tag)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    return d


def _sprite(n=6, shift=0, last_sq=1.0, drop_frame=None, drop_box=None, slide_from=None,
            tops=None):
    """假素材：画布 600×600、角色高 360 px、绿底、头顶一个白帽球。
    last_sq<1 只把**末帧**压矮（模拟"收尾没落回站姿"）；slide_from 之后整体右移；
    tops 给每帧一个"身体顶缘下移量"（造大幅度动作用）。"""
    if tops is not None:
        n = len(tops)
    W = H = 600
    ims = []
    for i in range(n):
        im = Image.new("RGB", (W, H), (0, 255, 0))
        d = ImageDraw.Draw(im)
        sh = shift + (30 if (slide_from is not None and i >= slide_from) else 0)
        sq = last_sq if i == n - 1 else 1.0
        dy = tops[i] if tops is not None else 0
        x0 = 180 + sh
        y1 = 480
        y0 = int(y1 - 360 * sq) + dy
        d.ellipse([x0, y0, x0 + 240, y1], fill=(40, 40, 46))
        d.ellipse([x0 + 80, y0 - 40, x0 + 180, y0 + 70], fill=(235, 235, 240))
        if drop_frame is not None and i == drop_frame:
            d.ellipse(drop_box, fill=(0, 255, 0))
        ims.append(im)
    return ims


def _save(d, ims):
    for i, im in enumerate(ims):
        a = np.asarray(im).astype(np.int16)
        fg = (255 - greenness(a)) > 30
        out = np.dstack([np.asarray(im), fg.astype(np.uint8) * 255])
        Image.fromarray(out, "RGBA").save(os.path.join(d, "f_%02d.png" % i))
    return d


def _rgb_save(d, ims):
    for i, im in enumerate(ims):
        im.save(os.path.join(d, "f_%02d.png" % i))
    return d


def selftest():
    """正常件必须全过；每个反例必须把对应那条闸门打挂。打不挂的闸门等于没写。"""
    print("== 自检")
    out = []
    ok = True

    d = _save(_fixture("good"), _sprite())
    r = []
    post_gates(post_metrics(d), "正常件", r)
    bad = [x[1] for x in r if x[0] is False]
    ok &= gate(out, "对照组：抽帧后五道闸门必须全过", not bad and len(r) == 5,
               "5 条闸门全 OK", "闸门数 %d（应为 5）或有 FAIL：%s ⇒ 阈值定得太死"
               % (len(r), bad))

    cases = [
        ("脚从第 3 帧开始往右滑 30 px", _save(_fixture("slide"), _sprite(slide_from=2)),
         "双脚水平零平移"),
        ("末帧突然矮下去（没落回站姿）", _save(_fixture("noloop"), _sprite(last_sq=0.7)),
         "首末帧真落回同一站姿"),
        ("第 3 帧帽球整个消失", _save(_fixture("pom"),
         _sprite(drop_frame=2, drop_box=[250, 78, 370, 190])), "轮廓缘没有只在一帧里突跳"),
        ("大幅度下蹲里夹一帧帽球消失", _save(_fixture("hide"),
         _sprite(tops=[0, 0, 0, 0, -60, -120, -180, -240],
                 drop_frame=2, drop_box=[250, 78, 370, 195])),
         "轮廓缘没有只在一帧里突跳"),
    ]
    for label, dd, must in cases:
        r = []
        post_gates(post_metrics(dd), label, r)
        fired = [x[1] for x in r if x[0] is False]
        ok &= gate(out, "反例「%s」打挂『%s』" % (label, must), must in fired,
                   "打挂了：%s" % "、".join(fired),
                   "没打挂（只拒了 %s）⇒ 这条闸门是摆设" % (fired or "无"))

    # ---- 抽帧前：对照组 + 每条闸门一个反例 ----
    refs = os.path.join(_fixture("pre_refs"), "_refs.json")
    os.makedirs(os.path.dirname(refs), exist_ok=True)
    dd = _rgb_save(_fixture("pre_good"), _sprite())
    m0 = pre_metrics(dd)
    r = []
    pre_gates(m0, "正常件", r, record=False, refs_p=refs)
    bad = [x[1] for x in r if x[0] is False]
    na = [x[1] for x in r if x[0] is None]
    # ★ 走一遍 show()：命令行那条路（含 --raw）以前没被自检覆盖过，
    #   结果 `show(pre_gates(...))` 把 pre_gates 返回的 bool 当结果列表喂进去，
    #   四条真素材全跑挂在同一行 TypeError 上 —— 闸门本身是对的，出口是坏的。
    ok &= gate(out, "对照组：符合提示词卡的取景 + 纯绿底必须全过，且四道闸门都追加了",
               not bad and len(r) == 4 and show(list(r)),
               "闸门数 %d（应为 4）全 OK｜不适用：%s" % (len(r), "、".join(na) or "无"),
               "闸门数 %d（应为 4）或有 FAIL：%s ⇒ 阈值定得太死" % (len(r), bad))

    def _pre(label, ims, must, tag):
        d = _rgb_save(_fixture(tag), ims)
        rr = []
        pre_gates(pre_metrics(d), label, rr, record=False, refs_p=refs)
        fired = [x[1] for x in rr if x[0] is False]
        ok = gate(out, "反例「%s」打挂『%s』" % (label, must), must in fired,
                  "打挂了：%s" % "、".join(fired),
                  "没打挂（只拒了 %s）⇒ 这条闸门是摆设" % (fired or "无"))
        return pre_metrics(d), ok

    def _canvas(bg, box, size=600):
        im = Image.new("RGB", (size, size), bg)
        ImageDraw.Draw(im).ellipse(box, fill=(40, 40, 46))
        return im

    _, k = _pre("四边只剩 1%", [_canvas((0, 255, 0), [6, 6, 594, 594]) for _ in range(5)],
               "四边安全区 ≥10%", "pre_tight")
    ok &= k
    _, k = _pre("身体顶到画布边", [_canvas((0, 255, 0), [0, 0, 599, 599]) for _ in range(5)],
               "没有帧被视频画框切到", "pre_edge")
    ok &= k
    # 实测过的失败样本：wave3 那条视频的背景是 (41,136,82) 的脏绿，绿度只有 50
    _, k = _pre("背景是暗脏绿（wave3 源那种）",
                [_canvas((41, 136, 82), [180, 120, 420, 480]) for _ in range(5)],
                "背景是明亮的绿幕", "pre_dirty")
    ok &= k

    # 绿闪：前 3 帧背景还是暗绿、之后才亮起来 ⇒ 抽帧必须 --start 4。
    # 这条不打闸门（基准是整段中位，照样判得出绿幕），要断言的是 bad_head 这个数。
    ims = ([_canvas((0, 120, 0), [180, 120, 420, 480]) for _ in range(3)]
           + [_canvas((0, 255, 0), [180, 120, 420, 480]) for _ in range(5)])
    d = _rgb_save(_fixture("pre_flash"), ims)
    mf = pre_metrics(d)
    ok &= gate(out, "反例「前 3 帧绿闪」被 bad_head 数成 3 帧（且只数前导）",
               mf["bad_head"] == 3 and float(mf["gns"][3]) > 200,
               "bad_head=%d，第 4 帧起绿度 %.0f ⇒ 提示语会给 --start 4"
               % (mf["bad_head"], float(mf["gns"][3])),
               "bad_head=%d ⇒ 前导坏帧检测没生效（或把后面的好帧也数进去了），"
               "抽帧会带着闪烁帧入库" % mf["bad_head"])

    # 反过来越数得不行：最后才蹲矮的那帧是**动作**，不是坏前导。
    ims2 = ([_canvas((0, 255, 0), [180, 120, 420, 480]) for _ in range(5)]
            + [_canvas((0, 255, 0), [180, 300, 420, 480])])
    mt = pre_metrics(_rgb_save(_fixture("pre_crouch"), ims2))
    ok &= gate(out, "正常件「收尾那帧蹲矮」不许被数成坏前导", mt["bad_head"] == 0,
               "bad_head=0（只数连续前导，第 6 帧那种矮只算动作）",
               "bad_head=%d ⇒ 会把动作本身当坏帧，提示语叫人 --start %d，"
               "等于砍掉整条动作的收尾" % (mt["bad_head"], mt["bad_head"] + 1))

    # 跨视频一致性：登记表空的时候结构上不可能失败 ⇒ 必须只打「不适用」，
    # 并且拿"登记过一条亮绿、再来一条暗绿"这种真冲突才判得动。
    d = _rgb_save(_fixture("pre_bright"), _sprite())
    mb = pre_metrics(d)
    rr = []
    pre_gates(mb, "亮绿件", rr, record=True, refs_p=refs)
    ok &= gate(out, "登记表写入（首条只登记，不冒充判定）",
               os.path.exists(refs) and "亮绿件" in _load_refs(refs),
               "已登记 %s" % list(_load_refs(refs)), "没写进登记表 ⇒ 一致性永远无从比较")
    rr = []
    pre_gates(dict(mb, gn_ref=mb["gn_ref"] - 60.0,
                   bg_med=mb["bg_med"] - np.array([60.0, 0.0, 60.0])),
             "偏色件", rr, record=True, refs_p=refs)
    fired = [x[1] for x in rr if x[0] is False]
    ok &= gate(out, "反例「底色比已登记的偏 60」打挂『跨视频绿幕色值一致』",
               any("一致" in x for x in fired), "打挂了：%s" % fired,
               "没打挂 ⇒ 一致性闸门是摆设（底色不同的素材会一路攒下去）")

    print("\n-- 自检结论")
    show(out)
    print("自检：%s" % ("每条闸门都有反例兜住 OK" if ok else "有闸门是摆设，别拿它去验收"))
    shutil.rmtree(os.path.join(ROOT, "tools", "_scratch", "_accept_selftest"),
                  ignore_errors=True)
    return ok


# ---------------------------------------------------------------- main
def _post_dry(m):
    h = m["char_h"]
    geo = worst_spike(m, want_area=False)
    ar = worst_spike(m, want_area=True)
    amin = float(m["feat"][:, 0].min())
    print("== 抽帧后（只量数）%d 帧" % len(m["fs"]))
    print("  角色高 %.0f px｜面积中位 %.0f｜最瘦一帧 = 中位的 %.1f%%"
          % (h, m["med_area"], amin / m["med_area"] * 100))
    print("  脚位漂移 %.1f px = %.4f 倍角色高 = 显示 %.1f px"
          % (m["drift"], m["drift"] / h, disp(m["drift"], h)))
    print("  首末重合 %.3f｜水平差 %.1f px = %.4f｜垂直差 %.1f px = %.4f"
          % (m["loop"], m["dx"], m["dx"] / h, m["dy"], m["dy"] / h))
    print("  闪烁级尖峰：几何 %.4f（%s 第 %d 帧，前后自差 %.4f）｜面积 %.4f（第 %d 帧）"
          % (geo["n"], geo["feat"], geo["i"] + 1, geo["gap"], ar["n"], ar["i"] + 1))
    print("  （最大原始尖峰：几何 %.4f 第 %d 帧，前后自差 %.4f —— 前后对不上就只当动作，不算闪烁）"
          % (geo["any_n"], geo["any_i"] + 1, geo["any_gap"]))
    for j, nm in enumerate(FEATS):
        col = m["feat"][:, j]
        print("    %-8s 最小 %.0f 最大 %.0f 中位 %.0f" % (nm, np.nanmin(col),
                                                          np.nanmax(col), np.nanmedian(col)))


def _pre_dry(m):
    print("== 抽帧前（只量数）")
    bg = m["bg_med"]
    print("  帧数 %d｜画幅 %dx%d｜背景 %s｜外圈底色 (%.0f,%.0f,%.0f)｜绿度基准 %.1f"
          % (len(m["fs"]), m["size"][0], m["size"][1], m["kind"], bg[0], bg[1], bg[2],
             m["gn_ref"]))
    print("  四边余量 %s｜角色高（剪影中位）%.0f px｜纯色占比中位 %.4f"
          % ("、".join("%s %.1f%%(%dpx)" % (k, m["marg"][k] * 100, m["marg_px"][k])
                       for k in ("上", "下", "左", "右")),
             m["char_h"], float(np.median(m["pur"]))))
    print("  四角被判成前景的占比 中位 %.1f%% 最大 %.1f%%｜前导坏帧 %d｜贴边帧 %d"
          % (m["flip_med"] * 100, m["flip_max"] * 100, m["bad_head"],
             sum(1 for t in m["touch"] if t)))


def main():
    ap = argparse.ArgumentParser(description="整帧素材验收闸门")
    ap.add_argument("seq", nargs="?", help="rig/seq/ 下的动作名（抽帧后）")
    ap.add_argument("--raw", help="ffmpeg 出来的原始帧目录（抽帧前）")
    ap.add_argument("--name", default="", help="绿幕登记表里用哪个名字")
    ap.add_argument("--no-gate", action="store_true", help="只量数不判定")
    ap.add_argument("--no-img", action="store_true", help="不出证据图")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return 0 if selftest() else 1
    if not (args.raw or args.seq):
        ap.print_help()
        return 2
    allok = True
    if args.raw:
        m = pre_metrics(args.raw)
        if args.no_gate:
            _pre_dry(m)
        else:
            r = []
            pre_gates(m, args.name, r)
            allok &= show(r)
            print("  登记表：%s" % ("rig/seq/_green_refs.json（本次绿度基准已写入）"
                                    if args.name else "--name 没给，绿度基准未登记"))
    if args.seq:
        sd = os.path.join(ROOT, "rig", "seq", args.seq)
        if not os.path.isdir(sd):
            raise SystemExit("没有这个序列目录：%s" % sd)
        m = post_metrics(sd)
        if args.no_gate:
            _post_dry(m)
        else:
            r = []
            post_gates(m, args.seq, r)
            allok &= show(r)
            if not args.no_img:
                evidence(args.seq, m)
    if args.no_gate:
        # ★ 这行必须和"判定通过"分开：--no-gate 时一条闸门都没跑，allok 一直是
        #   初始的 True，跟着下面那句打印就会输出"全过 OK —— 这批素材可以入库"。
        #   那是恒真判据（本项目反复踩的那类），而卡上第 3 节末尾让人**专门**用
        #   这条跑躺姿/被拎起的素材，等于让收货签字建立在一句假话上。
        print("\n量数模式（--no-gate）：上面**没有一条闸门被判定**，所以这不等于通过。"
              "轮廓基座变了的素材走这条，验收靠人眼 + 证据图。")
        return 0
    print("\n闸门：%s" % ("全过 OK —— 这批素材可以入库" if allok else "有 FAIL，不能入库"))
    return 0 if allok else 1


if __name__ == "__main__":
    sys.exit(main())
