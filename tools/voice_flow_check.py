"""Simulated audio only. Exercise Qt input, device failures and revocation."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from sequence_loading_check import D, APP, make_pet, close_pet, spin
from core.voice_widgets import SimulatedInput


class VoiceChecks(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(D,'CONFIG_PATH',str(folder/'settings.json')))
        self.enterContext(patch.object(D,'is_fullscreen_video',return_value=False))
        self.p = make_pet()
        self.addCleanup(close_pet,self.p)
        self.p.show()
        self.p.timer.stop()
        self.panel = self.p.open_controls('chat')
        self.c = self.panel.chat
        self.v = self.c.voice
        self.s = self.c.services
        self.s.provider.delay = .02
        self.calls = []
        run = self.s.provider.run

        def inspect(kind,payload,cancel):
            self.calls.append((kind,payload.copy()))
            return run(kind,payload,cancel)
        self.s.provider.run = inspect
        APP.processEvents()

    def test_press_release_edit_then_send(self):
        v = self.v
        self.assertFalse(v.hold.isEnabled())
        v.microphone.click()
        self.assertFalse(v.device.active)
        QTest.mousePress(v.hold,Qt.LeftButton)
        self.assertTrue(v.device.active)
        self.assertFalse(self.calls)
        QTest.mouseRelease(v.hold,Qt.LeftButton)
        self.assertFalse(v.device.active)
        self.assertTrue(spin(lambda:self.c.input.text()))
        self.assertEqual(self.calls,[('recognize',{'audio':bytearray()})])
        self.assertFalse(self.c.transcript.toPlainText())
        self.c.enable.click()
        self.c.input.setText('修改后')
        self.c.send.click()
        self.assertTrue(spin(lambda:not self.c.pending))
        self.assertEqual(self.calls[1:],[('chat',{'text':'修改后'})])
        self.assertFalse(v.speaking)

    def test_denial_unavailable_cancel_focus_loss_and_close(self):
        v = self.v
        v.microphone.click()
        for error in (PermissionError,OSError):
            with patch.object(v.device,'start',side_effect=error()):
                v.begin()
                self.assertFalse(v.device.active)
                self.assertTrue(v.status.text())
        for undo in [v.abort,lambda:APP.sendEvent(self.panel,QEvent(QEvent.WindowDeactivate)),
                     v.microphone.click,self.panel.close,self.p.close]:
            self.panel.show()
            if not v.microphone.isChecked():
                v.microphone.click()
            v.begin()
            self.assertTrue(v.device.active)
            undo()
            v.end()
            self.assertFalse(v.device.active or v.device.buffer or v.recognizing)
        self.assertFalse(self.calls)

    def test_cancel_recognition_preserves_typed_draft(self):
        v = self.v
        v.microphone.click()
        self.s.provider.delay = .4
        v.begin()
        v.end()
        key = v.recognizing
        self.assertTrue(key)
        self.c.input.setText('正在编辑')
        v.abort()
        self.s.result.emit(key,'迟到的识别','')
        self.assertEqual(self.c.input.text(),'正在编辑')
        self.assertFalse(self.s._jobs)

    def test_playback_voice_volume_and_quiet_gate(self):
        v,p = self.v,self.p
        self.c.reply = '晚安'
        v.read.click()
        self.assertFalse(v.speaking)
        v.speech.click()
        v.auto.click()
        self.s.provider.delay = .5
        for flag in ('sleeping','_quiet','_user_hidden'):
            with patch.object(p,flag,True):
                v.autoread()
                self.assertFalse(v.speaking)
        with patch.object(D,'is_fullscreen_video',return_value=True):
            v.autoread()
            self.assertFalse(v.speaking)
        p.focus.start('focus',120)
        v.autoread()
        self.assertFalse(v.speaking)
        p.focus.cancel()
        v.volume.setValue(23)
        v.voices.setCurrentIndex(1)
        v.read.click()
        self.assertTrue(v.speaking)
        self.assertTrue(spin(lambda:self.calls))
        self.assertEqual(self.calls,[('speech',dict(text='晚安',voice='bright',volume=23))])
        v.stop.click()
        self.assertFalse(v.speaking or self.s._jobs)
        v.autoread()
        self.assertTrue(v.speaking)
        self.c.clear.click()
        self.assertFalse(v.speaking or self.s._jobs)


if __name__=='__main__':
    unittest.main(verbosity=2)
