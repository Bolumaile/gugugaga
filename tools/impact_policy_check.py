"""A05. Verify exclusive reactions with a fake monotonic clock and fixed draws."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.drag_motion import FlightStats
from core.impact_reaction import ImpactPolicy


HOME = (0, 0, 1420, 780)
LEFT = (-1600, 0, -180, 780)


def flight(number, *, hits=0, heavy=False, end=HOME, crossings=0):
    return SimpleNamespace(flight_id=number, start_bounds=HOME, end_bounds=end,
                           crossings=crossings, collisions=hits, heavy=heavy,
                           touched_edge=False)


class ImpactPolicyCheck(unittest.TestCase):
    def setUp(self):
        self.rng = Mock()
        self.rng.random.return_value = .9
        self.policy = ImpactPolicy(self.rng)

    def test_no_throw_no_story_no_count(self):
        for now in range(12):
            self.assertIsNone(self.policy.settle(None, now))
        self.assertIsNone(self.policy.settle(flight(8, hits=1), 12))
        self.assertFalse(self.policy.soothe(12))
        self.assertEqual(self.policy.settle(flight(9, hits=1, heavy=True), 13), 'bump')

    def test_collision_priority_and_replay(self):
        many = flight(5, hits=2, heavy=True, crossings=1, end=LEFT)
        self.assertEqual(self.policy.settle(many, 10), 'dizzy')
        self.assertIsNone(self.policy.settle(many, 11, caught=True))
        self.assertIsNone(self.policy.settle(flight(4, hits=3), 12))
        self.assertTrue(self.policy.soothe(12))
        self.assertFalse(self.policy.soothe(12))
        self.assertEqual(self.policy.settle(flight(6, hits=1, heavy=True, crossings=1,
                                                   end=LEFT), 13), 'bump')
        self.assertFalse(self.policy.soothe(21.01))

    def test_catch_stops_the_original_response(self):
        self.assertEqual(self.policy.settle(flight(1, hits=2), 1), 'dizzy')
        for n in range(2, 5):
            caught = flight(n, hits=3, heavy=True, crossings=1, end=LEFT)
            self.assertEqual(self.policy.settle(caught, n, caught=True), 'caught')
            self.assertFalse(self.policy.soothe(n))
            self.assertIsNone(self.policy.settle(caught, n))
        self.assertEqual(self.policy.settle(flight(5), 5), 'angry')

    def test_final_arrival_not_passage(self):
        self.rng.random.return_value = 0.
        self.assertIsNone(self.policy.settle(flight(1, crossings=2), 0))
        self.assertEqual(self.policy.settle(flight(2, crossings=3, end=LEFT), 1), 'arrival')
        self.assertFalse(self.policy.soothe(1))
        self.rng.random.assert_not_called()

    def test_rolling_window_and_conflict(self):
        self.assertIsNone(self.policy.settle(flight(1), 0))
        self.assertIsNone(self.policy.settle(flight(2), 15))
        self.assertIsNone(self.policy.settle(flight(3), 30.001))
        event = flight(4, hits=3, heavy=True, crossings=1, end=LEFT)
        self.assertEqual(self.policy.settle(event, 45), 'angry')
        self.assertTrue(self.policy.soothe(45.5))
        self.assertFalse(self.policy.soothe(45.6))
        self.assertIsNone(self.policy.settle(flight(5), 76))

    def test_soothing_cancel_and_replacement(self):
        self.assertEqual(self.policy.settle(flight(1, hits=1, heavy=True), 0), 'bump')
        self.policy.cancel()
        self.assertFalse(self.policy.soothe(.1))
        self.assertEqual(self.policy.settle(flight(2, hits=2), 40), 'dizzy')
        self.assertIsNone(self.policy.settle(flight(3), 41))
        self.assertFalse(self.policy.soothe(41.1))

    def test_low_frequency_clean_landing_only(self):
        self.rng.random.return_value = 0.
        self.assertIsNone(self.policy.settle(flight(1, hits=1), 0))
        self.assertEqual(self.policy.settle(flight(2), 40), 'proud')
        self.assertFalse(self.policy.soothe(41))
        self.assertIsNone(self.policy.settle(flight(3), 159.99))
        self.assertEqual(self.policy.settle(flight(4), 160), 'proud')
        self.rng.random.return_value = .10
        self.assertIsNone(self.policy.settle(flight(5), 300))

    def test_walls_below_valid_collision_speed_are_still_not_clean_landings(self):
        self.rng.random.return_value = 0.
        grazing = FlightStats(HOME)
        grazing.contact(HOME, 0, -20, 3.6 * HOME[3])
        self.assertEqual(grazing.collisions, 0)
        self.assertTrue(grazing.touched_edge)
        self.assertIsNone(self.policy.settle(grazing, 0))
        self.rng.random.assert_not_called()
        self.assertFalse(self.policy.soothe(.1))
        landing = FlightStats(HOME)
        landing.contact(HOME, 1, 20, 3.6 * HOME[3])
        self.assertEqual(self.policy.settle(landing, 1), 'proud')


if __name__ == '__main__':
    unittest.main()
