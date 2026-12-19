"""Production episode contracts independent of the catalogue and import script."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt
from sequence_loading_check import D, make_pet, close_pet, spin
from core.story_catalog import inspect_bundle
from core.story_player import StoryAction
from core.sequence_catalog import SPECS
from core.rig import Rig
from mask_envelope import ALPHA_ON

ROOT = Path(D.RIG_DIR)
EXPECTED = {
    'story_snack': ('偷吃被发现', 'food', 285, ['empty', 'hide']),
    'story_fishing': ('钓到了什么', 'play', 440, ['fish', 'boot', 'nothing', 'heart']),
    'story_reading': ('看书', 'focus', 287, ['close', 'upside_down']),
    'story_gaming': ('玩游戏', 'play', 288, ['win', 'lose']),
    'story_drawing': ('画画', 'play', 279, ['picture', 'heart']),
    'story_music': ('听音乐', 'play', 192, ['nod']),
    'story_study': ('专注学习', 'focus', 240, ['stretch']),
    'story_sleep': ('铺好被子', 'bedtime', 288, ['wake']),
}


class StoryRelease(unittest.TestCase):
    def test_parent_menu_and_rotation(self):
        pet = make_pet()
        self.addCleanup(close_pet,pet)
        self.assertEqual(list(pet.stories),list(EXPECTED))
        parents = [(label, f().name) for label,f in pet.action_menu if isinstance(f(),StoryAction)]
        self.assertEqual(parents, [(v[0],name) for name,v in EXPECTED.items()])
        pool = [k for k,_ in pet.CONTINUOUS_PLAY_SEQS]
        self.assertEqual(len(set(pool)),77)
        self.assertEqual([key for key in pool if key.startswith('story_')],list(EXPECTED)[:6])
        for name,(_,category,count,branches) in EXPECTED.items():
            self.assertEqual(pet.stories[name].count,count)
            self.assertEqual(SPECS[name].category,category)
            self.assertEqual(set(pet.stories[name].ranges),{'enter','loop','exit',*branches})
        self.assertEqual(pet.stories['story_snack'].click,(18,51))

    def test_preview_choice_reaches_the_desktop(self):
        pet = make_pet()
        self.addCleanup(close_pet,pet)
        pet.show()
        panel = pet.open_controls('actions')
        for name,(_,_,_,branches) in EXPECTED.items():
            rows = [i for i in range(panel.action_list.count())
                    if panel.action_list.item(i).data(Qt.UserRole)==name]
            self.assertEqual(len(rows),1,name)
            panel.action_list.setCurrentRow(rows[0])
            self.assertEqual([panel.branch.itemData(i) for i in range(panel.branch.count())],
                             [None,*branches])
            for ending in branches:
                with self.subTest(name=name,ending=ending):
                    panel.branch.setCurrentIndex(panel.branch.findData(ending))
                    self.assertTrue(spin(lambda:panel.preview_action is not None and
                        panel.preview_action.name==name and panel.preview_action.requested==ending,seconds=5))
                    self.assertTrue(panel.preview_action.preview)
                    panel.play_desktop.click()
                    action = pet.engine.action
                    self.assertIsInstance(action,StoryAction)
                    self.assertFalse(action.preview)
                    self.assertIsNot(action,panel.preview_action)
                    self.assertEqual(action.requested,ending)
                    action.advance((action.end_at+.01)/action.fps)
                    self.assertEqual(action.segment[0],ending)
                    pet.dragging = True
                    pet._guard_story()
                    self.assertIsNone(pet.engine.action)
                    pet.dragging = False

    def test_real_snack_reveal_and_preload_during_ending_before_handoff(self):
        pet = make_pet()
        self.addCleanup(close_pet,pet)
        pet.show()
        pet.timer.stop()
        pet.cfg.update(auto_play=True,continuous_play=True)
        pool = dict(pet.CONTINUOUS_PLAY_SEQS)
        pet.CONTINUOUS_PLAY_SEQS = (('story_fishing',pool['story_fishing']),)
        self.assertEqual(len(pet.rig.load_seq('story_snack')),285)
        pet.do_action(pool['story_snack'])
        snack = pet.engine.action
        pet.engine.step(54/snack.fps)
        self.assertTrue(snack.reveal())
        pet.engine.step((snack.end_at-54+.01)/snack.fps)
        self.assertEqual(snack.segment[0],'hide')
        pet._continuous_play(.016)
        self.assertIs(pet.engine.action,snack)
        self.assertIn(pet._loader.status('story_fishing'),('loading','ready'))
        self.assertTrue(spin(lambda:pet._loader.status('story_fishing')=='ready',seconds=5))
        self.assertLessEqual(pet._loader.memory_snapshot()['total'],128*1024*1024)
        snack.elapsed = snack.duration-snack.FADE-.01
        pet._continuous_play(.016)
        self.assertEqual(pet.engine.action.name,'story_fishing')
        pet.engine.step(.016)
        self.assertEqual(pet.engine.nested()['__frame']['seq'],'story_fishing')

    def test_study_and_blanket_use_dedicated_modes(self):
        pet = make_pet()
        self.addCleanup(close_pet,pet)
        pet.show()
        pet.timer.stop()
        pet.cfg.update(auto_play=True,visual_focus=True,sleep_variant='blanket')
        pet.focus.start('focus',120)
        pet._study_tick()
        self.assertTrue(spin(lambda:pet._loader.status('story_study')=='ready',seconds=5))
        pet._study_tick()
        study = pet.engine.action
        self.assertEqual(study.name,'story_study')
        study.advance(55)
        self.assertEqual(study.segment[0],'loop')
        pet.focus.cancel()
        pet._study_tick()
        study.advance(6)
        self.assertEqual(study.ending,'stretch')
        pet._fall_asleep(True)
        self.assertTrue(spin(lambda:pet._loader.status('story_sleep')=='ready',seconds=5))
        pet._asleep_at -= 5
        pet._sleep_chain_step()
        sleepy = pet.engine.action
        self.assertEqual(sleepy.name,'story_sleep')
        sleepy.advance(45)
        self.assertEqual(sleepy.segment[0],'loop')
        pet.wake()
        sleepy.advance(4)
        self.assertEqual(sleepy.ending,'wake')

    def test_full_frames_masks_and_raw_rejections(self):
        from core.story_catalog import inspect_runtime_bundle
        rig = Rig(str(ROOT),work_h=180,lazy_seqs=True,runtime_mode=True)
        rig.fast_idle = False
        with Image.open(ROOT/'_mask_envelope.png') as image:
            mask = np.asarray(image.convert('L'))>0
        self.assertEqual(mask.shape,(248,248))
        inspected = 0
        for name,(_,_,count,branches) in EXPECTED.items():
            path = ROOT/'seq'/name
            with self.assertRaisesRegex(ValueError,'Raw margin'):
                inspect_bundle(path)
            bundle = inspect_runtime_bundle(path)
            self.assertEqual(bundle.count,count)
            self.assertEqual(len(rig.load_seq(name)),count)
            meta = rig._seq_meta[name]
            self.assertEqual(meta['pos'],tuple(meta['box'][:2]))
            self.assertEqual(meta['disp'],tuple(meta['box'][2:]))
            for i in range(count):
                frame = rig.render({'__frame':dict(seq=name,idx=float(i),only=1.,alpha=1.,wrap=0.)})
                fg = np.asarray(frame)[...,3]>ALPHA_ON
                self.assertTrue(fg.any(),(name,i))
                self.assertFalse((fg&~mask).any(),(name,i))
                self.assertFalse(fg[[0,-1]].any() or fg[:,[0,-1]].any(),(name,i))
                inspected += 1
            for ending in branches:
                clip = StoryAction(bundle,ending,preview=True)
                expected = [i for part in ['enter','loop','loop','loop',ending,'exit']
                            for i in range(*bundle.ranges[part])]
                for j,i in enumerate(expected):
                    clip.advance((1 if j else .01)/clip.fps)
                    self.assertEqual(int(clip.sample()['__frame.idx']),i)
                    self.assertEqual(clip.sample()['__frame.alpha'],1.)
                clip.advance(1/clip.fps+clip.FADE)
                self.assertTrue(clip.finished)
            rig.seqs[name] = None
        self.assertEqual(inspected,2299)

    def test_review_does_not_transfer_to_changed_files(self):
        from core.story_catalog import inspect_runtime_bundle
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        folder = root/'story_music'
        shutil.copytree(ROOT/'seq'/folder.name,folder,ignore=shutil.ignore_patterns('_frames*'))
        manifest = folder/'story.json'
        data = json.loads(manifest.read_text('utf-8'))
        data['raw_margin'] = [.12]*4
        manifest.write_text(json.dumps(data),encoding='utf-8')
        with self.assertRaises(ValueError):
            inspect_runtime_bundle(folder)
        shutil.copyfile(ROOT/'seq'/folder.name/'story.json',manifest)
        shutil.copyfile(folder/'f_000.png',folder/'f_010.png')
        with self.assertRaises(ValueError):
            inspect_runtime_bundle(folder)


if __name__=='__main__':
    unittest.main(verbosity=2)
