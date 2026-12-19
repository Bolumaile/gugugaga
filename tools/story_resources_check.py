"""Bounded 180px cold prefetch, branch handoff and same-size memory checks."""
import gc
from pathlib import Path
import statistics
import tempfile
import time
import unittest
import weakref
from sequence_loading_check import D, make_pet, close_pet, spin
from core.diagnostics import ProcessMetrics
from core.story_player import StoryAction, discover, factories
from story_player_check import story


class StoryResources(unittest.TestCase):
    def test_cold_prefetch_branch_and_release(self):
        p = make_pet()
        self.addCleanup(close_pet,p)
        p.show()
        p.timer.stop()
        p.context_timer.stop()
        self.assertEqual(p.height_px,180)
        metrics = ProcessMetrics()
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for key in ('snack','fishing'):
            b = story(root,key)
            p.rig._seq_meta[b.name] = dict(dir=str(root/b.name),box=(0,0,40,40),
                store=(40,40),disp=(40,40),pos=(90,90),count=b.count,fps=b.fps,
                cache_key=(b.name,180,(40,40),(40,40)))
            p.rig.seqs[b.name] = None
        found = discover(p.rig)
        names = ('story_snack','story_fishing')
        p.CONTINUOUS_PLAY_SEQS = tuple((b.name,factory) for _,factory in factories(found)
                                        if (b:=factory().bundle).name in names)
        self.assertEqual(len(p.CONTINUOUS_PLAY_SEQS),2)
        p.cfg.update(auto_play=True,continuous_play=True)
        for name in names:
            start = time.monotonic()
            self.assertEqual(p._loader.request(name,priority=30),'loading')
            self.assertTrue(spin(lambda:p._loader.status(name)=='ready',seconds=5))
            self.assertLess(time.monotonic()-start,5)
            self.assertEqual(len(p.rig.seqs[name]),found[name].count)
            self.assertLessEqual(p._loader.memory_snapshot()['total'],96*1024*1024)
        old = []
        samples = []
        p._continuous_play(0)
        for i in range(180):
            action = p.engine.action
            self.assertIsInstance(action,StoryAction)
            old.append(weakref.ref(action))
            for dt in (1.25,2.75,1.,.97):
                p.engine.step(dt)
                p._render()
                self.assertLessEqual(p._loader.memory_snapshot()['total'],128*1024*1024)
            self.assertEqual(action.segment[0],'exit')
            p._continuous_play(.04)
            self.assertIsInstance(p.engine.action,StoryAction)
            self.assertNotEqual(p.engine.action.name,action.name)
            if i%10==9:
                gc.collect()
                # Qt offscreen IDs are not Win32 HWNDs. Query the actual process.
                samples.append(metrics.sample())
        self.assertLessEqual(sum(ref() is not None for ref in old),2)
        for key in ('private_mb','working_mb'):
            delta = statistics.median(s[key] for s in samples[-5:])-statistics.median(s[key] for s in samples[3:8])
            print(key,'steady growth MiB',round(delta,3))
            self.assertLessEqual(delta,10)
        self.assertFalse(p._loader.workers_running)


if __name__=='__main__':
    unittest.main(verbosity=2)
