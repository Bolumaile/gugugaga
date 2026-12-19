"""Exercise every story asset gate using small, deliberately invalid bundles."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from PIL import Image, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.story_catalog import CARDS, inspect_bundle
from tools.story_review import review_cuts

EXPECTED = {'snack':('empty','hide'),'fishing':('fish','boot','nothing','heart'),
            'reading':('close','upside_down'),'gaming':('win','lose'),
            'drawing':('picture','heart'),'music':('nod',),'study':('stretch',),'sleep':('wake',)}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture(root, key='snack'):
    folder = root/('story_'+key)
    folder.mkdir()
    source = root/'source.bin'
    source.write_bytes(b'original recording')
    anchor = root/'anchor.png'
    segments = ['enter','loop',*EXPECTED[key],'exit']
    count = len(segments)*4
    meta = dict(fps=4,count=count,box=[0,0,40,40],fit_box=[10,8,30,32])
    (folder/'meta.json').write_text(json.dumps(meta))
    for i in range(count):
        image = Image.new('RGBA',(40,40))
        ImageDraw.Draw(image).rectangle((10,8,29,31),(100+i,40,90,255))
        image.save(folder/f'f_{i:03d}.png')
    anchor.write_bytes((folder/'f_000.png').read_bytes())
    data = dict(key=key, ranges={part:[4*i,4*i+4] for i,part in enumerate(segments)},
                source=digest(source), anchor=digest(anchor), anchor_frame=0, fps=4,
                raw_margin=[.12]*4, keying={'method':'chroma'}, defects=[], reviewed=True,
                outputs={p.name:digest(p) for p in folder.iterdir()})
    if key=='snack':
        data['click'] = [1,3]
    return folder,source,anchor,data


class StoryAssets(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder,self.source,self.anchor,self.data = fixture(root)

    def inspect(self, packed=None):
        (self.folder/'story.json').write_text(json.dumps(self.data))
        return inspect_bundle(self.folder,self.source,self.anchor,packed=packed)

    def test_eight_cards_independent_inventory(self):
        self.assertEqual({k:card.endings for k,card in CARDS.items()},EXPECTED)
        self.assertTrue(all(not c.mirror and c.limit>0 and c.prop and c.fallback for c in CARDS.values()))
        self.assertEqual(self.inspect().ranges['loop'],(4,8))

    def review(self):
        paths = sorted(self.folder.glob('*.png'))
        return review_cuts('snack', paths, self.data['ranges'], self.data['click'])

    def test_review_reads_raw_margins_including_faint_edges_and_intermediate_frames(self):
        report = self.review()
        self.assertEqual(report['raw_margin'], [.25,.2,.25,.2])
        self.assertTrue(report['raw_safe'])
        self.assertEqual(len(report['seams']), 7)
        self.assertTrue(all(s['ok'] for s in report['seams']))
        # The frame is inside the loop, away from any cut. Even faint
        # transparency counts towards the 10% raw edge requirement.
        path = self.folder/'f_005.png'
        with Image.open(path) as image:
            changed = image.copy()
        changed.putpixel((4,4),(60,80,40,1))
        changed.save(path)
        self.assertTrue(self.review()['raw_safe'])
        changed.putpixel((4,3),(60,80,40,1))
        changed.save(path)
        report = self.review()
        self.assertFalse(report['raw_safe'])
        self.assertEqual(report['raw_margin'], [.1,.075,.25,.2])
        self.assertNotIn('reviewed', report)
        self.assertFalse((self.folder/'story.json').exists())

    def test_review_reports_both_sides_of_each_branch_and_rejects_invalid_cuts(self):
        path = self.folder/'f_012.png'
        with Image.open(path) as image:
            shifted = Image.new('RGBA',image.size)
            shifted.paste(image,(8,0))
        shifted.save(path)
        bad = [s['frames'] for s in self.review()['seams'] if not s['ok']]
        self.assertEqual(bad, [[7,12]])
        for replacement in ([3,6],[10,10],[13,45],[True,2],[-1,2],None):
            self.data['ranges']['hide'] = replacement
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                self.review()
        self.data['ranges'].pop('hide')
        with self.assertRaises(ValueError):
            self.review()
        self.data['ranges']['hide'] = [12,16]
        self.data['click'] = [2,5]
        with self.assertRaises(ValueError):
            self.review()

    def test_omitted_files_duplicate_index_and_packing(self):
        with self.assertRaises(ValueError):
            self.inspect(packed={self.folder/'meta.json'})
        dup = self.folder/'f_2.png'
        dup.write_bytes((self.folder/'f_002.png').read_bytes())
        with self.assertRaises(ValueError):
            self.inspect()
        dup.unlink()
        (self.folder/'f_013.png').unlink()
        with self.assertRaises(ValueError):
            self.inspect()

    def test_mutations_must_be_rejected(self):
        fields = {'anchor':'wrong','source':'wrong','reviewed':False,'raw_margin':[.10,.10,.10,.09],
                  'ranges':{k:v for k,v in self.data['ranges'].items() if k!='hide'},
                  'fps':24,'click':[1,8],'anchor_frame':77}
        for field,bad in fields.items():
            prior = self.data[field]
            self.data[field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.inspect()
            self.data[field] = prior

    def test_full_story_including_longest_exit_must_fit_time_limit(self):
        path = self.folder/'meta.json'
        meta = json.loads(path.read_text())
        # 3 loops fit within 36 s, but the full performance would last 48 s.
        meta['fps'] = self.data['fps'] = .5
        path.write_text(json.dumps(meta))
        self.data['outputs'][path.name] = digest(path)
        with self.assertRaises(ValueError):
            self.inspect()

    def test_bad_alpha_and_moved_seam_rejected_even_with_matching_hash(self):
        for n,im in [(6,Image.new('RGB',(40,40),'red')), (7,Image.new('RGBA',(40,40))),
                     (4,Image.new('RGBA',(40,40)))]:
            if n==4:
                ImageDraw.Draw(im).rectangle((16,8,35,31),'red')
            path = self.folder/f'f_{n:03d}.png'
            prior = path.read_bytes()
            im.save(path)
            self.data['outputs'][path.name]=digest(path)
            with self.subTest(n=n), self.assertRaises(ValueError):
                self.inspect()
            path.write_bytes(prior)
            self.data['outputs'][path.name]=digest(path)


if __name__ == '__main__':
    unittest.main(verbosity=2)
