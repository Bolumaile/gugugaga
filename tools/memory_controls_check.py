"""Inspect actual submitted fields and forgotten values across restarts."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sequence_loading_check import D, make_pet, close_pet, spin


class MemoryChecks(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(D,'CONFIG_PATH',str(self.dir/'prefs.json')))
        self.start()

    def start(self):
        self.pet = make_pet()
        self.addCleanup(close_pet,self.pet)
        self.c = self.pet.open_controls('chat').chat
        self.m = self.c.memory
        self.c.enable.click()
        self.requests = []
        api = self.c.services.provider
        api.delay = 0
        original = api.run

        def capture(kind,payload,stop):
            self.requests.append(copy.deepcopy(payload))
            return original(kind,payload,stop)
        api.run = capture

    def send(self):
        count = len(self.requests)
        self.c.input.setText('测试')
        self.c.send.click()
        self.assertTrue(spin(lambda:not self.c.pending))
        self.assertEqual(len(self.requests),count+1)
        return self.requests[-1]

    def remember(self):
        self.m.allow.click()
        for key,value in [('nickname','小乔'),('likes','山茶花')]:
            self.m.fields[key].setText(value)
            self.m.save[key].click()

    def test_disabled_never_reads_or_sends_then_edit_and_forget(self):
        self.remember()
        self.m.fields['nickname'].setText('小七')
        self.assertEqual(self.send(),dict(text='测试',memory={'nickname':'小乔','likes':'山茶花'}))
        self.m.save['nickname'].click()
        self.m.forget['likes'].click()
        self.assertEqual(self.send(),dict(text='测试',memory={'nickname':'小七'}))
        self.m.allow.click()
        self.assertFalse(any(f.text() for f in self.m.fields.values()))
        with patch.object(Path,'read_bytes',side_effect=AssertionError('read while disabled')):
            self.assertEqual(self.send(),dict(text='测试'))
        self.pet.close()
        self.start()
        self.assertFalse(self.m.allow.isChecked())
        self.assertEqual(self.send(),dict(text='测试'))
        self.m.allow.click()
        self.assertEqual(self.m.fields['nickname'].text(),'小七')
        self.assertEqual(self.m.fields['likes'].text(),'')
        self.assertFalse(list(self.dir.glob('gugu-memory*last-good*')))

    def test_revoke_cancels_payload_and_retry_rebuilds_from_scratch(self):
        self.remember()
        api = self.c.services.provider
        held = []
        def blocked(kind,payload,stop):
            held.append(payload)
            stop.wait(2)
            return {'text':'late'}
        with patch.object(api,'run',side_effect=blocked):
            self.c.input.setText('测试')
            self.c.send.click()
            self.assertTrue(spin(lambda:held))
            self.assertIn('memory',held[0])
            self.m.allow.click()
            self.assertFalse(self.c.pending)
            self.assertNotIn('小乔',repr(held))
        self.c.retry.click()
        self.assertTrue(spin(lambda:not self.c.pending))
        self.assertEqual(self.requests,[dict(text='测试')])
        self.assertNotIn('late',self.c.transcript.toPlainText())

    def test_failed_save_clear_and_restart_preserve_other_data(self):
        self.remember()
        self.pet.notes.put('要保留')
        note = self.pet.notes.path.read_bytes()
        self.pet.head_patted.emit(1)
        diary = self.pet.records.path.read_bytes()
        with patch('core.local_store.atomic_write',side_effect=OSError()):
            self.m.clear.click()
            self.assertIn('失败',self.m.status.text())
        self.assertIn('memory',self.send())
        self.m.clear.click()
        self.assertEqual(self.send(),dict(text='测试'))
        self.assertEqual(note,self.pet.notes.path.read_bytes())
        self.assertEqual(diary,self.pet.records.path.read_bytes())
        self.pet.close()
        self.start()
        self.m.allow.click()
        self.assertEqual(self.send(),dict(text='测试'))


if __name__=='__main__':
    unittest.main(verbosity=2)
