"""Slingshot physics, independent of timers, the Qt platform and live displays."""
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.drag_motion import DragMotion
from core.flight_layout import FlightLayout, FlightScreen


SIZE = (248, 248)
PRIMARY = FlightScreen((0, 0, 1920, 1080), (0, 0, 1920, 1040))
BOUNDS = PRIMARY.bounds(SIZE)


class SlingMotion(unittest.TestCase):
    def launch(self, pull, position=(820, 310), *, bounds=BOUNDS, layout=None):
        motion = DragMotion()
        motion.begin(position, (0, 0), 0)
        self.assertTrue(motion.sling(pull, bounds, layout))
        self.assertTrue(motion.flying)
        self.assertFalse(motion.held or motion.moving)
        self.assertEqual((motion.x, motion.y), position)
        return motion

    def settle(self, motion, dt):
        trail = [motion.bounds]
        for _ in range(math.ceil(12 / dt)):
            motion.step(dt)
            if motion.bounds != trail[-1]:
                trail.append(motion.bounds)
            if not motion.active:
                break
        self.assertFalse(motion.active)
        x0, y0, x1, y1 = motion.bounds
        self.assertTrue(x0 <= motion.x <= x1 and y0 <= motion.y <= y1)
        return trail

    def test_eight_directions_follow_pull_not_mouse_speed(self):
        for dx, dy in ((0, 1), (1, 1), (1, 0), (1, -1),
                       (0, -1), (-1, -1), (-1, 0), (-1, 1)):
            pull = dx * 80, dy * 80
            first = self.launch(pull)
            self.assertLess(first.vx * dx + first.vy * dy, 0)
            self.assertAlmostEqual(first.vx * dy - first.vy * dx, 0)
            for duration in (.01, 3.):
                other = DragMotion()
                other.begin((820, 310), (0, 0), 0)
                other.aim((820, 310), pull, duration)
                self.assertTrue(other.sling(pull, BOUNDS))
                self.assertEqual((other.vx, other.vy), (first.vx, first.vy))
            self.settle(first, 1/60)

    def test_strength_increases_and_caps_radially(self):
        for dx, dy in ((1, 0), (0, 1), (.6, -.8)):
            speeds = [math.hypot(*DragMotion.sling_vector((dx * distance, dy * distance)))
                      for distance in (12, 60, 120, 180, 1_000_000)]
            self.assertEqual(speeds[:4], sorted(set(speeds[:4])))
            self.assertAlmostEqual(speeds[-1], speeds[-2])
            self.assertLessEqual(speeds[-1], 2700.0001)
        self.assertGreater(self.launch((-80, 0)).vx, self.launch((-20, 0)).vx)

    def test_cancel_or_invalid_distance_does_not_throw(self):
        for pull in ((0, 0), (float('nan'), 10), (float('inf'), -8)):
            motion = DragMotion()
            motion.begin((130, 200), (0, 0), 0)
            self.assertFalse(motion.sling(pull, BOUNDS))
            self.assertFalse(motion.flying or motion.held or motion.moving)
            self.assertEqual(motion.step(.05), (130, 200))
        motion = self.launch((-100, 0))
        motion.begin((210, 240), (200, 230), .01)
        self.assertTrue(motion.held)
        self.assertFalse(motion.flying)
        self.assertEqual(motion.step(.05), (210, 240))

    def test_launch_from_floor_and_repeat_after_settling(self):
        for dt in (1/30, 1/60, 1/144):
            motion = self.launch((-140, 0), (50, BOUNDS[3]))
            self.assertLess(motion.vy, 0)
            motion.step(dt)
            self.assertLess(motion.y, BOUNDS[3])
            self.settle(motion, dt)
            motion.begin((motion.x, motion.y), (0, 0), 10)
            self.assertTrue(motion.sling((140, 0), BOUNDS))
            self.assertLess(motion.vy, 0)
            self.settle(motion, dt)

    def test_two_way_crossing_mixed_scale_negative_coordinates_and_gap(self):
        for origin, scale in ((-1920, 1.5), (-1920, 1.), (-1940, 1.5)):
            geom = origin, 0, round(1920 / scale), round(1080 / scale)
            left = FlightScreen(geom, geom, scale)
            layout = FlightLayout([PRIMARY, left], SIZE)
            for source, target, side in ((PRIMARY, left, 1), (left, PRIMARY, -1)):
                bounds = source.bounds(SIZE)
                x = bounds[0]+30 if side == 1 else bounds[2]-30
                motion = self.launch((110 * side, 0), (x, 200), bounds=bounds, layout=layout)
                trail = self.settle(motion, 1/60)
                if origin == -1920:
                    self.assertIn(target.bounds(SIZE), trail)
                else:
                    self.assertEqual(trail, [bounds])


if __name__ == '__main__':
    unittest.main(verbosity=2)
