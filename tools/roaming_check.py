"""B01. Drive real playback, handoff, drag cancellation and persisted anchors."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtCore import QPoint, QEvent
from sequence_loading_check import D, A, make_pet, close_pet
import slingshot_check as events


class HostRoaming(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(D, 'CONFIG_PATH', str(temp/'settings.json')))
        self.enterContext(patch.object(D, 'is_fullscreen_video', return_value=False))
        self.pet = p = make_pet()
        self.addCleanup(close_pet, p)
        p.show()
        p.timer.stop()
        p.context_timer.stop()
        p.cfg.update(auto_play=True, continuous_play=True, sleep_after=0)
        p.rig.load_seq('walk_left')
        p.CONTINUOUS_PLAY_SEQS = (('walk_left', A.walk_left_video),)
        p.move(390, 150)
        self.home = p.pos()
        self.assertTrue(p._persist_position())
        self.anchor = dict(p.cfg['placement'])
        self.now = 1200.
        p.context.clock = lambda: self.now
        self.pointer = self.enterContext(patch.object(D.QCursor, 'pos',return_value=QPoint(-600,-200)))
        self.stamp = 1000

    def start(self, mode='free'):
        p = self.pet
        p.apply_preferences({'roaming_mode': mode})
        p.engine.stop_action()
        p._maybe_idle_play(.016)
        self.assertEqual(p.engine.action.name,'walk_left')
        self.frame(0)

    def frame(self, index):
        p = self.pet
        p.engine.action.elapsed = index / p.engine.action.fps
        p._roam_tick()

    def test_only_stepping_frames_move_and_reopening_restores_anchor(self):
        p = self.pet
        self.assertEqual(p.cfg['roaming_mode'], 'stay')
        self.start('stay')
        self.frame(18)
        self.assertEqual(p.pos(), self.home)
        self.start()
        self.frame(5)
        self.assertEqual(p.pos(), self.home)
        self.frame(16)
        self.assertLess(p.x(), self.home.x())
        self.frame(26)
        end = p.pos()
        self.frame(29)
        self.assertEqual(p.pos(), end)
        p._position_save_timer.timeout.emit()
        p._persist_position()
        self.assertEqual(D.load_config()['placement'], self.anchor)
        self.assertEqual(D.load_config()['roaming_mode'], 'free')
        p._place_initial()
        self.assertEqual(p.pos(), self.home)

    def test_near_cursor_stops_and_does_not_resume_old_path(self):
        p = self.pet
        self.start()
        self.frame(13)
        mid = p.pos()
        self.assertNotEqual(mid, self.home)
        self.pointer.return_value = p.geometry().center()
        self.frame(18)
        self.pointer.return_value = QPoint(-600,-200)
        self.frame(25)
        self.assertEqual(p.pos(), mid)
        p.return_to_placement()
        self.assertEqual(p.pos(), self.home)

    def test_real_grab_takes_over_and_new_anchor_gets_ten_minutes(self):
        p = self.pet
        self.start('explore')
        self.frame(15)
        self.start_point = p.mapToGlobal(QPoint(120,100))
        for kind, delta in ((QEvent.MouseButtonPress,QPoint()), (QEvent.MouseMove,QPoint(40,36)),
                            (QEvent.MouseButtonRelease,QPoint(40,36))):
            # Reuse the timestamped gesture dispatcher with its own start field.
            from types import SimpleNamespace
            sender = SimpleNamespace(pet=p, start=self.start_point, stamp=self.stamp)
            events.SlingshotEvents.send(sender,kind,delta,500)
            self.stamp = sender.stamp
        for _ in range(80):
            p._advance_drag_motion(.02)
        p._persist_position()
        self.assertNotEqual(self.anchor, p.cfg['placement'])
        before = p.pos()
        self.now += 599
        self.start()
        self.frame(18)
        self.assertEqual(p.pos(),before)
        self.now += 2
        self.start()
        self.frame(18)
        self.assertLess(p.x(), before.x())
        p.return_to_placement()
        self.assertEqual(p.pos(),before)

    def test_guards_and_manual_playback_cannot_move_window(self):
        p = self.pet
        for key in ('_quiet','_user_hidden','sleeping','dragging','_editing_note'):
            with self.subTest(key=key):
                self.start()
                setattr(p,key,True)
                self.frame(18)
                setattr(p,key,False)
                self.frame(22)
                self.assertEqual(p.pos(),self.home)
        self.start()
        p.start_focus_session('focus')
        self.frame(20)
        self.assertEqual(p.pos(),self.home)
        p.focus.cancel()
        p.do_action(A.walk_left_video)
        self.frame(18)
        self.assertEqual(p.pos(),self.home)


if __name__ == '__main__':
    unittest.main(verbosity=2)
