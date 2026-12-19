"""C05. Synthetic entry, loop, every ending and exit for each independent card."""
import tempfile
from pathlib import Path
import unittest
from PIL import Image
from sequence_loading_check import D, make_pet, close_pet
from story_asset_check import EXPECTED
from story_player_check import story
from core.story_player import StoryAction, discover


class StorySuite(unittest.TestCase):
    def test_real_inventory_is_complete_or_explicitly_pending(self):
        pet = make_pet()
        self.addCleanup(close_pet,pet)
        declared = discover(pet.rig)
        for parent, endings in EXPECTED.items():
            name = 'story_'+parent
            if (Path(D.RIG_DIR)/'seq'/name).exists():
                self.assertIn(name,declared)
                self.assertEqual(set(declared[name].ranges), {'enter','loop','exit',*endings})
            else:
                self.assertNotIn(name,dict(pet.CONTINUOUS_PLAY_SEQS))
                print(name,'requires production footage')
        self.assertEqual(len(set(declared) | {'story_'+k for k in EXPECTED}),8)

    def test_every_transition_reachable_on_labeled_test_frames(self):
        for key,endings in EXPECTED.items():
            bundle = story(Path(self.enterContext(tempfile.TemporaryDirectory())),key)
            for ending in endings:
                with self.subTest(key=key,ending=ending):
                    preview = StoryAction(bundle,ending,preview=True)
                    for part in ('enter','loop','loop','loop',ending,'exit'):
                        start,end = bundle.ranges[part]
                        for frame in range(start,end):
                            self.assertEqual(preview.segment[0],part)
                            self.assertEqual(preview.sample()['__frame.idx'],frame)
                            self.assertEqual(preview.sample()['__frame.alpha'],1.)
                            preview.advance(.25)
                    preview.advance(.25)
                    self.assertTrue(preview.finished)

    def test_visual_study_only_when_requested_during_focus(self):
        p = make_pet()
        self.addCleanup(close_pet,p)
        p.show()
        p.timer.stop()
        b = story(Path(self.enterContext(tempfile.TemporaryDirectory())),'study')
        p.stories[b.name] = b
        p.rig.seqs[b.name] = [Image.new('RGBA',(40,40)) for _ in range(b.count)]
        p.cfg['auto_play'] = True
        p.focus.start('focus',1800)
        p._study_tick()
        self.assertIsNone(p.engine.action)
        p.cfg['visual_focus'] = True
        p._study_tick()
        a = p.engine.action
        self.assertEqual(a.bundle.key,'study')
        a.advance(120)
        p._guard_story()
        self.assertIs(p.engine.action,a)
        self.assertEqual(a.segment[0],'loop')
        p.focus.cancel()
        p._study_tick()
        a.advance(4)
        self.assertTrue(a.finished)
        self.assertEqual(a.ending,'stretch')


if __name__=='__main__':
    unittest.main(verbosity=2)
