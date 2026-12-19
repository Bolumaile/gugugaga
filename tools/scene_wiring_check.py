"""Daily deduplication and bedtime cancellation through the desktop host."""
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sequence_loading_check import D, make_pet, close_pet


class SceneWiring(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(D, 'CONFIG_PATH', str(Path(temp)/'cfg.json')))
        self.enterContext(patch.object(D, 'is_fullscreen_video', return_value=False))
        self.idle = self.enterContext(patch.object(D, 'system_idle_seconds', return_value=0))
        self.pet = p = make_pet()
        self.addCleanup(close_pet, p)
        p.show()
        p.cfg.update(auto_play=True, continuous_play=True, context_companion=True,
                     sleep_after=90, yawn_after=60)
        p.state.energy=90
        p.context_timer.stop()
        self.local = datetime(2026,12,13,10)
        p.schedule.local_now = lambda: self.local

    def test_morning_merges_and_only_started_scene_persists(self):
        p = self.pet
        p.rig.load_seq('wave')
        p.rig.load_seq('rehearse_hello')
        p._greeted = False
        p._greet_once()
        self.assertFalse(p.cfg['scene_dates'])
        p._maybe_idle_play(.016)
        self.assertEqual(p.engine.action.name, 'rehearse_hello')
        self.assertEqual(D.load_config()['scene_dates'], {'morning': '2026-12-13'})
        p._context_tick()
        self.assertIsNone(p._scenes.current())

    def test_startup_does_not_spend_the_afternoon_window_before_greeting(self):
        p = self.pet
        self.local = datetime(2026, 12, 13, 16)
        p._greeted = False
        p._context_tick()
        self.assertIsNone(p._scenes.current())
        p._greeted = True
        p._context_tick()
        self.assertEqual(p._scenes.current(), 'tea')

    def test_sleep_prelude_only_during_inactivity(self):
        p = self.pet
        p.rig.load_seq('dream_blanket')
        self.idle.return_value = 49
        p._maybe_sleep(.02)
        p._maybe_idle_play(.02)
        self.assertEqual(p.engine.action.name, 'dream_blanket')
        self.idle.return_value = 0
        p._maybe_sleep(.02)
        self.assertNotEqual(getattr(p.engine.action, 'name', ''), 'dream_blanket')
        p._sleep_now()
        self.assertTrue(p.sleeping)

    def test_context_blocked_or_expired_cannot_overwrite_playback(self):
        p = self.pet
        p.rig.load_seq('wave')
        p.rig.load_seq('not_scared')
        p.CONTINUOUS_PLAY_SEQS = tuple(r for r in p.CONTINUOUS_PLAY_SEQS if r[0] in ('wave','not_scared'))
        clock = [0.]
        p.context.clock = lambda: clock[0]
        p.cfg['disabled_auto_actions'] = ['not_scared']
        p._offer_context('thrown', 'f1')
        p._maybe_idle_play(.01)
        self.assertEqual(p.engine.action.name, 'wave')
        self.assertIsNone(p._scenes.current())
        p.cfg['disabled_auto_actions'] = []
        self.assertTrue(p._offer_context('thrown','f2'))
        self.assertFalse(p._offer_context('thrown','f2'))
        clock[0] += 31
        self.assertIsNone(p._scenes.current())


if __name__ == '__main__':
    unittest.main(verbosity=2)
