"""Inspect real rendered transitions without moving or interrupting the pet."""
import unittest
from unittest.mock import patch
from sequence_loading_check import make_pet, close_pet, spin, APP
from PySide6.QtCore import Qt


class PreviewChecks(unittest.TestCase):
    def setUp(self):
        self.pet = make_pet(); self.pet.show(); self.addCleanup(close_pet, self.pet)
        self.panel = self.pet.open_controls('actions')
        row = next(i for i in range(self.panel.action_list.count())
                   if self.panel.action_list.item(i).data(Qt.UserRole) == 'stretch')
        self.panel.action_list.setCurrentRow(row)
        self.assertTrue(spin(lambda: self.panel.preview_action is not None
                            and self.panel.preview_action.name == 'stretch'))

    def test_chain_pause_slow_motion_and_background_keep_desktop_untouched(self):
        panel = self.panel
        self.pet.engine.step(.01); self.pet._render()
        desktop = self.pet._frame.copy()
        panel.preview_chain.setChecked(True); panel.replay.click()
        panel.preview_timer.stop()
        panel.preview_speed.setCurrentIndex(1)  # half speed
        now = [panel._preview_time]
        with patch('core.control_center.time.monotonic', side_effect=lambda: now[0]):
            for _ in range(10):
                now[0] += .1; panel.preview_timer.timeout.emit()
            self.assertIn('动作前待机', panel.preview_status.text())
            panel.pause_preview.click()
            before = panel.preview.pixmap().toImage().copy()
            now[0] += 20; panel.preview_timer.timeout.emit()
            self.assertEqual(panel.preview.pixmap().toImage(), before)
            panel.pause_preview.click()
            panel.preview_speed.setCurrentIndex(0)
            stages = set()
            for _ in range(100):
                now[0] += .1; panel.preview_timer.timeout.emit()
                stages.add(panel.preview_phase)
                if panel.preview_phase == 'complete': break
            self.assertTrue({'action', 'after', 'complete'} <= stages, stages)
        self.assertFalse(panel.preview_timer.isActive())
        panel.preview_background.setCurrentText('白底')
        white = panel.preview.pixmap().toImage().pixelColor(0, 0)
        panel.preview_background.setCurrentText('黑底')
        black = panel.preview.pixmap().toImage().pixelColor(0, 0)
        self.assertEqual(white.name(), '#ffffff'); self.assertEqual(black.name(), '#000000')
        self.assertEqual(self.pet._frame, desktop)
        panel.close(); self.assertIsNone(self.pet._preview_sequence)

    def test_paused_step_and_resize_preserve_frame_and_release_on_tab_change(self):
        panel = self.panel
        panel.preview_chain.setChecked(False)
        self.assertTrue(spin(lambda: panel.preview_action is not None))
        panel.pause_preview.click()
        before = panel.preview_action.elapsed
        panel.step_preview.click()
        self.assertAlmostEqual(panel.preview_action.elapsed - before, 1/30)
        self.assertFalse(panel.preview_timer.isActive())
        panel.preview_background.setCurrentText('棋盘底')
        image = panel.preview.pixmap().toImage()
        self.assertNotEqual(image.pixelColor(0, 0), image.pixelColor(12, 0))
        panel.resize(600, 600); APP.processEvents()
        self.assertEqual(panel.preview.pixmap().size(), panel.preview.size())
        self.assertAlmostEqual(panel.preview_action.elapsed - before, 1/30)
        panel.tabs.setCurrentIndex(1)
        self.assertFalse(panel.preview_timer.isActive())
        self.assertIsNone(self.pet._preview_sequence)
        panel.tabs.setCurrentIndex(0)
        self.assertTrue(panel.preview_timer.isActive())
        self.assertEqual(panel.pause_preview.text(), '暂停预览')


if __name__ == '__main__':
    unittest.main()
