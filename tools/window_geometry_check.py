from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from core.window_geometry import capture_placement,clamp_position,fitted_height,restore_placement


class GeometryChecks(unittest.TestCase):
    def setUp(self):
        self.screens={'main':(1920,80,1920,1040),'left':(-1280,-200,1280,1024)}
        self.size=(248,248)
        self.anchor=(124,210)

    def test_capture_restore_preserves_position_on_negative_origin_screen(self):
        pos=(-900,100)
        saved=capture_placement('left',self.screens['left'],self.size,pos,self.anchor)
        screen,restored=restore_placement(saved,self.screens,'main',self.size,self.anchor)
        self.assertEqual(screen,'left')
        self.assertEqual(restored,pos)

    def test_disconnected_screen_returns_to_primary(self):
        saved=dict(screen='missing',x=.9,y=.9,grounded=True)
        screen,pos=restore_placement(saved,self.screens,'main',self.size,self.anchor)
        self.assertEqual(screen,'main')
        x,y=pos
        self.assertGreaterEqual(x,1920)
        self.assertGreaterEqual(y,80)
        self.assertLessEqual(x+248,3840)
        self.assertLessEqual(y+248,1120)

    def test_grounding_survives_taskbar_work_area_change(self):
        pos=(-900,-200+1024-248-8)
        saved=capture_placement('left',self.screens['left'],self.size,pos,self.anchor)
        self.assertTrue(saved['grounded'])
        screens=dict(self.screens,left=(-1280,-200,1280,900))
        _,pos=restore_placement(saved,screens,'main',self.size,self.anchor)
        self.assertEqual(pos[1],-200+900-248-8)

    def test_absent_placement_uses_absolute_primary_origin(self):
        _,pos=restore_placement(None,self.screens,'main',self.size,self.anchor)
        self.assertEqual(pos,(3840-248-140,1120-248-8))

    def test_out_of_range_position_is_clamped(self):
        self.assertEqual(clamp_position((-100,-200,800,600),(248,248),(-900,10000)),(-100,152))

    def test_oversized_canvas_can_be_fitted_without_changing_requested_preference(self):
        requested=900
        height=fitted_height(requested,(0,0,800,600),(1242,1242),900)
        self.assertLess(height,900)
        self.assertGreater(height,180)
        self.assertEqual(requested,900)
        self.assertLessEqual(height*1242/900,584)

    def test_tiny_work_area_gets_temporary_fit_below_preference_minimum(self):
        height=fitted_height(180,(0,0,160,120),(248,248),180)
        self.assertGreater(height,0)
        self.assertLess(height,180)

    def test_invalid_work_area_cannot_produce_silent_nan_position(self):
        for area in [(0,0,0,100),(0,0,100,-1),(float('nan'),0,100,100)]:
            with self.assertRaises(ValueError):
                clamp_position(area,self.size,(0,0))


if __name__=='__main__':
    unittest.main(verbosity=2)
