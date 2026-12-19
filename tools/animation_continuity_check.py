"""Playback continuity through the real host, loader and frame timeline."""
import threading
import time
import unittest
from unittest.mock import patch

from sequence_loading_check import A, D, make_pet, close_pet, spin


class ContinuityChecks(unittest.TestCase):
    def setUp(self):
        self.pet = make_pet()
        self.pet.show()
        self.addCleanup(close_pet, self.pet)

    def test_clip_fades_during_its_last_160ms_without_an_invisible_tail(self):
        for factory in (A.stretch_video, A.drink_water_video, A.blow_bubbles_video):
            with self.subTest(clip=factory.__name__):
                action = factory()
                self.pet.engine.play(action, force=True)
                self.pet.engine.step(.08)
                self.assertAlmostEqual(self.pet.engine.nested()['__frame']['alpha'], .5)
                self.pet.engine.step(action.duration - .16)
                frame = self.pet.engine.nested()['__frame']
                self.assertAlmostEqual(frame['alpha'], .5)
                self.assertEqual(frame['idx'], action.count - 1)
                self.pet.engine.step(.081)
                self.assertIsNone(self.pet.engine.action)
                self.assertNotIn('__frame', self.pet.engine.nested())

    def test_cold_menu_choice_keeps_current_animation_until_ready(self):
        self.pet.rig.load_seq('stretch')
        self.pet.do_action(A.stretch_video)
        self.pet.engine.step(1)
        self.pet._render()
        current = self.pet.engine.action
        gate = threading.Event()
        decoder = self.pet._loader.decoder
        def delayed(meta, cancel):
            gate.wait(3)
            return decoder(meta, cancel)
        self.pet._loader.decoder = delayed
        try:
            self.pet.do_action(A.drink_water_video)
            self.assertIs(self.pet.engine.action, current,
                          'Loading another clip interrupted the visible animation')
            self.pet.engine.step(.1)
            self.assertGreater(current.elapsed, 1)
        finally:
            gate.set()
        self.assertTrue(spin(lambda: getattr(self.pet.engine.action, 'name', None)
                             == 'drink_water'))

    def test_six_ready_switches_start_from_the_displayed_image_then_finish(self):
        factories = (A.stretch_video, A.drink_water_video, A.blow_bubbles_video)
        for factory in factories:
            self.pet.rig.load_seq(factory().name)
        for source in factories:
            for target in factories:
                if source is target:
                    continue
                with self.subTest(source=source.__name__, target=target.__name__):
                    self.pet.do_action(source)
                    self.pet.engine.step(1)
                    self.pet._render()
                    before = self.pet._frame.copy()
                    self.pet.do_action(target)
                    self.pet.engine.step(0)
                    self.pet._render()
                    self.assertEqual(self.pet._frame, before,
                                     'Switching flashed idle instead of retaining the outgoing image')
                    self.pet.engine.step(.2)
                    self.pet._render()
                    self.assertEqual(self.pet._frame, D._qimage_from_pil(
                        self.pet.rig.render(self.pet.engine.nested())))

    def tick_at(self, now):
        with patch.object(D.time, 'time', return_value=now), \
             patch.object(D.time, 'monotonic', return_value=now), \
             patch.object(self.pet.input_watcher, 'poll', return_value=(False, 0)), \
             patch.object(D, 'is_fullscreen_video', return_value=False):
            self.pet._tick()

    def test_automatic_water_and_stretch_respect_cooldown_and_do_not_repeat(self):
        self.pet.cfg['auto_play'] = True
        now = time.time() + 200
        self.pet.last_interaction = self.pet.last_activity = now - 1000
        for name in ('wave', 'sit_down', 'stretch', 'drink_water'):
            self.pet.rig.load_seq(name)
        def prefer_new(pool):
            for name in ('drink_water', 'stretch', 'wave', 'sit_down'):
                for row in pool:
                    if row[0] == name:
                        return row
            self.fail('No eligible action')
        with patch.object(D.random, 'choice', side_effect=prefer_new):
            for seconds, expected in ((0, 'drink_water'), (50, 'stretch'),
                                      (100, 'wave'), (150, 'drink_water')):
                self.tick_at(now + seconds)
                self.assertIsNotNone(self.pet.engine.action)
                self.assertEqual(self.pet.engine.action.name, expected)
                action = self.pet.engine.action
                self.tick_at(now + seconds + 1)
                self.assertIs(self.pet.engine.action, action)
                self.pet.engine.step(action.duration)
                self.assertIsNone(self.pet.engine.action)

    def test_only_previous_auto_candidate_keeps_idle_instead_of_repeating(self):
        self.pet.cfg['auto_play'] = True
        self.pet.rig.load_seq('wave')
        now = time.time() + 200
        self.pet.last_interaction = self.pet.last_activity = now - 1000
        self.tick_at(now)
        self.assertEqual(self.pet.engine.action.name, 'wave')
        self.pet.engine.step(self.pet.engine.action.duration)
        self.tick_at(now + 50)
        self.assertIsNone(self.pet.engine.action, 'The only candidate repeated immediately')

    def test_manual_start_sets_auto_cooldown_but_rejected_start_does_not(self):
        self.pet.cfg['auto_play'] = True
        self.pet.rig.load_seq('drink_water')
        now = time.time() + 200
        self.pet.last_interaction = self.pet.last_activity = now - 1000
        with patch.object(D.time, 'monotonic', return_value=now):
            self.pet.do_action(A.drink_water_video)
        self.pet.engine.step(self.pet.engine.action.duration)
        self.tick_at(now + 119)
        self.assertIsNone(self.pet.engine.action)
        self.tick_at(now + 120)
        self.assertEqual(self.pet.engine.action.name, 'drink_water')
        self.pet.engine.step(self.pet.engine.action.duration)
        self.pet.rig.load_seq('stretch')
        self.pet.engine.play(A.blink_double(), force=True)
        self.pet.engine.action.priority = D.Priority.CLICK
        with patch.object(D.time, 'monotonic', return_value=now + 130):
            self.assertFalse(self.pet.play(A.stretch_video(), D.Priority.AUTONOMOUS))
        self.pet.engine.step(10)
        self.tick_at(now + 170)
        self.assertEqual(self.pet.engine.action.name, 'stretch')

    def test_rapid_switch_hide_and_resize_do_not_resurrect_old_pixels(self):
        for name in ('stretch', 'drink_water', 'blow_bubbles'):
            self.pet.rig.load_seq(name)
        self.pet.do_action(A.stretch_video)
        self.pet.engine.step(1)
        self.pet._render()
        self.pet.do_action(A.drink_water_video)
        self.pet.engine.step(.08)
        self.pet._render()
        before = self.pet._frame.copy()
        self.pet.do_action(A.blow_bubbles_video)
        self.pet.engine.step(0)
        self.pet._render()
        self.assertEqual(self.pet._frame, before)
        self.pet.hide()
        self.pet.show()
        self.pet.engine.step(0)
        self.pet._render()
        self.assertEqual(self.pet._frame, D._qimage_from_pil(
            self.pet.rig.render(self.pet.engine.nested())))
        self.pet.do_action(A.stretch_video)
        self.pet.engine.step(1)
        self.pet._render()
        self.pet.do_action(A.drink_water_video)
        self.pet.engine.step(.08)
        self.pet._render()
        with patch.object(self.pet, '_save_settings'), patch.object(self.pet, '_schedule_position_save'):
            self.pet._set_render_height(260)
        self.assertEqual(self.pet._frame, D._qimage_from_pil(
            self.pet.rig.render(self.pet.engine.nested())))

    def test_transparent_crossfade_preserves_color_and_finishes_without_trails(self):
        from PIL import Image
        from core.rig import blend_display_frames
        # A half-visible red pixel fading towards transparent blue must stay red.
        red = Image.new('RGBA', (1, 1), (255, 0, 0, 128))
        empty_blue = Image.new('RGBA', (1, 1), (0, 0, 255, 0))
        self.assertEqual(blend_display_frames(red, empty_blue, .5).getpixel((0, 0)),
                         (255, 0, 0, 64))
        self.assertEqual(blend_display_frames(red, empty_blue, 1).tobytes(), empty_blue.tobytes())

    def test_waking_from_both_sleep_stages_uses_existing_wake_rendering(self):
        for name in ('sleep_down', 'doze_loop', 'drink_water'):
            self.pet.rig.load_seq(name)
        for stage in ('lie', 'doze'):
            with self.subTest(stage=stage), patch.object(D.QTimer, 'singleShot'):
                now = time.time()
                self.pet._sleep_now()
                self.tick_at(now + 4)
                self.assertEqual(self.pet.engine.action.tag, 'lie')
                if stage == 'doze':
                    lie = self.pet.engine.action
                    self.pet.engine.step(lie.duration - lie.elapsed - .08)
                    self.tick_at(now + 7)
                self.assertEqual(self.pet.engine.action.tag, stage)
                self.pet.engine.step(.3)
                self.pet._render()
                self.pet.do_action(A.drink_water_video)
                self.assertFalse(self.pet.sleeping)
                self.pet.engine.step(0)
                self.pet._render()
                self.assertEqual(self.pet._frame, D._qimage_from_pil(
                    self.pet.rig.render(self.pet.engine.nested())),
                    'Waking applied a second transition over the sleep pose')

    def test_sleep_chain_hands_off_on_last_frame_before_fading_to_standing(self):
        for name in ('sleep_down', 'doze_loop'):
            self.pet.rig.load_seq(name)
        with patch.object(D.QTimer, 'singleShot'):
            now = time.time()
            self.pet._sleep_now()
            self.tick_at(now + 4)
            lie = self.pet.engine.action
            self.assertEqual(lie.name, 'sleep_down')
            self.pet.engine.step((lie.count - 1) / lie.fps - lie.elapsed + .001)
            frame = self.pet.engine.nested()['__frame']
            self.assertEqual(frame['idx'], lie.count - 1)
            self.assertEqual(frame.get('alpha', 1), 1)
            self.tick_at(now + 7)
            self.assertEqual(self.pet.engine.action.name, 'doze_loop')
            self.assertEqual(self.pet.engine.nested()['__frame'].get('alpha', 1), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
