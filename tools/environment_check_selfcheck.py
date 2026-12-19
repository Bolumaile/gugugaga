import json
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.environment import check_runtime, check_required_assets, repair_environment


class EnvironmentChecks(unittest.TestCase):
    def test_runtime_does_not_require_developer_packages(self):
        importer = Mock(return_value=SimpleNamespace(__version__='test'))
        result = check_runtime(importer, (3, 13, 14))
        self.assertTrue(result['ok'])
        self.assertEqual([c.args[0] for c in importer.call_args_list], ['PySide6', 'PIL', 'numpy'])

    def test_missing_dependency_and_old_python_fail(self):
        def importing(name):
            if name == 'PySide6':
                raise ImportError('missing Qt')
            return SimpleNamespace()
        result = check_runtime(importing, (3, 10, 0))
        self.assertFalse(result['ok'])
        self.assertEqual(len(result['issues']), 2)

    def test_valid_environment_does_not_reinstall(self):
        run = Mock()
        self.assertTrue(repair_environment('python', 'req', lambda _:dict(ok=True), run)['ok'])
        run.assert_not_called()

    def test_existing_environment_can_retry_missing_packages(self):
        probe = Mock(side_effect=[dict(ok=False, issues=['missing numpy']), dict(ok=True)])
        run = Mock(return_value=SimpleNamespace(returncode=0))
        self.assertTrue(repair_environment('python', 'req', probe, run)['ok'])
        self.assertEqual(probe.call_count, 2)
        self.assertEqual(run.call_args.args[0][-2:], ['-r', 'req'])

    def test_failed_installation_never_reports_success(self):
        result = repair_environment('python', 'req', lambda _:dict(ok=False, issues=[]),
                                    Mock(return_value=SimpleNamespace(returncode=1)))
        self.assertFalse(result['ok'])

    def test_successful_install_with_failed_import_is_still_failure(self):
        result = repair_environment('python', 'req', lambda _:dict(ok=False, issues=['bad DLL']),
                                    Mock(return_value=SimpleNamespace(returncode=0)))
        self.assertFalse(result['ok'])
        self.assertIn('not completed', result['issues'][-1])

    def test_missing_interpreter_fails_without_install_attempt(self):
        run = Mock()
        result = repair_environment('missing', 'req', Mock(side_effect=FileNotFoundError('missing')), run)
        self.assertFalse(result['ok'])
        run.assert_not_called()

    def test_missing_required_assets_raises_a_startup_error_not_systemexit(self):
        base=ROOT/'tools/_scratch/environment-check'
        base.mkdir(parents=True, exist_ok=True)
        p=Path(tempfile.mkdtemp(dir=base))
        try:
            with self.assertRaisesRegex(RuntimeError, '必要素材'):
                check_required_assets(p)
            (p/'_stack.json').write_text(json.dumps({'order_back_to_front':['head']}))
            with self.assertRaisesRegex(RuntimeError, 'head.png'):
                check_required_assets(p)
        finally:
            assert p.resolve().is_relative_to(base.resolve())
            shutil.rmtree(p)

    def test_real_project_required_assets_are_complete(self):
        check_required_assets(ROOT/'rig')

    def test_windows_launchers_preserve_encoding_and_crlf(self):
        for name in ['setup.bat', '启动咕咕嘎嘎.bat', '调试启动咕咕嘎嘎.bat']:
            data = (ROOT/name).read_bytes()
            data.decode('gbk')
            self.assertEqual(data.count(b'\n'), data.count(b'\r\n'), name)
            self.assertIn(b'environment_check.py', data)


if __name__ == '__main__':
    unittest.main(verbosity=2)
