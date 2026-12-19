"""Run labelled test clips through the real animation engine and host."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from sequence_loading_check import make_pet, close_pet, D, A
from story_asset_check import fixture
from core.story_catalog import inspect_bundle
from core.story_player import StoryAction


def story(root, key='snack'):
    import json
    folder,source,anchor,info = fixture(root,key)
    (folder/'story.json').write_text(json.dumps(info))
    return inspect_bundle(folder,source,anchor)


class StoryPlayer(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bundle = story(self.root)
        self.p = make_pet()
        self.addCleanup(close_pet,self.p)
        self.p.show()
        self.p.timer.stop()
        self.p.context_timer.stop()
        self.p.cfg.update(auto_play=True,continuous_play=True)
        self.p.rig.load_seq('wave')
        self.p.CONTINUOUS_PLAY_SEQS = (('wave',A.wave_video),)
        self.p.rig.seqs[self.bundle.name] = [Image.open(f).convert('RGBA')
            for f in sorted((self.root/self.bundle.name).glob('f_*.png'))]

    def launch(self,ending='empty'):
        act = StoryAction(self.bundle,ending)
        self.assertTrue(self.p.play(act,D.Priority.CLICK,force=True))
        return act

    def test_pixel_path_three_loops_no_idle_and_single_exit(self):
        p = self.p
        for ending,index in [('empty',8),('hide',12)]:
            action = self.launch(ending)
            expected = list(range(4))+list(range(4,8))*3+list(range(index,index+4))+list(range(16,20))
            seen = []
            for n in expected:
                p.engine.step(0)
                p._maybe_idle_play(.01)
                self.assertIs(p.engine.action,action)
                frame = p.engine.nested()['__frame']
                self.assertEqual(frame['seq'],action.name)
                self.assertEqual(frame.get('alpha',1),1)
                image = p.rig.seqs[action.name][int(frame['idx'])]
                seen.append(image.getpixel((15,15))[0]-100)
                p.engine.step(.25)
            self.assertEqual(seen,expected)
            p._maybe_idle_play(.01)
            self.assertEqual(p.engine.action.name,'wave')

    def test_failure_generation_and_user_interruption(self):
        p = self.p
        for phase in (.25,1.25,4.25,5.25):
            for reason in ('sleep','drag','hidden','generation','load','manual'):
                action = self.launch()
                p.engine.step(phase)
                if reason=='generation':
                    action.generation -= 1
                elif reason=='load':
                    p.rig.seqs[action.name] = None
                elif reason=='manual':
                    p.do_action(A.wave_video)
                elif reason=='hidden':
                    p.hide()
                    p.show()
                elif reason=='drag':
                    p.dragging = True
                else:
                    p.sleeping = True
                p._guard_story()
                self.assertIsNot(p.engine.action,action,reason)
                p.sleeping = p.dragging = False
                if reason=='load':
                    p.rig.seqs[action.name] = [Image.new('RGBA',(40,40)) for _ in range(20)]
                p._on_sequence_ready(action.name)
                self.assertIsNot(p.engine.action,action)
                p.engine.stop_action()

    def test_preview_independent_rng_pause_speed_and_run_id(self):
        first = self.launch()
        second = StoryAction(self.bundle,'hide',preview=True)
        self.assertNotEqual(first.run_id,second.run_id)
        self.assertIsNot(first.rng,second.rng)
        second.speed=.25
        second.advance(1/30)
        self.assertAlmostEqual(second.elapsed,1/120)
        self.assertEqual(first.elapsed,0)
        second.advance(200)
        self.assertTrue(second.finished)
        self.assertEqual(second.ending,'hide')
        self.assertIs(self.p.engine.action,first)


if __name__=='__main__':
    unittest.main(verbosity=2)
