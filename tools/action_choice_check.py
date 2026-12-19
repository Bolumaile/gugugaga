"""Check the actual host boundary as well as deterministic category selection."""
import random
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from sequence_loading_check import D, A, make_pet, close_pet


class ChoiceTests(unittest.TestCase):
    def test_complete_rounds_with_extreme_preferences(self):
        from core.action_choice import choose_action, weight
        from core.sequence_catalog import SPECS
        rows = D.GugugagaSkel.CONTINUOUS_PLAY_SEQS
        keys = {n for n, _ in rows}
        self.assertGreaterEqual(len(keys), 71)
        rng = random.Random(21)
        previous = None
        for _ in range(2):
            played = set()
            for _ in range(len(rows)):
                name, _ = choose_action(rows, played, previous, {'food': 4, 'daily': .25},
                                        12, 10, 20, rng=rng)
                self.assertNotEqual(name, previous)
                self.assertNotIn(name, played)
                played.add(name)
                previous = name
            self.assertEqual(played, keys)
        self.assertGreater(weight('food', {}, 12, 80, 80), weight('food', {}, 10, 80, 80))
        self.assertGreater(weight('comfort', {}, 11, 10, 10), weight('comfort', {}, 11, 90, 90))
        self.assertLess(weight('play', {}, 11, 90, 10), weight('play', {}, 11, 90, 90))
        self.assertEqual({SPECS[k].category for k in keys},
                         {'daily','food','play','focus','comfort','interaction','bedtime'})

    def test_context_keeps_unplayed_candidates_only(self):
        from core.action_choice import choose_action
        rows = [('stretch', 1), ('drink_water', 2), ('wave', 3)]
        specs = {n: SimpleNamespace(category='daily' if n != 'wave' else 'interaction')
                 for n, _ in rows}
        played = {'stretch'}
        def choose():
            return choose_action(rows, played, 'stretch', {}, 12, 50, 60,
                                 preferred=('stretch',), specs=specs)
        self.assertEqual(choose(), rows[1])
        self.assertEqual(played, {'stretch'})
        played.add('drink_water')
        self.assertIsNone(choose())
        self.assertIsNone(choose_action([], set(), None, {}, 12, 50, 60))

    def test_disabled_during_decode_and_explicit_manual_play(self):
        pet = make_pet()
        self.addCleanup(close_pet, pet)
        pet.show()
        pet.cfg.update(continuous_play=True, auto_play=True)
        pet.CONTINUOUS_PLAY_SEQS = (('stretch', A.stretch_video), ('drink_water', A.drink_water_video),
                                    ('wave', A.wave_video))
        pet.rig.load_seq('stretch')
        pet.rig.load_seq('wave')
        pet.do_action(A.stretch_video)
        pet._continuous_played = {'stretch'}
        pet._continuous_next = pet.CONTINUOUS_PLAY_SEQS[1]
        current = pet.engine.action
        current.elapsed = current.duration-current.FADE-.01
        with patch.object(pet._loader, 'request', return_value='loading'):
            pet._maybe_idle_play(.016)
            pet.engine.step(.016)
        self.assertEqual(pet._continuous_played, {'stretch'})
        pet.cfg['disabled_auto_actions'] = ['drink_water']
        pet.rig.load_seq('drink_water')
        with patch.object(pet.state, 'add') as effect:
            pet._on_sequence_ready('drink_water')
            pet._maybe_idle_play(.016)
            self.assertEqual(pet.engine.action.name, 'wave')
            self.assertEqual(pet._continuous_played, {'stretch', 'wave'})
            self.assertNotIn('drink_water', pet._auto_started)
            effect.assert_not_called()
        pet.do_action(A.drink_water_video)
        self.assertEqual(pet.engine.action.name, 'drink_water')


if __name__ == '__main__':
    unittest.main(verbosity=2)
