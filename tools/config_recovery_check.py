import json
import math
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from core.config_store import ConfigStore, DataPaths, log_diagnostic, migrate_state, resolve_data_paths
from core.state import PetState

DEFAULTS=dict(height=180,bubble=True,always_on_top=True,idle_speed=1.0,typing_fps=5.0,sleep_after=90.)


class ConfigRecoveryChecks(unittest.TestCase):
    def setUp(self):
        self.base=ROOT/'tools/_scratch/config-check'
        self.base.mkdir(parents=True,exist_ok=True)
        self.dir=Path(tempfile.mkdtemp(dir=self.base))
        self.path=self.dir/'settings.json'
        self.store=ConfigStore(self.path,DEFAULTS)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        assert self.dir.resolve().is_relative_to(self.base.resolve())
        shutil.rmtree(self.dir)

    def write(self,path,data):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(data),encoding='utf-8')

    def test_new_and_legacy_flat_configs_load(self):
        self.assertEqual(self.store.load(),DEFAULTS)
        self.write(self.path,dict(height=260,bubble=False))
        self.assertEqual(self.store.load()['height'],260)
        self.assertFalse(self.store.load()['bubble'])

    def test_valid_fields_survive_invalid_fields(self):
        self.write(self.path,dict(height='broken',bubble=False,idle_speed=float('nan')))
        cfg=self.store.load()
        self.assertEqual(cfg['height'],180)
        self.assertEqual(cfg['idle_speed'],1)
        self.assertFalse(cfg['bubble'])

    def test_backup_recovers_previous_valid_configuration(self):
        self.assertTrue(self.store.save(dict(DEFAULTS,height=260)))
        self.assertTrue(self.store.save(dict(DEFAULTS,height=400)))
        self.path.write_text('{broken',encoding='utf-8')
        self.assertEqual(self.store.load()['height'],260)
        self.assertEqual(json.loads(self.path.read_text())['height'],260)
        self.assertEqual(self.store.broken.read_text(),'{broken')

    def test_invalid_backup_falls_back_to_defaults(self):
        self.path.write_text('[]')
        self.store.backup.write_text('[]')
        self.assertEqual(self.store.load(),DEFAULTS)

    def test_failed_replace_keeps_original_and_leaves_no_temp_files(self):
        self.write(self.path,dict(height=260))
        original=self.path.read_bytes()
        with patch('core.config_store.os.replace',side_effect=PermissionError('readonly')):
            self.assertFalse(self.store.save(dict(DEFAULTS,height=400)))
        self.assertEqual(self.path.read_bytes(),original)
        self.assertEqual(list(self.dir.glob('*.tmp')),[])
        self.assertIn('readonly',self.store.error)

    def test_readonly_recovery_is_usable_without_claiming_persistence(self):
        self.path.write_text('{broken')
        self.write(self.store.backup,dict(height=260))
        with patch('core.config_store.atomic_write',side_effect=PermissionError('readonly')):
            self.assertEqual(self.store.load()['height'],260)
        self.assertTrue(any('无法写回' in n for n in self.store.notices))

    def test_future_config_is_not_overwritten_or_quarantined(self):
        self.write(self.path,dict(schema_version=99,height=260,unknown={'new':'data'}))
        original=self.path.read_bytes()
        self.assertEqual(self.store.load()['height'],260)
        self.assertFalse(self.store.save(DEFAULTS))
        self.assertEqual(self.path.read_bytes(),original)
        self.assertFalse(self.store.broken.exists())

    def test_mainline_migration_preserves_original_and_existing_target(self):
        legacy=self.dir/'old'/'咕咕嘎嘎_skel_config.json'
        self.write(legacy,dict(height=260))
        store=ConfigStore(self.path,DEFAULTS,legacy=legacy)
        self.assertEqual(store.load()['height'],260)
        self.assertTrue(legacy.exists())
        self.write(self.path,dict(height=400))
        self.assertEqual(store.load()['height'],400)

    def test_migration_copy_failure_keeps_legacy_settings_usable(self):
        legacy=self.dir/'old.json'
        self.write(legacy,dict(height=260))
        with patch('core.config_store.atomic_write',side_effect=PermissionError('denied')):
            store=ConfigStore(self.path,DEFAULTS,legacy=legacy)
            self.assertEqual(store.load()['height'],260)
        self.assertFalse(self.path.exists())

    def test_future_legacy_does_not_get_shadowed_by_a_new_old_schema_file(self):
        legacy=self.dir/'future.json'
        self.write(legacy,dict(schema_version=99,height=260,new='keep'))
        store=ConfigStore(self.path,DEFAULTS,legacy=legacy)
        self.assertEqual(store.load()['height'],260)
        self.assertFalse(store.save(DEFAULTS))
        self.assertFalse(self.path.exists())

    def test_only_bounded_backups_are_created(self):
        for i in range(12):
            self.assertTrue(self.store.save(dict(DEFAULTS,height=180+i)))
            self.path.write_text('{broken')
            self.store.load()
        self.assertEqual(len(list(self.dir.iterdir())),3)

    def test_state_migration_retains_affection_and_legacy_file(self):
        legacy=self.dir/'old-state.json'; target=self.dir/'user'/'state.json'
        raw=dict(ver=1,ts=100,last_interaction=90,mood=60,energy=70,affection=83)
        self.write(legacy,raw)
        paths=DataPaths(self.path,target,self.dir/'error.log','user',legacy_state=legacy)
        path,notice=migrate_state(paths)
        self.assertEqual(path,target)
        self.assertEqual(json.loads(target.read_text())['affection'],83)
        self.assertEqual(legacy.read_bytes(),target.read_bytes())
        self.assertIsNotNone(notice)

    def test_rejected_state_migration_never_overwrites_original_on_save(self):
        for label, content in [('broken', '{"affection":88,'),
                               ('future', json.dumps(dict(ver=2, mood=60, energy=70,
                                                         affection=83, history=['keep'])) )]:
            with self.subTest(label=label):
                legacy=self.dir/(label+'-original.json')
                target=self.dir/(label+'-new.json')
                legacy.write_text(content,encoding='utf-8')
                original=legacy.read_bytes()
                paths=DataPaths(self.path,target,self.dir/'error.log','user',legacy_state=legacy)
                selected,notice=migrate_state(paths)
                state=PetState(str(selected),now=1000)
                state.add('menu',now=1000)
                state.save(force=True,now=1000)
                self.assertEqual(legacy.read_bytes(),original)
                self.assertIsNotNone(notice)

    def test_failed_state_migration_uses_original_instead_of_empty_new_save(self):
        legacy=self.dir/'old-state.json';target=self.dir/'state.json'
        self.write(legacy,dict(ver=1,mood=60,energy=70,affection=83))
        paths=DataPaths(self.path,target,self.dir/'error.log','user',legacy_state=legacy)
        with patch('core.config_store.atomic_write',side_effect=PermissionError('denied')):
            path,notice=migrate_state(paths)
        self.assertEqual(path,legacy)
        self.assertFalse(target.exists())

    def test_invalid_numeric_state_fields_recover_without_losing_valid_affection(self):
        for key in ('mood','energy','ts','last_interaction'):
            for value in (10**400, -(10**400), float('inf'), float('-inf'), float('nan')):
                with self.subTest(key=key,value=str(value)[:20]):
                    raw=dict(ver=1,mood=60,energy=70,affection=83,ts=1000,last_interaction=900)
                    raw[key]=value
                    self.write(self.path,raw)
                    state=PetState(str(self.path),now=1000)
                    self.assertEqual(state.affection,83)
                    self.assertTrue(all(math.isfinite(state.snapshot(1000)[name])
                                        for name in ('mood','energy','affection','ts','last_interaction')))
                    legacy=self.dir/'legacy-numeric.json'
                    self.write(legacy,raw)
                    original=legacy.read_bytes()
                    target=self.dir/'unused-target.json'
                    selected,notice=migrate_state(DataPaths(self.path,target,self.dir/'log','user',legacy_state=legacy))
                    self.assertEqual(selected,target)
                    self.assertIsNotNone(notice)
                    self.assertEqual(legacy.read_bytes(),original)

    def test_portable_user_and_development_paths_are_separate(self):
        app=self.dir/'app';app.mkdir()
        user=self.dir/'user'
        with patch.dict('os.environ',{},clear=True):
            paths=resolve_data_paths(app,app/'gugugaga.exe',True,user)
            self.assertEqual(paths.config.parent,user)
            (app/'portable.flag').touch()
            paths=resolve_data_paths(app,app/'gugugaga.exe',True,user)
            self.assertEqual(paths.config.parent,app)
            source=resolve_data_paths(app,user_root=user,writable=False)
            self.assertNotEqual(source.config.parent,user)
            self.assertEqual(source.legacy_config,app/'skel_config.json')

    def test_diagnostic_override_never_imports_private_mainline_data(self):
        isolated=self.dir/'isolated'
        with patch.dict('os.environ',{'GUGUGAGA_RUNTIME_DIR':str(isolated)}):
            paths=resolve_data_paths(self.dir,frozen=True,executable=self.dir/'app.exe')
        self.assertEqual(paths.config.parent,isolated)
        self.assertIsNone(paths.legacy_config)
        self.assertIsNone(paths.legacy_state)

    def test_placement_only_accepts_finite_bounded_coordinates(self):
        pos=dict(screen='test',x=.5,y=.9,grounded=True)
        self.assertTrue(self.store.save(dict(DEFAULTS,placement=pos)))
        self.assertEqual(self.store.load()['placement'],pos)
        self.write(self.path,dict(placement=dict(pos,x=float('nan'))))
        self.assertNotIn('placement',self.store.load())

    def test_diagnostic_rotation_is_bounded_and_does_not_include_settings(self):
        path=self.dir/'events.jsonl'
        for _ in range(12):
            self.assertTrue(log_diagnostic(path,'config_save_failed','readonly',max_bytes=1))
        self.assertEqual(len(list(self.dir.iterdir())),2)
        row=json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(set(row),{'time','pid','event','message'})
        with self.assertRaises(ValueError):
            log_diagnostic(path,'keystrokes','forbidden')


if __name__=='__main__':
    unittest.main(verbosity=2)
