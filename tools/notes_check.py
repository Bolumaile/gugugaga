"""B03 real widgets, independent data files, draft retries and screen edges."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtCore import QRect, Qt, QEvent
from sequence_loading_check import APP, D, make_pet, close_pet


class NotesTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(D,'CONFIG_PATH',str(self.folder/'cfg.json')))
        self.pet = p = make_pet()
        self.addCleanup(close_pet,p)
        p.show()
        p.timer.stop()
        p.cfg.update(tasks=[])
        p.add_local_task('旅行清单')
        self.task = p.cfg['tasks'][0]['id']

    def test_task_links_search_archive_and_jump(self):
        p = self.pet
        first = p.notes.put('带上小水壶',task=self.task)
        second = p.notes.put('记得带伞',task=self.task)
        c = p.open_controls('focus')
        c.task_list.setCurrentRow(0)
        c.task_notes.click()
        page = c.notes
        self.assertEqual(page.list.count(),2)
        page.search.setText('水壶')
        self.assertEqual(page.list.count(),1)
        page.list.setCurrentRow(0)
        page.pin.click()
        self.assertTrue(p.notes.rows[first]['pinned'])
        page.jump.click()
        self.assertEqual(c.task_list.currentItem().data(Qt.UserRole), self.task)
        self.assertIs(c.tabs.currentWidget(),c.pages['focus'])
        p.change_local_task(self.task,delete=True)
        for key in (first,second):
            self.assertIsNone(p.notes.rows[key]['task'])
        self.assertEqual(len(p.notes.rows),2)
        page.open_note(first)
        page.archive.click()
        self.assertTrue(p.notes.rows[first]['archived'])
        page.open_note(first)
        page.delete.click()
        self.assertNotIn(first,p.notes.rows)
        self.assertEqual(p.notes.rows[second]['body'],'记得带伞')

    def test_menu_tray_share_panel_draft_and_follow_screen(self):
        p = self.pet
        tray = D.build_tray(APP,p)
        self.addCleanup(tray.hide)
        p._screen_at = lambda: QRect(-1280,-180,1280,850)
        for x, menu in [(-1275,p.menu),(-260,tray.contextMenu())]:
            p.move(x,320)
            next(row for row in menu.actions() if row.text()=='随身便签').trigger()
            quick = p.quick_notes
            self.assertTrue(p._screen_at().contains(quick.geometry()))
            self.assertTrue(quick.x() > p.x() if x < -900 else quick.x() < p.x())
        quick.input.setText('中文输入，日程不外发')
        quick.save.click()
        self.assertEqual(quick.input.text(),'')
        c = p.open_controls('notes')
        self.assertEqual(c.notes.list.count(),1)
        c.notes.list.setCurrentRow(0)
        c.notes.body.setPlainText('编辑后自动保存')
        c.notes.timer.timeout.emit()
        self.assertIn('编辑后自动保存',quick.recent.item(0).text())
        c.notes.body.setPlainText('关闭之前的文字')
        c.close()
        from core.notes import NoteStore
        loaded = NoteStore(self.folder)
        self.assertEqual(next(iter(loaded.rows.values()))['body'],'关闭之前的文字')
        self.assertNotIn('关闭之前', (self.folder/'cfg.json').read_text(encoding='utf-8'))

    def test_disk_failure_and_backup_recovery(self):
        from core.notes import NoteStore
        p = self.pet
        page = p.open_controls('notes').notes
        page.body.setPlainText('原稿')
        self.assertTrue(page.flush())
        key = page.current
        page.body.setPlainText('修改稿')
        with patch('core.local_store.atomic_write',side_effect=OSError('test')):
            self.assertFalse(page.flush())
        self.assertEqual(page.body.toPlainText(),'修改稿')
        self.assertIn('重试',page.status.text())
        self.assertEqual(NoteStore(self.folder).rows[key]['body'],'原稿')
        page.retry.click()
        self.assertEqual(NoteStore(self.folder).rows[key]['body'],'修改稿')
        p.notes.path.write_text('{',encoding='utf-8')
        self.assertIn(NoteStore(self.folder).rows[key]['body'],('修改稿','原稿'))

    def test_restart_repairs_orphan_links_and_preserves_other_files(self):
        from core.notes import NoteStore
        key = self.pet.notes.put('不删除',task=self.task)
        before = (self.folder/'cfg.json').read_bytes()
        notes = NoteStore(self.folder)
        notes.unlink_missing([])
        self.assertIsNone(NoteStore(self.folder).rows[key]['task'])
        self.assertEqual((self.folder/'cfg.json').read_bytes(),before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
