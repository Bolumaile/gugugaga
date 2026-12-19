"""User-approved new clips through menus, asynchronous loading and real rendering."""
from pathlib import Path
import unittest
from unittest.mock import patch
import threading
import time
import numpy as np
from PySide6.QtCore import Qt, QPoint
from sequence_loading_check import APP, A, D, make_pet, close_pet, spin
from core.sequence_catalog import runtime_sequence_files
from core.rig import Rig

TRIALS = [('围巾蹭蹭脸', 'scarf_nuzzle'),
          ('认真踏小步', 'march_in_place'),
          ('追看纸飞机', 'watch_paper_plane')]


class NewActionChecks(unittest.TestCase):
    def setUp(self):
        self.pet = make_pet(); self.pet.show()
        self.addCleanup(close_pet, self.pet)

    def start(self, name):
        factory = next(factory for _, factory in A.MENU_LIVE if factory().name == name)
        started = time.monotonic()
        self.pet.do_action(factory)
        self.assertTrue(spin(lambda: getattr(self.pet.engine.action, 'name', None) == name),
                        dict(name=name,seconds=time.monotonic()-started,
                             loader=self.pet._loader.status(name),pending=repr(self.pet._pending_action),
                             quiet=self.pet._quiet,hidden=self.pet._user_hidden,
                             action=getattr(self.pet.engine.action,'name',None)))
        self.pet.engine.step(.4); self.pet._render()

    def test_context_and_tray_menu_load_full_clips_then_return_to_idle(self):
        with patch.object(D.QSystemTrayIcon, 'show'):
            tray = D.build_tray(APP, self.pet)
        self.addCleanup(tray.deleteLater)
        for menu in (self.pet.menu, tray.contextMenu()):
            submenu = next(row.menu() for row in menu.actions() if row.text() == '动作')
            rows = {row.text(): row for row in submenu.actions()}
            for label, name in TRIALS:
                with self.subTest(action=name):
                    self.assertIn(label, rows)
                    self.assertTrue(rows[label].isEnabled())
                    self.pet.state.energy = self.pet.state.mood = self.pet.state.affection = 50
                    started = time.monotonic()
                    rows[label].trigger()
                    self.assertTrue(spin(lambda: getattr(self.pet.engine.action, 'name', None) == name, seconds=8))
                    action = self.pet.engine.action
                    self.assertLess(time.monotonic()-started, 5, 'Cold playback exceeded the existing request lifetime')
                    self.assertEqual(action.count, 145)
                    self.assertAlmostEqual(action.count/action.fps, 6.016666666666667)
                    self.assertFalse(action.loop)
                    self.assertEqual((self.pet.state.mood, self.pet.state.energy, self.pet.state.affection), (51.5, 49.8, 50.3))
                    self.pet.engine.step(.4)
                    self.assertEqual(self.pet.engine.nested()['__frame']['seq'], name)
                    self.assertIsNotNone(self.pet.rig.render(self.pet.engine.nested()).getbbox())
                    self.pet.engine.step(action.duration)
                    self.assertNotIn('__frame', self.pet.engine.nested())
                    self.assertIsNone(self.pet.engine.action)
        self.assertEqual({name for name, _ in self.pet.AUTO_PLAY_SEQS}, {'wave', 'sit_down', 'stretch', 'drink_water'})

    def test_all_frames_fit_window_mask_at_180_260_and_400_pixels(self):
        root = Path(D.RIG_DIR)
        packaged = set(runtime_sequence_files(root))
        for height in (180, 260, 400):
            rig = Rig(str(root), work_h=height, lazy_seqs=True, runtime_mode=True)
            envelope = D.GugugagaSkel._load_envelope((rig.canvas_h, rig.canvas_w))
            self.assertIsNotNone(envelope)
            for _, name in TRIALS:
                with self.subTest(height=height, action=name):
                    self.assertEqual(len([p for p in packaged if p.parent.name == name]), 146)
                    frames = rig.load_seq(name)
                    self.assertEqual(len(frames), 145)
                    for index in range(145):
                        image = rig.render({'__frame': dict(seq=name, idx=index, alpha=1, only=1)})
                        alpha = np.asarray(image)[..., 3]
                        self.assertTrue((alpha>0).any())
                        self.assertFalse(((alpha>0) & ~envelope).any(), (height, name, index))

    def test_preview_is_independent_and_pins_are_released(self):
        self.start('wave')
        desktop = self.pet.engine.action
        panel = self.pet.open_controls('actions')
        for _, name in TRIALS:
            row = next(i for i in range(panel.action_list.count()) if panel.action_list.item(i).data(Qt.UserRole) == name)
            panel.action_list.setCurrentRow(row)
            self.assertTrue(spin(lambda: getattr(panel.preview_action, 'name', None) == name))
            self.assertIs(self.pet.engine.action, desktop)
            self.assertFalse(panel.auto_action.isEnabled())
        panel.close()
        self.assertIsNone(self.pet._preview_sequence)
        self.assertFalse(panel.preview_timer.isActive())
        self.assertFalse(self.pet._loader.cache.snapshot()['over_budget'])

    def test_switch_hide_sleep_and_drag_do_not_restore_old_clip(self):
        from drag_wiring_check import press, move, release
        for _, name in TRIALS:
            self.pet.rig.load_seq(name)
        self.pet.rig.load_seq('drag_held')
        for _, source in TRIALS:
            for _, target in TRIALS:
                if source == target: continue
                self.start(source)
                displayed = self.pet._frame.copy()
                factory = next(factory for _, factory in A.MENU_LIVE if factory().name == target)
                self.pet.do_action(factory); self.pet.engine.step(0); self.pet._render()
                self.assertEqual(self.pet._frame, displayed)
                self.pet.engine.step(.2); self.pet._render()
                self.assertEqual(self.pet.engine.nested()['__frame']['seq'], target)
            self.start(source); self.pet.hide(); self.pet.show(); self.pet.engine.step(.2)
            self.assertNotIn('__frame', self.pet.engine.nested())
            self.start(source); self.pet._sleep_now()
            self.assertTrue(self.pet.sleeping)
            self.assertNotEqual(getattr(self.pet.engine.action, 'name', None), source)
            self.start(source); self.assertFalse(self.pet.sleeping)
            point = self.pet.mapToGlobal(QPoint(self.pet.width()//2, self.pet.height()//2))
            press(self.pet, point.x(), point.y()); move(self.pet, point.x()+30, point.y()+15)
            self.assertTrue(self.pet.dragging)
            self.assertEqual(self.pet.engine.action.name, 'drag_held')
            release(self.pet, point.x()+30, point.y()+15)
            self.pet.engine.step(1)
            self.assertNotEqual(getattr(self.pet.engine.action, 'name', None), source)

    def test_late_cold_result_cannot_replay_after_hide(self):
        gate = threading.Event()
        started = threading.Event()
        delivered = []
        decode = self.pet._loader.decoder
        def delayed(meta, cancelled):
            if Path(meta['dir']).name == 'watch_paper_plane':
                started.set()
            gate.wait(3)
            return decode(meta, cancelled)
        self.pet._loader.decoder = delayed
        # Observe delivery after the loader's queued publication slot. Restoring
        # the pet also warms unrelated clips; those need not finish for this case.
        self.pet._loader._result.connect(lambda result: delivered.append(result[1]))
        try:
            self.pet.do_action(A.watch_paper_plane_video)
            self.assertTrue(started.wait(1))
            self.pet.hide(); self.pet.show()
        finally:
            gate.set()
        self.assertTrue(spin(lambda: 'watch_paper_plane' in delivered, seconds=8))
        self.assertIsNone(self.pet.rig.seqs['watch_paper_plane'])
        self.assertNotEqual(getattr(self.pet.engine.action, 'name', None), 'watch_paper_plane')
        self.assertIsNone(self.pet._pending_action)


if __name__ == '__main__':
    unittest.main(verbosity=2)
