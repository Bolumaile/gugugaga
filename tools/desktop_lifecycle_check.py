"""Current-source real desktop lifecycle; normal desktop input permissions required."""
import argparse
import ctypes
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tools'))


def main():
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    os.environ['GUGUGAGA_RUNTIME_DIR']=str(args.output/'runtime')
    from PySide6.QtCore import QPoint,Qt
    from PySide6.QtWidgets import QApplication,QWidget,QLabel,QVBoxLayout
    from core.native_capture import capture_window
    from core.watcher import is_fullscreen_video
    from core import actions_skel as A
    from pkg_smoke_check import load_refs,match,at_kb,in_idle
    import gugugaga_skel as D
    app=QApplication([]);app.setQuitOnLastWindowClosed(False)
    pet=D.GugugagaSkel(dict(D.DEFAULT_CONFIG,auto_play=False,idle_talk=False,companion=False,
                          sleep_after=0,yawn_after=0,bubble=True))
    pet._greeted=True;pet.show()
    u=ctypes.WinDLL('user32',use_last_error=True)
    u.GetForegroundWindow.restype=W.HWND
    u.SetForegroundWindow.argtypes=[W.HWND];u.SetForegroundWindow.restype=W.BOOL
    u.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM];u.PostMessageW.restype=W.BOOL
    u.keybd_event.argtypes=[W.BYTE,W.BYTE,W.DWORD,ctypes.c_size_t];u.keybd_event.restype=None
    u.GetAsyncKeyState.argtypes=[ctypes.c_int];u.GetAsyncKeyState.restype=ctypes.c_short
    rows=[];extra=None;foreground=u.GetForegroundWindow()
    def wait(seconds,predicate=None):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            app.processEvents()
            if predicate is not None and predicate():return True
            time.sleep(.01)
        return predicate is None or bool(predicate())
    def check(condition,name,**details):
        rows.append(dict(name=name,passed=bool(condition),**details))
        print(json.dumps(rows[-1],ensure_ascii=True),flush=True)
    def burst():
        for _ in range(8):
            try:
                u.keybd_event(124,0,0,0);wait(.09)
            finally:u.keybd_event(124,0,2,0)
            wait(.11)
    def shot(name):
        image=capture_window(int(pet.winId()),os.getpid());image.save(args.output/(name+'.png'))
        return image
    try:
        started=time.monotonic();pet.do_action(A.wave_video);pet.do_action(A.patpat_video)
        elapsed=time.monotonic()-started
        check(elapsed<.1,'cold_menu_feedback_under_100ms',seconds=elapsed)
        check(wait(5,lambda:getattr(pet.engine.action,'name',None)=='patpat'),'latest_cold_action_plays')
        pet.engine.stop_action();pet.set_height(260);pet.set_height(180)
        check(wait(40,pet.resources_idle),'resources_finish_after_resize')
        refs=load_refs()
        pet.cfg['companion']=True;burst()
        check(wait(2,lambda:at_kb(match(shot('typing'),refs))),'actual_typing_shape')
        pet.cfg['companion']=False
        check(wait(3,lambda:pet._typing_seq() is None),'typing_disabled_exits_loop')
        pet.cfg['companion']=True;burst()
        check(wait(2,lambda:pet._typing_seq() is not None),'typing_reenabled_enters')
        pet.say('验收气泡',1500);pet.hide();wait(.3)
        check(not pet.isVisible() and not pet.bubble.isVisible() and not pet.timer.isActive(),'hide_stops_render_and_bubble')
        pet.show();wait(.2)
        check(pet.isVisible() and not pet.bubble.isVisible() and pet._pending_action is None,'restore_discards_old_bubble_and_action')
        # Query the actual foreground window and its actual monitor, on each screen.
        for index,screen in enumerate(app.screens()):
            extra=QWidget(None,Qt.Window|Qt.FramelessWindowHint)
            extra.setWindowTitle('Desktop pet fullscreen acceptance')
            layout=QVBoxLayout(extra);label=QLabel('桌宠全屏让位测试，稍后自动恢复',extra)
            label.setAlignment(Qt.AlignCenter);layout.addWidget(label)
            extra.move(screen.geometry().topLeft());extra.show();extra.windowHandle().setScreen(screen)
            extra.showFullScreen();extra.raise_();extra.activateWindow();u.SetForegroundWindow(int(extra.winId()))
            focused=wait(2,lambda:u.GetForegroundWindow()==int(extra.winId()))
            check(focused and is_fullscreen_video(),'native_fullscreen_detection',screen=index)
            wait(.7);check(pet._quiet,'fullscreen_quiet_mode',screen=index)
            extra.showNormal();extra.resize(800,500);extra.move(screen.availableGeometry().topLeft());wait(.7)
            check(not is_fullscreen_video() and not pet._quiet,'ordinary_window_not_fullscreen',screen=index)
            extra.close();extra=None
        if foreground:u.SetForegroundWindow(foreground)
        pet.cfg['companion']=False;pet.cfg['sleep_after']=1
        check(wait(10,lambda:pet.sleeping and getattr(pet.engine.action,'name',None)=='doze_loop'),'natural_sleep_real_desktop_idle')
        check(not pet._sleep_forced,'natural_sleep_not_forced')
        shot('natural-sleep');burst();wait(.3)
        check(not pet.sleeping,'natural_sleep_wakes_from_real_input')
        pet._sleep_now();burst();wait(.3)
        check(pet.sleeping and pet._sleep_forced,'forced_sleep_kept_during_input')
        pet.cfg['sleep_after']=0
        point=QPoint(pet.width()//2,pet.rig.pad_t+int(pet.rig.h*.65))
        dpr=pet.devicePixelRatioF();x,y=int(point.x()*dpr),int(point.y()*dpr)
        packed=(x&0xffff)|((y&0xffff)<<16)
        u.PostMessageW(int(pet.winId()),0x0201,1,packed);u.PostMessageW(int(pet.winId()),0x0202,0,packed)
        check(wait(2,lambda:not pet.sleeping),'forced_sleep_wakes_on_native_mouse_message')
        shot('after-wake')
        wait(.5)
        start=pet.pos()
        u.PostMessageW(int(pet.winId()),0x0201,1,packed)
        wait(.05)
        moved=((x+80)&0xffff)|(((y+30)&0xffff)<<16)
        u.PostMessageW(int(pet.winId()),0x0200,1,moved);wait(.1)
        check(pet.drag_moved and pet.pos()!=start,'native_drag_moves_window')
        u.PostMessageW(int(pet.winId()),0x0202,0,moved);wait(.2)
        check(not pet.dragging and pet._screen_at().contains(pet.geometry()),'native_drag_release_remains_visible')
        secondary=app.screens()[-1];area=secondary.availableGeometry()
        pet.set_height(900);pet.move(area.x()+8,area.y()+8)
        pet._display_watch.schedule()
        check(wait(5,lambda:pet.height_px<900 and area.contains(pet.geometry())),
              '900px_fits_smaller_real_screen',actual_height=pet.height_px)
        check(pet.cfg['height']==900,'900px_preference_retained')
        shot('large-screen-fit');pet._reset_pos();wait(.2)
        check(pet._screen_at().contains(pet.geometry()),'tray_reset_remains_visible')
        pet.set_height(180)
        labels=[action.text() for action in pet.menu.actions()]
        check('动作' in labels and '实验动作（未验收）' not in labels,'unified_action_menu')
    except Exception as exc:
        check(False,'unhandled_test_error',error=str(exc))
    finally:
        if extra is not None:extra.close()
        if foreground:u.SetForegroundWindow(foreground)
        pet.stop_warmup();pet.bubble.close();pet.close()
        (args.output/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    return int(any(not row['passed'] for row in rows))


if __name__=='__main__':
    sys.exit(main())
