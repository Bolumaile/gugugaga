"""Known-alpha safety fixtures and isolated legacy acceptance self-tests."""
import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent


class AlphaContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='animation-alpha-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def command(self, script, *args):
        return subprocess.run([sys.executable, str(ROOT/'tools'/script), *map(str, args)],
                              capture_output=True, text=True, encoding='utf-8', timeout=30,
                              env=dict(os.environ, PYTHONIOENCODING='utf-8'))

    def inspect_fixture(self, edge):
        raw = self.root/('edge' if edge else 'safe')
        raw.mkdir()
        for n in range(3):
            image = Image.new('RGBA', (100, 100))
            ImageDraw.Draw(image).rectangle((35, 20, 64, 79), fill=(255, 255, 255, 255))
            image.putpixel((0 if edge else 80, 30), (255, 255, 255, 1))
            image.save(raw/f'f_{n:02}.png')
        sequence = raw.parent/(raw.name+'-seq')
        result = self.command('vid_to_seq.py', raw, 'alpha_probe', '--mode', 'rgba',
                              '--start', '1', '--end', '3', '--fit-frame', '1', '--output', sequence)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        report = raw.parent/(raw.name+'-report.json')
        result = self.command('animation_inspect.py', '--raw', raw, '--sequence', sequence,
                              '--output', report)
        self.assertTrue(report.exists(), result.stdout+result.stderr)
        return result, json.loads(report.read_text(encoding='utf-8'))

    def test_alpha_one_noise_at_edge_cannot_be_hidden_by_silhouette_threshold(self):
        good, safe = self.inspect_fixture(False)
        bad, edge = self.inspect_fixture(True)
        self.assertEqual(good.returncode, 0, good.stdout+good.stderr)
        self.assertNotEqual(bad.returncode, 0)
        self.assertTrue(safe['raw_visible']['safe'])
        self.assertFalse(edge['raw_visible']['safe'])
        self.assertEqual(edge['raw_visible']['margins']['left'], 0)
        self.assertEqual(edge['raw_visible']['threshold'], 0)
        self.assertEqual(edge['standing']['threshold'], 40)
        self.assertEqual(safe['acceptance'], 'pending_manual')

    def test_recropped_sequence_cannot_silently_drop_faint_effects(self):
        good, _ = self.inspect_fixture(False)
        self.assertEqual(good.returncode, 0)
        sequence = self.root/'safe-seq'
        # Reproduce a downstream cleaner that crops at alpha > 40. It keeps
        # the opaque body and discards an alpha=1 effect inside the safe zone.
        for path in sequence.glob('*.png'):
            with Image.open(path) as image:
                cropped = image.crop((0, 0, 30, 60))
            cropped.save(path)
        meta = json.loads((sequence/'meta.json').read_text(encoding='utf-8'))
        meta['box'] = [0, 0, 30, 60]
        meta['src_box'] = [35, 20, 30, 60]
        (sequence/'meta.json').write_text(json.dumps(meta), encoding='utf-8')
        provenance = json.loads((sequence/'provenance.json').read_text(encoding='utf-8'))
        for name in provenance['outputs']:
            provenance['outputs'][name] = hashlib.sha256((sequence/name).read_bytes()).hexdigest()
        (sequence/'provenance.json').write_text(json.dumps(provenance), encoding='utf-8')
        report = self.root/'lost-effect.json'
        result = self.command('animation_inspect.py', '--raw', self.root/'safe',
                              '--sequence', sequence, '--output', report)
        self.assertNotEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertFalse(json.loads(report.read_text(encoding='utf-8'))['transparency']['pixel_preserved'])

    def test_original_acceptance_selftests_in_isolated_workspace(self):
        import seq_accept_check
        import seq_frame_check
        isolated = (self.root/'legacy').resolve()
        self.assertTrue(isolated.is_relative_to(self.root.resolve()))
        old_root = seq_accept_check.ROOT
        try:
            # The legacy selftest owns and removes tools/_scratch/_accept_selftest
            # under ROOT. Relocate that entire workspace, not its gate logic.
            seq_accept_check.ROOT = str(isolated)
            self.assertTrue(seq_accept_check.selftest())
            self.assertEqual(seq_frame_check.selftest(), 0)
        finally:
            seq_accept_check.ROOT = old_root

    def test_runtime_crop_and_reference_metadata_must_match_visible_frames(self):
        good,_=self.inspect_fixture(False)
        self.assertEqual(good.returncode,0)
        sequence=self.root/'safe-seq'
        original=json.loads((sequence/'meta.json').read_text(encoding='utf-8'))
        cases=[('body-crop','box',[0,0,10,60]),
               ('faint-crop','box',[0,0,30,60]),
               ('huge-fit','fit_box',[0,0,3000,6000]),
               ('wrong-fit','fit_box',[0,0,20,50]),
               ('missing-reference','fit_frame',999),
               ('boolean-reference','fit_frame',True),
               ('fraction-reference','fit_frame',1.5)]
        for label,key,value in cases:
            with self.subTest(label=label):
                meta=dict(original);meta[key]=value
                (sequence/'meta.json').write_text(json.dumps(meta),encoding='utf-8')
                provenance=json.loads((sequence/'provenance.json').read_text(encoding='utf-8'))
                provenance['outputs']['meta.json']=hashlib.sha256((sequence/'meta.json').read_bytes()).hexdigest()
                (sequence/'provenance.json').write_text(json.dumps(provenance),encoding='utf-8')
                report=self.root/(label+'.json')
                result=self.command('animation_inspect.py','--raw',self.root/'safe',
                                    '--sequence',sequence,'--output',report)
                self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertTrue(report.exists(),result.stdout+result.stderr)
                self.assertFalse(json.loads(report.read_text(encoding='utf-8'))['automatic_pass'])

    def test_malformed_provenance_returns_machine_readable_failure(self):
        good,_=self.inspect_fixture(False)
        self.assertEqual(good.returncode,0)
        sequence=self.root/'safe-seq'
        path=sequence/'provenance.json'
        provenance=json.loads(path.read_text(encoding='utf-8'))
        provenance['outputs']=[]
        path.write_text(json.dumps(provenance),encoding='utf-8')
        report=self.root/'malformed.json'
        result=self.command('animation_inspect.py','--raw',self.root/'safe',
                            '--sequence',sequence,'--output',report)
        self.assertNotEqual(result.returncode,0)
        self.assertTrue(report.exists(),result.stderr)
        self.assertEqual(json.loads(report.read_text(encoding='utf-8'))['acceptance'],'rejected_input')

    def test_offset_runtime_crop_cannot_silently_shift_the_character_anchor(self):
        good,_=self.inspect_fixture(False)
        self.assertEqual(good.returncode,0)
        sequence=self.root/'safe-seq'
        for path in sequence.glob('*.png'):
            with Image.open(path) as original:
                padded=Image.new('RGBA',(original.width+10,original.height))
                padded.paste(original,(10,0))
            padded.save(path)
        meta=json.loads((sequence/'meta.json').read_text(encoding='utf-8'))
        meta['src_box'][0]-=10
        meta['src_box'][2]+=10
        meta['box'][0]=10
        meta['fit_box'][0]+=10
        meta['fit_box'][2]+=10
        (sequence/'meta.json').write_text(json.dumps(meta),encoding='utf-8')
        provenance=json.loads((sequence/'provenance.json').read_text(encoding='utf-8'))
        provenance['outputs']={name:hashlib.sha256((sequence/name).read_bytes()).hexdigest()
                               for name in provenance['outputs']}
        (sequence/'provenance.json').write_text(json.dumps(provenance),encoding='utf-8')
        report=self.root/'offset.json'
        result=self.command('animation_inspect.py','--raw',self.root/'safe',
                            '--sequence',sequence,'--output',report)
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertFalse(json.loads(report.read_text(encoding='utf-8'))['automatic_pass'])

    def test_changed_source_and_output_are_rejected_and_reports_are_not_overwritten(self):
        result, _ = self.inspect_fixture(False)
        self.assertEqual(result.returncode, 0)
        sequence, raw = self.root/'safe-seq', self.root/'safe'
        existing = self.root/'safe-report.json'
        before = existing.read_bytes()
        result = self.command('animation_inspect.py', '--raw', raw, '--sequence', sequence,
                              '--output', existing)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(existing.read_bytes(), before)
        for label, path in [('source', raw/'f_00.png'), ('output', sequence/'f_00.png')]:
            with self.subTest(label=label):
                original = path.read_bytes()
                try:
                    with Image.open(path) as image:
                        altered = image.convert('RGBA')
                    altered.putpixel((0, 0), (1, 2, 3, 4))
                    altered.save(path)
                    report = self.root/(label+'-changed.json')
                    result = self.command('animation_inspect.py', '--raw', raw, '--sequence', sequence,
                                          '--output', report)
                    self.assertNotEqual(result.returncode, 0)
                    data = json.loads(report.read_text(encoding='utf-8'))
                    self.assertEqual(data['acceptance'], 'rejected_input')
                    self.assertIn('identity changed', data['error'])
                finally:
                    path.write_bytes(original)


if __name__ == '__main__':
    unittest.main()
