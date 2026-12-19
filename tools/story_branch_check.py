"""Story decisions through actual Qt gestures, with deterministic local clips."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtCore import QPoint, QEvent
from PIL import Image
from sequence_loading_check import make_pet, close_pet, D
from story_player_check import story
from core.story_player import StoryAction
from slingshot_check import SlingshotEvents


class Branches(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bundle = story(root)
        self.pet = p = make_pet()
        self.addCleanup(close_pet,p)
        p.show()
        p.timer.stop()
        p.rig.seqs[self.bundle.name] = [Image.new('RGBA',(40,40)) for _ in range(self.bundle.count)]
        p.move(200,150)
        self.start = p.mapToGlobal(QPoint(120,100))
        self.stamp = 2500
        self.click = self.enterContext(patch.object(p,'_handle_click'))
        self.enterContext(patch.object(p,'_part_at',return_value='head'))

    def start_at(self, frame):
        action = StoryAction(self.bundle)
        self.pet.play(action,D.Priority.CLICK,force=True)
        self.pet.engine.step((4+frame)/4)
        return action

    def tap(self):
        SlingshotEvents.send(self,QEvent.MouseButtonPress)
        self.pet._guard_story()
        SlingshotEvents.send(self,QEvent.MouseButtonRelease)

    def test_boundary_clicks_only_consume_the_valid_window(self):
        for frame,consume in ((0,False),(1,True),(2,True),(3,False)):
            with self.subTest(frame=frame):
                action = self.start_at(frame)
                self.click.reset_mock()
                with patch.object(self.pet.state,'add') as add:
                    self.tap()
                    if consume:
                        add.assert_not_called()
                self.assertEqual(self.click.call_count, int(not consume))
                action.advance(12)
                self.assertEqual(action.ending,'hide' if consume else 'empty')

    def test_repeated_click_chooses_one_ending_and_cannot_farm_pats(self):
        action = self.start_at(1)
        self.tap()
        self.tap()
        self.click.assert_not_called()
        action.advance(.75)
        self.assertEqual(action.ending,'hide')
        self.assertEqual(action.segment[0],'hide')

    def test_drag_sling_and_stale_press_never_choose_hide(self):
        p = self.pet
        for kind in (QEvent.MouseButtonPress,QEvent.MouseButtonDblClick):
            a = self.start_at(1)
            SlingshotEvents.send(self,kind)
            SlingshotEvents.send(self,QEvent.MouseMove,QPoint(80,0))
            p._guard_story()
            SlingshotEvents.send(self,QEvent.MouseButtonRelease,QPoint(80,0))
            self.assertTrue(p._drag_motion.flying)
            self.assertIsNot(p.engine.action,a)
            p._cancel_drag_motion()
        self.start_at(1)
        SlingshotEvents.send(self,QEvent.MouseButtonPress)
        new = self.start_at(1)
        SlingshotEvents.send(self,QEvent.MouseButtonRelease)
        new.advance(8)
        self.assertEqual(new.ending,'empty')


class Decisions(unittest.TestCase):
    def test_fishing_boundaries_draw_once_and_allow_forced_previews(self):
        from unittest.mock import Mock
        import math
        bundle = story(Path(self.enterContext(tempfile.TemporaryDirectory())),'fishing')
        for value,end in [(0.,'fish'),(math.nextafter(.6,0),'fish'),(.6,'boot'),
                          (math.nextafter(.8,0),'boot'),(.8,'nothing'),
                          (math.nextafter(.9,0),'nothing'),(.9,'heart'),(.999,'heart')]:
            rng = Mock()
            rng.random.return_value = value
            clip = StoryAction(bundle,rng=rng)
            clip.advance(3.99)
            rng.random.assert_not_called()
            clip.advance(.02)
            self.assertEqual(clip.ending,end)
            clip.advance(3)
            rng.random.assert_called_once()
            preview = StoryAction(bundle,end,preview=True,rng=rng)
            preview.advance(7)
            self.assertEqual(preview.ending,end)
            rng.random.assert_called_once()

    def test_only_real_completed_snack_enables_one_permitted_followup(self):
        from core.story_player import StoryMemory
        memory = StoryMemory()
        bundle = story(Path(self.enterContext(tempfile.TemporaryDirectory())))
        names = ('wave','wipe_mouth','pat_belly')
        for preview in (False,True):
            action = StoryAction(bundle,preview=preview)
            action.advance(7 if preview else 1)
            memory.complete(action,0)
            self.assertFalse(memory.candidates(0,names))
        for stop in ('consume','expire','cancel'):
            clip = StoryAction(bundle)
            clip.advance(7)
            memory.complete(clip,0)
            self.assertEqual(memory.candidates(119.99,names[2:]),('pat_belly',))
            self.assertFalse(memory.candidates(119.99,['wave']))
            if stop=='consume':
                memory.consume()
                memory.complete(clip,0)
            if stop=='cancel':
                memory.clear()
            self.assertFalse(memory.candidates(120 if stop=='expire' else 119.99,names))


if __name__=='__main__':
    unittest.main(verbosity=2)
