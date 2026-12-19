"""Task/focus integration through real controls and real configuration files."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from sequence_loading_check import D, make_pet, close_pet
from core.config_store import ConfigStore, normalize_settings


class TaskFocusChecks(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)/'settings.json'
        boundary = patch.object(D, 'CONFIG_PATH', str(self.path))
        boundary.start(); self.addCleanup(boundary.stop)
        self.pet = make_pet(); self.pet.show()
        self.addCleanup(close_pet, self.pet)
        self.now = 1000.
        self.pet.focus.clock = lambda: self.now
        self.panel = self.pet.open_controls('focus')

    def test_task_focus_pause_completion_and_reload(self):
        panel = self.panel
        panel.task_input.setText('读完一章'); panel.add_task.click()
        panel.task_choice.setCurrentIndex(1)
        panel.focus_minutes.setValue(1); panel.start_focus.click()
        self.now += 20; panel.pause_focus.click()
        self.now += 100; panel.pause_focus.click()
        self.now += 40; self.pet.focus_timer.timeout.emit()
        self.pet.focus_timer.timeout.emit()
        loaded = ConfigStore(self.path, D.DEFAULT_CONFIG).load()['tasks']
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]['title'], '读完一章')
        self.assertAlmostEqual(loaded[0]['seconds'], 60)
        self.assertFalse(loaded[0]['done'], 'Timer completion must not silently finish a task')
        panel.task_list.setCurrentRow(0); panel.toggle_task.click()
        self.assertTrue(ConfigStore(self.path, D.DEFAULT_CONFIG).load()['tasks'][0]['done'])
        panel.toggle_task.click()
        self.assertFalse(ConfigStore(self.path, D.DEFAULT_CONFIG).load()['tasks'][0]['done'])

    def test_cancel_close_and_break_credit_only_actual_focus(self):
        panel = self.panel
        panel.task_input.setText('写草稿'); panel.add_task.click()
        panel.task_choice.setCurrentIndex(1); panel.start_focus.click()
        panel.task_list.setCurrentRow(0)
        self.assertFalse(panel.delete_task.isEnabled())
        self.now += 12; panel.cancel_focus.click(); panel.cancel_focus.click()
        self.assertEqual(D.load_config()['tasks'][0]['seconds'], 12)
        panel.start_focus.click(); self.now += 8
        self.pet.close()
        self.assertEqual(D.load_config()['tasks'][0]['seconds'], 20)

    def test_invalid_records_are_bounded_and_save_failure_can_be_retried(self):
        raw = [None, dict(id='../bad', title='bad'), dict(id='ok', title=' x ', seconds=float('nan')),
               dict(id='ok', title='duplicate'), dict(id='bool', title='B', seconds=True, done='yes')]
        normalized = normalize_settings(dict(tasks=raw), D.DEFAULT_CONFIG)['tasks']
        self.assertEqual([t['id'] for t in normalized], ['ok', 'bool'])
        self.assertEqual(normalized[0]['title'], 'x')
        self.assertEqual(normalized[0]['seconds'], 0)
        self.assertFalse(normalized[1]['done'])
        self.panel.add_task.click()
        self.assertTrue(self.panel.task_error.text())
        self.assertEqual(self.pet.cfg['tasks'], [])
        self.panel.task_input.setText('暂时不能保存')
        with patch.object(D, 'save_config', return_value=False):
            self.panel.add_task.click()
        self.assertIn('未保存', self.panel.save_status.text())
        self.assertEqual(len(self.pet.cfg['tasks']), 1)
        self.panel.task_input.setText('再次保存'); self.panel.add_task.click()
        self.assertEqual(len(D.load_config()['tasks']), 2)
        self.panel.task_list.setCurrentRow(0); self.panel.delete_task.click()
        self.assertEqual(len(D.load_config()['tasks']), 1)

    def test_unbound_focus_and_break_do_not_credit_tasks(self):
        self.pet.add_local_task('仅观察')
        self.pet.start_focus_session('focus')
        self.now += 2000; self.pet.focus_timer.timeout.emit()
        self.panel.start_break.click()
        self.now += 2000; self.pet.focus_timer.timeout.emit()
        self.assertEqual(D.load_config()['tasks'][0]['seconds'], 0)


if __name__ == '__main__':
    unittest.main()
