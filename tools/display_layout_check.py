"""Qt signal and logical-layout regression checks; hardware tests are separate."""
from pathlib import Path
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sequence_loading_check import APP, make_pet, close_pet, spin, D
from core.display_watch import DisplayWatch
from PySide6.QtCore import QObject, QPoint, QRect


class DisplayChecks(unittest.TestCase):
    def test_native_topmost_repair_never_moves_resizes_or_activates(self):
        from core import watcher
        from unittest.mock import Mock
        native=Mock();native.GetWindowLongPtrW.return_value=0
        with patch.object(watcher,'_user32',native):
            self.assertTrue(watcher.ensure_topmost(123))
            native.SetWindowPos.assert_called_once_with(123,-1,0,0,0,0,0x213)
            native.SetWindowPos.reset_mock();native.GetWindowLongPtrW.return_value=8
            self.assertTrue(watcher.ensure_topmost(123))
            native.SetWindowPos.assert_not_called()

    def test_topmost_repair_respects_visibility_preference_and_fullscreen(self):
        pet=self.pet();pet.show()
        with patch.object(D.QGuiApplication,'platformName',return_value='windows'), patch.object(D,'ensure_topmost') as repair:
            pet._maintain_topmost();repair.assert_called_once()
            repair.reset_mock()
            pet.cfg['always_on_top']=False;pet._maintain_topmost()
            pet.cfg['always_on_top']=True;pet._quiet=True;pet._maintain_topmost()
            pet._quiet=False;pet.hide();pet._maintain_topmost()
            repair.assert_not_called()

    def test_drag_release_keeps_chosen_position_in_lower_screen_and_negative_screen(self):
        from drag_wiring_check import press, move, release
        for area in (QRect(0,0,1920,1040), QRect(-1920,-200,1920,1040)):
            pet=self.pet();pet.show()
            with patch.object(pet,'_screen_at',return_value=area):
                pet.move(area.left()+300,area.top()+100)
                start=pet.mapToGlobal(QPoint(100,100))
                with patch.object(D.time,'monotonic',return_value=10.):
                    press(pet,start.x(),start.y())
                with patch.object(D.time,'monotonic',return_value=10.1):
                    move(pet,start.x()+80,start.y()+450)
                # Spring follow now advances on frames, not inside mouseMove.
                # Let a deliberate gentle placement catch up, then pause before
                # release. Keep the same exact-position assertion on both screens.
                for _ in range(60):
                    pet._advance_drag_motion(1/60)
                chosen=pet.pos()
                self.assertEqual(chosen,QPoint(area.left()+380,area.top()+550))
                with patch.object(D.time,'monotonic',return_value=11.1):
                    release(pet,start.x()+80,start.y()+450)
                self.assertEqual(pet.pos(),chosen,'Release must not snap to a horizontal line')

    def test_empty_capture_cannot_count_as_visual_evidence(self):
        from PIL import Image
        from core.native_capture import content_fraction
        self.assertEqual(content_fraction(Image.new('RGB',(248,248),'black')),0)
        image=Image.new('RGB',(248,248),'black')
        image.paste('white',(60,40,180,220))
        self.assertGreater(content_fraction(image),.03)

    def test_notification_burst_debounces_to_one_recovery_and_close_disconnects(self):
        owner=QObject();calls=[];watch=DisplayWatch(owner,lambda:calls.append(1))
        self.addCleanup(watch.close)
        for _ in range(20):watch.schedule()
        self.assertTrue(spin(lambda:len(calls)==1))
        self.assertEqual(len(calls),1)
        watch.schedule();watch.close()
        spin(lambda:False,seconds=.2)
        self.assertEqual(len(calls),1)

    def test_actual_qwindow_screen_signal_is_connected(self):
        pet=make_pet();self.addCleanup(close_pet,pet);pet.show()
        watch=pet._display_watch
        self.assertIs(watch.window,pet.windowHandle())
        watch.window.screenChanged.emit(APP.primaryScreen())
        self.assertTrue(watch.timer.isActive())

    def pet(self):
        pet=make_pet();self.addCleanup(close_pet,pet)
        return pet

    def test_removed_negative_origin_screen_recovers_into_primary(self):
        pet=self.pet();pet._last_screen_layout=({'main':(0,0,1920,1040),'left':(-1920,-200,1920,1040)},'main')
        pet.move(-1800,300)
        with patch.object(pet,'_screen_layout',return_value=({'main':(0,0,1920,1040)},'main')),patch.object(pet,'_save_settings',return_value=True):
            pet._recover_display_layout()
        self.assertGreaterEqual(pet.x(),0);self.assertGreaterEqual(pet.y(),0)
        self.assertLessEqual(pet.x()+pet.width(),1920)
        self.assertLessEqual(pet.y()+pet.height(),1040)

    def test_taskbar_geometry_preserves_grounding_and_size_preference(self):
        pet=self.pet();pet._last_screen_layout=({'main':(0,0,1920,1040)},'main')
        pet.move(600,1040-pet.height()-8)
        pet.cfg['height']=900
        with patch.object(pet,'_screen_layout',return_value=({'main':(0,0,800,600)},'main')),patch.object(pet,'_save_settings',return_value=True):
            pet._recover_display_layout()
        self.assertEqual(pet.cfg['height'],900)
        self.assertLess(pet.height_px,900)
        self.assertEqual(pet.y()+pet.height(),592)
        self.assertLessEqual(pet.width(),784)

    def test_recovery_waits_until_drag_finishes(self):
        pet=self.pet();pet.dragging=True;position=pet.pos()
        with patch.object(pet,'_display_watch') as watch:
            pet._recover_display_layout();watch.schedule.assert_called_once()
        self.assertEqual(pet.pos(),position)

    def test_enlarging_at_screen_corners_keeps_entire_pet_visible(self):
        for origin in ((0,0),(-900,-200)):
            area=QRect(*origin,800,800)
            screen=SimpleNamespace(availableGeometry=lambda:area)
            for right,bottom in ((False,False),(True,False),(False,True),(True,True)):
                with self.subTest(origin=origin,right=right,bottom=bottom):
                    pet=make_pet()
                    try:
                        pet.move(area.right()+1-pet.width() if right else area.left(),
                                 area.bottom()+1-pet.height() if bottom else area.top())
                        with patch.object(D.QGuiApplication,'screenAt',return_value=screen):
                            pet._set_render_height(400)
                        self.assertEqual(pet.height_px,400)
                        self.assertTrue(area.contains(pet.geometry()),
                                        (area.getRect(),pet.geometry().getRect()))
                    finally:
                        close_pet(pet)

    def test_frame_mask_and_click_units_remain_logical_after_geometry_recovery(self):
        pet=self.pet();pet._render();pet._apply_mask(force=True)
        self.assertEqual(pet._frame.devicePixelRatio(),1)
        self.assertEqual(pet._frame.width(),pet.width())
        self.assertEqual(pet._frame.height(),pet.height())
        self.assertEqual(pet._mask_bool.shape,(pet.height(),pet.width()))
        self.assertIsNone(pet._part_at(QPoint(0,0)))
        with patch.object(pet,'_save_settings',return_value=True):
            pet._recover_display_layout()
        self.assertEqual(pet._mask_bool.shape,(pet.height(),pet.width()))


if __name__=='__main__':
    unittest.main(verbosity=2)
