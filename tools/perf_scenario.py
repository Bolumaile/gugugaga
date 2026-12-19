"""Controlled owned-window measurements with stable-duration sampling after warmup."""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import statistics
import sys
import time
import hashlib

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for name in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[name] = '1'


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--duration', type=float, default=30)
    parser.add_argument('--height', type=int, default=180)
    parser.add_argument('--scenario', choices=['idle','typing','sleep','hidden','resize'], default='idle')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--warmup-timeout', type=float, default=180)
    parser.add_argument('--slot',type=int,choices=range(5))
    args = parser.parse_args()
    if args.duration <= 0 or not 180 <= args.height <= 900:
        parser.error('duration must be positive; height must be 180..900')
    # A queued job can already be cancelled when the process starts. Honour
    # that before creating a window or scanning the entire animation library.
    stop_file = args.output.with_suffix('.stop')
    stop_reason = 'Sampling stopped at the user request'
    if stop_file.is_file():
        args.output.write_text(json.dumps(dict(kind='error', error=stop_reason))+'\n',
                               encoding='utf-8')
        print(stop_reason, file=sys.stderr)
        return 1
    started = time.monotonic()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    import PySide6
    import gugugaga_skel as D
    from core import actions_skel as A
    from core.diagnostics import ProcessMetrics, inventory_digest, write_report
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fixture = args.output.parent/(args.output.stem+'-runtime')
    fixture.mkdir(exist_ok=True)
    D.CONFIG_PATH = str(fixture/'skel_config.json')
    D.STATE_PATH = str(fixture/'pet_state.json')
    D.is_fullscreen_video = lambda: False
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    cfg = dict(D.DEFAULT_CONFIG, height=args.height, auto_play=False, idle_talk=False,
               bubble=False, companion=False, sleep_after=0, yawn_after=0)
    pet = D.GugugagaSkel(cfg)
    pet.setWindowTitle(D.NAME+' [性能测试]')
    pet._greeted = True
    pet._greet_left = 0
    pet._pc_idle = lambda: 0
    pet._render()
    pet.show()
    if args.slot is not None:
        area=app.primaryScreen().availableGeometry()
        pet.move(area.x()+32+args.slot*520,area.bottom()+1-pet.height()-8)
    app.processEvents()
    first_frame = (time.monotonic()-started)*1000
    ticks = deque(maxlen=4096)
    tick_total = 0
    original_tick = pet._tick
    pet.timer.timeout.disconnect(original_tick)
    def timed_tick():
        nonlocal tick_total
        begin = time.perf_counter()
        original_tick()
        ticks.append((time.perf_counter()-begin)*1000)
        tick_total += 1
    pet.timer.timeout.connect(timed_tick)
    metrics = ProcessMetrics()
    output = args.output.open('w', encoding='utf-8')
    def emit(row):
        output.write(json.dumps(row, ensure_ascii=True)+'\n')
        output.flush()
    source_files=[ROOT/'gugugaga_skel.py',ROOT/'gugugaga.py']+sorted((ROOT/'core').glob('*.py'))
    source_hashes={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files}
    emit(dict(kind='metadata', controlled=True, scenario=args.scenario, height=args.height,
              first_frame_ms=first_frame, qt=PySide6.__version__, pid=os.getpid(),
              source_hashes=source_hashes,slot=args.slot,
              inventory=inventory_digest(ROOT/'rig'),
              screens=[dict(name=s.name(), dpr=s.devicePixelRatio(), geometry=s.geometry().getRect())
                       for s in app.screens()]))
    stable_at = None
    scene_at = None
    resize_i = 0
    errors = []
    hidden_start = None
    def sample():
        nonlocal stable_at, scene_at, resize_i, tick_total, hidden_start
        try:
            now = time.monotonic()
            if stop_file.is_file():
                raise RuntimeError(stop_reason)
            if hasattr(pet, 'resources_idle'):
                ready = pet.resources_idle()
            else:
                ready = all(pet.rig.seqs.get(n) is not None for n in pet.rig.seqs)
            if scene_at is None and ready:
                if args.scenario == 'hidden':
                    hidden_start=(time.time(),pet.state.energy)
                    pet.hide()
                elif args.scenario == 'sleep':
                    pet._sleep_now()
                elif args.scenario == 'typing':
                    pet.play(A.typing_loop(), force=True)
                    pet._maybe_companion = lambda: None
                scene_at = now
            transition = 6.5 if args.scenario=='sleep' else .3 if args.scenario=='typing' else 0
            if stable_at is None and scene_at is not None and now-scene_at >= transition:
                stable_at = now
                ticks.clear()
                tick_total = 0
            if stable_at is None and now-started > args.warmup_timeout:
                raise RuntimeError('Resource warmup did not complete')
            if (args.scenario=='resize' and stable_at is not None and
                now-stable_at >= 5 and resize_i < 20):
                # End at the starting height: comparing 180px before with 260px
                # after confuses legitimate frame storage with a leak.
                pet.set_height(args.height if resize_i==19 else (260,400,260,180)[resize_i % 4])
                resize_i += 1
            row = metrics.sample(pet.winId())
            row.update(kind='sample', phase='stable' if stable_at is not None else 'warmup',
                       scenario=args.scenario, controlled=True,
                       stable_seconds=0 if stable_at is None else now-stable_at,
                       warmup_complete=ready, tick_count=tick_total,
                       visible=pet.isVisible(), sleeping=pet.sleeping,
                       action_name=getattr(pet.engine.action,'name',None),
                       actual_height=pet.height_px, resize_operations=resize_i,
                       sequence_cache=pet._loader.memory_snapshot(),
                       tick_p50_ms=statistics.median(ticks) if ticks else None,
                       tick_p95_ms=sorted(ticks)[int((len(ticks)-1)*.95)] if ticks else None)
            if args.scenario=='resize':
                row['resize_stage']='before' if resize_i==0 else (
                    'after' if resize_i==20 and pet.resources_idle() else 'changing')
            emit(row)
            if stable_at is not None and now-stable_at >= args.duration:
                if args.scenario=='hidden':
                    from core.state import ENERGY_AWAKE
                    pet.show()
                    expected=max(0,hidden_start[1]-(time.time()-hidden_start[0])*ENERGY_AWAKE/60)
                    restored=dict(kind='restore',visible=pet.isVisible(),
                                  bubble_visible=pet.bubble.isVisible(),pending=pet._pending_action is not None,
                                  action_name=getattr(pet.engine.action,'name',None),
                                  timer_interval=pet.timer.interval(),timer_active=pet.timer.isActive(),
                                  energy=pet.state.energy,expected_energy=expected)
                    emit(restored)
                    if (not restored['visible'] or restored['bubble_visible'] or restored['pending'] or
                        restored['action_name'] is not None or not restored['timer_active'] or
                        restored['timer_interval']!=16 or abs(restored['energy']-expected)>.1):
                        raise RuntimeError('Hidden restore failed lifecycle/state-time checks')
                app.quit()
        except Exception as exc:
            errors.append(str(exc))
            emit(dict(kind='error', error=str(exc)))
            app.quit()
    timer=QTimer()
    timer.timeout.connect(sample)
    timer.start(500)
    app.aboutToQuit.connect(pet.stop_warmup)
    app.exec()
    timer.stop()
    pet.stop_warmup()
    pet.timer.stop()
    pet.gaze_timer.stop()
    pet.bubble.close()
    pet.close()
    if not errors and (stable_at is None or time.monotonic()-stable_at < args.duration):
        errors.append('Sampling was interrupted before the required stable duration')
        emit(dict(kind='error',error=errors[-1]))
    if not errors:
        emit(dict(kind='complete', stable_seconds=time.monotonic()-stable_at,
                  pid=os.getpid(), resize_operations=resize_i))
    output.close()
    if errors:
        print(errors, file=sys.stderr)
        return 1
    report=write_report(args.output, args.duration)
    print(json.dumps(report, ensure_ascii=True))
    return 1 if args.duration >= 1800 and report['memory_alert'] else 0


if __name__=='__main__':
    sys.exit(main())
