"""Real GUI and queued-worker contracts for resource readiness and cancellation."""
import os
import io
import tempfile
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from PIL import Image
import gugugaga_skel as D
from core import actions_skel as A
from core.sequence_loader import SequenceLoader
from core.rig import Rig, decode_sequence
from core.sequence_catalog import frame_files
from core.sequence_pack import build_pack, frame_reader, PACK_NAME

APP=QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


def spin(predicate,seconds=4):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        APP.processEvents()
        if predicate():
            return True
        time.sleep(.002)
    return bool(predicate())


def make_pet():
    with patch.object(D.QTimer,'singleShot'):
        pet=D.GugugagaSkel(dict(D.DEFAULT_CONFIG,bubble=False,auto_play=False,continuous_play=False,
                               idle_talk=False,companion=False,sleep_after=0))
    pet.timer.stop();pet.gaze_timer.stop()
    pet._greeted=True
    return pet


def close_pet(pet):
    pet.timer.stop();pet.gaze_timer.stop();pet.stop_warmup();pet.bubble.close();pet.close()


class RendererContract(unittest.TestCase):
    def test_story_pack_uses_bounded_sequential_reads(self):
        # Measure physical read requests below the Python buffer. One request
        # per ZIP header or frame can starve playback during other USB reads.
        requests = []
        class MeteredFile(io.FileIO):
            def readinto(self, buffer):
                requests.append(len(buffer))
                return super().readinto(buffer)

        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory)/f'f_{i:02d}.png' for i in range(193)]
            for i, path in enumerate(paths):
                path.write_bytes(bytes([i]) * (96*1024))
            self.assertTrue(build_pack(directory, paths))
            original = io.open
            def metered(file, mode='r', buffering=-1, *args, **kwargs):
                if mode == 'rb' and Path(file).name == PACK_NAME:
                    size = io.DEFAULT_BUFFER_SIZE if buffering == -1 else buffering
                    return io.BufferedReader(MeteredFile(file, 'rb'), size)
                return original(file, mode, buffering, *args, **kwargs)

            with patch('io.open', side_effect=metered), frame_reader(directory, paths) as read:
                for i, path in enumerate(paths):
                    self.assertEqual(read(path), bytes([i]) * (96*1024))
            self.assertTrue(requests)
            self.assertLessEqual(len(requests), 25)
            self.assertLessEqual(max(requests), 2*1024*1024)

    def test_read_cache_uses_identical_pixels_without_opening_each_png(self):
        with tempfile.TemporaryDirectory() as directory:
            for index in range(12):
                Image.new('RGBA',(7,5),(index,20,30,index*20)).save(Path(directory)/f'f_{index:02d}.png')
            meta=dict(dir=directory,box=(0,0,7,5),store=(5,3))
            reference=[im.tobytes() for im in decode_sequence(meta)]
            self.assertTrue(build_pack(directory,frame_files(directory)))
            original=Path.read_bytes
            def cached_only(path):
                if path.suffix=='.png':raise AssertionError('Read cache reopened a PNG')
                return original(path)
            with patch.object(Path,'read_bytes',cached_only):
                self.assertEqual([im.tobytes() for im in decode_sequence(meta)],reference)

    def test_stale_and_corrupt_read_caches_fall_back_to_current_pngs(self):
        with tempfile.TemporaryDirectory() as directory:
            image=Path(directory)/'f_00.png'
            Image.new('RGBA',(4,4),'red').save(image)
            meta=dict(dir=directory,box=(0,0,4,4),store=(4,4))
            self.assertTrue(build_pack(directory,frame_files(directory)))
            old=image.stat()
            Image.new('RGBA',(4,4),'blue').save(image)
            os.utime(image,ns=(old.st_atime_ns,old.st_mtime_ns+2_000_000_000))
            self.assertEqual(decode_sequence(meta)[0].getpixel((0,0)),(0,0,255,255))
            (Path(directory)/PACK_NAME).write_bytes(b'broken zip')
            self.assertEqual(decode_sequence(meta)[0].getpixel((0,0)),(0,0,255,255))

    def test_many_small_file_reads_fit_the_existing_click_deadline(self):
        # Slow per-file storage must not turn 193 small reads into a lost click.
        with tempfile.TemporaryDirectory() as directory:
            for index in range(193):
                Image.new('RGBA',(4,4),(index,12,34,255)).save(Path(directory)/f'f_{index:02d}.png')
            original=Image.open
            def delayed_open(path,*args,**kwargs):
                time.sleep(.03)
                return original(path,*args,**kwargs)
            start=time.monotonic()
            with patch('core.rig.Image.open',side_effect=delayed_open):
                frames=decode_sequence(dict(dir=directory,box=(0,0,4,4),store=(4,4)))
            self.assertLess(time.monotonic()-start,5)
            self.assertEqual([im.getpixel((0,0))[0] for im in frames],list(range(193)))

    def test_cancelled_frame_reads_publish_no_partial_sequence(self):
        with tempfile.TemporaryDirectory() as directory:
            for index in range(12):
                Image.new('RGBA',(4,4),(index,12,34,255)).save(Path(directory)/f'f_{index:02d}.png')
            cancelled=threading.Event()
            meta=dict(dir=directory,box=(0,0,4,4),store=(4,4),
                      _decoded_progress=lambda value:cancelled.set())
            self.assertIsNone(decode_sequence(meta,cancelled.is_set))

    def test_runtime_defers_skeletal_images_but_preserves_fallback_pixels(self):
        reference=Rig(str(ROOT/'rig'),work_h=260,lazy_seqs=True)
        original=Image.open
        legacy={name+'.png' for name in reference.order}
        def no_legacy_image(path,*args,**kwargs):
            if Path(path).name in legacy:
                raise AssertionError('runtime constructor decoded an unused skeletal layer')
            return original(path,*args,**kwargs)
        with patch('core.rig.Image.open',side_effect=no_legacy_image):
            runtime=Rig(str(ROOT/'rig'),work_h=260,lazy_seqs=True,runtime_mode=True)
            pet=make_pet()
            self.addCleanup(close_pet,pet)
            pet._set_render_height(260)
            self.assertEqual(pet._frame,D._qimage_from_pil(pet.rig.render(pet.engine.nested())))
        for pose in ({}, {'head': {'rot': 12}}, {'arm_l': {'rot': -65}}, {}):
            with self.subTest(pose=pose):
                self.assertEqual(runtime.render(pose).tobytes(),reference.render(pose).tobytes())

    def test_real_host_render_does_not_load_png_sequence_synchronously(self):
        pet=make_pet()
        self.addCleanup(close_pet,pet)
        pet.engine.play(A.wave_video(),force=True)
        pet.engine.step(.1)
        self.assertIsNone(pet.rig.seqs['wave'])
        with patch.object(pet.rig,'load_seq',side_effect=AssertionError('GUI performed sync sequence IO')):
            pet._render()


class LoaderContracts(unittest.TestCase):
    def setUp(self):
        self.rig=Rig(str(ROOT/'rig'),work_h=180,lazy_seqs=True,runtime_mode=True)
        self.loaders=[]
        self.gates=[]
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for gate in self.gates:
            gate.set()
        for loader in self.loaders:
            self.assertTrue(loader.close(timeout=3))
        APP.processEvents()

    def loader(self,decoder,workers=1):
        loader=SequenceLoader(self.rig,decoder,max_workers=workers)
        self.loaders.append(loader)
        return loader

    def gate(self):
        gate=threading.Event()
        self.gates.append(gate)
        return gate

    def test_repeated_requests_load_once_and_gui_heartbeat_continues(self):
        gate=self.gate();started=threading.Event();calls=[];heartbeats=[]
        def decode(meta,cancel):
            calls.append(threading.get_ident());started.set();gate.wait(3)
            return [Image.new('RGBA',meta['store'])]
        loader=self.loader(decode)
        timer=QTimer();timer.timeout.connect(lambda:heartbeats.append(1));timer.start(5)
        try:
            loader.request('wave');loader.request('wave');loader.request('wave')
            self.assertTrue(started.wait(1))
            self.assertTrue(spin(lambda:len(heartbeats)>=5))
            self.assertEqual(len(calls),1)
            self.assertIsNone(self.rig.seqs['wave'])
            gate.set()
            self.assertTrue(spin(lambda:loader.status('wave')=='ready'))
            self.assertNotEqual(calls[0],threading.get_ident())
        finally:
            timer.stop()

    def test_results_publish_on_gui_thread(self):
        threads=[]
        loader=self.loader(lambda m,c:[Image.new('RGBA',m['store'])])
        loader.ready.connect(lambda name:threads.append(threading.get_ident()))
        loader.request('wave')
        self.assertTrue(spin(lambda:bool(threads)))
        self.assertEqual(threads,[threading.get_ident()])

    def test_later_urgent_request_precedes_background_queue(self):
        gate=self.gate();started=threading.Event();order=[]
        def decode(meta,cancel):
            name=Path(meta['dir']).name;order.append(name)
            if name=='wave':started.set();gate.wait(3)
            return [Image.new('RGBA',meta['store'])]
        loader=self.loader(decode)
        loader.request('wave');self.assertTrue(started.wait(1))
        loader.request('hop',priority=0);loader.request('peek',priority=100)
        gate.set()
        self.assertTrue(spin(lambda:loader.idle))
        self.assertEqual(order,['wave','peek','hop'])

    def test_old_generation_cannot_write_into_new_rig(self):
        gate=self.gate();started=threading.Event()
        def decode(meta,cancel):
            started.set();gate.wait(3)
            return [Image.new('RGBA',meta['store'])]
        loader=self.loader(decode)
        loader.request('wave');self.assertTrue(started.wait(1))
        new=Rig(str(ROOT/'rig'),work_h=260,lazy_seqs=True,runtime_mode=True)
        loader.replace_rig(new)
        gate.set()
        self.assertTrue(spin(lambda:loader.idle))
        self.assertIsNone(new.seqs['wave'])
        self.assertIsNone(self.rig.seqs['wave'])

    def test_failure_is_cached_and_explicit_retry_can_recover(self):
        calls=[]
        def decode(meta,cancel):
            calls.append(1)
            if len(calls)==1:raise OSError('bad PNG')
            return [Image.new('RGBA',meta['store'])]
        loader=self.loader(decode)
        loader.request('wave');self.assertTrue(spin(lambda:loader.status('wave')=='failed'))
        loader.request('wave');loader.request('wave')
        self.assertEqual(len(calls),1)
        loader.request('wave',retry=True)
        self.assertTrue(spin(lambda:loader.status('wave')=='ready'))
        self.assertEqual(len(calls),2)

    def test_close_retains_running_worker_until_it_finishes(self):
        gate=self.gate();started=threading.Event()
        def decode(meta,cancel):
            started.set();gate.wait(3)
            return None
        loader=self.loader(decode)
        loader.request('wave');self.assertTrue(started.wait(1))
        self.assertFalse(loader.close(timeout=.01))
        self.assertTrue(loader.workers_running)
        gate.set()
        self.assertTrue(spin(lambda:not loader.workers_running))
        self.assertTrue(loader.close(timeout=1))


class PendingPlaybackContracts(unittest.TestCase):
    def setUp(self):
        self.pet=make_pet()
        self.pet.show()
        self.gate=threading.Event()
        self.addCleanup(self.cleanup)
        def decode(meta,cancel):
            self.gate.wait(3)
            return [Image.new('RGBA',meta['store'])]
        self.pet._loader.decoder=decode

    def cleanup(self):
        self.gate.set()
        close_pet(self.pet)
        APP.processEvents()

    def release(self):
        self.gate.set()
        self.assertTrue(spin(lambda:self.pet._loader.idle))

    def evict_interactions(self, *names):
        cache=self.pet._loader.cache
        cache.pinned.clear()
        for name in names:
            self.pet.rig.load_seq(name)
        budget=cache.budget
        cache.budget=1
        self.assertTrue(cache.trim())
        cache.budget=budget
        self.assertTrue(all(self.pet.rig.seqs[name] is None for name in names))

    def test_evicted_head_action_reloads_without_blocking_and_records_actual_start(self):
        self.evict_interactions('patpat','shy_peek')
        self.pet._react_click('head')
        self.assertIsNotNone(self.pet._pending_action)
        self.assertEqual(self.pet._pending_action['action'].name,'patpat')
        self.assertNotIn('head',self.pet._click_last)
        self.release()
        self.assertEqual(self.pet.engine.action.name,'patpat')
        self.assertEqual(self.pet._click_last['head'],'patpat')

    def test_rapid_click_cancels_evicted_action_waiting_to_play(self):
        self.evict_interactions('patpat','shy_peek')
        self.pet._react_click('head')
        self.assertIsNotNone(self.pet._pending_action)
        self.pet._react_click('head',rapid=True)
        self.release()
        self.assertIsNone(self.pet._pending_action)
        self.assertNotEqual(self.pet.engine.action.name,'patpat')
        self.assertNotIn('head',self.pet._click_last)

    def test_evicted_drag_animation_rejoins_only_while_still_held(self):
        self.evict_interactions('drag_held')
        self.pet.dragging=True;self.pet.drag_moved=True
        self.pet._drag_hold_start()
        self.assertEqual(self.pet._loader.status('drag_held'),'loading')
        self.assertIsNone(self.pet._drag_seq())
        self.release()
        self.assertIsNotNone(self.pet._drag_seq())

    def test_evicted_drag_does_not_start_after_drop_or_hide(self):
        for end in ('drop','hide'):
            with self.subTest(end=end):
                self.pet.show();self.pet.engine.stop_action()
                self.evict_interactions('drag_held');self.gate.clear()
                self.pet.dragging=True;self.pet.drag_moved=True
                self.pet._drag_hold_start()
                self.assertEqual(self.pet._loader.status('drag_held'),'loading')
                if end=='drop':self.pet.dragging=False
                else:self.pet.hide()
                self.release()
                self.assertIsNone(self.pet._drag_seq())

    def test_only_latest_user_request_plays_and_effect_is_recorded_once(self):
        before=self.pet.state.energy
        self.pet.play(A.wave_video(),priority=D.Priority.CLICK,force=True)
        self.assertEqual(self.pet.state.energy,before)
        self.pet.play(A.sit_video(),priority=D.Priority.CLICK,force=True)
        self.release()
        self.assertEqual(self.pet.engine.action.name,'sit_down')
        self.assertNotEqual(self.pet.engine.action.name,'wave')
        self.assertEqual(self.pet.state.energy,before)  # sit has no registered action cost

    def test_ready_menu_choice_supersedes_earlier_cold_choice(self):
        self.pet.rig.load_seq('sit_down')
        self.pet.do_action(A.wave_video)
        self.pet.do_action(A.sit_video)
        chosen=self.pet.engine.action
        self.assertEqual(chosen.name,'sit_down')
        self.release()
        self.assertIs(self.pet.engine.action,chosen)

    def test_ready_lower_priority_action_preserves_waiting_user_choice(self):
        self.pet.rig.load_seq('sit_down')
        self.pet.do_action(A.wave_video)
        self.pet.play(A.sit_video(),priority=D.Priority.AUTONOMOUS,force=True)
        self.release()
        self.assertEqual(self.pet.engine.action.name,'wave')

    def test_expired_request_does_not_play_late(self):
        self.pet.play(A.wave_video(),priority=D.Priority.CLICK,force=True)
        self.pet._pending_action['expires']=time.monotonic()-1
        self.release()
        self.assertNotEqual(self.pet.engine.action.name,'wave')

    def test_ready_wave_is_charged_once_and_duplicate_notifications_do_not_restart(self):
        before=self.pet.state.energy
        action=A.wave_video()
        self.pet.play(action,priority=D.Priority.CLICK,force=True)
        self.release()
        self.assertIs(self.pet.engine.action,action)
        self.assertAlmostEqual(self.pet.state.energy,before-1.5)
        for _ in range(5):self.pet._on_sequence_ready('wave')
        self.assertIs(self.pet.engine.action,action)
        self.assertAlmostEqual(self.pet.state.energy,before-1.5)

    def test_hidden_fullscreen_dragged_and_sleeping_requests_do_not_play(self):
        for state in ('hidden','quiet','drag','sleep'):
            with self.subTest(state=state):
                self.pet.rig.seqs['wave']=None
                self.pet._loader._states['wave']='unloaded'
                self.pet.show();self.pet._quiet=False;self.pet.dragging=False;self.pet.sleeping=False
                self.gate.clear()
                self.pet.play(A.wave_video(),priority=D.Priority.CLICK,force=True)
                if state=='hidden':self.pet.hide()
                if state=='quiet':self.pet._quiet=True
                if state=='drag':self.pet.dragging=True
                if state=='sleep':self.pet.sleeping=True
                self.release()
                self.assertNotEqual(self.pet.engine.action.name,'wave')

    def test_rejected_lower_priority_action_does_not_consume_energy(self):
        self.pet.rig.load_seq('wave')
        self.pet.engine.play(A.blink_double(),force=True)
        self.pet.engine.action.priority=D.Priority.CLICK
        before=self.pet.state.energy
        self.assertFalse(self.pet.play(A.wave_video(),priority=D.Priority.AUTONOMOUS))
        self.assertEqual(self.pet.state.energy,before)

    def test_autonomous_request_cannot_replace_waiting_user_request(self):
        wave=A.wave_video()
        self.pet.play(wave,priority=D.Priority.CLICK,force=True)
        self.pet.play(A.typing_loop(),priority=D.Priority.AUTONOMOUS)
        self.assertIs(self.pet._pending_action['action'],wave)
        self.release()
        self.assertIs(self.pet.engine.action,wave)

    def test_waiting_typing_does_not_repeatedly_increase_affection(self):
        self.pet.engine.stop_action()
        self.pet.cfg['companion']=True
        now=time.time()
        self.pet.typing_until=now+10
        self.pet.last_keypress=now
        before=self.pet.state.affection
        for _ in range(10):self.pet._maybe_companion()
        self.assertEqual(self.pet.state.affection,before)
        self.release()
        self.assertIsNotNone(self.pet._typing_seq())
        self.assertAlmostEqual(self.pet.state.affection,before+.5)

    def test_turning_off_companion_during_cold_load_cancels_typing(self):
        self.pet.cfg.update(companion=True, auto_play=True)
        self.pet.last_keypress = time.time()
        self.pet.typing_until = self.pet.last_keypress + 10
        before = self.pet.state.affection
        self.pet._maybe_companion()
        self.assertEqual(self.pet._pending_action['action'].tag, 'typing')
        self.pet.cfg['companion'] = False
        self.release()
        self.assertIsNone(self.pet._typing_seq())
        self.assertIsNone(self.pet._pending_action)
        self.assertEqual(self.pet.state.affection, before)

    def test_resize_during_load_returns_without_waiting_for_old_worker(self):
        self.pet.play(A.wave_video(),priority=D.Priority.CLICK,force=True)
        old_generation=self.pet._loader.generation
        began=time.monotonic()
        self.pet._set_render_height(260)
        self.assertLess(time.monotonic()-began,1)
        self.assertGreater(self.pet._loader.generation,old_generation)
        self.assertIsNone(self.pet._pending_action)
        self.release()
        self.assertIsNone(self.pet.rig.seqs['wave'])

    def test_quit_defers_application_exit_until_owned_worker_finishes(self):
        started=threading.Event()
        def decode(meta,cancel):
            started.set();self.gate.wait(3)
            return None
        self.pet._loader.decoder=decode
        self.pet.play(A.wave_video(),priority=D.Priority.CLICK,force=True)
        self.assertTrue(started.wait(1))
        with patch.object(D.QApplication,'quit') as quit_app:
            began=time.monotonic();self.pet._quit()
            self.assertLess(time.monotonic()-began,.5)
            self.assertFalse(quit_app.called)
            self.gate.set()
            self.assertTrue(spin(lambda:quit_app.called))


if __name__=='__main__':
    unittest.main(verbosity=2)
