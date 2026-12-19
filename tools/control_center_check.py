"""Preferences and user-visible control-center behavior."""
import json
from pathlib import Path
import tempfile
import time
import threading
import unittest
from unittest.mock import patch

from sequence_loading_check import A, D, APP, make_pet, close_pet, spin
from core.config_store import ConfigStore, normalize_settings


class PreferenceChecks(unittest.TestCase):
    def test_preferences_roundtrip_and_bad_values_are_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'settings.json'
            store = ConfigStore(path, D.DEFAULT_CONFIG)
            cfg = dict(D.DEFAULT_CONFIG, favorite_actions=['stretch', 'drink_water'],
                       disabled_auto_actions=['wave'], focus_minutes=40, break_minutes=10)
            self.assertTrue(store.save(cfg))
            read = store.load()
            for key in ('favorite_actions', 'disabled_auto_actions', 'focus_minutes', 'break_minutes'):
                self.assertEqual(read[key], cfg[key])
            bad = normalize_settings(dict(favorite_actions=['wave', 1, 'wave', '../bad'],
                                          disabled_auto_actions='wave', focus_minutes=-10,
                                          break_minutes=float('nan')), D.DEFAULT_CONFIG)
            self.assertEqual(bad['favorite_actions'], ['wave'])
            self.assertEqual(bad['disabled_auto_actions'], [])
            self.assertEqual(bad['focus_minutes'], 25)
            self.assertEqual(bad['break_minutes'], 5)


class PanelChecks(unittest.TestCase):
    def test_both_action_menus_include_every_action_once_and_preserve_callbacks(self):
        with patch.object(D.QSystemTrayIcon, 'show'):
            tray = D.build_tray(APP, self.pet)
        self.addCleanup(tray.deleteLater)
        expected = list(A.MENU_LIVE)
        episodes = [('偷吃被发现','story_snack'),('钓到了什么','story_fishing'),
                    ('看书','story_reading'),('玩游戏','story_gaming'),('画画','story_drawing'),
                    ('听音乐','story_music'),('专注学习','story_study'),('铺好被子','story_sleep')]
        for menu in (self.pet.menu, tray.contextMenu()):
            top = [row.text() for row in menu.actions()]
            self.assertEqual(top.count('动作'), 1)
            self.assertNotIn('实验动作（未验收）', top)
            actions = next(row.menu() for row in menu.actions() if row.text() == '动作')
            self.assertEqual([row.text() for row in actions.actions()],
                             [label for label, _ in expected+episodes])
            with patch.object(self.pet, 'do_action') as play:
                for row, (label, factory) in zip(actions.actions(), expected):
                    self.assertNotIn('试看', label)
                    row.trigger()
                    play.assert_called_with(factory)
                for row,(label,name) in zip(actions.actions()[len(expected):],episodes):
                    self.assertEqual(row.text(),label)
                    row.trigger()
                    self.assertEqual(play.call_args.args[0]().name,name)
                self.assertEqual(play.call_count, len(expected)+len(episodes))

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.config_path = Path(self.directory.name)/'settings.json'
        self.path_patch = patch.object(D, 'CONFIG_PATH', str(self.config_path))
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)
        self.pet = make_pet()
        self.pet.show()
        self.addCleanup(close_pet, self.pet)

    def test_single_panel_favorites_auto_filter_and_settings_roundtrip(self):
        from PySide6.QtCore import Qt
        panel = self.pet.open_controls('actions')
        self.assertIs(self.pet.open_controls('settings'), panel)
        self.pet.open_controls('actions')
        row = next(i for i in range(panel.action_list.count())
                   if panel.action_list.item(i).data(Qt.UserRole) == 'drink_water')
        panel.action_list.setCurrentRow(row)
        panel.favorite.setChecked(True)
        panel.auto_action.setChecked(False)
        panel.only_favorites.setChecked(True)
        self.assertEqual(panel.action_list.count(), 1)
        panel.tabs.setCurrentIndex(1)
        panel.settings['bubble'].setChecked(False)
        panel.gap.setValue(40)
        self.assertFalse(self.pet.cfg['bubble'])
        self.assertFalse(self.pet.act_bubble.isChecked())
        loaded = D.load_config()
        self.assertEqual(loaded['favorite_actions'], ['drink_water'])
        self.assertEqual(loaded['disabled_auto_actions'], ['drink_water'])
        self.assertEqual(loaded['auto_play_after'], 40)
        panel.close()
        self.assertFalse(panel.preview_timer.isActive())
        self.assertIs(self.pet.open_controls('settings'), panel)

    def test_preview_is_independent_and_desktop_play_uses_existing_action_entry(self):
        from PySide6.QtCore import Qt
        self.pet.rig.load_seq('wave')
        self.pet.do_action(A.wave_video)
        current = self.pet.engine.action
        panel = self.pet.open_controls('actions')
        row = next(i for i in range(panel.action_list.count())
                   if panel.action_list.item(i).data(Qt.UserRole) == 'stretch')
        panel.action_list.setCurrentRow(row)
        self.assertTrue(spin(lambda: panel.preview_action is not None
                             and panel.preview_action.name == 'stretch'))
        self.assertIs(self.pet.engine.action, current)
        self.assertTrue(panel.action_list.currentItem().icon().availableSizes())
        self.assertTrue(all(size.width() <= 42 and size.height() <= 42
                            for size in panel.action_list.currentItem().icon().availableSizes()),
                        'List thumbnails retained full-resolution animation images')
        panel.play_desktop.click()
        self.assertEqual(self.pet.engine.action.name, 'stretch')
        panel.close()
        self.assertIsNone(self.pet._preview_sequence)

    def test_save_failure_is_visible_and_menu_changes_refresh_panel(self):
        panel = self.pet.open_controls('settings')
        panel.settings['bubble'].setChecked(True)
        with patch.object(D, 'save_config', return_value=False):
            panel.settings['bubble'].setChecked(False)
        self.assertIn('未保存', panel.save_status.text())
        self.pet.act_bubble.setChecked(True)
        self.pet._toggle('bubble', self.pet.act_bubble)
        panel.refresh()
        self.assertTrue(panel.settings['bubble'].isChecked())

    def test_focus_controls_quiet_manual_play_and_deferred_single_reminder(self):
        self.pet.cfg.update(auto_play=True, idle_talk=True, companion=True, bubble=True, focus_minutes=1)
        self.pet.rig.load_seq('wave')
        now = [1000]
        self.pet.focus.clock = lambda: now[0]
        panel = self.pet.open_controls('focus')
        panel.start_focus.click()
        self.assertTrue(self.pet.focus.quiet)
        self.pet.last_activity = self.pet.last_interaction = time.time()-1000
        self.pet._maybe_idle_play(.1)
        self.assertIsNone(self.pet.engine.action)
        self.pet.do_action(A.wave_video)
        self.assertEqual(self.pet.engine.action.name, 'wave')
        panel.close()
        self.assertTrue(self.pet.focus_timer.isActive())
        self.pet.hide()
        now[0] += 61
        with patch.object(self.pet, 'say') as say, patch.object(D, 'is_fullscreen_video', return_value=False):
            self.pet._focus_tick()
            self.assertEqual(self.pet.focus.status, 'complete')
            say.assert_not_called()
            self.pet.show()
            self.pet._focus_tick()
            self.pet._focus_tick()
            say.assert_called_once()
        self.assertTrue(self.pet.cfg['auto_play'])
        panel = self.pet.open_controls('focus')
        panel.start_break.click()
        self.assertEqual(self.pet.focus.kind, 'break')
        self.assertFalse(self.pet.focus.quiet)
        panel.cancel_focus.click()
        self.assertEqual(self.pet.focus.status, 'idle')

    def test_pause_at_completion_keeps_deferred_reminder_alive(self):
        self.pet.cfg.update(focus_minutes=1, bubble=True)
        now = [1000]
        self.pet.focus.clock = lambda: now[0]
        self.pet.start_focus_session('focus')
        self.pet.hide()
        now[0] += 61
        self.pet.pause_focus_session()
        self.assertEqual(self.pet.focus.status, 'complete')
        self.assertTrue(self.pet.focus_timer.isActive(), 'Hidden completion lost its reminder timer')

    def test_resume_cancels_typing_queued_during_pause(self):
        self.pet.cfg.update(companion=True, bubble=True)
        self.pet.start_focus_session('focus')
        self.pet.pause_focus_session()
        gate = threading.Event()
        decode = self.pet._loader.decoder
        def delayed(meta, cancel):
            gate.wait(3)
            return decode(meta, cancel)
        self.pet._loader.decoder = delayed
        before = self.pet.state.affection
        try:
            self.pet.last_keypress = time.time()
            self.pet.typing_until = time.time()+10
            self.pet._maybe_companion()
            self.assertIsNotNone(self.pet._pending_action)
            self.pet.say('暂停期间的气泡')
            self.pet.pause_focus_session()
            self.assertFalse(self.pet.bubble.isVisible())
        finally:
            gate.set()
        self.assertTrue(spin(lambda: self.pet._loader.idle))
        self.assertIsNone(self.pet._typing_seq())
        self.assertEqual(self.pet.state.affection, before)

    def test_resume_fades_existing_typing_and_preserves_manual_choice(self):
        self.pet.cfg['companion'] = True
        self.pet.rig.load_seq('typing_still')
        self.pet.start_focus_session('focus')
        self.pet.pause_focus_session()
        self.pet.last_keypress = time.time()
        self.pet.typing_until = time.time()+10
        self.pet._maybe_companion()
        self.assertIsNotNone(self.pet._typing_seq())
        self.pet.pause_focus_session()
        self.pet.engine.step(.2)
        self.assertIsNone(self.pet._typing_seq())
        self.pet.do_action(A.stretch_video)
        self.assertTrue(spin(lambda: getattr(self.pet.engine.action, 'name', None) == 'stretch'))

    def test_delayed_startup_greeting_does_not_interrupt_focus(self):
        self.pet.rig.load_seq('wave')
        self.pet._greeted = False
        self.pet.start_focus_session('focus')
        with patch.object(D.QTimer, 'singleShot'):
            self.pet._greet_once()
        self.assertIsNone(self.pet.engine.action)
        self.assertFalse(self.pet._greeted)

    def test_auto_disabled_action_is_filtered_and_reminders_respect_fullscreen(self):
        self.pet.cfg.update(auto_play=True, disabled_auto_actions=['wave'], bubble=True)
        self.pet.rig.load_seq('wave')
        self.pet.last_activity = self.pet.last_interaction = time.time()-1000
        self.pet._maybe_idle_play(.1)
        self.assertIsNone(self.pet.engine.action)
        self.pet.do_action(A.wave_video)
        self.assertEqual(self.pet.engine.action.name, 'wave')
        now = [1000]
        self.pet.focus.clock = lambda: now[0]
        self.pet.cfg['focus_minutes'] = 1
        self.pet.start_focus_session('focus')
        now[0] += 61
        with patch.object(self.pet, 'say') as say:
            with patch.object(D, 'is_fullscreen_video', return_value=True):
                self.pet._focus_tick()
                say.assert_not_called()
            with patch.object(D, 'is_fullscreen_video', return_value=False):
                self.pet._focus_tick()
                say.assert_called_once()

    def test_both_menus_open_the_same_window_and_close_stops_owned_timers(self):
        with patch.object(D.QSystemTrayIcon, 'show'):
            tray = D.build_tray(APP, self.pet)
        self.addCleanup(tray.deleteLater)
        for menu in (self.pet.menu, tray.contextMenu()):
            next(a for a in menu.actions() if a.text() == '统一设置').trigger()
            self.assertTrue(self.pet._controls.isVisible())
            self.assertEqual(self.pet._controls.tabs.currentIndex(), 1)
        panel = self.pet._controls
        self.pet.start_focus_session('focus')
        self.pet.close()
        self.assertFalse(self.pet.focus_timer.isActive())
        self.assertFalse(panel.preview_timer.isActive())
        self.assertFalse(panel.refresh_timer.isActive())

    def test_bad_preview_reports_failure_and_retry_uses_loader(self):
        from PySide6.QtCore import Qt
        panel = self.pet.open_controls('actions')
        row = next(i for i in range(panel.action_list.count())
                   if panel.action_list.item(i).data(Qt.UserRole) == 'stretch')
        self.pet.rig._seq_errors['stretch'] = 'invalid PNG'
        panel.action_list.setCurrentRow(row)
        self.assertIn('失败', panel.preview_status.text())
        self.assertFalse(panel.play_desktop.isEnabled())
        panel.replay.click()
        self.assertTrue(spin(lambda: panel.preview_action is not None and panel.preview_action.name == 'stretch'))
        self.assertTrue(panel.play_desktop.isEnabled())


if __name__ == '__main__':
    unittest.main(verbosity=2)
