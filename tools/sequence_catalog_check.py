import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from PIL import Image
from core.sequence_catalog import SPECS,frame_files,menu_groups,runtime_sequence_files,scan_sequences,sequence_fps
from core import actions_skel as A
from core.rig import Rig
from core.anim_skel import IdleDrive, SkelEngine

PARENTS = {'story_snack','story_fishing','story_reading','story_gaming',
           'story_drawing','story_music','story_study','story_sleep'}

BATCH4_NAMES = {
    'cream_secret',
    'endless_noodle',
    'big_rice_ball',
    'donut_spot',
    'eraser_line',
    'tiny_shop',
    'upside_book',
    'measure_today',
    'tiny_conductor',
    'rest_before_trip',
    'light_weight',
    'crumb_detective',
    'seat_for_you',
    'icecream_offer',
    'bad_mood_bin',
    'quiet_applause',
    'ladybug_guest',
    'leaf_fan',
    'snail_patience',
    'precious_pebble',
    'self_comfort',
    'worry_drawer',
    'tomorrow_candy',
    'dream_blanket',
}

BATCH3_NAMES = {
    'draw_heart','share_cookie','stretch_cheese','sour_orange','hot_bun','last_popcorn',
    'cotton_kiss','perfect_pudding','pancake_flip','crooked_bow','paint_accident',
    'heavy_pumpkin','not_scared','almost_magic','extra_drink','borrow_courage',
    'hidden_bouquet','stamp_today','pillow_check','bottle_wish','shadow_friend',
    'bubble_mirror','shell_secret','crooked_tower','plane_returns','tiny_balloon',
}


class CatalogChecks(unittest.TestCase):
    def setUp(self):
        self.base=ROOT/'tools/_scratch/catalog-check'
        self.base.mkdir(parents=True,exist_ok=True)
        self.root=Path(tempfile.mkdtemp(dir=self.base))
        self.addCleanup(self.cleanup)

    def cleanup(self):
        assert self.root.resolve().is_relative_to(self.base.resolve())
        shutil.rmtree(self.root)

    def sequence(self,name,meta=None,corrupt=False):
        d=self.root/'seq'/name
        d.mkdir(parents=True,exist_ok=True)
        if corrupt:
            (d/'f_0.png').write_bytes(b'bad PNG')
        else:
            Image.new('RGBA',(10,10),(200,100,20,255)).save(d/'f_0.png')
        (d/'meta.json').write_text(json.dumps(meta or dict(box=[0,0,10,10],count=1,fps=6)))
        return d

    def test_actual_catalog_all_metadata_and_images_validate(self):
        entries,errors=scan_sequences(ROOT/'rig',deep=True)
        self.assertEqual(errors,{})
        self.assertEqual(set(entries),set(SPECS))
        self.assertEqual(set(entries), {
            'wave', 'sit_down', 'hop', 'drag_held', 'patpat', 'shy_peek',
            'tumble', 'walk_left', 'typing_still', 'peek', 'yawn',
            'sleep_down', 'doze_loop', 'expr_demo',
            'stretch', 'drink_water', 'blow_bubbles',
            'scarf_nuzzle', 'march_in_place', 'watch_paper_plane',
            'practice_fierce', 'self_award', 'keep_cloud', 'sneak_cake',
            'wait_bloom', 'treasure_paper', 'rehearse_hello', 'timely_rain',
        } | BATCH3_NAMES | BATCH4_NAMES | PARENTS)
        for name, count in [('stretch', 31), ('drink_water', 61), ('blow_bubbles', 61)]:
            meta, frames = entries[name]
            self.assertEqual((meta['fps'], len(frames)), (6, count))
            self.assertEqual(SPECS[name].state, 'experimental')
            self.assertEqual(SPECS[name].roles,
                             ('menu',) if name == 'blow_bubbles' else ('menu', 'auto'))

    def test_runtime_menu_factories_and_auto_pool_reference_registered_assets(self):
        for label,factory in A.MENU_LIVE:
            action=factory()
            if hasattr(action,'count'):
                self.assertIn(action.name,SPECS,label)
                self.assertGreater(action.count,0)
        for name in ('wave','sit_down'):
            self.assertEqual(SPECS[name].state,'accepted')
            self.assertIn('auto',SPECS[name].roles)

    def test_experimental_rows_are_kept_but_separated(self):
        regular,experimental=menu_groups(A.MENU_LIVE)
        self.assertEqual({f().name for _,f in experimental},
                         {'tumble','walk_left','stretch','drink_water','blow_bubbles',
                          'scarf_nuzzle','march_in_place','watch_paper_plane',
                          'practice_fierce','self_award','keep_cloud','sneak_cake',
                          'wait_bloom','treasure_paper','rehearse_hello','timely_rain'} | BATCH3_NAMES | BATCH4_NAMES)
        self.assertNotIn('tumble',{f().name for _,f in regular})
        self.assertEqual(len(regular)+len(experimental),len(A.MENU_LIVE))

    def test_invalid_optional_metadata_is_isolated(self):
        self.sequence('good')
        self.sequence('bad',dict(box=[0,0,-1,10],count=1,fps=6))
        entries,errors=scan_sequences(self.root)
        self.assertIn('good',entries)
        self.assertIn('bad',errors)

    def test_deep_scan_reads_late_original_frames_even_with_cache_present(self):
        for i in range(12):
            name = f'walk_{i:02d}'
            self.sequence(name, dict(box=[0,0,10,10], count=3, fps=6))
            path = self.root/'seq'/name
            for n in (1, 2):
                shutil.copyfile(path/'f_0.png', path/f'f_{n}.png')
            (path/'_frames.zip').write_bytes(b'unrelated')
        for name in ('walk_01', 'walk_10'):
            (self.root/'seq'/name/'f_2.png').write_bytes(b'truncated')
        entries, errors = scan_sequences(self.root, deep=True)
        self.assertEqual(list(errors), ['walk_01','walk_10'])
        self.assertEqual(list(entries), [f'walk_{i:02d}' for i in range(12) if i not in (1,10)])
        self.assertTrue(all(len(files) == 3 for _,files in entries.values()))

    def test_bad_count_or_nan_fps_cannot_be_accepted(self):
        for meta in [dict(box=[0,0,10,10],count=2,fps=6),
                     dict(box=[0,0,10,10],count=1,fps=float('nan'))]:
            self.sequence('bad',meta)
            self.assertIn('bad',scan_sequences(self.root)[1])

    def test_canvas_anchors_require_a_reference_and_an_explicit_space(self):
        common = dict(box=[1,1,8,8],count=1,fps=10)
        self.sequence('no_reference',dict(common,fit_space='canvas'))
        self.sequence('unknown_space',dict(common,fit_space='typo',fit_box=[2,2,8,8]))
        self.sequence('valid_canvas',dict(common,fit_space='canvas',fit_box=[2,2,8,8]))
        entries,errors = scan_sequences(self.root,deep=True)
        self.assertEqual(set(errors),{'no_reference','unknown_space'})
        self.assertEqual(set(entries),{'valid_canvas'})

    def test_frames_sort_numerically_and_duplicate_index_is_rejected(self):
        d=self.sequence('order')
        (d/'f_10.png').touch();(d/'f_2.png').touch()
        self.assertEqual([p.name for p in frame_files(d)],['f_0.png','f_2.png','f_10.png'])
        (d/'f_00.png').touch()
        with self.assertRaises(ValueError):
            frame_files(d)

    def test_fps_defaults_read_metadata_and_explicit_override_is_kept(self):
        with patch.object(A,'sequence_fps',return_value=12):
            self.assertEqual(A.wave_video().fps,12)
            self.assertEqual(A.wave_video(fps=24).fps,24)
        self.sequence('rate',dict(box=[0,0,10,10],count=1,fps=7))
        self.assertEqual(sequence_fps('rate',24,self.root),7)

    def test_corrupt_optional_png_is_reported_without_crashing_other_rendering(self):
        for p in (ROOT/'rig').iterdir():
            if p.is_file() and p.suffix in ('.png','.json'):
                shutil.copy2(p,self.root/p.name)
        self.sequence('broken',corrupt=True)
        rig=Rig(str(self.root),work_h=180,lazy_seqs=True)
        self.assertIsNone(rig.load_seq('broken'))
        self.assertIn('broken',rig._seq_errors)
        engine=SkelEngine(IdleDrive(H=180,seed=1))
        engine.step(0)
        pose=engine.nested()
        idle=rig.render(pose)
        self.assertEqual(idle.size,(rig.canvas_w,rig.canvas_h))
        with patch('core.rig.Image.open',side_effect=AssertionError('failed resource retried disk IO')), \
             patch.object(rig,'_draw_layers',side_effect=AssertionError('fallback changed to old skeletal face')):
            fallback=rig.render(dict(pose,__frame=dict(seq='broken',idx=0,alpha=1,only=1)))
        self.assertEqual(fallback.tobytes(),idle.tobytes())

    def test_packaging_and_runtime_use_same_files(self):
        files=runtime_sequence_files(ROOT/'rig')
        entries,_=scan_sequences(ROOT/'rig')
        self.assertEqual(len(files),sum(len(frames)+1 for _,frames in entries.values())+len(PARENTS))
        self.assertEqual(len(files),len(set(files)))
        self.assertEqual({p.parent.name for p in files if p.name=='story.json'},PARENTS)
        self.assertEqual({p for p in files if p.name!='story.json'},
                         {p for name,(_,frames) in entries.items()
                          for p in [ROOT/'rig'/'seq'/name/'meta.json',*frames]})
        self.assertTrue(any(p.parent.name=='tumble' for p in files))
        self.assertTrue(any(p.parent.name=='expr_demo' for p in files))

    def test_cache_identity_detects_frame_edit_between_rig_instances(self):
        for p in (ROOT/'rig').iterdir():
            if p.is_file() and p.suffix in ('.png','.json'):
                shutil.copy2(p,self.root/p.name)
        directory=self.sequence('edited')
        frame=directory/'f_0.png'
        before=Rig(str(self.root),work_h=180,lazy_seqs=True,runtime_mode=True)
        stat=frame.stat()
        os.utime(frame,ns=(stat.st_atime_ns,stat.st_mtime_ns+2_000_000_000))
        after=Rig(str(self.root),work_h=180,lazy_seqs=True,runtime_mode=True)
        self.assertNotEqual(before._seq_meta['edited']['cache_key'],
                            after._seq_meta['edited']['cache_key'])


if __name__=='__main__':
    unittest.main(verbosity=2)
