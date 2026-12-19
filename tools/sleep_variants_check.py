"""Sleep variants use a single asset, resume on the same loop and wake once."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from sequence_loading_check import make_pet, close_pet, D
from story_player_check import story


class Variants(unittest.TestCase):
    def setUp(self):
        self.pet = p = make_pet()
        self.addCleanup(close_pet,p)
        self.bundle = b = story(Path(self.enterContext(tempfile.TemporaryDirectory())),'sleep')
        p.stories[b.name] = b
        p.rig._seq_meta[b.name] = dict(store=(40,40),disp=(40,40),pos=(90,90),count=b.count)
        p.rig.seqs[b.name] = [Image.new('RGBA',(40,40),(75+i,40,90,255)) for i in range(b.count)]
        p.cfg.update(auto_play=True, sleep_variant='blanket', bubble=True)
        p.show()
        p.timer.stop()
        self.now = 0.
        p.context.clock = lambda:self.now
        self.say = self.enterContext(patch.object(p,'say'))
        self.enterContext(patch.object(D,'is_fullscreen_video',return_value=False))

    def sleep(self):
        p = self.pet
        p._fall_asleep(True)
        p._asleep_at -= 4
        p._sleep_chain_step()
        self.assertIs(p.engine.action,p._sleep_story)
        self.assertIsNotNone(p._sleep_story)
        return p._sleep_story

    def test_resume_loop_and_single_wake_no_old_pose(self):
        p = self.pet
        clip = self.sleep()
        clip.advance(4)
        p._guard_story()
        self.assertEqual(clip.segment[0],'loop')
        p.hide()
        p.show()
        p.timer.stop()
        p._sleep_chain_step()
        resumed = p.engine.action
        self.assertIsNotNone(resumed)
        self.assertEqual(resumed.segment[0],'loop')
        self.assertEqual(p._frame.pixelColor(100,100).red(),79)
        self.assertEqual(resumed.name,clip.name)
        p.wake()
        p.wake()
        resumed.advance(1.1)
        self.assertEqual(resumed.ending,'wake')
        self.assertFalse(p.engine.hold)
        p.dragging = True
        p._guard_story()
        self.assertIsNone(p.engine.action)

    def test_missing_variant_returns_to_original_chain(self):
        p = self.pet
        p.stories.clear()
        p.rig.load_seq('sleep_down')
        p.rig.load_seq('doze_loop')
        p._fall_asleep(True)
        p._asleep_at -= 5
        p._sleep_chain_step()
        self.assertEqual(p.engine.action.name,'sleep_down')
        self.assertIsNone(p._sleep_story)

    def test_dream_words_default_off_quiet_cooldown_and_forced_sleep(self):
        p = self.pet
        self.sleep()
        self.say.reset_mock()
        self.now = 5000.
        p._sleep_chain_step()
        self.say.assert_not_called()
        p.cfg['dream_words'] = True
        p.focus.start('focus',120)
        p._sleep_chain_step()
        p.focus.cancel()
        p._quiet = True
        p._sleep_chain_step()
        self.say.assert_not_called()
        p._quiet = False
        for _ in range(10):
            p._sleep_chain_step()
        self.say.assert_called_once()
        p._maybe_wake()
        self.assertTrue(p.sleeping)
        p.wake()
        self.assertFalse(p.sleeping)


if __name__=='__main__':
    unittest.main(verbosity=2)
