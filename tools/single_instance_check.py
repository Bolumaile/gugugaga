"""Atomic cross-process ownership, fail-closed errors and all desktop factory seams."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tools'))
from PySide6.QtWidgets import QApplication
from core import single_instance as S
from process_control import terminate_owned_tree
APP=QApplication.instance() or QApplication([])

CHILD='''import json,sys,time,os
from pathlib import Path
from PySide6.QtWidgets import QApplication
from core.single_instance import acquire_process_instance
app=QApplication([])
print('ready',flush=True)
while not Path(sys.argv[1]).exists():time.sleep(.01)
ok=acquire_process_instance()
print(json.dumps(dict(acquired=ok,pid=os.getpid(),repeat=acquire_process_instance() if ok else False)),flush=True)
if ok:time.sleep(30)
'''


class InstanceChecks(unittest.TestCase):
    def test_simultaneous_processes_have_one_owner_and_exit_releases_lock(self):
        base=ROOT/'tools/_scratch';base.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base,prefix='instance-check-') as folder:
            gate=Path(folder)/'go';procs=[]
            try:
                env=dict(os.environ,QT_QPA_PLATFORM='offscreen')
                for _ in range(2):
                    procs.append(subprocess.Popen([sys.executable,'-u','-c',CHILD,str(gate)],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
                for proc in procs:self.assertEqual(proc.stdout.readline().strip(),'ready')
                gate.touch()
                rows=[json.loads(proc.stdout.readline()) for proc in procs]
                self.assertEqual(sum(row['acquired'] for row in rows),1)
                self.assertTrue(next(row for row in rows if row['acquired'])['repeat'])
                winner=procs[next(i for i,row in enumerate(rows) if row['acquired'])]
                terminate_owned_tree(winner)
                fresh=subprocess.Popen([sys.executable,'-u','-c',CHILD,str(gate)],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                procs.append(fresh)
                self.assertEqual(fresh.stdout.readline().strip(),'ready')
                self.assertTrue(json.loads(fresh.stdout.readline())['acquired'])
            finally:
                for proc in procs:
                    if proc.poll() is None:terminate_owned_tree(proc)
                    if proc.stdout:proc.stdout.close()
                    if proc.stderr:proc.stderr.close()

    def test_shared_memory_error_never_allows_startup(self):
        with patch.object(S,'_guard',None),patch.object(S,'QSharedMemory',side_effect=RuntimeError('permission denied')):
            self.assertFalse(S.acquire_process_instance())
            self.assertIn('permission denied',S.last_error)

    def test_both_desktop_factories_reject_before_loading_assets(self):
        import gugugaga_skel as D
        import gugugaga as L
        created=[]
        try:
            with patch.object(S,'acquire_process_instance',return_value=False):
                with self.assertRaises(S.PetAlreadyRunning):created.append(D.GugugagaSkel(dict(D.DEFAULT_CONFIG)))
                with self.assertRaises(S.PetAlreadyRunning):created.append(L.GugugagaPet(dict(L.DEFAULT_CONFIG)))
        finally:
            # If this contract regresses, the unexpectedly created host must
            # still release its workers before reporting the test failure.
            for pet in created:
                if hasattr(pet,'stop_warmup'):pet.stop_warmup()
                if hasattr(pet,'timer'):pet.timer.stop()
                if hasattr(pet,'bubble'):pet.bubble.close()
                pet.close()

    def test_second_visible_host_in_same_process_is_rejected(self):
        class Current:
            def property(self,name):return False
        class Desktop:
            def platformName(self):return 'windows'
        current=Current()
        import weakref
        with patch.object(S,'acquire_process_instance',return_value=True),patch.object(S.QGuiApplication,'instance',return_value=Desktop()),patch.object(S,'_pet',weakref.ref(current)):
            with self.assertRaises(S.PetAlreadyRunning):S.require_new_pet()

    def test_diagnostic_runner_has_no_parallel_desktop_option(self):
        proc=subprocess.run([sys.executable,str(ROOT/'tools/long_resource_check.py'),'--parallel','--output','unused'],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(proc.returncode,2)
        self.assertIn('unrecognized arguments: --parallel',proc.stderr)


if __name__=='__main__':
    unittest.main(verbosity=2)
