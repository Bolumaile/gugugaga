"""Roaming preferences and the placement button in the real settings tab."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sequence_loading_check import APP, D, make_pet, close_pet


class RoamingControls(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(D, 'CONFIG_PATH', str(folder / 'cfg.json')))
        self.enterContext(patch.object(D, 'STATE_PATH', str(folder / 'state.json')))
        self.pet = make_pet()
        self.addCleanup(close_pet, self.pet)
        self.panel = self.pet.open_controls('settings')
        self.addCleanup(self.panel.close)

    def test_three_modes_persist_without_enabling_auto_play(self):
        combo = self.panel.roaming_mode
        self.assertEqual(combo.currentData(), 'stay')
        self.assertEqual([(combo.itemData(i), combo.itemText(i)) for i in range(combo.count())],
                         [('stay', '乖乖陪伴'), ('free', '自由活动'), ('explore', '探险模式')])
        for mode in ('free', 'explore', 'stay', 'explore'):
            combo.setCurrentIndex(combo.findData(mode))
            self.assertEqual(self.pet.cfg['roaming_mode'], mode)
            cfg = D.load_config()
            self.assertEqual(cfg['roaming_mode'], mode)
            self.assertFalse(cfg['auto_play'])
        self.panel.close()
        self.pet.cfg = D.load_config()
        from core.control_center import ControlCenter
        with patch.object(self.pet, 'apply_preferences') as change:
            reopened = ControlCenter(self.pet)
            self.addCleanup(reopened.close)
            reopened.refresh()
            self.assertEqual(reopened.roaming_mode.currentData(), 'explore')
            self.pet.cfg['roaming_mode'] = 'stay'
            reopened.refresh()
            self.assertEqual(reopened.roaming_mode.currentData(), 'stay')
            change.assert_not_called()

    def test_placement_button_targets_user_anchor_at_small_window_size(self):
        panel = self.panel
        panel.resize(460, 360)
        APP.processEvents()
        scroll = panel.tabs.currentWidget()
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        button = panel.return_to_placement
        scroll.ensureWidgetVisible(button)
        self.assertTrue(scroll.viewport().rect().contains(
            button.mapTo(scroll.viewport(), button.rect().center())))
        self.assertEqual(button.text(), '回到放置点')
        self.assertIn('10 分钟', panel.roaming_hint.text())
        with patch.object(self.pet, 'return_to_placement') as home, \
                patch.object(self.pet, '_reset_pos') as reset:
            button.click()
            home.assert_called_once_with()
            reset.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
