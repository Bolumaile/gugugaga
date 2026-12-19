"""Continuous small-pet playback: real host frames, loading and state guards."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch, PropertyMock

from sequence_loading_check import A, D, make_pet, close_pet


class ContinuousPlayChecks(unittest.TestCase):
    def setUp(self):
        self.pet = make_pet()
        self.addCleanup(close_pet, self.pet)
        self.pet.cfg.update(auto_play=True, continuous_play=True)
        self.pet.show()

    def ready_pair(self):
        self.pet.rig.load_seq('stretch')
        self.pet.rig.load_seq('drink_water')
        self.pet.CONTINUOUS_PLAY_SEQS = (('stretch', A.stretch_video), ('drink_water', A.drink_water_video))
        self.pet.do_action(A.stretch_video)

    def test_typing_takes_the_next_autonomous_handoff_without_cutting_a_manual_clip(self):
        p = self.pet
        self.ready_pair()
        p.rig.load_seq('typing_still')
        p.cfg['companion'] = True
        p.last_keypress = time.time()
        p.typing_until = p.last_keypress + 10
        manual = p.engine.action
        p._maybe_companion()
        p._maybe_idle_play(.016)
        self.assertIs(p.engine.action, manual)
        manual.elapsed = manual.duration - manual.FADE - .01
        p._maybe_companion()
        p._maybe_idle_play(.016)
        current = p.engine.action
        self.assertEqual(current.name, 'drink_water')
        p._maybe_companion()
        p._maybe_idle_play(.016)
        self.assertIs(p.engine.action, current)
        current.elapsed = current.duration - current.FADE - .01
        p._maybe_companion()
        p._maybe_idle_play(.016)
        self.assertIsNotNone(p._typing_seq())
        self.assertNotIn('typing_still', p._continuous_played)

    def test_next_clip_starts_before_idle_fade_and_uses_displayed_pixels(self):
        self.ready_pair()
        old = self.pet.engine.action
        old.elapsed = old.duration - old.FADE - .01
        self.pet.engine.step(0)
        self.pet._render()
        before = self.pet._frame.copy()
        self.pet._maybe_idle_play(.016)
        self.assertEqual(self.pet.engine.action.name, 'drink_water')
        self.pet.engine.step(0)
        self.pet._render()
        self.assertEqual(self.pet._frame, before)
        self.pet.engine.step(.17)
        self.pet._render()
        self.assertNotEqual(self.pet._frame, before)

    def test_sixty_successors_never_emit_idle_or_change_affection(self):
        self.ready_pair()
        with patch.object(self.pet.state, 'add') as effect:
            seen = []
            for _ in range(60):
                current = self.pet.engine.action
                current.elapsed = current.duration - current.FADE - .01
                self.pet.engine.step(0); self.pet._render()
                self.pet._maybe_idle_play(.016)
                self.pet.engine.step(.016); self.pet._render()
                seen.append(self.pet.engine.action.name)
                self.assertIn('__frame', self.pet.engine.nested())
            self.assertTrue(all(a != b for a,b in zip(seen, seen[1:])))
            effect.assert_not_called()

    def test_slow_successor_keeps_current_frame_without_sync_decode(self):
        self.pet.rig.load_seq('stretch')
        self.pet.CONTINUOUS_PLAY_SEQS = (('stretch', A.stretch_video), ('drink_water', A.drink_water_video))
        self.pet.do_action(A.stretch_video)
        current = self.pet.engine.action
        current.elapsed = current.duration-current.FADE-.01
        with patch.object(self.pet._loader, 'request', return_value='loading'), \
             patch.object(self.pet.rig, 'load_seq', side_effect=AssertionError('synchronous decode')):
            for _ in range(90):
                self.pet._maybe_idle_play(.016)
                self.pet.engine.step(.016); self.pet._render()
                self.assertIs(self.pet.engine.action, current)
                frame = self.pet.engine.nested()['__frame']
                self.assertEqual(frame.get('alpha', 1), 1)

    def test_visibility_drag_sleep_and_quiet_prevent_new_clips(self):
        self.ready_pair()
        for attribute in ('_user_hidden', 'dragging', 'sleeping', '_quiet'):
            with self.subTest(attribute=attribute):
                self.pet.engine.stop_action()
                setattr(self.pet, attribute, True)
                self.pet._maybe_idle_play(.016)
                self.assertIsNone(self.pet.engine.action)
                setattr(self.pet, attribute, False)

    def test_disabled_clips_and_typing_loop_are_not_overridden(self):
        self.ready_pair()
        self.pet.cfg['disabled_auto_actions'] = ['stretch', 'drink_water']
        self.pet.engine.stop_action(); self.pet._maybe_idle_play(.016)
        self.assertIsNone(self.pet.engine.action)
        self.pet.cfg['disabled_auto_actions'] = []
        typing = A.typing_loop()
        self.pet.engine.play(typing, force=True)
        self.pet._maybe_idle_play(.016)
        self.assertIs(self.pet.engine.action, typing)

    def test_old_large_config_migrates_to_small_and_preserves_other_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'settings.json'
            path.write_text(json.dumps(dict(height=900,bubble=False,focus_minutes=40)),encoding='utf-8')
            with patch.object(D, 'CONFIG_PATH', str(path)):
                cfg = D.load_config()
                self.assertEqual(cfg['height'],180)
                self.assertFalse(cfg['bubble'])
                self.assertEqual(cfg['focus_minutes'],40)

    def test_user_resize_request_and_menu_cannot_enlarge_pet(self):
        self.pet.set_height(900)
        self.assertEqual(self.pet.height_px,180)
        self.assertNotIn('调整大小',[a.text() for a in self.pet.menu.actions()])
        panel = self.pet.open_controls('settings')
        self.assertIn('continuous_play',panel.settings)
        self.assertFalse(hasattr(panel,'height_setting'))

    def test_pending_manual_clip_keeps_outgoing_frame_until_loaded(self):
        self.ready_pair()
        current = self.pet.engine.action
        current.elapsed = current.duration-current.FADE-.01
        self.pet._pending_action = dict(action=A.blow_bubbles_video(),generation=0,expires=0)
        self.pet._maybe_idle_play(.016)
        self.pet.engine.step(.016)
        self.assertIs(self.pet.engine.action,current)
        self.assertEqual(self.pet.engine.nested()['__frame'].get('alpha',1),1)

    def test_hide_clears_prepared_successor(self):
        self.ready_pair()
        self.pet._maybe_idle_play(.016)
        self.assertIsNotNone(self.pet._continuous_next)
        self.pet.hide()
        self.assertIsNone(self.pet._continuous_next)

    def test_focus_quiet_and_auto_off_stop_new_actions(self):
        self.ready_pair(); self.pet.engine.stop_action()
        with patch.object(type(self.pet.focus),'quiet',new_callable=PropertyMock,return_value=True):
            self.pet._maybe_idle_play(.016)
            self.assertIsNone(self.pet.engine.action)
        self.pet.cfg['auto_play']=False
        self.pet._maybe_idle_play(.016)
        self.assertIsNone(self.pet.engine.action)

    def test_one_enabled_action_can_loop_without_idle(self):
        self.ready_pair()
        self.pet.cfg['disabled_auto_actions']=['drink_water']
        current=self.pet.engine.action
        current.elapsed=current.duration-current.FADE-.01
        self.pet.engine.step(0); self.pet._render()
        before=self.pet._frame.copy()
        self.pet._maybe_idle_play(.016)
        self.assertIsNot(self.pet.engine.action,current)
        self.assertEqual(self.pet.engine.action.name,'stretch')
        self.pet.engine.step(0); self.pet._render()
        self.assertEqual(self.pet._frame,before)

    def test_continuous_preview_does_not_default_to_idle_intermission(self):
        panel=self.pet.open_controls('actions')
        self.assertFalse(panel.preview_chain.isChecked())

    def test_round_visits_each_enabled_clip_before_repeating(self):
        self.ready_pair(); self.pet.rig.load_seq('wave')
        self.pet.CONTINUOUS_PLAY_SEQS += (('wave',A.wave_video),)
        seen=[]
        with patch.object(D.random,'choice',side_effect=lambda pool:pool[0]):
            for _ in range(6):
                current=self.pet.engine.action
                current.elapsed=current.duration-current.FADE-.01
                self.pet.engine.step(0); self.pet._render()
                self.pet._maybe_idle_play(.016)
                seen.append(self.pet.engine.action.name)
        self.assertEqual(set(seen[:3]),{'wave','stretch','drink_water'})
        self.assertEqual(set(seen[3:]),{'wave','stretch','drink_water'})

    def test_trial_clips_can_be_selected_for_continuous_play_only(self):
        from PySide6.QtCore import Qt
        panel=self.pet.open_controls('actions')
        index=next(i for i in range(panel.action_list.count())
                   if panel.action_list.item(i).data(Qt.UserRole)=='scarf_nuzzle')
        panel.action_list.setCurrentRow(index)
        self.assertTrue(panel.auto_action.isEnabled())
        panel.auto_action.setChecked(False)
        self.assertIn('scarf_nuzzle',self.pet.cfg['disabled_auto_actions'])
        self.pet.apply_preferences({'continuous_play':False})
        self.assertFalse(panel.auto_action.isEnabled())


if __name__ == '__main__':
    unittest.main(verbosity=2)
