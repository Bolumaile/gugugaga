"""Verify menu metadata, the context index, and the preferences on disk."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import sequence_catalog as catalog
from core.config_store import ConfigStore, normalize_settings


class CategoryMetadata(unittest.TestCase):
    def test_every_category_is_represented_and_every_clip_is_classified(self):
        self.assertEqual(list(catalog.CATEGORIES),
                         ['daily', 'food', 'play', 'focus', 'comfort', 'interaction', 'bedtime'])
        self.assertEqual(set(catalog.CATEGORIES),
                         {s.category for s in catalog.SPECS.values() if 'menu' in s.roles})
        for name, spec in catalog.SPECS.items():
            with self.subTest(clip=name):
                self.assertEqual(spec.name, name)
                self.assertIn(spec.category, catalog.CATEGORIES)
                self.assertTrue(spec.entry and spec.exit)
                self.assertIsInstance(spec.mirror_allowed, bool)
                self.assertIsInstance(spec.contexts, tuple)
                self.assertIn(spec.prop_cleanup, ('none', 'clip_end', 'on_exit'))
        for name, category in [('stretch', 'daily'), ('drink_water', 'food'),
                               ('blow_bubbles', 'play'), ('typing_still', 'focus'),
                               ('self_comfort', 'comfort'), ('wave', 'interaction'),
                               ('dream_blanket', 'bedtime')]:
            self.assertEqual(catalog.SPECS[name].category, category)

    def test_clip_safety_and_step_ranges(self):
        for name in ('draw_heart', 'stamp_today', 'upside_book', 'watch_paper_plane',
                     'plane_returns', 'typing_still', 'walk_left', 'march_in_place'):
            self.assertFalse(catalog.SPECS[name].mirror_allowed)
        self.assertEqual(catalog.SPECS['draw_heart'].prop_cleanup, 'clip_end')
        self.assertEqual(catalog.SPECS['typing_still'].prop_cleanup, 'on_exit')
        self.assertEqual(catalog.SPECS['stretch'].prop_cleanup, 'none')
        self.assertIsNone(catalog.SPECS['draw_heart'].movement)
        for key, window in [('walk_left', (6, 26)), ('march_in_place', (34, 131))]:
            self.assertEqual(catalog.SPECS[key].movement, window)
            count = json.loads((catalog.RIG_DIR/'seq'/key/'meta.json').read_text('utf-8'))['count']
            self.assertTrue(0 <= window[0] < window[1] < count)

    def test_context_lookup_in_both_directions(self):
        expected = {
            'morning': ('rehearse_hello',), 'return': ('seat_for_you',),
            'focus_complete': ('self_award',), 'task_complete': ('quiet_applause',),
            'work_break': ('stretch', 'drink_water'),
            'lunch': ('hot_bun', 'big_rice_ball', 'endless_noodle'),
            'tea': ('sneak_cake', 'cotton_kiss'), 'late': ('self_comfort',),
            'head_pat': ('draw_heart',), 'no_interaction': ('borrow_courage', 'shy_peek'),
            'thrown': ('not_scared',), 'bedtime': ('dream_blanket',),
        }
        for context, names in expected.items():
            self.assertEqual(catalog.CONTEXT_ACTIONS[context], names)
            for key in names:
                self.assertIn(context, catalog.SPECS[key].contexts)
        for spec in catalog.SPECS.values():
            for context in spec.contexts:
                self.assertIn(spec.name, catalog.CONTEXT_ACTIONS[context])


class CategoryPreferences(unittest.TestCase):
    def setUp(self):
        self.defaults = dict(category_weights={}, height=180, bubble=True)

    def test_corrupt_values_are_dropped_individually(self):
        for bad in (0, .249, 4.01, True, '2', None, 10**400, [], {}, float('inf'), float('nan')):
            raw = dict(category_weights={'food': .25, 'play': 4, 'comfort': bad, 'unknown': 2})
            result = normalize_settings(raw, self.defaults)['category_weights']
            self.assertEqual(result, {'food': .25, 'play': 4.0})
            self.assertIsInstance(result['play'], float)
        for bad in ('oops', [], True, None, 2):
            result = normalize_settings(dict(category_weights=bad), self.defaults)
            self.assertEqual(result['category_weights'], {})

    def test_temporary_defaults_do_not_mutate_future_profiles(self):
        for raw in (None, {}, {'category_weights': {}}):
            cfg = normalize_settings(raw, self.defaults)
            cfg['category_weights']['food'] = 3
            self.assertEqual(self.defaults['category_weights'], {})
        with tempfile.TemporaryDirectory() as folder:
            store = ConfigStore(Path(folder)/'missing.json', self.defaults)
            store.load()['category_weights']['food'] = 3
            self.assertEqual(store.load()['category_weights'], {})

    def test_upgrade_save_and_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'prefs.json'
            path.write_text('{"bubble":false}', encoding='utf-8')
            store = ConfigStore(path, self.defaults)
            cfg = store.load()
            self.assertEqual(cfg['category_weights'], {})
            cfg['category_weights'] = {'daily': 1, 'food': 3.5, 'comfort': .75}
            self.assertTrue(store.save(cfg))
            cfg = ConfigStore(path, self.defaults).load()
            self.assertEqual(cfg['category_weights'], {'food': 3.5, 'comfort': .75})
            self.assertFalse(cfg['bubble'])
            cfg['category_weights'] = {}
            self.assertTrue(store.save(cfg))
            self.assertEqual(store.load()['category_weights'], {})
            self.assertEqual(json.loads(store.backup.read_text('utf-8'))['category_weights'],
                             {'food': 3.5, 'comfort': .75})


if __name__ == '__main__':
    unittest.main(verbosity=2)
