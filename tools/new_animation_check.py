"""Real menu, loader and renderer checks for the three manual trial animations."""
import unittest
from unittest.mock import patch
import numpy as np

from sequence_loading_check import APP, A, D, make_pet, close_pet, spin
from core.rig import Rig
from core.sequence_catalog import runtime_sequence_files
from pathlib import Path

TRIALS = [('伸懒腰', A.stretch_video, 31),
          ('捧杯喝水', A.drink_water_video, 61),
          ('原地吹泡泡', A.blow_bubbles_video, 61)]


class NewAnimationChecks(unittest.TestCase):
    def setUp(self):
        self.pet = make_pet()
        self.pet.show()
        self.addCleanup(close_pet, self.pet)

    def start(self, factory):
        self.pet.do_action(factory)
        self.assertTrue(spin(lambda: self.pet.engine.action is not None
                             and self.pet.engine.action.name == factory().name))
        self.pet.engine.step(.4)

    def test_all_six_direct_switches_replace_the_frame_source(self):
        for _, source, _ in TRIALS:
            for _, target, _ in TRIALS:
                if source is target:
                    continue
                with self.subTest(source=source.__name__, target=target.__name__):
                    self.start(source)
                    self.start(target)
                    pose = self.pet.engine.nested()
                    self.assertEqual(pose['__frame']['seq'], target().name)
                    self.assertIsNotNone(self.pet.rig.render(pose).getbbox())

    def test_hide_cancels_trial_and_manual_choice_can_show_and_wake(self):
        for _, factory, _ in TRIALS:
            with self.subTest(action=factory.__name__):
                self.start(factory)
                self.pet.hide()
                self.pet.show()
                self.pet.engine.step(.4)
                self.assertNotIn('__frame', self.pet.engine.nested())
                self.pet.hide()
                self.start(factory)
                self.assertTrue(self.pet.isVisible())
                self.pet._sleep_now()
                self.assertTrue(self.pet.sleeping)
                self.assertNotEqual(getattr(self.pet.engine.action, 'name', None), factory().name)
                self.start(factory)
                self.assertFalse(self.pet.sleeping)

    def test_trial_preserves_legacy_effect_and_only_requested_trials_auto_play(self):
        self.pet.state.energy = 50
        self.assertTrue(self.pet.play(A.stretch(), force=True))
        self.assertEqual(self.pet.state.energy, 48.5)
        self.assertEqual({name for name, _ in self.pet.AUTO_PLAY_SEQS},
                         {'wave', 'sit_down', 'stretch', 'drink_water'})

    def test_packaged_frames_render_at_three_supported_sizes(self):
        root = Path(D.RIG_DIR)
        packaged = set(runtime_sequence_files(root))
        for height in (180, 260, 400):
            rig = Rig(str(root), work_h=height, lazy_seqs=True, runtime_mode=True)
            envelope = D.GugugagaSkel._load_envelope((rig.canvas_h, rig.canvas_w))
            self.assertIsNotNone(envelope)
            for _, factory, count in TRIALS:
                name = factory().name
                with self.subTest(height=height, action=name):
                    self.assertIn(root/'seq'/name/'meta.json', packaged)
                    self.assertEqual(len([p for p in packaged if p.parent.name == name]), count+1)
                    frames = rig.load_seq(name)
                    self.assertEqual(len(frames), count)
                    for idx in range(count):
                        frame = rig.render({'__frame': dict(seq=name, idx=idx, alpha=1, only=1)})
                        self.assertIsNotNone(frame.getbbox(), (height, name, idx))
                        self.assertFalse(((np.asarray(frame)[..., 3] > 0) & ~envelope).any(),
                                         ('window mask clips visible alpha', height, name, idx))

    def test_both_menus_load_render_finish_and_only_apply_menu_effect(self):
        with patch.object(D.QSystemTrayIcon, 'show'):
            tray = D.build_tray(APP, self.pet)
        self.addCleanup(tray.deleteLater)
        for menu in [self.pet.menu, tray.contextMenu()]:
            submenu = next(a.menu() for a in menu.actions()
                           if a.text() == '动作')
            for label, factory, count in TRIALS:
                with self.subTest(menu=menu, action=label):
                    self.pet.state.mood = self.pet.state.energy = self.pet.state.affection = 50
                    row = next(a for a in submenu.actions() if a.text() == label)
                    self.assertTrue(row.isEnabled())
                    row.trigger()
                    name = factory().name
                    self.assertTrue(spin(lambda: self.pet.engine.action is not None
                                         and self.pet.engine.action.name == name))
                    action = self.pet.engine.action
                    self.assertIsInstance(action, D.FrameSeq)
                    self.assertEqual((action.count, action.fps, action.loop), (count, 6, False))
                    self.assertEqual((self.pet.state.mood, self.pet.state.energy,
                                      self.pet.state.affection), (51.5, 49.8, 50.3))
                    self.pet.engine.step(.4)
                    pose = self.pet.engine.nested()
                    self.assertEqual(pose['__frame']['seq'], name)
                    self.assertIsNotNone(self.pet.rig.render(pose).getbbox())
                    self.pet.engine.step(action.duration)
                    self.assertIsNone(self.pet.engine.action)
                    self.assertNotIn('__frame', self.pet.engine.nested())
                    self.assertIsNotNone(self.pet.rig.render(self.pet.engine.nested()).getbbox())


if __name__ == '__main__':
    unittest.main(verbosity=2)
