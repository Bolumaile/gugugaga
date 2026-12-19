"""Only an explicit duplicate desktop launch recalls the hidden owner."""
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
import uuid

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

CORE = Path(__file__).resolve().parents[1] / 'core'
sys.path.insert(0, str(CORE))
import single_instance as instance

APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)
instance.KEY = 'pet-recall-test-' + uuid.uuid4().hex

CLIENT = """
import sys
sys.path.insert(0, sys.argv[1])
from PySide6.QtWidgets import QApplication
import single_instance as instance
app = QApplication([])
instance.KEY = sys.argv[2]
if instance.acquire_process_instance():
    raise RuntimeError('duplicate acquired owner lock')
if sys.argv[3] == 'main':
    notify = getattr(instance, 'request_recall', None)
    print('sent' if notify and notify() else 'unavailable')
else:
    print('diagnostic')
"""


def launch(kind):
    result = subprocess.run(
        [sys.executable, '-c', CLIENT, str(CORE), instance.KEY, kind],
        capture_output=True, text=True, timeout=10, check=True)
    return result.stdout.strip()


def spin(seconds, predicate=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        if predicate():
            return True
        time.sleep(.01)
    return bool(predicate())


class RecallChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not instance.acquire_process_instance():
            raise AssertionError(instance.last_error)

    def test_only_explicit_duplicate_launch_recalls_existing_hidden_window(self):
        pet = QWidget()
        self.addCleanup(pet.close)
        pet.show()
        pet.hide()
        start = getattr(instance, 'start_recall_listener', None)
        listener = start(pet) if start else None
        if listener:
            self.addCleanup(listener.close)
        self.assertEqual(launch('diagnostic'), 'diagnostic')
        spin(.7)
        self.assertFalse(pet.isVisible())
        result = launch('main')
        self.assertTrue(spin(1.5, pet.isVisible), 'hidden owner not recalled: ' + result)
        self.assertEqual(result, 'sent')
        self.assertTrue(pet.testAttribute(Qt.WA_ShowWithoutActivating))
        pet.hide()
        self.assertEqual(launch('main'), 'sent')
        self.assertTrue(spin(1.5, pet.isVisible))
        pet.hide()
        pet.setProperty('single_instance_closed', True)
        self.assertEqual(launch('main'), 'sent')
        spin(.7)
        self.assertFalse(pet.isVisible())
        listener.close()
        self.assertEqual(launch('main'), 'unavailable')
        self.assertTrue(instance.acquire_process_instance())

    def test_owner_cannot_recall_itself(self):
        self.assertFalse(instance.request_recall())

    def test_both_real_entrypoints_recall_the_same_owner(self):
        pet = QWidget()
        self.addCleanup(pet.close)
        listener = instance.start_recall_listener(pet)
        self.addCleanup(listener.close)
        for module in ('gugugaga_skel', 'gugugaga'):
            with self.subTest(entry=module):
                pet.hide()
                code = ("import sys,importlib; from core import single_instance as s; "
                        "s.KEY=sys.argv[1]; importlib.import_module(sys.argv[2]).main()")
                result = subprocess.run([sys.executable, '-c', code, instance.KEY, module],
                                        cwd=CORE.parent, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(spin(1.5, pet.isVisible))
                self.assertTrue(pet.testAttribute(Qt.WA_ShowWithoutActivating))

    def test_lock_error_does_not_signal_a_suspected_duplicate(self):
        with patch.object(instance, '_guard', None), \
                patch.object(instance, '_already_running', True), \
                patch.object(instance, 'QSharedMemory', side_effect=RuntimeError('unavailable')) as ipc:
            self.assertFalse(instance.acquire_process_instance())
            self.assertFalse(instance.request_recall())
            self.assertEqual(ipc.call_count, 1)

    def test_closing_window_ignores_pending_request(self):
        pet = QWidget()
        self.addCleanup(pet.close)
        pet._closing = True
        listener = instance.start_recall_listener(pet)
        self.addCleanup(listener.close)
        self.assertEqual(launch('main'), 'sent')
        spin(.7)
        self.assertFalse(pet.isVisible())
        pet._closing = False
        spin(.7)
        self.assertFalse(pet.isVisible())

    def test_diagnostic_or_legacy_owner_without_listener_stays_untouched(self):
        self.assertEqual(launch('main'), 'unavailable')
        self.assertTrue(instance.acquire_process_instance())


if __name__ == '__main__':
    unittest.main(verbosity=2)
