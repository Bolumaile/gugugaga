"""Opt-in whole-window input transparency with two independent recovery paths."""
import ctypes
from ctypes import wintypes
from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QTimer, Qt
from PySide6.QtWidgets import QApplication, QSystemTrayIcon


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
            event = wintypes.MSG.from_address(int(message))
            if event.message == 0x0312 and event.wParam == self.owner.handle:
                self.owner.trigger()
                return True, 0
        return False, 0


class PassThrough:
    EVENTS = (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease,
              QEvent.MouseButtonDblClick, QEvent.Wheel, QEvent.ContextMenu)

    def __init__(self, pet):
        self.pet = pet
        self.key = self.status = ''
        self.active = self.hold = self.temporary = False
        self.handle = 0x4781
        self.tray_action = None
        self.filter = None
        self.timer = QTimer(pet, interval=100)
        self.timer.timeout.connect(self.check)
        self.configure(pet.cfg.get('pass_key',''), pet.cfg.get('pass_hold',False))

    def tray_available(self):
        tray = getattr(self.pet, '_tray', None)
        return bool(self.tray_action and tray and tray.isVisible()
                    and QSystemTrayIcon.isSystemTrayAvailable())

    def _register(self, handle, key):
        if QApplication.platformName() != 'windows':
            return False
        # Thread messages only. MOD_NOREPEAT prevents autorepeat toggling.
        return bool(ctypes.windll.user32.RegisterHotKey(None, handle, 0x4003, ord(key)))

    def _unregister(self, handle):
        ctypes.windll.user32.UnregisterHotKey(None, handle)

    def configure(self, key, hold):
        if key != self.key:
            new_handle = self.handle ^ 1
            if key and (len(key) != 1 or key not in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
                        or not self._register(new_handle,key)):
                self.status = '快捷键不可用或已被占用，请换一个字母。'
                self.refresh()
                return False
            if self.key:
                self._unregister(self.handle)
            self.handle, self.key = new_handle, key
            if key and self.filter is None:
                self.filter = HotkeyFilter(self)
                QApplication.instance().installNativeEventFilter(self.filter)
        self.hold = bool(hold)
        self.status = ''
        if self.temporary or (self.active and not self.key and not self.tray_available()):
            self.set_active(False)
        self.refresh()
        return True

    def _held(self):
        return self.key and all(ctypes.windll.user32.GetAsyncKeyState(k) & 0x8000
                                for k in (0x11,0x12,ord(self.key)))

    def trigger(self):
        if self.key:
            self.set_active(not self.active, temporary=self.hold)

    def check(self):
        if not self.active:
            return
        if (not self.key and not self.tray_available()) or (self.temporary and not self._held()):
            self.set_active(False)

    def refresh(self):
        if self.tray_action:
            self.tray_action.setChecked(self.active)
        panel = self.pet._controls
        if panel and hasattr(panel, 'pass_toggle'):
            panel.pass_toggle.setChecked(self.active)
            panel.pass_status.setText(self.status or ('整只穿透中，可从托盘恢复。' if self.active else '仅本次运行生效。'))

    def apply_window(self):
        window = self.pet.windowHandle()
        if window:
            window.setFlag(Qt.WindowTransparentForInput, self.active)

    def set_active(self, enabled, *, temporary=False):
        if enabled and not self.key and not self.tray_available():
            self.status = '没有可用的恢复入口，请先启用托盘或设置快捷键。'
            self.refresh()
            return False
        if enabled:
            self.pet._stop_roam()
            self.pet._cancel_drag_motion()
            self.pet._cancel_scene()
        self.active = bool(enabled)
        self.temporary = self.active and temporary
        self.status = ''
        self.apply_window()
        self.pet.update()
        if self.active:
            self.timer.start(40 if self.temporary else 500)
        else:
            self.timer.stop()
        self.refresh()
        return True

    def close(self):
        self.timer.stop()
        if self.active:
            self.set_active(False)
        if self.key:
            self._unregister(self.handle)
            self.key = ''
        if self.filter:
            QApplication.instance().removeNativeEventFilter(self.filter)
            self.filter = None
