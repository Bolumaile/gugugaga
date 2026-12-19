"""Verify the preferences that reach both real mouse-release paths."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QEvent, QPoint
import slingshot_check as events
from sequence_loading_check import D, make_pet, close_pet
from core.config_store import normalize_settings, ConfigStore


class Preferences(unittest.TestCase):
    def test_recover_bad_fields_only(self):
        for invalid in (None, False, 0, -1, float('nan'), float('inf'), 8, '1', {}, 10**400):
            with self.subTest(value=invalid):
                cfg = normalize_settings({'motion': {'strength': invalid, 'friction': 1.25, 'bad': 1},
                                          'impact_reactions': 0}, D.DEFAULT_CONFIG)
                self.assertEqual(cfg['motion'], dict(strength=1., gravity=1., rebound=1., friction=1.25))
                self.assertIs(cfg['impact_reactions'], True)

    def test_save_restart_and_defaults_not_shared(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'config.json'
            store = ConfigStore(path, D.DEFAULT_CONFIG)
            cfg = store.load()
            cfg['motion']['strength'] = 1.2
            self.assertEqual(D.DEFAULT_CONFIG['motion']['strength'], 1.)
            cfg.update(slingshot=False, sling_guide=False, impact_reactions=False)
            self.assertTrue(store.save(cfg))
            after = ConfigStore(path, D.DEFAULT_CONFIG).load()
            for key in ('slingshot','sling_guide','impact_reactions','motion'):
                self.assertEqual(after[key], cfg[key])

    def test_next_release_uses_current_settings_and_does_not_reset_slow_preview(self):
        p = make_pet()
        self.addCleanup(close_pet, p)
        self.enterContext(patch.object(p, '_save_settings', return_value=True))
        self.pet = p
        self.stamp = 1000
        p.show()
        p.move(230, 140)
        p.timer.stop()
        p.apply_preferences({'idle_speed': .25})
        for method in ('release','sling'):
            p._cancel_drag_motion()
            self.start = p.mapToGlobal(QPoint(55,55))
            p.apply_preferences({'motion': dict(strength=.8,gravity=.9,friction=1.25,rebound=.8)})
            events.SlingshotEvents.send(self, QEvent.MouseButtonDblClick if method=='sling' else QEvent.MouseButtonPress)
            events.SlingshotEvents.send(self, QEvent.MouseMove, QPoint(54,5), 16)
            m = p._drag_motion
            with patch.object(m, method, wraps=getattr(m,method)) as launch:
                events.SlingshotEvents.send(self, QEvent.MouseButtonRelease, QPoint(110,10), 16)
                self.assertEqual(launch.call_args.kwargs['preferences'], p.cfg['motion'])
            self.assertTrue(m.flying)
            before = (m.vx, m.vy, m.gravity)
            p.apply_preferences({'motion': {'strength':1.2,'gravity':1.4}})
            self.assertEqual(before, (m.vx,m.vy,m.gravity))
            self.assertEqual(p.engine.idle.speed, .25)


if __name__ == '__main__':
    unittest.main(verbosity=2)
