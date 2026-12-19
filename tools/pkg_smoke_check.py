# -*- coding: utf-8 -*-
"""打包版冒烟闸门（台账 #56）：把 dist 里那个 zip 当"别人下载到的那一份"跑一遍。

为什么要有这条：源码跑得好不代表打包跑得好。打包独有的四个坑
① 素材没进 `_internal/`（`--add-data` 漏一条）、② frozen 时路径解析错（`_app_root`）、
③ 配置/存档写进临时目录（设置存不住）、④ `GetAsyncKeyState` 那套键盘轮询在打包版里失效。
源码侧那几条闸门（`typing_state_check` / `*_wiring_check` / `hat_width_check` …）
一条都盖不到这四件事：它们都在**源码 + 开发环境**里跑，看不到 zip 里少了什么。

判据（全过才 rc=0）：
  1 解压后 `rig/`、`rig/seq/`、`assets/`、`_stack.json`、`_mask_envelope.png`、
    `idle_front_base.png` 都在，且关键几张**与仓库原件 md5 一致**（进包 ≠ 进对内容）
  2 序列帧文件数 > 200（防只收了目录没收帧）
  3 起 exe 后 12 秒仍存活，且没落下 `咕咕嘎嘎_error.log`
  4 找得到她的窗口，而且**那个窗口归我起的这个进程号**（台账 #70①）。
     早先只按标题"咕咕嘎嘎"找：你那份源码版开着，闸门量的就是你的窗口（宽 248），
     把它自己起的打包版（宽 414）当没发生 ⇒ 5 条连红，你中途关掉它还能崩。
  5 **frozen 路径解析**：启动前往 exe 旁边放一份 `height: 300` 的配置，
     她真变大 ⇒ 证明 `CONFIG_PATH` 在打包版里指向 exe 目录（不是 `_internal/`、不是 cwd）。
     存档那条等价但没法当判据：`state.save()` 有 45 秒限流，等多久都不确定。
  6 键盘那条**不比"像素差了多少"，比"她画面上是哪张图"**：把截图裁成内容盒、压成
     40 段行宽剖面（形状签名，与缩放/颜色无关）。"她掏出键盘了"= `kb_hit()` 三条同时成立：
       ① `m = 距打字 − 距待机 < -0.015`  ② 距打字 < 距**全库其余 348 帧**的最近距离
       ③ 距打字 < 0.050（绝对上限，光"比待机像"不算像）
     ★ 为什么光看 m 不够（台账 #70③）：`m` 的真实语义是"她看着不像待机"。实测素材里
       `sit_down` 7/31、`hop` 10/121、`sleep_down` 8/16、`doze_loop` 3/3 帧都满足旧的
       `m < -0.015` ⇒ #62 把 `sit_down` 挂进自主动作池之后，她自己坐下就能让这条判据
       变绿，**根本没敲键盘**（绿在错的原因上比红更糟）。
       改完之后：真截图四张（待机 / 挥手中间 / 陪打字 / 停手后）只有陪打字那张过，
       而它自己的余量是 距打字 0.0314 vs 次近 0.0444。
     ★ "她在待机"**不能**用同一把最近邻：01_待机A（真待机截图）最近邻是 `hop/f_40`
       0.0449，比它距待机底图 0.0650 还近（蹦跳序列大一号，已知问题 #45）。
       所以 `in_idle` 只判"轮廓接近待机底图 + 身上没键盘"。
     ★ 为什么不用全局像素差：待机本身是会动的（启动挥手余波 / 眨眼 / 自言自语），
       实测两张相隔 1.6 秒的**待机**差 12.9 %，而"掏出键盘"才 20.1 % —— 分不开。
       2026-09-30 这条就是这么红的。
  7 待机取证要**成对**（台账 #70②）：`idle_pair()` 拍到"相隔 1.6 秒两张都判成待机、
     且字节不同"才算，超时才红。单次快照 + `sleep(1.6)` 不行 —— #62 之后她 24~48 秒
     自己演一轮，启动那声招呼（挥手）也可能正好落在这 1.6 秒里（2026-10-06 红的那张
     `02_待机B.png` 就是挥手抬到顶的中间帧）。
  8 抓取通道本身也要防骗：PrintWindow 对某些 GPU 合成的窗口会返回**纯黑**，
     两帧逐字节相同说明文件没落进去（上一版就因此"站定"过）。所以另判"她真的被拍到了"
     （非黑占比 > 3 %），而字节相同的那些对在 `idle_pair()` 里不算取证成功。

跑法（要 Pillow + numpy，用项目环境）：
    python tools/pkg_smoke_check.py            # 只要判定
    python tools/pkg_smoke_check.py --shots    # 顺便把她的截图留档
    python tools/pkg_smoke_selfcheck.py        # 上面 ①②③ 三道关自己的离线自检

★ 这条闸门**会真的把她放到你桌面上**（几秒后自己关掉），别在演示或录屏中途跑。
  截图级别：真机窗口像素（PrintWindow），不是离屏渲染。
"""
import ctypes
import ctypes.wintypes as wt
import glob
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
import argparse
import uuid
from pathlib import Path
from collections import deque, namedtuple
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT)
from core.native_capture import capture_window
from core.sequence_pack import frame_reader
from process_control import owned_process_ids, terminate_owned_tree
ZIP = os.path.join(ROOT, "dist", "gugugaga-desktop-pet-win64.zip")
DST = os.path.join(os.environ.get("TEMP", ROOT), "pkg_smoke")
PKG = os.path.join(DST, "gugugaga")
EXE = os.path.join(PKG, "gugugaga.exe")
INTERNAL = os.path.join(PKG, "_internal")
SHOT = os.path.join(ROOT, "rig", "_check", "pkg56")
TITLE = "咕咕嘎嘎"
IDLE_REF = os.path.join(ROOT, "rig", "idle_front_base.png")
TYPING_REF = os.path.join(ROOT, "rig", "seq", "typing_still", "f_*.png")
SEQ_GLOB = os.path.join(ROOT, "rig", "seq", "*", "f_*.png")
TYPING_DIR = "typing_still"
PROF_BINS = 40       # 行宽剖面的段数
SIG_W = 96           # 签名归一化后的宽度
M_IDLE = -0.005      # m > 这个 = 她身上没有键盘
M_TYPING = -0.015    # m < 这个 = 她**不像**待机（判据 6 的①，单独用会骗人）
D_TYP_MAX = 0.050    # 距打字的绝对上限：真机陪打字 0.0314，素材里最像键盘的别帧 0.0536
IDLE_MAX = 0.070     # 距待机底图的绝对上限：站定得不像待机也算没站定（实测待机 0.043~0.065）
BODY_MIN = 0.03      # 非黑像素占窗口比例下限（PrintWindow 返回纯黑 = 抓取失败）

Res = namedtuple("Res", "d_idle d_typ d_rest m frac top")

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
for function,args,result in (
    (user32.IsWindowVisible,[wt.HWND],wt.BOOL),
    (user32.GetWindowTextLengthW,[wt.HWND],ctypes.c_int),
    (user32.GetWindowTextW,[wt.HWND,wt.LPWSTR,ctypes.c_int],ctypes.c_int),
    (user32.GetWindowThreadProcessId,[wt.HWND,ctypes.POINTER(wt.DWORD)],wt.DWORD),
    (user32.GetWindowRect,[wt.HWND,ctypes.POINTER(wt.RECT)],wt.BOOL),
    (user32.PostMessageW,[wt.HWND,wt.UINT,wt.WPARAM,wt.LPARAM],wt.BOOL)):
    function.argtypes=args;function.restype=result
VK_F13 = 0x7C          # 在 watcher 的 TRACKED_VKS 里，但没有任何正常程序会理它
KEYUP = 0x0002
EXTENDED = 0x0001


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.wintypes.DWORD),
                ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", ctypes.wintypes.WORD),
                ("biBitCount", ctypes.wintypes.WORD),
                ("biCompression", ctypes.wintypes.DWORD),
                ("biSizeImage", ctypes.wintypes.DWORD),
                ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", ctypes.wintypes.DWORD),
                ("biClrImportant", ctypes.wintypes.DWORD)]


def print_window(hwnd, w, h):
    """把某个窗口的像素问出来（PrintWindow + 32 位 DIB），返回 PIL RGBA 图。"""
    hdc = user32.GetDC(0)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth, bmi.biHeight = w, -h          # 负高度 = 自上而下
    bmi.biPlanes, bmi.biBitCount, bmi.biCompression = 1, 32, 0
    bits = ctypes.c_void_p()
    bmp = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), 0,
                                 ctypes.byref(bits), None, 0)
    old = gdi32.SelectObject(mem, bmp)
    user32.PrintWindow(hwnd, mem, 0x0002)      # PW_RENDERFULLCONTENT
    buf = ctypes.create_string_buffer(w * h * 4)
    ctypes.memmove(buf, bits, w * h * 4)
    gdi32.SelectObject(mem, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(0, hdc)
    return Image.frombytes("RGBA", (w, h), buf.raw, "raw", "BGRA", 0, 1)

fails = []


class LostWindow(Exception):
    """拍到一半我起的那份她没了（崩了 / 被关）：和"判据红"是两件事，单独说。"""


def ck(cond, msg):
    print("%-6s %s" % ("PASS" if cond else "!!FAIL", msg))
    if not cond:
        fails.append(msg)


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def win_pid(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def her_windows(pids=None):
    """桌面上一切标题叫"咕咕嘎嘎"的可见窗口；`pids` 给了就只认这些进程号名下的。

    ★ 必须带 `pids`（台账 #70①）：这台机器上可以同时有**两份**她 —— 你自己开着源码版、
      闸门又起了一份打包版，标题一模一样。不带过滤就是拿她的窗口当我的窗口量，
      红五条还查不出原因（2026-10-06 实测：打包版宽 414，你那份宽 248）。
    """
    want = None if pids is None else ({pids} if isinstance(pids, int) else set(pids))
    out = []
    Proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def cb(hwnd, _l):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if not n:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        if buf.value == TITLE:
            pid = win_pid(hwnd)
            r = wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            out.append((hwnd, r.left, r.top, r.right - r.left, r.bottom - r.top, pid))
        return True

    user32.EnumWindows(Proc(cb), 0)
    return [w for w in out if want is None or w[5] in want]


def body_window(pids=None):
    """她**身体**那个窗口（不是台词气泡）：边长 >100 的那一个。"""
    for w in her_windows(pids):
        if w[3] > 100 and w[4] > 100:
            return w
    return None


def solid_mask(arr):
    """她占哪些像素。素材带 alpha（按 alpha 算），PrintWindow 截图不带（按非黑算）。"""
    alpha = arr[..., 3]
    if (alpha < 250).any():
        return alpha > 8
    return arr[..., :3].max(axis=2) > 24


def profile(im):
    """形状签名：裁到内容盒 → 压到 SIG_W 宽 → 纵向等分 PROF_BINS 段，每段算行宽占比。

    为什么用形状而不是颜色：键盘那三张定格和待机底图**差在轮廓**（两只翅膀往前伸、
    中间多一块横板），颜色判据（"冷白长条"）实测在所有素材上都饱和成 160~199，分不开。
    裁内容盒 + 归一化宽度 ⇒ 和窗口大小、height 配置、DPI 都无关。
    """
    rgba = im if im.mode == 'RGBA' else im.convert('RGBA')
    alpha = rgba.getchannel('A')
    counts = alpha.histogram()
    if any(counts[:250]):
        # Identical alpha > 8 predicate, without two full-frame coordinate arrays.
        if sum(counts[9:]) < 50:
            return None
        box = alpha.point([0]*9 + [255]*247).getbbox()
    else:
        # Opaque screenshots use the RGB threshold, not an all-white alpha mask.
        ys, xs = np.nonzero(solid_mask(np.asarray(rgba)))
        if len(ys) < 50:
            return None
        box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    crop = rgba.crop(box)
    w, h = crop.size
    small = crop.resize((SIG_W, max(PROF_BINS, int(round(SIG_W * h / w)))),
                        Image.LANCZOS)
    s = solid_mask(np.asarray(small).astype(np.int16))
    rows = s.sum(axis=1).astype(float) / SIG_W
    n = rows.size
    return np.array([rows[int(i * n / PROF_BINS):max(int((i + 1) * n / PROF_BINS),
                                                     int(i * n / PROF_BINS) + 1)].mean()
                     for i in range(PROF_BINS)])


def _png_profile(data):
    with Image.open(io.BytesIO(data)) as im:
        return profile(im)


def _clip_profiles(folder, paths, workers):
    # Numeric order matches the on-disk archive. Read serially and let only
    # the CPU work overlap. Bound both queued bytes and decoded frames.
    paths.sort(key=lambda path: int(path.stem[2:]))
    pending = deque()
    with frame_reader(folder, paths) as read:
        for path in paths:
            pending.append((path.stem, workers.submit(_png_profile, read(path))))
            if len(pending) >= 8:
                label, result = pending.popleft()
                yield label, result.result()
        for label, result in pending:
            yield label, result.result()


def load_refs():
    """参考签名从**仓库**取（判据 1 已经证明包内素材与仓库 md5 一致）。

    返回 `(待机底图, [打字定格...], [(名字, 签名), ...全库其余帧])`，没装好返回 None。
    第三件是台账 #70③ 补的：光有"像不像键盘 vs 像不像待机"分不出"她掏键盘"和
    "她在坐下 / 蹦跳 / 趴下睡"，得让她跟**整库**比。每帧建立一次签名。
    """
    idle = _png_profile(Path(IDLE_REF).read_bytes())
    typ = [_png_profile(Path(p).read_bytes()) for p in sorted(glob.glob(TYPING_REF))]
    typ = [t for t in typ if t is not None]
    if idle is None or not typ:
        return None
    rest = [("idle_front_base", idle)]
    groups = {}
    for filename in sorted(glob.glob(SEQ_GLOB)):
        path = Path(filename)
        if path.parent.name != TYPING_DIR:
            groups.setdefault(path.parent, []).append(path)
    with ThreadPoolExecutor(max_workers=4) as workers:
        for folder, paths in groups.items():
            # Restore the original lexical order for the nearest-neighbour labels.
            for label, sig in sorted(_clip_profiles(folder, paths, workers)):
                if sig is not None:
                    rest.append((folder.name + '/' + label, sig))
    return idle, typ, rest


def _dist(a, b):
    return float(np.abs(a - b).mean())


def match(im, refs):
    """返回 `Res(距待机, 距打字, 距全库其余最近, m = 距打字 − 距待机, 非黑占比, 最近邻前三)`。

    什么都没拍到（她没在窗口里 / PrintWindow 返回纯黑）时给一个"哪儿都不像"的哨兵，
    并且非黑占比 = 0 ⇒ 由 BODY_MIN 那条判据红掉，而不是被 m 蒙混过去。
    `top` 只用来把话说明白：判据红的时候要说得出"画面上到底是哪张图"，
    2026-10-06 那条"还在待机"只有距离没有名字，害我另写了一个探针才看清是挥手。
    """
    idle, typ, rest = refs
    p = profile(im)
    a = np.asarray(im.convert("RGB")).astype(np.int16)
    frac = float((a.max(axis=2) > 24).mean())
    if p is None:
        return Res(9.0, 9.0, 9.0, 0.0, frac, ())
    d_idle = _dist(idle, p)
    d_typ = min(_dist(t, p) for t in typ)
    pairs = sorted((_dist(q, p), n) for n, q in rest)
    return Res(d_idle, d_typ, pairs[0][0], d_typ - d_idle, frac, pairs[:3])


def kb_hit(d_typ, d_rest, d_idle, frac):
    """判据 6 的"她掏出键盘了"：三条同时成立才算（台账 #70③）。

    旧的只看 `m = 距打字 − 距待机 < M_TYPING`，真实语义是"她看着不像待机"——
    坐下 / 蹦跳 / 趴下睡 / 打盹都能满足它。②把她跟整库比，③要求她**真的**离
    打字定格近（不只是离待机远）。
    """
    return (frac > BODY_MIN and d_typ - d_idle < M_TYPING
            and d_typ < d_rest and d_typ < D_TYP_MAX)


def in_idle(r):
    return r.frac > BODY_MIN and r.d_idle < IDLE_MAX and r.m > M_IDLE


def at_kb(r):
    return kb_hit(r.d_typ, r.d_rest, r.d_idle, r.frac)


def who(r):
    """给判定结果配一句"画面上最像哪三张"，红了不用再开探针。"""
    return " ".join("%s %.4f" % (n, d) for d, n in r.top) or "什么都没拍到"


def say(tag, r):
    print("     %-10s 距待机 %.4f  距键盘 %.4f  距别的 %.4f  m=%+.4f  最近邻 %s"
          % (tag, r.d_idle, r.d_typ, r.d_rest, r.m, who(r)))
    return r


def idle_pair(shot, timeout=60.0, gap=1.6, pause=0.4,
              clock=time.time, nap=time.sleep):
    """等一对"相隔 `gap` 秒、两张都判成待机、且字节不同"的截图。

    `shot()` → `(PIL 图, Res)`。返回 `(A, B, 用了多少秒, 因字节相同作废了几对)`；
    等不到就 A/B 为 None。

    ★ 为什么必须成对（台账 #70②）：单次快照 + `sleep(gap)` 再拍一张，把"这张不像待机"
      当成了"她不在待机"。#62 之后她 24~48 秒自己演一轮动作池，启动那声招呼（挥手）
      也可能正好落在 `gap` 里 —— 拍到动作帧就该**接着等**，不是下结论。
    ★ 字节相同的那对不算取证成功：那是上一版被 PIL 占着同一个文件名、
      第二张根本没落进去的形状（判据 8）。真死在抓取通道上就表现为"试了很多对、
      全都字节相同"，超时红，消息里说得出原因。
    """
    t0 = clock()
    stale = 0
    while clock() - t0 < timeout:
        a = shot()
        if not in_idle(a[1]):
            nap(pause)
            continue
        nap(gap)
        b = shot()
        if in_idle(b[1]):
            if b[0].tobytes() != a[0].tobytes():
                return a, b, clock() - t0, stale
            stale += 1
    return None, None, clock() - t0, stale


def main():
    global ZIP,DST,PKG,EXE,INTERNAL,SHOT
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--shots',action='store_true')
    parser.add_argument('--zip',type=Path,default=Path(ZIP))
    parser.add_argument('--output',type=Path)
    parser.add_argument('--mode',choices=['user','portable','migration'],default='user')
    args=parser.parse_args();shots=args.shots
    ZIP=str(args.zip.resolve())
    evidence=(args.output or Path(ROOT)/'rig/_check/p1'/('pkg-smoke-'+uuid.uuid4().hex[:8])).resolve()
    evidence.mkdir(parents=True,exist_ok=True)
    DST=str(Path(ROOT)/'tools/_scratch'/('pkg-smoke-'+uuid.uuid4().hex[:8]));PKG=os.path.join(DST,'gugugaga')
    EXE=os.path.join(PKG,'gugugaga.exe');INTERNAL=os.path.join(PKG,'_internal');SHOT=str(evidence/'shots')
    if not os.path.exists(ZIP):
        print("!! zip 不在：%s（先跑 build.py）" % ZIP)
        return 2
    os.makedirs(DST)

    t0 = time.time()
    with zipfile.ZipFile(ZIP) as z:
        z.extractall(DST)
    print("解压 %.1f 秒 → %s" % (time.time() - t0, DST))
    ck("README.txt" in os.listdir(DST), "zip 根目录有给下载者看的那一页 README.txt")
    ck(os.path.isdir(PKG), "解压出来是一个文件夹 gugugaga/，不是一地文件")

    for need in ("rig", os.path.join("rig", "seq"), "assets",
                 os.path.join("rig", "_stack.json"),
                 os.path.join("rig", "_mask_envelope.png"),
                 os.path.join("rig", "idle_front_base.png")):
        ck(os.path.exists(os.path.join(INTERNAL, need)),
           "包内有 %s" % need.replace("\\", "/"))
    for same in ("rig/_mask_envelope.png", "rig/_mask_envelope.json",
                 "rig/idle_front_base.png", "rig/idle_front.json", "rig/_stack.json", "assets/front.png"):
        a = os.path.join(ROOT, *same.split("/"))
        b = os.path.join(INTERNAL, *same.split("/"))
        ck(os.path.exists(b) and md5(a) == md5(b), "内容与仓库一致：%s" % same)
    seq_dir = os.path.join(INTERNAL, "rig", "seq")
    n_seq = sum(len(f) for _, _, f in os.walk(seq_dir))
    ck(n_seq > 200, "序列帧文件数 %d（>200 才算真收了帧，不是只收目录）" % n_seq)

    manifest_path=Path(INTERNAL)/'build-manifest.json'
    ck(manifest_path.is_file(),'包内有可核对源码/资源的构建清单')
    if not manifest_path.is_file():return 1
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    mismatches=[name for name,digest in manifest['files'].items()
                if not (Path(ROOT)/name).is_file() or hashlib.sha256((Path(ROOT)/name).read_bytes()).hexdigest()!=digest]
    ck(not mismatches,'构建清单与当前源码/资源SHA-256一致：'+str(mismatches))

    env=dict(os.environ)
    env.pop('GUGUGAGA_RUNTIME_DIR',None);env.pop('GUGUGAGA_DATA_DIR',None);env.pop('QT_QPA_PLATFORM',None)
    env['LOCALAPPDATA']=str(evidence/'localappdata')
    data=Path(PKG) if args.mode=='portable' else Path(env['LOCALAPPDATA'])/'Gugugaga'
    if args.mode=='portable':(Path(PKG)/'portable.flag').touch()
    data.mkdir(parents=True,exist_ok=True)
    err = str(data/(TITLE + "_error.log"))
    # 探针：exe 旁边放一份"把她放大到 300"的配置。她真变大 == 打包版在 exe 目录
    # 读配置（_app_root/CONFIG_PATH 的 frozen 分支对了）。放 _internal/ 里那份不算。
    cfg = str(data/(TITLE + "_skel_config.json"))
    probe_cfg=str(Path(PKG)/(TITLE+'_skel_config.json')) if args.mode=='migration' else cfg
    with open(probe_cfg, "w", encoding="utf-8") as f:
        json.dump({"height": 300}, f)
    legacy_state=None;legacy_digest=None
    if args.mode=='migration':
        legacy_state=Path(PKG)/(TITLE+'_state.json')
        legacy_state.write_text(json.dumps(dict(ver=1,ts=time.time(),last_interaction=time.time(),
                                                mood=62,energy=70,affection=55)),encoding='utf-8')
        legacy_digest=hashlib.sha256(legacy_state.read_bytes()).hexdigest()
    print("\n启动 %s（模式%s，在隔离数据目录放height=300探针）" % (EXE,args.mode))
    t0 = time.time()
    proc = subprocess.Popen([EXE], cwd=PKG,env=env)
    try:
        while time.time() - t0 < 12:
            time.sleep(0.5)
            if os.path.exists(err):
                print(open(err, encoding="utf-8", errors="replace").read()[:1200])
                ck(False, "启动后落了错误日志（上面是前 1200 字）")
                return 1
            if proc.poll() is not None:
                ck(False, "进程退出，退出码 %s" % proc.returncode)
                return 1
        ck(True, "跑了 %.1f 秒仍存活" % (time.time() - t0))

        pids = owned_process_ids(proc.pid)
        body = body_window(pids)
        ck(body is not None,
           "找得到**我起的这个进程**（pid=%s）名下的她的窗口：%s" % (proc.pid, body))
        if body is None:
            print("     桌面上标题相同但归别人名下的窗口：%s" % (her_windows(),))
        else:
            print("     她的窗口：hwnd=%s 宽 %d 高 %d 进程 %s"
                  % (body[0], body[3], body[4], body[5]))
            ck(body[3] > 300,
               "她按探针配置放大了（窗口宽 %d，默认 180 高时是 245）"
               " ⇒ 打包版从当前%s数据目录读配置" % (body[3],args.mode))
        ck(not os.path.exists(os.path.join(INTERNAL, TITLE + "_skel_config.json"))
           and not os.path.exists(os.path.join(INTERNAL, TITLE + "_state.json")),
           "`_internal/` 里没有配置和存档（没写进只读资源区）")

        if body is None:
            return 1
        # Different data locations and entrypoints must never create another pet.
        for label,command in (
            ('same exe',[EXE]),
            ('current source',[sys.executable,str(Path(ROOT)/'gugugaga_skel.py')]),
            ('legacy source',[sys.executable,str(Path(ROOT)/'gugugaga.py')])):
            duplicate=subprocess.Popen(command,cwd=ROOT,env=env)
            seen=False;deadline=time.monotonic()+10
            try:
                while duplicate.poll() is None and time.monotonic()<deadline:
                    seen=seen or body_window(owned_process_ids(duplicate.pid)) is not None
                    time.sleep(.05)
                ck(not seen and duplicate.poll()==0,'重复启动被阻止且快速退出：'+label)
                ck(proc.poll() is None and body_window(pids) is not None,'原实例仍正常：'+label)
            finally:
                if duplicate.poll() is None:terminate_owned_tree(duplicate)
        tmpdir = os.path.join(DST, "_shots")
        os.makedirs(tmpdir, exist_ok=True)
        if shots:
            os.makedirs(SHOT, exist_ok=True)

        _seq = [0]
        refs = load_refs()
        n = (len(refs[1]), len(refs[2])) if refs else (0, 0)
        ck(refs is not None and len(refs[2]) >= 200,
           "参考签名装好了（待机底图 + %d 张 typing_still 定格 + 全库其余 %d 帧，"
           "其余那条要 >200 才说明序列真读进了闸门）" % n)
        if refs is None:
            return 1

        def grab(tag):
            """问窗口自己要像素（PrintWindow），**不是**抓整屏再裁。

            踩过的坑：抓整屏时她那点透明区会把桌面拍进来，桌面一动
            （放视频 / 滚页面）两张图的差全是背景差 —— 实测噪声 43.9 %。
            PrintWindow 拿到的背景是纯黑，拍到的只有她。
            每次写不同的文件名：复用同一个路径时上一张还被 PIL 占着，
            新的一张落不进去 ⇒ "两张一模一样"，站定判据被骗过。
            """
            _seq[0] += 1
            w = body_window(pids)
            if w is None:
                raise LostWindow("pid=%s 的窗口没了（进程还在吗：%s）"
                                 % (proc.pid, proc.poll() is None))
            hwnd, _l, _t, ww, hh, _pid = w
            im = capture_window(hwnd,_pid)
            if shots:
                im.save(os.path.join(tmpdir, "%03d_%s.png" % (_seq[0], tag)))
            return im

        def keep(tag, im):
            if shots:
                im.save(os.path.join(SHOT, tag + ".png"))

        last = [None]

        def shot(tag):
            im = grab(tag)
            r = match(im, refs)
            last[0] = (im, r)
            return im, r

        def idle_baseline(where, tag_a, tag_b, timeout=90.0):
            """等一对相隔 1.6 秒的待机截图，红就红在消息里说清"最后一张是什么"。"""
            a, b, secs, stale = idle_pair(lambda: shot("_settle"), timeout=timeout)
            tail = ""
            if last[0] is not None:
                r = last[0][1]
                tail = "；最后一张 距待机 %.4f / 距打字 %.4f / 非黑 %.1f %% / 最近邻 %s" % (
                    r.d_idle, r.d_typ, 100 * r.frac, who(r))
            ck(a is not None,
               "%s：等到过一对相隔 1.6 秒的待机截图（%.1f 秒内试到，%d 对因两张字节"
               "相同作废%s）" % (where, secs, stale, tail))
            if a is None:
                return None
            keep(tag_a, a[0])
            keep(tag_b, b[0])
            say(tag_a, a[1])
            say(tag_b, b[1])
            return a, b, secs, stale

        def burst():
            """连敲 8 下 F13，每下按住 90 毫秒 —— 真人按键就这个长度。

            上一版只按 30 毫秒，正好卡在"她 16 毫秒一跳、但一跳要画十几毫秒"的
            采样余量上：六下只被数到两三次，够不上 watcher 的 `min_keys=3` ⇒ 进不了场。
            实测红过一次（那张"陪打字"其实是你闭着眼站着的待机）。
            """
            for _ in range(8):
                user32.keybd_event(VK_F13, 0x64, EXTENDED, 0)
                time.sleep(0.09)
                user32.keybd_event(VK_F13, 0x64, EXTENDED | KEYUP, 0)
                time.sleep(0.11)

        try:
            base = idle_baseline("起手", "01_待机A", "02_待机B")
            if base is None:
                return 1

            print("连敲 8 下 F13（别的程序不会理它，watcher 认）...")
            b1 = rc = None
            for attempt in (1, 2):
                burst()
                t0 = time.time()
                while time.time() - t0 < 3.0:      # 条件等待，不猜她几秒后才换姿势
                    b1 = grab("03_陪打字")
                    rc = match(b1, refs)
                    if at_kb(rc):
                        break
                    time.sleep(0.25)
                if at_kb(rc):
                    break
                print("   第 %d 轮没让她进场（m=%+.4f，最近邻 %s），再敲一轮"
                      % (attempt, rc.m, who(rc)))
            keep("03_陪打字", b1)
            say("陪打字", rc)
            ck(at_kb(rc), "她掏出键盘了：距打字 %.4f（< %.3f 才算像）且比全库其余帧都近"
               " ⇒ 键盘轮询在打包版里工作" % (rc.d_typ, D_TYP_MAX))

            print("停手 4 秒...")
            time.sleep(4.0)
            if idle_baseline("停手后", "04_停手A", "05_停手B", timeout=60.0) is None:
                return 1
        except LostWindow as e:
            ck(False, "拍到一半她的窗口没了：%s" % e)
            return 1
        if shots:
            print("截图留档在 %s" % SHOT)
        # A polite window close must flush both data files and stop owned workers.
        ck(bool(user32.PostMessageW(body[0],0x0010,0,0)),'发送关闭窗口请求')
        try:
            proc.wait(timeout=15)
            ck(proc.returncode==0,'关闭后正常退出，退出码为0')
        except subprocess.TimeoutExpired:
            ck(False,'关闭后15秒内未退出')
        ck((data/(TITLE+'_state.json')).is_file(),'相处状态保存到当前数据目录')
        saved=json.loads(Path(cfg).read_text(encoding='utf-8'))
        ck(saved.get('height')==300,'退出后尺寸偏好仍为300')
        state_before=json.loads((data/(TITLE+'_state.json')).read_text(encoding='utf-8'))
        if args.mode=='migration':
            ck(hashlib.sha256(legacy_state.read_bytes()).hexdigest()==legacy_digest,'迁移保留旧存档原件')
            ck(state_before['affection']>50,'旧好感值迁移后未重置')
            ck(Path(cfg).is_file(),'旧配置已复制到新的用户数据目录')
        if proc.poll() is not None:
            proc=subprocess.Popen([EXE],cwd=PKG,env=env)
            time.sleep(3)
            restarted=body_window(owned_process_ids(proc.pid))
            ck(restarted is not None and restarted[3]>300,'重启仍按保存的尺寸显示')
            if restarted is not None:
                user32.PostMessageW(restarted[0],0x0010,0,0)
                try:proc.wait(timeout=15)
                except subprocess.TimeoutExpired:ck(False,'重启实例关闭后未退出')
            state_after=json.loads((data/(TITLE+'_state.json')).read_text(encoding='utf-8'))
            ck(abs(state_after['affection']-state_before['affection'])<1,'重启相处状态保持，未重置好感')
    finally:
        if proc.poll() is None:terminate_owned_tree(proc)
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        (evidence/'result.json').write_text(json.dumps(dict(mode=args.mode,failures=fails,zip=ZIP,unpacked=DST),ensure_ascii=False,indent=2),encoding='utf-8')
        print("已关掉本次打包版实例，取证保留在 "+str(evidence))

    print("\n判定: %s" % ("全部通过" if not fails else "%d 条没过" % len(fails)))
    for msg in fails:
        print("  - %s" % msg)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
