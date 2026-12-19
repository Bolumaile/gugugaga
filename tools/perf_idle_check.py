# -*- coding: utf-8 -*-
"""#60 空闲 CPU / 内存实测 —— 这一条**先只量数，不设 PASS/FAIL**。

跑法（三档都要用带 PySide6 的那个 python；控制台是 GBK，先 `set PYTHONIOENCODING=utf-8`）：

  # 档 B：离屏归因（不占桌面，约 40 秒）—— 一个 tick 里到底是哪几块在花钱
  QT_QPA_PLATFORM=offscreen <项目 python> tools/perf_idle_check.py --bench

  # 档 A：真机数（**会真的把她放上桌面约 6 分钟**）—— 进程级 CPU / 内存 / 对象数
  <项目 python> tools/perf_idle_check.py --live

  # 档 C：内存闸门（把她放上桌面约 30 秒）—— 只问一件事：她的私有提交超没超线
  <项目 python> tools/perf_idle_check.py --mem

为什么分三档、档 A 与档 B 都得跑：
只有档 A 才是"用户机器上她挂一晚上烧多少"的真数；只有档 B 才说得出"该改哪一行"。
两档互相校验 —— 档 B 把各组件单价乘上 62.5 次/秒，应当≈档 A 在同一状态下的进程 CPU。
**对不上就说明归因漏了东西**，那本身就是这条工具的判据。
档 C 是给"内存那一处改"单独配的快速闸门：CPU 的数要 4 分钟才稳，内存的数 30 秒就够，
分开跑我才愿意每次都跑。
档 C 加 `--exe <路径>` 量的是**打包版那一份**（台账 #71）：源码里的数再准也回答不了
"别人下载到的那个 zip 带没带上这行修改" —— 那要按 exe 起、按窗口主人认 pid 才算数。

为什么这一轮故意不设阈值：clawd 那份报告的"修前 Windows 空闲单核均值 59 %、峰值 85 %"
是反面样本（`docs/research-desktop-pets-2026-09.md` 第 7 节），而我们自己的数从来没量过。
先量现状，再定那条线 —— 拿猜出来的阈值当判据，红的会是阈值不是产品。
（档 C 那条线不算破例：它是从档 A/B 量出来的构成推出来的，见 `COMMIT_MAX_MB` 上面的推导。）

档 A 的三个窗口是按**她的行为时间线**切的（#62/#66 之后的口径）：
W0 启动那 20 秒（后台线程在读整沓 PNG，这本身就是最尖的一档）
W1 醒着待机（电脑还没冷到 60 秒，她不会睡；这 40 秒里她大概率自己演一条动作池）
W2 睡着后常驻（桌面冷 90 秒 → 趴下 → 打盹循环 —— 这才是"人走了她还挂着"的那个数）
每个窗口结束都抓一张图，用 `pkg_smoke_check` 那套形状签名标"那一段她到底在干什么"，
不靠我猜。

★ 档 A 采样认的是**窗口主人的进程号**，不是 `Popen.pid`：项目 venv 的 `Scripts/python.exe`
是个转发壳，把真跑 Qt 的那份拉起来就换了号（实测壳 39848 / 窗口主人 40716）。
拿壳的号去 OpenProcess 会得到"进程活着但 25 秒等不到窗口"—— 第一版 --live 就是这么空手回来的。

★ 收尾规矩（台账 #48）：档 B 造了宿主，结尾必须 `stop_warmup()`，否则判据全绿、
进程照样以 0xC0000409 退出。`tools/gate_teardown_check.py` 守的就是这条。
"""
import ctypes
import hashlib
import io
import os
import subprocess
import sys
import time
from collections import Counter, namedtuple
from contextlib import contextmanager

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

# 档 A 要跑 6 分钟。重定向到文件时 Python 默认按块缓冲，中途一个字都不出，
# 看起来像挂死 —— 按行冲，让我（和用户）能边跑边看到她那几段。
try:
    sys.stdout.reconfigure(line_buffering=True)
except Exception:
    pass

k32 = ctypes.windll.kernel32
u32 = ctypes.windll.user32
psapi = ctypes.windll.psapi

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
TH32CS_SNAPPROCESS = 0x0002
GR_USER, GR_GDI = 0, 5
TICK_HZ = 1000.0 / 16.0        # gugugaga_skel.py:252  self.timer.start(16)

k32.OpenProcess.restype = ctypes.c_void_p
k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
psapi.GetProcessMemoryInfo.restype = ctypes.c_bool


class _PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_uint32), ("PageFaultCount", ctypes.c_uint32),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]


class _PROCENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32),
                ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32), ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_uint32),
                ("szExeFile", ctypes.c_wchar * 260)]


class _SYSTEM_INFO(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("dwOemId", ctypes.c_uint32), ("wProcessorArchitecture", ctypes.c_uint16),
                    ("wReserved", ctypes.c_uint16)]
    _anonymous_ = ("u",)
    # x64 真实偏移（MSDN）：0 联合(4) / 4 dwPageSize(**DWORD 不是指针**) / 8 最小地址(8) /
    # 16 最大地址(8) / 24 活跃处理器掩码(8) / 32 dwNumberOfProcessors(4) / 36 类型 /
    # 40 分配粒度 / 44-46 层级+修订。
    # 我在这条上摔过两次：把掩码写成 4 字节 → 读到 1048575（那其实是 20 核的**掩码**
    # 0xFFFFF）；把 dwPageSize 写成 8 字节 → 全体后挪一格，读到 65536。
    _fields_ = [("u", _U), ("dwPageSize", ctypes.c_uint32),
                ("lpMinimumApp", ctypes.c_void_p), ("lpMaximumApp", ctypes.c_void_p),
                ("dwActiveProcessorMask", ctypes.c_size_t),
                ("dwNumberOfProcessors", ctypes.c_uint32), ("dwProcessorType", ctypes.c_uint32),
                ("dwAllocationGranularity", ctypes.c_uint32),
                ("wProcessorLevel", ctypes.c_uint16), ("wProcessorRevision", ctypes.c_uint16)]


Sample = namedtuple("Sample", "cpu_ms_per_s rss_mb priv_mb threads user_obj gdi_obj")


def logical_cores():
    """逻辑核数：用 `os.cpu_count()`，并拿自己拼的 SYSTEM_INFO 交叉核对一次。

    第一版只信自己拼的 struct，偏移错了一格，"核数"量到 1048575 —— 那其实是 20 核的
    活跃处理器**掩码** 0xFFFFF，不是核数；于是所有 ms/秒→% 的换算全是假的。
    """
    n = os.cpu_count() or 1
    si = _SYSTEM_INFO()
    k32.GetSystemInfo(ctypes.byref(si))
    if abs(int(si.dwNumberOfProcessors) - n) > 1:
        print("!! 核数交叉核对不上：os.cpu_count()=%s，GetSystemInfo=%s ⇒ 用前者，"
              "struct 那一路的偏移又错了" % (n, si.dwNumberOfProcessors))
    return n


def read_pid(pid):
    """(累计 CPU 毫秒, 内存/线程/对象数) —— 一次调用把档 A 要的所有数都拿回来。"""
    h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, 0, pid)
    if not h:
        raise WindowsError("OpenProcess(pid=%s) 失败，err=%s" % (pid, ctypes.get_last_error()))
    try:
        _c, _e, _k, _u = (ctypes.c_uint64() for _ in range(4))
        k32.GetProcessTimes(h, ctypes.byref(_c), ctypes.byref(_e),
                            ctypes.byref(_k), ctypes.byref(_u))
        cpu_ms = (_k.value + _u.value) / 1e4              # 100 ns 单位 → 毫秒
        pmc = _PMC()
        pmc.cb = ctypes.sizeof(_PMC)
        psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb)
        n = 0
        # 线程数走**进程**快照的 cntThreads，不是 Thread32First：这台机器上
        # TH32CS_SNAPTHREAD 的 Thread32First 永远返回 0 + GetLastError=24(ERROR_BAD_LENGTH)，
        # dwSize 从 32 试到 80 都一样 —— 于是第一版把"她有几条线程"读成恒 0，
        # 一个看起来"线程没泄漏"的结论其实是量具坏了。calibrate() 现在把这条也自检。
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        try:
            pe = _PROCENTRY32W()
            pe.dwSize = ctypes.sizeof(pe)
            if k32.Process32First(snap, ctypes.byref(pe)):
                while True:
                    if pe.th32ProcessID == pid:
                        n = pe.cntThreads
                        break
                    if not k32.Process32Next(snap, ctypes.byref(pe)):
                        break
        finally:
            k32.CloseHandle(snap)
        return cpu_ms, Sample(0.0, pmc.WorkingSetSize / 1048576.0,
                              pmc.PagefileUsage / 1048576.0, n,
                              u32.GetGuiResources(h, GR_USER),
                              u32.GetGuiResources(h, GR_GDI))
    finally:
        k32.CloseHandle(h)


def snap(pid, prev_cpu, prev_wall):
    """CPU 报成"每秒用掉多少毫秒 CPU 时间"而不是百分号 —— 多核时 % 能超 100，ms/秒不会说谎。"""
    cpu_ms, s = read_pid(pid)
    wall = time.perf_counter()
    dt = max(1e-6, wall - prev_wall)
    return s._replace(cpu_ms_per_s=(cpu_ms - prev_cpu) / dt), cpu_ms, wall


# ================================================================ 档 A：真机
STATE_NAME = "咕咕嘎嘎_state.json"
# (名字, 从第几秒到第几秒算这一段) —— 秒数按 #62/#66 的行为时间线推：
#   启动 12~14 s 挥一次手 → 之后每 24~48 s 从池里自演一条 → 桌面冷 60 s 打哈欠、90 s 闭眼趴下
# W2 取**最后 110 秒**而不是固定秒数：她什么时候睡着取决于你什么时候撒手，
# 跑够 360 秒才能保证"冷 90 秒 + 趴下那条链演完"这两件事都已经过去。
# 2026-10-06 第一次跑 215 秒就是这么空的：那趟你一直在用电脑（8 秒探针里光标动了 361 px），
# 桌面空闲读数最大只有 0.52 秒 ⇒ 困链根本没接手，W2 量到的还是醒着的数。
WINDOWS = [("W0 启动+预热", 0.0, 20.0),
           ("W1 醒着待机", 24.0, 56.0),
           ("W2 睡着后常驻", 250.0, 358.0)]
TOTAL_S = 360.0
# 判"这段到底睡着没"只看画面上有没有出现过趴下/打盹这两组整帧素材。
ASLEEP_GROUPS = ("sleep_down", "doze_loop")


def calibrate():
    """先验尺子：CPU（空转一个核 = 1000 ms/秒）和线程计数（我自己不可能 0 条线程）都自检。

    这一条是台账 #70 的教训长出来的 —— 量具自己也会坏。我第一版就把 CPU 永远读成 0
    （`ctypes.byref(数组, n)` 的 n 是**字节**偏移不是元素下标，四个 8 字节 FILETIME 被
    叠着写进了同一段内存），于是「真主循环跑 6 秒 = 0.0 ms/秒」这种鬼话会被当成结论。
    线程数也坏过一轮：`Thread32First` 在这台机器上恒失败，"线程稳定不涨"其实是"恒 0"。

    ★ 单位先说清：`cpu_ms_per_s` 是"每秒墙钟时间用掉多少毫秒 CPU"，所以**占满一个核 =
      1000 ms/秒**，不是 300。我第一版把期望写成 300，自检当场把我自己判死了 ——
      这条期望值本身就是这道自检存在的理由。
    读数不在 700~1300 之间、或自己量到自己 0 条线程 ⇒ 这份工具输出的数都不作数。
    """
    pid = k32.GetCurrentProcessId()
    cpu0, _ = read_pid(pid)
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 0.3:
        pass
    cpu1, mine = read_pid(pid)
    rate = (cpu1 - cpu0) / max(1e-6, time.perf_counter() - t0)
    ok = 700.0 <= rate <= 1300.0
    print("尺子自检：单线程空转 0.30 秒 = 占满一个核，应当量到约 1000 ms/秒，"
          "实测 %.1f ms/秒 → %s" % (rate, "读数可信 ✅" if ok else "!! 采样坏了，下面的 CPU 数一律别信 ❌"))
    # 我自己（python + 这个工具）至少 1 条线程；量到 0 只可能是计数器坏了，不是进程真没线程
    threads_ok = mine.threads >= 1
    print("线程计数自检：量自己名下线程数，实测 %d 条 → %s"
          % (mine.threads, "能数到人 ✅" if threads_ok else "!! 恒 0，"
                                                "下面「线程不泄漏」那句话是假的 ❌"))
    return ok and threads_ok


def shot_state(S, pids, refs):
    """(画面上最像的那组素材, 距待机, 非黑占比, 这张图的指纹) —— 她这会儿到底在演谁。

    指纹是拿来抓"同一张死图"的：`print_window` 万一返回缓存内容，几张图的字节会完全一样，
    那"三个读数一模一样"就一点证据都不是（台账 #70 里 `idle_pair`  discard 字节相同的对，
    是同一个坑）。
    """
    w = S.body_window(pids)
    if w is None:
        return "窗口没了", 9.0, 0.0, "-"
    im = S.print_window(w[0], w[3], w[4])
    r = S.match(im.convert("RGB"), refs)
    grp = r.top[0][1].split("/")[0] if r.top else "什么都没拍到"
    return grp, r.d_idle, r.frac, hashlib.md5(im.tobytes()).hexdigest()[:8]


class Her(object):
    """我起的这一份她：转发壳进程、窗口主人的 pid、她自己的日志。"""

    def __init__(self, proc, log):
        self.proc = proc
        self.log = log
        self.body = None
        self.pid = None
        self.t0 = time.time()

    def log_tail(self, n=800):
        return io.open(self.log, "rb").read().decode("utf-8", "replace")[-n:]

    def died(self, why):
        """她没起来 / 中途退了：把**她自己的**日志末尾端上来，别让我猜为什么。"""
        print("!! 她%s。她自己的日志（%s）末尾：\n%s" % (why, self.log, self.log_tail()))
        print("   常见原因：机器上还挂着另一份她（单实例闸门 gugugaga_skel.py:1435 会顶掉新的）。"
              "任务管理器里找 python.exe / 咕咕嘎嘎.exe 关掉，或者告诉我，我等一下再跑。")


HER_WAIT = 25.0          # 认出她窗口的耐心；打包版冷启动比源码版慢，--exe 会自己放大这个数


@contextmanager
def her_running(S, cmd=None, wait=None):
    """起来一份她，把「窗口主人的进程号」交给调用方；yield None = 没起来（原因已经打印）。

    `cmd` 默认起源码版；`--mem --exe <路径>` 传打包版 exe 进来，量的是"别人下载到的那一份"
    到底有没有带上源码里的修改（台账 #71）。打包版没有转发壳，窗口主人就是 exe 自己。

    --live 和 --mem 共用这一段，因为踩过的坑是同一批，只该修一处：
    ★ 进程号认**窗口的主人**，不认 `Popen.pid`。这个 venv 的 `Scripts/python.exe` 是个转发壳，
      它把真正跑 Qt 的那份拉起来之后就换了号（2026-10-06 实测：壳 42984，窗口却挂在 37564 名下），
      第一版 --live 因此"进程活着但 25 秒等不到窗口"空手回来。
      敢这么认的前提是下面那道闸门：起来之前桌面上确认过没有她的窗口，
      所以现在冒出来的那一个必然归我起的这份（台账 #70 同款坑，反着利用）。
    ★ 她的输出接进日志文件而不是管道：管道读满了会把子进程卡住，量到一半变成分钟大挂。
      没有这份日志我就只能猜"25 秒等不到窗口"是为什么 —— 秒退的退出码她不往任何地方写。
    ★ 存档是她真会写的文件（`咕咕嘎嘎_state.json`），所以先备份、`finally` 里原样还回去。
    """
    state = os.path.join(ROOT, STATE_NAME)
    backup = io.open(state, "rb").read() if os.path.exists(state) else None
    if backup is not None:
        print("她现在的存档我先备份（%d 字节），跑完原样还回去" % len(backup))

    if S.her_windows():
        print("!! 桌面上已经有她的窗口：%s\n   请先关掉你开着的那一份 —— 台账 #70 的教训："
              "不按进程号就会量到别人那份" % (S.her_windows(),))
        yield None
        return

    child_log = os.path.join(ROOT, "rig", "_check", "_live_child.log")
    log_fh = io.open(child_log, "wb")
    proc = subprocess.Popen(cmd or [sys.executable, os.path.join(ROOT, "gugugaga_skel.py")],
                            cwd=ROOT, stdout=log_fh, stderr=subprocess.STDOUT)
    her = Her(proc, child_log)
    try:
        while time.time() - her.t0 < (wait or HER_WAIT) and her.body is None:
            if proc.poll() is not None:
                her.died("起来 %.1f 秒就退了，rc=%s" % (time.time() - her.t0, proc.returncode))
                yield None
                return
            found = S.her_windows()
            her.body = next((w for w in found if w[3] > 100 and w[4] > 100), None)
            if her.body is None:
                time.sleep(0.3)
        if her.body is None:
            her.died("壳进程（pid=%s）活着，但 %.0f 秒内桌面上没出现她的窗口"
                     % (proc.pid, wait or HER_WAIT))
            yield None
            return
        her.pid = her.body[5]
        yield her
    finally:
        log_fh.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except Exception:
                proc.kill()
            print("已关掉我起的这一份")
        if backup is not None:
            io.open(state, "wb").write(backup)
            print("存档已还原")


def cpu_base(her):
    """窗口主人的 CPU/内存基线；刚认出窗口时句柄可能还没就绪，重试 8 秒再认输。"""
    t1 = time.time()
    while time.time() - t1 < 8:
        try:
            return read_pid(her.pid)[0]
        except Exception:
            time.sleep(0.2)
    print("!! 打不开窗口主人那个进程（pid=%s），一个数都量到不了" % her.pid)
    return None


def live():
    import pkg_smoke_check as S           # 复用已经量过的形状签名当状态真值

    if not calibrate():
        return 2
    print("\n=== 档 A 真机数：把她起来，采样 %.0f 秒 ===" % TOTAL_S)
    print("⚠ 请在 30 秒内撒手离开键盘鼠标：她那条困线读的是**整个桌面**距最后一次输入，")
    print("  你一直在动 ⇒ 哈欠（60 s）和睡着（90 s）永远不接手，W2 就只是另一段醒着的数。")
    with her_running(S) as her:
        if her is None:
            return 1
        pid, body, t0, pids = her.pid, her.body, her.t0, {her.pid}
        # 基线从"认出窗口主人"这一刻记，比进程诞生晚了两三秒 —— W0（0~20 秒）少几秒头，
        # 启动+预热最贵的那几秒还在段里；壳自己只是在等孩子，不烧 CPU，所以不并进来算。
        print("她的窗口：hwnd=%s %d×%d｜主人 pid=%s（我起的壳是 %s）｜找到她用了 %.1f 秒"
              % (body[0], body[3], body[4], pid, her.proc.pid, time.time() - t0))
        prev_cpu = cpu_base(her)
        if prev_cpu is None:
            return 1
        prev_wall = time.perf_counter()
        print("逻辑核数 %d ⇒ 下面 ms/秒 ÷ 1000 ÷ %d 就是任务管理器口径的 %%"
              % ((n := logical_cores()), n))

        refs = S.load_refs()
        buckets, trace = {}, []
        rows = []
        last_shot = -99.0
        while True:
            el = time.time() - t0
            if her.proc.poll() is not None:
                her.died("中途退出了，rc=%s" % her.proc.returncode)
                return 1
            try:
                s, prev_cpu, prev_wall = snap(pid, prev_cpu, prev_wall)
            except Exception as e:              # 壳还活着也可能孩子已经退了：这时候别拿半截数装完整
                print("!! 采样中途打不开 pid=%s（%s）。她自己的日志末尾：\n%s"
                      % (pid, e, her.log_tail()))
                return 1
            rows.append((el, s))
            for name, a, b in WINDOWS:
                if a <= el < b:
                    buckets.setdefault(name, []).append(s)
            time.sleep(0.5)               # 每次采样的间隔就是 CPU 差分窗口：太短读数全是噪声
            # ★ 状态真值每 8 秒抓一张，不是只在窗口末尾抓一张。第一版三个窗口末尾报的
            #   是同一串 drag_held 0.0449 / 距待机 0.0609 —— 单点分不清"她 200 秒纹丝不动
            #   （那 W2 那段『睡着后常驻』根本没演到）"和"抓的是同一张死图"。一串就分得清。
            if el - last_shot >= 8.0:
                last_shot = el
                trace.append((el,) + shot_state(S, pids, refs))
            if el >= TOTAL_S:
                break

        print("\n%-16s %10s %10s %9s %9s %6s %10s" %
              ("窗口", "CPU ms/秒", "峰值", "内存MB", "私有MB", "线程", "USER/GDI"))
        for name, a, b in WINDOWS:
            rs = buckets.get(name) or []
            if not rs:
                print("%-16s  这段没采到（她中途退出或时间线没走到）" % name)
                continue
            cpu = [x.cpu_ms_per_s for x in rs]
            last = rs[-1]
            seen = Counter(t[1] for t in trace if a <= t[0] < b)
            print("%-16s %10.1f %10.1f %9.1f %9.1f %6d %5d/%-4d   真值：%s"
                  % (name, sum(cpu) / len(cpu), max(cpu), last.rss_mb, last.priv_mb,
                     last.threads, last.user_obj, last.gdi_obj,
                     " ".join("%s×%d" % kv for kv in seen.most_common()) or "没抓到"))
        w2 = WINDOWS[-1]
        seen2 = {t[1] for t in trace if w2[1] <= t[0] < w2[2]}
        if not seen2.intersection(ASLEEP_GROUPS):
            print("!! W2（%.0f~%.0f 秒）这几张里**没出现过**趴下/打盹（%s）——"
                  "这段的 CPU 数不能当『睡着后常驻』用。"
                  "要么你中途动过鼠标，要么困链没接手；别照抄这一行。"
                  % (w2[1], w2[2], "/".join(ASLEEP_GROUPS)))
        print("每段样本数：%s" % {k: len(v) for k, v in buckets.items()})
        allc = sorted(x.cpu_ms_per_s for _t, x in rows)
        print("整段 %d 个样本：中位 %.1f ms/秒｜90 分位 %.1f｜峰值 %.1f"
              "（占满一个核 = 1000 ms/秒）"
              % (len(allc), allc[len(allc) // 2], allc[int(len(allc) * 0.9)], allc[-1]))
        f, l = rows[0][1], rows[-1][1]
        print("泄漏看首尾差：内存 %.1f→%.1f MB（%+.1f） 线程 %d→%d  USER/GDI %d/%d→%d/%d"
              % (f.rss_mb, l.rss_mb, l.rss_mb - f.rss_mb, f.threads, l.threads,
                 f.user_obj, f.gdi_obj, l.user_obj, l.gdi_obj))
        print("\n她这几分钟到底在干什么（每 8 秒一张，名字 = 画面上最像的那组整帧素材）：")
        for el, g, d, f_, dg in trace:
            print("  %5.0fs %-16s 距待机 %.4f 非黑占比 %.3f 图指纹 %s" % (el, g, d, f_, dg))
        kinds = len({t[4] for t in trace})
        print("共 %d 张截图、%d 种不同画面 ⇒ %s"
              % (len(trace), kinds,
                 "画面真的在变 ✅" if kinds > 1 else
                 "!! 全是同一张图：PrintWindow 没拍到 live 内容，上面那串状态一律不算证据 ❌"))
        return 0


# ================================================================ 档 C：内存闸门
# 这条线不是拍脑袋，是拿档 A/B 量到的构成推出来的（2026-10-06 实测）：
#   整帧序列全库常驻 30.7 MB + PIL/Qt/宿主 ~60 MB + 底图与签名 ⇒ "她自己"在 60~100 MB 量级；
#   而真机读到 私有提交 723.8 MB、同一时刻 工作集只有 117.5 MB ⇒
#   多出来的 ~600 MB 是**提交了却一次没碰**的预留，分步探针已经把它钉在 `import numpy`
#   这一行上（scipy-openblas 按线程预留 ~26 MB/条，本机 20 条逻辑核 → +619 MB）。
# 300 MB = 上面那套构成再留两倍余量。改之前当场红，改完应当绿到 100 MB 上下。
COMMIT_MAX_MB = 300.0
WAIT_S = 25.0            # 预热线程读完整沓 PNG 之后再读，量的是"挂着的她"不是"正在装的她"


def mem():
    import pkg_smoke_check as S

    if not calibrate():
        return 2
    exe = None
    if "--exe" in sys.argv:
        i = sys.argv.index("--exe")
        exe = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
        if not os.path.isfile(exe):
            print("!! --exe 后面那个文件不存在：%r" % (exe,))
            return 2
    print("\n=== 档 C 内存闸门：把她起来，等 %.0f 秒（预热装完），读她的私有提交（线 %.0f MB）==="
          % (WAIT_S, COMMIT_MAX_MB))
    if exe:
        print("★ 这一份量的是**打包版**：%s\n"
              "  源码里那行 setdefault(OPENBLAS_NUM_THREADS, 1) 写在 import numpy 之前 ——"
              " 打进 exe 才算带上，我这边设不设环境变量都影响不到她。" % exe)
    else:
        print("她继承我这个进程的环境变量 ⇒ 这一行决定这次量的是「修前」还是「修后」："
              "OPENBLAS_NUM_THREADS=%s OMP_NUM_THREADS=%s MKL_NUM_THREADS=%s"
              % tuple(os.environ.get(k, "未设")
                      for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")))
    with her_running(S, [exe] if exe else None,
                     wait=(HER_WAIT * 2.4 if exe else None)) as her:
        if her is None:
            return 1
        if cpu_base(her) is None:
            return 1
        print("她的窗口：hwnd=%s %d×%d｜主人 pid=%s（我起的壳是 %s）｜找到她用了 %.1f 秒"
              % (her.body[0], her.body[3], her.body[4], her.pid, her.proc.pid,
                 time.time() - her.t0))
        rows = []
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < WAIT_S:
            if her.proc.poll() is not None:
                her.died("在等预热这 %.0f 秒里退了，rc=%s" % (time.time() - her.t0, her.proc.returncode))
                return 1
            try:
                rows.append(read_pid(her.pid)[1])
            except Exception as e:
                print("!! 中途打不开 pid=%s（%s）" % (her.pid, e))
                return 1
            time.sleep(1.0)
        # 只认最后一个读数，但把轨迹打出来：私有提交一路往上爬 = 还在装；平着走 = 到稳态了。
        print("  私有提交轨迹（每秒一个）：%s"
              % " ".join("%.0f" % x.priv_mb for x in rows[-12:]))
        last, peak = rows[-1], max(rows, key=lambda x: x.priv_mb)
        print("  稳定后：私有提交 %.1f MB｜峰值 %.1f MB｜工作集 %.1f MB｜线程 %d"
              % (last.priv_mb, peak.priv_mb, last.rss_mb, last.threads))
        gap = last.priv_mb - last.rss_mb
        print("  提交 ÷ 工作集 = %.1f 倍 ⇒ %s"
              % (last.priv_mb / max(1.0, last.rss_mb),
                 "多出来的 %.0f MB 是「提了但一次没碰」的预留，不是她真的在用" % gap
                 if gap > 20.0 else "提交基本等于她在用的，没有大块预留"))
        if last.priv_mb > COMMIT_MAX_MB:
            print("!! 红：超出 %.0f MB。来源不是帧（帧全库常驻才 30.7 MB），是 `import numpy` 的 "
                  "BLAS 线程池预留 —— 修法是那一行之前把线程数钉成 1，"
                  "本机实测从 +619 MB 降到 +7.7 MB ❌" % (last.priv_mb - COMMIT_MAX_MB,))
            return 1
        print("绿：在线内 ✅")
        return 0


# ================================================================ 档 B：离屏归因
def bench():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if not calibrate():
        print("!! 尺子坏了，先修 read_pid —— 现在这份归因里的百分比全是假的")
        return 2
    import gugugaga_skel as D           # ★ 先导她：她在 `import numpy` 之前把 BLAS 线程钉成 1
    import numpy as np                  #   （台账 #60）。顺序反过来就是量"没钉"的那份，
    from PySide6.QtWidgets import QApplication     #   跟真机跑的 she 不是同一件事。
    from PySide6.QtCore import QTimer
    from core import actions_skel as A
    from core.anim import Priority
    from core.watcher import is_fullscreen_video, system_idle_seconds

    tmp_state = os.path.join(ROOT, "rig", "_check", "_perf_state.json")
    D.STATE_PATH = tmp_state                 # 别碰用户真存档（构造之前就指走）
    app = QApplication([])
    cfg = D.load_config()
    for k in ("bubble", "auto_play", "companion", "idle_talk"):
        cfg[k] = False            # 本档量的是纯主循环：气泡/自演/陪打字/闲唠都关掉，
                                  # 否则我这边键盘一响，她的开销就被陪打字带跑了（--live 才量全的）
    pet = D.GugugagaSkel(cfg)
    pet.show()                              # 不 show 的话 paintEvent 根本不跑，repaint 单价会假成 0.1 µs
    # 我跑工具这阵子没人碰键盘，`system_idle_seconds()` 一大她就真睡了 —— 第一版整个降频扫描
    # 五段里四段都标着"她睡着了"，数全是打盹序列的，不能当待机用。这一档只量主循环单价，
    # 把睡/醒两条闸门钉住；真机档 --live 不钉，量的是她本来会干什么。
    pet._maybe_sleep = lambda dt: None
    pet._maybe_wake = lambda: None                # 注意：`_tick` 里 `_maybe_wake()` 是不带参调的
    pet._greeted = True                     # 也别让她开场自己挥一次 —— 那是序列，会把待机基线抬高
    for _ in range(8):
        app.processEvents()

    print("\n=== 档 B 离屏归因：一个 tick 的构成（%.0f 次/秒）===" % TICK_HZ)
    t0 = time.time()
    # ★ 先让预热线程收手，再**自己**把每条序列同步装完。
    #   为什么不等它自己跑完：等"装好的条数 3 秒不变"这一条在 7.0 秒就放行了，那会儿
    #   只装好 2 条（drag_held / sit_down），后面几条是在我做归因的当口还在解码 ——
    #   于是"待机 6 秒 = 685 ms/秒"里一大半是 PNG 解码的 CPU，不是她的待机开销。
    #   装完再量，差额才是真的差额。
    pet.stop_warmup()
    for _n in sorted(pet.rig.seqs):
        pet.rig.load_seq(_n)
    while time.time() - t0 < 90:
        app.processEvents()
        if all(pet.rig.seqs.get(_n) for _n in pet.rig.seqs):
            break
        time.sleep(0.02)
    print("同步装好 %d 条序列用了 %.1f 秒：%s" %
          (sum(1 for v in pet.rig.seqs.values() if v), time.time() - t0,
           sorted(n for n, v in pet.rig.seqs.items() if v)))
    # ★ 帧序列是**整沓解码后常驻**的（core/rig.py:745 `self.seqs[name] = frames`），
    #   每条各自有 128 MB 的降采样预算（SEQ_MEM_BUDGET）。档 A 量到她私有提交 ~0.7 GB，
    #   这里把"是谁占的"拆开报，别让人以为那是 Qt 的锅。
    print("整帧序列常驻内存（帧数 × 每张像素 × 4 字节）：")
    total = 0
    for n in sorted(pet.rig.seqs):
        fr = pet.rig.seqs.get(n)
        if not fr:
            continue
        sw, sh = fr[0].size                      # 直接问图，不猜 meta 里的字段
        b = len(fr) * sw * sh * 4
        total += b
        print("  %-12s %3d 帧 × %4d×%-4d = %6.1f MB" % (n, len(fr), sw, sh, b / 1048576.0))
    print("  合计 %.1f MB（这是解码后的像素，不是磁盘上的 PNG）" % (total / 1048576.0))
    _cpu, me = read_pid(k32.GetCurrentProcessId())
    print("  交叉核对：这个进程自己此刻 工作集 %.1f MB / 私有提交 %.1f MB"
          " ⇒ 帧合计占提交的 %.0f %%"
          % (me.rss_mb, me.priv_mb, 100.0 * total / 1048576.0 / max(1.0, me.priv_mb)))

    def timeit(fn, n=200):
        best = float("inf")
        for _ in range(3):
            t = time.perf_counter()
            for _ in range(n):
                fn()
            best = min(best, (time.perf_counter() - t) / n)
        return best * 1e6

    def _spin(seconds, probe, interval):
        """跑 seconds 秒的**真** Qt 事件循环（嵌套 `app.exec()`）；返回（进程 ms/秒, 墙钟秒, 探针）。

        为什么不是 `while: processEvents(); sleep(4ms)`：那个壳自己就在烧 CPU，而且烧得飘
        —— 我实测它的本底在同一次运行里读出过 0.0 / 6.2 / 12.5 ms/秒，于是"定时器停着"
        那一段忽大忽小，减出来的净代价能减成负数（125 ms 那档就假成了 −3 ms/秒）。
        `app.exec()` 是阻塞等事件的，没事件就不占 CPU。
        探针只能挂在 `_tick` 上（`timer.timeout` 改接一个包一层的壳，跑完原样接回去）。
        `paintEvent` 不能这么挂 —— PySide6 的虚表在类创建那会儿就登记好了，
        事后往类上盖属性 Qt 根本不调（我试过一次，量出 paintEvent 0 次/秒）。
        """
        real_tick = pet._tick
        cb = lambda: _wrapped(real_tick, probe)
        pet.timer.timeout.disconnect()
        pet.timer.timeout.connect(cb)
        pet.timer.start(interval)
        base_cpu = read_pid(pid)[0]
        t = time.perf_counter()
        try:
            QTimer.singleShot(int(seconds * 1000), app.quit)
            app.exec()
        finally:
            wall = max(1e-6, time.perf_counter() - t)
            cpu_ms = read_pid(pid)[0]
            pet.timer.start(16)
            pet.timer.timeout.disconnect()
            pet.timer.timeout.connect(real_tick)
        return (cpu_ms - base_cpu) / wall, wall, probe

    def _wrapped(real_tick, probe):
        t = time.perf_counter()
        real_tick()
        probe["tick_s"] += time.perf_counter() - t
        probe["tick_n"] += 1

    def run_loop(seconds, interval=16):
        """开环量一段：进程 CPU 直接读，另用探针圈出其中 `_tick` 自己占多少。

        ★ 这里刻意**不做** A/B 减法。我先试过"定时器停着再量一段本底、然后相减"，
          结果本底自己在同一次运行里飘过 0 / 6.3 / 31.1 ms/秒（离屏平台空转时也会占），
          减出来的"净代价"能成负数。本底飘的量级和她真实开销是一个量级，减法只会造出假数，
          所以这里只报两个直接读数：`rate` 是进程口径，`tick_ms_s` 是探针口径，
          两者的差 = 她触发的绘制 + 事件派发 + 本底抖动。降频划不划算看 `rate`，不看过减法。
        """
        probe = {"tick_n": 0, "tick_s": 0.0}
        rate, wall, probe = _spin(seconds, probe, interval)
        tick_ms_s = probe["tick_s"] / wall * 1e3
        return {
            "rate": rate, "wall": wall,
            "tick_hz": probe["tick_n"] / wall,
            "tick_us": probe["tick_s"] / max(1, probe["tick_n"]) * 1e6,
            "tick_ms_s": tick_ms_s,
            "still": pet.engine.action is not None,
        }

    pid = k32.GetCurrentProcessId()

    scenes = [("待机（快路径：底图 + 2 只眼）", None),
              ("帧序列在播（挥手 wave）", "wave"),
              ("睡着后常驻（打盹 doze_loop）", "doze")]
    for label, seq in scenes:
        if seq is None:
            pet.engine.stop_action()
            pet.engine.set_hold(None)
            pet.sleeping = False
        elif seq == "wave":
            pet.play(A.wave_video(), Priority.CLICK, force=True)
        else:
            pet.play(A.doze_loop(), Priority.CLICK, force=True)
        for _ in range(14):
            app.processEvents()
            pet._tick()
        pose = pet.engine.nested()
        im = pet.rig.render(pose)
        if seq is not None and "__frame" not in pose:
            print("   !! %s：姿态里没有 __frame，这条场景其实没在播序列" % label)

        parts = [("rig.render(pose)", lambda: pet.rig.render(pose)),
                 ("_qimage_from_pil", lambda: D._qimage_from_pil(im)),
                 ("np.asarray(im)[...,3]", lambda: np.asarray(im)[..., 3]),
                 ("_apply_mask", lambda: pet._apply_mask()),
                 ("_poll_input", lambda: pet._poll_input(0.016)),
                 ("is_fullscreen_video", is_fullscreen_video),
                 ("system_idle_seconds", system_idle_seconds),
                 ("state.tick(0.016)", lambda: pet.state.tick(0.016)),
                 ("engine.step(0.016)", lambda: pet.engine.step(0.016)),
                 ("repaint（同步走 paintEvent）", pet.repaint)]
        print("\n[%s]" % label)
        tot = 0.0
        parts_us = []
        for name, fn in parts:
            us = timeit(fn)
            tot += us
            parts_us.append(us)
            print("  %-32s %8.1f µs/次  →  摊到 %.0f 次/秒 = 单核 %.2f %%"
                  % (name, us, TICK_HZ, us * TICK_HZ / 1e4))
        print("  %-32s %8.1f µs/次  →  摊到 %.0f 次/秒 = 单核 %.2f %%"
              % ("（组件之和）", tot, TICK_HZ, tot * TICK_HZ / 1e4))
        tick_us = timeit(pet._tick, n=60)      # 端到端：_tick 里上面没列的那一切都算进来
        print("  %-32s %8.1f µs/次  →  摊到 %.0f 次/秒 = 单核 %.2f %%"
              % ("整段 _tick() 端到端", tick_us, TICK_HZ, tick_us * TICK_HZ / 1e4))
        acc = (tick_us + parts_us[-1]) * TICK_HZ / 1e3
        r = run_loop(6.0)
        if r["tick_hz"] < 30:
            print("   !! 这段每秒只跑了 %.1f 次 _tick（应当约 %.0f 次）—— "
                  "定时器没被驱动，下面几行全是废数" % (r["tick_hz"], TICK_HZ))
        print("  真循环 6 秒：进程 %.1f ms/秒｜探针圈出 _tick %.1f 次/秒 × %.0f µs = %.1f ms/秒"
              "｜差额 %.1f ms/秒 = 它触发的绘制 + 事件派发 + 本底抖动"
              % (r["rate"], r["tick_hz"], r["tick_us"], r["tick_ms_s"], r["rate"] - r["tick_ms_s"]))
        print("     对照组件单价外推 %.1f ms/秒（_tick 端到端 %.0f µs + 一次同步绘制 %.0f µs，按 %.0f 次/秒）%s"
              % (acc, tick_us, parts_us[-1], TICK_HZ,
                 "" if r["still"] or seq is None else
                 "\n     ← 这段跑到一半序列就播完回到待机了，这个数只该跟第一档比"))
        if pet.sleeping:
            print("   !! 这段里她睡着了（这一档本该钉住睡觉），数不能用")

    print("\n=== 降频实验：把 16 ms 的主定时器改慢，量她每秒真省多少 ===")
    print("  这条才是 #60 的正题 —— 省不省得看**单次代价会不会跟着 dt 一起变大**："
          "若单次代价随 dt 上涨，说明活是按墙钟时间算的，降频等于白降。")
    print("  每个间隔跑 3 轮取中位数，最小说「散度」—— 本机这段的噪声就有这个量级，"
          "只看一轮会被骗。")
    INTERVALS = (16, 32, 64, 125, 250)
    rounds = {ms: [] for ms in INTERVALS}
    ticks = {ms: [] for ms in INTERVALS}
    hzs = {ms: [] for ms in INTERVALS}
    for _round in range(3):
        for ms in INTERVALS:
            pet.engine.stop_action()
            pet.engine.set_hold(None)
            pet.sleeping = False                # 各段必须同一起跑线
            for _ in range(8):
                app.processEvents()
                pet._tick()
            r = run_loop(4.0, ms)
            rounds[ms].append(r["rate"])
            ticks[ms].append(r["tick_us"])
            hzs[ms].append(r["tick_hz"])
            if pet.sleeping:
                print("   !! 第 %d 轮 %d ms 这段她睡着了，数作废" % (_round + 1, ms))
            if r["tick_hz"] < 2.0:
                print("   !! 第 %d 轮 %d ms 几乎没跑 _tick，定时器没开起来" % (_round + 1, ms))

    def med(xs):
        s = sorted(xs)
        return s[len(s) // 2] if len(s) % 2 else 0.5 * (s[len(s) // 2 - 1] + s[len(s) // 2])

    print("  %-9s %10s %12s %14s %10s %12s"
          % ("间隔", "次/秒", "进程 ms/秒", "单次总代价 µs", "单核 %", "三轮散度"))
    ref = None
    for ms in INTERVALS:
        rate = med(rounds[ms])
        hz = med(hzs[ms])
        if ref is None:
            ref = rate
        print("  %-9s %10.1f %12.1f %14.0f %10.2f %7.1f~%.1f   （_tick 内部 %.0f µs）"
              % ("%d ms" % ms, hz, rate, rate * 1e3 / max(1e-6, hz), rate / 10.0,
                 min(rounds[ms]), max(rounds[ms]), med(ticks[ms])))
    spread = max(rounds[INTERVALS[0]]) - min(rounds[INTERVALS[0]])
    if ref and spread > 0.5 * ref:
        print("  !! 这段的轮间散度 %.1f ms/秒 已经超过中位数的 50%%（中位数 %.1f）—— "
              "机器上别的东西在抢 CPU（我跑工具时自己也在烧）。"
              "散度比效应大的时候这几行只能看趋势，不能拿来定阈值；"
              "真数在 --live 那一档。" % (spread, ref))

    pet.stop_warmup()
    if os.path.exists(tmp_state):
        os.remove(tmp_state)
    return 0


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Process performance measurements")
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--bench', action='store_true')
    parser.add_argument('--mem', action='store_true')
    parser.add_argument('--exe')
    parser.add_argument('--duration', type=float)
    parser.add_argument('--height', type=int)
    parser.add_argument('--scenario', choices=['idle','typing','sleep','hidden','resize'])
    parser.add_argument('--output')
    args = parser.parse_args()
    if sum((args.live, args.bench, args.mem)) != 1:
        parser.error('Choose one mode: --live, --bench, --mem')
    extended = any(v is not None for v in (args.duration,args.height,args.scenario,args.output))
    if extended:
        if not args.live or args.exe:
            parser.error('Scenario sampling currently requires source --live')
        import subprocess
        stamp = time.strftime('%Y%m%d-%H%M%S')
        return subprocess.call([sys.executable, os.path.join(HERE,'perf_scenario.py'),
            '--duration',str(args.duration if args.duration is not None else 30),
            '--height',str(args.height if args.height is not None else 180),
            '--scenario',args.scenario or 'idle',
            '--output',args.output or os.path.join(ROOT,'rig','_check','p1','perf-'+stamp+'.jsonl')])
    if "--live" in sys.argv:
        return live()
    if "--bench" in sys.argv:
        return bench()
    if "--mem" in sys.argv:
        return mem()
    print("选一个档：--bench（离屏归因，约 40 秒）、--live（真机数，把她放上桌面约 6 分钟，且要你撒手）"
          "或 --mem（内存闸门，约 30 秒；加 `--exe <路径>` 量的就是打包版那一份）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
