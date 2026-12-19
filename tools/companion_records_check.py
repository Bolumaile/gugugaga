"""Observe real completions and storage, not just UI labels."""
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from sequence_loading_check import D, make_pet, close_pet
from core.companion_records import Records, ITEMS


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.day = date(2026,12,13)
        self.rec = Records(self.dir)

    def test_boundaries_retry_and_restart(self):
        r = self.rec
        r.event('pat','a',self.day,99)
        r.event('focus','f',self.day,179999)
        self.assertFalse(r.data['awards'])
        with patch('core.local_store.atomic_write',side_effect=OSError()):
            self.assertFalse(r.event('pat','b',self.day))
        r = Records(self.dir)
        self.assertEqual(r.data['progress']['pat'],99)
        for k,key in [('pat','b'),('focus','g'),('cross','flight')]:
            for _ in range(2):
                self.assertTrue(r.event(k,key,self.day))
                r = Records(self.dir)
        self.assertEqual(r.data['progress'],dict(cross=1,pat=100,focus=180000))
        self.assertEqual(set(r.data['awards']),{'pat','cross','focus'})
        self.assertTrue(r.clear('awards'))
        r.event('cross','flight',self.day)
        self.assertFalse(r.data['awards'])

    def test_retry_retains_only_enabled_groups_and_never_revives_deleted_days(self):
        r = self.rec
        with patch('core.local_store.atomic_write',side_effect=OSError()):
            self.assertFalse(r.event('focus','session',self.day,60))
            self.assertFalse(r.event('focus','session',self.day,60))
            self.assertFalse(r.event('shell_secret','story',self.day))
        self.assertTrue(r.clear('diary',self.day.isoformat()))
        self.assertTrue(r.enable('items',False))
        self.assertTrue(r.enable('items',True))
        self.assertTrue(r.retry())
        self.assertTrue(r.retry())
        r = Records(self.dir)
        self.assertEqual(r.data['progress']['focus'],60)
        self.assertFalse(r.data['items'])
        self.assertFalse(r.data['diary'])

    def test_delete_day_and_independent_switches(self):
        r = self.rec
        day2 = self.day+timedelta(days=1)
        r.event('cross','1',self.day)
        r.event('shell_secret','2',day2)
        self.assertTrue(r.clear('diary',self.day.isoformat()))
        self.assertEqual(list(Records(self.dir).data['diary']),[day2.isoformat()])
        for group in ['items','awards','diary']:
            self.assertTrue(r.enable(group,False))
            self.assertTrue(r.clear(group))
        r = Records(self.dir)
        for k in ['precious_pebble','tomorrow_candy','cross']:
            r.event(k,k,self.day)
        for group in ['items','awards','diary']:
            self.assertFalse(Records(self.dir).data[group])
        self.assertFalse(r.event('task-private','SECRET',self.day))
        self.assertNotIn('SECRET',r.path.read_text('utf8'))

    def test_actual_endings_replay_and_cancel(self):
        self.enterContext(patch.object(D,'CONFIG_PATH',str(self.dir/'cfg.json')))
        p = make_pet()
        self.addCleanup(close_pet,p)
        p.show()
        p.timer.stop()
        p.context_timer.stop()
        panel = p.open_controls('records')
        ui = panel.records_view
        r = p.records
        p.focus_settled.emit('same',90.)
        p.focus_settled.emit('same',90.)
        p.screen_crossed.emit(1)
        p.screen_crossed.emit(1)
        p.head_patted.emit(3)
        self.assertEqual(r.data['progress'],dict(pat=3,focus=90,cross=1))
        for name in ITEMS:
            p.rig.load_seq(name)
            clip = dict(p.CONTINUOUS_PLAY_SEQS)[name]()
            p.play(clip,D.Priority.CLICK,force=True)
            p.engine.stop_action()
            self.assertNotIn(name,r.data['items'])
            p.play(clip,D.Priority.CLICK,force=True)
            p.engine.step(clip.duration+.1)
            if name=='hidden_bouquet':
                self.assertNotIn(name,r.data['items'])
                p.plant.start(self.day)
                for i in range(1,5):
                    p.plant.visit(self.day+timedelta(days=i))
                p.garden_action()
                clip = p.engine.action
                with patch.object(r,'commit',return_value=False):
                    p.engine.step(clip.duration+.1)
                self.assertTrue(p.plant.pending)
                p.garden_action()
                clip = p.engine.action
                p.engine.step(clip.duration+.1)
                self.assertFalse(p.plant.pending)
            self.assertIn(name,r.data['items'])
            before = r.path.read_bytes()
            p._action_finished(clip)
            self.assertTrue(p.replay_record(name))
            p.engine.step(p.engine.action.duration+.1)
            self.assertEqual(r.path.read_bytes(),before)
        panel.refresh()
        self.assertEqual(ui.items.count(),4)
        p.cfg['tasks'] = [dict(id='private-task',title='PRIVATE_TASK',seconds=7,done=False)]
        self.assertTrue(p.notes.put('PRIVATE_NOTE'))
        before = repr((p.cfg['tasks'],p.notes.rows,p.state.affection))
        ui.switches['diary'].click()
        self.assertFalse(Records(self.dir).data['enabled']['diary'])
        r.clear('items')
        self.assertTrue(r.data['awards'])
        self.assertNotIn('PRIVATE_',r.path.read_text('utf8'))
        self.assertEqual(repr((p.cfg['tasks'],p.notes.rows,p.state.affection)),before)


if __name__=='__main__':
    unittest.main(verbosity=2)
