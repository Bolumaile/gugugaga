"""Visible, grounded idle motion through the real animation and rendering APIs."""
import os
from pathlib import Path
import sys
import unittest

os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np
from core.anim_skel import IdleDrive, SkelEngine
from core.rig import Rig


class IdleLoopChecks(unittest.TestCase):
    def still_eyes(self, height):
        idle = IdleDrive(H=height, seed=7)
        idle.next_blink = 1000
        idle.set_gaze(0, 0, force=True)
        return SkelEngine(idle)

    def test_default_idle_moves_the_body_at_small_and_large_sizes(self):
        for height in (180, 400):
            with self.subTest(height=height):
                rig = Rig(str(ROOT / 'rig'), work_h=height, lazy_seqs=True, runtime_mode=True)
                engine = SkelEngine(IdleDrive(H=height, seed=7))
                engine.step(1.5)
                first = np.asarray(rig.render(engine.nested())).astype(np.int16)
                engine.step(3)
                second = np.asarray(rig.render(engine.nested())).astype(np.int16)
                # The lower torso excludes eyes: blinking alone cannot pass.
                top = rig.pad_t + int(height * .60)
                bottom = rig.pad_t + int(height * .90)
                changed = np.max(np.abs(first[top:bottom] - second[top:bottom]), axis=2) > 8
                self.assertGreater(np.count_nonzero(changed), height,
                                   'Idle must visibly animate the body, not only the eyes')

    def test_loop_closes_without_a_jump_and_keeps_feet_grounded(self):
        for height in (180, 260, 400):
            with self.subTest(height=height):
                rig = Rig(str(ROOT / 'rig'), work_h=height, lazy_seqs=True, runtime_mode=True)
                engine = self.still_eyes(height)
                engine.step(0)
                start = np.asarray(rig.render(engine.nested())).astype(np.int16)
                start_area = np.count_nonzero(start[..., 3] > 128)
                bottoms = []
                previous = start
                deltas = []
                for index in range(1, 122):
                    engine.step(.05)
                    current = np.asarray(rig.render(engine.nested())).astype(np.int16)
                    opaque_y, _ = np.nonzero(current[..., 3] > 128)
                    self.assertGreater(len(opaque_y), start_area * .95,
                                       'The moving character must not lose body parts')
                    self.assertLess(len(opaque_y), start_area * 1.05,
                                    'Gentle breathing must not inflate the silhouette')
                    bottoms.append(int(opaque_y.max()))
                    deltas.append(float(np.abs(current - previous).mean()))
                    if index == 120:
                        self.assertLessEqual(np.abs(current - start).max(), 1,
                                             'The end of the loop must meet its start')
                    previous = current
                self.assertLessEqual(max(bottoms) - min(bottoms), 1,
                                     'Breathing must not make the feet hop')
                self.assertLess(max(deltas[-3:]), 1.5,
                                'The loop boundary must not flash or snap')

    def test_breathing_stays_within_existing_window_mask(self):
        from PIL import Image
        envelope = Image.open(ROOT / 'rig/_mask_envelope.png').convert('L')
        for height in (180, 260, 400):
            with self.subTest(height=height):
                rig = Rig(str(ROOT / 'rig'), work_h=height, lazy_seqs=True, runtime_mode=True)
                mask = np.asarray(envelope.resize((rig.canvas_w, rig.canvas_h), Image.Resampling.NEAREST)) > 0
                engine = self.still_eyes(height)
                for _ in range(48):
                    engine.step(.125)
                    alpha = np.asarray(rig.render(engine.nested()))[..., 3]
                    self.assertFalse(np.any((alpha > 0) & ~mask),
                                     'Idle motion must not be clipped by the window mask')

    def test_holds_and_disabled_idle_do_not_sway(self):
        rig = Rig(str(ROOT / 'rig'), work_h=180, lazy_seqs=True, runtime_mode=True)
        engine = self.still_eyes(180)
        engine.set_hold({'eye_l.alpha': 1.0})
        engine.step(1.5)
        first = rig.render(engine.nested()).tobytes()
        engine.step(3)
        self.assertEqual(first, rig.render(engine.nested()).tobytes())
        engine.clear_hold()
        engine.idle.enabled = False
        engine.step(1)
        first = rig.render(engine.nested()).tobytes()
        engine.step(3)
        self.assertEqual(first, rig.render(engine.nested()).tobytes())

    def test_six_clips_leave_and_rejoin_the_moving_idle_without_a_flash(self):
        from sequence_loading_check import A, D, make_pet, close_pet
        pet = make_pet()
        self.addCleanup(close_pet, pet)
        pet.engine.idle.next_blink = 1000
        pet.engine.idle.set_gaze(0, 0, force=True)
        names = {'stretch', 'drink_water', 'blow_bubbles',
                 'scarf_nuzzle', 'march_in_place', 'watch_paper_plane'}
        factories = {factory().name: factory for _, factory in A.MENU_LIVE}
        for name in sorted(names):
            with self.subTest(action=name):
                pet.rig.load_seq(name)
                pet.engine.step(1.5)
                pet._render()
                idle_image = pet._frame.copy()
                pet.do_action(factories[name])
                pet.engine.step(0)
                pet._render()
                self.assertEqual(pet._frame, idle_image,
                                 'Starting a clip must retain the currently moving idle image')
                action = pet.engine.action
                self.assertEqual(action.name, name)
                pet.engine.step(action.duration - .001)
                pet._render()
                last = np.asarray(pet._display_image).astype(np.int16)
                pet.engine.step(.002)
                pet._render()
                self.assertIsNone(pet.engine.action)
                next_image = np.asarray(pet._display_image).astype(np.int16)
                self.assertLess(float(np.abs(next_image - last).mean()), 1.0,
                                'The final clip frame must meet the animated idle backdrop')
                self.assertGreater(np.count_nonzero(next_image[..., 3]), 1000)
                pet.engine.step(.75)
                pet._render()
                self.assertNotEqual(pet._frame, D._qimage_from_pil(pet.rig.render({})),
                                    'After a clip, idle must keep moving rather than freeze')

    def test_settings_can_disable_and_restore_body_motion_and_save_the_choice(self):
        from sequence_loading_check import D, make_pet, close_pet
        pet = make_pet()
        self.addCleanup(close_pet, pet)
        panel = pet.open_controls('settings')
        toggle = panel.settings['idle_motion']
        self.assertTrue(toggle.isChecked())
        def torso():
            pet._render()
            top = pet.rig.pad_t + int(pet.height_px * .60)
            bottom = pet.rig.pad_t + int(pet.height_px * .90)
            return np.asarray(pet._display_image)[top:bottom].copy()
        toggle.setChecked(False)
        self.assertFalse(D.load_config()['idle_motion'])
        pet.engine.step(1.5)
        before = torso()
        pet.engine.step(3)
        self.assertTrue(np.array_equal(before, torso()))
        toggle.setChecked(True)
        self.assertTrue(D.load_config()['idle_motion'])
        before = torso()
        pet.engine.step(3)
        self.assertFalse(np.array_equal(before, torso()))

if __name__ == '__main__':
    unittest.main(verbosity=2)
