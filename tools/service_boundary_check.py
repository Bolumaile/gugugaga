"""Offline provider contract. No external traffic, device, key or account."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from sequence_loading_check import APP, D, spin
import build
from core.companion_services import Services, Simulator, Failure, ERRORS


class Probe(Simulator):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.failure = None
        self.done = threading.Event()

    def run(self, kind, payload, cancelled):
        self.calls.append((kind,payload.copy(),threading.get_ident()))
        try:
            if self.failure:
                raise self.failure
            return super().run(kind,payload,cancelled)
        finally:
            self.done.set()


class ServiceChecks(unittest.TestCase):
    def setUp(self):
        self.api = Probe()
        self.s = Services(self.api)
        self.addCleanup(self.s.close)
        self.rows = []
        self.s.result.connect(lambda *row:self.rows.append(row))

    def test_offline_authorizations_independent_and_fail_closed(self):
        self.assertEqual(self.s.enabled,set())
        for name in ('chat','recognize','speech','memory'):
            self.assertFalse(self.s.authorize(name,True))
            self.assertTrue(self.s.authorize(name,True,confirmed=True))
            self.assertEqual(self.s.enabled,{name})
            self.assertTrue(self.s.authorize(name,False))
        self.assertFalse(self.s.request('chat','hi'))
        self.assertEqual(self.api.calls,[])
        self.assertFalse(self.s.authorize('shell',True,confirmed=True))
        self.assertFalse(self.s.authorize('network',True,confirmed=True))
        self.assertIn('未配置',self.s.notice('network'))
        self.assertIn('不计费',self.s.notice('chat'))
        self.assertFalse(self.s.request('shell','command'))
        self.s.close()
        self.assertFalse(self.s.authorize('chat',True,confirmed=True))

    def test_whitelist_and_error_redaction(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        marker = 'FAKE_NEVER_COPY_7152'
        self.enterContext(patch.object(D,'CONFIG_PATH',str(root/'prefs.json')))
        APP.clipboard().setText(marker+'clipboard')
        self.addCleanup(APP.clipboard().clear)
        self.s.setObjectName(marker+'window')
        ambient = dict.fromkeys(('task','note','diary','credential','window'),marker)
        self.api.ambient = ambient
        self.s.authorize('chat',True,confirmed=True)
        self.assertFalse(self.s.request('chat',ambient))
        self.assertFalse(self.s.request('chat','x'*4001))
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors),contextlib.redirect_stdout(errors):
            self.api.failure = ValueError(marker)
            self.assertTrue(self.s.request('chat','你好'))
            self.assertTrue(spin(lambda:len(self.rows)==1))
        self.assertEqual(self.api.calls[0][:2],('chat',{'text':'你好'}))
        self.assertNotEqual(self.api.calls[0][2],threading.get_ident())
        self.assertEqual(self.rows[-1][-1],'failed')
        self.assertNotIn(marker,errors.getvalue()+repr(self.rows))
        D.save_config(dict(D.DEFAULT_CONFIG))
        D.save_config(dict(D.DEFAULT_CONFIG))
        self.assertTrue((root/'prefs.json.last-good.json').exists())
        for f in root.iterdir():
            if f.is_file():
                self.assertNotIn(marker.encode(),f.read_bytes())
        files = build.source_manifest([])['files']
        self.assertIn('core/companion_services.py',files)
        self.assertFalse(any('gugu-' in n or 'prefs.json' in n for n in files))
        self.assertNotIn(marker,json.dumps(files))

    def test_cancel_timeout_revoke_retry_and_exit(self):
        self.s.authorize('chat',True,confirmed=True)
        for error in ('offline','quota','unconfigured','denied'):
            self.api.failure = Failure(error)
            req = self.s.request('chat','test')
            self.assertTrue(spin(lambda:self.rows and self.rows[-1][0]==req))
            self.assertEqual(self.rows[-1][-1],error)
            self.assertIn(error,ERRORS)
        self.api.failure = None
        self.api.delay = .5
        self.s.timeout_ms = 15
        key = self.s.request('chat','delay')
        self.assertTrue(spin(lambda:self.rows[-1][0]==key))
        self.assertEqual(self.rows[-1][-1],'timeout')
        self.s.timeout_ms = 1000
        self.api.done.clear()
        self.s.request('chat','cancel')
        self.assertTrue(spin(lambda:self.api.calls[-1][1]['text']=='cancel'))
        self.s.authorize('chat',False)
        self.assertTrue(self.api.done.wait(.25))
        APP.processEvents()
        self.assertEqual(self.rows[-1][0],key)
        self.api.delay = 0
        self.s.authorize('chat',True,confirmed=True)
        req = self.s.request('chat','retry')
        self.assertTrue(spin(lambda:self.rows[-1][0]==req))
        self.assertEqual(self.rows[-1][-1],'')
        self.api.delay = 2
        self.s.request('chat','exit')
        self.assertTrue(spin(lambda:self.api.calls[-1][1]['text']=='exit'))
        start = time.monotonic()
        self.s.close()
        self.assertLess(time.monotonic()-start,.4)
        APP.processEvents()
        self.assertEqual(self.rows[-1][0],req)
        self.assertFalse(self.s.request('chat','late'))
        self.assertFalse(any(t.name.startswith('gugu-service') for t in threading.enumerate()))


if __name__=='__main__':
    unittest.main(verbosity=2)
