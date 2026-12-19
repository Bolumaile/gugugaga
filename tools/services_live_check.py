"""Windows offline smoke and simulated chat, no hardware or OS input injection."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True,exist_ok=True)
    runtime = Path(tempfile.mkdtemp(dir=output))
    os.environ['GUGUGAGA_RUNTIME_DIR'] = str(runtime)
    from PySide6.QtCore import Qt, QPoint, QPointF, QEvent
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    import gugugaga_skel as D
    from core.control_center import ControlCenter
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    assert app.platformName()=='windows' and D.acquire_process_instance()
    assert Path(D.CONFIG_PATH).parent==runtime
    checks = []

    def mark(name):
        app.processEvents()
        assert not app.activeWindow()
        checks.append(name)
        print(name,flush=True)

    p = D.GugugagaSkel(dict(D.DEFAULT_CONFIG,companion=False,context_companion=False,
                            idle_talk=False,sleep_after=0,bubble=False))
    p.input_watcher.available = False
    p._greeted = True
    p.rig.load_seq('shell_secret')
    p.CONTINUOUS_PLAY_SEQS = (('shell_secret',dict(p.CONTINUOUS_PLAY_SEQS)['shell_secret']),)
    panel = p._controls = ControlCenter(p)
    for w in (p,panel):
        w.setAttribute(Qt.WA_ShowWithoutActivating)
        w.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        w.setWindowFlag(Qt.WindowTransparentForInput)
    try:
        p.move(app.primaryScreen().availableGeometry().center())
        p.show()
        p.timer.stop()
        p.context_timer.stop()
        p.gaze_timer.stop()
        chat = panel.chat
        assert not chat.services.enabled
        p._continuous_play(0)
        first = p.engine.action
        assert first.name=='shell_secret'
        p.engine.step(first.duration-.17)
        p._render()
        p._continuous_play(.05)
        assert p.engine.action is not first and first.name in p.records.data['items']
        mark('Offline story handoff and collection')
        before = p.pos()
        pos = p.mapToGlobal(p.rect().center())
        for t,kind,delta in [(100,QEvent.MouseButtonPress,0),(250,QEvent.MouseMove,60),
                             (650,QEvent.MouseButtonRelease,60)]:
            dest = pos+QPoint(delta,0)
            button = Qt.NoButton if kind==QEvent.MouseMove else Qt.LeftButton
            buttons = Qt.NoButton if kind==QEvent.MouseButtonRelease else Qt.LeftButton
            ev = QMouseEvent(kind,QPointF(p.mapFromGlobal(dest)),QPointF(dest),button,buttons,Qt.NoModifier)
            ev.setTimestamp(t)
            app.sendEvent(p,ev)
        assert not p.dragging and p.pos()!=before
        mark('Offline drag and release')
        assert p.add_local_task('隔离待办')
        key = p.cfg['tasks'][0]['id']
        assert p.notes.put('本机便签',task=key)
        p.start_focus_session('focus',key)
        assert p.focus.quiet
        p.cancel_focus_session()
        assert not p.focus.quiet and not chat.services.enabled and not chat.services._jobs
        mark('Offline task, note and focus')
        panel.tabs.setCurrentWidget(panel.pages['chat'])
        panel.show()
        app.processEvents()
        assert panel.pages['chat'].horizontalScrollBar().maximum()==0
        assert panel.grab().save(str(output/'chat-window.png'))
        v = chat.voice
        v.microphone.click()
        for error in (PermissionError,OSError):
            with patch.object(v.device,'start',side_effect=error()):
                v.begin()
                assert not v.device.active and v.status.text()
        chat.enable.click()
        chat.input.setText('今天完成了')
        chat.send.click()
        end = time.monotonic()+2
        while chat.pending and time.monotonic()<end:
            app.processEvents()
            time.sleep(.005)
        assert chat.reply
        v.speech.click()
        v.read.click()
        assert v.speaking
        v.stop.click()
        assert not v.speaking and not chat.services._jobs
        mark('Simulated permission denial, unavailable device, reply and stop')
    finally:
        p.close()
        assert p.stop_warmup()
        assert not panel.chat.services._jobs
        (output/'result.json').write_text(json.dumps(checks),encoding='utf8')


if __name__=='__main__':
    main()
