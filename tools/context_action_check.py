"""A02. Exercise actual business events and the Qt animation handoff."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sequence_loading_check import D, close_pet, make_pet


class ContextActionChecks(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(D, 'CONFIG_PATH', str(directory/'settings.json')))
        self.enterContext(patch.object(D, 'STATE_PATH', str(directory/'state.json')))
        self.enterContext(patch.object(D, 'is_fullscreen_video', return_value=False))
        self.idle = self.enterContext(patch.object(D, 'system_idle_seconds', return_value=0))
        # Put the ordinary choice first. An unrestricted draw must not be able
        # to masquerade as a successful context-triggered animation.
        self.enterContext(patch.object(D.random, 'choices', side_effect=lambda rows, **kw: [rows[0]]))
        self.pet = pet = make_pet()
        self.addCleanup(close_pet, pet)
        pet.show()
        pet.context_timer.stop()
        pet.cfg.update(continuous_play=True, auto_play=True, context_companion=True,
                       bubble=False, focus_minutes=1, tasks=[])
        self.now = 1000.
        pet.context.clock = pet.focus.clock = lambda: self.now
        self.factories = dict(pet.CONTINUOUS_PLAY_SEQS)

    def pool(self, *targets):
        names = ('wave', 'sit_down', *targets)
        self.pet.CONTINUOUS_PLAY_SEQS = tuple((n, self.factories[n]) for n in names)
        for name in names:
            self.assertTrue(self.pet.rig.load_seq(name), name)

    def next_clip(self):
        pet = self.pet
        current = pet.engine.action
        if current:
            current.elapsed = current.duration-current.FADE-.01
            pet.engine.step(0)
            pet._render()
        pet._maybe_idle_play(.016)
        pet.engine.step(.016)
        pet._render()
        return getattr(pet.engine.action, 'name', None)

    def come_back(self):
        self.idle.return_value = 601
        self.pet._context_tick()
        self.idle.return_value = 0
        self.pet._context_tick()

    def add_task(self):
        self.assertTrue(self.pet.add_local_task('写一封信'))
        return self.pet.cfg['tasks'][0]['id']

    def finish_focus(self, task=None):
        self.pet.start_focus_session('focus', task)
        self.now += 60
        self.pet._focus_tick()
        self.assertEqual(self.pet.focus.status, 'complete')

    def test_return_with_text_disabled_replaces_prepared_successor_only_once(self):
        self.pool('seat_for_you')
        pet = self.pet
        self.assertEqual(self.next_clip(), 'wave')
        pet._maybe_idle_play(.016)
        self.assertEqual(pet._continuous_next[0], 'sit_down')
        self.come_back()
        self.assertFalse(pet.bubble.isVisible())
        self.assertEqual(pet.engine.action.name, 'wave')
        self.assertEqual(self.next_clip(), 'seat_for_you')
        pet._context_tick()
        self.assertEqual(self.next_clip(), 'sit_down')

    def test_focus_completion_and_immediate_checkoff_share_one_celebration(self):
        self.pool('self_award', 'quiet_applause')
        pet = self.pet
        identifier = self.add_task()
        self.finish_focus(identifier)
        pet.change_local_task(identifier)
        pet._focus_tick()
        self.assertEqual(self.next_clip(), 'self_award')
        self.assertFalse(pet.bubble.isVisible())
        saved = D.load_config()['tasks'][0]
        self.assertTrue(saved['done'])
        self.assertEqual(saved['seconds'], 60)
        self.assertEqual(self.next_clip(), 'wave')
        self.assertNotIn('quiet_applause', pet._continuous_played)

    def test_natural_focus_unbound_snooze_and_repeated_tick(self):
        self.pool('self_award')
        self.finish_focus()
        self.assertEqual(self.next_clip(), 'self_award')
        self.pet.snooze_focus_session()
        self.now += 301
        self.pet._focus_tick()
        self.pet._focus_tick()
        self.assertEqual(self.next_clip(), 'wave')

    def test_context_disabled_after_preload_releases_the_prepared_slot(self):
        self.pool('seat_for_you')
        p = self.pet
        self.assertEqual(self.next_clip(), 'wave')
        self.come_back()
        p._maybe_idle_play(.016)
        self.assertEqual(p._continuous_next[0], 'seat_for_you')
        p.apply_preferences({'context_companion': False})
        self.assertIsNone(p._scenes.current())
        self.assertIsNone(p._continuous_next)
        self.assertEqual(self.next_clip(), 'sit_down')

    def test_task_undo_redo_never_reoffers_reward(self):
        self.pool('quiet_applause')
        identifier = self.add_task()
        self.pet.change_local_task(identifier)
        self.assertEqual(self.next_clip(), 'quiet_applause')
        self.assertEqual(self.next_clip(), 'wave')
        self.pet.change_local_task(identifier)
        self.pet.change_local_task(identifier)
        self.assertTrue(D.load_config()['tasks'][0]['done'])
        self.assertEqual(self.next_clip(), 'sit_down')

    def test_disabling_context_prevents_all_three_without_silencing_reminder(self):
        self.pool('self_award', 'quiet_applause', 'seat_for_you')
        pet = self.pet
        pet.cfg.update(context_companion=False, bubble=True)
        self.come_back()
        self.finish_focus()
        self.assertTrue(pet.bubble.isVisible())
        self.assertIn('专注完成', pet.bubble.text)
        pet.change_local_task(self.add_task())
        self.assertEqual(self.next_clip(), 'wave')

    def test_auto_off_never_starts_or_defers_context(self):
        self.pool('self_award', 'quiet_applause', 'seat_for_you')
        pet = self.pet
        pet.cfg['auto_play'] = False
        self.come_back()
        self.finish_focus()
        pet.change_local_task(self.add_task())
        self.assertIsNone(self.next_clip())
        pet.cfg['auto_play'] = True
        self.assertEqual(self.next_clip(), 'wave')

    def test_hidden_while_loading_drops_old_return(self):
        self.pool('seat_for_you')
        pet = self.pet
        pet.rig.seqs['seat_for_you'] = None
        with patch.object(pet._loader, 'request', return_value='loading') as request:
            self.come_back()
            pet._maybe_idle_play(.016)
            self.assertIn('seat_for_you', [call.args[0] for call in request.call_args_list])
            self.assertNotIn('seat_for_you', pet._continuous_played)
        pet.hide()
        pet.show()
        pet.rig.load_seq('seat_for_you')
        pet._on_sequence_ready('seat_for_you')
        self.assertEqual(self.next_clip(), 'wave')


if __name__ == '__main__':
    unittest.main(verbosity=2)
