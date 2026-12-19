"""Shared modeless chat, cancellation and action whitelist."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from sequence_loading_check import D, make_pet, close_pet, spin, APP
from core.companion_services import Failure
from core.chat_widgets import parse_reply


class ChatTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(D,'CONFIG_PATH',str(Path(folder)/'settings.json')))
        self.enterContext(patch.object(D,'is_fullscreen_video',return_value=False))
        self.p = p = make_pet()
        self.addCleanup(close_pet,p)
        p.show()
        p.timer.stop()
        p.context_timer.stop()
        self.panel = p.open_controls('chat')
        self.c = c = self.panel.chat
        self.s = c.services
        self.assertFalse(c.enable.isChecked())
        c.enable.click()
        c.services.provider.delay = .01

    def test_shared_page_duplicate_late_and_clear(self):
        c = self.c
        c.input.setText('一起看花')
        c.send.click()
        first = c.pending
        self.assertTrue(first)
        c.submit()
        self.assertEqual(c.pending,first)
        self.assertTrue(spin(lambda:not c.pending))
        self.assertEqual(c.transcript.toPlainText().count('一起看花'),1)
        self.panel.hide()
        next(a for a in self.p.menu.actions() if a.text()=='和她聊天').trigger()
        self.assertIs(self.p._controls,self.panel)
        self.assertIs(self.panel.tabs.currentWidget(),self.panel.pages['chat'])
        self.assertIn('一起看花',c.transcript.toPlainText())
        self.s.provider.delay = 1.
        c.input.setText('第二条')
        c.send.click()
        second = c.pending
        self.s.result.emit(first,{'text':'过期回复'},'')
        self.assertEqual(c.pending,second)
        c.clear.click()
        self.s.result.emit(second,{'text':'复活'},'')
        self.assertFalse(c.transcript.toPlainText())
        self.assertFalse(c.pending or c.last or self.s._jobs)
        self.assertFalse(c.retry.isEnabled())

    def test_stop_retry_close_and_revoke(self):
        c = self.c
        c.input.setText('休息吧')
        with patch.object(self.s.provider,'run',side_effect=Failure('offline')):
            c.send.click()
            self.assertTrue(spin(lambda:not c.pending))
            self.assertIn('离线',c.status.text())
        c.retry.click()
        self.assertTrue(spin(lambda:not c.pending))
        self.assertIn('先歇',c.transcript.toPlainText())
        self.s.provider.delay = 2
        for action in (c.stop.click, self.panel.close, c.enable.click):
            self.panel.show()
            c.retry.click()
            self.assertTrue(c.pending)
            action()
            self.assertFalse(c.pending or self.s._jobs)
        self.p.close()
        self.assertFalse(self.s.request('chat','new'))

    def test_window_close_releases_idle_worker_and_reopen_can_send(self):
        c = self.c
        for i in range(5):
            self.panel.show()
            c.input.setText('再见')
            c.send.click()
            self.assertTrue(spin(lambda:not c.pending))
            self.panel.close()
            self.assertFalse(any(t.name.startswith('gugu-service') for t in threading.enumerate()))
            self.assertFalse(self.s._jobs)

    def test_action_whitelist_at_reply_and_cold_completion(self):
        p = self.p
        p.cfg.update(auto_play=True)
        for bad in (None,{},[],{'text':3},{'text':'ok','command':'open'},
                    {'text':'ok','path':'unexpected'},{'text':'ok','action':[]}, {'text':' '*200}):
            self.assertEqual(parse_reply(bad)[1],None)
        self.assertFalse(p.chat_action('../open'))
        for kind in ('_user_hidden','sleeping','_quiet','dragging'):
            with patch.object(p,kind,True):
                self.assertFalse(p.chat_action('wave'))
        p.focus.start('focus',120)
        self.assertFalse(p.chat_action('wave'))
        p.focus.cancel()
        p.cfg['disabled_auto_actions'] = ['wave']
        self.assertFalse(p.chat_action('wave'))
        p.cfg['disabled_auto_actions'] = []
        p.rig.seqs['wave'] = None
        p.chat_action('wave')
        self.assertIsNotNone(p._pending_action)
        p.cfg['disabled_auto_actions'] = ['wave']
        p._try_pending_action()
        self.assertIsNone(p._pending_action)
        p.cfg['disabled_auto_actions'] = []
        self.assertTrue(spin(lambda:p._loader.status('wave')=='ready'))
        self.assertTrue(p.chat_action('wave'))
        self.assertEqual(p.engine.action.name,'wave')
        self.assertFalse(p.engine.action.record_effect)


if __name__=='__main__':
    unittest.main(verbosity=2)
