"""Flights, late callbacks, and head pats through the real pet window."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from PySide6.QtCore import QPoint
from sequence_loading_check import D, make_pet, close_pet


def flight(number):
    return SimpleNamespace(flight_id=number, start_bounds=(0,0,960,660),
                           end_bounds=(0,0,960,660), crossings=0,
                           collisions=1, strongest=2.8, heavy=True, impacts=[])


class ImpactReaction(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(D, 'is_fullscreen_video', return_value=False))
        self.pet = p = make_pet()
        self.addCleanup(close_pet, p)
        p.show()
        p.cfg.update(auto_play=True, continuous_play=True, context_companion=True,
                     impact_reactions=True, bubble=False)
        p.timer.stop()
        p.context_timer.stop()
        self.now = 10.
        p.context.clock = lambda: self.now
        self.enterContext(patch.object(p, '_save_settings', return_value=True))

    def test_real_flight_waits_for_settling(self):
        p = self.pet
        m = p._drag_motion
        m.begin((810,320),(900,400),0)
        m.sling((-180,0), (0,0,960,660))
        with patch.object(p, '_settle_impact', wraps=p._settle_impact) as response:
            for _ in range(1800):
                if not m.active:
                    break
                self.assertFalse(response.called)
                p._advance_drag_motion(1/60)
            self.assertFalse(m.active)
            for _ in range(10):
                p._advance_drag_motion(.01)
            response.assert_called_once_with(m.flight)
            self.assertEqual(p._scenes.current(), 'thrown')
            self.assertFalse(p.bubble.isVisible())

    def test_disabled_expired_or_canceled_cannot_play(self):
        p = self.pet
        p.cfg['disabled_auto_actions'] = ['not_scared']
        p._settle_impact(flight(1))
        self.assertIsNone(p._scene_choice([('wave',None)], None))
        p.cfg['disabled_auto_actions'] = []
        p._settle_impact(flight(2))
        self.assertEqual(p._scenes.current(), 'thrown')
        p.apply_preferences({'impact_reactions': False})
        self.assertIsNone(p._scenes.current())
        self.assertFalse(p._valid_head_pat(1))
        p.apply_preferences({'impact_reactions': True})
        p._settle_impact(flight(3))
        self.now += 31
        self.assertIsNone(p._scenes.current())
        self.assertFalse(p._valid_head_pat(1))

    def test_delayed_screen_notification_keeps_arrival_unless_layout_changed(self):
        p = self.pet
        trip = flight(1)
        trip.end_bounds = (1100,0,1960,660)
        trip.crossings, trip.collisions, trip.heavy = 1, 0, False
        p._settle_impact(trip)
        p._on_display_notification()
        self.assertEqual(p._scenes.current(), 'thrown')
        self.assertEqual(p._scene_choice([('shy_peek',None)],None)[0], 'shy_peek')
        p._last_screen_layout = ({'removed': (0,0,1920,1080)}, 'removed')
        p._on_display_notification()
        self.assertIsNone(p._scenes.current())

    def test_soothing_selects_one_follow_up_or_just_text(self):
        p = self.pet
        p.rig.load_seq('draw_heart')
        p._settle_impact(flight(1))
        self.assertTrue(p._valid_head_pat(1))
        p._maybe_idle_play(.01)
        self.assertEqual(p.engine.action.name, 'draw_heart')
        self.assertFalse(p._valid_head_pat(1))
        self.assertIsNone(p._scenes.current())
        p.engine.action = None
        p.rig.load_seq('not_scared')
        p._settle_impact(flight(2))
        p._maybe_idle_play(.01)
        self.assertEqual(p.engine.action.name, 'not_scared')
        self.assertTrue(p._valid_head_pat(1))
        self.assertIsNone(p._scenes.current())
        self.assertFalse(p.bubble.isVisible())

    def test_grab_relief_does_not_interrupt_drag_or_queue_old_flight(self):
        p = self.pet
        p.cfg['bubble'] = True
        m = p._drag_motion
        m.begin((810,320),(900,400),0)
        m.sling((-180,0), (0,0,960,660))
        before = p.engine.action
        point = QPoint(40,50)
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import Qt, QEvent, QPointF
        event = QMouseEvent(QEvent.MouseButtonPress, QPointF(point), QPointF(p.mapToGlobal(point)),
                            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        with patch.object(p,'say') as speech:
            p.mousePressEvent(event)
            speech.assert_called_once()
        self.assertTrue(p.dragging)
        self.assertIs(p.engine.action,before)
        self.assertIsNone(p._scenes.current())
        self.assertIsNone(m.flight)


if __name__ == '__main__':
    unittest.main(verbosity=2)
