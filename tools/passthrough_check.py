"""B04. Check fail-safe entry, native hotkey lifecycle and normal gesture recovery."""
from unittest.mock import patch
import unittest
from PySide6.QtCore import Qt, QEvent, QPoint
from sequence_loading_check import make_pet, close_pet, APP, D
import slingshot_check as gestures


class InputRouting(unittest.TestCase):
    def setUp(self):
        self.pet = p = make_pet()
        self.addCleanup(close_pet, p)
        p.show()
        p.timer.stop()
        self.controller = p.passthrough
        self.tray = self.enterContext(patch.object(self.controller,'tray_available',return_value=False))
        self.enterContext(patch.object(p,'_save_settings',return_value=True))
        self.start = p.mapToGlobal(QPoint(98,90))
        self.stamp = 500

    def test_refuse_without_egress_then_lose_tray(self):
        p = self.pet
        c = self.controller
        panel = p.open_controls('settings')
        panel.pass_toggle.click()
        self.assertFalse(c.active)
        self.assertIn('托盘', panel.pass_status.text())
        self.tray.return_value = True
        panel.pass_toggle.click()
        self.assertTrue(c.active)
        self.assertTrue(p.windowHandle().flags() & Qt.WindowTransparentForInput)
        self.assertTrue(p.bubble.windowFlags() & Qt.WindowTransparentForInput)
        self.assertFalse(panel.windowFlags() & Qt.WindowTransparentForInput)
        self.assertFalse(p.open_quick_notes().windowFlags() & Qt.WindowTransparentForInput)
        self.tray.return_value = False
        c.check()
        self.assertFalse(c.active)
        self.assertFalse(panel.pass_toggle.isChecked())
        self.assertFalse(p.windowHandle().flags() & Qt.WindowTransparentForInput)

    def test_conflict_hold_release_switch_cleanup(self):
        c = self.controller
        register = self.enterContext(patch.object(c,'_register',return_value=False))
        unregister = self.enterContext(patch.object(c,'_unregister'))
        self.assertFalse(c.configure('P',True))
        self.assertFalse(c.set_active(True))
        register.return_value = True
        self.assertTrue(c.configure('G',True))
        c.trigger()
        self.assertTrue(c.active)
        with patch.object(c,'_held',return_value=False):
            c.check()
        self.assertFalse(c.active)
        self.assertTrue(c.configure('P',False))
        c.trigger()
        self.assertTrue(c.active)
        c.trigger()
        self.assertFalse(c.active)
        c.trigger()
        self.assertTrue(c.configure('',False))
        self.assertFalse(c.active)
        self.assertTrue(c.configure('K',False))
        c.close()
        self.assertGreaterEqual(unregister.call_count,3)
        self.assertFalse(c.key)

    def test_tray_restores_after_sling_cancel_and_keeps_mask_and_topmost(self):
        p, c = self.pet, self.controller
        tray = D.build_tray(APP,p)
        self.addCleanup(tray.hide)
        self.tray.return_value = True
        entry = next(a for a in tray.contextMenu().actions() if '整只穿透' in a.text())
        flags = p.windowFlags()
        original = p.cfg['mask']
        send = gestures.SlingshotEvents.send
        send(self,QEvent.MouseButtonDblClick)
        send(self,QEvent.MouseMove,QPoint(80,0))
        self.assertIsNotNone(p._sling_pull)
        entry.trigger()
        self.assertFalse(p.dragging)
        self.assertIsNone(p._sling_pull)
        self.assertTrue(c.active)
        send(self,QEvent.MouseButtonPress)
        self.assertFalse(p.dragging)
        entry.trigger()
        self.assertFalse(c.active)
        self.assertEqual(p.cfg['mask'],original)
        self.assertEqual(p.windowFlags(),flags)
        send(self,QEvent.MouseButtonDblClick)
        send(self,QEvent.MouseMove,QPoint(80,0))
        send(self,QEvent.MouseButtonRelease,QPoint(80,0))
        self.assertTrue(p._drag_motion.flying)


if __name__ == '__main__':
    unittest.main(verbosity=2)
