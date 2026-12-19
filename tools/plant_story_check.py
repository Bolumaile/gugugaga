"""Local days only. Never change the user's clock."""
from pathlib import Path
from datetime import date, datetime, timedelta
import tempfile
import unittest
from unittest.mock import patch
from sequence_loading_check import make_pet, close_pet, D
from core.plant_story import Plant


class Garden(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.day = date(2026,12,13)
        self.plant = Plant(self.directory)

    def test_advance_at_most_once_per_seen_day_and_resume_delivery(self):
        p = self.plant
        self.assertTrue(p.start(self.day))
        key = p.data['id']
        for offset,stage in [(0,0),(1,1),(1,1),(8,2),(3,2),(9,3),(10,4)]:
            day = self.day+timedelta(days=offset)
            p.visit(day)
            p.water(day)
            p = Plant(self.directory)
            self.assertEqual(p.data['stage'],stage)
            self.assertEqual(p.data['id'],key)
        self.assertFalse(p.confirm('wrong'))
        self.assertTrue(p.pending)
        self.assertTrue(Plant(self.directory).confirm(key))
        self.assertFalse(Plant(self.directory).confirm(key))
        self.assertFalse(Plant(self.directory).pending)

    def test_midnight_water_cannot_disable_delivery(self):
        p = self.plant
        p.start(self.day)
        for i in range(1,4):
            p.visit(self.day+timedelta(days=i))
        self.assertFalse(p.water(self.day+timedelta(days=4)))
        self.assertTrue(p.pending)
        self.assertFalse(Plant(self.directory).data['watered'])

    def test_write_failure_does_not_advance_or_consume_water(self):
        p = self.plant
        p.start(self.day)
        before = p.data.copy()
        with patch('core.local_store.atomic_write',side_effect=OSError()):
            self.assertFalse(p.water(self.day))
            self.assertFalse(p.visit(self.day+timedelta(days=1)))
        self.assertEqual(p.data,before)
        self.assertTrue(p.water(self.day))
        self.assertTrue(Plant(self.directory).data['watered'])

    def test_actual_delivery_waits_for_animation_and_survives_cancel(self):
        self.enterContext(patch.object(D,'CONFIG_PATH',str(self.directory/'cfg.json')))
        p = make_pet()
        self.addCleanup(close_pet,p)
        p.show()
        p.timer.stop()
        p.context_timer.stop()
        p.rig.load_seq('hidden_bouquet')
        self.now = datetime(2026,12,13,23,59,59)
        p.schedule.local_now = lambda:self.now
        panel = p.open_controls('records')
        panel.garden_button.click()
        self.now += timedelta(seconds=1)
        p._visit_plant()
        self.assertEqual(p.plant.data['stage'],1)
        for i in range(3):
            self.now += timedelta(days=1)
            p._visit_plant()
        panel.garden_button.click()
        self.assertEqual(p.engine.action.name,'hidden_bouquet')
        p.hide()
        p.show()
        self.assertTrue(p.plant.pending)
        panel.garden_button.click()
        clip = p.engine.action
        p.engine.step(clip.duration+.1)
        self.assertFalse(Plant(self.directory).pending)
        self.assertTrue(Plant(self.directory).data['delivered'])


if __name__=='__main__':
    unittest.main(verbosity=2)
