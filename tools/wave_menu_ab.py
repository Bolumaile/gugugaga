# -*- coding: utf-8 -*-
"""菜单「挥手」该播哪一条 —— 骨骼 wave_loop vs 已入库的 97 帧视频序列，真机 180px 并排定格。

和 `tools/wave_ab.py` 的区别：那条比的是**未抠图的原始视频帧**（为了排除抠图质量
干扰，回答"动作本身是谁的锅"）；这里比的是**程序真会画出来的东西** —— 右侧走
`rig/seq/wave` 抠好图的 alpha、按 meta 的落点贴，所以浅色桌面那两行量到的边缘就是
用户真会看到的边缘。

出图布局（每格都是**满画幅方格**，一格都不裁角色）：
  行1 骨骼 深底 1×   行2 视频 深底 1×   行3 骨骼 浅底 1×   行4 视频 浅底 1×
  行5/6 起·峰·收 三格 2× 放大（NEAREST，只放大不重采样）

附带三条闸门：
  ① 骨骼行的剪影高必须 ≈ 真机 180 px（work_h 没传到底就整张作废）
  ② 同一时刻两行必须**有差异**（"两组逐字节相同"在本项目历来说明喂错了 pose）
  ③ 帧路径必须真的在走：视频行和骨骼静息行差出来的像素数要大到能当证据

用法：python tools/wave_menu_ab.py
"""
import os
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.rig import Rig, seq_frame_count                      # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine               # noqa: E402
from core import actions_skel as A                             # noqa: E402
from tools.rig_showcase import _font                           # noqa: E402

RIG_DIR = os.path.join(ROOT, "rig")
OUT = os.path.join(RIG_DIR, "_check", "_wave_menu_ab.png")
H = 180                      # 真机默认显示高度，一格都不许改
BG_DARK, BG_LIGHT = (30, 30, 34), (235, 235, 235)
FRACS = (0.06, 0.18, 0.32, 0.46, 0.60, 0.76, 0.94)
# 放大行取"起 / 峰 / 收"。0.36 是 wave_loop 里 arm_r.rot 到 -138° 的那一帧
# （关键帧表：0.22 抬起、0.36 峰、0.50 谷）—— 取 0.50 会正好抽到谷，把骨骼版
# 最该看的那一下比成"手没抬起来"，对两边都不公平。
ZOOM_FRACS = (0.10, 0.36, 0.94)
GAP, PAD = 8, 6


def timeline(rig, act, fracs):
    """按**该动作自身时长**的归一化进度取定格。

    两个动作时长差一倍多（wave_loop 1.9s / wave_video 4.34s），按绝对秒对齐会让
    视频版后半程全是"已经放下手"，比的是时长不是动作 —— 归一化进度才读得出
    "举起→挥→放下"各自走到哪一步。每格标自己的秒数 + 臂角（骨骼）/ 帧号（视频），
    好让"这一格抽到的是峰还是谷"能被复核，而不是让我嘴上说。
    """
    eng = SkelEngine(IdleDrive(H=H, seed=7))
    eng.play(act, force=True)
    shots, t = [], 0.0
    acc = 0.0
    want = [f * act.duration for f in fracs]
    got, dur = [], act.duration
    while t < dur - 1e-9:
        eng.step(1 / 60.0)
        acc += 1000.0 / 60.0
        if acc >= 30.0 - 1e-6:
            acc -= 30.0
            p = eng.nested()
            fr_, rot = p.get("__frame") or {}, float((p.get("arm_r") or {}).get("rot", 0.0))
            note = ("帧 %d" % fr_["idx"]) if "idx" in fr_ else ("臂 %+.0f°" % rot)
            shots.append((t, rig.render(p).copy(), rot, note))
            t += 30.0 / 1000.0
    picks = []
    for w in want:
        picks.append(min(range(len(shots)), key=lambda i: abs(shots[i][0] - w)))
        got.append((shots[picks[-1]][0], shots[picks[-1]][1], shots[picks[-1]][3]))
    return got, dur, [(round(shots[k][0], 2), round(shots[k][2], 1)) for k in picks]


def tile(img_rgba, bg):
    im = Image.new("RGB", img_rgba.size, bg)
    im.paste(img_rgba, (0, 0), img_rgba)
    return im


def strip(cells, bg, zoom, title, w, h, refs=()):
    """一行：标题条 + 若干满画幅方格。zoom>1 用 NEAREST，只是放大不重采样。"""
    cw, ch = int(w * zoom), int(h * zoom)
    bar = Image.new("RGB", (cw * len(cells) + GAP * (len(cells) - 1), 24), (16, 16, 20))
    d = ImageDraw.Draw(bar)
    d.text((6, 5), title, font=_font(14), fill=(255, 240, 120))
    row = Image.new("RGB", (bar.width, 24 + ch + 16), (12, 12, 15))
    row.paste(bar, (0, 0))
    dd = ImageDraw.Draw(row)
    for k, (t, im, note) in enumerate(cells):
        c = tile(im, bg)
        if zoom != 1:
            c = c.resize((cw, ch), Image.NEAREST)
        x = k * (cw + GAP)
        row.paste(c, (x, 24))
        for ry, txt, col in refs:
            yy = 24 + int(ry * zoom)
            for px in range(x, x + cw, 7):
                dd.line((px, yy, min(px + 3, x + cw), yy), fill=col)
            dd.text((x + cw - 58, yy - 15), txt, font=_font(12), fill=col)
        dd.text((x + 6, 24 + ch + 2), "t=%.2fs  %s" % (t, note),
                font=_font(12), fill=(200, 200, 210))
    return row


def sil_h(im):
    a = np.asarray(im)[..., 3]
    ys = np.nonzero(a.any(1))[0]
    return 0 if ys.size == 0 else int(ys.max() - ys.min() + 1)


def sil_rows(im):
    ys = np.nonzero(np.asarray(im)[..., 3].any(1))[0]
    return (int(ys.min()), int(ys.max())) if ys.size else (-1, -1)


def arm_only(rig, pose, keep="arm_r"):
    """只留一条骨骼、其余层 alpha 压 0 —— 量"这条鳍自己举到哪一行"。

    为什么不能用"有臂 vs 无臂"的差：鳍大部分时间叠在身体上，叠住的那部分两边
    alpha 都是 255，一相减就抵消了，量到的只是**露出轮廓以外**的那点边。

    ★ 隐藏名单必须取 `rig.parent`（全部 22 条骨骼），**不能遍历 pose 的键**：
      pose 里缺席的骨骼走的是 `c.get("alpha", 1.0)` 默认值 = 照样画出来。
      实测踩过：拿"引擎姿态去掉 ex_* 四个键"当对照组，那四片表情补丁（各 ~270 px）
      全冒出来，鳍面积从 344 px 被"量"成 958 px，看着像大角度把鳍渲染坏了。
    """
    p = {k: {"alpha": 0.0} for k in rig.parent}
    p[keep] = dict(pose.get(keep, {}))
    p[keep]["alpha"] = 1.0
    return rig.render(p)


def pose_at(act, t):
    eng = SkelEngine(IdleDrive(H=H, seed=7))
    eng.play(act, force=True)
    p = None
    for _ in range(max(1, int(round(t * 60)))):
        eng.step(1 / 60.0)
        p = eng.nested()
    return p


def peak_time(act):
    """扫一遍动作，找 arm_r.rot 绝对值最大的时刻 —— 峰值不靠我手挑。"""
    eng = SkelEngine(IdleDrive(H=H, seed=7))
    eng.play(act, force=True)
    best, bt = 0.0, 0.0
    t, n = 0.0, int(round(act.duration * 60))
    for _ in range(n):
        eng.step(1 / 60.0)
        t += 1 / 60.0
        r = abs(eng.pose.get("arm_r.rot", 0.0))
        if r > best:
            best, bt = r, t
    return bt, best


def main():
    n = seq_frame_count("wave", RIG_DIR)
    print("入库序列 rig/seq/wave：%d 帧" % n)

    # 一条 Rig 用到底：lazy_seqs=True 只登记名字，然后**只**显式装 wave。
    # 默认 lazy_seqs=False 会把 hop/expr_demo/typing_still 一起读进来，白等十几秒。
    rig = Rig(RIG_DIR, work_h=H, lazy_seqs=True)
    t0 = time.perf_counter()
    rig.load_seq("wave")
    load_s = time.perf_counter() - t0
    fr = rig.seqs["wave"]
    mb = sum(f.width * f.height * 4 for f in fr) / 1048576.0
    print("单独装载 wave：%d 帧 / 常驻 %.1f MB / 读图 %.2f s" % (len(fr), mb, load_s))
    if len(fr) != n:
        raise SystemExit("!! 装载帧数 %d ≠ meta 报的 %d，count 会越界绕回第 0 帧"
                         % (len(fr), n))

    skel, s_dur, s_rot = timeline(rig, A.wave_loop(), FRACS)
    seq, q_dur, q_rot = timeline(rig, A.wave_video(), FRACS)
    print("时长：骨骼 %.2fs / 视频 %.2fs" % (s_dur, q_dur))
    print("骨骼各格 arm_r.rot（度）：%s" % "  ".join("%.2fs %+.0f" % r for r in s_rot))

    # ---- 闸门① 绝对尺度：骨骼行剪影高必须是真机 180 px ----
    sh = sil_h(skel[3][1])
    if abs(sh - H) > 0.08 * H:
        raise SystemExit("!! 骨骼行角色高 %d px，不是真机 %d px —— work_h 没传到底，"
                         "这张图上的所有观感判断都要重算" % (sh, H))
    print("闸门① 骨骼行剪影高 %d px（真机 %d）OK" % (sh, H))

    # ---- 闸门② 对照组必须真的不同 ----
    a = np.asarray(skel[3][1]).astype(np.int16)
    b = np.asarray(seq[3][1]).astype(np.int16)
    dalpha = int((np.abs(a[..., 3] - b[..., 3]) > 32).sum())
    if dalpha == 0:
        raise SystemExit("!! 同一时刻骨骼版/视频版**逐字节相同** —— 帧路径根本没走，"
                         "这张图全是骨骼静息姿态。先查 pose 是不是扁平键。")
    print("闸门② 中段格子 alpha 差 %d px（画布 %d×%d 的 %.1f%%）OK"
          % (dalpha, rig.canvas_w, rig.canvas_h,
             100.0 * dalpha / (rig.canvas_w * rig.canvas_h)))

    # ---- 闸门③ 收尾必须落回垂手：首末格剪影高之差 ----
    d0 = abs(sil_h(seq[0][1]) - sil_h(seq[-1][1]))
    print("闸门③ 视频首格/末格剪影高差 %d px（>25 说明收尾没落回站姿）" % d0)

    # ---- 这条鳍到底举到哪一行（决定"读不读得出挥手"的那个数）----
    pt, pr = peak_time(A.wave_loop())
    rest = rig.render(pose_at(A.wave_loop(), 0.0))
    t0, b0 = sil_rows(rest)
    sh_row = int(rig.pivot["arm_r"][1] + rig.pad_t)     # 鳍的旋转中心 = 肩
    eye_row = int(rig.pivot["eye_l"][1] + rig.pad_t)    # "举手"该举到的那一档
    ao = np.asarray(arm_only(rig, pose_at(A.wave_loop(), pt)))[..., 3] > 32
    hid = np.asarray(rig.render({k: {"alpha": 0.0} for k in rig.parent}))
    if ao.sum() == 0 or (hid[..., 3] > 32).any():
        raise SystemExit("!! alpha=0 这个开关没生效（鳍 %d px／全隐藏后仍有 %d px）"
                         "—— 下面这两个数不作数" % (int(ao.sum()), int((hid[..., 3] > 32).sum())))
    fys = np.nonzero(ao.any(1))[0]
    v0 = np.asarray(rig.render({"__frame": {"seq": "wave", "idx": 0}}))[..., 3]
    v38 = np.asarray(rig.render({"__frame": {"seq": "wave", "idx": 38}}))[..., 3]
    mv = (v38.astype(np.int16) - v0.astype(np.int16)) > 32      # 只数"新露出来"的
    mys = np.nonzero(mv.any(1))[0]
    fin_top, mv_top = int(fys.min()), int(mys.min())
    # 上面两行话术默认"骨骼的鳍够不到眼线、视频的举手越过了眼线"。这个顺序一旦
    # 反过来（素材换过、pivot 挪过），结论也跟着反，所以把它当闸门而不是当成巧合。
    if not (fin_top > eye_row > mv_top):
        raise SystemExit("!! 参照顺序不对：鳍顶 y=%d / 眼线 y=%d / 视频露出顶 y=%d —— "
                         "'举没举过肩'的话术会反过来，先确认 pivot 和素材是不是变了"
                         % (fin_top, eye_row, mv_top))
    print("参照行：帽顶 y=%d / 眼线 y=%d / 肩线 y=%d / 脚底 y=%d（画布 %d 高）"
          % (t0, eye_row, sh_row, b0, rig.canvas_h))
    print("  骨骼峰值 -%.0f°：鳍单独渲染顶 y=%d —— 高出肩线 %d px，距眼线还差 %d px，鳍自己 %d px"
          % (pr, fin_top, sh_row - fin_top, fin_top - eye_row, int(ao.sum())))
    print("  视频帧38：新露出最高 y=%d —— 高出肩线 %d px，越过眼线 %d px，共 %d px"
          % (mv_top, sh_row - mv_top, eye_row - mv_top, int(mv.sum())))

    # ---- 出图 ----
    # 这里**不放**"逐帧头顶行"那种检查：成品帧的 box 按构造就是全序列剪影并集，
    # 每帧顶行当然都贴 0，量出来恒为 0，是"结构上不可能失败"的假闸门。
    # 帽球有没有被视频自己的画框削掉，归 `tools/seq_fit_check.py` 在**抽帧后、
    # 抠图前**的原始帧上量（见 README「AI 视频帧序列」那条闸门）。
    w, h = rig.canvas_w, rig.canvas_h
    rows = [
        strip(skel, BG_DARK, 1, "骨骼 wave_loop（启动打招呼现在播这条）  深底", w, h),
        strip(seq, BG_DARK, 1, "视频 rig/seq/wave %d 帧（菜单「挥手」现在播这条）  深底" % n, w, h),
        strip(skel, BG_LIGHT, 1, "骨骼 wave_loop  浅底", w, h),
        strip(seq, BG_LIGHT, 1, "视频 seq/wave  浅底（抠图边缘在这行看）", w, h),
    ]
    s_zoom, _, s_zrot = timeline(rig, A.wave_loop(), ZOOM_FRACS)
    q_zoom, _, _ = timeline(rig, A.wave_video(), ZOOM_FRACS)
    peak = max(range(len(s_rot)), key=lambda i: abs(s_rot[i][1]))
    if abs(s_zrot[1][1]) < abs(s_rot[peak][1]) - 1.0:
        raise SystemExit("!! 放大行中间那格的臂角 %.0f°，比整条动作的峰值 %.0f° 还小 —— "
                         "这一格抽到的是波谷，骨骼版被比屈了"
                         % (s_zrot[1][1], s_rot[peak][1]))
    print("放大行：骨骼 起 %+.0f° / 峰 %+.0f° / 收 %+.0f°（全动作峰值 %+.0f°）OK"
          % (s_zrot[0][1], s_zrot[1][1], s_zrot[2][1], s_rot[peak][1]))
    refs = ((sh_row, "肩线", (120, 215, 255)), (eye_row, "眼线", (255, 165, 80)))
    rows += [
        strip(s_zoom, BG_DARK, 2, "骨骼 2× 放大（起 / 峰 / 收）—— 虚线是肩线和眼线",
              w, h, refs),
        strip(q_zoom, BG_DARK, 2, "视频 2× 放大（起 / 峰 / 收）—— 同一对虚线", w, h, refs),
    ]
    width = max(r.width for r in rows)
    head = Image.new("RGB", (width, 78), (12, 12, 15))
    hd = ImageDraw.Draw(head)
    for k, line in enumerate((
            "菜单「挥手」二选一：真机 180 px，每格都是满画幅方格（一格都没裁角色）",
            "举到哪一行：骨骼峰值 -%.0f° 时鳍尖顶 y=%d —— 只比肩线高 %d px，还差 %d px 才到眼线"
            "  ／  视频帧38 新露出顶 y=%d（高出肩线 %d px，比眼线还高 %d px）"
            % (pr, fin_top, sh_row - fin_top, fin_top - eye_row,
               mv_top, sh_row - mv_top, eye_row - mv_top),
            "时长 %.2fs vs %.2fs；这条序列常驻 %.1f MB、单独读图 %.2fs（点菜单时若还没预热会卡这么久）"
            % (s_dur, q_dur, mb, load_s))):
        hd.text((8, 6 + k * 24), line, font=_font(16 if k else 17),
                fill=(255, 240, 120) if k == 1 else (215, 215, 225))
    sheet = Image.new("RGB", (width, head.height + sum(r.height for r in rows)
                              + PAD * (len(rows) + 2)), (12, 12, 15))
    y = PAD
    sheet.paste(head, (0, y))
    y += head.height + PAD
    for r in rows:
        sheet.paste(r, (0, y))
        y += r.height + PAD
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    sheet.save(OUT)
    print("-> %s  %dx%d" % (OUT, sheet.width, sheet.height))
    return 0


if __name__ == "__main__":
    sys.exit(main())
