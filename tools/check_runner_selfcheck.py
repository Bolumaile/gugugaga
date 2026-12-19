"""Exercise success, failure, missing checks and timeouts through real child processes."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent


class RunnerChecks(unittest.TestCase):
    def setUp(self):
        base = ROOT/'rig/_check/p1/runner-selfcheck'
        base.mkdir(parents=True, exist_ok=True)
        self.root = Path(tempfile.mkdtemp(dir=base))
        self.addCleanup(self.cleanup)
        (self.root/'tools').mkdir()
        for name, src in {'good':'print("real child passed")',
                          'bad':'raise SystemExit(7)',
                          'slow':'import time; time.sleep(30)'}.items():
            (self.root/'tools'/(name+'.py')).write_text(src, encoding='utf-8')

    def cleanup(self):
        assert self.root.resolve().is_relative_to((ROOT/'rig/_check/p1/runner-selfcheck').resolve())
        shutil.rmtree(self.root)

    def run_fixture(self, names, timeout=5):
        out = self.root/'report'
        p = subprocess.run([sys.executable, str(ROOT/'tools/check_runner.py'),
                            '--root', str(self.root), '--output', str(out),
                            '--timeout', str(timeout), '--names', *names],
                           capture_output=True, timeout=20)
        return p.returncode, json.loads((out/'results.json').read_text())

    def test_failure_is_not_overwritten_by_following_success(self):
        code, rows = self.run_fixture(['bad', 'good'])
        self.assertEqual(code, 1)
        self.assertEqual([r['exit_code'] for r in rows], [7, 0])
        self.assertIn('real child passed', Path(rows[1]['log']).read_text())

    def test_missing_required_check_fails(self):
        code, rows = self.run_fixture(['missing', 'good'])
        self.assertEqual(code, 1)
        self.assertEqual(rows[0]['status'], 'missing')

    def test_timeout_fails_and_next_check_still_runs(self):
        code, rows = self.run_fixture(['slow', 'good'], .5)
        self.assertEqual(code, 1)
        self.assertEqual(rows[0]['exit_code'], 124)
        self.assertEqual(rows[0]['status'], 'timeout')
        self.assertEqual(rows[1]['exit_code'], 0)

    def test_success_records_real_result(self):
        code, rows = self.run_fixture(['good'])
        self.assertEqual(code, 0)
        self.assertEqual(rows[0]['status'], 'complete')

    def test_temp_is_outside_rig_copy_source(self):
        (self.root/'tools'/'location.py').write_text(
            'import os, pathlib\n'
            'assert not pathlib.Path(os.environ["TEMP"]).resolve().is_relative_to(pathlib.Path("rig").resolve())\n',
            encoding='utf-8')
        code, rows = self.run_fixture(['location'])
        self.assertEqual(code, 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
