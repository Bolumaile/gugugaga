"""打包冒烟闸门自己的三道关（台账 #70）：不启 exe、不占桌面，纯离线判定。

为什么要有它：`tools/pkg_smoke_check.py` 红了三次、绿了一次却**绿在错的原因上**，
三处缺陷都是拿真机跑才暴露的，而真机一趟两分钟、还得让你先把桌面让出来：

① **找窗口不按进程号**：它按标题"咕咕嘎嘎"找窗口。你那份源码版开着 ⇒ 闸门量的是
   你的窗口（宽 248），把它自己起的打包版（宽 414）当没发生 ⇒ 5 条连红，还有一次
   你中途关掉它直接 `TypeError` 崩了。
② **一次快照当"她在待机"**：固定 `sleep(1.6)` 再拍一张，两张都得是待机才算稳。
   #62 之后她会自己演动作池（24~48 秒一轮），启动那声招呼也可能正好落在这 1.6 秒里
   ⇒ 拍到挥手帧就红（2026-10-06 实测 `02_待机B.png` 就是挥手中间那帧）。
③ **"她掏出键盘了"只看"像不像键盘 vs 像不像待机"**：`m = 距打字 − 距待机 < -0.015`
   本质上是"她看着不像待机"。实测 `sit_down` 有 7/31 帧、`hop` 10/121、
   `sleep_down` 8/16、`doze_loop` 3/3 都能满足它 ⇒ #62 把 `sit_down` 挂进动作池之后，
   她自己坐下就能让这条判据绿，**根本没敲键盘**。

这三条都得能红、也都能证明"改完是真的生效"，所以判据抽成纯函数、在这里喂数据。

跑法：
    PYTHONIOENCODING=utf-8 <python> tools/pkg_smoke_selfcheck.py
"""
import ctypes
import os
import subprocess
import sys
import time

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import pkg_smoke_check as G      # noqa: E402

fails = []
WS_POPUP, WS_VISIBLE = 0x80000000, 0x10000000


def ck(cond, msg):
    print("%-6s %s" % ("PASS" if cond else "!!FAIL", msg))
    if not cond:
        fails.append(msg)


def res(d_idle, d_typ, d_rest, frac=0.18):
    """造一条判定结果（闸门内部那个 namedtuple），字段口径与真截图一致。"""
    R = getattr(G, "Res", None)
    if R is None:
        return None
    return R(d_idle=d_idle, d_typ=d_typ, d_rest=d_rest,
             m=d_typ - d_idle, frac=frac, top=())


def test_pid_filter():
    """① 真造一个同标题、同尺寸、但**归别的进程**的窗口，闸门必须不看它。"""
    if not hasattr(G, "her_windows"):
        return ck(False, "her_windows() 还没搬过来")
    hwnd = ctypes.windll.user32.CreateWindowExW(
        0, "Static", G.TITLE, WS_POPUP | WS_VISIBLE, 60, 60, 248, 248,
        0, 0, ctypes.windll.kernel32.GetModuleHandleW(0), 0)
    ctypes.windll.user32.UpdateWindow(hwnd)
    kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        try:
            allw = {w[0] for w in G.her_windows()}
            mine = {w[0] for w in G.her_windows({os.getpid()})}
            other = {w[0] for w in G.her_windows({kid.pid})}
        except TypeError as e:
            return ck(False, "her_windows() 不接受进程号参数：%s" % e)
        ck(hwnd in allw, "诱饵窗口（本进程、标题=%s、248×248）在**不带过滤**的枚举里"
           % G.TITLE)
        ck(hwnd in mine, "带自己进程号的枚举能找到它（过滤器没写反）")
        ck(hwnd not in other,
           "带**别的进程号**的枚举找不到它 ⇒ 你开着的那份不会再被当成闸门起的打包版")
    finally:
        kid.kill()
        kid.wait(timeout=5)
        ctypes.windll.user32.DestroyWindow(hwnd)


def test_idle_pair():
    """② 待机取证要成对：中间拍到动作帧不算红，等得到一对才算。"""
    fn = getattr(G, "idle_pair", None)
    if fn is None:
        return ck(False, "idle_pair() 还没有：固定 sleep(1.6) 的单张判定改不掉")
    IDLE = res(0.050, 0.090, 0.045)         # 真待机截图 01_待机A 那一档读数
    ACT = res(0.087, 0.082, 0.043)          # 就是 02_待机B 那张挥手帧的真实读数
    if IDLE is None:
        return ck(False, "Res() 还没有：判定结果还是裸下标元组，喂不进去")

    def im(v):
        return Image.new("RGB", (4, 4), (v, v, v))

    def scripted(seq):
        """按脚本发图，发完就重复最后一张（超时那条不想被 StopIteration 抢先）。"""
        box = [x for x in seq]

        def shot():
            v, r = box.pop(0) if box else (99, seq[-1][1])
            return im(v), r
        return shot

    a, b, secs, stale = fn(scripted([(11, ACT), (66, IDLE), (67, IDLE)]),
                           timeout=5.0, gap=0.0, pause=0.0)
    ck(a is not None and b is not None,
       "挥手帧后面跟着待机帧 ⇒ 等到一对（用了 %.2f 秒，起手那张是动作帧没算数）" % secs)
    ck(a is not None and int(np.asarray(a[0])[0, 0, 0]) == 66,
       "选中的一对里 A 是第 2 张（值 66），不是第 1 张挥手帧（值 11）")
    none = fn(scripted([(i, ACT) for i in range(200)]), timeout=0.3, gap=0.0,
              pause=0.0)
    ck(none[0] is None, "全程都在演动作 ⇒ 等不到一对（这条判据能红，不是恒真）")
    same = fn(scripted([(7, IDLE), (7, IDLE), (7, IDLE), (7, IDLE)]),
              timeout=0.3, gap=0.0, pause=0.0)
    ck(same[0] is None and same[3] >= 1,
       "两张字节相同的那些对不算取证成功 ⇒ 抓取通道骗人时这条会红（stale=%d）"
       % same[3])


def test_reference_loading():
    """Check the old silhouette formula, lexical labels and actual read path."""
    from pathlib import Path
    import tempfile
    from unittest.mock import patch
    from core.sequence_catalog import frame_files
    from core.sequence_pack import build_pack, PACK_NAME

    def original(im):
        rgba = im.convert('RGBA')
        ys, xs = np.nonzero(G.solid_mask(np.asarray(rgba).astype(np.int16)))
        if len(ys) < 50:
            return None
        crop = rgba.crop((int(xs.min()), int(ys.min()), int(xs.max())+1, int(ys.max())+1))
        n = max(G.PROF_BINS, int(round(G.SIG_W*crop.height/crop.width)))
        small = crop.resize((G.SIG_W, n), Image.LANCZOS)
        rows = G.solid_mask(np.asarray(small).astype(np.int16)).sum(axis=1).astype(float)/G.SIG_W
        return np.array([rows[int(i*n/G.PROF_BINS):int((i+1)*n/G.PROF_BINS)].mean()
                         for i in range(G.PROF_BINS)])

    scratch = Path(ROOT)/'tools'/'_scratch'
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, prefix='pkg-smoke-') as temp:
        root = Path(temp)
        seq = root/'seq'
        clip = seq/'clip'
        typing = seq/G.TYPING_DIR
        clip.mkdir(parents=True)
        typing.mkdir()
        rng = np.random.default_rng(317)
        for i, name in enumerate(('f_2.png', 'f_10.png', 'f_100.png')):
            im = Image.new('RGBA', (130, 113), (3, 4, 5, 8))
            body = Image.fromarray(rng.integers(0, 256, (47+i*10, 57, 4), dtype=np.uint8))
            im.paste(body, (18, 23))
            im.save(clip/name)
        im.convert('RGB').save(root/'idle.png')
        im.save(typing/'f_01.png')
        for image in (im, im.convert('RGB'), Image.new('RGBA', (7, 7), 'white'),
                      Image.new('RGBA', (5, 10), 'white')):
            np.testing.assert_array_equal(G.profile(image), original(image))
        assert build_pack(clip, frame_files(clip))
        with patch.object(G, 'IDLE_REF', str(root/'idle.png')), \
             patch.object(G, 'TYPING_REF', str(typing/'f_*.png')), \
             patch.object(G, 'SEQ_GLOB', str(seq/'*'/'f_*.png')):
            for case in ('packed', 'stale', 'corrupt', 'absent'):
                if case == 'stale':
                    Image.new('RGBA', (80, 70), 'white').save(clip/'f_2.png')
                elif case == 'corrupt':
                    (clip/PACK_NAME).write_bytes(b'bad zip')
                elif case == 'absent':
                    (clip/PACK_NAME).unlink()
                with patch.object(Image, 'open', wraps=Image.open) as opened:
                    _, typ, rest = G.load_refs()
                if case == 'packed':
                    assert not any(isinstance(call.args[0], (str, Path))
                                   and Path(call.args[0]).parent == clip
                                   for call in opened.call_args_list), 'packed clip still opens individual PNGs'
                assert len(typ) == 1 and rest[0][0] == 'idle_front_base'
                paths = sorted(clip.glob('*.png'))
                assert [name for name, _ in rest[1:]] == ['clip/'+p.stem for p in paths]
                for path, (_, sig) in zip(paths, rest[1:]):
                    with Image.open(path) as source:
                        np.testing.assert_array_equal(sig, original(source))
    ck(True, '逐帧轮廓与原算法一致，批量读取和过期、损坏、无缓存回退均有效')


def test_kb_predicate():
    """③ 键盘判据：全库每一帧都喂一遍，除了打字定格谁都不许过。

    口径要说清楚，别把测试写成自证：
    * `d_rest` 用**拿掉她自己那条序列**的最严算法（真截图里她演的那条就在库里，
      现实比这个宽）。
    * 严算法仍漏下来的帧不算漏网 —— 只要她**同序列的另一帧**比打字定格更近，
      真截图就被那条序列吸走。两种拦法都没起作用的帧才列出来红。
    """
    hit = getattr(G, "kb_hit", None)
    if hit is None:
        return ck(False, "kb_hit() 还没有：'她掏出键盘了'仍是只看 m 的相对判据")
    refs_started = time.monotonic()
    refs = G.load_refs()
    if refs is None or len(refs) != 3:
        return ck(False, "load_refs() 现在返回的不是（待机, 打字组, 全库其余）三件套")
    idle, typ, _rest = refs
    print('全库参考签名已载入（%.1f 秒）' % (time.monotonic() - refs_started), flush=True)
    import glob
    # load_refs already decoded every reference. Reuse those signatures and
    # assert exact coverage, including frames load_refs might have rejected.
    signatures = dict(_rest)
    dirs = {}
    for p in sorted(glob.glob(os.path.join(G.ROOT, "rig", "seq", "*", "f_*.png"))):
        name = os.path.basename(os.path.dirname(p))
        if name == "typing_still":
            continue  # The complete typing group is checked separately below.
        key = name + '/' + os.path.splitext(os.path.basename(p))[0]
        assert key in signatures, 'Missing frame signature: ' + p
        dirs.setdefault(name, []).append((p, signatures[key]))
    assert len(typ) == len(glob.glob(G.TYPING_REF)), 'Missing typing signature'
    d = lambda a, b: float(np.abs(a - b).mean())

    # Keep every reference and the exact mean-absolute-distance predicate, but
    # perform comparisons in NumPy instead of millions of Python calls. Cache
    # only one sequence's exclusion matrix at a time as the catalog grows.
    rest_skip, rest_matrix, scratch = None, None, None

    def rest_dist(skip, s):
        nonlocal rest_skip, rest_matrix, scratch
        if rest_skip != skip:
            rest_matrix = np.stack([q for n2, it2 in dirs.items()
                                    if n2 not in (skip, "typing_still")
                                    for _, q in it2] + [idle])
            scratch = np.empty_like(rest_matrix)
            rest_skip = skip
        # Reuse one buffer for every comparison, preserving every neighbour
        # and the original float64 operation order.
        np.subtract(rest_matrix, s, out=scratch)
        np.abs(scratch, out=scratch)
        return float(scratch.mean(axis=1).min())

    def own_dist(name, s):
        v = [d(q, s) for n2, it2 in dirs.items() if n2 == name
             for _, q in it2 if q is not s]
        return min(v) if v else 9.0

    leaked, by_seq = [], 0
    n = 0
    for name, items in sorted(dirs.items()):
        if name == "typing_still":
            continue
        for p, s in items:
            n += 1
            d_typ = min(d(t, s) for t in typ)
            if hit(d_typ, rest_dist(name, s), d(idle, s), frac=1.0):
                if d_typ <= own_dist(name, s):
                    leaked.append("%s（距打字 %.4f ≤ 同序列 %.4f）"
                                  % (os.path.relpath(p, G.ROOT).replace("\\", "/"),
                                     d_typ, own_dist(name, s)))
                else:
                    by_seq += 1
    ck(not leaked, "全库 %d 帧（打字除外）没有一帧两头都能漏网；"
       "只有靠同序列拦住的 %d 帧（真截图口径就是这一条）：漏网 %s"
       % (n, by_seq, "; ".join(leaked[:6]) or "无"))
    typed_ok = 0
    for i, t in enumerate(typ):
        others = [u for j, u in enumerate(typ) if j != i]
        d_typ = min(d(u, t) for u in others) if others else 9.0
        typed_ok += 1 if hit(d_typ, rest_dist("typing_still", t),
                             d(idle, t), frac=1.0) else 0
    ck(typed_ok == len(typ), "三张打字定格（各自拿掉自己再比）都过新判据：%d/%d"
       % (typed_ok, len(typ)))


def main():
    t0 = time.time()
    test_pid_filter()
    test_idle_pair()
    test_reference_loading()
    test_kb_predicate()
    print("\n判定: %s（%.1f 秒）" % ("三道关都在" if not fails
                                     else "%d 条没过" % len(fails), time.time() - t0))
    for m in fails:
        print("  - %s" % m)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
