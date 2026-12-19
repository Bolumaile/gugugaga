# -*- coding: utf-8 -*-
"""
键盘输入检测(Windows)
用 GetAsyncKeyState 轮询判断"最近是否有持续打字",
无需全局钩子/管理员权限, 不侵入用户输入。
"""
import ctypes
import ctypes.wintypes as _wt
import sys
import time

if sys.platform == "win32":
    _user32 = ctypes.windll.user32
else:
    _user32 = None

class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", _wt.DWORD), ("rcMonitor", _wt.RECT),
                ("rcWork", _wt.RECT), ("dwFlags", _wt.DWORD)]


if _user32 is not None:
    # HWND / HMONITOR are pointer-sized on Win64, not ctypes' default signed int.
    for _name in ("GetForegroundWindow", "GetDesktopWindow", "GetShellWindow"):
        _fn = getattr(_user32, _name)
        _fn.argtypes = []
        _fn.restype = _wt.HWND
    _user32.GetWindowRect.argtypes = [_wt.HWND, ctypes.POINTER(_wt.RECT)]
    _user32.GetWindowRect.restype = _wt.BOOL
    _user32.MonitorFromWindow.argtypes = [_wt.HWND, _wt.DWORD]
    _user32.MonitorFromWindow.restype = _wt.HANDLE
    _user32.GetMonitorInfoW.argtypes = [_wt.HANDLE, ctypes.POINTER(_MONITORINFO)]
    _user32.GetMonitorInfoW.restype = _wt.BOOL
    _user32.GetWindowLongPtrW.argtypes = [_wt.HWND, ctypes.c_int]
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowPos.argtypes = [_wt.HWND, _wt.HWND, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, _wt.UINT]
    _user32.SetWindowPos.restype = _wt.BOOL

    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", _wt.UINT), ("dwTime", _wt.DWORD)]

    _user32.GetLastInputInfo.argtypes = [ctypes.c_void_p]
    _user32.GetLastInputInfo.restype = _wt.BOOL
    # GetTickCount 在 kernel32 里（user32 只有那个查询结构体）。
    # 不写 restype 时 ctypes 按**有符号 int** 返回，开机超过 24.8 天就读出负数。
    _kernel32 = ctypes.windll.kernel32
    _kernel32.GetTickCount.restype = _wt.DWORD
    _tick = _kernel32.GetTickCount

# 只监听"会打字"的按键, 排除鼠标和修饰键
TRACKED_VKS = list(range(0x30, 0x5A + 1)) + \
              list(range(0x60, 0x87 + 1)) + \
              [0x20, 0x08, 0x0D, 0xBA, 0xBB, 0xBC, 0xBD, 0xBE,
               0xBF, 0xC0, 0xDB, 0xDC, 0xDD, 0xDE, 0xE2, 0x6E, 0x6F]


class InputWatcher:
    """轮询键盘按下状态, 维护"正在打字"的时间窗"""

    def __init__(self, window=1.4, min_keys=3):
        self.window = window        # 秒: 多久内算"持续打字"
        self.min_keys = min_keys    # 至少敲几个键才算
        self._down = set()
        self._press_times = []
        self.last_activity = 0.0
        self.available = _user32 is not None

    def poll(self):
        """返回 (是否正在打字, 最近活动时间)"""
        now = time.time()
        if not self.available:
            return False, 0.0
        try:
            for vk in TRACKED_VKS:
                state = _user32.GetAsyncKeyState(vk)
                pressed = bool(state & 0x8000)
                if pressed and vk not in self._down:
                    self._down.add(vk)
                    self._press_times.append(now)
                    self.last_activity = now
                elif not pressed and vk in self._down:
                    self._down.discard(vk)
        except Exception:
            self.available = False
            return False, 0.0

        # 清理过期记录
        self._press_times = [t for t in self._press_times if now - t < self.window]
        typing = len(self._press_times) >= self.min_keys
        return typing, self.last_activity


def ensure_topmost(hwnd):
    """Repair a lost native topmost bit without moving, resizing or activating."""
    if _user32 is None or not hwnd:
        return False
    if _user32.GetWindowLongPtrW(hwnd, -20) & 0x8:  # GWL_EXSTYLE / WS_EX_TOPMOST
        return True
    return bool(_user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0,
                                    0x1 | 0x2 | 0x10 | 0x200))


def is_fullscreen_video():
    """按前台窗口所在显示器判断全屏；不读取窗口标题或应用内容。"""
    if _user32 is None:
        return False
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd or hwnd in (_user32.GetDesktopWindow(), _user32.GetShellWindow()):
            return False
        r = _wt.RECT()
        if not _user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return False
        monitor = _user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        if not monitor:
            return False
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return False
        bounds = info.rcMonitor
        return all(abs(getattr(r, edge) - getattr(bounds, edge)) <= 4
                   for edge in ("left", "top", "right", "bottom"))
    except Exception:
        return False


def _idle_from(now_ms, last_ms):
    """GetTickCount 是 32 位、49.7 天回绕一次, 按有符号直减会算出负数(-42 亿秒)。
    无符号补码这一手是标准做法, 抽成纯函数是为了让回绕那一档在闸门里测得到。"""
    return ((now_ms - last_ms) & 0xFFFFFFFF) / 1000.0


def system_idle_seconds():
    """整个桌面距最后一次输入事件过了多少秒(键盘/鼠标/触摸都算)。

    一次 user32 调用, 每个 tick 读得起。它读得出"人在电脑前干活、只是没碰她"和
    "电脑根本没人用"的区别 —— `InputWatcher` 那套 GetAsyncKeyState 只看按键, 不含
    鼠标移动, 所以"待机"这根线不能再用 last_activity 凑。
    失败 / 非 Windows 一律返回 0.0 = "电脑正在用", 保守地不让她睡。
    """
    if _user32 is None:
        return 0.0
    try:
        info = _LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not _user32.GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        return _idle_from(_tick(), info.dwTime)
    except Exception:
        return 0.0
