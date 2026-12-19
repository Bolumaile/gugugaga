"""Reproducible 1.7 upgrade fixtures. Never read the user's settings or save."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gugugaga_skel as host
from core.config_store import ConfigStore
from core.state import PetState


class UpgradeBaseline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'config.json'
        self.store = ConfigStore(self.path, host.DEFAULT_CONFIG, (host.HEIGHT_MIN, host.HEIGHT_MAX))
        self.legacy = dict(schema_version=1, height=400, always_on_top=False, bubble=False,
                           context_companion=False, continuous_play=False, focus_minutes=42,
                           favorite_actions=['draw_heart'], disabled_auto_actions=['self_award'],
                           placement=dict(x=.33, y=.44, grounded=False, screen='secondary'),
                           tasks=[dict(id='task_17', title='读书', seconds=83.5, done=False)])

    def check_legacy(self, cfg):
        self.assertEqual(cfg['height'], 180)
        for key in ('always_on_top', 'bubble', 'context_companion', 'continuous_play',
                    'focus_minutes', 'favorite_actions', 'disabled_auto_actions', 'placement'):
            self.assertEqual(cfg[key], self.legacy[key])
        for key, value in self.legacy['tasks'][0].items():
            self.assertEqual(cfg['tasks'][0][key], value)

    def test_default_and_existing_actions(self):
        cfg = self.store.load()
        self.assertTrue(cfg['continuous_play'] and cfg['auto_play'])
        self.assertEqual(cfg['height'], 180)
        actions = [key for key, _ in host.GugugagaSkel.CONTINUOUS_PLAY_SEQS]
        self.assertEqual(len(actions), len(set(actions)))
        self.assertGreaterEqual(len(actions), 71)
        self.assertTrue({'self_award', 'seat_for_you', 'quiet_applause'} <= set(actions))

    def test_upgrade_and_two_restarts(self):
        self.path.write_text(json.dumps(self.legacy), encoding='utf-8')
        state = str(self.path.with_name('state.json'))
        Path(state).write_text(json.dumps(dict(ts=100, mood=91, energy=44, affection=72)))
        for _ in range(2):
            cfg = self.store.load()
            self.check_legacy(cfg)
            self.assertTrue(self.store.save(cfg))
            pet = PetState(state, now=100)
            self.assertEqual((pet.mood, pet.energy, pet.affection), (91, 44, 72))
            self.assertTrue(pet.save(force=True, now=100))

    def test_torn_write_repair(self):
        self.store.backup.write_text(json.dumps(self.legacy))
        self.path.write_bytes(b'{')
        self.check_legacy(self.store.load())
        self.assertEqual(self.store.broken.read_bytes(), b'{')
        self.check_legacy(self.store.load())

    def test_readonly_then_retry(self):
        original = json.dumps(self.legacy).encode()
        self.path.write_bytes(original)
        with patch('core.config_store.os.replace', side_effect=PermissionError('read only')):
            self.assertFalse(self.store.save(dict(self.store.load(), focus_minutes=33)))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertTrue(self.store.save(dict(self.store.load(), focus_minutes=33)))
        self.assertEqual(self.store.load()['focus_minutes'], 33)

    def test_unknown_version_read_only(self):
        original = json.dumps(dict(self.legacy, schema_version=999, unknown='preserve')).encode()
        self.path.write_bytes(original)
        self.assertFalse(self.store.save(self.store.load()))
        self.assertEqual(self.path.read_bytes(), original)


if __name__ == '__main__':
    unittest.main(verbosity=2)
