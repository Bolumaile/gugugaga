"""B01. Walk left from a real right-hand display without altering the user's pet."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def require(value, message):
    if not value:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    runtime = Path(tempfile.mkdtemp(prefix='runtime-', dir=output))
    os.environ['GUGUGAGA_RUNTIME_DIR'] = str(runtime)
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QCursor
    from PySide6.QtWidgets import QApplication
    from core.sequence_catalog import SPECS
    from core.window_geometry import capture_placement
    import gugugaga_skel as host

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    require(app.platformName() == 'windows', 'Requires a real Windows desktop')
    require(Path(host.CONFIG_PATH).parent == Path(host.STATE_PATH).parent == runtime,
            'Storage isolation failed')
    require(host.acquire_process_instance(), 'Instance lock unavailable. No pet launched.')
    require(not host.is_fullscreen_video(), 'Fullscreen application present')
    primary = app.primaryScreen()
    left = primary.availableGeometry()
    candidates = [s for s in app.screens() if s != primary
                  and s.availableGeometry().left() == left.right() + 1
                  and s.devicePixelRatio() == primary.devicePixelRatio() == 1.]
    require(candidates, 'Requires a right-hand adjoining display at 100% on both screens')
    secondary = candidates[0]
    right = secondary.availableGeometry()
    report = dict(work=[left.getRect(), right.getRect()], scale=[1., 1.],
                  pool=['walk_left'], input='automatic playback', checks=[], walks=[])
    started = time.monotonic()
    pet = None

    def check(condition, label):
        require(condition, label)
        report['checks'].append(label)
        print(label, flush=True)

    def create(cfg):
        window = host.GugugagaSkel(cfg)
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        window.setWindowFlag(Qt.WindowDoesNotAcceptFocus, True)
        window.setWindowFlag(Qt.WindowTransparentForInput, True)
        window.input_watcher.available = False
        window.context_timer.stop()
        window.gaze_timer.stop()
        window._greeted = True
        window._roam_after = 0
        window.CONTINUOUS_PLAY_SEQS = tuple(
            row for row in window.CONTINUOUS_PLAY_SEQS if row[0] == 'walk_left')
        return window

    def close(window):
        window.bubble.close()
        window.close()
        require(window.stop_warmup(), 'Could not shut down workers')

    def walk(trial):
        pet.show()
        pet.say('散步中', 16000)
        check(pet.pos() == origin and right.contains(pet.geometry()), f'anchor {trial}')
        begin, end = SPECS['walk_left'].movement
        trajectory = []
        report['walks'].append(trajectory)
        captured = set()
        action = None
        deadline = min(time.monotonic() + 15, started + 38)
        while True:
            app.processEvents()
            require(time.monotonic() < deadline, 'Timeout waiting for walking animation')
            require(pet.isVisible() and not pet._closing and not pet._quiet, 'Window interrupted')
            require(not app.activeWindow(), 'Unexpected activation')
            current = pet.engine.action
            if current is not None:
                if action is None:
                    action = current
                    check(action.name == 'walk_left' and action.priority == host.Priority.AUTONOMOUS,
                          f'autonomous walking clip {trial}')
                if action is not current:
                    break
                frame = action.elapsed * action.fps
                if not trajectory or trajectory[-1][1] != frame:
                    bubble = pet.bubble.geometry()
                    trajectory.append([round(time.monotonic() - started, 3), frame,
                                       pet.x(), pet.y(), bubble.getRect()])
                    require(pet.bubble.isVisible() and (left.contains(bubble) or right.contains(bubble)),
                            'Bubble outside a work area')
                    require(left.united(right).contains(pet.geometry()) and
                            pet.y() >= max(left.top(), right.top()) and
                            pet.geometry().bottom() <= min(left.bottom(), right.bottom()),
                            'Window outside the shared work area')
                    for sample in (3, begin, 12, 16, 20, end, end + 2):
                        if frame >= sample and sample not in captured:
                            path = output / f'walk-{trial}-{sample:02}.png'
                            require(pet._frame.save(str(path)), 'Frame export failed')
                            captured.add(sample)
                    if frame >= end + 3:
                        break
            time.sleep(.004)
        before = [r[2:4] for r in trajectory if r[1] < begin]
        after = [r[2:4] for r in trajectory if r[1] >= end]
        check(before and all(pos == [origin.x(), origin.y()] for pos in before),
              f'stationary before first step {trial}')
        check(len(after) > 1 and all(pos == after[0] for pos in after),
              f'stationary after last step {trial}')
        check(any(x < right.left() < x + pet.width() for _, _, x, _, _ in trajectory),
              f'walked across the seam {trial}')
        check(left.contains(pet.geometry()) and app.screenAt(pet.geometry().center()) == primary,
              f'arrived on primary {trial}')
        pet._persist_position()
        check(pet.cfg['placement'] == anchor and host.load_config()['placement'] == anchor,
              f'placement unchanged {trial}')

    try:
        pet = create(dict(host.DEFAULT_CONFIG, roaming_mode='explore', auto_play=True,
                          continuous_play=True, bubble=True, idle_talk=False, companion=False,
                          context_companion=False, sleep_after=0))
        check(pet.height_px == 180, '180 px')
        low = max(left.top(), right.top()) + 64
        high = min(left.bottom(), right.bottom()) + 1 - pet.height() - 64
        require(high >= low, 'No sufficiently tall shared edge')
        # Pick the end farther from the pointer. Never move or save the pointer.
        y = max((low, high), key=lambda a: abs(a + pet.height() // 2 - QCursor.pos().y()))
        origin = QPoint(right.left(), y)
        anchor = capture_placement(pet._screen_identifier(secondary), right.getRect(),
                                   (pet.width(), pet.height()), (origin.x(), origin.y()),
                                   (pet.rig.pad_l + pet.rig.w // 2, pet.rig.pad_t + pet.rig.h))
        report['origin'] = [origin.x(), origin.y()]
        pet.cfg['placement'] = dict(anchor)
        pet._place_initial()
        check(pet._save_settings(), 'isolated anchor saved')
        walk(1)
        close(pet)
        pet = None
        reloaded = host.load_config()
        check(reloaded['placement'] == anchor and reloaded['roaming_mode'] == 'explore',
              'anchor and mode retained after close')
        pet = create(reloaded)
        walk(2)
        pet.return_to_placement()
        app.processEvents()
        check(pet.pos() == origin and right.contains(pet.geometry()), 'return to placement')
        check(not app.activeWindow(), 'no focus stolen')
    except Exception as exc:
        report['error'] = str(exc)
        raise
    finally:
        try:
            if pet is not None:
                close(pet)
        finally:
            report['seconds'] = round(time.monotonic() - started, 3)
            (output / 'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
