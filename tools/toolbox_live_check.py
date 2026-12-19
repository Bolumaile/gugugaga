"""Isolated two-display Windows hit testing. Does not inject desktop input."""
import argparse
import ctypes
from ctypes import wintypes as win
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import tempfile
from time import sleep

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True,exist_ok=True)
    os.environ['GUGUGAGA_RUNTIME_DIR'] = tempfile.mkdtemp(dir=output)
    from PySide6.QtWidgets import QApplication, QPlainTextEdit, QTextBrowser
    from PySide6.QtCore import Qt, QPoint
    import gugugaga_skel as D
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    assert app.platformName() == 'windows' and D.acquire_process_instance()
    assert Path(D.CONFIG_PATH).parent == Path(os.environ['GUGUGAGA_RUNTIME_DIR'])
    user = ctypes.windll.user32
    user.WindowFromPoint.argtypes = (win.POINT,)
    user.WindowFromPoint.restype = win.HWND
    user.GetAncestor.argtypes = (win.HWND,win.UINT)
    user.GetAncestor.restype = win.HWND
    assert len(app.screens()) >= 2 and not D.is_fullscreen_video()
    p = D.GugugagaSkel(dict(D.DEFAULT_CONFIG, auto_play=False, companion=False, sleep_after=0,
                            context_companion=False, idle_talk=False, bubble=True))
    p.setAttribute(Qt.WA_ShowWithoutActivating)
    p.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
    p._greeted = True
    p.input_watcher.available = False
    tray = D.build_tray(app,p)
    controller = p.passthrough
    checks = []

    def verify(value,label):
        if not value:
            raise AssertionError(label)
        print(label,flush=True)
        checks.append(label)

    def tick():
        app.processEvents()
        sleep(.06)
        app.processEvents()
        verify(not app.activeWindow(),'No activation')

    try:
        for i,screen in enumerate(app.screens()):
            area = screen.availableGeometry()
            below = QPlainTextEdit() if i == 0 else QTextBrowser()
            below.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
                                 | Qt.WindowStaysOnTopHint)
            below.setAttribute(Qt.WA_ShowWithoutActivating)
            below.setStyleSheet('background:#ece9f6; color:#35264f; font-size:16px')
            below.setPlainText('   桌宠 · 鼠标穿透检查\n   本地测试窗口会自动关闭。')
            below.resize(360,360)
            below.move(area.center()-QPoint(180,180))
            below.show()
            below.raise_()
            def hit():
                point = area.center()
                origin = screen.geometry().topLeft()
                loc = origin + (point-origin)*screen.devicePixelRatio()
                hwnd = user.WindowFromPoint(win.POINT(loc.x(),loc.y()))
                return user.GetAncestor(hwnd,2)
            tick()
            verify(hit()==int(below.winId()), 'Before overlay, Windows resolves test window')
            p.move(area.center()-QPoint(p.width()//2,p.height()//2))
            p.show()
            p.raise_()
            tick()
            verify(below.geometry().contains(p.geometry().center()),'Test window covers target point')
            verify(hit()==int(p.winId()),'Pet gets input on monitor '+str(i))
            verify(controller.set_active(True),'Enable with tray')
            tick()
            user.GetWindowLongW.argtypes = (win.HWND,ctypes.c_int)
            print('style', hex(user.GetWindowLongW(int(p.winId()), -20)),
                  'hit pet', hit()==int(p.winId()),'Qt transparent',
                  bool(p.windowHandle().flags() & Qt.WindowTransparentForInput),flush=True)
            verify(hit()==int(below.winId()),'Underlying test window gets input on monitor '+str(i))
            controller.tray_action.trigger()
            tick()
            verify(hit()==int(p.winId()),'Pet receives input again')
            below.close()
        p.move(area.right()+1-p.width(),area.top()+80)
        from core.note_widgets import QuickNotes
        p.quick_notes = QuickNotes(p)
        p.quick_notes.setAttribute(Qt.WA_ShowWithoutActivating)
        p.quick_notes.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        p.quick_notes.show()
        tick()
        verify(area.contains(p.quick_notes.geometry()),'Note editor fits secondary work area')
        p.quick_notes.input.setText('本机便签测试')
        p.quick_notes.close()
        verify(len(p.notes.rows)==1, 'Saved Chinese text')
        p.schedule.local_now = lambda: datetime(2026,12,13,14,0)
        p.add_local_task('本机待办测试', p.schedule.local_now())
        p._deadline_tick()
        verify(p.bubble.isVisible() and '本机待办' in p.bubble.text, 'Reminder with panels closed')
    finally:
        p.close()
        tray.hide()
        assert p.stop_warmup()
        (output/'result.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')


if __name__ == '__main__':
    main()
