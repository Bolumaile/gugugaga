"""B01. Real motion frame markers against simulated Windows work areas."""
from math import dist
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.flight_layout import FlightScreen
from core.roaming import plan_route
from core.sequence_catalog import SPECS


SIZE = (248, 248)
MAIN = FlightScreen((0, 0, 1920, 1080), (0, 0, 1920, 1040))
LEFT = FlightScreen((-1920, 0, 1920, 1080), (-1920, 0, 1920, 1040))


def inside(screen, pos):
    x0, y0, x1, y1 = screen.bounds(SIZE)
    return x0 <= pos[0] <= x1 and y0 <= pos[1] <= y1


class RoamingRoutes(unittest.TestCase):
    def test_unavailable_routes(self):
        for mode, screens, start, name in [
                ('stay', [MAIN], (600,300), 'walk_left'),
                ('invalid', [MAIN], (600,300), 'walk_left'),
                ('free', [MAIN], (600,300), 'wave'),
                ('free', [MAIN], (600,300), 'unknown'),
                ('explore', [], (0,0), 'walk_left'),
                ('explore', [MAIN], (-1,300), 'walk_left'),
                ('explore', [MAIN], (0,300), 'walk_left')]:
            self.assertIsNone(plan_route(mode, screens, SIZE, start, start, name))

    def test_left_walk_follows_steps_without_mirroring(self):
        start = (600,300)
        route = plan_route('free', [MAIN], SIZE, start, start, 'walk_left')
        self.assertEqual(route.position(0), start)
        self.assertEqual(route.position(6), start)
        self.assertLess(route.position(16)[0], start[0])
        self.assertEqual(route.position(26), route.position(31))
        samples = [route.position(i / 4) for i in range(125)]
        self.assertTrue(all(y == start[1] and type(x) is int for x,y in samples))
        self.assertEqual([x for x,y in samples], sorted((x for x,y in samples), reverse=True))
        self.assertFalse(SPECS['walk_left'].mirror_allowed)
        self.assertIsNone(plan_route('free', [MAIN, LEFT], SIZE, (0,300), (0,300), 'walk_left'))

    def test_free_radius_and_step_windows_survive_many_walks(self):
        rng = random.Random(970)
        anchor = pos = (-450, 300)
        moves = 0
        for name in ['walk_left','march_in_place'] * 50:
            route = plan_route('free', [MAIN,LEFT], SIZE, pos, anchor, name, rng=rng)
            if route is None:
                continue
            start, stop = SPECS[name].movement
            self.assertEqual(route.position(start-.1), pos)
            target = route.position(stop+5)
            self.assertEqual(target, route.position(stop))
            self.assertNotEqual(pos, target)
            if name == 'march_in_place':
                self.assertLessEqual(dist(pos, target), 32)
            for i in range(start, stop+1):
                point = route.position(i)
                self.assertLessEqual(dist(point, anchor), 180)
                self.assertTrue(inside(LEFT, point))
                self.assertEqual(route.safe_stop(point), point)
            pos = target
            moves += 1
        self.assertGreater(moves, 30)
        self.assertIsNone(plan_route('free', [MAIN,LEFT], SIZE, (600,300), anchor, 'walk_left'))

    def test_four_sides_and_interruptions(self):
        base = FlightScreen(MAIN.geometry, MAIN.geometry)
        for rect, start, name in [
                (LEFT.geometry, (0,300), 'walk_left'),
                ((1920,-120,1200,1000), (1672,300), 'march_in_place'),
                ((300,-1080,1200,1080), (600,0), 'march_in_place'),
                ((-200,1080,1400,1080), (600,832), 'march_in_place')]:
            with self.subTest(rect=rect):
                other = FlightScreen(rect, rect)
                route = plan_route('explore', [base,other], SIZE, start, start, name)
                self.assertTrue(inside(other, route.position(200)))
                last = start
                for step in range(600):
                    pos = route.position(step/4)
                    self.assertLessEqual(dist(last, pos), 10)
                    stopped = route.safe_stop(pos)
                    self.assertTrue(inside(base, stopped) or inside(other, stopped))
                    last = pos

    def test_no_route_through_gap_taskbar_or_clipped_corridor(self):
        for neighbor in [
                FlightScreen((-1921,0,1920,1080), (-1921,0,1920,1080)),
                FlightScreen((-1925,0,1920,1080), (-1925,0,1920,1080)),
                FlightScreen(LEFT.geometry, (-1920,0,1872,1080)),
                FlightScreen((-1920,400,1920,1080), (-1920,400,1920,1040)),
                FlightScreen((-1920,900,1920,1080), (-1920,900,1920,1040)),
                FlightScreen((-1920,1080,1920,1080), (-1920,1080,1920,1040))]:
            self.assertIsNone(plan_route('explore', [MAIN,neighbor], SIZE, (0,300), (0,300), 'walk_left'))
        below = FlightScreen((0,1080,1920,1080), (0,1080,1920,1040))
        route = plan_route('explore', [MAIN,below], SIZE, (600,792), (600,792), 'march_in_place')
        if route:
            self.assertTrue(all(inside(MAIN, route.position(i)) for i in range(145)))

    def test_mixed_scaling_and_unplug_replan(self):
        for scale in (1.5, 1.75, 2):
            rect = (-1920, -100, round(1920/scale), round(1080/scale))
            other = FlightScreen(rect, rect, scale)
            start = (0,300)
            route = plan_route('explore', [other, MAIN], SIZE, start, start, 'walk_left')
            target = route.position(26)
            self.assertTrue(inside(other, target))
            self.assertAlmostEqual(other.native(1, target[1] + 124), 424, delta=1.)
            for i in range(104):
                stop = route.safe_stop(route.position(i/4))
                self.assertTrue(inside(MAIN, stop) or inside(other, stop))
            self.assertIsNone(plan_route('explore', [MAIN], SIZE, start, start, 'walk_left'))

    def test_rounding_tolerance_does_not_allow_a_reserved_taskbar_strip(self):
        neighbor = FlightScreen(LEFT.geometry, (-1920,0,1919,1040))
        self.assertIsNone(plan_route('explore', [MAIN,neighbor], SIZE, (0,300), (0,300), 'walk_left'))
        # A DPI rounding error between full, adjacent work areas is acceptable.
        rect = (-1920,0,1097,617)
        neighbor = FlightScreen(rect, rect, 1.75)
        self.assertIsNotNone(plan_route('explore', [MAIN,neighbor], SIZE, (0,300), (0,300), 'walk_left'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
