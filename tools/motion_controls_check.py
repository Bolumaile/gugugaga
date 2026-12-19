"""Exercise the real motion preferences, persistence, and preview clock."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sequence_loading_check import APP, D, make_pet, close_pet


class MotionControls(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(D, 'CONFIG_PATH', str(folder / 'cfg.json')))
        self.enterContext(patch.object(D, 'STATE_PATH', str(folder / 'state.json')))
        self.pet = pet = make_pet()
        self.addCleanup(close_pet, pet)
        self.panel = pet.open_controls('settings')
        self.addCleanup(self.panel.close)

    def test_presets_switches_and_reset_persist_without_touching_other_choices(self):
        panel = self.panel
        switches = ('slingshot', 'sling_guide', 'impact_reactions')
        for key in switches:
            self.assertTrue(panel.settings[key].isChecked())
            panel.settings[key].click()
            self.assertFalse(D.load_config()[key])
        from core.motion_preferences import PRESETS
        self.assertEqual(set(panel.motion_presets), {'normal', 'gentle', 'springy'})
        for name in ('gentle', 'normal', 'springy'):
            panel.motion_presets[name].click()
            loaded = D.load_config()
            self.assertEqual(loaded['motion'], PRESETS[name])
            self.assertTrue(panel.motion_presets[name].isChecked())
            self.assertFalse(any(loaded[key] for key in switches))
            for key, spin in panel.motion_fields.items():
                self.assertEqual(spin.value(), loaded['motion'][key])
        panel.reset_motion.click()
        loaded = D.load_config()
        self.assertTrue(all(loaded[key] and panel.settings[key].isChecked() for key in switches))
        self.assertFalse(loaded['bubble'])
        self.assertEqual(loaded['motion'], PRESETS['normal'])

    def test_manual_adjustments_merge_and_refresh_without_resaving(self):
        panel = self.panel
        self.assertEqual(set(panel.motion_fields), {'strength', 'gravity', 'rebound', 'friction'})
        from core.motion_preferences import RANGES
        expected = dict(self.pet.cfg['motion'])
        for key, spin in panel.motion_fields.items():
            self.assertEqual((spin.minimum(), spin.maximum()), RANGES[key])
            spin.setValue(spin.maximum())
            expected[key] = spin.maximum()
            self.assertEqual(D.load_config()['motion'], expected)
            self.assertFalse(any(b.isChecked() for b in panel.motion_presets.values()))
        with patch.object(self.pet, 'apply_preferences') as write:
            self.pet.cfg['motion'] = dict(expected, strength=1.05)
            panel.refresh()
            self.assertEqual(panel.motion_fields['strength'].value(), 1.05)
            write.assert_not_called()

    def test_all_six_pages_reflow_on_resize_without_horizontal_scrolling(self):
        panel = self.panel
        self.assertTrue({'actions','settings','focus','notes','records','chat'} <= panel.pages.keys())
        for width, height in [(460,360),(760,730),(460,360)]:
            panel.resize(width,height)
            for name,scroll in panel.pages.items():
                with self.subTest(width=width,page=name):
                    panel.tabs.setCurrentWidget(scroll)
                    APP.processEvents()
                    self.assertEqual(panel.width(),width)
                    self.assertEqual(scroll.horizontalScrollBar().maximum(),0)
                    self.assertLessEqual(scroll.widget().minimumSizeHint().width(),scroll.viewport().width())
                    self.assertLessEqual(scroll.widget().width(),scroll.viewport().width())

    def test_small_window_and_quarter_speed_preview(self):
        panel = self.panel
        panel.resize(460, 360)
        APP.processEvents()
        scroll = panel.tabs.currentWidget()
        scroll.ensureWidgetVisible(panel.reset_motion)
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        self.assertTrue(scroll.viewport().rect().contains(
            panel.reset_motion.mapTo(scroll.viewport(), panel.reset_motion.rect().center())))
        panel.preview_speed.setCurrentIndex(panel.preview_speed.findData(.25))
        panel.motion_presets['springy'].click()
        self.pet.rig.load_seq('wave')
        panel.search.setText('挥手')
        panel.preview_chain.setChecked(False)
        panel.tabs.setCurrentIndex(0)
        panel._preview_tick()
        self.assertEqual(panel.preview_action.name, 'wave')
        before = panel._preview_phase_time
        with patch('core.control_center.time.monotonic', return_value=panel._preview_time + .08):
            panel._preview_tick()
        self.assertAlmostEqual(panel._preview_phase_time - before, .02, places=6)


if __name__ == '__main__':
    unittest.main(verbosity=2)
