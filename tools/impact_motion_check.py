"""Flight telemetry on real motion paths without Qt or a live desktop."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.drag_motion import DragMotion
from core.flight_layout import FlightLayout, FlightScreen


SIZE = (248, 248)
PRIMARY = FlightScreen((0, 0, 1920, 1080), (0, 0, 1920, 1040))
LEFT = FlightScreen((-1920, 0, 1280, 720), (-1920, 0, 1280, 700), 1.5)
BOUNDS = PRIMARY.bounds(SIZE)


class ImpactMotion(unittest.TestCase):
    def sling(self, pull, position=(800, 260), layout=None):
        motion = DragMotion()
        motion.begin(position, (0, 0), 0)
        self.assertTrue(motion.sling(pull, BOUNDS, layout))
        self.assertIsNotNone(motion.flight)
        return motion

    def settle(self, motion):
        for _ in range(720):
            motion.step(1/60)
            if not motion.active:
                return
        self.fail('did not settle within 12 seconds')

    def test_placement_slide_and_invalid_sling_have_no_flight(self):
        for distance, flying in ((10, False), (40, True)):
            motion = DragMotion()
            motion.begin((1600, 220), (0, 0), 0)
            motion.aim((1600 + distance, 220), (distance, 0), .05)
            motion.release(.05, BOUNDS)
            self.assertEqual(motion.flying, flying)
            self.assertIsNone(motion.flight)
            self.settle(motion)
            self.assertIsNone(motion.flight)
        motion.begin((1600, 220), (0, 0), 1)
        self.assertFalse(motion.sling((0, 0), BOUNDS))
        self.assertIsNone(motion.flight)

    def test_flick_stats_survive_landing_until_next_grab_or_cancel(self):
        motion = DragMotion()
        motion.begin((790, 300), (0, 0), 0)
        motion.aim((1030, 300), (240, 0), .016)
        motion.release(.016, BOUNDS)
        flight = motion.flight
        self.assertEqual(flight.start_bounds, BOUNDS)
        self.settle(motion)
        self.assertIs(motion.flight, flight)
        self.assertEqual(flight.end_bounds, BOUNDS)
        self.assertEqual(flight.crossings, 0)
        self.assertTrue(flight.heavy)
        self.assertGreaterEqual(flight.collisions, 2)
        self.assertEqual([impact.edge for impact in flight.impacts[:2]], ['right', 'left'])
        self.assertEqual(flight.strongest, max(i.strength for i in flight.impacts))
        motion.begin((motion.x, motion.y), (0, 0), 12)
        self.assertIsNone(motion.flight)
        self.assertTrue(motion.sling((0, 120), BOUNDS))
        self.assertNotEqual(motion.flight.flight_id, flight.flight_id)
        self.assertEqual(motion.flight.collisions, 0)
        motion.cancel()
        self.assertIsNone(motion.flight)

    def test_gentle_ground_bounces_and_grazing_wall_only_deform(self):
        motion = self.sling((-10, 0), (BOUNDS[2] - 1, 220))
        motion.step(.01)
        self.assertLess(motion.vx, 0)
        self.assertGreater(motion.stretch_speed, 0)
        self.settle(motion)
        self.assertEqual(motion.y, BOUNDS[3])
        self.assertEqual(motion.flight.collisions, 0)
        self.assertTrue(motion.flight.touched_edge)
        self.assertFalse(motion.flight.heavy)
        self.assertEqual(motion.flight.strongest, 0)

    def test_only_pre_rebound_normal_speed_affects_strength(self):
        motion = self.sling((-100, 0))
        motion.x, motion.vx, motion.vy = -1, -BOUNDS[2], -5000
        motion._contain()
        flight = motion.flight
        self.assertEqual(flight.collisions, 1)
        self.assertEqual(flight.strongest, 1)
        self.assertFalse(flight.heavy)
        self.assertEqual(flight.impacts[0].speed, BOUNDS[2])
        motion.y, motion.vy = BOUNDS[3] + 1, 3.2 * BOUNDS[3]
        motion._contain()
        self.assertEqual(flight.collisions, 2)
        self.assertAlmostEqual(flight.strongest, 3.2)
        self.assertTrue(flight.heavy)
        self.assertEqual(flight.impacts[-1].edge, 'bottom')
        for _ in range(8):
            motion.y, motion.vy = BOUNDS[3] + .01, 5
            motion._contain()
        self.assertEqual(flight.collisions, 2)

    def test_seam_straddling_crossing_and_return_are_not_collisions(self):
        layout = FlightLayout([PRIMARY, LEFT], SIZE)
        motion = self.sling((170, 0), (2, 180), layout)
        flight = motion.flight
        motion.step(.01)
        self.assertLess(motion.x, 0)
        self.assertEqual(flight.crossings, 0)
        self.assertEqual(flight.collisions, 0)
        motion.step(.05)
        self.assertEqual(flight.crossings, 1)
        self.assertEqual(flight.end_bounds, LEFT.bounds(SIZE))
        self.assertEqual(flight.collisions, 0)
        self.settle(motion)
        self.assertEqual(flight.route[:3], [BOUNDS, LEFT.bounds(SIZE), BOUNDS])
        self.assertEqual(flight.crossings, len(flight.route) - 1)
        self.assertEqual(flight.end_bounds, motion.bounds)
        self.assertEqual(flight.end_bounds, BOUNDS)
        impact = flight.impacts[0]
        self.assertEqual(impact.bounds, LEFT.bounds(SIZE))
        self.assertEqual(impact.edge, 'left')
        self.assertAlmostEqual(impact.strength, impact.speed / (impact.bounds[2] - impact.bounds[0]))

    def test_clean_crossing_keeps_destination_without_false_wall_hit(self):
        motion = self.sling((35, 0), (5, 240), FlightLayout([PRIMARY, LEFT], SIZE))
        self.settle(motion)
        self.assertEqual(motion.flight.route, [BOUNDS, LEFT.bounds(SIZE)])
        self.assertEqual(motion.flight.end_bounds, motion.bounds)
        self.assertFalse(motion.flight.touched_edge)
        self.assertFalse(motion.flight.heavy)
        self.assertEqual(motion.flight.collisions, 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
