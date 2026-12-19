"""Controlled-clock checks for local time, active work and attention prompts."""
from datetime import datetime
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class ContextMatrixChecks(unittest.TestCase):
    def setUp(self):
        self.seconds = 0.
        self.local = datetime(2026, 12, 13, 19)
        self.seen = {}
        self.restart()

    def restart(self):
        from core.context_schedule import ContextSchedule
        self.schedule = ContextSchedule(lambda: self.seconds, lambda: self.local)

    def poll(self, *, idle=0, enabled=True, available=True):
        return self.schedule.poll(idle, enabled=enabled, available=available, seen=self.seen)

    def test_each_active_window_includes_its_last_minute(self):
        day, previous = '2026-12-13', '2026-12-12'
        for stamp, kind, key in (
            ('04:59:59', 'late', previous), ('05:00:00', 'morning', day),
            ('11:29:59', 'morning', day), ('11:59:59', 'morning', day),
            ('12:00:00', 'lunch', day), ('13:30:59', 'lunch', day),
            ('13:31:00', None, None), ('14:59:59', None, None),
            ('15:00:00', 'tea', day), ('17:00:59', 'tea', day),
            ('17:01:00', None, None), ('22:59:59', None, None),
            ('23:00:00', 'late', day)):
            with self.subTest(stamp=stamp):
                self.restart()
                self.local = datetime.fromisoformat(f'{day}T{stamp}')
                self.assertEqual(self.poll(), (kind, key) if kind else None)
                self.assertIsNone(self.poll())
                self.assertEqual(self.seen, {}, 'poll must not persist an unplayed event')

    def test_overlap_only_one_offer_and_no_restart_or_rollback_repeat(self):
        self.local = datetime(2026, 12, 13, 11, 30)
        self.assertEqual(self.poll(), ('morning', '2026-12-13'))
        self.assertIsNone(self.poll())
        self.seen['morning'] = '2026-12-13'
        self.restart()
        self.assertEqual(self.poll(), ('lunch', '2026-12-13'))
        self.seen['lunch'] = '2026-12-13'
        for kind, hour in (('morning', 7), ('lunch', 12), ('tea', 15), ('late', 23)):
            with self.subTest(kind=kind):
                self.seen[kind] = '2026-12-13'
                for day in (13, 12):
                    self.restart()
                    self.local = datetime(2026, 12, day, hour)
                    self.assertIsNone(self.poll())
                self.local = datetime(2026, 12, 14, hour)
                self.assertEqual(self.poll(), (kind, '2026-12-14'))

    def test_one_night_even_across_new_year(self):
        self.local = datetime(2026, 12, 31, 23, 59)
        self.assertEqual(self.poll(), ('late', '2026-12-31'))
        self.local = datetime(2027, 1, 1, 0, 1)
        self.assertIsNone(self.poll())
        self.seen['late'] = '2026-12-31'
        self.restart()
        self.assertIsNone(self.poll())
        self.local = datetime(2027, 1, 1, 23)
        self.assertEqual(self.poll(), ('late', '2027-01-01'))

    def test_disabled_busy_or_away_do_not_offer_daily_events(self):
        for hour in (6, 12, 15, 23):
            for blocked in ({'enabled': False}, {'available': False}, {'idle': 600}):
                with self.subTest(hour=hour, blocked=blocked):
                    self.restart()
                    self.local = datetime(2026, 12, 13, hour)
                    self.assertIsNone(self.poll(**blocked))
                    self.local = datetime(2026, 12, 14, 19)
                    self.assertIsNone(self.poll())

    def test_work_and_attention_have_separate_clocks(self):
        self.seconds = 2399.9
        self.assertIsNone(self.poll())
        self.seconds = 2400
        first = self.poll()
        self.assertEqual(first[0], 'no_interaction')
        self.assertIsNone(self.poll())
        self.schedule.touch()
        self.seconds = 2999.9
        self.assertIsNone(self.poll())
        self.seconds = 3000
        work = self.poll()
        self.assertEqual(work[0], 'work_break')
        self.assertIsNone(self.poll())
        self.seconds = 4800
        second = self.poll()
        self.assertEqual(second[0], 'no_interaction')
        self.assertNotEqual(first, second)
        self.schedule.rest()
        self.seconds += 3000
        another = self.poll()
        self.assertEqual(another[0], 'work_break')
        self.assertNotEqual(work, another)
        self.assertIsNone(self.poll())

    def test_activity_recovers_from_rest_without_catchup(self):
        for duration in (2400, 3000):
            for blocked in ({'enabled': False}, {'available': False}, {'idle': 600}):
                with self.subTest(duration=duration, blocked=blocked):
                    self.seconds = 0
                    self.restart()
                    self.seconds = duration
                    self.assertIsNone(self.poll(**blocked))
                    self.seconds += 1
                    self.assertIsNone(self.poll())
        self.seconds = 0
        self.restart()
        self.seconds = 2999
        self.assertIsNone(self.poll(idle=60))
        self.seconds += 700
        self.assertIsNone(self.poll())
        self.seconds += 2400
        self.assertEqual(self.poll()[0], 'no_interaction')
        self.seconds += 599
        self.assertIsNone(self.poll())
        self.seconds += 1
        self.assertEqual(self.poll()[0], 'work_break')


if __name__ == '__main__':
    unittest.main(verbosity=2)
