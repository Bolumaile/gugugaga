"""Context feedback, exercised through the actual timer and bubble."""
from datetime import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from sequence_loading_check import D, make_pet, close_pet


class ContextChecks(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(); self.addCleanup(directory.cleanup)
        boundary = patch.object(D, 'CONFIG_PATH', str(Path(directory.name)/'settings.json'))
        boundary.start(); self.addCleanup(boundary.stop)
        self.pet = make_pet(); self.pet.show(); self.addCleanup(close_pet, self.pet)
        self.pet.cfg.update(bubble=True, context_companion=True)

    def test_return_once_and_quiet_event_expires(self):
        pet = self.pet
        pet.context_timer.stop()
        now = [1000.]
        pet.context.clock = lambda: now[0]
        with patch.object(D, 'is_fullscreen_video', return_value=False):
            with patch.object(D, 'system_idle_seconds', return_value=601):
                pet.context_timer.timeout.emit()
            with patch.object(D, 'system_idle_seconds', return_value=0):
                pet.context_timer.timeout.emit()
                self.assertTrue(pet.bubble.isVisible())
                pet.bubble.hide(); pet.context_timer.timeout.emit()
                self.assertFalse(pet.bubble.isVisible())
            now[0] += 700
            with patch.object(D, 'system_idle_seconds', return_value=601):
                pet.context_timer.timeout.emit()
            pet.start_focus_session('focus')
            with patch.object(D, 'system_idle_seconds', return_value=0):
                pet.context_timer.timeout.emit()
                self.assertFalse(pet.bubble.isVisible())
                now[0] += 31
                pet.cancel_focus_session(); pet.context_timer.timeout.emit()
                self.assertFalse(pet.bubble.isVisible(), 'Stale return must not surface after focus')

    def test_return_respects_visibility_drag_sleep_fullscreen_and_switch(self):
        pet = self.pet; pet.context_timer.stop()
        for guard in ('hidden', 'dragging', 'sleeping', 'fullscreen', 'disabled'):
            with self.subTest(guard=guard):
                pet.context = D.ContextCompanion()
                pet.bubble.hide()
                with patch.object(D, 'system_idle_seconds', return_value=601):
                    pet.context_timer.timeout.emit()
                if guard == 'hidden': pet.hide()
                if guard == 'dragging': pet.dragging = True
                if guard == 'sleeping': pet.sleeping = True
                if guard == 'disabled': pet.cfg['context_companion'] = False
                with patch.object(D, 'system_idle_seconds', return_value=0), \
                     patch.object(D, 'is_fullscreen_video', return_value=guard == 'fullscreen'):
                    pet.context_timer.timeout.emit()
                self.assertFalse(pet.bubble.isVisible())
                pet.dragging = pet.sleeping = False
                pet.cfg['context_companion'] = True
                pet.show()

    def test_greeting_and_focus_completion_use_context_without_duplicate_bubbles(self):
        pet = self.pet; pet.context_timer.stop()
        pet.rig.load_seq('wave'); pet._greeted = False
        morning = datetime(2026, 12, 14, 9)
        with patch.object(pet.schedule, 'local_now', return_value=morning), \
             patch.object(D, 'is_fullscreen_video', return_value=False):
            pet._greet_once()
            self.assertIn('早上好', pet.bubble.text)
            pet.bubble.hide(); pet._greet_once()
            self.assertFalse(pet.bubble.isVisible())
            pet.add_local_task('准备演示')
            now = [1000.]; pet.focus.clock = lambda: now[0]
            pet.cfg['focus_minutes'] = 1
            pet.start_focus_session('focus', pet.cfg['tasks'][0]['id'])
            now[0] += 61; pet.focus_timer.timeout.emit()
            self.assertIn('准备演示', pet.bubble.text)
            pet.bubble.hide(); pet.focus_timer.timeout.emit()
            self.assertFalse(pet.bubble.isVisible())
        panel = pet.open_controls('settings')
        panel.settings['context_companion'].setChecked(False)
        self.assertFalse(D.load_config()['context_companion'])
        pet.close(); self.assertFalse(pet.context_timer.isActive())

    def test_startup_greeting_tracks_local_schedule_at_all_boundaries(self):
        pet = self.pet
        pet.context_timer.stop()
        pet.rig.load_seq('wave')
        for hour, minute, greeting in ((4, 59, '夜深啦'), (5, 0, '早上好'),
                (11, 59, '早上好'), (12, 0, '下午好'), (17, 59, '下午好'),
                (18, 0, '晚上好'), (22, 59, '晚上好'), (23, 0, '夜深啦')):
            local = datetime(2026, 12, 14, hour, minute)
            with self.subTest(at=local), \
                    patch.object(pet.schedule, 'local_now', return_value=local), \
                    patch.object(D, 'is_fullscreen_video', return_value=False):
                pet.engine.stop_action()
                pet.bubble.hide()
                pet._greeted = False
                pet._greet_once()
                self.assertTrue(pet.bubble.isVisible())
                self.assertTrue(pet.bubble.text.startswith(greeting), pet.bubble.text)
                pet.bubble.hide()
                pet._greet_once()
                self.assertFalse(pet.bubble.isVisible())

    def test_context_rate_limit_and_short_absence(self):
        now = [1000.]
        context = D.ContextCompanion(lambda: now[0])
        def observe(idle):
            return context.observe(idle, enabled=True, allowed=True)
        self.assertIsNone(observe(50)); self.assertIsNone(observe(0))
        observe(601); self.assertIsNotNone(observe(0))
        observe(601); self.assertIsNone(observe(0))
        now[0] += 31; self.assertIsNone(observe(0))
        now[0] += 300; observe(601); self.assertIsNotNone(observe(0))


if __name__ == '__main__':
    unittest.main()
