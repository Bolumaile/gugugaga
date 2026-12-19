"""Story clips: actual assets, small rendering, cold UI playback and direct handoffs."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt
from sequence_loading_check import APP, A, D, make_pet, close_pet, spin
from core.rig import Rig
from core.sequence_catalog import SPECS, runtime_sequence_files, validate_metadata

STORIES = {
    'practice_fierce': '练习凶一点',
    'self_award': '给自己颁奖',
    'keep_cloud': '留住一朵云',
    'sneak_cake': '偷偷吃一口',
    'wait_bloom': '等一朵花开',
    'treasure_paper': '纸团也有好位置',
    'rehearse_hello': '排练了很久的招呼',
    'timely_rain': '小雨停得太及时',
    'draw_heart': '画一颗心给你',
    'share_cookie': '饼干分你一半',
    'stretch_cheese': '拉得太长的芝士',
    'sour_orange': '酸到装不住',
    'hot_bun': '烫嘴也舍不得',
    'last_popcorn': '最后一颗爆米花',
    'cotton_kiss': '棉花糖亲了脸',
    'perfect_pudding': '布丁必须端正',
    'pancake_flip': '煎饼翻面挑战',
    'crooked_bow': '蝴蝶结不听话',
    'paint_accident': '小画家的最后一笔',
    'heavy_pumpkin': '其实拿不动',
    'not_scared': '我没有被吓到',
    'almost_magic': '魔术差一点成功',
    'extra_drink': '多准备了一份',
    'borrow_courage': '借你一点勇气',
    'hidden_bouquet': '花束藏不住',
    'stamp_today': '给今天画个句号',
    'pillow_check': '睡前检查小枕头',
    'bottle_wish': '把愿望折起来',
    'shadow_friend': '影子怎么学我',
    'bubble_mirror': '抓到的是自己',
    'shell_secret': '贝壳里的秘密',
    'crooked_tower': '积木歪了也很好',
    'plane_returns': '纸飞机飞回来',
    'tiny_balloon': '没吹起来的气球',
    'cream_secret': '先舔一下奶油',
    'endless_noodle': '面条怎么还没完',
    'big_rice_ball': '这一口有点大',
    'donut_spot': '给甜甜圈挑位置',
    'eraser_line': '橡皮屑也要排队',
    'tiny_shop': '小小营业员',
    'upside_book': '这一页看懂了',
    'measure_today': '量一下今天',
    'tiny_conductor': '指挥一场大音乐',
    'rest_before_trip': '出发前已经累了',
    'light_weight': '重量级选手',
    'crumb_detective': '侦探找到答案了',
    'seat_for_you': '给你留个位置',
    'icecream_offer': '你也来一口吗',
    'bad_mood_bin': '接住你的坏心情',
    'quiet_applause': '悄悄给你鼓掌',
    'ladybug_guest': '瓢虫选中了我',
    'leaf_fan': '落叶的正确用途',
    'snail_patience': '蜗牛慢慢来',
    'precious_pebble': '一颗石头的待遇',
    'self_comfort': '今天也辛苦了',
    'worry_drawer': '烦恼暂时下班',
    'tomorrow_candy': '给明天留一颗糖',
    'dream_blanket': '把好梦铺平',
}


def inspect_story_assets(folder, readers):
    # Never consult the optional playback cache for provenance. Keep one
    # directory in flight. SHA and PNG verification consume the same bytes.
    provenance = json.loads((folder/'runtime-provenance.json').read_text(encoding='utf-8'))
    actual = {'meta.json': hashlib.sha256((folder/'meta.json').read_bytes()).hexdigest()}
    pending = {p: readers.submit(p.read_bytes) for p in sorted(folder.glob('*.png'))}

    def read_source(path):
        content = pending.pop(path).result()
        actual[path.name] = hashlib.sha256(content).hexdigest()
        return content

    meta, files = validate_metadata(folder, deep=True, read_frame=read_source)
    if pending:
        raise ValueError(f'Unverified PNGs in {folder.name}: {list(pending)}')
    return meta, files, provenance['outputs'], actual


class ClipSnapshot:
    """Only the current warm story. Never reuse frames for the cold UI test."""
    def __init__(self, rig, name, frames):
        self.name = name
        self.key = rig._seq_meta[name]['cache_key']
        self.frames = tuple((im.mode, im.size, im.tobytes()) for im in frames)

    def restore(self, rig, name):
        if name != self.name or rig._seq_meta[name]['cache_key'] != self.key:
            raise ValueError(f'Cannot share different sources or rendering sizes: {name}')
        frames = []
        for mode, size, pixels in self.frames:
            image = Image.frombytes(mode, size, pixels)
            if image.tobytes() != pixels:
                raise ValueError(f'Frame pixels changed: {name}/{len(frames)}')
            frames.append(image)
        rig._seq_pre.clear()
        rig.seqs[name] = frames


def start_inspections(owner):
    # One coordinator keeps reads local to a single clip. Only disk and PIL
    # work is concurrent with the GUI tests, never Qt or unittest assertions.
    readers = ThreadPoolExecutor(max_workers=8)
    coordinator = ThreadPoolExecutor(max_workers=1)
    owner.addClassCleanup(readers.shutdown)
    owner.addClassCleanup(coordinator.shutdown)
    started = time.monotonic()
    def inspect(name):
        before = time.monotonic()
        data = inspect_story_assets(Path(D.RIG_DIR)/'seq'/name, readers)
        print(f'RAW {name} {time.monotonic()-before:.3f}s at {time.monotonic()-started:.2f}s', flush=True)
        return data
    return {name: coordinator.submit(inspect, name)
            for name in STORIES}


class InspectionChecks(unittest.TestCase):
    def test_interleave_preserves_coverage_and_individual_runs(self):
        loader = unittest.TestLoader()
        base = loader.loadTestsFromTestCase(StoryActionChecks)
        grouped = list(load_tests(loader, base, None))
        for original in base:
            method = original._testMethodName
            cases = [case for case in grouped if case._testMethodName == method]
            if method in WARM_CHECKS:
                self.assertEqual([case.story for case in cases], list(STORIES))
            else:
                self.assertEqual(cases, [original])
            one = unittest.TestSuite([original])
            self.assertIs(load_tests(loader, one, None), one)
            self.assertIsNone(original.story)
        ordered = [(case.story, case._testMethodName) for case in grouped if case.story]
        self.assertEqual(ordered, [(name, method) for name in STORIES for method in WARM_CHECKS])

    def test_deep_inspection_reads_each_source_once_and_rejects_corruption(self):
        with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=2) as readers:
            folder = Path(tmp)
            meta = dict(count=3, fps=12, box=[0, 0, 12, 12])
            (folder/'meta.json').write_text(json.dumps(meta), encoding='utf-8')
            frames = [folder/f'f_{i:02}.png' for i in range(3)]
            for i, path in enumerate(frames):
                Image.new('RGBA', (12, 12), (i, 24, 33, 255)).save(path)
            expected = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in [*frames, folder/'meta.json']}
            (folder/'runtime-provenance.json').write_text(json.dumps(dict(outputs=expected)))
            opens = []
            original = Path.open

            def observe(path, *args, **kwargs):
                if path.suffix == '.png':
                    opens.append(path)
                return original(path, *args, **kwargs)

            original_open = open

            def observe_pil(path, *args, **kwargs):
                if isinstance(path, (str, Path)) and Path(path).suffix == '.png':
                    opens.append(Path(path))
                return original_open(path, *args, **kwargs)

            with patch.object(Path, 'open', observe), patch('builtins.open', observe_pil):
                result = inspect_story_assets(folder, readers)
            self.assertCountEqual(opens, frames)
            self.assertEqual(result, (meta, frames, expected, expected))
            Image.new('RGBA', (12, 12), (9, 8, 7, 255)).save(frames[1])
            self.assertNotEqual(inspect_story_assets(folder, readers)[3], expected)
            Image.new('RGBA', (13, 12)).save(frames[1])
            with self.assertRaisesRegex(ValueError, 'Inconsistent image dimensions'):
                inspect_story_assets(folder, readers)
            damaged = bytearray(frames[2].read_bytes())
            damaged[damaged.index(b'IDAT') + 6] ^= 1
            frames[1].write_bytes(damaged)
            with self.assertRaises((OSError, SyntaxError, ValueError)):
                inspect_story_assets(folder, readers)

    def test_snapshot_isolated_and_rejects_mismatched_rig(self):
        from types import SimpleNamespace
        rig = SimpleNamespace(_seq_meta={'clip': {'cache_key': 'k'}}, seqs={}, _seq_pre={})
        original = [Image.new('RGBA', (4, 3), (1, 2, 3, 4))]
        snap = ClipSnapshot(rig, 'clip', original)
        original[0].putpixel((1, 1), (44, 55, 66, 77))
        snap.restore(rig, 'clip')
        self.assertEqual(rig.seqs['clip'][0].getpixel((1, 1)), (1, 2, 3, 4))
        rig.seqs['clip'][0].putpixel((1, 1), (44, 22, 66, 55))
        snap.restore(rig, 'clip')
        self.assertEqual(rig.seqs['clip'][0].getpixel((1, 1)), (1, 2, 3, 4))
        rig._seq_meta['clip']['cache_key'] = 'changed'
        with self.assertRaises(ValueError):
            snap.restore(rig, 'clip')


WARM_CHECKS = (
    'test_every_frame_visible_and_uncropped_at_180',
    'test_new_stories_handoff_in_both_directions_without_idle_or_rewards',
    'test_story_can_be_interrupted_without_replaying_props',
)


class StoryActionChecks(unittest.TestCase):
    story = None

    def __str__(self):
        return super().__str__() + (f' [{self.story}]' if self.story else '')

    @classmethod
    def setUpClass(cls):
        cls.hosts = {}
        cls.snapshot = None
        cls.render_rig = None
        cls.factories = {factory().name: factory for _, factory in A.MENU_LIVE}
        cls.inspections = start_inspections(cls) if __name__ == '__main__' and len(sys.argv)==1 else None

    @classmethod
    def tearDownClass(cls):
        cls.hosts.clear()
        cls.render_rig = cls.snapshot = None

    def setUp(self):
        self.names = (self.story,) if self.story else STORIES
        method = self._testMethodName
        self.first = method not in self.hosts
        if self.first:
            host = make_pet()
            host.show()
            self.hosts[method] = host
            self.addClassCleanup(close_pet, host)
        self.pet = self.hosts[method]
        if self.story and method == WARM_CHECKS[0]:
            type(self).snapshot = None
        elif self.story and self.snapshot is not None:
            self.snapshot.restore(self.pet.rig, self.story)
        if self.story and method == WARM_CHECKS[-1]:
            type(self).snapshot = None

    def test_complete_assets_timing_provenance_and_effect_policy(self):
        packaged = defaultdict(set)
        for path in runtime_sequence_files(Path(D.RIG_DIR)):
            packaged[path.parent.name].add(path.name)
        inspections = self.inspections or start_inspections(type(self))
        for name in STORIES:
            with self.subTest(action=name):
                self.assertIn(name, SPECS)
                self.assertEqual(SPECS[name].state, 'experimental')
                meta, files, expected, actual = inspections[name].result()
                self.assertEqual(len(files), 193)
                self.assertAlmostEqual(meta['count']/meta['fps'], 8.016667, places=5)
                self.assertEqual([p.name for p in files], [f'f_{i:02d}.png' for i in range(193)])
                self.assertEqual(set(expected), {p.name for p in files}|{'meta.json'})
                for filename, digest in expected.items():
                    self.assertEqual(actual[filename], digest, filename)
                self.assertEqual(len(packaged[name]), 194)
                self.assertEqual(packaged[name], set(expected))
                action = self.factories[name]()
                self.assertEqual(action.count, 193)
                self.assertFalse(action.loop)
                self.assertFalse(action.record_effect)
                self.assertLessEqual(meta['fit_box'][3]-meta['fit_box'][1], 361)

    def test_every_frame_visible_and_uncropped_at_180(self):
        if self.render_rig is None:
            type(self).render_rig = Rig(D.RIG_DIR, work_h=180, lazy_seqs=True, runtime_mode=True)
        rig = self.render_rig
        envelope = D.GugugagaSkel._load_envelope((rig.canvas_h, rig.canvas_w))
        self.assertIsNotNone(envelope)
        for name in self.names:
            with self.subTest(action=name):
                self.assertEqual(len(rig.load_seq(name)), 193)
                if self.story:
                    type(self).snapshot = ClipSnapshot(rig, name, rig.seqs[name])
                for index in range(193):
                    image = rig.render({'__frame':dict(seq=name,idx=index,alpha=1,only=1)})
                    alpha = np.asarray(image)[...,3]
                    self.assertGreater(int((alpha>0).sum()), 3000)
                    self.assertFalse(((alpha>0)&~envelope).any(), (name,index))
                    self.assertFalse(alpha[0].any() or alpha[-1].any() or alpha[:,0].any() or alpha[:,-1].any(),
                                     (name,index,'window boundary clipping'))
                rig.seqs[name] = None

    def test_both_menus_cold_playback_and_preview_controls(self):
        with patch.object(D.QSystemTrayIcon, 'show'):
            tray = D.build_tray(APP, self.pet)
        self.addCleanup(tray.deleteLater)
        for menu in (self.pet.menu, tray.contextMenu()):
            submenu = next(row.menu() for row in menu.actions() if row.text()=='动作')
            labels = {row.text() for row in submenu.actions()}
            self.assertTrue(set(STORIES.values()).issubset(labels))
        self.pet.cfg.update(continuous_play=True, auto_play=True)
        panel = self.pet.open_controls('actions')
        for name in STORIES:
            with self.subTest(action=name):
                started = time.monotonic()
                self.pet.do_action(self.factories[name])
                self.assertTrue(spin(lambda: getattr(self.pet.engine.action,'name',None)==name, seconds=5))
                self.assertLess(time.monotonic()-started,5)
                loaded = time.monotonic()
                desktop = self.pet.engine.action
                index = next(i for i in range(panel.action_list.count())
                             if panel.action_list.item(i).data(Qt.UserRole)==name)
                panel.action_list.setCurrentRow(index)
                self.assertTrue(spin(lambda: getattr(panel.preview_action,'name',None)==name))
                self.assertIs(self.pet.engine.action, desktop)
                self.assertTrue(panel.auto_action.isEnabled())
                panel.auto_action.setChecked(False)
                self.assertIn(name,self.pet.cfg['disabled_auto_actions'])
                panel.auto_action.setChecked(True)
                self.assertNotIn(name,self.pet.cfg['disabled_auto_actions'])
                print(f'UI {name} load={loaded-started:.3f}s controls={time.monotonic()-loaded:.3f}s',flush=True)
        panel.close()
        self.assertIsNone(self.pet._preview_sequence)

    def test_new_stories_handoff_in_both_directions_without_idle_or_rewards(self):
        pool = dict(self.pet.CONTINUOUS_PLAY_SEQS)
        self.assertTrue(set(STORIES).issubset(pool))
        # Interleaved cases reuse this host. Restore the full catalogue even
        # when an assertion fails partway through the two-action exercise.
        self.addCleanup(setattr, self.pet, 'CONTINUOUS_PLAY_SEQS',
                        self.pet.CONTINUOUS_PLAY_SEQS)
        self.pet.cfg.update(auto_play=True,continuous_play=True)
        for name in self.names:
            with self.subTest(action=name):
                self.pet.rig.load_seq(name)
                self.pet.rig.load_seq('wave')
                self.pet.CONTINUOUS_PLAY_SEQS = ((name,pool[name]),('wave',pool['wave']))
                self.pet._continuous_next = None
                self.pet._continuous_played.clear()
                self.pet.do_action(pool['wave'])
                with patch.object(self.pet.state,'add') as add:
                    for expected in (name,'wave',name,'wave'):
                        current = self.pet.engine.action
                        current.elapsed=current.duration-current.FADE-.01
                        self.pet.engine.step(0); self.pet._render()
                        before=self.pet._frame.copy()
                        self.pet._maybe_idle_play(.016)
                        self.assertEqual(self.pet.engine.action.name,expected)
                        self.pet.engine.step(0); self.pet._render()
                        self.assertEqual(self.pet._frame,before)
                        self.pet.engine.step(.2); self.pet._render()
                        self.assertEqual(self.pet.engine.nested()['__frame']['seq'],expected)
                    add.assert_not_called()

    def test_story_can_be_interrupted_without_replaying_props(self):
        from drag_wiring_check import press, move, release
        from PySide6.QtCore import QPoint
        if self.first:
            self.pet.rig.load_seq('drag_held')
        for name in self.names:
            with self.subTest(action=name):
                self.assertIn(name,self.factories)
                self.pet.rig.load_seq(name)
                self.pet.do_action(self.factories[name]); self.pet.engine.step(.5)
                self.assertEqual(self.pet.engine.action.name, name)
                self.pet.hide(); self.pet.show(); self.pet.engine.step(.2)
                self.assertNotEqual(getattr(self.pet.engine.action,'name',None),name)
                self.pet.do_action(self.factories[name])
                self.assertEqual(self.pet.engine.action.name, name)
                self.pet._sleep_now()
                self.assertTrue(self.pet.sleeping)
                self.assertNotEqual(getattr(self.pet.engine.action,'name',None),name)
                self.pet.do_action(self.factories[name])
                self.assertEqual(self.pet.engine.action.name, name)
                point=self.pet.mapToGlobal(QPoint(self.pet.width()//2,self.pet.height()//2))
                press(self.pet,point.x(),point.y());move(self.pet,point.x()+30,point.y()+15)
                self.assertEqual(self.pet.engine.action.name,'drag_held')
                release(self.pet,point.x()+30,point.y()+15)
                self.pet.engine.step(1)
                self.assertNotEqual(getattr(self.pet.engine.action,'name',None),name)


def load_tests(loader, tests, pattern):
    """Interleave only warm checks. Cold playback and direct runs stay intact."""
    def flatten(items):
        for test in items:
            if isinstance(test, unittest.TestSuite):
                yield from flatten(test)
            else:
                yield test

    cases = list(flatten(tests))
    warm = [case for case in cases if type(case) is StoryActionChecks
            and case._testMethodName in WARM_CHECKS]
    if sorted(c._testMethodName for c in warm) != sorted(WARM_CHECKS):
        return tests
    result = unittest.TestSuite()
    for case in cases:
        if case is warm[0]:
            for name in STORIES:
                for method in WARM_CHECKS:
                    check = StoryActionChecks(method)
                    check.story = name
                    result.addTest(check)
        elif case not in warm:
            result.addTest(case)
    return result


if __name__=='__main__':
    if len(sys.argv)==1:
        # Collect all inspection results after exercising the UI. Discovery
        # still runs every test, including any added in the future.
        def test_order(left, right):
            def key(name):
                return (name == 'test_complete_assets_timing_provenance_and_effect_policy', name)
            return (key(left)>key(right)) - (key(left)<key(right))
        unittest.defaultTestLoader.sortTestMethodsUsing = test_order
    unittest.main(verbosity=2)
