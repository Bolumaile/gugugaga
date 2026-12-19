"""Timestamped Qt double-click gestures via the real application event dispatcher."""
from unittest.mock import patch
import unittest

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from sequence_loading_check import APP, D, close_pet, make_pet
from drag_elastic_check import PRIMARY, SECONDARY


class SlingshotEvents(unittest.TestCase):
    def setUp(self):
        self.pet = p = make_pet()
        self.addCleanup(close_pet, p)
        p.cfg.update(slingshot=True, sling_guide=True, bubble=False)
        p._screen_at = lambda: QRect(0, 0, 1800, 1100)
        p.move(650, 300)
        p.show()
        p.timer.stop()
        p.context_timer.stop()
        self.origin = QPoint(p.pos())
        self.start = p.mapToGlobal(QPoint(120, 100))
        self.click = self.enterContext(patch.object(p, '_handle_click', wraps=p._handle_click))
        self.enterContext(patch.object(p, '_save_settings', return_value=True))
        self.stamp = 2000

    def send(self, kind, delta=QPoint(), elapsed=30):
        pos = self.start + delta
        button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
        buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
        event = QMouseEvent(kind, QPointF(self.pet.mapFromGlobal(pos)), QPointF(pos),
                            button, buttons, Qt.NoModifier)
        self.stamp += elapsed
        event.setTimestamp(self.stamp)
        APP.sendEvent(self.pet, event)

    def double(self):
        self.send(QEvent.MouseButtonPress)
        self.send(QEvent.MouseButtonRelease)
        self.send(QEvent.MouseButtonDblClick)

    def pull(self, delta):
        self.double()
        self.send(QEvent.MouseMove, delta)
        self.assertIsNotNone(self.pet._sling_pull)

    def test_delayed_crossing_signal_does_not_disarm_new_sling(self):
        pet = self.pet
        self.pull(QPoint(145,0))
        anchor = pet.pos()
        pet._display_watch.timer.timeout.emit()
        self.assertTrue(pet._sling_armed)
        self.assertEqual(pet._sling_pull,(145,0))
        self.assertEqual(pet.pos(),anchor)
        self.send(QEvent.MouseButtonRelease,QPoint(145,0))
        self.assertIsNotNone(pet._drag_motion.flight)
        self.assertLess(pet._drag_motion.vx,0.)

    def test_removed_screen_during_sling_still_disarms(self):
        pet = self.pet
        self.pull(QPoint(145,0))
        old, main = pet._last_screen_layout
        pet._last_screen_layout = ({**old, 'removed':(-1024,0,1024,720)},main)
        pet._display_watch.timer.timeout.emit()
        self.assertFalse(pet._sling_armed or pet.dragging)
        self.assertIsNone(pet._sling_pull)
        self.assertIsNone(pet._drag_motion.flight)

    def test_tap_and_short_second_press_are_two_clicks(self):
        self.double()
        self.send(QEvent.MouseMove, QPoint(2, 0))
        self.send(QEvent.MouseButtonRelease, QPoint(2, 0))
        self.assertEqual(self.click.call_count, 2)
        self.assertFalse(self.pet._drag_motion.flying)
        self.assertEqual(self.pet.pos(), self.origin)

    def test_release_aims_against_pull_even_after_holding_and_can_be_caught(self):
        p = self.pet
        delta = QPoint(-110, 40)
        self.pull(delta)
        p._advance_drag_motion(.05)
        self.assertEqual(p.pos(), self.origin)
        self.send(QEvent.MouseButtonRelease, delta, 800)
        self.assertTrue(p._drag_motion.flying)
        self.assertGreater(p._drag_motion.vx, 0)
        self.assertLess(p._drag_motion.vy, 0)
        self.assertIsNone(p._sling_pull)
        self.assertEqual(self.click.call_count, 1)
        p._advance_drag_motion(.05)
        self.assertGreater(p.x(), self.origin.x())
        self.start = p.mapToGlobal(QPoint(120, 100))
        self.send(QEvent.MouseButtonPress)
        caught = p.pos()
        for _ in range(30):
            p._advance_drag_motion(1/60)
        self.assertEqual(p.pos(), caught)
        self.assertFalse(p._drag_motion.flying)

    def test_cancel_consumes_release_and_leaves_no_stretch(self):
        p = self.pet
        delta = QPoint(-80, 50)
        for reason in ('home', 'escape', 'ungrab', 'hide', 'sleep', 'layout'):
            with self.subTest(reason=reason):
                self.click.reset_mock()
                self.start = p.mapToGlobal(QPoint(120, 100))
                self.pull(delta)
                if reason == 'home':
                    self.send(QEvent.MouseMove)
                elif reason == 'escape':
                    APP.sendEvent(p, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
                elif reason == 'ungrab':
                    APP.sendEvent(p, QEvent(QEvent.UngrabMouse))
                elif reason == 'hide':
                    p.hide()
                    p.show()
                    p.timer.stop()
                elif reason == 'sleep':
                    p._sleep_now()
                    p.wake()
                elif reason == 'layout':
                    with patch.object(p, '_screen_layout', return_value=({'now': (0, 0, 1800, 1100)}, 'now')):
                        p._display_watch.timer.timeout.emit()
                self.send(QEvent.MouseButtonRelease, QPoint() if reason == 'home' else delta)
                self.assertFalse(p.dragging)
                self.assertIsNone(p._sling_pull)
                self.assertFalse(p._drag_motion.active)
                self.assertEqual(self.click.call_count, 1)

    def test_normal_drag_and_disabled_double_drag_still_place_exactly(self):
        p = self.pet
        delta = QPoint(-82, 46)
        for enabled in (True, False):
            p.cfg['slingshot'] = enabled
            self.start = p.mapToGlobal(QPoint(120, 100))
            initial = p.pos()
            if enabled:
                self.send(QEvent.MouseButtonPress)
            else:
                self.double()
            self.send(QEvent.MouseMove, delta, 100)
            self.send(QEvent.MouseButtonRelease, delta, 500)
            self.assertFalse(p._drag_motion.flying)
            self.assertEqual(p.pos(), initial+delta)

    def test_both_monitor_directions_with_hidden_guide(self):
        p = self.pet
        p.cfg['sling_guide'] = False
        screens = (PRIMARY, SECONDARY)
        def at(point):
            return next((s for s in screens if s.geometry().contains(point)), None)
        with patch.object(D.QGuiApplication, 'screens', return_value=screens), \
             patch.object(D.QGuiApplication, 'screenAt', side_effect=at), \
             patch.object(D.QGuiApplication, 'primaryScreen', return_value=PRIMARY):
            for x, pull, source, dest in ((2060, -150, PRIMARY, SECONDARY),
                                           (2770, 150, SECONDARY, PRIMARY)):
                p.move(x, 320)
                p._screen_at = source.availableGeometry
                self.start = p.mapToGlobal(QPoint(120, 100))
                delta = QPoint(pull, 0)
                self.pull(delta)
                self.send(QEvent.MouseButtonRelease, delta, 200)
                self.assertTrue(p._drag_motion.flying)
                for _ in range(120):
                    p._advance_drag_motion(1/120)
                    self.assertLess(p._drag_motion.vx*pull, 0)
                    if dest.availableGeometry().contains(p.geometry()):
                        break
                self.assertTrue(dest.availableGeometry().contains(p.geometry()))
                p._cancel_drag_motion()


if __name__ == '__main__':
    unittest.main(verbosity=2)
