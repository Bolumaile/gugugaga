"""Deterministic focus timing: elapsed time, pause, reminders and cancellation."""
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.focus_session import FocusSession
from core.config_store import ConfigStore
from core import tasks


class FocusChecks(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.session = FocusSession(clock=lambda: self.now)

    def test_pause_resume_and_late_tick_use_elapsed_time(self):
        s = self.session
        s.start('focus', 60)
        self.now += 23
        self.assertEqual(s.remaining, 37)
        s.pause()
        self.now += 200
        self.assertEqual(s.remaining, 37)
        self.assertFalse(s.quiet)
        s.resume()
        self.assertTrue(s.quiet)
        self.now += 50
        s.tick()
        self.assertEqual(s.status, 'complete')
        self.assertEqual(s.remaining, 0)
        self.assertFalse(s.quiet)
        self.assertIsNone(s.take_reminder(False))
        self.assertEqual(s.take_reminder(True), 'focus')
        self.assertIsNone(s.take_reminder(True))
        s.snooze()
        self.now += 299
        self.assertIsNone(s.take_reminder(True))
        self.now += 1
        self.assertEqual(s.take_reminder(True), 'focus')

    def test_cancel_and_new_break_discard_old_reminder(self):
        s = self.session
        s.start('focus', 60)
        self.now += 61
        s.tick()
        s.start('break', 120)
        self.assertIsNone(s.take_reminder(True))
        self.assertFalse(s.quiet)
        self.now += 121
        s.tick()
        self.assertEqual(s.take_reminder(True), 'break')
        s.snooze()
        s.cancel()
        self.now += 600
        self.assertIsNone(s.take_reminder(True))
        self.assertEqual(s.status, 'idle')

    def test_invalid_duration_does_not_replace_active_session(self):
        s = self.session
        s.start('focus', 60)
        for seconds in (0, -1, float('nan'), float('inf'), True, 20000):
            with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                s.start('focus', seconds)
        self.assertEqual(s.remaining, 60)

    def test_settlement_is_once_per_session_and_independent_of_reminders(self):
        s = self.session
        self.assertIsNone(s.take_settlement())
        s.start('focus', 60)
        first = s.session_id
        self.assertTrue(first)
        self.now += 12
        s.pause()
        self.now += 70
        s.resume()
        self.assertEqual(first, s.session_id)
        self.now += 50
        s.tick()
        self.assertEqual(s.take_settlement(), (first, 60))
        self.assertIsNone(s.take_settlement())
        self.assertEqual(s.take_reminder(True), 'focus')
        s.snooze()
        self.now += 301
        self.assertEqual(s.take_reminder(True), 'focus')
        self.assertIsNone(s.take_settlement())
        s.start('focus', 60)
        self.assertNotEqual(s.session_id, first)
        self.now += 4
        s.pause()
        self.now += 30
        self.assertEqual(s.take_settlement(), (s.session_id, 4))
        s.cancel()
        self.assertIsNone(s.take_settlement())
        s.start('break', 60)
        self.now += 90
        s.tick()
        self.assertIsNone(s.take_settlement())

    def test_task_completion_is_once_across_undo_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'settings.json'
            store = ConfigStore(path, {'tasks': []})
            original = dict(id='item_1', title='复习', done=False, seconds=27)
            done, notify = tasks.toggle_completion(original)
            self.assertTrue(notify)
            self.assertTrue(done['done'])
            self.assertFalse(original['done'])
            self.assertTrue(store.save({'tasks': [done]}))
            undone, notify = tasks.toggle_completion(store.load()['tasks'][0])
            self.assertFalse(notify)
            self.assertFalse(undone['done'])
            self.assertTrue(store.save({'tasks': [undone]}))
            loaded = ConfigStore(path, {'tasks': []}).load()['tasks'][0]
            toggled, notify = tasks.toggle_completion(loaded)
            self.assertTrue(toggled['done'])
            self.assertFalse(notify)
            self.assertEqual(toggled['seconds'], 27)

    def test_old_completed_tasks_and_invalid_flags(self):
        old = dict(id='old', title='旧待办', done=True, seconds=10)
        undone, notify = tasks.toggle_completion(tasks.normalize_tasks([old])[0])
        self.assertFalse(notify)
        self.assertFalse(tasks.toggle_completion(undone)[1])
        invalid = dict(old, done=False, completion_seen='yes')
        self.assertTrue(tasks.toggle_completion(tasks.normalize_tasks([invalid])[0])[1])


if __name__ == '__main__':
    unittest.main(verbosity=2)
