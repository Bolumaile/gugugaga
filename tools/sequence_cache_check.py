"""Exercise real cache eviction, reservations, interpolation and resize lifetime."""
import gc
from pathlib import Path
import sys
import threading
import unittest
import weakref
from PIL import Image
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parent))
from sequence_loading_check import APP, spin, make_pet, close_pet, ROOT, D
from core.rig import Rig, _premul_f32
from core.sequence_cache import SequenceCache
from core.sequence_loader import SequenceLoader
from core import actions_skel as A


class CacheChecks(unittest.TestCase):
    def setUp(self):
        self.rig=Rig(str(ROOT/'rig'),work_h=180,lazy_seqs=True,runtime_mode=True)

    def frame(self,name):
        self.rig.seqs[name]=[Image.new('RGBA',(20,20))]

    def test_low_budget_evicts_least_recently_used_and_protects_transition(self):
        cache=SequenceCache(self.rig,budget=3200)
        for name in ('wave','hop','sleep_down'):
            self.frame(name);cache.touch(name)
        cache.pinned={'sleep_down'}
        cache.touch('wave');cache.trim()
        self.assertIsNone(self.rig.seqs['hop'])
        self.assertIsNotNone(self.rig.seqs['wave'])
        self.assertIsNotNone(self.rig.seqs['sleep_down'])
        self.assertLessEqual(cache.snapshot()['total'],3200)

    def test_premultiplied_bytes_are_counted_and_freed_with_eviction(self):
        self.frame('wave')
        _premul_f32(self.rig.seqs['wave'][0],self.rig._seq_pre)
        cache=SequenceCache(self.rig,budget=1600)
        self.assertEqual(cache.snapshot()['premultiplied'],20*20*16)
        cache.trim()
        self.assertIsNone(self.rig.seqs['wave'])
        self.assertEqual(cache.snapshot()['total'],0)

    def test_pinned_over_budget_is_reported_without_removing_frames(self):
        self.frame('wave');cache=SequenceCache(self.rig,budget=1)
        cache.pinned={'wave'}
        self.assertFalse(cache.trim())
        self.assertTrue(cache.snapshot()['over_budget'])
        self.assertIsNotNone(self.rig.seqs['wave'])
        self.assertFalse(cache.reserve((0,'hop'),self.rig._seq_meta['hop']))

    def test_eviction_becomes_unloaded_and_next_use_is_asynchronous(self):
        calls=[]
        loader=SequenceLoader(self.rig,lambda m,c:calls.append(1) or [Image.new('RGBA',(20,20))],budget=10**8)
        self.addCleanup(loader.close)
        loader.request('wave',100)
        self.assertTrue(spin(lambda:loader.status('wave')=='ready'))
        loader.cache.budget=1;loader.cache.trim()
        self.assertEqual(loader.status('wave'),'unloaded')
        loader.cache.budget=10**8;loader.request('wave',100)
        self.assertTrue(spin(lambda:len(calls)==2 and loader.status('wave')=='ready'))

    def test_900px_preheat_reserves_before_starting_workers(self):
        rig=Rig(str(ROOT/'rig'),work_h=900,lazy_seqs=True,runtime_mode=True)
        gate=threading.Event();calls=[]
        def decode(m,c):
            calls.append(m);gate.wait(4)
            return None if c() else [Image.new('RGBA',(1,1))]
        loader=SequenceLoader(rig,decode,max_workers=4)
        self.addCleanup(loader.close);self.addCleanup(gate.set)
        for name in ('wave','sit_down','hop','patpat'):
            loader.request(name)
        self.assertGreater(len(loader._active),0)
        self.assertLess(len(loader._active),4)
        self.assertLessEqual(loader.cache.snapshot()['total'],loader.cache.budget)
        gate.set();self.assertTrue(spin(lambda:loader.idle))

    def test_oversized_user_actions_load_exclusively(self):
        cache=SequenceCache(self.rig,budget=1)
        self.assertTrue(cache.reserve((0,'wave'),self.rig._seq_meta['wave'],necessary=True))
        self.assertFalse(cache.reserve((0,'hop'),self.rig._seq_meta['hop'],necessary=True))

    def test_storage_plan_includes_interpolation_headroom_for_every_clip(self):
        # Exercise the same reservation used before workers start, without
        # waiting for every large clip to decode. Full frames are still kept.
        for height in (180,400,900):
            rig=Rig(str(ROOT/'rig'),work_h=height,lazy_seqs=True,runtime_mode=True)
            for name,meta in rig._seq_meta.items():
                with self.subTest(height=height,action=name):
                    cache=SequenceCache(rig)
                    self.assertTrue(cache.reserve((0,name),meta,necessary=True))
                    self.assertLessEqual(cache.snapshot()['total'],cache.budget,
                                         'Storage planning omitted interpolation reservations')

    def test_background_loading_does_not_evict_ready_interactions(self):
        self.frame('wave')
        cache=SequenceCache(self.rig,budget=2000)
        cache.touch('wave')
        # Even a background clip that could fit alone must not displace an
        # already prepared interaction. A foreground request may reclaim it.
        meta=dict(store=(4,4),count=10)
        self.assertFalse(cache.reserve((0,'hop'),meta))
        self.assertIsNotNone(self.rig.seqs['wave'])
        self.assertEqual(cache.evicted,[])
        self.assertTrue(cache.reserve((0,'hop'),meta,necessary=True))
        self.assertIsNone(self.rig.seqs['wave'])

    def test_large_size_prewarm_keeps_click_and_drag_actions_ready(self):
        rig=Rig(str(ROOT/'rig'),work_h=400,lazy_seqs=True,runtime_mode=True)
        loader=SequenceLoader(rig)
        self.addCleanup(loader.close)
        D._SeqWarmer(rig,loader).run()
        def bounded_idle():
            self.assertLessEqual(loader.memory_snapshot()['total'],128*1024*1024)
            return loader.idle
        self.assertTrue(spin(bounded_idle,seconds=30))
        for name in ('wave','sit_down','patpat','shy_peek','drag_held'):
            self.assertEqual(loader.status(name),'ready',name)
            self.assertEqual(len(rig.seqs[name]),rig._seq_meta[name]['count'])

    def test_prewarm_leaves_space_for_foreground_without_evicting_ready_content(self):
        self.frame('wave')
        cache=SequenceCache(self.rig,budget=4000)
        cache.touch('wave')
        meta=dict(store=(4,4),count=10)
        # 1600 ready + 1664 reserved fits the full budget, but prewarming
        # must leave its last quarter free for the next requested action.
        self.assertFalse(cache.reserve((0,'hop'),meta))
        self.assertTrue(cache.reserve((0,'hop'),meta,necessary=True))
        self.assertIsNotNone(self.rig.seqs['wave'])
        self.assertEqual(cache.evicted,[])

    def test_large_size_loading_bounds_memory_without_dropping_requested_frames(self):
        rig=Rig(str(ROOT/'rig'),work_h=400,lazy_seqs=True,runtime_mode=True)
        loader=SequenceLoader(rig)
        self.addCleanup(loader.close)
        name='watch_paper_plane'
        loader.protect({name})
        loader.request(name,priority=100)
        for background in rig.seqs:
            loader.request(background)
        def bounded_idle():
            self.assertLessEqual(loader.memory_snapshot()['total'],128*1024*1024,
                                 'Large-size preloading must stay within 128MiB including reservations')
            return loader.idle
        self.assertTrue(spin(bounded_idle,seconds=30))
        frames=rig.seqs[name]
        self.assertEqual(len(frames),rig._seq_meta[name]['count'])
        self.assertTrue(all(frame.size==rig._seq_meta[name]['store'] for frame in frames))
        # Prewarming must preserve ready clips; explicitly request another
        # large action to exercise foreground eviction and subsequent reload.
        cold=max((n for n in rig.seqs if not rig.seqs[n]),
                 key=lambda n:SequenceCache.estimate(rig._seq_meta[n]))
        loader.protect({cold})
        loader.request(cold,priority=100)
        self.assertTrue(spin(bounded_idle,seconds=8))
        self.assertEqual(len(rig.seqs[cold]),rig._seq_meta[cold]['count'])
        self.assertTrue(loader.cache.evicted,'The workload must exercise real cache eviction')
        evicted=next(n for n in loader.cache.evicted if not rig.seqs.get(n))
        loader.protect({evicted})
        loader.request(evicted,priority=100)
        self.assertTrue(spin(bounded_idle,seconds=8))
        self.assertEqual(loader.status(evicted),'ready')
        self.assertEqual(len(rig.seqs[evicted]),rig._seq_meta[evicted]['count'])

    def test_twenty_resizes_release_old_rigs_and_premultiplied_arrays(self):
        pet=make_pet();self.addCleanup(close_pet,pet)
        refs=[]
        for index in range(20):
            pet.rig.load_seq('wave')
            array=_premul_f32(pet.rig.seqs['wave'][0],pet.rig._seq_pre)
            refs.extend((weakref.ref(pet.rig),weakref.ref(array)))
            del array
            pet._set_render_height((260,180)[index%2])
        APP.processEvents();gc.collect()
        self.assertTrue(all(ref() is None for ref in refs))
        self.assertFalse(pet._loader.cache.snapshot()['over_budget'])

    def test_material_and_height_identity_change(self):
        rig=Rig(str(ROOT/'rig'),work_h=260,lazy_seqs=True)
        self.assertNotEqual(self.rig._seq_meta['wave']['cache_key'],rig._seq_meta['wave']['cache_key'])
        self.assertNotEqual(self.rig._seq_meta['wave']['cache_key'],self.rig._seq_meta['hop']['cache_key'])

    def test_resize_of_playing_sequence_requests_new_frames_asynchronously(self):
        pet=make_pet();self.addCleanup(close_pet,pet)
        pet.rig.load_seq('wave');pet.play(A.wave_video(),force=True)
        pet._set_render_height(260)
        self.assertEqual(pet._loader.status('wave'),'loading')
        self.assertIn('wave',pet._loader.cache.pinned)
        self.assertTrue(spin(lambda:pet._loader.status('wave')=='ready',seconds=8))


if __name__=='__main__':
    unittest.main(verbosity=2)
