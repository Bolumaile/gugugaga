"""Offline conversion contracts, exercised through the real CLI and PNG files."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent


class PipelineContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='animation-pipeline-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root/'raw'
        self.source.mkdir()
        self.output = self.root/'trial'
        for n in range(3):
            image = Image.new('RGB', (100, 100), (0, 255, 0))
            ImageDraw.Draw(image).rectangle((35, 20, 64, 79), fill=(240, 240, 240))
            image.save(self.source/f'f_{n:02}.png')

    def convert(self, *extra):
        return subprocess.run(
            [sys.executable, str(ROOT/'tools/vid_to_seq.py'), str(self.source),
             'offline_probe', '--start', '1', '--end', '3', '--mode', 'chroma',
             '--chroma', '0,255,0', '--no-floor', '--output', str(self.output), *extra],
            capture_output=True, text=True, encoding='utf-8', timeout=30,
            env=dict(os.environ, PYTHONIOENCODING='utf-8'))

    def test_explicit_trial_output_and_refuse_existing_batch(self):
        result = self.convert('--fit-frame', '1')
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        meta = json.loads((self.output/'meta.json').read_text(encoding='utf-8'))
        self.assertEqual(meta['count'], 3)
        self.assertEqual(meta['fps'], 24)
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        retry = self.convert()
        self.assertNotEqual(retry.returncode, 0)
        self.assertIn('exists', retry.stdout+retry.stderr)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})

    def test_invalid_parameters_fail_before_creating_output(self):
        for args in [('--fps', '0'), ('--fps', 'nan'), ('--fps', 'inf'),
                     ('--start', '0'), ('--end', '99'), ('--end', '1'),
                     ('--fit-frame', '0'), ('--fit-frame', '4'),
                     ('--alpha', '-1'), ('--bg-ring', '0'),
                     ('--chroma', '1,2'), ('--watermark', '1,2,0,5')]:
            with self.subTest(args=args):
                self.output = self.root/('bad-'+'-'.join(args).replace(',', '_'))
                result = self.convert(*args)
                self.assertNotEqual(result.returncode, 0, result.stdout+result.stderr)
                self.assertFalse(self.output.exists(), result.stdout+result.stderr)

    def test_bad_source_is_rejected_before_output(self):
        for problem in ('size', 'gap', 'corrupt'):
            with self.subTest(problem=problem):
                frame = self.source/'f_01.png'
                original = frame.read_bytes()
                self.output = self.root/problem
                if problem == 'size':
                    larger = Image.new('RGB', (120, 100), (0, 255, 0))
                    ImageDraw.Draw(larger).rectangle((35, 20, 64, 79), fill=(240, 240, 240))
                    larger.save(frame)
                elif problem == 'gap':
                    frame.rename(self.source/'f_04.png')
                else:
                    frame.write_bytes(b'broken PNG')
                try:
                    result = self.convert()
                    self.assertNotEqual(result.returncode, 0, result.stdout+result.stderr)
                    self.assertFalse(self.output.exists())
                finally:
                    if problem == 'gap':
                        (self.source/'f_04.png').rename(frame)
                    frame.write_bytes(original)

    def test_disk_failure_never_publishes_a_partial_batch_and_retry_recovers(self):
        import vid_to_seq
        save = Image.Image.save

        def disk_full(image, filename, *args, **kwargs):
            if Path(filename).name == 'f_01.png':
                raise OSError('simulated disk full')
            return save(image, filename, *args, **kwargs)

        argv = ['vid_to_seq', str(self.source), 'offline_probe', '--start', '1',
                '--end', '3', '--mode', 'chroma', '--chroma', '0,255,0',
                '--no-floor', '--output', str(self.output)]
        with patch.object(sys, 'argv', argv), patch.object(Image.Image, 'save', disk_full):
            self.assertNotEqual(vid_to_seq.main(), 0)
        self.assertFalse(self.output.exists())
        failed = list(self.root.glob('.trial.*.incomplete'))
        self.assertEqual(len(failed), 1)
        self.assertFalse((failed[0]/'meta.json').exists())
        self.assertTrue((failed[0]/'f_00.png').exists())
        result = self.convert()
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertTrue(failed[0].exists(), 'failed evidence must be retained')

    def test_rgba_gradient_uses_one_canvas_and_loads_in_real_rig(self):
        for n in range(3):
            image = Image.new('RGBA', (100, 100))
            ImageDraw.Draw(image).rectangle((35, 20, 64, 79), fill=(255, 255, 255, 255))
            if n == 1:
                for y, alpha in enumerate((1, 8, 16, 40, 128, 254)):
                    image.putpixel((80, 40+y), (20, 100, 200, alpha))
            image.save(self.source/f'f_{n:02}.png')
        result = self.convert('--mode', 'rgba', '--fit-frame', '1')
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        meta = json.loads((self.output/'meta.json').read_text(encoding='utf-8'))
        self.assertEqual(meta['src_box'], [35, 20, 46, 60])
        self.assertEqual(meta['fit_box'], [0, 0, 30, 60])
        for n in range(3):
            with Image.open(self.output/f'f_{n:02}.png') as frame:
                self.assertEqual(frame.size, (46, 60))
                self.assertEqual(frame.getpixel((15, 30)), (255, 255, 255, 255))
                if n == 1:
                    for y, alpha in enumerate((1, 8, 16, 40, 128, 254)):
                        self.assertEqual(frame.getpixel((45, 20+y)), (20, 100, 200, alpha))
        sys.path.insert(0, str(ROOT))
        from core.rig import Rig
        from core.sequence_catalog import validate_metadata
        validate_metadata(self.output, deep=True)
        rigdir = self.root/'rig'
        rigdir.mkdir()
        for path in (ROOT/'rig').iterdir():
            if path.is_file() and path.suffix in ('.png', '.json'):
                shutil.copy2(path, rigdir/path.name)
        shutil.copytree(self.output, rigdir/'seq/offline_probe')
        rig = Rig(str(rigdir), work_h=60, lazy_seqs=True)
        frames = rig.load_seq('offline_probe')
        self.assertIsNotNone(frames)
        self.assertEqual(len(frames), 3)
        self.assertTrue(any(frames[1].getchannel('A').histogram()[1:255]))

    def test_provenance_binds_inputs_parameters_and_outputs_without_absolute_paths(self):
        reference = self.source/'f_00.png'
        prompt = self.root/'prompt.txt'
        prompt.write_text('Own offline fixture', encoding='utf-8')
        video = self.root/'source.mp4'
        video.write_bytes(b'provenance-only video fixture; not decoded')
        result = self.convert('--reference', str(reference), '--prompt-file', str(prompt),
                              '--source-video', str(video))
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        text = (self.output/'provenance.json').read_text(encoding='utf-8')
        self.assertNotIn(str(self.root).replace('\\', '/'), text.replace('\\\\', '/'))
        report = json.loads(text)
        self.assertEqual(report['action'], 'offline_probe')
        self.assertEqual(report['parameters']['start'], 1)
        self.assertEqual(report['parameters']['end'], 3)
        self.assertEqual(report['parameters']['mode'], 'chroma')
        for key, path in [('reference', reference), ('prompt', prompt), ('source_video', video)]:
            self.assertEqual(report[key]['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
        for name, digest in report['outputs'].items():
            self.assertEqual(hashlib.sha256((self.output/name).read_bytes()).hexdigest(), digest)
        self.assertEqual(report['acceptance'], 'pending')
        meta = json.loads((self.output/'meta.json').read_text(encoding='utf-8'))
        self.assertFalse(Path(meta['src']).is_absolute())

    def test_conversion_cannot_write_directly_into_runtime_assets(self):
        import vid_to_seq
        # Point the public CLI at an isolated project root, so even the failing
        # implementation cannot create a real runtime sequence.
        project = self.root/'project'
        destination = project/'rig/seq/offline_probe'
        argv = ['vid_to_seq', str(self.source), 'offline_probe', '--start', '1',
                '--end', '3', '--mode', 'chroma', '--chroma', '0,255,0',
                '--no-floor', '--output', str(destination)]
        with patch.object(vid_to_seq, 'ROOT', str(project)), patch.object(sys, 'argv', argv):
            try:
                code = vid_to_seq.main()
            except SystemExit as exc:
                code = exc.code
        self.assertNotEqual(code, 0)
        self.assertFalse(destination.exists())

    def test_rgba_mode_rejects_rgb_input_and_conflicting_processing_flags(self):
        no_alpha = self.convert('--mode', 'rgba')
        self.assertNotEqual(no_alpha.returncode, 0)
        self.assertIn('existing alpha', no_alpha.stdout+no_alpha.stderr)
        self.assertFalse(self.output.exists())
        for path in self.source.glob('*.png'):
            with Image.open(path) as image:
                rgba = image.convert('RGBA')
            rgba.save(path)
        for index, flags in enumerate([('--auto-bg',), ('--watermark', '1,1,5,5')]):
            with self.subTest(flags=flags):
                self.output = self.root/f'conflict-{index}'
                result = self.convert('--mode', 'rgba', *flags)
                self.assertNotEqual(result.returncode, 0, result.stdout+result.stderr)
                self.assertFalse(self.output.exists())

    def test_numbered_input_without_underscore_is_sorted_numerically(self):
        for old, new in [('f_00.png', 'frame10.png'), ('f_01.png', 'frame8.png'),
                         ('f_02.png', 'frame9.png')]:
            (self.source/old).rename(self.source/new)
        result = self.convert()
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        provenance = json.loads((self.output/'provenance.json').read_text(encoding='utf-8'))
        self.assertEqual([p['name'] for p in provenance['frames']],
                         ['frame8.png', 'frame9.png', 'frame10.png'])


if __name__ == '__main__':
    unittest.main()
