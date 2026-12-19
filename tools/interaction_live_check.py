"""P0 Windows smoke test. Real windows, synthetic Qt input and an injected focus clock."""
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
    from PySide6.QtCore import QPoint, QPointF, Qt, QEvent
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    from core.control_center import ControlCenter
    from core.flight_layout import FlightLayout, FlightScreen
    from core.motion_preferences import PRESETS
    import gugugaga_skel as host

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    require(app.platformName() == 'windows', 'Requires the Windows desktop')
    require(Path(host.CONFIG_PATH).parent == Path(host.STATE_PATH).parent == runtime,
            'Storage isolation failed')
    require(host.acquire_process_instance(), 'Instance lock unavailable. No pet launched.')
    screens = app.screens()
    areas = [s.availableGeometry() for s in screens]
    monitors = [FlightScreen(s.geometry().getRect(), a.getRect(), s.devicePixelRatio())
                for s, a in zip(screens, areas)]
    report = {'screens': [vars(s) for s in monitors], 'input': 'Qt events',
              'focus_clock': 'injected', 'trajectory': [], 'events': [], 'checks': []}
    started = time.monotonic()
    phase = 'focus'
    stamp = 1000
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
        window.show()
        return window

    def close(window):
        window.bubble.close()
        window.close()
        require(window.stop_warmup(), 'Could not shut down workers')

    def wait_for(predicate, seconds, label):
        deadline = min(started + 48, time.monotonic() + seconds)
        while True:
            app.processEvents()
            require(not pet._closing and pet.isVisible(), 'Window closed during test')
            require(not app.activeWindow(), 'Unexpected activation')
            require(not pet._quiet, 'Fullscreen application present')
            require(not pet.bubble.isVisible(), 'Bubble appeared while disabled')
            if predicate():
                return
            require(time.monotonic() < deadline, 'Timeout: ' + label)
            time.sleep(.004)

    def wait(seconds):
        until = time.monotonic() + seconds
        wait_for(lambda: time.monotonic() >= until, seconds + 1, 'settling')

    def mouse(kind, pos, milliseconds=30):
        nonlocal stamp
        stamp += milliseconds
        button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
        buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
        event = QMouseEvent(kind, QPointF(pet.mapFromGlobal(pos)), QPointF(pos),
                            button, buttons, Qt.NoModifier)
        event.setTimestamp(stamp)
        app.sendEvent(pet, event)

    def center():
        return pet.mapToGlobal(pet.rect().center())

    def gesture(label, target):
        report.setdefault('gestures', []).append(dict(
            label=label, expected=target.toTuple(), actual=center().toTuple(),
            window=pet.geometry().getRect(), scale=pet.devicePixelRatioF(),
            pull=pet._sling_pull, armed=pet._sling_armed, dragging=pet.dragging,
            display_pending=pet._display_watch.timer.isActive(),
            layout_changed=pet._screen_layout()!=pet._last_screen_layout))

    def sample():
        elapsed = round(time.monotonic() - started, 3)
        if phase != 'focus':
            report['trajectory'].append([elapsed, phase, pet.x(), pet.y()])
            return
        current = pet.engine.action
        scene = getattr(current, 'scene_kind', None)
        actual = getattr(current, 'name', None)
        selected = pet._continuous_next
        rendered = pet.engine.nested().get('__frame', {}).get('seq')
        row = [selected[0] if selected else None, actual, scene, rendered]
        events = report['events']
        if not events or events[-1][1:] != row:
            events.append([elapsed, *row])

    try:
        require(len(screens) > 1, 'A second display is required')
        require(not host.is_fullscreen_video(), 'Fullscreen application present')
        pet = create(dict(host.DEFAULT_CONFIG, bubble=False, focus_minutes=1,
                          auto_play=True, continuous_play=True, context_companion=True,
                          companion=False, idle_talk=False, sleep_after=0))
        pet.timer.timeout.connect(sample)
        check(pet.height_px == 180, '180 px')
        clock = [0.]
        pet.focus.clock = lambda: clock[0]
        pet.start_focus_session('focus')
        wait(.15)
        clock[0] += 60.
        pet._focus_tick()
        check(pet._scenes.current() == 'focus_complete', 'focus completion selected')
        wait_for(lambda: getattr(pet.engine.action, 'name', None) == 'self_award',
                 9, 'award start')
        check(pet.engine.action.scene_kind == 'focus_complete', 'award without bubble')
        wait(.35)
        check(pet._frame.save(str(output / 'award.png')), 'award frame')
        wait_for(lambda: getattr(pet.engine.action, 'name', None) != 'self_award',
                 14, 'next animation')
        wait(.25)
        events = report['events']
        first = next(i for i, row in enumerate(events) if row[2] == 'self_award' and row[4])
        check(all(row[2] and row[4] for row in events[first:])
              and events[-1][2] != 'self_award', 'continuous handoff without idle')
        phase = 'place'
        size = pet.width(), pet.height()
        links = FlightLayout(monitors, size).links
        primary = screens.index(app.primaryScreen())
        options = [(high-low, axis, sign, low, high, src, dst)
                   for (bounds, axis, sign), entries in links.items()
                   for low, high, src, dst, _ in entries
                   if src == monitors[primary] and high-low > size[1-axis] * max(src.scale, dst.scale)]
        require(options, 'No traversable shared edge on primary display')
        _, axis, sign, low, high, src, dst = max(options, key=lambda item: item[0])
        along = (low + high) / 2

        def launch_position(monitor, direction):
            values = [0, 0]
            edge = monitor.work[axis] + (monitor.work[axis+2] if direction > 0 else 0)
            values[axis] = edge - direction * (size[axis] // 2 + 155)
            values[1-axis] = round(monitor.logical(1-axis, along))
            return QPoint(*values)

        direction = QPoint(sign, 0) if axis == 0 else QPoint(0, sign)
        destination = launch_position(src, sign)
        mouse(QEvent.MouseButtonPress, center())
        mouse(QEvent.MouseMove, destination, 500)
        mouse(QEvent.MouseButtonRelease, destination, 250)
        wait_for(lambda: not pet._drag_motion.active, 3, 'gentle placement')
        gesture('gentle placement',destination)
        check(center() == destination and pet.geometry().bottom() < areas[primary].bottom()
              and pet._drag_motion.flight is None, 'gentle release in midair')
        phase = 'throw'
        mouse(QEvent.MouseButtonPress, center())
        mouse(QEvent.MouseMove, destination + direction * 55, 17)
        mouse(QEvent.MouseButtonRelease, destination + direction * 110, 20)
        throw = pet._drag_motion.flight
        check(throw is not None and throw.start_bounds == src.bounds(size), 'fast drag launch')
        other = monitors.index(dst)
        wait_for(lambda: throw.end_bounds == dst.bounds(size)
                 and areas[other].contains(pet.geometry()), 3, 'primary to secondary')
        check(app.screenAt(center()) == screens[other] and pet._drag_motion.flying,
              'primary to secondary in flight')
        phase = 'catch'
        caught = center()
        mouse(QEvent.MouseButtonPress, caught)
        wait(.15)
        check(pet.dragging and not pet._drag_motion.flying and center() == caught
              and pet._drag_motion.flight is None, 'caught in flight')
        target = launch_position(dst, -sign)
        if (target - caught).manhattanLength() <= 10:
            target += direction * 25
        mouse(QEvent.MouseMove, target, 400)
        mouse(QEvent.MouseButtonRelease, target, 250)
        wait_for(lambda: not pet._drag_motion.active, 3, 'secondary placement')
        check(center() == target, 'repositioned after catch')
        phase = 'sling'
        mouse(QEvent.MouseButtonPress, target)
        mouse(QEvent.MouseButtonRelease, target)
        mouse(QEvent.MouseButtonDblClick, target)
        pull = target + direction * 145
        mouse(QEvent.MouseMove, pull)
        gesture('sling before settle',target)
        wait(.15)
        gesture('sling after settle',target)
        check(pet._sling_pull and center() == target, 'anchored slingshot')
        mouse(QEvent.MouseButtonRelease, pull, 190)
        sling = pet._drag_motion.flight
        check(sling is not None and sling.start_bounds == dst.bounds(size)
              and (pet._drag_motion.vx, pet._drag_motion.vy)[axis] * sign < 0,
              'reverse launch')
        wait_for(lambda: sling.end_bounds == src.bounds(size)
                 and areas[primary].contains(pet.geometry()), 3, 'secondary to primary')
        check(app.screenAt(center()) == screens[primary], 'secondary to primary in flight')
        wait_for(lambda: not pet._drag_motion.active, 8, 'landing')
        wait(.8)
        report['routes'] = [throw.route, sling.route]
        landed = pet.pos()
        report['landing'] = (landed.x(), landed.y())
        check(any(area.contains(pet.geometry()) for area in areas)
              and host.load_config().get('placement'), 'landing saved in work area')
        panel = ControlCenter(pet)
        pet._controls = panel
        panel.refresh()
        panel.motion_presets['springy'].click()
        check(pet.cfg['motion'] == PRESETS['springy'], 'springy preset')
        panel.reset_motion.click()
        check(pet.cfg['motion'] == PRESETS['normal'], 'restored defaults')
        close(pet)
        pet = None
        reloaded = host.load_config()
        pet = create(reloaded)
        wait(.2)
        report['restored'] = (pet.x(), pet.y())
        check(pet.pos() == landed and pet.cfg['motion'] == PRESETS['normal'],
              'new window restored landing and defaults')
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
