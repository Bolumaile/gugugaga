"""Reference trajectories and physics safety tests independent of the GUI."""
from itertools import cycle, product
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.drag_motion import DragMotion
from core.motion_preferences import PRESETS, RANGES, normalize_motion


BOUNDS = (0, 0, 1672, 792)

# A05, sampled at 60 Hz before adding configurable motion. Frame -> position,
# velocity, angle, stretch. The last frame is the first fully settled frame.
BASELINE = {
    'flick': {
        0: (820, 310, 4347.2, 0, 0, 0),
        18: (1357.055205, 440.086, -3238.405312, 855.36, -1.160311, .035457),
        42: (141.979818, 684.0306, -2849.321857, -765.072, -12.959091, -.03169),
        90: (1522.594578, 717.234408, 1808.739298, -290.53728, 13.001935, -.015204),
        150: (531.46739, 788.255312, -1076.999726, 121.153882, -13.003073, -.033526),
        235: (270.766027, 792, 0, 0, 0, 0),
    },
    'floor': {
        0: (820, 792, 4347.2, -1257.261023, 0, 0),
        18: (1357.055205, 544.907693, -3238.405312, -401.901023, -1.160311, .035457),
        42: (141.979818, 614.619284, -2849.321857, 738.578977, -12.959091, .001486),
        90: (1522.594578, 770.61859, 1808.739298, -407.103494, 13.001935, -.044145),
        150: (650.633865, 792, -353.282407, 0, -9.641516, .01175),
        218: (574.165496, 792, 0, 0, 0, 0),
    },
    'sling': {
        0: (820, 310, 2726.086957, -2006.4, 0, 0),
        18: (1599.277288, 140.80341, 2476.551905, 1331.5896, 13.881037, -.02957),
        42: (977.325804, 724.439965, -1786.782101, -1414.637136, -13.555501, -.047747),
        90: (229.077306, 509.866256, 1134.242871, 866.322864, 13.816898, -.002536),
        150: (1199.097534, 762.439217, 823.629369, -525.875664, 12.999817, -.045004),
        285: (1358.105458, 792, 0, 0, 0, 0),
    },
    'slide': {
        0: (820, 310, 480, 0, 0, 0),
        18: (883.339761, 310, 68.291554, 0, 2.609911, .004783),
        42: (892.928115, 310, 0, 0, .131617, .000192),
        54: (892.928115, 310, 0, 0, 0, 0),
    },
}


def launch(kind, **kwargs):
    motion = DragMotion()
    position = (820, 792 if kind == 'floor' else 310)
    motion.begin(position, (0, 0), 0)
    if kind == 'sling':
        motion.sling((-125, 92), BOUNDS, **kwargs)
    else:
        dx = 40 if kind == 'slide' else 240
        motion.aim((820 + dx, position[1]), (dx, 0), .05)
        motion.release(.05, BOUNDS, **kwargs)
    return motion


def state(motion):
    return motion.x, motion.y, motion.vx, motion.vy, motion.angle, motion.stretch


class MotionTrajectory(unittest.TestCase):
    def check_baseline(self, kind, **kwargs):
        motion = launch(kind, **kwargs)
        samples = BASELINE[kind]
        end = max(samples)
        for frame in range(end + 1):
            self.assertEqual(motion.active, frame < end, (kind, frame))
            if frame in samples:
                for actual, expected in zip(state(motion), samples[frame]):
                    self.assertAlmostEqual(actual, expected, delta=1e-6, msg=(kind, frame))
            motion.step(1/60)

    def test_legacy_calls_match_original_trajectories(self):
        for kind in BASELINE:
            self.check_baseline(kind)

    def test_normal_profile_matches_original_trajectories(self):
        for kind in BASELINE:
            self.check_baseline(kind, preferences={
                'strength': 1., 'gravity': 1., 'rebound': 1., 'friction': 1.,
            })

    def test_each_parameter_controls_its_own_force(self):
        for kind in ('flick', 'sling'):
            base = launch(kind)
            harder = launch(kind, preferences={'strength': 1.2})
            self.assertAlmostEqual(harder.vx, base.vx * 1.2)
            self.assertAlmostEqual(harder.vy, base.vy * 1.2)
            self.assertEqual(harder.gravity, base.gravity)
            heavier = launch(kind, preferences={'gravity': 1.3})
            self.assertEqual(heavier.vx, base.vx)
            self.assertAlmostEqual(heavier.gravity, base.gravity * 1.3)
            bouncy = launch(kind, preferences={'rebound': 1.15})
            bouncy.x, bouncy.vx = -1, -1000
            bouncy.y, bouncy.vy = -1, -200
            bouncy._contain()
            self.assertAlmostEqual(bouncy.vx, 1000 * .82 * 1.15)
            self.assertAlmostEqual(bouncy.vy, 200 * .66 * 1.15)
            sticky = launch(kind, preferences={'friction': 1.6})
            for motion in (base, sticky):
                motion.y, motion.vy, motion.vx = BOUNDS[3], 0, 1000
                motion.step(.05)
            self.assertAlmostEqual(sticky.vx, 1000 * math.exp(-4.5 * 1.6 * .05))
            self.assertLess(sticky.vx, base.vx)

    def test_fields_are_repaired_individually(self):
        normal = dict.fromkeys(('strength', 'gravity', 'rebound', 'friction'), 1.)
        self.assertEqual(PRESETS['normal'], normal)
        self.assertEqual(RANGES, {
            'strength': (.6, 1.4), 'gravity': (.7, 1.4),
            'rebound': (.6, 1.15), 'friction': (.6, 1.6),
        })
        for bad in (None, True, 'springy', 22, []):
            self.assertEqual(normalize_motion(bad), normal)
        for key, (low, high) in RANGES.items():
            for value in (None, [], {}, False, '1.2', 10**500, math.nan,
                          math.inf, -math.inf, low - .001, high + .001):
                partial = dict(PRESETS['springy'], extra=True)
                partial[key] = value
                result = normalize_motion(partial)
                self.assertEqual(result, {**PRESETS['springy'], key: 1.})
                self.assertIs(partial[key], value)
            for value in (low, high):
                self.assertEqual(normalize_motion({key: value})[key], value)

    def test_presets_and_release_snapshot(self):
        self.assertEqual(set(PRESETS), {'gentle', 'normal', 'springy'})
        for settings in PRESETS.values():
            self.assertEqual(normalize_motion(settings), settings)
        for kind in ('flick', 'sling'):
            live = PRESETS['gentle'].copy()
            motion = launch(kind, preferences=live)
            normal = launch(kind, preferences=PRESETS['normal'])
            reference = launch(kind, preferences=PRESETS['gentle'])
            self.assertLess(motion.vx, normal.vx)
            live.update(PRESETS['springy'])
            for _ in range(720):
                motion.step(1/60)
                reference.step(1/60)
                self.assertEqual(state(motion), state(reference))
                if not motion.active:
                    break
            self.assertFalse(motion.active)
            motion.begin((820, 310), (0, 0), 12)
            if kind == 'sling':
                self.assertTrue(motion.sling((-125, 92), BOUNDS, preferences=live))
            else:
                motion.aim((1060, 310), (240, 0), 12.05)
                motion.release(12.05, BOUNDS, preferences=live)
            self.assertGreater(motion.vx, normal.vx)
            self.assertEqual(state(motion), state(launch(kind, preferences=PRESETS['springy'])))

    def test_all_extremes_settle_in_bounds_at_multiple_frame_rates(self):
        corners = [dict(zip(RANGES, values)) for values in product(*RANGES.values())]
        intervals = ((1/30,), (1/60,), (1/144,), (.003, .032, .08, .007, .021))
        for prefs, steps, kind in product(corners + list(PRESETS.values()), intervals,
                                          ('floor', 'flick', 'sling', 'vertical')):
            with self.subTest(preferences=prefs, steps=steps, kind=kind):
                if kind == 'vertical':
                    motion = DragMotion()
                    motion.begin((600, 12), (0, 0), 0)
                    self.assertTrue(motion.sling((0, -180), BOUNDS, preferences=prefs))
                else:
                    motion = launch(kind, preferences=prefs)
                self.assertTrue(motion.flying)
                elapsed = 0
                for dt in cycle(steps):
                    elapsed += dt
                    motion.step(dt)
                    self.assertTrue(all(map(math.isfinite, state(motion))))
                    self.assertTrue(0 <= motion.x <= BOUNDS[2] and 0 <= motion.y <= BOUNDS[3])
                    self.assertLess(elapsed, 12)
                    if not motion.active:
                        break
                self.assertEqual((motion.y, motion.vx, motion.vy), (BOUNDS[3], 0, 0))
                final = state(motion)
                motion.step(.1)
                self.assertEqual(state(motion), final)

    def test_slide_and_precise_placement_unaffected(self):
        for prefs in PRESETS.values():
            self.check_baseline('slide', preferences=prefs)
            motion = DragMotion()
            motion.begin((500, 380), (0, 0), 0)
            motion.aim((532, 301), (32, -79), .03)
            motion.release(.2, BOUNDS, preferences=prefs)
            self.assertEqual(motion.step(.1), (532, 301))
            self.assertFalse(motion.flying)
            self.assertIsNone(motion.flight)


if __name__ == '__main__':
    unittest.main(verbosity=2)
