"""Windows-only, isolated local clock, labelled story fixtures and existing bouquet."""
import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True,exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=output))
    os.environ['GUGUGAGA_RUNTIME_DIR'] = str(root)
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt, QPointF, QEvent
    from PySide6.QtGui import QMouseEvent
    from PIL import Image
    import gugugaga_skel as D
    from story_asset_check import fixture, EXPECTED
    from core.story_catalog import inspect_bundle
    from core.story_player import StoryAction
    from core.control_center import ControlCenter
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    assert app.platformName()=='windows' and D.acquire_process_instance()
    assert Path(D.CONFIG_PATH).parent==root
    p = D.GugugagaSkel(dict(D.DEFAULT_CONFIG,auto_play=False,continuous_play=False,
        companion=False,sleep_after=0,context_companion=False,idle_talk=False,bubble=False))
    p.input_watcher.available = False
    p._greeted = True
    p.setAttribute(Qt.WA_ShowWithoutActivating)
    p.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
    checks = []

    def frame(dt):
        p.engine.step(dt)
        p._render()
        p.update()
        app.processEvents()
        assert not p._frame.isNull() and p.isVisible()

    def mark(name):
        print(name,flush=True)
        checks.append(name)

    try:
        p.show()
        p.timer.stop()
        p.context_timer.stop()
        p.gaze_timer.stop()
        frame(0)
        assert p.height_px==180
        for key in ['snack','fishing','sleep']:
            folder,source,anchor,info = fixture(root,key)
            (folder/'story.json').write_text(json.dumps(info))
            b = inspect_bundle(folder,source,anchor)
            p.stories[b.name] = b
            p.rig._seq_meta[b.name] = dict(store=(40,40),disp=(40,40),pos=(90,90),count=b.count)
            p.rig.seqs[b.name] = [Image.open(f).convert('RGBA') for f in sorted(folder.glob('f_*.png'))]
            if key=='sleep':
                p.cfg.update(auto_play=True,sleep_variant='blanket')
                p._fall_asleep(True)
                p._asleep_at -= 4
                p._sleep_chain_step()
                frame(1.1)
                assert p.engine.action is p._sleep_story and p._sleep_story.segment[0]=='loop'
                p.wake()
                frame(1.)
                assert p.engine.action.ending=='wake'
                frame(3.)
                assert not p.sleeping and not p.engine.hold
                p.cfg.update(auto_play=False)
                mark('Synthetic sleep interrupted and woke once')
                continue
            for ending in (['hide'] if key=='snack' else EXPECTED[key]):
                clip = StoryAction(b,None if key=='snack' else ending)
                assert p.play(clip,D.Priority.CLICK,force=True)
                frame(1.25)
                if key=='snack':
                    local = QPointF(110,110)
                    for kind,buttons in [(QEvent.MouseButtonPress,Qt.LeftButton),(QEvent.MouseButtonRelease,Qt.NoButton)]:
                        app.sendEvent(p,QMouseEvent(kind,local,QPointF(p.mapToGlobal(local.toPoint())),
                                      Qt.LeftButton,buttons,Qt.NoModifier))
                    frame(.75)
                else:
                    frame(2.75)
                assert clip.segment[0]==ending
                assert p._frame.pixelColor(110,110).red()==100+b.ranges[ending][0]
                time.sleep(.08)
                frame(2.5)
                assert clip.finished
                mark('Synthetic '+key+' / '+ending)
        now = datetime(2026,12,13,23,59,59)
        p.schedule.local_now = lambda:now
        p.rig.load_seq('hidden_bouquet')
        panel = p._controls = ControlCenter(p)
        panel.setAttribute(Qt.WA_ShowWithoutActivating)
        panel.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
        panel.tabs.setCurrentWidget(panel.pages['records'])
        panel.show()
        app.processEvents()
        panel.garden_button.click()
        for i in range(4):
            now += timedelta(days=1)
            p._visit_plant()
        panel.garden_button.click()
        clip = p.engine.action
        assert clip.name=='hidden_bouquet'
        for i in range(32):
            frame(clip.duration/32)
            time.sleep(.025)
        frame(.1)
        panel.refresh()
        assert p.plant.data['delivered'] and panel.records_view.items.count()==1
        assert p.records.clear('diary')
        panel.refresh()
        assert not panel.records_view.days.count() and panel.records_view.items.count()==1
        assert not app.activeWindow()
        mark('Existing bouquet / simulated dates / cleared diary without losing gift')
    finally:
        p.close()
        assert p.stop_warmup()
        (output/'result.json').write_text(json.dumps(checks,indent=2),encoding='utf8')


if __name__=='__main__':
    main()
