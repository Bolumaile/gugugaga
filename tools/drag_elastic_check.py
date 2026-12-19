"""Mouse-event regression: a quick release must carry momentum, not stop dead."""
import os
import sys
import time
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
import math
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tools')]
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPoint, QPointF, QRect, QEvent, Qt
from PySide6.QtGui import QMouseEvent
import gugugaga_skel as D
from drag_wiring_check import press, move, release
from core.drag_motion import DragMotion, transform_frame
from core.flight_layout import FlightLayout, FlightScreen

APP=QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)

def monitor(rect, work, scale=1.):
    return SimpleNamespace(geometry=lambda: QRect(*rect),
                           availableGeometry=lambda: QRect(*work),
                           devicePixelRatio=lambda: scale)

PRIMARY = monitor((0,0,2560,1440), (0,0,2560,1392))
SECONDARY = monitor((2560,0,1920,1080), (2560,0,1920,1032))

class ElasticDragCheck(unittest.TestCase):
    def setUp(self):
        self.warmer=patch.object(D._SeqWarmer,'run',lambda _:None)
        self.warmer.start()
        self.pet=D.GugugagaSkel(dict(D.DEFAULT_CONFIG,bubble=False,companion=False,
            idle_talk=False,auto_play=False,continuous_play=False,sleep_after=0,yawn_after=0))
        self.pet._greeted=True
        self.pet._screen_at=lambda: QRect(0,0,1800,1100)
        self.pet.move(350,300)
        self.pet.show()
        APP.processEvents()
        self.pet.timer.stop()
        self.pet._quiet_check_left=100
        self.pet._quiet=False

    def tearDown(self):
        self.pet.stop_warmup();self.pet.close();self.warmer.stop()
        APP.processEvents()

    def test_fast_release_does_not_stop_like_a_file(self):
        pet=self.pet
        start=pet.pos()+QPoint(120,100)
        press(pet,start.x(),start.y())
        for i in range(1,5):
            time.sleep(.02)
            move(pet,start.x()+i*18,start.y())
        release(pet,start.x()+72,start.y())
        released=QPoint(pet.pos())
        deadline=time.monotonic()+.18
        pet.timer.start(16)
        while time.monotonic()<deadline:
            APP.processEvents();time.sleep(.005)
        self.assertGreater(pet.x()-released.x(),4,'Fast release stopped immediately; no throw momentum')

    def test_drag_follows_with_spring_then_gentle_drop_stays_exact(self):
        pet=self.pet
        start=pet.pos()+QPoint(120,100);original=QPoint(pet.pos())
        with patch.object(D.time,'monotonic',return_value=10.):
            press(pet,start.x(),start.y())
        with patch.object(D.time,'monotonic',return_value=10.05):
            move(pet,start.x()+80,start.y()+20)
        pet._advance_drag_motion(1/60)
        self.assertGreater(pet.x(),original.x())
        self.assertLess(pet.x(),original.x()+80,'Must lag elastically instead of rigid pointer attachment')
        self.assertGreater(abs(pet._drag_motion.angle),.1)
        with patch.object(D.time,'monotonic',return_value=10.3):
            release(pet,start.x()+80,start.y()+20)
        target=original+QPoint(80,20)
        self.assertEqual(pet.pos(),target)
        for _ in range(180):pet._advance_drag_motion(1/60)
        self.assertEqual(pet.pos(),target)
        self.assertFalse(pet._drag_motion.active)

    def test_click_does_not_throw_or_move(self):
        pet=self.pet;position=QPoint(pet.pos());start=position+QPoint(120,100)
        with patch.object(pet,'_handle_click') as click:
            press(pet,start.x(),start.y());release(pet,start.x(),start.y())
            self.assertTrue(click.called)
        self.assertFalse(pet._drag_motion.active)
        self.assertEqual(pet.pos(),position)

    def test_gentle_release_uses_final_pointer_even_without_last_move_event(self):
        pet=self.pet;position=QPoint(pet.pos());start=position+QPoint(120,100)
        with patch.object(D.time,'monotonic',return_value=10.):
            press(pet,start.x(),start.y())
        with patch.object(D.time,'monotonic',return_value=10.05):
            move(pet,start.x()+60,start.y())
        with patch.object(D.time,'monotonic',return_value=10.35):
            release(pet,start.x()+80,start.y())
        self.assertFalse(pet._drag_motion.flying)
        self.assertEqual(pet.pos(),position+QPoint(80,0))

    def test_hide_cancels_motion_and_show_does_not_resume_it(self):
        pet=self.pet;start=pet.pos()+QPoint(120,100)
        press(pet,start.x(),start.y());move(pet,start.x()+60,start.y())
        pet._advance_drag_motion(.05)
        pet.hide();position=QPoint(pet.pos())
        self.assertFalse(pet._drag_motion.active)
        self.assertFalse(pet.dragging)
        pet.show();pet.timer.stop()
        for _ in range(10):pet._advance_drag_motion(1/60)
        self.assertEqual(pet.pos(),position)

    def test_motion_mask_contains_transformed_drag_frames(self):
        pet=self.pet;pet.rig.load_seq('drag_held')
        from core import actions_skel as A
        action=A.drag_held();pet.engine.play(action,force=True)
        pet._drag_motion.moving=True
        for angle in (-14,-7,7,14):
            for stretch in (-.06,.06):
                pet._drag_motion.angle=angle;pet._drag_motion.stretch=stretch
                for frame in range(action.count):
                    action.elapsed=frame/action.fps
                    pet.engine.step(0);pet._render();pet._apply_mask()
                    alpha=pet._frame_alpha>24
                    self.assertFalse(np.any(alpha & ~pet._mask_bool),(angle,stretch,frame))
                    self.assertFalse(alpha[0].any() or alpha[-1].any() or alpha[:,0].any() or alpha[:,-1].any())
        pet._cancel_drag_motion();pet._render();pet._apply_mask()
        self.assertFalse(pet._mask_motion)

    def test_lost_mouse_capture_ends_drag_loop(self):
        pet=self.pet;pet.rig.load_seq('drag_held')
        start=pet.pos()+QPoint(120,100)
        press(pet,start.x(),start.y());move(pet,start.x()+50,start.y())
        seq=pet._drag_seq();self.assertIsNotNone(seq)
        pet.event(QEvent(QEvent.Type.UngrabMouse))
        self.assertFalse(pet.dragging);self.assertFalse(pet._drag_motion.active)
        self.assertIsNotNone(seq._out_at)

    def test_sleep_and_screen_recovery_cancel_residual_motion(self):
        pet=self.pet;pet._drag_motion=MotionMathCheck().thrown()
        pet._fall_asleep(forced=True)
        self.assertFalse(pet._drag_motion.active)
        pet.wake();pet._drag_motion=MotionMathCheck().thrown()
        with patch.object(pet,'_save_settings',return_value=True):
            pet._recover_display_layout()
        self.assertFalse(pet._drag_motion.active)

    def test_only_settled_position_is_saved(self):
        pet=self.pet;pet._drag_motion=MotionMathCheck().thrown()
        with patch.object(pet,'_save_settings',return_value=True) as save:
            self.assertFalse(pet._persist_position());save.assert_not_called()
            for _ in range(300):pet._advance_drag_motion(1/60)
            self.assertTrue(pet._persist_position());save.assert_called_once()

    def send_flick(self, delta, with_moves=True):
        # A busy GUI can dispatch several distinct Windows samples in one tick.
        pet = self.pet
        start = pet.pos() + QPoint(120, 100)
        def send(kind, dx, milliseconds):
            pos = start + QPoint(dx, 0)
            button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
            buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
            event = QMouseEvent(kind, QPointF(pos - pet.pos()), QPointF(pos),
                                button, buttons, Qt.NoModifier)
            event.setTimestamp(milliseconds)
            APP.sendEvent(pet, event)
        with patch.object(D.time, 'monotonic', return_value=30.):
            send(QEvent.MouseButtonPress, 0, 1000)
            if with_moves:
                for i in range(1, 5):
                    send(QEvent.MouseMove, i * delta // 5, 1500 + 15*i)
            send(QEvent.MouseButtonRelease, delta, 1575 if with_moves else 1075)

    def test_timestamped_flick_bounces_across_window_then_saves(self):
        pet = self.pet
        self.send_flick(225)
        self.assertTrue(pet._drag_motion.flying)
        with patch.object(pet, '_save_settings', return_value=True) as save:
            self.assertFalse(pet._persist_position())
            save.assert_not_called()
            xs = []
            for _ in range(360):
                pet._advance_drag_motion(1/60)
                self.assertTrue(pet._screen_at().contains(pet.geometry()))
                xs.append(pet.x())
            right = pet._screen_at().width() - pet.width()
            self.assertGreater(max(xs), right - 55)
            left_leg = xs[xs.index(max(xs)):]
            self.assertLess(min(left_leg), 55)
            self.assertGreater(max(left_leg[left_leg.index(min(left_leg)):]), 200)
            self.assertFalse(pet._drag_motion.active)
            self.assertTrue(pet._position_save_timer.isActive())
            self.assertTrue(pet._persist_position())
            save.assert_called_once()

    def test_coalesced_release_is_a_throw_and_can_be_caught(self):
        pet = self.pet
        with patch.object(pet, '_handle_click') as click:
            self.send_flick(210, with_moves=False)
            click.assert_not_called()
        self.assertTrue(pet._drag_motion.flying)
        pet._advance_drag_motion(.085)
        caught = pet.pos()
        press(pet, caught.x()+120, caught.y()+100)
        for _ in range(60):
            pet._advance_drag_motion(1/60)
        self.assertEqual(pet.pos(), caught)
        self.assertFalse(pet._drag_motion.flying)

    def test_release_screen_wins_over_lag_and_only_layout_changes_stop_flight(self):
        from types import SimpleNamespace
        pet = self.pet
        pet.move(40, 300)
        area = QRect(-1920, -150, 1920, 1040)
        other = SimpleNamespace(availableGeometry=lambda: area)
        with patch.object(D.QGuiApplication, 'screenAt', return_value=other):
            self.send_flick(-240)
        self.assertTrue(area.contains(pet.geometry()))
        pet._display_watch.timer.timeout.emit()
        pet._advance_drag_motion(.1)
        self.assertTrue(pet._drag_motion.flying)
        self.assertLess(pet.x(), -pet.width()-100)
        with patch.object(pet, '_screen_layout', return_value=({'new': (0,0,1280,720)}, 'new')), \
                patch.object(pet, '_save_settings', return_value=True):
            pet._display_watch.timer.timeout.emit()
        self.assertFalse(pet._drag_motion.active)
        self.assertTrue(QRect(0,0,1280,720).contains(pet.geometry()))

    def test_mixed_dpi_coordinate_gap_is_not_a_flick(self):
        from types import SimpleNamespace
        def monitor(rect, scale):
            return SimpleNamespace(geometry=lambda: rect, availableGeometry=lambda: rect,
                                   devicePixelRatio=lambda: scale)
        left = monitor(QRect(-1920, 0, 1097, 617), 1.75)
        right = monitor(QRect(0, 0, 1920, 1040), 1.)
        pet = self.pet
        pet.move(0, 100)
        with patch.object(D.QGuiApplication, 'screens', return_value=[left, right]), \
                patch.object(D.QGuiApplication, 'screenAt', side_effect=lambda p: left if p.x()<0 else right):
            with patch.object(D.time, 'monotonic', return_value=10.):
                press(pet, 120, 200)
            with patch.object(D.time, 'monotonic', return_value=10.5):
                move(pet, 1, 200)
            with patch.object(D.time, 'monotonic', return_value=10.52):
                release(pet, -824, 200)
        self.assertFalse(pet._drag_motion.flying)
        self.assertTrue(left.geometry().contains(pet.geometry()))

    def test_real_layout_flick_crosses_each_way_without_a_wall_at_the_seam(self):
        pet = self.pet
        screens = [PRIMARY, SECONDARY]
        def at(point):
            return next((s for s in screens if s.geometry().contains(point)), None)
        with patch.object(D.QGuiApplication, 'screens', return_value=screens), \
                patch.object(D.QGuiApplication, 'screenAt', side_effect=at), \
                patch.object(D.QGuiApplication, 'primaryScreen', return_value=PRIMARY), \
                patch.object(pet, '_save_settings', return_value=True):
            for origin, delta, source, destination in (
                    (1300, 225, PRIMARY, SECONDARY), (3400, -225, SECONDARY, PRIMARY)):
                pet.move(origin, 350)
                pet._screen_at = source.availableGeometry
                pet._last_screen_layout = pet._screen_layout()
                self.send_flick(delta)
                self.assertTrue(source.availableGeometry().contains(pet.geometry()))
                crossed = False
                for _ in range(90):
                    old = pet.x()
                    pet._advance_drag_motion(1/120)
                    self.assertLess(abs(pet.x()-old), 65, 'teleported over the seam')
                    self.assertGreater(pet._drag_motion.vx*delta, 0, 'rebounded at a shared edge')
                    if destination.availableGeometry().contains(pet.geometry()):
                        crossed = True
                        break
                self.assertTrue(crossed)
                pet._display_watch.timer.timeout.emit()
                self.assertTrue(pet._drag_motion.flying)
                for _ in range(480):
                    pet._advance_drag_motion(1/60)
                self.assertFalse(pet._drag_motion.active)
                self.assertTrue(any(s.availableGeometry().contains(pet.geometry()) for s in screens))

    def test_cross_screen_landing_saves_destination_not_release_screen(self):
        pet = self.pet
        screens = [PRIMARY, SECONDARY]
        pet._screen_at = PRIMARY.availableGeometry
        def at(point):
            return next((s for s in screens if s.geometry().contains(point)), None)
        with patch.object(D.QGuiApplication, 'screens', return_value=screens), \
                patch.object(D.QGuiApplication, 'screenAt', side_effect=at), \
                patch.object(pet, '_screen_identifier', side_effect=lambda s:'left' if s is PRIMARY else 'right'), \
                patch.object(pet, '_save_settings', return_value=True):
            # At the same release speed, the higher arc can rebound from
            # the far wall and come back. Both paths must visit the right.
            for y, landing, key in [(650, SECONDARY, 'right'), (230, PRIMARY, 'left')]:
                pet.move(1900, y)
                self.send_flick(135)
                visited = False
                for _ in range(480):
                    pet._advance_drag_motion(1/60)
                    if SECONDARY.availableGeometry().contains(pet.geometry()):
                        visited = True
                self.assertTrue(visited)
                self.assertFalse(pet._drag_motion.active)
                self.assertTrue(landing.availableGeometry().contains(pet.geometry()))
                self.assertTrue(pet._persist_position())
                self.assertEqual(pet.cfg['placement']['screen'], key)


class FlightLayoutCheck(unittest.TestCase):
    size = (248,248)
    main = FlightScreen((0,0,2560,1440), (0,0,2560,1392))
    right = FlightScreen((2560,0,1920,1080), (2560,0,1920,1032))

    def launch(self, origin, other, pos, delta, extra=()):
        m = DragMotion()
        m.begin(pos, pos, 0)
        end = (pos[0]+delta[0], pos[1]+delta[1])
        m.aim(end, end, .075)
        layout = FlightLayout([origin,other,*extra], self.size)
        m.release(.075, origin.bounds(self.size), layout)
        self.assertTrue(m.flying)
        return m

    def test_only_shared_section_opens_and_outer_wall_still_bounces(self):
        m = self.launch(self.main, self.right, (2300,1144), (225,0))
        m.step(.02)
        self.assertLess(m.vx, 0)
        self.assertEqual(m.bounds, self.main.bounds(self.size))
        m = self.launch(self.main, self.right, (2200,300), (225,0))
        m.step(.08)
        self.assertGreater(m.x, 2560)
        self.assertGreater(m.vx, 0)
        for _ in range(60):
            m.step(.01)
            self.assertLessEqual(m.x+248, 4480)
        self.assertLess(m.vx, 0)

    def test_separate_screens_corner_and_too_small_screen_are_not_passages(self):
        for rect in [(2760,0,1920,1080), (2560,1440,1920,1080), (2560,0,180,1080)]:
            other = FlightScreen(rect, rect)
            m = self.launch(self.main, other, (2300,200), (225,0))
            m.step(.04)
            self.assertLess(m.vx, 0)
            self.assertEqual(m.bounds, self.main.bounds(self.size))

    def test_vertical_layout_passes_through_taskbar_seam_and_settles_below(self):
        lower = FlightScreen((0,1440,1920,1080), (0,1440,1920,1032))
        for src, dst, y, dy in [(self.main,lower,1080,225),(lower,self.main,1520,-225)]:
            m = self.launch(src, dst, (640,y), (0,dy))
            m.step(.1)
            self.assertEqual(m.bounds, dst.bounds(self.size))
            self.assertGreater(m.vy * dy, 0)
            for _ in range(600):
                m.step(1/60)
            self.assertFalse(m.active)
            self.assertEqual(m.y, 2472-248)

    def test_real_negative_origin_mixed_dpi_preserves_native_position_and_momentum(self):
        # At 175% Qt reports a gap of 823 logical px on this left screen.
        left = FlightScreen((-1920,-512,1097,617),(-1920,-512,1097,589),1.75)
        for src, dst, pos, delta in [(self.main,left,(220,140),(-225,0)),
                                     (left,self.main,(-1250,-240),(225,0))]:
            m = self.launch(src, dst, pos, delta)
            for _ in range(140):
                before = [src.native(i, n+124) for i,n in enumerate((m.x,m.y))]
                speed = m.vx * src.scale
                m.step(1/240)
                if m.bounds == dst.bounds(self.size):
                    after = [dst.native(i, n+124) for i,n in enumerate((m.x,m.y))]
                    self.assertLess(math.dist(before, after), 32)
                    self.assertAlmostEqual(m.vx * dst.scale, speed*math.exp(-.32/240), places=4)
                    break
            else:
                self.fail('Physical neighbours must be passable in either direction')
            for _ in range(600):
                m.step(1/60)
            self.assertFalse(m.active)
            l,t,r,b = m.bounds
            self.assertTrue(l<=m.x<=r and t<=m.y<=b)

    def test_two_neighbours_on_same_edge_choose_by_height(self):
        upper = FlightScreen((2560,0,1280,720),(2560,0,1280,672))
        lower = FlightScreen((2560,720,1920,1080),(2560,720,1920,1032))
        for y, expected in [(150, upper),(900,lower)]:
            m = self.launch(self.main, upper, (2200,y), (225,0), extra=(lower,))
            m.step(.075)
            self.assertEqual(m.bounds, expected.bounds(self.size))

    def test_glide_stopping_near_seam_does_not_leave_a_split_saved_position(self):
        m = self.launch(self.main, self.right, (2300,300), (65,0))
        for _ in range(180):
            m.step(1/60)
        self.assertFalse(m.active)
        self.assertEqual(m.x, 2312)

class MotionMathCheck(unittest.TestCase):
    def flick(self, bounds, dx, dy, pause=0):
        left, top, right, bottom = bounds
        x, y = (left + right)/2, (top + bottom)/2
        m = DragMotion()
        m.begin((x,y), (x,y), 0)
        for i in range(1, 6):
            point = (x + i*dx/5, y + i*dy/5)
            m.aim(point, point, 1 + i*.016)
            m.step(.016)
        m.release(1.08 + pause, bounds)
        return m

    def test_hard_throw_after_hold_hits_both_walls_and_bounces_off_floor(self):
        for bounds in [(0,0,1672,792), (-2312,-1192,0,0), (0,0,3592,1872)]:
            left, top, right, bottom = bounds
            m = self.flick(bounds, 240, 0)
            self.assertTrue(m.flying)
            hits = []
            floor_hits = 0
            for _ in range(360):
                vx, vy = m.vx, m.vy
                m.step(1/60)
                self.assertTrue(left <= m.x <= right and top <= m.y <= bottom)
                if m.vx*vx < 0:
                    hits.append('right' if vx > 0 else 'left')
                    self.assertLess(abs(m.vx), abs(vx))
                if vy > 0 and m.vy < 0:
                    floor_hits += 1
            self.assertEqual(hits[:2], ['right','left'])
            self.assertGreaterEqual(floor_hits, 2)
            self.assertFalse(m.active)
            self.assertEqual(m.y, bottom)

    def test_upward_flick_rebounds_from_ceiling_and_is_frame_rate_independent(self):
        bounds = (-1800,-1040,-248,-248)
        a, b = [self.flick(bounds, -120, -220) for _ in range(2)]
        self.assertLess(a.vy, 0)
        for _ in range(12):
            a.step(1/30)
            b.step(1/60)
            b.step(1/60)
        self.assertGreater(a.vy, 0)
        self.assertAlmostEqual(a.x, b.x, places=4)
        self.assertAlmostEqual(a.y, b.y, places=4)
        for _ in range(180):
            a.step(1/30)
        self.assertFalse(a.active)

    def test_pause_after_strong_flick_lets_user_place_pet_exactly(self):
        m = self.flick((0,0,1600,900), 240, -60, .15)
        for _ in range(180):
            m.step(1/60)
        self.assertFalse(m.active)
        self.assertEqual((m.x,m.y), (1040,390))

    def test_horizontal_throw_from_floor_still_lifts_and_reaches_opposite_side(self):
        # After a previous landing the next throw often starts on the floor.
        m = DragMotion()
        m.begin((400,792), (500,892), 0)
        for i in range(1, 6):
            m.aim((400+40*i,792), (500+40*i,892), i*.016)
            m.step(.016)
        m.release(.08, (0,0,1672,792))
        trajectory = [m.step(1/60) for _ in range(360)]
        self.assertLess(min(y for _,y in trajectory), 650)
        self.assertGreater(max(x for x,_ in trajectory), 1620)
        self.assertFalse(m.active)

    def test_short_fast_correction_does_not_run_away(self):
        m = DragMotion()
        m.begin((100,200), (200,300), 0)
        m.aim((118,200), (218,300), .010)
        m.release(.010, (0,0,1672,792))
        for _ in range(120):
            m.step(1/60)
        self.assertEqual((m.x,m.y), (118,200))

    def test_last_two_milliseconds_do_not_erase_the_only_useful_sample(self):
        m = DragMotion()
        m.begin((100,200), (200,300), 1.)
        m.aim((320,200), (420,300), 1.078)
        m.aim((325,200), (425,300), 1.080)
        m.release(1.080, (0,0,1672,792))
        m.step(.1)
        self.assertGreater(m.vx, 1500)

    def test_windup_then_flick_uses_final_direction(self):
        m = DragMotion()
        m.begin((300,200), (300,200), 0)
        for x, when in [(130,.040), (175,.055), (210,.070), (209,.072)]:
            m.aim((x,200), (x,200), when)
        m.release(.072, (0,0,1672,792))
        self.assertGreater(m.vx, 1500)

    def test_tiny_work_area_cannot_keep_bouncing_forever(self):
        m = self.flick((20,-40,20,-40), 240, -200)
        for _ in range(360):
            self.assertEqual(m.step(1/60), (20,-40))
        self.assertFalse(m.active)

    def thrown(self):
        m=DragMotion();m.begin((100,100),(100,100),0)
        for i in range(1,6):
            m.aim((100+20*i,100),(100+20*i,100),i*.02);m.step(.02)
        m.release(.101,(-1000,-500,1500,1000))
        return m

    def test_throw_settles_with_bounded_travel_and_rebound(self):
        m=self.thrown();x=m.x;stretches=[]
        for _ in range(300):m.step(1/60);stretches.append(m.stretch)
        self.assertGreater(m.x-x,10);self.assertLess(m.x-x,160)
        self.assertLess(min(stretches),-.01)
        self.assertGreater(max(stretches),.001)
        self.assertFalse(m.active)

    def test_screen_edges_bounce_and_negative_coordinates_work(self):
        m=self.thrown();m.x=-255;m.y=-150;m.vx=700;m.bounds=(-500,-300,-252,-52)
        m.step(.02)
        self.assertLess(m.vx,0)
        for _ in range(300):
            m.step(1/60)
            self.assertTrue(-500<=m.x<=-252 and -300<=m.y<=-52)
        self.assertFalse(m.active)

    def test_old_velocity_and_same_timestamp_do_not_create_a_throw(self):
        m=DragMotion();m.begin((0,0),(0,0),1)
        m.aim((100,0),(100,0),1)
        m.release(1,(0,0,500,500));self.assertFalse(m.flying)
        m=self.thrown();m.begin((100,100),(100,100),2)
        m.aim((200,100),(200,100),2.05)
        m.release(2.3,(0,0,500,500));self.assertFalse(m.flying)

    def test_tick_rate_and_delayed_tick_remain_stable(self):
        a,b=self.thrown(),self.thrown()
        for _ in range(60):a.step(1/60)
        for _ in range(30):b.step(1/30)
        self.assertAlmostEqual(a.x,b.x,places=5)
        b.step(20)
        self.assertTrue(all(math.isfinite(v) for v in (b.x,b.y,b.angle,b.stretch)))
        self.assertLessEqual(abs(b.angle),14)

    def test_regrab_cancels_previous_inertia(self):
        m=self.thrown();m.begin((200,150),(220,160),10)
        for _ in range(10):m.step(1/60)
        self.assertEqual((m.x,m.y),(200,150));self.assertFalse(m.flying)

if __name__=='__main__':unittest.main(verbosity=2)
