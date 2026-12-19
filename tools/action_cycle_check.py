"""Native action-cycle evidence; each clip must finish ten real-time plays."""
from collections import Counter
import math


class EvidenceLog:
    """Persist native samples and make the completed record available to gates."""
    def __init__(self, path):
        from pathlib import Path
        self.path = Path(path)
        self.stream = self.path.open('w', encoding='utf-8')

    def append(self, row):
        import json
        self.stream.write(json.dumps(row, ensure_ascii=False) + '\n')
        self.stream.flush()

    def read_rows(self):
        import json
        self.stream.flush()
        # Read only after the final memory sample. Keeping history in this
        # process during sampling measures the test's growing list as pet RAM.
        return [json.loads(line) for line in self.path.read_text(encoding='utf-8').splitlines()]

    def close(self):
        self.stream.close()


def validate_cycles(rows, names):
    if any(row.get('kind')=='error' for row in rows):
        raise ValueError('Interrupted or failed measurement')
    if any(row.get('quiet') is not False for row in rows if row.get('kind')=='sample'):
        raise ValueError('Fullscreen state was not controlled throughout playback')
    cycles=[row for row in rows if row.get('kind')=='cycle']
    identities=set()
    pids=set()
    for row in cycles:
        identity=(row['name'],row['round'])
        if identity in identities:
            raise ValueError('Duplicate completed-play evidence')
        identities.add(identity)
        pids.add(row['pid'])
        if row['window_pid']!=row['pid']:
            raise ValueError('Wrong process/window ownership')
        if (any(not math.isfinite(row[k]) for k in ('elapsed','expected','load_seconds'))
            or row['expected']<=0 or not row['expected']-.05<=row['elapsed']<=row['expected']+5
            or not 0<=row['load_seconds']<5 or row['frames_seen']<3):
            raise ValueError('Clip did not complete real-time playback within the loading deadline')
    if len(pids)!=1:
        raise ValueError('Measurement must belong to one process')
    counts=Counter(row['name'] for row in rows if row.get('kind')=='cycle')
    if any(counts[name]<10 for name in names):
        raise ValueError('Each requested action needs ten completed plays')
    return {name:counts[name] for name in names}


def main():
    import argparse
    import hashlib
    import json
    import os
    from pathlib import Path
    import statistics
    import sys
    import time

    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if os.environ.get('QT_QPA_PLATFORM')=='offscreen':
        parser.error('This check requires a real desktop')
    root=Path(__file__).resolve().parent.parent
    sys.path.insert(0,str(root))
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    os.environ['GUGUGAGA_RUNTIME_DIR']=str(output/'runtime')
    for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
        os.environ[key]='1'
    from PySide6.QtWidgets import QApplication
    from core.diagnostics import ProcessMetrics,inventory_digest,summarize
    from core.native_capture import capture_window,content_fraction
    from core import actions_skel as A
    import gugugaga_skel as D

    # Match perf_scenario's controlled foreground input. A full-screen app on
    # the user's desktop otherwise cancels pending clips by design, making a
    # resource check measure unrelated desktop activity. Product quiet-mode
    # cancellation remains covered by sequence_loading_check.
    D.is_fullscreen_video = lambda: False

    names=['stretch','drink_water','blow_bubbles','scarf_nuzzle','march_in_place','watch_paper_plane']
    factories={factory().name:factory for _,factory in A.MENU_LIVE}
    app=QApplication([]);app.setQuitOnLastWindowClosed(False)
    pet=None
    evidence=EvidenceLog(output/'samples.jsonl')
    start=time.monotonic()
    baseline=None
    metric=ProcessMetrics()
    last_sample=0
    phase='warmup'
    def emit(row):
        evidence.append(row)
    def pump():
        nonlocal last_sample
        if (output/'stop').exists():
            raise RuntimeError('Stopped by user; incomplete measurement cannot pass')
        app.processEvents()
        now=time.monotonic()
        if now-last_sample>=.5:
            row=metric.sample(pet.winId())
            row.update(kind='sample',phase='stable' if phase in ('before','after') else phase,
                       comparison_stage=phase,stable_seconds=now-(baseline or start),
                       height=pet.height_px,visible=pet.isVisible(),
                       quiet=pet._quiet,
                       action=getattr(pet.engine.action,'name',None),
                       sequence_cache=pet._loader.memory_snapshot())
            emit(row);last_sample=now
        time.sleep(.005)
    def wait(seconds,predicate=None):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            pump()
            if predicate is not None and predicate():return
        if predicate is not None and not predicate():
            raise RuntimeError('Timed out waiting for required state')
    def play(name,round_index,kind='cycle'):
        action=factories[name]()
        requested=time.monotonic()
        pet.do_action(factories[name])
        wait(5,lambda:getattr(pet.engine.action,'name',None)==name)
        begun=time.monotonic();load_seconds=begun-requested
        observed=set();captured=False
        while pet.engine.action is not None:
            if pet.engine.action.name!=name:
                raise RuntimeError('Playback was interrupted: '+name)
            frame=pet.engine.nested().get('__frame',{})
            if frame.get('seq')==name:observed.add(int(frame['idx']))
            if not captured and time.monotonic()-begun>.5:
                image=capture_window(int(pet.winId()),os.getpid())
                if content_fraction(image)<=.03:raise RuntimeError('Empty native capture')
                if kind=='warmup_play':image.save(output/(name+'.png'))
                captured=True
            if time.monotonic()-begun>action.duration+5:
                raise RuntimeError('Clip failed to return to idle: '+name)
            pump()
        owner=metric.sample(pet.winId())
        emit(dict(kind=kind,name=name,round=round_index,elapsed=time.monotonic()-begun,
                  expected=action.duration,load_seconds=load_seconds,frames_seen=len(observed),
                  pid=owner['pid'],window_pid=owner['window_pid']))
    try:
        pet=D.GugugagaSkel(dict(D.DEFAULT_CONFIG,height=180,auto_play=False,idle_talk=False,
                              companion=False,bubble=False,context_companion=False,
                              sleep_after=0,yawn_after=0))
        pet._greeted=True;pet.show()
        pet.setWindowTitle(D.NAME+' [动作循环验收]')
        area=app.primaryScreen().availableGeometry()
        pet.move(area.x()+32,area.bottom()+1-pet.height()-8)
        emit(dict(kind='metadata',pid=os.getpid(),names=names,controlled=True,fullscreen=False,
                  inventory=inventory_digest(root/'rig'),
                  source_sha256={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in [root/'gugugaga_skel.py']+sorted((root/'core').glob('*.py'))}))
        wait(180,pet.resources_idle)
        for name in names:play(name,-1,'warmup_play')
        wait(10)
        phase='before';baseline=time.monotonic();wait(60)
        phase='cycling'
        for round_index in range(10):
            if round_index==5:
                pet.hide();wait(2);pet.show();wait(.3)
                if pet._pending_action is not None or pet.engine.action is not None:
                    raise RuntimeError('Restore replayed a stale action')
                emit(dict(kind='intervention',operation='hide_restore',passed=True))
                # Rebuilding the real rig clears old-size frames. Immediately
                # request a new clip before background warming, as a user can.
                for height in (260,400,180):
                    pet.set_height(height)
                    play('watch_paper_plane',-height,'cold_resize_play')
                    wait(180,pet.resources_idle)
                emit(dict(kind='intervention',operation='resize_cold_reload',passed=True))
            for name in names:play(name,round_index)
        wait(180,pet.resources_idle);wait(10)
        phase='after';wait(60)
        rows=evidence.read_rows()
        counts=validate_cycles(rows,names)
        for row in rows:
            if row.get('kind')=='sample' and row.get('comparison_stage') in ('before','after'):
                if row['height']!=180:raise RuntimeError('Memory comparison used different sizes')
        report=summarize(rows)
        if report['memory_alert']:raise RuntimeError('Memory recovery exceeded the original 10MiB gate')
        report.update(completed_plays=counts,interventions=[r for r in rows if r.get('kind')=='intervention'])
        emit(dict(kind='complete',completed_plays=counts))
        (output/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,ensure_ascii=True),flush=True)
        return 0
    except Exception as exc:
        emit(dict(kind='error',error=str(exc)))
        print(str(exc),file=sys.stderr)
        return 1
    finally:
        if pet is not None:
            pet.timer.stop();pet.stop_warmup();pet.bubble.close();pet.close()
        evidence.close()


if __name__=='__main__':
    raise SystemExit(main())
