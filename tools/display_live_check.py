"""Actual Qt screens/window/DPR capture; never substitutes invented screen geometry."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if os.environ.get('QT_QPA_PLATFORM')=='offscreen':
        parser.error('Real display check cannot use offscreen')
    args.output.mkdir(parents=True,exist_ok=True)
    os.environ['GUGUGAGA_RUNTIME_DIR']=str(args.output/'runtime')
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QPoint
    from core.native_capture import capture_window, content_fraction
    import gugugaga_skel as D
    app=QApplication([]);app.setQuitOnLastWindowClosed(False)
    pet=D.GugugagaSkel(dict(D.DEFAULT_CONFIG,auto_play=False,idle_talk=False,
                          companion=False,sleep_after=0,bubble=True))
    pet._greeted=True;pet.show()
    results=[]
    def wait(seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            app.processEvents();time.sleep(.01)
    try:
        for index,screen in enumerate(app.screens()):
            area=screen.availableGeometry()
            for height in (180,260,400):
                pet.move(area.x()+area.width()//2-pet.width()//2,
                         area.bottom()+1-pet.height()-8)
                wait(.3)
                pet.set_height(height);pet._snap_to_ground();wait(.4)
                pet.say('多屏显示测试',2000);wait(.1)
                actual=app.screenAt(pet.mapToGlobal(QPoint(pet.width()//2,pet.height()//2)))
                pixels=capture_window(int(pet.winId()),os.getpid())
                dpr=pet.devicePixelRatioF()
                checks=dict(screen=actual is screen,
                            fits=area.contains(pet.geometry()),
                            mask=pet._mask_bool.shape==(pet.height(),pet.width()),
                            frame_logical=pet._frame.width()==pet.width() and pet._frame.devicePixelRatio()==1,
                            capture=content_fraction(pixels)>.03,
                            physical_width=abs(pixels.width-pet.width()*dpr)<=2,
                            physical_height=abs(pixels.height-pet.height()*dpr)<=2,
                            bubble=area.contains(pet.bubble.geometry()))
                path=args.output/f'screen-{index}-{height}.png'
                pixels.save(path)
                results.append(dict(name=screen.name(),screen_dpr=screen.devicePixelRatio(),
                                    window_dpr=dpr,height=height,logical_window=pet.geometry().getRect(),
                                    physical_image=list(pixels.size),checks=checks))
                print(json.dumps(results[-1],ensure_ascii=True),flush=True)
                pet.bubble.hide()
    finally:
        pet.stop_warmup();pet.bubble.close();pet.close()
    (args.output/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    return int(any(not all(row['checks'].values()) for row in results))


if __name__=='__main__':
    sys.exit(main())
