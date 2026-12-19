"""Runtime regressions, with isolated settings/saves and offscreen Qt.

Run with the project Python: python tools/runtime_regression_check.py
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication

import gugugaga as legacy
import gugugaga_skel as pet_app
from core import watcher
from core import actions_skel as actions


class RuntimeRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        scratch = ROOT / "tools" / "_scratch" / "codex-audit-20261011"
        scratch.mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=scratch)
        def cleanup_tmp():
            assert Path(self.tmp.name).resolve().is_relative_to(scratch.resolve())
            self.tmp.cleanup()
        self.addCleanup(cleanup_tmp)
        self.config = Path(self.tmp.name) / "skel_config.json"
        self.legacy_config = Path(self.tmp.name) / "config.json"
        self.patches = [
            patch.object(pet_app, "CONFIG_PATH", str(self.config)),
            patch.object(legacy, "CONFIG_PATH", str(self.legacy_config)),
            patch.object(pet_app, "STATE_PATH", str(Path(self.tmp.name) / "state.json")),
            patch.object(pet_app.QTimer, "singleShot"),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.pets = []
        self.addCleanup(self.close_pets)

    def close_pets(self):
        for pet in self.pets:
            pet.timer.stop()
            pet.gaze_timer.stop()
            pet.stop_warmup()
            pet.bubble.close()
            pet.close()

    def make_pet(self, **overrides):
        cfg = dict(pet_app.DEFAULT_CONFIG, **overrides)
        pet = pet_app.GugugagaSkel(cfg)
        pet.timer.stop()
        pet.gaze_timer.stop()
        self.pets.append(pet)
        return pet

    def test_menu_settings_survive_reload_and_do_not_write_legacy_config(self):
        pet = self.make_pet()
        pet.act_bubble.setChecked(False)
        pet._toggle("bubble", pet.act_bubble)
        pet._set_speed(1.6)
        cfg = pet_app.load_config()
        self.assertFalse(cfg["bubble"], "bubble setting was lost on restart")
        self.assertEqual(cfg["idle_speed"], 1.6)
        self.assertFalse(self.legacy_config.exists(), "main app overwrote old app settings")

    def test_save_failure_is_visible_even_with_bubbles_disabled_and_not_repeated(self):
        pet=self.make_pet(bubble=False)
        pet.show()
        with patch.object(pet_app,'save_config',return_value=False), \
             patch.object(pet_app,'_CONFIG_SAVE_ERROR','readonly'), \
             patch.object(pet_app.QMessageBox,'warning') as warning:
            pet._set_speed(1.6)
            pet._set_speed(.55)
        self.assertEqual(warning.call_count,1)
        self.assertIn('未保存',pet.storage_status.text())
        self.assertEqual(pet.cfg['idle_speed'],.55)

    def test_failed_config_write_keeps_previous_file_and_cleans_temp(self):
        self.config.write_text('{"bubble": false}', encoding="utf-8")
        with patch.object(pet_app.os, "replace", side_effect=PermissionError("read-only")):
            self.assertFalse(pet_app.save_config(pet_app.DEFAULT_CONFIG))
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), {"bubble": False})
        self.assertEqual(list(Path(self.tmp.name).glob("*.tmp")), [])

    def test_internal_resolution_keeps_foot_anchor_but_user_size_stays_small(self):
        pet = self.make_pet()
        anchor = pet._anchor_global()
        pet._set_render_height(260)
        self.assertEqual(pet.height_px, 260)
        self.assertEqual(pet_app.load_config()["height"], 180)
        self.assertEqual(pet._anchor_global(), anchor)

    def test_saved_position_is_restored_by_a_new_real_host(self):
        pet=self.make_pet()
        pet.move(200,120)
        self.assertTrue(pet._persist_position())
        cfg=pet_app.load_config()
        next_pet=self.make_pet(**cfg)
        self.assertEqual(next_pet.pos(),pet.pos())

    def test_small_work_area_fits_display_and_keeps_requested_size(self):
        pet=self.make_pet()
        with patch.object(pet,'_screen_at',return_value=QRect(0,0,320,240)):
            pet._set_render_height(900)
        self.assertLessEqual(pet.height(),240)
        self.assertLessEqual(pet.width(),320)
        self.assertEqual(pet.cfg['height'],900)
        self.assertEqual(pet_app.load_config()['height'],180)

    def test_retry_save_action_recovers_failure_status(self):
        pet=self.make_pet(bubble=False)
        pet.show()
        retry=next(a for a in pet.menu.actions() if a.text()=='重试保存设置')
        with patch.object(pet_app,'save_config',return_value=False), \
             patch.object(pet_app.QMessageBox,'warning'):
            retry.trigger()
        self.assertIn('未保存',pet.storage_status.text())
        with patch.object(pet_app,'save_config',return_value=True):
            retry.trigger()
        self.assertEqual(pet.storage_status.text(),'设置保存正常')

    def test_malformed_json_uses_defaults(self):
        self.config.write_text('{"height":', encoding="utf-8")
        self.assertEqual(pet_app.load_config(), pet_app.DEFAULT_CONFIG)

    def test_disabling_companion_fades_out_existing_typing_loop(self):
        pet = self.make_pet()
        # This test targets an already-running loop, so prepare its resource explicitly.
        self.assertIsNotNone(pet.rig.load_seq('typing_still'))
        pet.play(actions.typing_loop(), force=True)
        pet.act_comp.setChecked(False)
        pet._toggle("companion", pet.act_comp)
        pet._maybe_companion()
        self.assertIsNotNone(pet._typing_seq()._out_at, "disabled companion kept looping")
        pet.engine.step(.2)
        self.assertIsNone(pet._typing_seq())

    def test_entering_fullscreen_hides_bubble_and_fades_out_typing_loop(self):
        pet = self.make_pet()
        pet.show()
        pet.say("hello")
        self.assertIsNotNone(pet.rig.load_seq('typing_still'))
        pet.play(actions.typing_loop(), force=True)
        with patch.object(pet_app, "is_fullscreen_video", return_value=True), \
             patch.object(pet, "_render"), \
             patch.object(pet, "_poll_input"), \
             patch.object(pet, "_maybe_wake"), \
             patch.object(pet, "_maybe_sleep"), \
             patch.object(pet, "_maybe_idle_play"):
            pet._tick()
        self.assertIsNotNone(pet._typing_seq()._out_at, "quiet mode left typing loop active")
        self.assertFalse(pet.bubble.isVisible(), "quiet mode left a speech bubble visible")
        pet.engine.step(.2)
        self.assertIsNone(pet._typing_seq())

    def test_invalid_config_values_fall_back_without_discarding_valid_settings(self):
        self.config.write_text(json.dumps({
            "height": "huge", "idle_speed": "NaN", "typing_fps": 0,
            "sleep_after": -10, "always_on_top": "false", "bubble": False,
        }), encoding="utf-8")
        cfg = pet_app.load_config()
        self.assertEqual(cfg["height"], pet_app.DEFAULT_CONFIG["height"])
        self.assertEqual(cfg["idle_speed"], pet_app.DEFAULT_CONFIG["idle_speed"])
        self.assertEqual(cfg["typing_fps"], pet_app.DEFAULT_CONFIG["typing_fps"])
        self.assertEqual(cfg["sleep_after"], pet_app.DEFAULT_CONFIG["sleep_after"])
        self.assertIs(cfg["always_on_top"], True)
        self.assertIs(cfg["bubble"], False)

    def test_height_from_config_respects_supported_range(self):
        for raw in (-1, 100000):
            self.config.write_text(json.dumps({"height": raw}), encoding="utf-8")
            cfg = pet_app.load_config()
            self.assertGreaterEqual(cfg["height"], pet_app.HEIGHT_MIN)
            self.assertLessEqual(cfg["height"], pet_app.HEIGHT_MAX)

    def test_non_mapping_config_is_ignored(self):
        self.config.write_text('[["height", 400]]', encoding="utf-8")
        self.assertEqual(pet_app.load_config()["height"], pet_app.DEFAULT_CONFIG["height"])

    def test_startup_respects_disabled_always_on_top(self):
        pet = self.make_pet(always_on_top=False)
        self.assertFalse(pet.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertFalse(pet.act_top.isChecked())

    def test_hidden_pet_cannot_leave_or_create_a_speech_bubble(self):
        pet = self.make_pet()
        pet.show()
        pet.say("hello")
        self.assertTrue(pet.bubble.isVisible())
        pet.hide()
        self.assertFalse(pet.bubble.isVisible(), "hiding pet left its speech bubble visible")
        pet.say("still hidden")
        self.assertFalse(pet.bubble.isVisible(), "hidden pet created a new speech bubble")

    def test_bubble_is_clamped_to_pet_monitor_including_top_edge(self):
        pet = self.make_pet()
        pet.show()
        pet.move(-1100, -500)
        screen = QRect(-1280, -400, 1280, 1024)
        with patch.object(pet, "_screen_at", return_value=screen):
            pet.say("hello")
        self.assertTrue(screen.contains(pet.bubble.geometry()),
                        f"bubble {pet.bubble.geometry()} escaped pet monitor {screen}")

    def test_initial_position_uses_screen_origin(self):
        pet = self.make_pet()
        screen = QRect(1920, 80, 1920, 1040)
        class Screen:
            def availableGeometry(self):
                return screen
        with patch.object(pet_app.QGuiApplication, "primaryScreen", return_value=Screen()):
            pet._place_initial()
        self.assertTrue(screen.contains(pet.geometry()), str(pet.geometry()))

    def test_size_menu_does_not_offer_an_unreachable_size(self):
        pet = self.make_pet()
        self.assertNotIn('调整大小', [a.text() for a in pet.menu.actions()])
        pet.set_height(400)
        self.assertEqual(pet.height_px,180)
        self.assertIsNone(pet._pending_h)

    def test_clock_rollback_cannot_run_animation_backwards(self):
        pet = self.make_pet()
        calls = []
        with patch.object(pet_app.time, "time", return_value=pet.last_tick - 60), \
             patch.object(pet.engine, "step", side_effect=calls.append), \
             patch.object(pet, "_render"), \
             patch.object(pet, "_poll_input"), \
             patch.object(pet, "_maybe_companion"), \
             patch.object(pet, "_maybe_idle_talk"), \
             patch.object(pet, "_maybe_wake"), \
             patch.object(pet, "_maybe_sleep"), \
             patch.object(pet, "_maybe_idle_play"):
            pet._tick()
        self.assertGreaterEqual(calls[0], 0, "animation received negative dt")

    def test_fullscreen_checks_are_throttled_without_lowering_animation_rate(self):
        pet = self.make_pet()
        start = pet.last_tick
        with patch.object(pet_app, "is_fullscreen_video", return_value=False) as check, \
             patch.object(pet_app.time, "time", side_effect=[start + (i + 1) * .016 for i in range(63)]), \
             patch.object(pet.engine, "step") as step, \
             patch.object(pet, "_render"), \
             patch.object(pet, "_poll_input"), \
             patch.object(pet, "_maybe_companion"), \
             patch.object(pet, "_maybe_idle_talk"), \
             patch.object(pet, "_maybe_wake"), \
             patch.object(pet, "_maybe_sleep"), \
             patch.object(pet, "_maybe_idle_play"), \
             patch.object(pet.state, "tick"):
            for _ in range(63):
                pet._tick()
        self.assertEqual(step.call_count, 63)
        self.assertGreaterEqual(check.call_count, 2)
        self.assertLessEqual(check.call_count, 3, "foreground window was queried every frame")


class FullscreenRegressions(unittest.TestCase):
    def check_window(self, rect, monitor, hwnd=100, rect_ok=True, monitor_ok=True):
        class User32:
            def GetForegroundWindow(self):
                return hwnd
            def GetDesktopWindow(self):
                return 1
            def GetShellWindow(self):
                return 2
            def GetWindowRect(self, window, ptr):
                ptr._obj.left, ptr._obj.top, ptr._obj.right, ptr._obj.bottom = rect
                return rect_ok
            def GetSystemMetrics(self, metric):
                return (1920, 1080)[metric]
            def MonitorFromWindow(self, window, flags):
                return 10
            def GetMonitorInfoW(self, handle, ptr):
                r = ptr._obj.rcMonitor
                r.left, r.top, r.right, r.bottom = monitor
                return monitor_ok
        with patch.object(watcher, "_user32", User32()):
            return watcher.is_fullscreen_video()

    def test_fullscreen_on_smaller_secondary_monitor(self):
        rect = (-1280, 0, 0, 720)
        self.assertTrue(self.check_window(rect, rect))

    def test_large_window_on_larger_monitor_is_not_fullscreen(self):
        self.assertFalse(self.check_window((100, 100, 2100, 1250), (0, 0, 2560, 1440)))

    def test_desktop_shell_is_not_a_fullscreen_application(self):
        for hwnd in (0, 1, 2):
            self.assertFalse(self.check_window((0, 0, 1920, 1080), (0, 0, 1920, 1080), hwnd))

    def test_failed_native_queries_do_not_enable_quiet_mode(self):
        rect = (0, 0, 1920, 1080)
        self.assertFalse(self.check_window(rect, rect, rect_ok=False))
        self.assertFalse(self.check_window(rect, rect, monitor_ok=False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
