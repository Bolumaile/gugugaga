"""Keep an isolated current-source pet visible while recording physical display changes."""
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
    parser.add_argument('--duration',type=float,default=900)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    if args.duration<=0:parser.error('duration must be positive')
    os.environ['GUGUGAGA_RUNTIME_DIR']=str(args.output/'runtime')
    from PySide6.QtCore import QTimer, QPoint
    from PySide6.QtWidgets import QApplication
    from core.native_capture import capture_window, content_fraction
    import gugugaga_skel as D
    app=QApplication([]);app.setQuitOnLastWindowClosed(False)
    pet=D.GugugagaSkel(dict(D.DEFAULT_CONFIG,auto_play=False,idle_talk=False,companion=False,sleep_after=0,bubble=False))
    pet._greeted=True;pet.setWindowTitle(D.NAME+' [屏幕测试]');pet.show()
    secondary=app.screens()[-1];area=secondary.availableGeometry()
    pet.move(area.x()+area.width()//2-pet.width()//2,area.bottom()+1-pet.height()-8)
    started=time.monotonic();previous=None;count=0
    stream=(args.output/'events.jsonl').open('w',encoding='utf-8')
    def sample():
        nonlocal previous,count
        screens=[dict(name=s.name(),dpr=s.devicePixelRatio(),geometry=s.geometry().getRect(),work=s.availableGeometry().getRect()) for s in app.screens()]
        selected=app.screenAt(pet.mapToGlobal(QPoint(pet.width()//2,pet.height()//2)))
        row=dict(seconds=time.monotonic()-started,pid=os.getpid(),screens=screens,
                 window_screen=None if selected is None else selected.name(),
                 window_dpr=pet.devicePixelRatioF(),window=pet.geometry().getRect(),
                 fits=selected is not None and selected.availableGeometry().contains(pet.geometry()),
                 preferred_height=pet.cfg['height'],actual_height=pet.height_px)
        identity=(screens,row['window'],row['window_dpr'])
        if identity!=previous:
            image=capture_window(int(pet.winId()),os.getpid())
            row['capture_fraction']=content_fraction(image)
            image.save(args.output/f'event-{count}.png');count+=1;previous=identity
            stream.write(json.dumps(row,ensure_ascii=True)+'\n');stream.flush()
            print(json.dumps(row,ensure_ascii=True),flush=True)
        (args.output/'current.json').write_text(json.dumps(row,ensure_ascii=True,indent=2),encoding='utf-8')
        command=args.output/'command.json'
        if command.is_file():
            data=json.loads(command.read_text(encoding='utf-8'));command.unlink()
            if data.get('action')=='finish':
                pet._quit()
        if time.monotonic()-started>=args.duration:pet._quit()
    errors=[]
    def checked_sample():
        try:
            sample()
        except Exception as exc:
            errors.append(str(exc));stream.write(json.dumps(dict(kind='error',error=str(exc)))+'\n');stream.flush()
            pet._quit()
    timer=QTimer();timer.timeout.connect(checked_sample);timer.start(500)
    app.aboutToQuit.connect(pet.stop_warmup)
    app.exec();timer.stop();stream.close();pet.stop_warmup();pet.close()
    return int(bool(errors))


if __name__=='__main__':
    sys.exit(main())
