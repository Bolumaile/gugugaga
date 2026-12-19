"""Guard against native PATH contamination and omitted current-face metadata."""
from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
import build
from core.environment import check_required_assets


class BuildChecks(unittest.TestCase):
    def test_foreign_native_path_cannot_enter_build_dependency_search(self):
        unrelated = os.pathsep.join(str(ROOT / path) for path in ('unrelated-poppler/bin','other-python'))
        with patch.dict(os.environ,PATH=unrelated):
            env=build.build_environment()
        self.assertNotIn('unrelated-poppler',env['PATH'])
        self.assertNotIn('other-python',env['PATH'])
        self.assertIn(str(Path(sys.base_prefix)),env['PATH'])
        self.assertIn('System32',env['PATH'])

    def test_manifest_records_current_code_not_only_git_head(self):
        import hashlib
        manifest=build.source_manifest([ROOT/'rig/idle_front.json'])
        for name in ('gugugaga_skel.py','core/sequence_loader.py','core/display_watch.py','rig/idle_front.json'):
            self.assertEqual(manifest['files'][name],hashlib.sha256((ROOT/name).read_bytes()).hexdigest())
        self.assertEqual(manifest['dependencies']['PySide6']['version'],__import__('PySide6').__version__)

    def test_missing_front_metadata_is_a_required_asset_failure(self):
        from unittest.mock import patch
        original=Path.is_file
        def exists(path):
            return False if path.name=='idle_front.json' else original(path)
        with patch.object(Path,'is_file',exists):
            with self.assertRaisesRegex(RuntimeError,'idle_front.json'):
                check_required_assets(ROOT/'rig')

    def test_qt_requires_windows_icu_exports_absent_from_foreign_copy(self):
        # Reproduce the concrete failed build, rather than trusting filenames.
        import pefile
        source=Path(__import__('PySide6').__file__).parent/'Qt6Core.dll'
        pe=pefile.PE(str(source))
        required={i.name for dep in pe.DIRECTORY_ENTRY_IMPORT if dep.dll.lower()==b'icuuc.dll' for i in dep.imports if i.name}
        system=pefile.PE(str(Path(os.environ['SystemRoot'])/'System32/icuuc.dll'))
        exports={i.name for i in system.DIRECTORY_ENTRY_EXPORT.symbols if i.name}
        self.assertTrue(required);self.assertFalse(required-exports)
        failed=ROOT/'dist/p1-20261012-verified/gugugaga/_internal/icuuc.dll'
        if failed.is_file():
            foreign=pefile.PE(str(failed))
            self.assertTrue(required-{i.name for i in foreign.DIRECTORY_ENTRY_EXPORT.symbols if i.name})


if __name__=='__main__':
    unittest.main(verbosity=2)
