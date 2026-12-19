"""Visibility lifecycle through real Qt events, fake elapsed time and real loaders."""
from pathlib import Path
import sys
import time
import threading
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sequence_loading_check import APP, make_pet, close_pet, spin
import gugugaga_skel as D
from core import actions_skel as A
from PySide6.QtGui import QAction


class VisibilityChecks(unittest.TestCase):
    def setUp(self):
        self.pet=make_pet();self.pet.show();APP.processEvents()
        self.addCleanup(close_pet,self.pet)

    def test_ten_hidden_minutes_advance_once_without_render_or_cursor_work(self):
        pet=self.pet;start=time.time();pet.last_tick=start
        energy=pet.state.energy
        with patch.object(D.time,'time',return_value=start),patch.object(pet.state,'save'):
            pet.hide()
        with patch.object(D.time,'time',return_value=start+600),patch.object(pet,'_render') as render,patch.object(pet.engine.idle,'set_gaze') as gaze,patch.object(pet.state,'save'):
            pet._maintain_hidden_state();pet._tick();pet._poll_cursor()
            render.assert_not_called();gaze.assert_not_called()
            self.assertAlmostEqual(pet.state.energy,energy-10)
            pet.show()
            self.assertAlmostEqual(pet.state.energy,energy-10)
            self.assertEqual(pet.last_tick,start+600)

    def test_twenty_hide_show_cycles_preserve_timer_intervals(self):
        pet=self.pet;pet.timer.start(16);pet.gaze_timer.start(33)
        for _ in range(20):
            pet.hide()
            self.assertFalse(pet.timer.isActive());self.assertFalse(pet.gaze_timer.isActive())
            self.assertTrue(pet._hidden_timer.isActive())
            pet.show()
            self.assertTrue(pet.timer.isActive());self.assertTrue(pet.gaze_timer.isActive())
            self.assertEqual(pet.timer.interval(),16);self.assertEqual(pet.gaze_timer.interval(),33)
            self.assertFalse(pet._hidden_timer.isActive())

    def test_pending_action_and_typing_are_discarded_on_restore(self):
        pet=self.pet;pet.rig.load_seq('typing_still');pet.play(A.typing_loop(),force=True)
        pet._pending_action=dict(action=A.wave_video(),generation=pet._loader.generation,expires=time.monotonic()+5,force=True)
        pet.last_keypress=time.time();pet.typing_until=time.time()+10
        pet.hide();pet.show()
        self.assertIsNone(pet._pending_action);self.assertIsNone(pet.engine.action)
        self.assertEqual(pet.last_keypress,0);self.assertEqual(pet.typing_until,0)

    def test_hidden_greeting_and_sleep_callbacks_cannot_start_actions(self):
        pet=self.pet;pet.hide();pet._greeted=False
        pet.sleeping=True;generation=pet._sleep_gen
        with patch.object(pet,'play') as play,patch.object(pet.engine,'set_hold') as hold:
            pet._greet_once();pet._sleep_stage(0,generation)
            play.assert_not_called();hold.assert_not_called()

    def test_fullscreen_defers_startup_greeting_and_only_greets_once_after_exit(self):
        pet=self.pet
        pet.rig.load_seq('wave')
        pet._greeted=False
        pet.engine.reset()
        before=pet.state.affection
        clock=pet.last_tick
        callbacks=[]
        # OS foreground detection and deferred timers are the external boundaries.
        with patch.object(D.time,'time',return_value=clock), \
             patch.object(D,'is_fullscreen_video',return_value=True), \
             patch.object(D.QTimer,'singleShot',side_effect=lambda ms,cb:callbacks.append(cb)):
            pet._quiet_check_left=0
            pet._tick()
            pet._greet_once()
        self.assertIsNone(pet.engine.action)
        self.assertFalse(pet._greeted)
        self.assertEqual(pet.state.affection,before)
        self.assertEqual(len(callbacks),1)
        with patch.object(D.time,'time',return_value=clock), \
             patch.object(D,'is_fullscreen_video',return_value=False):
            pet._quiet_check_left=0
            pet._tick()
        callbacks[0]()
        self.assertEqual(pet.engine.action.name,'wave')
        first=pet.engine.action
        callbacks[0]()
        self.assertIs(pet.engine.action,first)
        self.assertAlmostEqual(pet.state.affection,before+1.2,places=2)

    def test_top_flag_change_preserves_action_and_hidden_state(self):
        pet=self.pet;action=A.blink_double();pet.play(action,force=True)
        act=QAction();act.setCheckable(True);act.setChecked(False)
        with patch.object(pet,'_save_settings',return_value=True):
            pet._toggle('always_on_top',act)
            self.assertIs(pet.engine.action,action);self.assertFalse(pet._user_hidden)
            pet.hide();pet._toggle('always_on_top',act)
            self.assertTrue(pet._user_hidden);self.assertFalse(pet.isVisible())

    def test_peekaboo_returns_but_user_hide_invalidates_delayed_show(self):
        pet=self.pet;callbacks=[]
        with patch.object(D.QTimer,'singleShot',side_effect=lambda ms,cb:callbacks.append((ms,cb))):
            pet._peekaboo()
        hide=next(cb for ms,cb in callbacks if ms==700)
        show=next(cb for ms,cb in callbacks if ms==2000)
        hide();self.assertFalse(pet.isVisible());self.assertFalse(pet._user_hidden)
        show();self.assertTrue(pet.isVisible())
        callbacks.clear()
        with patch.object(D.QTimer,'singleShot',side_effect=lambda ms,cb:callbacks.append((ms,cb))):
            pet._peekaboo()
        hide=next(cb for ms,cb in callbacks if ms==700);show=next(cb for ms,cb in callbacks if ms==2000)
        hide();pet.hide();show()
        self.assertTrue(pet._user_hidden);self.assertFalse(pet.isVisible())

    def test_forced_sleep_is_kept_and_natural_sleep_wakes_from_input(self):
        pet=self.pet;pet.rig.load_seq('doze_loop')
        pet._fall_asleep(forced=True);pet.hide()
        with patch.object(pet,'_pc_idle',return_value=0):
            pet.show()
        self.assertTrue(pet.sleeping);self.assertEqual(pet.engine.action.name,'doze_loop')
        pet._sleep_forced=False;pet._wake_sec=150;pet.hide()
        with patch.object(pet,'_pc_idle',return_value=0):
            pet.show()
        self.assertFalse(pet.sleeping);self.assertIsNone(pet.engine.hold)

    def test_hidden_close_stops_maintenance_timer(self):
        pet=self.pet;pet.hide();pet.close()
        self.assertFalse(pet._hidden_timer.isActive())

    def test_loading_result_from_before_hiding_is_not_published(self):
        pet=self.pet;gate=threading.Event();started=threading.Event()
        from PIL import Image
        def decode(meta,cancel):
            started.set();gate.wait(3)
            return [Image.new('RGBA',meta['store'])]
        pet._loader.decoder=decode
        self.addCleanup(gate.set)
        pet.play(A.wave_video(),force=True);self.assertTrue(started.wait(1))
        pet.hide();gate.set()
        self.assertTrue(spin(lambda:pet._loader.idle))
        self.assertIsNone(pet.rig.seqs['wave']);self.assertIsNone(pet._pending_action)

    def test_requested_menu_action_restores_visibility(self):
        pet=self.pet;pet.hide();pet.do_action(A.blink_double)
        self.assertTrue(pet.isVisible());self.assertFalse(pet._user_hidden)
        self.assertEqual(pet.engine.action.name,A.blink_double().name)

    def test_application_window_close_uses_the_normal_quit_path(self):
        pet=self.pet;pet._close_quits=True
        with patch.object(pet,'_quit') as quit:
            pet.close()
            quit.assert_called_once()


if __name__=='__main__':
    unittest.main(verbosity=2)
