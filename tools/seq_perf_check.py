# -*- coding: utf-8 -*-
"""帧序列渲染改版的回归 + 性能对照：新路径 vs 被替换掉的旧路径。

旧路径在这里**原样重建**（全画布预铺 + paste 混合），这样才能真正量出
"改之前多少毫秒"，而不是只报一个孤零零的新数字。
"""
import json
import gc
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
import os
import shutil
import sys
import tempfile
import time

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from core.rig import Rig, frame_key, decode_sequence           # noqa: E402

DT = 1 / 60.0


def old_blend(a, b, w):
    """被替换掉的旧实现：直通->预乘->lerp->除回，全程新建数组。"""
    if w <= 1e-3:
        return a
    if w >= 1.0 - 1e-3:
        return b
    aa = np.asarray(a, dtype=np.float32)
    bb = np.asarray(b, dtype=np.float32)
    aw = aa[..., 3:4] / 255.0
    bw = bb[..., 3:4] / 255.0
    out_rgb = aa[..., :3] * aw * (1 - w) + bb[..., :3] * bw * w
    out_a = (aa[..., 3] * (1 - w) + bb[..., 3] * w)[:, :, None]
    rgb = out_rgb / np.maximum(out_a, 1.0) * 255.0
    return Image.fromarray(
        np.clip(np.concatenate([rgb, out_a], 2), 0, 255).astype(np.uint8), "RGBA")


def old_frame(rig, name, i):
    """旧 load_seq 的单帧：预铺全画布，paste 带 mask => RGB 和 A 都被乘了一遍 alpha。"""
    crop = _src_frame(rig, name, i)
    px, py = rig._seq_meta[name]["pos"]
    cv = Image.new("RGBA", (rig.canvas_w, rig.canvas_h), (0, 0, 0, 0))
    cv.paste(crop, (px, py), crop)
    return cv


@lru_cache(maxsize=None)
def source_files(directory):
    return tuple(sorted((f for f in os.listdir(directory) if f.endswith('.png')), key=frame_key))


def _src_frame(rig, name, i):
    m = rig._seq_meta[name]
    bx, by, bw, bh = m["box"]
    nw, nh = m["disp"]
    d = m["dir"]
    fn = source_files(d)
    im = Image.open(os.path.join(d, fn[i])).convert("RGBA")
    return im.crop((bx, by, bx + bw, by + bh)).resize((nw, nh), Image.LANCZOS)


def build_old(rig, name):
    """旧 load_seq 的完整版：整个序列全部预铺全画布，用来量旧方案的常驻内存。"""
    # Only parallelize the untimed preparation. map preserves numeric order.
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(lambda i: old_frame(rig, name, i), range(len(rig.seqs[name]))))


def bench(f, n=20):
    f()
    t = time.perf_counter()
    for _ in range(n):
        f()
    return (time.perf_counter() - t) / n * 1000


def seq_frames(rig, name, i, frac):
    """走一遍真实渲染路径"""
    return rig.render({"__frame": {"seq": name, "idx": i + frac, "only": 1.0,
                                   "wrap": 1.0}})


def envelope_counts(images, outside):
    """Inspect the whole rendered canvas. Only the alpha plane crosses into NumPy."""
    bad = px = 0
    for image in images:
        alpha = np.asarray(image.getchannel('A'))
        assert alpha.shape == outside.shape, (alpha.shape, outside.shape)
        out = (alpha > 24) & outside
        if out.any():
            bad += 1
            px = max(px, int(out.sum()))
    return bad, px


def check_envelope_equivalence():
    # Cover the 24/25 boundary, an in-mask pixel, two leaks in a single frame,
    # and a leak on the last frame. Compare with the original RGBA predicate.
    outside = np.array([[True, True, False], [False, True, True]])
    images = []
    for row in ((24, 0, 255), (25, 255, 255), (0, 0, 0), (0, 25, 0)):
        image = Image.new('RGBA', (3, 2))
        image.putalpha(Image.fromarray(np.array([row, (255, 0, 24)], dtype=np.uint8)))
        images.append(image)
    counts = [int(((np.asarray(im)[..., 3] > 24) & outside).sum()) for im in images]
    assert counts == [0, 2, 0, 1]
    assert envelope_counts(images, outside) == (sum(n > 0 for n in counts), max(counts))
    assert envelope_counts(images, np.zeros_like(outside)) == (0, 0)


def measure_clip(rig, name, outside):
    """A single worker owns this size's Rig until the clip is complete."""
    meta = rig._seq_meta[name]
    frames = decode_sequence(meta)
    count = len(frames)
    assert count == meta['count'] > 0, (rig.h, name, count, meta['count'])
    size = sum(f.width * f.height * 4 for f in frames)
    rig.seqs[name] = frames
    coverage = None
    if outside is not None:
        coverage = envelope_counts(
            (seq_frames(rig, name, i, 0.0) for i in range(count)), outside)
    if name not in ('wave', 'hop'):
        rig.seqs[name] = None
    return count, size, coverage


def inspect_library(rigs, directory):
    # Scan the complete on-disk inventory, including clips not on the menu.
    # Reject silently missing clips before aggregating bytes and envelope checks.
    root = os.path.join(directory, "seq")
    names = sorted(n for n in os.listdir(root)
                   if os.path.isdir(os.path.join(root, n)) and not n.startswith("_"))
    for rig in rigs.values():
        assert sorted(rig.seqs) == names, (rig.h, set(names) ^ set(rig.seqs), rig._seq_errors)
    mask_rig = rigs[360]
    with Image.open(os.path.join(directory, "_mask_envelope.png")) as image:
        e = image.convert('L')
    outside = np.asarray(e.resize((mask_rig.canvas_w, mask_rig.canvas_h), Image.BILINEAR)) <= 127
    totals = dict.fromkeys(rigs, 0)
    leak = []
    started = time.perf_counter()
    print("\n窗口掩码包络覆盖检查（枚举 rig/seq/ 全部 %d 条，不看菜单）" % len(names))
    # Group by clip instead of size for disk locality. Still decode ALL frames
    # through the real loader at every size. Reuse the 360px decode for the
    # full-canvas render pass rather than reading the library a fifth time.
    with ThreadPoolExecutor(max_workers=len(rigs)) as pool:
        for name in names:
            jobs = {h: pool.submit(measure_clip, rig, name, outside if h == 360 else None)
                    for h, rig in rigs.items()}
            results = {h: job.result() for h, job in jobs.items()}
            cnt, _, (bad, px) = results[360]
            for h, (count, size, _) in results.items():
                assert cnt == count, (h, name, cnt, count)
                totals[h] += size
            print("  %-12s %3d 帧  越出包络 %d 帧%s" %
                  (name, cnt, bad, "" if not bad else "（最多 %d px/帧）" % px))
            if bad:
                leak.append(name)
    assert not leak, ("%s 的身体会被窗口 mask 切掉 —— 包络是旧的就该重算："
                      "python tools/mask_envelope.py --h 180 --dilate 6" % "、".join(leak))
    print("四档全帧解码及 360px 逐帧包络检查用时 %.2f 秒" % (time.perf_counter() - started))
    return totals


def benchmark_size(R, mem_new):
    H = R.h
    old = {n: build_old(R, n) for n in ("wave", "hop")}
    mem_old = sum(f.width * f.height * 4 for n in old for f in old[n]) / 1e6

    def old_path(i=40, fr=0.5):
        a, b = old["wave"][i], old["wave"][i + 1]
        cv = Image.new("RGBA", (R.canvas_w, R.canvas_h), (0, 0, 0, 0))
        cv.alpha_composite(old_blend(a, b, fr))
        return cv

    t_old = bench(old_path)
    t_new = bench(lambda: seq_frames(R, "wave", 40, 0.5))

    # 边缘亮度：旧路径 paste 把 RGB 乘了一遍 alpha => 半透明边缘偏暗一档。
    # 两边都取**最终渲染输出**裁回紧凑框，才是用户真正看到的东西；直接比 R.seqs
    # 里的存储帧在 H=900 会崩（那里存的是降采样帧，尺寸和 disp 不一致）。
    m = R._seq_meta["wave"]
    px, py = m["pos"]
    nw, nh = m["disp"]
    oa = np.asarray(old_frame(R, "wave", 40))[py:py + nh, px:px + nw].astype(np.float64)
    na = np.asarray(seq_frames(R, "wave", 40, 0.0))[py:py + nh, px:px + nw].astype(np.float64)
    rim = (na[..., 3] > 40) & (na[..., 3] < 215)
    ratio = oa[..., :3][rim].mean() / na[..., :3][rim].mean()
    aref = (na[..., 3][rim] / 255.0).mean()
    print("%-5d %-11s %-14s %-11s %-11s %.3f  (alpha/255 = %.3f)" %
          (H, "%dx%d" % (R.canvas_w, R.canvas_h),
           "%.0f / %.0f" % (mem_new, mem_old),
           "%.1f" % t_old, "%.1f" % t_new, ratio, aref))

    if H == 360:
        check_geometry(R, old['wave'])


def check_geometry(R, old_all):
    worst_lost = worst_gain = 0
    for i in range(0, len(old_all), 7):
        b = np.asarray(seq_frames(R, "wave", i, 0.0))[..., 3] > 24
        a = np.asarray(old_all[i])[..., 3] > 24
        worst_lost = max(worst_lost, int((b & ~a).sum()))
        worst_gain = max(worst_gain, int((a & ~b).sum()))
    print("\n旧路径丢掉的边缘像素 最多 %d px/帧，新路径丢回 %.0f px" % (worst_lost, worst_gain))
    print("  （丢的那些 alpha 全落在 25..79：paste 把 alpha 又乘了一次 alpha/255，"
          "低于阈值 24 就整块透明了）")
    assert worst_gain == 0, "新路径丢失了旧路径的可见像素"

# ---- 画幅无关的取景安全：造几条极端比例的序列，一条都不许被切 ----
# 覆盖"没有 fit_box"那条支路 —— 旧代码把 nh 直接钉成 self.h，素材一宽 px 就变负，
# 于是左右各被砍掉 |px| 像素。改完必须：px>=0、右边和底边都不越出画布。
def _fake_seq(root, name, w, h, fit=None):
    d = os.path.join(root, "rig", "seq", name)
    os.makedirs(d, exist_ok=True)
    Image.new("RGBA", (w, h), (0, 0, 0, 0)).save(os.path.join(d, "f_000.png"))
    meta = {"box": [0, 0, w, h], "fps": 24.0, "count": 1}
    if fit:
        meta["fit_box"] = fit
    with open(os.path.join(d, "meta.json"), "w") as f:
        json.dump(meta, f)


def check_framing(tmp):
    shutil.copytree(os.path.join(ROOT, "rig"), os.path.join(tmp, "rig"),
                    ignore=shutil.ignore_patterns("seq", "_check"))
    print("\n%-14s %-9s %-11s %-11s %s" % ("素材画幅", "有无fb", "旧落点", "旧会切", "现在"))
    for tag, w, h, fit in (("竖 1:2.0", 660, 1320, None), ("方 1:1", 1000, 1000, None),
                           ("横 2:1", 2400, 1200, None), ("横 3:1", 2400, 700, None),
                           ("横 2:1+fb", 2400, 1200, [0, 200, 1200, 1200])):
        _fake_seq(tmp, "probe", w, h, fit)
        P = Rig(os.path.join(tmp, "rig"), work_h=360, lazy_seqs=True)
        m = P._seq_meta["probe"]
        nw, nh = m["disp"]
        px, py = m["pos"]
        o_s = P.h / float(h)                       # 旧公式：内容高 -> 本体高，不缩比
        o_nw, o_nh = o_s * w, P.h
        o_px = (P.canvas_w - o_nw) / 2.0
        cut = max(0.0, -o_px, o_px + o_nw - P.canvas_w)
        ok = (px >= 0 and px + nw <= P.canvas_w and py >= 0
              and py + nh <= P.canvas_h)
        print("%-14s %-9s %-11s %-11s %dx%d@(%d,%d) %s" %
              (tag, "有" if fit else "无", "%.0fx%.0f" % (o_nw, o_nh),
               "切 %.0f px/侧" % cut if cut else "不切",
               nw, nh, px, py, "OK" if ok else "**仍然越界**"))
        assert ok, "%s 仍然会被裁掉" % tag


def main():
    check_envelope_equivalence()
    root = os.path.join(ROOT, 'rig')
    rigs = {h: Rig(root, work_h=h, lazy_seqs=True) for h in (180, 360, 560, 900)}
    totals = inspect_library(rigs, root)
    print("%-5s %-11s %-9s %-11s %-11s %s" %
          ("H", "画布", "序列常驻", "旧 ms/帧", "新 ms/帧", "旧边缘RGB/新（应=边缘alpha/255）"))
    for height, size in totals.items():
        benchmark_size(rigs.pop(height), size / 1e6)
        gc.collect()
    with tempfile.TemporaryDirectory() as tmp:
        check_framing(tmp)


if __name__ == '__main__':
    main()
