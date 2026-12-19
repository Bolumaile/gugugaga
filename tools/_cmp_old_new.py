# -*- coding: utf-8 -*-
"""把「旧版 gugugaga.py」和「新版 gugugaga_skel.py」各跑一次，抓真实窗口，并排成对比图。

目的：把"9:16 竖屏框到底来自哪一份代码"钉死成一张能看的证据。
全程只读 + 短暂启动，跑完立刻结束子进程。
"""
import os
import subprocess
import sys
import time
import ctypes
import ctypes.wintypes as wt

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
PYW = sys.executable
OUT = os.path.join(ROOT, "rig", "_check")

u = ctypes.windll.user32
EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)


def doro_windows():
    out = []
    def cb(h, l):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, b, n + 1)
                if b.value.strip().lower() == "doro":
                    r = wt.RECT()
                    u.GetWindowRect(h, ctypes.byref(r))
                    cls = ctypes.create_unicode_buffer(256)
                    u.GetClassNameW(h, cls, 256)
                    out.append((h, r.left, r.top, r.right - r.left,
                                r.bottom - r.top, cls.value))
        return True
    u.EnumWindows(EnumProc(cb), 0)
    return out


def grab():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QGuiApplication
    app = QApplication.instance() or QApplication(sys.argv)
    pm = QGuiApplication.primaryScreen().grabWindow(0)
    p = os.path.join(OUT, "_cmp_full.png")
    pm.save(p)
    return Image.open(p).convert("RGB")


def run_and_shoot(script, label, wait=6.0):
    before = {w[0] for w in doro_windows()}
    t0 = time.time()
    p = subprocess.Popen([PYW, script])
    # 轮询等窗口出现，记录启动耗时（新版要装 242 张帧序列 PNG，比旧版慢）
    ws, t_appear = [], None
    while time.time() - t0 < max(wait, 20.0):
        time.sleep(0.25)
        ws = [w for w in doro_windows() if w[0] not in before]
        if ws:
            t_appear = time.time() - t0
            break
    if not ws:
        p.terminate()
        print("[%s] %.1fs 内没找到窗口" % (label, wait))
        return None
    time.sleep(1.2)                     # 让它画完第一帧
    ws.sort(key=lambda w: -(w[3] * w[4]))
    h, x, y, ww, hh, cls = ws[0]
    scr = grab()
    x0, y0 = max(0, x - 30), max(0, y - 30)
    x1, y1 = min(scr.width, x + ww + 30), min(scr.height, y + hh + 30)
    crop = scr.crop((x0, y0, x1, y1))
    print("[%s] 窗口 %dx%d 比例 %.3f  class=%s  启动到窗口出现 %.1fs"
          % (label, ww, hh, ww / max(1, hh), cls, t_appear or -1))
    p.terminate()
    time.sleep(1.2)
    return crop, (ww, hh, ww / max(1, hh))


def main():
    old = run_and_shoot("gugugaga.py", "旧版 gugugaga.py")
    new = run_and_shoot("gugugaga_skel.py", "新版 gugugaga_skel.py", wait=6.0)

    tiles = []
    for item, name in ((old, "旧版 gugugaga.py（旧 exe 就是它）"),
                       (new, "新版 gugugaga_skel.py（骨骼版）")):
        if not item:
            continue
        crop, (ww, hh, ratio) = item
        tiles.append((crop, name, ww, hh, ratio))
    if not tiles:
        print("都没抓到")
        return 1

    H = max(t[0].height for t in tiles)
    pad = 16
    head = 34
    W = sum(t[0].width for t in tiles) + pad * (len(tiles) + 1)
    out = Image.new("RGB", (W, H + head + pad * 2), (24, 26, 34))
    d = ImageDraw.Draw(out)
    x = pad
    for crop, name, ww, hh, ratio in tiles:
        out.paste(crop, (x, head + pad))
        d.rectangle([x - 1, head + pad - 1, x + crop.width, head + pad + crop.height],
                    outline=(255, 90, 90) if ratio < 0.8 else (90, 220, 120), width=2)
        d.text((x, 8), "%s  %dx%d  比例 %.3f%s"
               % (name, ww, hh, ratio, "  <== 9:16 竖屏" if ratio < 0.8 else "  (1:1)"),
               fill=(255, 255, 255))
        x += crop.width + pad
    p = os.path.join(OUT, "_cmp_old_vs_new.png")
    out.save(p)
    print("saved", p, out.size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
