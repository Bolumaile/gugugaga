"""Debounced Qt display notifications, with explicit connection teardown."""
from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QGuiApplication


class DisplayWatch(QObject):
    def __init__(self, parent, callback):
        super().__init__(parent)
        self.callback = callback
        self.app = QGuiApplication.instance()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(150)
        self.timer.timeout.connect(callback)
        self.screens = {}
        self.window = None
        self.closed = False
        self.app.screenAdded.connect(self.add_screen)
        self.app.screenRemoved.connect(self.remove_screen)
        for screen in self.app.screens():
            self.add_screen(screen, notify=False)

    def schedule(self, *args):
        if not self.closed:
            self.timer.start()

    def add_screen(self, screen, notify=True):
        if screen not in self.screens:
            signals = [screen.availableGeometryChanged, screen.geometryChanged,
                       screen.logicalDotsPerInchChanged, screen.physicalDotsPerInchChanged]
            for signal in signals:
                signal.connect(self.schedule)
            self.screens[screen] = signals
        if notify:
            self.schedule()

    def remove_screen(self, screen):
        for signal in self.screens.pop(screen, []):
            try:
                signal.disconnect(self.schedule)
            except RuntimeError:
                pass
        self.schedule()

    def attach_window(self, window):
        if window is self.window:
            return
        if self.window is not None:
            try:
                self.window.screenChanged.disconnect(self.schedule)
            except RuntimeError:
                pass
        self.window = window
        if window is not None:
            window.screenChanged.connect(self.schedule)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        self.app.screenAdded.disconnect(self.add_screen)
        self.app.screenRemoved.disconnect(self.remove_screen)
        for screen in list(self.screens):
            self.remove_screen(screen)
        self.attach_window(None)
