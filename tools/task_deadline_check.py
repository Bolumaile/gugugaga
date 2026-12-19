"""Exercise the real task editor, scheduler and disk-backed deduplication."""
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtCore import QDateTime
from sequence_loading_check import D, make_pet, close_pet
from core.tasks import normalize_tasks


class Deadlines(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(D, 'CONFIG_PATH', str(folder/'cfg.json')))
        self.fullscreen = self.enterContext(patch.object(D,'is_fullscreen_video',return_value=False))
        self.pet = p = make_pet()
        self.addCleanup(close_pet, p)
        p.show()
        p.timer.stop()
        p.cfg.update(tasks=[], context_companion=False, bubble=True)
        self.now = datetime(2026,12,13,23,47)
        p.schedule.local_now = lambda: self.now
        self.say = self.enterContext(patch.object(p,'say'))

    def test_preupgrade_fields_sorting_and_repair(self):
        tasks = normalize_tasks([
            dict(id='done',title='已做',done=True,seconds=8),
            dict(id='legacy',title='旧任务',seconds=60),
            dict(id='later',title='晚',due_at='2026-12-15T00:01'),
            dict(id='soon',title='早',due_at='2026-12-14T00:01',revision=9,reminder_stage='early'),
            dict(id='bad',title='坏字段',due_at='bad',revision=True)])
        self.assertEqual([t['id'] for t in tasks], ['soon','later','legacy','bad','done'])
        self.assertEqual((tasks[0]['revision'],tasks[0]['reminder_stage']),(9,'early'))
        self.assertEqual(tasks[2]['seconds'],60)
        self.assertIsNone(tasks[3].get('due_at'))
        self.assertEqual(tasks,normalize_tasks(tasks))

    def test_editor_close_midnight_restart_rollback_and_snooze(self):
        p = self.pet
        panel = p.open_controls('focus')
        panel.task_input.setText('寄封信')
        panel.new_deadline.setChecked(True)
        panel.new_due.setDateTime(QDateTime(2026,12,14,0,0,0))
        panel.add_task.click()
        panel.close()
        p._deadline_tick()
        self.say.assert_not_called()
        self.now += timedelta(minutes=3)
        p.context_timer.timeout.emit()
        self.say.assert_called_once()
        self.assertIn('寄封信', self.say.call_args.args[0])
        for jump in (-20,20,0,0):
            self.now += timedelta(minutes=jump)
            p.cfg = D.load_config()
            p._deadline_tick()
        self.assertEqual(self.say.call_count,1)
        self.now += timedelta(minutes=10)
        p._deadline_tick()
        self.assertEqual(self.say.call_count,2)
        panel = p.open_controls('focus')
        panel.task_list.setCurrentRow(0)
        panel.defer_task.click()
        p.cfg = D.load_config()
        self.now += timedelta(minutes=9)
        p._deadline_tick()
        self.assertEqual(self.say.call_count,2)
        self.now += timedelta(minutes=1)
        p._deadline_tick()
        p._deadline_tick()
        self.assertEqual(self.say.call_count,3)
        self.assertFalse(p.cfg['tasks'][0]['done'])
        panel.clear_due.click()
        self.assertIsNone(D.load_config()['tasks'][0].get('due_at'))

    def test_suppression_merge_and_failed_save_retry(self):
        p = self.pet
        for title in ('一','二'):
            p.add_local_task(title, self.now)
        for attr in ('sleeping','_user_hidden','_quiet'):
            setattr(p,attr,True)
            p._deadline_tick()
            setattr(p,attr,False)
        self.fullscreen.return_value = True
        p._deadline_tick()
        self.fullscreen.return_value = False
        p.focus.start('focus',40)
        p._deadline_tick()
        p.focus.cancel()
        with patch.object(p,'_save_settings',return_value=False):
            p._deadline_tick()
        self.say.assert_not_called()
        p._deadline_tick()
        self.assertIn('2',self.say.call_args.args[0])
        p.cfg = D.load_config()
        p._deadline_tick()
        self.say.assert_called_once()

    def test_edit_cancel_complete_and_active_task_protection(self):
        p = self.pet
        p.add_local_task('先做',self.now)
        key = p.cfg['tasks'][0]['id']
        rev = p.cfg['tasks'][0]['revision']
        p.edit_deadline(key,'change',self.now+timedelta(hours=1))
        self.assertGreater(p.cfg['tasks'][0]['revision'],rev)
        p._deadline_tick()
        p.edit_deadline(key,'off')
        self.now += timedelta(hours=1)
        p._deadline_tick()
        p.edit_deadline(key,'change', self.now+timedelta(minutes=2))
        p.start_focus_session('focus',key)
        p.change_local_task(key,delete=True)
        p.change_local_task(key)
        self.assertFalse(p.cfg['tasks'][0]['done'])
        p.cancel_focus_session()
        p.change_local_task(key)
        p._deadline_tick()
        p.change_local_task(key,delete=True)
        p._deadline_tick()
        self.say.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
