# -*- coding: utf-8 -*-
"""咕咕嘎嘎 桌宠 —— 骨骼版主程序。

和旧版 gugugaga.py 的关系:
  * **不共用动作系统**。旧版走"单张立绘 + 程序化通道"，新版走
    "单图切层 + 骨骼层级"（core/rig.py + core/anim_skel.py + core/actions_skel.py）。
  * **共用外壳**：气泡控件、台词库直接从 gugugaga.py 引入；主程序配置独立读写。
  * 旧版 gugugaga.py 原样保留，方便随时切回去对比。

渲染路径（每帧）:
    SkelEngine.step(dt)  →  扁平姿态
        └→ to_nested()   →  {bone: {chan}}
            └→ Rig.render()  →  PIL RGBA（含留白）
                └→ QImage   →  paintEvent 贴上窗口
"""
import json
import math
import os
import random
import sys
import time
import uuid

# numpy 自带的 scipy-openblas 在装载那一刻按逻辑核数预留线程栈（本机 20 核 → 光是
# `import numpy` 就提交 619 MB，而工作集只涨 12 MB：提了从来没人碰）。她的矩阵活全是
# 3×3（core/rig.py:779 一次 @、:1082 一次 inv），多线程一分好处也拿不到。
# 必须写在 `import numpy` **之前**——openblas 读这几个变量只读一次。台账 #60。
for _blas_env in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_blas_env, "1")

import numpy as np
from PySide6.QtCore import QPoint, Qt, QTimer, Slot, Signal, QEvent
from PySide6.QtGui import (QAction, QBitmap, QCursor, QGuiApplication, QColor, QPen,
                           QIcon, QImage, QPainter, QRegion)
from PySide6.QtWidgets import (QApplication, QMenu, QMessageBox,
                               QSystemTrayIcon, QWidget)

# ================================================================ 路径
def _app_root():
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


ROOT = _app_root()
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 外壳复用旧版（气泡 / 台词）；配置由本入口独立读写。
from gugugaga import LINES, Bubble, ASSETS, NAME                         # noqa: E402

from core.rig import Rig, blend_display_frames                  # noqa: E402
from core.anim import Priority                                  # noqa: E402
from core.anim_skel import IdleDrive, SkelEngine, blink_pose, depth_for_alpha, FrameSeq   # noqa: E402
from core import actions_skel as A                              # noqa: E402
from core.state import PetState, line_category                   # noqa: E402
from core.environment import check_required_assets              # noqa: E402
from core.config_store import ConfigStore, log_diagnostic, migrate_state, resolve_data_paths, normalize_settings   # noqa: E402
from core.focus_session import FocusSession
from core.context_companion import ContextCompanion, SceneQueue
from core.context_schedule import ContextSchedule, DAILY_KINDS
from core.sequence_catalog import CONTEXT_ACTIONS, SPECS
from core.action_choice import choose_action
from core.story_player import StoryAction, StoryMemory, discover as discover_stories, factories as story_factories
from core.window_geometry import capture_placement, clamp_position, fitted_height, restore_placement   # noqa: E402
from core.sequence_loader import SequenceLoader
from core.display_watch import DisplayWatch
from core.drag_motion import DragMotion, transform_frame
from core.impact_reaction import ImpactPolicy
from core.motion_preferences import PRESETS as MOTION_PRESETS
from core.flight_layout import FlightLayout, FlightScreen
from core.single_instance import acquire_process_instance, require_new_pet, register_pet
from core.single_instance import request_recall, start_recall_listener
from core.watcher import InputWatcher, is_fullscreen_video, system_idle_seconds, ensure_topmost   # noqa: E402

RIG_DIR = os.path.join(ROOT, "rig")

_DATA_PATHS = resolve_data_paths(ROOT, sys.executable, bool(getattr(sys, "frozen", False)))
CONFIG_PATH = str(_DATA_PATHS.config)
STATE_PATH = str(_DATA_PATHS.state)
_CONFIG_NOTICES = []
_CONFIG_SAVE_ERROR = None

DEFAULT_CONFIG = {
    "height": 180,            # 角色本体在屏幕上的像素高度（渲染分辨率 = 显示分辨率）
    "always_on_top": True,
    "bubble": True,
    "show_tray": True,
    "mask": True,             # 按 alpha 给窗口开洞，透明区不挡鼠标
    "idle_speed": 1.0,
    "idle_motion": True,       # 连续呼吸与轻晃，可在统一设置关闭
    "companion": True,         # 打字陪聊
    "typing_fps": 5.0,         # 陪打字时那几张定格的轮播帧率
    "typing_exit_after": 2.0,  # 停手多少秒后她离开键盘（回待机）
    "idle_talk": True,         # 偶尔自言自语
    # ↓ 三个数按开源调研（docs/research-desktop-pets-2026-09.md 第 4 节，clawd 的
    #   timings：idle 20s / yawn 60s / sleep 600s）校准过。原来 sleep_after=300 且
    #   "先打哈欠"挂在精力档 ≤1 上，两个条件互斥 ⇒ 整条困链在真实使用里演不到（#58）。
    # ★ 下面 `yawn_after` / `sleep_after` 读的是**整个桌面距最后一次输入**过了多久
    #   （`GetLastInputInfo`，键盘鼠标触摸都算），不是"多久没碰她"：正常用电脑时
    #   2 分钟不碰她太正常了，拿它当"该睡了"她一天能闭眼八回（用户原话，台账 #62）。
    #   "多久没碰她"这根线现在只管一件事：无聊动作池的间隔。
    "auto_play": True,         # 没人理她但电脑还在用时，自己演一条整帧动作
    "continuous_play": True,   # 普通动作直接接续，不经过待机间隔
    "auto_play_after": 24.0,   # 无聊多久开始演；下一次在她~两倍之间随机（定值=闹钟）
    "favorite_actions": [],
    "disabled_auto_actions": [],
    "category_weights": {},
    "scene_dates": {},
    "slingshot": True,
    "sling_guide": True,
    "impact_reactions": True,
    "motion": MOTION_PRESETS['normal'].copy(),
    "roaming_mode": "stay",
    "pass_key": "",
    "pass_hold": False,
    "visual_focus": False,
    "sleep_variant": "classic",
    "dream_words": False,
    "focus_minutes": 25,
    "break_minutes": 5,
    "tasks": [],
    "context_companion": True,
    "yawn_after": 60.0,        # 电脑冷了多少秒她自己打个哈欠（0 = 不打）
    "sleep_after": 90.0,       # 电脑冷了多少秒后睡着（0 = 不睡）
}

HEIGHT_MIN, HEIGHT_MAX = 180, 180


def load_config():
    global _CONFIG_NOTICES
    legacy = _DATA_PATHS.legacy_config if CONFIG_PATH == str(_DATA_PATHS.config) else None
    store = ConfigStore(CONFIG_PATH, DEFAULT_CONFIG, (HEIGHT_MIN, HEIGHT_MAX), legacy)
    cfg = store.load()
    _CONFIG_NOTICES = list(store.notices)
    for notice in _CONFIG_NOTICES:
        log_diagnostic(os.path.join(os.path.dirname(CONFIG_PATH),NAME+'_diagnostics.jsonl'),
                       'config_recovery',notice)
    return cfg


def save_config(cfg):
    """Compatibility entry for callers and isolated tests; expose a real success verdict."""
    global _CONFIG_SAVE_ERROR
    legacy = _DATA_PATHS.legacy_config if CONFIG_PATH == str(_DATA_PATHS.config) else None
    store = ConfigStore(CONFIG_PATH, DEFAULT_CONFIG, (HEIGHT_MIN, HEIGHT_MAX), legacy)
    ok = store.save(cfg)
    _CONFIG_SAVE_ERROR = store.error
    return ok


def _qimage_from_pil(im):
    """PIL RGBA -> QImage（拷贝一份，避免悬垂缓冲）"""
    w, h = im.size
    data = im.tobytes("raw", "RGBA")
    return QImage(data, w, h, w * 4, QImage.Format_RGBA8888).copy()


class _SeqWarmer:
    """Compatibility facade: prewarm through the prioritized, GUI-published loader."""
    PRIORITY = ("wave", "sit_down", "drag_held", "patpat", "shy_peek",
                "sleep_down", "doze_loop", "yawn", "typing_still",
                "stretch", "drink_water", "hop")
    MAX_PARALLEL = 4

    def __init__(self, rig, loader):
        self.rig = rig
        self.loader = loader

    def start(self):
        self.run()

    def run(self):
        names = sorted(self.rig.seqs, key=lambda n: (self.PRIORITY.index(n)
                       if n in self.PRIORITY else len(self.PRIORITY), n))
        for index, name in enumerate(names):
            # Prewarming stays background work regardless of catalog size.
            # Positive foreground priorities can evict ready interactions;
            # using len(names) accidentally crossed that boundary at 30 clips.
            self.loader.request(name, priority=-index)

    def isRunning(self):
        return not self.loader.idle

    def request_stop(self):
        self.loader.cancel_pending()

    def wait(self, milliseconds):
        return self.loader.close(milliseconds / 1000.0)


# ================================================================ 主窗口
class GugugagaSkel(QWidget):
    focus_settled = Signal(str, float)
    head_patted = Signal(int)
    screen_crossed = Signal(int)

    def __init__(self, cfg):
        require_new_pet()
        flags = Qt.FramelessWindowHint | Qt.Tool
        if cfg.get("always_on_top", True):
            flags |= Qt.WindowStaysOnTopHint
        super().__init__(None, flags)
        register_pet(self)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setWindowTitle(NAME)

        cfg = dict(cfg, height=DEFAULT_CONFIG['height'])
        self.cfg = cfg
        self._storage_errors_seen = set()
        self._storage_logged_errors = set()
        self.height_px = int(cfg.get("height", DEFAULT_CONFIG["height"]))

        # ---- 渲染与动画 ----
        # lazy_seqs=True：启动只装 19 张骨骼层，帧序列交给 _SeqWarmer 后台读。
        # 实测同步装两条序列（242 张 672x1250 PNG）会把启动从 0.5s 拖到 7.0s，
        # 用户双击后半天不见角色，会以为没启动而反复双击。
        self.rig = Rig(RIG_DIR, work_h=self.height_px, lazy_seqs=True, runtime_mode=True)
        self.engine = SkelEngine(IdleDrive(H=self.height_px))
        self.story_memory = StoryMemory()
        self._study = None
        self._study_session = None
        self.engine.on_finish = self._action_finished
        self._warmer = None
        self._loader = SequenceLoader(self.rig, max_workers=_SeqWarmer.MAX_PARALLEL)
        self.stories = discover_stories(self.rig)
        self.action_menu = tuple(A.MENU_LIVE) + story_factories(self.stories)
        if self.stories:
            self.CONTINUOUS_PLAY_SEQS += tuple((name,factory)
                for name,(_,factory) in zip(self.stories,story_factories(self.stories))
                if self.stories[name].key not in ('study','sleep'))
        self._loader.ready.connect(self._on_sequence_ready)
        self._loader.failed.connect(self._on_sequence_failed)
        self._prewarm_started = False
        self._pending_action = None
        self._continuous_next = None
        self._continuous_played = set()
        self._preview_sequence = None
        self._controls = None
        from core.notes import NoteStore
        self.notes = NoteStore(os.path.dirname(CONFIG_PATH))
        from core.plant_story import Plant
        self.plant = Plant(os.path.dirname(CONFIG_PATH))
        from core.companion_records import Records
        self.records = Records(os.path.dirname(CONFIG_PATH))
        self._flight_epoch = uuid.uuid4().hex
        self.focus_settled.connect(lambda key,seconds:self._record('focus',key,seconds))
        self.head_patted.connect(lambda count:self._record('pat',uuid.uuid4().hex,count))
        self.screen_crossed.connect(lambda key:self._record('cross',f'{self._flight_epoch}/{key}'))
        self.notes.unlink_missing(self.cfg.get('tasks', []))
        self.quick_notes = None
        self.focus = FocusSession()
        self.focus_task_id = None
        self.focus_task_title = ''
        self.focus_timer = QTimer(self)
        self.focus_timer.setInterval(1000)
        self.focus_timer.timeout.connect(self._focus_tick)
        self.context = ContextCompanion()
        self._scenes = SceneQueue(lambda: self.context.clock())
        self._scene_action = None
        self._scene_row = None
        self.schedule = ContextSchedule()
        self._bedtime_offered = False
        self.context_timer = QTimer(self)
        self.context_timer.setInterval(1000)
        self.context_timer.timeout.connect(self._context_tick)
        self.context_timer.timeout.connect(self._deadline_tick)
        self.context_timer.timeout.connect(self._visit_plant)
        self.context_timer.start()
        self._closing = False
        self._user_hidden = False
        self._hidden_was_ready = False
        self._temporary_hidden = False
        self._flag_changing = False
        self._visibility_generation = 0
        self._resume_sleep_hold = False
        self._sleep_story = self._sleep_bundle = None
        self._next_dream = float('inf')
        self.engine.idle.speed = float(cfg.get("idle_speed", 1.0))
        self.engine.idle.motion_enabled = bool(cfg.get('idle_motion', True))
        self._frame = None
        self._display_image = None
        self._handoff = None
        self._frame_alpha = None
        self._mask_bool = None      # 窗口可见区域缓存（= 静态包络，**不是**剪影）

        # ---- 交互状态 ----
        self.dragging = False
        self.drag_offset = QPoint()
        self.drag_start = QPoint()
        self.drag_moved = False
        self._drag_motion = DragMotion()
        self._roam_action = self._route = None
        self._roam_after = 0.
        self._roam_displaced = self._editing_note = False
        self._impacts = ImpactPolicy()
        self._impact_id = self._impact_played = None
        self._impact_kind = None
        self._sling_armed = False
        self._sling_pull = None
        self._story_press = None
        self._mask_motion = False
        self.click_times = []
        self._click_last = {}      # 每个部位"上次真播出去的是哪条"（轮换的锚点，按部位存）
        self.rapid_cooldown = 0.0
        self.last_interaction = time.time()
        self._greeted = False       # 见面挥一次手，只做一次（见 _greet_once）
        self._greet_left = 40       # 招呼没送出去就不算送过：序列没就绪/正忙时改期重试

        # ---- 内在状态（心情 / 精力 / 好感，跨进程持久）----
        self.state = PetState(STATE_PATH)
        self._drag_line_cd = 0.0
        self._save_cd = 20.0

        # ---- 自言自语 / 睡觉 / 无聊动作池 ----
        # （这里原本还有 auto_cooldown / walk_target / walk_speed，
        #   2026-09-29 随骨骼自主动作一起删；现在还她自主动作走的是整帧池子，
        #   见下面 `_maybe_idle_play`）
        self.idle_cooldown = random.uniform(14.0, 26.0)
        self._play_next_at = 0.0    # 下一次"自己演一条"最早什么时候（0 = 一闲下来就演）
        self._auto_last = None
        self._auto_started = {}
        self.sleeping = False
        self._sleep_gen = 0         # 每次入睡换一个代号：上一次前摇排队的档位从此作废
        self._yawn_pending = None   # 正在等她打完的哈欠（那个 Action 对象），None = 没排队
        self._lie_pending = None    # 正在等她趴下的那条 sleep_down，同上（一次入睡只排一回）
        self._doze = None           # 趴着打盹的常驻循环（永不自己结束，只能被叫停）
        self._asleep_at = 0.0       # 入睡那一刻：趴下要等眼睛那段前摇走完（见 _sleep_chain_step）
        self._yawn_at = 0.0         # 上一次真播出哈欠的时刻（0 = 没打过），用来一次闲置只打一个
        self._sleep_forced = False  # 这一觉是菜单里**点名**要睡的 → 不参与"电脑一动就醒"
        self._wake_sec = 0.0        # 入睡那一刻的阈值：醒只用它判，和入睡那条天然互斥

        # ---- 光标追视 ----
        self.gaze_timer = QTimer(self)
        self.gaze_timer.timeout.connect(self._poll_cursor)
        self.gaze_timer.start(33)
        self._last_cursor = QPoint(0, 0)
        # ---- 键盘联动 ----
        self.input_watcher = InputWatcher()
        self.typing_until = 0.0       # "正在连敲"的有效期（进场判据）
        self.last_keypress = 0.0      # 最后一次**真实按键**的时刻（常驻/退场判据）
        self._comp_said = 0.0         # 上次陪聊冒话的时刻（防一句一句催）
        self.last_activity = time.time()
        self._quiet = False
        self._quiet_check_left = 0.0

        # ---- 气泡 ----
        self.bubble = Bubble()
        self.bubble_owner = None

        # ---- 缩放防抖 ----
        self._pending_h = None
        self._scale_timer = QTimer(self)
        self._scale_timer.setSingleShot(True)
        self._scale_timer.timeout.connect(self._apply_pending_scale)
        self._position_save_timer = QTimer(self)
        self._position_save_timer.setSingleShot(True)
        self._position_save_timer.timeout.connect(self._persist_position)

        # ---- 主循环 ----
        self.last_tick = time.time()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(16)
        self._hidden_timer = QTimer(self)
        self._hidden_timer.timeout.connect(self._maintain_hidden_state)
        self._last_screen_layout = self._screen_layout()
        self._display_recovering = False
        self._display_watch = DisplayWatch(self, self._on_display_notification)
        from core.passthrough import PassThrough
        self.passthrough = PassThrough(self)

        self._build_menu()
        self._place_initial()
        self._resize_window()

        # 窗口先出来（0.5s），帧序列晚 1.2s 再在后台线程读
        QTimer.singleShot(1200, self._warm_seqs)
        # 招呼押在"wave 序列真的装好了"之上，由 `_greet_once` 自己每 600ms 回头看一眼。
        # 不挂 `_warmer.finished`：改窗口尺寸时旧线程会被 request_stop 掉、新线程的
        # finished 没人接，招呼就永远不来了。本机实测序列 3~9.5s 就绪、慢盘 14.1s，
        # 所以重试预算给到约 24s（`_greet_left`）。
        QTimer.singleShot(1500, self._greet_once)

    # ============================================================ 帧序列预热
    def _warm_seqs(self):
        if self._closing or self._user_hidden or self._prewarm_started:
            return
        self._prewarm_started = True
        self._warmer = _SeqWarmer(self.rig, self._loader)
        self._warmer.start()

    def resources_idle(self):
        return (self._prewarm_started or self._user_hidden and self._hidden_was_ready) and self._loader.idle

    # ------------------------------------------------------------ 见面打招呼
    def _greet_once(self):
        """见面挥一次手（整帧序列版）。整个进程只来一次。

        ★ 必须先确认 `rig.seqs["wave"]` 真的装好了再播。没装好就播 = 让
          `Rig.render` 在主线程同步读 121 张 PNG（3~4s 卡死），而她刚出来那一下
          正是要流畅的时候。骨骼版 `wave_loop` 已经删了触发：那条一播就掉回
          19 层老皮，和整帧底图之间差 84% 像素，等于开场先换一次脸。

        ★ "有动作在放"不能当"用户在玩她"。早先拿 `action is not None` 当闸门，
          实测招呼 100% 被它挡掉 —— 那会儿自主小动作几乎必然在放，而 `_greeted`
          又已经置了 True，于是「启动挥手」永远不出现（tools/_probe_startup.py
          量到的 greeted=True 却 在放=tilt 就是这个）。自主动作直接顶掉即可，
          只有真·用户交互（拖着、睡着、点击类高优先级动作）才让路，
          而且是**改期重试**不是作废。
        """
        if self._closing or self._user_hidden or self._greeted:
            return                      # 改期重试的定时器可能叠着，只招呼一次
        if not self._greet_left:
            self._greeted = True        # 预算用完：认了，别在她身上永远挂着定时器
            return
        if self.rig.seqs.get("wave") is None:
            self._loader.request("wave", priority=30)
            self._greet_left -= 1
            QTimer.singleShot(600, self._greet_once)
            return
        cur = self.engine.action
        busy = self._quiet or self.dragging or self.sleeping or self.focus.quiet or (
            cur is not None and cur.priority > Priority.AUTONOMOUS)
        if busy:
            self._greet_left -= 1       # 招呼没送出去就不算送过，稍后再试
            QTimer.singleShot(1500, self._greet_once)
            return
        self._greeted = True
        local = self.schedule.local_now()
        morning = (5 <= local.hour < 12 and self.cfg.get('context_companion', True)
                   and self.cfg.get('auto_play', True) and self.cfg.get('continuous_play', True)
                   and 'rehearse_hello' not in self.cfg.get('disabled_auto_actions', ()))
        if morning:
            day = local.date().isoformat()
            if day <= self.cfg.get('scene_dates', {}).get('morning', ''):
                return
            self._offer_context('morning', day)
        elif ('wave' not in self.cfg.get('disabled_auto_actions', ())
              and self.play(A.wave_video(), Priority.EMOTE, force=True)):
            self.state.add("greet")
        if self.cfg.get('context_companion', True) and self._context_allowed(ignore_action=True):
            self.say(self.context.greeting(local.hour), 5000)
            self.context.mark_message()

    def stop_warmup(self):
        self._pending_action = None
        return self._loader.close(timeout=2)

    # ================================================================ 几何
    def _resize_window(self):
        """窗口尺寸 = 渲染画布尺寸（1:1 像素，保证锐利）"""
        self.resize(self.rig.canvas_w, self.rig.canvas_h)
        self._apply_mask(force=True)

    def _anchor_global(self):
        """角色脚底中点的屏幕坐标（窗口定位/气泡定位都用它）"""
        return self.mapToGlobal(QPoint(self.rig.pad_l + self.rig.w // 2,
                                       self.rig.pad_t + self.rig.h))

    @staticmethod
    def _screen_identifier(screen):
        name = getattr(screen, "name", lambda: "primary")()
        serial = getattr(screen, "serialNumber", lambda: "")()
        return (name + "|" + serial) if serial else name

    def _screen_layout(self):
        primary = QGuiApplication.primaryScreen()
        if primary is None:
            raise RuntimeError("无法获取屏幕工作区，请在可用的桌面会话中启动。")
        screens = {self._screen_identifier(s): s.availableGeometry().getRect()
                   for s in QGuiApplication.screens()}
        key = self._screen_identifier(primary)
        screens[key] = primary.availableGeometry().getRect()
        return screens, key

    def _place_initial(self, reset=False):
        self._stop_roam()
        self._roam_displaced = False
        if reset:
            self._cancel_drag_motion()
        screens, primary = self._screen_layout()
        placement = None if reset else self.cfg.get("placement")
        selected = placement.get("screen", primary) if placement else primary
        if selected not in screens:
            selected = primary
        desired = int(self.cfg.get("height", self.height_px))
        self._pending_h = desired
        self._apply_pending_scale(target_area=screens[selected], save=False)
        _, position = restore_placement(placement, screens, primary,
                                        (self.rig.canvas_w, self.rig.canvas_h),
                                        (self.rig.pad_l+self.rig.w//2, self.rig.pad_t+self.rig.h))
        self.move(*position)

    def _persist_position(self):
        if self._roam_displaced:
            return False
        if self.dragging or self._drag_motion.active:
            self._schedule_position_save()
            return False
        center = self.mapToGlobal(QPoint(self.width()//2, self.height()//2))
        screen = QGuiApplication.screenAt(center) or QGuiApplication.primaryScreen()
        if screen is None:
            return False
        area = screen.availableGeometry().getRect()
        anchor = self._anchor_global() - self.pos()
        self.cfg["placement"] = capture_placement(self._screen_identifier(screen), area,
                                                  (self.width(), self.height()), (self.x(), self.y()),
                                                  (anchor.x(), anchor.y()))
        return self._save_settings()

    def _schedule_position_save(self):
        self._position_save_timer.start(500)

    def _on_display_notification(self):
        if self._roam_displaced and self._screen_layout() == self._last_screen_layout:
            self._reposition_bubble()
            return
        # screenChanged can arrive after a catch and during a new anchored
        # pull. The spring is idle while aiming, but the gesture is still live.
        if ((self._drag_motion.active or self.dragging or self._sling_armed)
                and self._screen_layout() == self._last_screen_layout):
            self._display_watch.schedule()
            return
        self._recover_display_layout()

    def _recover_display_layout(self):
        if self._closing:
            return
        if self._sling_armed:
            self._cancel_drag_motion()
        if self.dragging:
            self._display_watch.schedule()
            return
        screens, primary = self._screen_layout()
        # A screenChanged signal can arrive after the window has already
        # landed. Only a real layout change invalidates that flight.
        if self._drag_motion.active or (screens, primary) != self._last_screen_layout:
            self._stop_roam()
            self._cancel_drag_motion()
        old_screens, old_primary = self._last_screen_layout
        center = (self.x()+self.width()/2, self.y()+self.height()/2)
        old_key = next((key for key, (x,y,w,h) in old_screens.items()
                        if x <= center[0] < x+w and y <= center[1] < y+h), old_primary)
        anchor = self._anchor_global()-self.pos()
        placement = capture_placement(old_key, old_screens[old_key],
                                      (self.width(),self.height()), (self.x(),self.y()),
                                      (anchor.x(),anchor.y()))
        selected = old_key if old_key in screens else primary
        self._display_recovering = True
        try:
            self._pending_h = int(self.cfg['height'])
            self._apply_pending_scale(target_area=screens[selected], save=False)
            _, position = restore_placement(placement, screens, primary,
                                            (self.width(),self.height()),
                                            (self.rig.pad_l+self.rig.w//2,self.rig.pad_t+self.rig.h))
            self.move(*position)
            self._mask_bool = None
            self._apply_mask(force=True)
            self._reposition_bubble()
            self._last_screen_layout = (screens, primary)
            self._persist_position()
        finally:
            self._display_recovering = False

    def event(self, event):
        if (hasattr(self, 'passthrough') and self.passthrough.active
                and event.type() in self.passthrough.EVENTS):
            return True
        if (event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key_Escape
                and getattr(self, '_sling_armed', False)):
            self._cancel_drag_motion()
            return True
        if (event.type() == QEvent.Type.UngrabMouse and
                getattr(self, 'dragging', False)):
            self._cancel_drag_motion()
            self._schedule_position_save()
        if (event.type()==QEvent.Type.DevicePixelRatioChange and
            hasattr(self, '_display_watch')):
            self._display_watch.schedule()
        return super().event(event)

    def _screen_at(self):
        """返回角色当前所在屏的 availableGeometry。

        多屏时不能用 primaryScreen()：角色在副屏拖完后，_snap_to_ground
        会把 x clamp 到主屏宽度，于是角色被拽回主屏（无法停在副屏）。
        用 QGuiApplication.screenAt() 取窗口中心点所在的屏。
        """
        cx = self.x() + self.width() // 2
        cy = self.y() + self.height() // 2
        scr = QGuiApplication.screenAt(QPoint(cx, cy))
        if scr is None:
            scr = QGuiApplication.primaryScreen()
        return scr.availableGeometry()

    def _snap_to_ground(self):
        scr = self._screen_at()
        y = scr.bottom() + 1 - self.rig.canvas_h - 8
        x = max(scr.left(), min(self.x(), scr.right() + 1 - self.width()))
        self.move(x, y)

    def _maybe_snap_to_ground(self):
        """松手保留用户选择的位置，仅限制在当前屏幕可用区域内。"""
        scr = self._screen_at()
        self.move(*clamp_position(scr.getRect(), (self.width(), self.height()),
                                  (self.x(), self.y())))

    # ================================================================ 渲染
    def _render(self):
        self._protect_sequence_cache()
        pose = self.engine.nested()
        handoff = self._handoff
        if handoff is not None:
            action, previous = handoff
            if (self.engine.action is not action or action.elapsed >= FrameSeq.FADE
                    or previous.size != (self.rig.canvas_w, self.rig.canvas_h)):
                self._handoff = handoff = None
            elif '__frame' in pose:
                # Crossfade directly to the new clip, not through an idle image.
                pose['__frame'].update(alpha=1.0, only=1.0)
        im = self.rig.render(pose)
        if handoff is not None:
            im = blend_display_frames(previous, im, action.elapsed / FrameSeq.FADE)
        if self._sling_pull is not None:
            dx, dy = self._sling_pull
            im = transform_frame(im, max(-9., min(9., dx / 16.)),
                                 max(-.05, min(.05, (abs(dy)-abs(dx)) / 3000.)))
        elif self._drag_motion.active:
            im = transform_frame(im, self._drag_motion.angle, self._drag_motion.stretch)
        self._display_image = im
        self._loader.cache.trim()
        self._frame = _qimage_from_pil(im)
        self._frame_alpha = np.asarray(im)[..., 3]

    def _protect_sequence_cache(self):
        names = set()
        if self._continuous_next is not None:
            names.add(self._continuous_next[0])
        if self._preview_sequence:
            names.add(self._preview_sequence)
        action = self.engine.action
        if isinstance(action, FrameSeq):
            names.add(action.name)
        rendered = self.engine.nested().get('__frame', {}).get('seq')
        if rendered:
            names.add(rendered)
        if self.sleeping:
            names.update(('sleep_down', 'doze_loop'))
        if self._pending_action is not None:
            names.add(self._pending_action['action'].name)
        if self.dragging and self.drag_moved:
            names.add('drag_held')
        self._loader.protect(names)
        if isinstance(action, FrameSeq) and not self.rig.seqs.get(action.name):
            self._loader.request(action.name, priority=100)

    def _apply_mask(self, force=False):
        """按 alpha 给窗口开洞：透明区域不接收鼠标，点击直接落到桌面。

        ★★ 2026-09-24 重写（第二版）：区域 = **全动作静态包络**，
        不再是"当前帧的剪影"。

        演进史（两次都栽在同一个坑上）：
          v1  24 格粗签名 + 5Hz 限流
              → 区域是"最多 200ms 前的剪影"，且粗签名对臂部小位移不敏感，
                快速抬手时新像素不在区域里，被 Windows 直接裁掉。
          v2  逐像素剪影 + 只在"长出去了"时重建
              → 逻辑正确，但漏了 **Windows 应用窗口 region 是异步的**：
                render → setMask → 新像素进入可见区域。第二步要等系统处理，
                第一步已经把新像素画好了 → 快速动作仍会有一帧被裁。
          v3  本版：静态包络。"区域不够用"这个场景从时间轴上被彻底消除。

        ★ 决定性证据：**待机剪影只有 96x182，比例 0.527** ——
        这正是用户说的"9:16 竖屏框"。他看到的从来不是窗口尺寸
        （窗口和画布都是 1:1 的 236²/340²），而是**能显示内容的那块区域**。

        包络由 tools/mask_envelope.py 生成（所有动作所有帧剪影的并集，
        再膨胀 6px），随 rig/ 一起分发，按当前画布等比缩放。
        代价：包络比"当前剪影"大一圈，多出来那一圈不接收鼠标点击
        （点得到桌面）；包络以外的四角仍然穿透。面积占比见
        rig/_mask_envelope.json。副作用是好的：区域只在启动/改尺寸时
        setMask 一次，每帧省下 2.5ms。

        **坑**：QRegion(QBitmap) 把位图里**黑色(0)**当作"在区域内"，
        不是白色。传"内容=255"会得到一张补集掩码（实测 60.3% vs 实际 39.7%），
        窗口反而只剩四周一圈能点。所以内容必须映成 0。
        """
        if not self.cfg.get("mask", True) or self._frame is None:
            if force:
                self.clearMask()
                self._mask_bool = None
            return
        shape = (self.rig.canvas_h, self.rig.canvas_w)
        motion = self._drag_motion.active
        if not force and self._mask_bool is not None \
                and self._mask_bool.shape == shape and self._mask_motion == motion:
            return              # 区域是静态的：建一次就够，以后每帧直接跳过
        s = self._load_envelope(shape)
        if s is None:
            # 没有包络（还没跑过 tools/mask_envelope.py）→ 宁可不裁内容
            self.clearMask()
            self._mask_bool = None
            return
        if motion:
            from PIL import Image, ImageFilter
            source = Image.fromarray(s.astype(np.uint8)*255, 'L')
            expanded = s.copy()
            for angle in (-14, 0, 14):
                for stretch in (-.06, .06):
                    expanded |= np.asarray(transform_frame(source, angle, stretch).filter(ImageFilter.MaxFilter(5))) > 0
            s = expanded
        self._mask_motion = motion
        self._mask_bool = s
        h, w = s.shape
        try:
            mono = np.where(s, 0, 255).astype(np.uint8)
            qi = QImage(mono.tobytes(), w, h, w, QImage.Format_Grayscale8)
            self.setMask(QRegion(QBitmap.fromImage(qi, Qt.MonoOnly)))
        except Exception:
            self.clearMask()     # 千万别 setMask(QRegion())——空区域会把整窗藏掉
            self._mask_bool = None

    _ENV_CACHE = {}             # {画布尺寸: 包络二值图}，类级共享

    @classmethod
    def _load_envelope(cls, shape):
        """读 rig/_mask_envelope.png 缩放到画布尺寸；读不到返回 None。"""
        if shape in cls._ENV_CACHE:
            return cls._ENV_CACHE[shape]
        path = os.path.join(RIG_DIR, "_mask_envelope.png")
        if not os.path.exists(path):
            return None
        try:
            from PIL import Image
            im = Image.open(path).convert("L")
            h, w = shape
            if im.size != (w, h):
                im = im.resize((w, h), Image.BILINEAR)
            a = np.asarray(im) > 127
            if len(cls._ENV_CACHE) >= 4:
                cls._ENV_CACHE.pop(next(iter(cls._ENV_CACHE)))
            cls._ENV_CACHE[shape] = a
            return a
        except Exception:
            return None

    # ================================================================ 主循环
    def _tick(self):
        if self._user_hidden or self._closing:
            return
        now = time.time()
        wall = max(0.0, now - self.last_tick)
        dt = min(0.1, wall)
        self.last_tick = now

        # 状态漂移用**未截断**的真实流逝时间：dt 那 0.1s 的钳位是为了不让
        # 一次卡顿把动画拽飞，但合上笔记本盖子两小时回来，她确实该累两小时。
        self.state.tick(min(wall, 3600.0))
        self._save_cd -= dt
        if self._save_cd <= 0:
            self._save_cd = 20.0
            self.state.save()        # 内部还有 45s 限流，这里只负责"到点问一次"

        # Foreground-window geometry changes far less often than animation frames.
        self._quiet_check_left -= dt
        if self._quiet_check_left <= 0.0:
            self._quiet = is_fullscreen_video()
            self._quiet_check_left = 0.5
            self._maintain_topmost()
        if self._quiet:
            self.bubble.hide()
            self._cancel_drag_motion()
        self._advance_drag_motion(dt)
        self._study_tick()
        self._guard_story()
        self._poll_input(dt)

        self._maybe_companion()  # Also called in quiet mode to fade out an existing loop.
        if not self._quiet:
            self._maybe_idle_talk(dt)

        self._maybe_wake()
        self._maybe_sleep(dt)
        # 顺序有讲究：她困了要睡的那一刻，不能同时被无聊池塞一条挥手（池子内部
        # 也会自己看电脑冷不冷，这一条只是让"睡觉优先"写在读代码时看得见的地方）。
        self._maybe_idle_play(dt)

        base_speed = float(self.cfg.get("idle_speed", 1.0))
        if self.sleeping:
            self.engine.idle.speed = min(base_speed, 1.0) * 0.55
        else:
            self.engine.idle.speed = base_speed
        # 精力 → 困倦：60 分以上不困，往下线性加重（睡醒回血会自动把她解困）。
        # 醒着每小时只掉 25 分，所以这道斜坡要走两个多小时，是察觉不到的渐变。
        self.engine.idle.set_drowsy(max(0.0, min(1.0,
                                                  (60.0 - self.state.energy) / 60.0)))
        self.engine.step(dt)
        self._roam_tick()

        self._render()
        self._apply_mask()
        self.update()
        self._reposition_bubble()
        self._try_pending_action()

    def _maintain_topmost(self):
        if (self.cfg.get('always_on_top', True) and self.isVisible()
                and not self._user_hidden and not self._closing and not self._quiet
                and QGuiApplication.platformName() == 'windows'):
            ensure_topmost(int(self.winId()))

    # ------------------------------------------------------------ 光标追视
    def _poll_cursor(self):
        if self._user_hidden or self._closing or self.sleeping or self.dragging:
            return
        gp = QCursor.pos()
        if gp == self._last_cursor:
            return
        self._last_cursor = QPoint(gp)
        anchor = self.mapToGlobal(QPoint(self.rig.pad_l + self.rig.w // 2,
                                         self.rig.pad_t + int(self.rig.h * 0.34)))
        dx = (gp.x() - anchor.x()) / 300.0
        dy = (gp.y() - anchor.y()) / 300.0
        self.engine.idle.set_gaze(dx, dy)

    # ------------------------------------------------------------ 键盘
    def _poll_input(self, dt):
        typing, last = self.input_watcher.poll()
        if last > 0:
            self.last_activity = max(self.last_activity, last)
            self.last_keypress = last
        if typing:
            self.typing_until = time.time() + 1.6

    def _typing_seq(self):
        """她当前挂在键盘前的那条循环定格（没挂就返回 None）

        判据是 tag 而不是 name：`typing_loop` 和菜单里那条有界演示同名
        （都读 rig/seq/typing_still），但只有 loop 版才是"常驻"这件事。
        """
        a = self.engine.action
        if isinstance(a, FrameSeq) and a.loop and a.tag == "typing":
            return a
        return None

    def _companion_line(self, now):
        """陪聊时冒一句，带冷却：一次连续打字会反复进出状态机，不能一句一句催"""
        if now - self._comp_said < 24.0:
            return
        self._comp_said = now
        cat = line_category(self.state, "companion")
        self.say(random.choice(LINES.get(cat, LINES["companion"])), 2400)

    def _maybe_companion(self, *, handoff=False):
        """检测到打字 → 她坐到键盘前；你一直在敲她就在；停手 N 秒后淡出。

        两个时间量各管一段，别混用（混用是这版之前的两个 bug）：
          * typing_until（watcher 连敲 3 键才点着的火）只管**进场**：
            按一下就跑过来坐下，会被单次回车/切窗口误触发；
          * last_keypress 管**常驻和退场**：持续打字时 watcher 的"突发"判据
            反而会一直刷，只有"距最后一次真实按键"能真正读出你停手了。
        退场必须是 stop_soon() 的淡出，不能直接换动作 —— 定格和骨骼角色的
        轮廓只重合 82.7%（窄 20px、脚低 5px），硬切就是"啪"一下跳帧。

        「托腮看你」2026-09-29 删了：那条抬 arm_r 托腮 + 歪头，全是眼以外的骨骼，
        一插就掉回 19 层老皮 —— 坐在键盘前的整帧构图立刻换成另一张脸。
        """
        if not self.cfg.get("companion", True) or self._quiet or self.focus.quiet:
            seq = self._typing_seq()
            if seq is not None:
                seq.stop_soon()
            return
        if self.dragging or self.sleeping:
            return
        now = time.time()
        exit_after = float(self.cfg.get("typing_exit_after", 2.0))
        seq = self._typing_seq()
        recent = self.last_keypress > 0 and now - self.last_keypress < exit_after

        if seq is not None:
            if not recent:
                seq.stop_soon()
                return
            seq.resume()                    # 淡出途中你又敲起来：别闪一下重坐
            return

        if self.engine.action is not None and not handoff:
            return                          # 正在演别的，等它完（连敲会一直续期）
        if now >= self.typing_until:
            return                          # 只"最近敲过"不算，进场要真的在连敲
        started = self.play(A.typing_loop(float(self.cfg.get("typing_fps", 5.0))),
                            Priority.AUTONOMOUS, replace_auto=True)
        if started:
            self.state.add("companion")
            self._companion_line(now)

    # ------------------------------------------------------------ 无聊时自己演
    # 2026-09-29 整帧化第 6 步把自主小动作全删过一遍，理由不是观感偏好，是渲染路径：
    # `Rig._idle_fast_ok` 要求**除了 4 只眼睛之外**每根骨骼都停在静息位，这一帧才画得
    # 在新底图（rig/idle_front_base.png）上；动一下头、抬一下鳍就掉回 19 层骨骼的全量
    # 渲染，而两张静息帧有 84% 的像素不一样 ⇒ "每 4~9 秒一个小动作"在屏幕上就是
    # "新脸/老脸来回跳"。
    # 2026-10-02 还她自主动作，走的是那条注释留下来的唯一门：**只挑整帧素材**。
    # 池子里每条形如 ("目录名", 工厂)，工厂必须返回 FrameSeq（闸门逐条验这个）。
    # 蹦跳（hop）不在池子里：帽檐比待机宽 12.2%（台账 #45），点击路径摘掉它的理由
    # 在这儿更成立 —— 没人看着的时候她把尺寸放大几十次，比被点一下更糟。
    # 哈欠（yawn）也不在：它是入睡前戏，混进无聊池就变成"每半分钟打一个哈欠"，
    # 而她根本不困。
    # 2026-11-07: user requested occasional stretch/water trials between idle periods.
    # Their visual acceptance status remains experimental; bubbles stay manual-only.
    AUTO_PLAY_SEQS = (("wave", A.wave_video), ("sit_down", A.sit_video),
                      ("stretch", A.stretch_video), ("drink_water", A.drink_water_video))
    AUTO_COOLDOWN = {'stretch': 120.0, 'drink_water': 120.0}
    CONTINUOUS_PLAY_SEQS = AUTO_PLAY_SEQS + (
        ('blow_bubbles', A.blow_bubbles_video), ('scarf_nuzzle', A.scarf_nuzzle_video),
        ('march_in_place', A.march_in_place_video), ('watch_paper_plane', A.watch_paper_plane_video),
        ('peek', A.peek_video), ('patpat', A.patpat_video), ('shy_peek', A.shy_peek_video),
        ('tumble', A.tumble_video), ('walk_left', A.walk_left_video),
        ('practice_fierce', A.practice_fierce_video), ('self_award', A.self_award_video),
        ('keep_cloud', A.keep_cloud_video), ('sneak_cake', A.sneak_cake_video),
        ('wait_bloom', A.wait_bloom_video), ('treasure_paper', A.treasure_paper_video),
        ('rehearse_hello', A.rehearse_hello_video), ('timely_rain', A.timely_rain_video)) + A.STORY_BATCH3_FACTORIES + A.STORY_BATCH4_FACTORIES

    def _choose_next(self, rows, previous, preferred=()):
        return choose_action(rows, self._continuous_played, previous,
                             self.cfg.get('category_weights', {}), self.schedule.local_now().hour,
                             self.state.mood, self.state.energy, preferred=preferred)

    def _record_focus(self, session_id, seconds):
        self.focus_settled.emit(session_id, seconds)

    def _stop_roam(self):
        if self._route is not None:
            self.move(*self._route.safe_stop((self.x(), self.y())))
            self._reposition_bubble()
        self._roam_action = self._route = None

    def return_to_placement(self):
        self._stop_roam()
        self._cancel_drag_motion()
        self._roam_after = self.context.clock() + 600
        self._place_initial()
        self._reposition_bubble()

    def _roam_tick(self):
        action = self._roam_action
        if action is None:
            return
        mode = self.cfg.get('roaming_mode', 'stay')
        if (mode == 'stay' or action is not self.engine.action or self._closing
                or not self.cfg.get('auto_play') or not self.cfg.get('continuous_play')
                or action.name in self.cfg.get('disabled_auto_actions', ())
                or self._pending_action or self._editing_note or self.focus.quiet
                or self.sleeping or self._quiet or self.dragging or self._user_hidden
                or self._drag_motion.active or not self.isVisible()
                or self.context.clock() < self._roam_after
                or (self.cfg.get('companion') and time.time() < self.typing_until)
                or self.geometry().adjusted(-20,-20,20,20).contains(QCursor.pos())):
            self._stop_roam()
            return
        frame = action.elapsed * action.fps
        if self._route is None:
            from core.roaming import plan_route
            if frame > SPECS[action.name].movement[0]:
                self._stop_roam()
                return
            if not self._roam_displaced:
                self._roam_origin = self.x(), self.y()
                if self._position_save_timer.isActive() or not self.cfg.get('placement'):
                    self._persist_position()
            screens = [FlightScreen(s.geometry().getRect(),s.availableGeometry().getRect(),
                                    s.devicePixelRatio()) for s in QGuiApplication.screens()]
            self._route = plan_route(mode, screens, (self.width(),self.height()),
                                     (self.x(),self.y()), self._roam_origin, action.name)
            if self._route is None:
                self._stop_roam()
                return
        position = self._route.position(frame)
        if position != (self.x(), self.y()):
            self._roam_displaced = True
            self.move(*position)
            self._reposition_bubble()
        if frame >= SPECS[action.name].movement[1]:
            self._stop_roam()

    IMPACT_CLIPS = {
        'bump': ('not_scared', '我才没有被吓到……'),
        'dizzy': ('tumble', '等一下，怎么有两个你？'),
        'angry': ('practice_fierce', '你是不是偷偷练过扔企鹅？'),
        'arrival': ('shy_peek', '原来这边也有位置呀。'),
        'proud': ('self_award', '刚刚那下，我自己也没想到。'),
        'soothed': ('draw_heart', '嗯，摸摸就好啦。'),
    }

    def _settle_impact(self, flight, caught=False):
        if not self.cfg.get('impact_reactions', True):
            return
        kind = self._impacts.settle(flight, self.context.clock(), caught=caught)
        if not kind:
            return
        if kind == 'caught':
            if self._context_allowed(ignore_action=True, text=False):
                self.say('呼，接住我啦。', 1400)
            return
        self._impact_id = flight.flight_id
        self._impact_kind = kind
        if not self._offer_context('thrown', flight.flight_id, ttl=15):
            self._impacts.cancel()

    def _valid_head_pat(self, count):
        self.head_patted.emit(count)
        if self._impacts.soothe(self.context.clock()):
            if self._impact_played == self._impact_id:
                if self._context_allowed(ignore_action=True, text=False):
                    self.say(self.IMPACT_CLIPS['soothed'][1])
            else:
                if self._scenes.current() == 'thrown':
                    self._cancel_scene()
                self._impact_kind = 'soothed'
                self._offer_context('thrown', (self._impact_id, 'pat'), ttl=10)
            return True
        return False

    def _scene_started(self, action):
        kind = self._scenes.current()
        action.scene_kind = kind
        self._scene_action = action
        if kind == 'thrown' and self._impact_kind:
            self._impact_played = self._impact_id
            self.say(self.IMPACT_CLIPS[self._impact_kind][1])
        if kind in DAILY_KINDS:
            dates = dict(self.cfg.get('scene_dates', {}))
            dates[kind] = self._scenes.identifier
            self.apply_preferences({'scene_dates': dates})
        if kind == 'morning':
            self.state.add('greet')
        self._cancel_scene()

    def _cancel_scene(self):
        if self._scene_row is not None and self._continuous_next == self._scene_row:
            self._continuous_next = None
        self._scenes.clear()
        self._scene_row = None

    def _offer_context(self, kind, identifier, ttl=30):
        if (not self.cfg.get('context_companion', True) or not self.cfg.get('auto_play', True)
                or not self._context_allowed(text=False, ignore_action=True)
                or self._drag_motion.active or self._closing):
            return False
        priority = {'focus_complete': 4, 'task_complete': 4, 'return': 3,
                    'head_pat': 5, 'thrown': 5}.get(kind, 2)
        if (self._scene_action is not None and self._scene_action is self.engine.action
                and getattr(self._scene_action, 'scene_kind', None) in ('focus_complete','task_complete')
                and priority == 4):
            return False
        if not self._scenes.offer(kind, identifier, priority, ttl):
            return False
        self._continuous_next = self._scene_row = None
        return True

    def _scene_choice(self, allowed, previous):
        kind = self._scenes.current()
        if not kind or not self.cfg.get('context_companion', True):
            self._cancel_scene()
            return None
        names = CONTEXT_ACTIONS[kind]
        if kind == 'thrown':
            if not self.cfg.get('impact_reactions', True):
                self._cancel_scene()
                return None
            if self._impact_kind:
                names = (self.IMPACT_CLIPS[self._impact_kind][0],)
        if not any(row[0] in names for row in allowed):
            self._cancel_scene()
            return None
        if self._scene_row not in allowed:
            self._scene_row = self._choose_next(allowed, previous, names)
            if self._scene_row is None:
                self._cancel_scene()
        return self._scene_row

    def _record(self, kind, source, amount=1):
        return self.records.event(kind,source,self.schedule.local_now().date(),amount)

    def replay_record(self, name):
        if (name not in self.records.data['items'] or not self.isVisible() or self._quiet
                or self.sleeping or self.dragging or self._closing):
            return False
        factory = dict(self.CONTINUOUS_PLAY_SEQS).get(name)
        if not factory:
            return False
        action = factory()
        action.is_replay = True
        action.record_effect = False
        return bool(self.play(action,Priority.CLICK,force=True) or
                    self._pending_action and self._pending_action['action'] is action)

    def _action_finished(self, action):
        if getattr(action,'is_replay',False):
            return
        self.story_memory.complete(action, self.context.clock())
        key = getattr(action,'plant_delivery',None)
        if key and self.plant.pending and key==self.plant.data['id']:
            if self._record('hidden_bouquet',key):
                self.plant.confirm(key)
            self._refresh_controls()
        elif getattr(action,'collection_id',None):
            self._record(action.name,action.collection_id)

    def _visit_plant(self):
        if self.plant.data and self.isVisible() and not (self._closing or self.sleeping or self._user_hidden):
            if self.plant.visit(self.schedule.local_now().date()):
                self._refresh_controls()

    def garden_action(self):
        today = self.schedule.local_now().date()
        self._visit_plant()
        if not self.plant.data:
            if not self.plant.start(today):
                return '种子未保存，请重试。'
            return '种下啦，明天再来看看。'
        if self.plant.pending:
            if not self.isVisible() or self._quiet or self.sleeping or self.dragging:
                return '等她醒着、出现在桌面上再收花吧。'
            if getattr(self.engine.action,'plant_delivery',None):
                return '她正在把花送给你。'
            clip = dict(self.CONTINUOUS_PLAY_SEQS).get('hidden_bouquet')
            if clip is None or self._loader.status('hidden_bouquet')=='failed':
                return '送花动作暂不可用，花还在这里。'
            action = clip()
            action.plant_delivery = self.plant.data['id']
            self.play(action,Priority.CLICK,force=True)
            return '看一眼桌面，她有东西想给你。'
        if not self.plant.water(today):
            return '这次没有保存浇水进度，请稍后再试。'
        self.say('喝饱水啦，慢慢长。')
        return '浇好水了，今天就让它晒晒太阳吧。'

    def _study_tick(self):
        enabled = (self.cfg.get('visual_focus') and self.focus.quiet
                   and self.cfg.get('auto_play') and 'story_study' in self.stories
                   and 'story_study' not in self.cfg.get('disabled_auto_actions',()))
        if self._study is not None:
            if self.engine.action is not self._study:
                self._study = None
            elif not enabled or self._study_session != self.focus.session_id:
                self._study.finish_loop()
            return
        if (not enabled or self._study_session == self.focus.session_id or self._pending_action
                or self._drag_motion.active or not self.isVisible() or self._user_hidden
                or self.dragging or self.sleeping or self._quiet or self.engine.action):
            return
        if not self.rig.seqs.get('story_study'):
            self._loader.request('story_study',priority=30)
            return
        clip = StoryAction(self.stories['story_study'])
        if self.play(clip,Priority.AUTONOMOUS):
            self._study = clip
            self._study_session = self.focus.session_id
            clip.accompany()

    def _guard_story(self):
        action = self.engine.action
        if not isinstance(action, StoryAction):
            return
        if self.sleeping and action is self._sleep_story and not self.dragging:
            return
        checking_click = self._story_press == action.run_id and not self.drag_moved and not self._sling_pull
        if (self.sleeping or (self.dragging and not checking_click) or self._quiet or self._user_hidden
                or action.generation != self._loader.generation
                or not self.rig.seqs.get(action.name)
                or (action.priority == Priority.AUTONOMOUS and
                    ((self.focus.quiet and action is not self._study) or not self.cfg.get('auto_play') or
                     action.name in self.cfg.get('disabled_auto_actions',())))):
            self.engine.stop_action()
            self._handoff = None

    def _continuous_play(self, dt):
        """Prepare one successor and hand off before the current clip fades to idle."""
        current = self.engine.action
        # Once the outcome is locked the end time is known. Use the whole
        # ending to load the next action. Some exits last under half a second.
        if isinstance(current, StoryAction) and current.ending is None:
            self._continuous_next = None
            return
        if self._pending_action is not None:
            self._continuous_next = None
            if isinstance(current, FrameSeq) and not current.loop and current.tag not in ('drag', 'lie', 'doze'):
                current.elapsed = max(0.0, min(current.elapsed,
                    current.duration-current.FADE-max(0.0,dt)*current.speed-.001))
            return
        if self.engine.hold or (
                current is not None and (not isinstance(current, FrameSeq) or current.loop
                                         or current.tag in ('drag', 'lie', 'doze'))):
            self._continuous_next = None
            return
        # There is no idle tick between two continuous clips. Give sustained
        # typing the same chance to start at an autonomous clip's boundary.
        if (current is not None and current.priority == Priority.AUTONOMOUS
                and current.elapsed + max(0., dt)*current.speed >= current.duration-current.FADE
                and time.time() < self.typing_until):
            self._maybe_companion(handoff=True)
            if self._typing_seq() or self._pending_action is not None:
                self._continuous_next = None
                self._cancel_scene()
                if self._pending_action is not None:
                    current.elapsed = max(0., current.duration-current.FADE-dt*current.speed-.001)
                return
        allowed = [(name, factory) for name, factory in self.CONTINUOUS_PLAY_SEQS
                   if name not in self.cfg.get('disabled_auto_actions', [])
                   and self._loader.status(name) != 'failed']
        previous = current.name if current is not None else self._auto_last
        if not allowed:
            self._continuous_next = None
            self._cancel_scene()
            return
        prepared_scene = self._scene_row
        scene = self._scene_choice(allowed, previous)
        if isinstance(current, StoryAction):
            self.story_memory.complete(current, self.context.clock())
        followups = self.story_memory.candidates(self.context.clock(), {n for n,_ in allowed})
        remaining = {n for n,_ in allowed} - self._continuous_played
        follow = next((row for row in allowed if row[0] in followups
                       and (not remaining or row[0] in remaining)), None)
        if scene:
            self._continuous_next = scene
        elif follow:
            self._continuous_next = follow
        elif (self._continuous_next not in allowed or self._continuous_next == prepared_scene or
                (len(allowed) > 1 and self._continuous_next[0] == previous)):
            self._continuous_next = self._choose_next(allowed, previous)
        name, factory = self._continuous_next
        self._protect_sequence_cache()
        status = self._loader.request(name, priority=30)
        step = max(0.0, dt) * (current.speed if current is not None else 1.0)
        if current is not None and current.elapsed + step < current.duration - current.FADE:
            return
        if status == 'ready':
            if scene and not self._context_allowed(ignore_action=True, text=False):
                self._cancel_scene()
                self._continuous_next = None
                return
            action = factory()
            action.record_effect = False  # Continuous entertainment is not repeated user interaction.
            # A single enabled clip may repeat; restart only at its actual tail.
            if current is not None and current.name == name:
                self.engine.action = None
            if self.play(action, Priority.AUTONOMOUS, force=True):
                if current is not None:
                    self._action_finished(current)
                self.story_memory.consume()
                if scene:
                    self._scene_started(action)
                elif self.cfg.get('roaming_mode','stay') != 'stay' and SPECS[name].movement:
                    self._stop_roam()
                    self._roam_action = action
                self._auto_last = name
                if all(key in self._continuous_played for key, _ in allowed):
                    self._continuous_played.clear()
                self._continuous_played.add(name)
                self._continuous_next = None
        elif current is not None:
            # Keep the last complete frame visible during asynchronous decoding.
            current.elapsed = max(0.0, min(current.elapsed,
                                  current.duration-current.FADE-step-.001))

    def _maybe_idle_play(self, dt):
        """电脑还在用、只是没人理她 → 每隔一段随机时间自己演一条整帧动作。

        两条时间线分开是这次重排的全部原因（台账 #62，用户原话："正常使用电脑的话
        2 分钟不碰她是很正常的事情"）：
          * 这里读**"没人碰她"**（`last_interaction` / `last_activity`，被按键和碰她刷新）；
          * `_maybe_sleep` 读**"整个桌面没人输入"**（`_pc_idle`）。
        以前两件事是同一个数，于是正常干活干到第 150 秒她就闭眼。

        四个闸门各挡一种看得见的怪相：
          * `engine.action is not None` → 不插正在演的队，常驻的打字定格尤其不能顶
            （顶掉它 = 坐在键盘前的她被人整个拽走，正在敲字的人一眼就看见）；
          * `self.sleeping` → 电脑冷了归睡觉那条管（`_tick` 里 `_maybe_sleep` 排在**这一条之前**，
            所以到点要睡的那一拍这里看见的就是 `sleeping=True`，不需要再自己读一次 `_pc_idle`
            —— 2026-10-02 变异矩阵 N10a 单独摘掉"这里也读一次 pc"的那道保险，闸门一条都没红，
            证明它是第二份拷贝，按纪律删了）；
          * `_pc_idle() >= yawn_after` → **哈欠到闭眼之间**那一段也让位。这一格 `sleeping`
            还是假、上面那条挡不住，而它是真机上最长的一段（60→90 秒整整 30 秒）。
            只在睡阈值大于哈欠门槛时生效，关掉睡觉后这条整条不成立；
          * 下一次的时刻在**真演出去的那一刻**才排；被"正在演别的"挡住时不往下推，
            等那条演完下一拍立刻来看（每帧往下推的话这条永远到不了期）。
        间隔取 `uniform(gap, gap*2)`：固定值会变成闹钟，人是听得出节奏的。
        """
        continuous = self.cfg.get('continuous_play', True)
        gap = float(self.cfg.get("auto_play_after", 0) or 0)
        if not self.cfg.get("auto_play", True) or (not continuous and gap <= 0):
            self._continuous_next = None
            self._cancel_scene()
            return
        if self.sleeping or self.dragging or self._drag_motion.active or self._quiet or self._user_hidden or self.focus.quiet:
            self._continuous_next = None
            self._cancel_scene()
            return
        # ---- 犯困那条线一接手，池子就让位（2026-10-02，闸门 4e2 验的正是这一格）
        # 从"该打哈欠"（`yawn_after`）到"真睡着"（`sleep_after`）之间她**还没睡着**，
        # 上面那条 `self.sleeping` 挡不住；而哈欠只有 4 秒，剩下的二十多秒里无聊计数
        # 早就够了 —— 池子一插就变成"哈欠 → 挥手 → 坐下 → 闭眼"，她自己把"我困了"
        # 这句话打断。真机上这段最容易看见（电脑冷 60 秒打哈欠、90 秒才闭眼）。
        # 条件必须和 `_maybe_sleep` 里前戏那一段**一字不差**（`0 < yawn_sec < sec`）：
        # 关掉睡觉（sec=0）或关掉哈欠（yawn_sec=0）时那条线根本没接手，这时电脑再冷
        # 也只是"没人理她"，池子照常演（闸门 4k 守的就是这一格）。
        yawn_sec = float(self.cfg.get("yawn_after", 0) or 0)
        sec = self.state.sleep_gate(float(self.cfg.get("sleep_after", 0) or 0))
        if 0 < yawn_sec < sec and self._pc_idle() >= yawn_sec:
            self._continuous_next = None
            return
        if continuous:
            self._continuous_play(dt)
            return
        now = time.time()
        if now < self._play_next_at or now - max(self.last_interaction,
                                                 self.last_activity) < gap:
            return
        if self.engine.action is not None or self._pending_action is not None:
            return                      # 等它演完；计时器不往下推，下一拍还会来看
        clock = time.monotonic()
        pool = [(n, f) for n, f in self.AUTO_PLAY_SEQS
                if self.rig.seqs.get(n) and n != self._auto_last
                and n not in self.cfg.get('disabled_auto_actions', [])
                and clock - self._auto_started.get(n, -float('inf')) >= self.AUTO_COOLDOWN.get(n, 0)]
        # ★ 和点击/拖拽同一条规矩：序列没进内存就宁可不演。没装好就 play 会让
        #   `Rig.render` 在主线程同步读整沓 PNG，卡住的是整个窗口（台账 #47）。
        #   和"正在演别的"一样不往下推时刻 —— 预热线程读进来那一拍就该演，
        #   而不是再等一整个间隔（启动后头几秒就是这种情况）。
        if not pool:
            return
        scene = self._scene_choice(pool, self._auto_last)
        name, factory = scene or random.choice(pool)
        if self.play(factory(), Priority.AUTONOMOUS):
            if scene:
                self._scene_started(self.engine.action)
            self._auto_last = name
            self._play_next_at = now + random.uniform(gap, gap * 2.0)

    # ------------------------------------------------------------ 自言自语
    def _maybe_idle_talk(self, dt):
        if not self.cfg.get("idle_talk", True) or self.sleeping or self.focus.quiet:
            return
        if self.dragging or self._quiet:
            return
        self.idle_cooldown -= dt
        if self.idle_cooldown > 0:
            return
        self.idle_cooldown = random.uniform(26.0, 62.0)
        if self.bubble.isVisible():
            return
        self.state.add("idle_talk")
        self.say(random.choice(LINES[line_category(self.state, "idle")]), 2600)

    # ------------------------------------------------------------ 睡觉
    def _pc_idle(self):
        """电脑整体距最后一次输入过了多少秒（键盘/鼠标/触摸都算，见 `core/watcher`）。

        闸门是靠**替掉 `system_idle_seconds` 这个名字**把假值喂进来的，所以这儿必须
        每次现读：缓存成字段就得让闸门去改字段，那条线不再是产品走的那条。
        """
        return float(system_idle_seconds())

    def _maybe_wake(self):
        """电脑一有输入 → 立刻睁眼活过来。

        用的是**入睡那一刻的阈值**（`_wake_sec`），不是现算的 `sleep_gate`：睡着期间
        精力在回血，阈值会跟着变长，拿新阈值判就会在她睡得正香时因为"你不再困得要死"
        把她叫醒 —— 那是精力在替鼠标说话。
        和入睡那条共用同一个数 ⇒ 两条判据互斥，不会在阈值附近一帧睡一帧醒地抖。
        菜单里点名的"强制睡觉"不参与：那是你**明确**要她睡，不该被你自己动一下鼠标
        打断；那条路上的唤醒仍然只有"点她"（`mousePressEvent` → `wake()`）。
        """
        if not self.sleeping or self._sleep_forced:
            return
        if self._pc_idle() < self._wake_sec:
            self.wake()

    def _maybe_sleep(self, dt):
        # 阈值也听精力的：困到档 0 时 sleep_gate 把它砍到 45%，会提前找觉睡。
        sec = self.state.sleep_gate(float(self.cfg.get("sleep_after", 0) or 0))
        if self.sleeping:
            # 闭上眼不等于这觉演完了：趴下 → 打盹这条链在睡着**之后**才走，
            # 而下面那条 `return` 会把整条入睡逻辑挡在 sleeping 之外。
            self._sleep_chain_step()
            return
        if sec <= 0:
            return
        yawn = self._yawn_pending
        if yawn is not None:
            # 上一轮排出去的哈欠。**她身上还在播这条就等着**（这条是 loop=False 的
            # 一次性序列，会自己 finished）—— 这里千万别把引用清掉：`_maybe_sleep`
            # 每帧都调，清了下一帧就走到下面重新 `play()`，哈欠被每帧从头重播，
            # 她会卡在抬手那一下抽搐（tools/yawn_wiring_check.py 第 4 条守的就是它）。
            if self.engine.action is yawn:
                return
            # 走到这里只有两种可能：打完了（引擎在 finished 那一帧把 action 置 None），
            # 或者中途被别的动作顶掉了（`yawn.finished` 还是假）。
            self._yawn_pending = None
            if yawn.finished:
                # 打完之后**再读一次**"电脑是不是又有人用了"：这 4 秒里你动了一下鼠标，
                # 她就该继续醒着，而不是把哈欠打完顺势躺下。
                if self._pc_idle() >= sec and not self.dragging and not self._quiet:
                    self._fall_asleep()
            return
        if self.dragging or self._quiet:
            return
        # ★ 这里读的是**整个桌面**的空闲时间，不是"没人碰她"。
        #   以前读的是 `max(last_interaction, last_activity)`，而那两个字段只被**按键**
        #   和碰她刷新（InputWatcher 用 GetAsyncKeyState，不含鼠标移动）—— 于是"你在正常
        #   用电脑、只是没理她"和"电脑根本没人用"成了同一件事，干活干到第 150 秒她就闭眼。
        #   用户原话：正常使用电脑的话 2 分钟不碰她是很正常的事情。
        #   现在：电脑在用 → 她演自己的（`_maybe_idle_play`）；电脑冷了 → 才允许困。
        idle = self._pc_idle()
        # ---- 犯困前戏：闲够 yawn_after 先自己打一个哈欠，**不打断清醒也不睡**（#58）
        # 原来哈欠只挂在"要睡了"那一刻，而它的前提（精力档 ≤1）和"停手不动"这两件事
        # 互斥（醒着每小时只掉精力、一按键就重新计时），素材接进来以后实际演不到。
        # 拆成两段之后：60s 没动静 = 无聊地打个哈欠，到 sec 才真睡；
        # 精力还够（档 2/3）时到点直接闭眼这条老规矩不变（#51 定的）。
        yawn_sec = float(self.cfg.get("yawn_after", 0) or 0)
        cutoff = yawn_sec if 0 < yawn_sec < sec else sec
        if idle < max(1., cutoff - 12):
            self._bedtime_offered = False
            if self._scenes.current() == 'bedtime':
                self._cancel_scene()
                self._continuous_next = None
            if getattr(self.engine.action, 'scene_kind', None) == 'bedtime':
                self.engine.stop_action()
        elif (not self._bedtime_offered and cutoff >= 15 and idle <= cutoff - 8
              and not self._pending_action and self.cfg.get('continuous_play', True)):
            self._bedtime_offered = self._offer_context('bedtime', uuid.uuid4().hex,
                                                         ttl=cutoff-idle-7.99)
        if 0 < yawn_sec < sec and idle >= yawn_sec and \
                time.time() - self._yawn_at >= self.YAWN_COOLDOWN and \
                self.rig.seqs.get("yawn") is not None:
            self._yawn_at = time.time()
            self.play(A.yawn(), Priority.AUTONOMOUS, force=True)
        if idle < sec:
            return
        cur = self.engine.action
        if cur is not None and cur.tag == "yawn":
            # 上面那个哈欠还在演 —— 别往下走：`_fall_asleep()` 开头的 `stop_action()`
            # 会把它从半路砍掉（抬手抬到一半就闭眼）。它 loop=False，几秒内自己收尾。
            return
        # 先打个哈欠再躺下。两个条件缺一不可：
        #   精力档 2/3（挺精神/旺盛）时"坐着坐着突然闭眼"才是对的，硬塞一个哈欠
        #   是在演"困了"，而她不困；
        #   ★ 序列没预热好就跳过哈欠直接睡 —— 和点击路径同一条规矩
        #     （`_react_click`），没装好的序列一 `play` 就会让 `Rig.render` 在主线程
        #     同步读 23 张 PNG，卡住的是整个窗口。
        #   刚刚前戏已经打过一次（`_yawn_at`）就不再重复。
        if self.state.energy_tier <= 1 and self.rig.seqs.get("yawn") is not None and \
                time.time() - self._yawn_at >= self.YAWN_COOLDOWN:
            act = A.yawn()
            self.play(act, Priority.AUTONOMOUS, force=True)
            # 只有真挂上才排队：`play()` 里"同名动作在放就别重头来"那道闸会让
            # 这次什么都没发生，排了队就永远等不到 finished 的那个对象。
            if act is self.engine.action:
                self._yawn_pending = act
                self._yawn_at = time.time()
                return
        self._fall_asleep()

    # 一次"闲置"只打一个哈欠：前戏（yawn_after）和入睡预戏共用这道冷却。
    # 60s 打第一个 → 下一次要 180s 后，而入睡阈值 150s 在中间 ⇒ 一段闲置里只会
    # 出现一次哈欠，不会抽着打。
    YAWN_COOLDOWN = 120.0

    # 入睡的眼睛分档：(**看得见的 alpha**, 距入睡的秒)。最后一档才是"睡着"。
    # ★ 为什么这一列是 alpha 而不是闭眼深度：rig 的整帧路径只读 `eye.alpha`，
    #   而 深度→alpha 这条曲线在 0.375 就饱和（`anim_skel.lid_alpha`）。
    #   以前直接写深度 0.30/0.55/0.20/0.94，画出来是 0.20/0.0/0.47/0.0 ——
    #   第一档就已快闭死、第 2 与第 4 档是同一张图，观感=啪一下闭眼（台账 #50）。
    # 为什么分档而不是通道关键帧：眼睛以外的任何骨骼一动就过不了
    # `Rig._idle_fast_ok` ⇒ 睡着=掉回老皮换脸（见 `_fall_asleep` 里那段注释）。
    # 档间隔 0.70s ≫ 眼睛通道的收敛时间（tau 0.075×滞后 0.5 ≈ 0.04s，约 0.15s 到位），
    # 所以每一档都读得出"沉下去"而不是糊成一次慢动作。
    SLEEP_RAMP = ((0.70, 0.0), (0.38, 0.70), (0.62, 1.50), (0.00, 2.90))

    def _fall_asleep(self, forced=False):
        self._cancel_drag_motion()
        self._cancel_scene()
        self.schedule.rest()
        self.sleeping = True
        self._next_dream = self.context.clock() + random.uniform(600,1200)
        self._sleep_story = None
        key = {'blanket':'story_sleep','pillow':'story_sleep_pillow'}.get(self.cfg.get('sleep_variant'))
        self._sleep_bundle = (self.stories.get(key) if self.cfg.get('auto_play')
                              and key not in self.cfg.get('disabled_auto_actions',()) else None)
        if self._sleep_bundle and not self.rig.seqs.get(key):
            self._loader.request(key,priority=100)
        # 冻结"醒"的那条线：入睡用的是现算的 sleep_gate，醒来只用这个数（见 `_maybe_wake`）。
        self._wake_sec = self.state.sleep_gate(
            float(self.cfg.get("sleep_after", 0) or 0))
        self._sleep_forced = forced
        self.state.set_sleeping(True)
        self._protect_sequence_cache()
        # 排队中的哈欠到此作废：下面 stop_action() 会把它连同别的在放动作一起摘掉，
        # 留着引用就是留一个"永远等不到 finished"的陈对象（强制睡觉那条路径直接
        # 调这里，不经过 _maybe_sleep，不清的话下次入睡会被它带偏）。
        self._yawn_pending = None
        # 睡链那两个引用同理：`doze_loop` 是条 loop 序列，引擎永远不会替它 finished，
        # 不清就等于一直指着上面 stop_action() 刚摘掉的旧对象。
        self._lie_pending = self._doze = None
        self._asleep_at = time.time()   # 趴下的起算点：SLEEP_RAMP 走完才允许起身演
        self.engine.stop_action()
        self.engine.idle.set_gaze(0.0, 0.0, force=True)
        self.engine.idle.speed = 0.55      # 呼吸放慢，但别停——停了像张静态图
        # 入睡这一拍**只闭眼**，身体留在整帧底图上。以前还叠低头 5° + 塌肩，但那两个是
        # **非眼骨骼**，一写就过不了 `Rig._idle_fast_ok` —— 睡着=掉回骨骼老皮，醒来=新脸，
        # 等于每天定点换脸。
        # 2026-09-30：原来这里一步 `set_hold(blink_pose(0.94))` 就完事，眼睛 0.1~0.2 秒
        # 直接闭死 = 啪一下断电。现在走 SLEEP_RAMP：半闭 → 再沉 → 撑回去一下 → 闭上。
        # 2026-10-06：前摇走完之后的**身体**改由整帧素材演（趴下 → 趴着打盹），
        # 见 `_sleep_chain_step`。所以"站着闭眼"从睡姿降级成了入睡的开头几秒。
        self._sleep_gen += 1
        gen = self._sleep_gen
        for alpha, delay in self.SLEEP_RAMP:
            if delay <= 0:
                self._sleep_stage(alpha, gen)
            else:
                QTimer.singleShot(int(delay * 1000),
                                  lambda a=alpha, g=gen: self._sleep_stage(a, g))
        self.say(random.choice(LINES["sleep"]), 2200)

    def _sleep_stage(self, alpha, gen):
        """前摇的一档。`alpha` 是要达到的**睁眼程度**，换算成深度交给 hold。

        两道守卫挡的是两种不同的失效，缺一不可：
        ① `sleeping` —— 唤醒之后队列里还剩几档挂着，不看它就会"人醒了眼睛还闭着"。
        ② 代号 —— 唤醒后 1.7 秒内再点一次"睡觉"会让两沓前摇叠在一起（`_fall_asleep`
           一定换代号），只看 ① 挡不住陈档插队：新前摇走到一半被上一次的最后一档顶闭。"""
        if self._user_hidden or not self.sleeping or gen != self._sleep_gen:
            return
        self.engine.set_hold(blink_pose(depth_for_alpha(alpha)), tag="sleep")

    def _sleep_chain_step(self):
        """睡着之后的**身体**：站着闭眼 →（前摇走完）趴下 → 趴着打盹。每帧看一眼。

        为什么是轮询不是回调：`SkelEngine.on_finish` 只被初始化成 None、从来没接上
        过线，挂上去等于挂在不存在的总线上；`_yawn_pending` 那套逐帧轮询才是这屋子
        已有的写法（`_maybe_sleep` 里那一段是范本）。

        三个状态各挡一种看得见的怪相：
          * `_doze` 还挂在引擎上 → 什么都不做。它是 loop=True，天生永不结束，
            只有 `wake()` 会叫停它；这里手痒重播一次 = 每帧从头循环。
          * `_lie_pending` 在放 → 等它把**最后一条帧**亮起来的那一刻换出去
            （`elapsed * fps >= count-1`）。等到它自己淡出完再换，等于把
            "站着闭眼"的骨骼层又露回来一次 —— 那正是这条链要盖掉的东西。
            两份素材同一个 fit_box 高（550 源 px）、同一条脚线、同一张姿势
            （doze 的第 0 帧就是 sleep_down 的最后一帧），所以这一刀是**硬切也看不出来**，
            反而不能要淡入：淡入会把骨骼画在她身子底下。
          * 两个引用都空 → 该趴下了。挡在前面的三件事：引擎正忙（被拎起/被点，
            等它让开）、前摇还没走完（硬趴下会跟"沉下去→撑回去"那一档打架）、
            素材还没预热好（没装好就 play 会让 `Rig.render` 在主线程同步读 16 张
            PNG，卡的是整个窗口 —— 和点击路径同一条规矩）。
        最后一条顺带当重试：预热线程读进来的那一拍她就会自己趴下，不用等下次入睡。
        """
        if (self.cfg.get('dream_words') and self.cfg.get('bubble')
                and self.context.clock() >= self._next_dream and not self._quiet
                and not self.focus.quiet and self.isVisible() and not self._user_hidden
                and not self.bubble.isVisible() and not is_fullscreen_video()):
            self._next_dream = self.context.clock() + random.uniform(900,1800)
            self.say(random.choice(('唔……还有一口……','这朵云，好软呀……','小鱼别跑……')),3100)
        if self._sleep_bundle and not self.dragging:
            name = self._sleep_bundle.name
            if not self.cfg.get('auto_play') or name in self.cfg.get('disabled_auto_actions',()):
                if self._sleep_story is not None and self.engine.action is self._sleep_story:
                    self.engine.stop_action()
                self._sleep_story = self._sleep_bundle = None
            elif self._sleep_story is not None and self.engine.action is self._sleep_story:
                return
            elif not self._resume_sleep_hold and time.time()-self._asleep_at < self.SLEEP_RAMP[-1][1]:
                return
            elif self.rig.seqs.get(name):
                clip = StoryAction(self._sleep_bundle)
                if self.play(clip,Priority.AUTONOMOUS,force=True):
                    clip.accompany()
                    if self._resume_sleep_hold:
                        clip.elapsed = clip.length('enter')/clip.fps
                    self._resume_sleep_hold = False
                    self._sleep_story = clip
                    return
                self._sleep_bundle = None
            else:
                self._sleep_bundle = None
        if self._resume_sleep_hold:
            if not self.rig.seqs.get('doze_loop'):
                self._loader.request('doze_loop', priority=100)
                return
            self._resume_sleep_hold = False
            self._doze = A.doze_loop()
            self.play(self._doze, Priority.AUTONOMOUS, force=True)
            return
        if self._doze is not None:
            if self.engine.action is self._doze:
                return
            self._doze = None         # 被拖拽顶掉了 → 下面重新排"趴下"
        if self._lie_pending is not None:
            lie = self._lie_pending
            if self.engine.action is not lie:
                self._lie_pending = None
                return
            if lie.elapsed * lie.fps < lie.count - 1:
                return
            self._lie_pending = None
            doze = A.doze_loop()
            self.play(doze, Priority.AUTONOMOUS, force=True)
            if self.engine.action is doze:
                self._doze = doze
                doze.elapsed = doze.FADE   # 跳过进场淡入。必须在 play **之后**写：
                #                          # play 里 action.reset() 刚把它清成 0
            return
        if self.engine.action is not None:
            return
        if time.time() - self._asleep_at < self.SLEEP_RAMP[-1][1]:
            return
        if self.rig.seqs.get("sleep_down") is None or \
                self.rig.seqs.get("doze_loop") is None:
            # ★ 两条**一起**要齐才开这条链：只查 sleep_down 的话，交接那一刻
            #   `doze_loop` 没进内存 → 引擎里那条 lie 已经 finished、action 变 None
            #   → 下一拍 `_lie_pending` 被"已经不在放了"清掉 → 又从头排一次趴下，
            #   她就每 3 秒趴一次，直到预热线程读到 doze。查两条把这条路堵死：
            #   要么整条链会演，要么今晚站着睡（老行为）。
            self._loader.request("sleep_down", priority=50)
            self._loader.request("doze_loop", priority=50)
            return
        lie = A.lie_down()
        self.play(lie, Priority.AUTONOMOUS, force=True)
        # 只有真挂上才留引用：`play()` 里"同名动作在放就别重头来"那道闸可能让这次
        # 什么都没发生，排了队就永远等不到那个对象（和 `_yawn_pending` 同一课）。
        if self.engine.action is lie:
            self._lie_pending = lie

    def wake(self):
        if not self.sleeping:
            return
        self.sleeping = False
        self.state.set_sleeping(False)
        clip = self._sleep_story
        self._sleep_story = self._sleep_bundle = None
        self._resume_sleep_hold = False
        if clip is not None and clip is self.engine.action:
            self.engine.clear_hold()
            self.last_interaction = time.time()
            if clip.segment[0] == 'enter':
                self.engine.stop_action()
                self._wake_blink()
            else:
                clip.finish_loop()
            return
        # 这里**不**换代号：`sleeping` 已经变假，守卫 ① 接管了剩下的档位；
        # 而下次入睡自己会换代号。实测把 `+= 1` 加回来再删掉，没有任何判据会红 —— 死代码。
        lie, doze = self._lie_pending, self._doze
        self._lie_pending = self._doze = None
        fade_ms = 0
        if lie is not None and self.engine.action is lie:
            # 趴到一半被叫醒：把这条一次性序列**推到淡出起点**，让它用同一次 0.16 秒
            # 交叉淡化回站姿。直接换动作 = 硬切，帧几何和骨骼几何差 20px 宽 5px 脚低，
            # 肉眼就是"啪"一下（`FrameSeq.stop_soon` 的 docstring 讲的是同一件事）。
            lie.elapsed = max(lie.elapsed, lie.duration - lie.FADE)
            fade_ms = int(lie.FADE * 1000)
        elif doze is not None and self.engine.action is doze:
            doze.stop_soon()          # 循环序列只能这样收尾
            fade_ms = int(doze.FADE * 1000)
        if fade_ms:
            QTimer.singleShot(fade_ms + 30, self._wake_blink)
        else:
            self._wake_blink()
        self.last_interaction = time.time()

    def _wake_blink(self):
        """睡链退干净之后宣布醒来：撤闭眼档位 + 眨两下眼。

        拆出来是因为淡出这 0.16 秒里 `clear_hold()` 不能提前做：hold 一撤，淡出的
        下半程露出来的是**睁着眼**站着，等于她还没醒就先瞪着你。
        守卫：又叫她睡回去了（菜单里连点）就什么都别做；引擎被别人的动作占着
        （`force=True` 会把人家砍掉）也只撤 hold，不抢播。
        """
        if self.sleeping:
            return
        self.engine.clear_hold()
        if self.engine.action is None and not self.dragging:
            self.play(A.blink_double(), Priority.IDLE, force=True)

    # ================================================================ 绘制
    def paintEvent(self, ev):
        if self._frame is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(0, 0, self._frame)
        if self._sling_pull and self.cfg.get('sling_guide', True):
            dx, dy = self._sling_pull
            p.setRenderHint(QPainter.Antialiasing)
            p.translate(self.rect().center())
            p.rotate(math.degrees(math.atan2(-dy, -dx)))
            end = round(19 + min(180, math.hypot(dx,dy)) * .22)
            for color, thickness in (('#88423850', 5), ('#dffff3fb', 2)):
                pen = QPen(QColor(color), thickness)
                pen.setCapStyle(Qt.RoundCap)
                p.setPen(pen)
                p.drawLine(4, 0, end, 0)
                p.drawLine(end-7, -5, end, 0)
                p.drawLine(end-7, 5, end, 0)
        p.end()

    # ================================================================ 命中判定
    def _part_at(self, pos):
        """返回 head / cheek / body / None（None = 打在透明留白上）"""
        x, y = pos.x(), pos.y()
        if self._frame_alpha is not None:
            h, w = self._frame_alpha.shape
            if 0 <= x < w and 0 <= y < h and self._frame_alpha[y, x] <= 24:
                return None
        ry = (y - self.rig.pad_t) / max(1.0, self.rig.h)
        if ry < 0.42:
            rx = (x - self.rig.pad_l) / max(1.0, self.rig.w)
            if rx < 0.24 or rx > 0.76:
                return "cheek"
            return "head"
        return "body"

    # ================================================================ 鼠标
    @staticmethod
    def _pointer_time(ev):
        # Windows can deliver queued mouse events together after a slow render.
        # Use their original times, with a monotonic fallback for synthetic input.
        return ev.timestamp() / 1000.0 or time.monotonic()

    def _aim_drag(self, gp, now):
        trail = self._drag_motion.samples
        if trail and len(QGuiApplication.screens()) > 1:
            # Qt's logical desktops can have gaps on mixed-DPI Windows.
            # Crossing one pixel at a seam can otherwise look like a huge fling.
            old = QGuiApplication.screenAt(QPoint(*trail[-1][1:]))
            new = QGuiApplication.screenAt(gp)
            if old and new and old != new and (
                    old.devicePixelRatio() != new.devicePixelRatio()
                    or not old.geometry().adjusted(-1,-1,1,1).intersects(new.geometry())):
                trail.clear()
        target = gp - self.drag_offset
        self._drag_motion.aim((target.x(), target.y()), (gp.x(), gp.y()), now)

    def _cancel_drag_motion(self):
        self.story_memory.clear()
        self._story_press = None
        self._impacts.cancel()
        if self._scenes.current() == 'thrown':
            self._cancel_scene()
        self._sling_armed = False
        self._sling_pull = None
        if self.dragging:
            seq = self._drag_seq()
            if seq is not None:
                seq.stop_soon()
        self._drag_motion.cancel()
        self.dragging = False
        self.drag_moved = False

    def _advance_drag_motion(self, dt):
        if self._sling_armed and sys.platform == 'win32' and QGuiApplication.platformName() == 'windows':
            # A no-focus window only needs the Escape state during the gesture.
            import ctypes
            if ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000:
                self._cancel_drag_motion()
                return
        motion = self._drag_motion
        if not motion.active:
            return
        flight = motion.flight
        crossed = flight and flight.crossings
        position = motion.step(dt)
        if flight and not crossed and flight.crossings:
            self.screen_crossed.emit(flight.flight_id)
        self.move(*position)
        if not motion.active:
            if flight is not None:
                self._settle_impact(flight)
            self._schedule_position_save()

    def _drag_seq(self):
        """她当前挂着的「被拎起」循环（没挂就返回 None）"""
        a = self.engine.action
        if isinstance(a, FrameSeq) and a.loop and a.tag == "drag":
            return a
        return None

    def _drag_hold_start(self):
        """拖起来的第一帧 → 挂上「被拎起」整帧循环（`loop=True`，长度由松手决定）"""
        seq = self._drag_seq()
        if seq is not None:
            seq.resume()          # 淡出途中又拎起来：别"啪"一下重挂
            return
        # ★ 必须先查序列已经在内存里：第一次用到时 `Rig.render` 会在**主线程**
        #   同步读整沓 PNG（3~4 秒），拖拽正跟手，卡这一下比不演还糟。
        #   首次预热未完成时先保持跟手；已被淘汰的动画异步取回，仍拖着时再接上。
        if self.rig.seqs.get("drag_held") is None:
            if self._loader.was_evicted('drag_held'):
                self._drag_reload_generation = self._loader.generation
                self._loader.cache.pinned.add('drag_held')
                self._loader.request('drag_held', priority=100)
            return
        self.play(A.drag_held(), Priority.DRAG, force=True)

    def mouseDoubleClickEvent(self, ev):
        # Qt dispatches this only within the system double-click time and distance.
        self.mousePressEvent(ev)
        self._sling_armed = (ev.button() == Qt.LeftButton and self.dragging
                             and self.cfg.get('slingshot', True))

    def mousePressEvent(self, ev):
        self.story_memory.clear()
        self._stop_roam()
        if ev.button() == Qt.LeftButton:
            self._sling_armed = False
            self._sling_pull = None
            self.schedule.touch()
            self._cancel_scene()
            if self._drag_motion.active and self._drag_motion.flight is not None:
                self._settle_impact(self._drag_motion.flight, caught=True)
            self.wake()
            self.dragging = True
            self.drag_offset = ev.position().toPoint()
            self.drag_start = ev.globalPosition().toPoint()
            self.drag_moved = False
            self._drag_motion.begin((self.x(), self.y()),
                                    (self.drag_start.x(), self.drag_start.y()), self._pointer_time(ev))
            self.last_interaction = time.time()
            self.last_activity = time.time()
            current = self.engine.action
            self._story_press = (current.run_id if isinstance(current,StoryAction)
                                 and current.clickable() else None)
            if self._story_press is None:
                self.state.add("drag_lift")
            # Spring motion transforms the current complete frame, never the old skeleton skin.
            ev.accept()
        elif ev.button() == Qt.RightButton:
            self.menu.exec(ev.globalPosition().toPoint())
            ev.accept()

    def mouseMoveEvent(self, ev):
        if self.dragging:
            gp = ev.globalPosition().toPoint()
            if self._sling_armed:
                delta = gp - self.drag_start
                if delta.manhattanLength() >= QApplication.startDragDistance():
                    self._sling_pull = delta.x(), delta.y()
                elif self._sling_pull is not None:
                    self._cancel_drag_motion()
                self.update()
                ev.accept()
                return
            if (gp - self.drag_start).manhattanLength() > 5:
                if not self.drag_moved:
                    # 只在"真的拖起来"那一帧挂上，之后每帧都重挂会把动画一直拽回 t=0
                    self.drag_moved = True
                    self._drag_hold_start()
            if self.drag_moved:
                self._aim_drag(gp, self._pointer_time(ev))
                self.last_activity = time.time()
                now = time.time()
                if now >= self._drag_line_cd:
                    # 拖来拖去时每帧喊会吵，但一次都不喊又显得"举起来没反应"。
                    # 6 秒一句：LINES["drag"] 这一类以前从来没被引用过。
                    self._drag_line_cd = now + 6.0
                    self.say(random.choice(LINES["drag"]), 1800)
            ev.accept()

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton or not self.dragging:
            return
        self.dragging = False
        gp = ev.globalPosition().toPoint()
        distance = (gp - self.drag_start).manhattanLength()
        armed, self._sling_armed = self._sling_armed, False
        story_press, self._story_press = self._story_press, None
        pulled, self._sling_pull = self._sling_pull, None
        if armed and pulled and distance < QApplication.startDragDistance():
            self._cancel_drag_motion()
            ev.accept()
            return
        sling = armed and distance >= QApplication.startDragDistance()
        if sling or (not armed and (self.drag_moved or distance > 5)):
            if story_press is not None:
                self.state.add("drag_lift")
            if isinstance(self.engine.action,StoryAction):
                self.engine.stop_action()
            self._impacts.cancel()
            self._roam_displaced = False
            self._roam_after = self.context.clock() + 600
            now = self._pointer_time(ev)
            if not sling:
                self._aim_drag(gp, now)
            area = self._screen_at()
            if not sling and not area.contains(gp):
                # The spring can still be on the previous monitor.
                screen = QGuiApplication.screenAt(gp)
                if screen is not None:
                    area = screen.availableGeometry()
            bounds = (area.left(), area.top(),
                      max(area.left(), area.right()+1-self.width()),
                      max(area.top(), area.bottom()+1-self.height()))
            screens = QGuiApplication.screens()
            layout = None
            if len(screens) > 1:
                layout = FlightLayout(
                    [FlightScreen(s.geometry().getRect(), s.availableGeometry().getRect(),
                                  s.devicePixelRatio()) for s in screens],
                    (self.width(), self.height()))
            if sling:
                delta = gp - self.drag_start
                self._drag_motion.sling((delta.x(), delta.y()), bounds, layout,
                                        preferences=self.cfg.get('motion'))
            else:
                self._drag_motion.release(now, bounds, layout, preferences=self.cfg.get('motion'))
            self.move(round(self._drag_motion.x), round(self._drag_motion.y))
            seq = self._drag_seq()
            if seq is not None:
                # 松手只叫停，不直接换动作：循环序列自己永不结束，而硬切回站姿
                # 就是"啪"一下位移（stop_soon 走 0.16s 淡出）。
                seq.stop_soon()
            self.state.add("drop")
            self.say(random.choice(LINES["drop"]), 2200)
        else:
            self._drag_motion.cancel()
            part = self._part_at(ev.position().toPoint())
            action = self.engine.action
            consumed = (part is not None and isinstance(action,StoryAction)
                        and action.run_id == story_press and action.reveal())
            if part is not None and not consumed:
                self._handle_click(part)
            self._maybe_snap_to_ground()
        self._schedule_position_save()
        ev.accept()

    # 点击的轮换池，按部位分：顺序即"下一次先演哪个"的锚点，真播出去过的那条会被换掉。
    # 只收整帧序列，不收骨骼动作（理由见 _react_click 的 docstring）。
    # 脸颊没有池子 —— 骨骼只留眼睛，戳脸的反馈就只能是眨眼。
    CLICK_SEQS = {
        "body": (("sit_down", A.sit_video), ("wave", A.wave_video)),
        "head": (("patpat", A.patpat_video), ("shy_peek", A.shy_peek_video)),
    }

    def _react_click(self, part, rapid=False):
        """点她一下的可见反馈 —— 只有两条不换脸的路可走。

        骨骼那 16 条（摸头 4 / 戳脸 4 / 身上 4 / 狂戳 4）2026-09-29 全删：它们动的
        是 arm/head/torso/legs，一播就过不了 `Rig._idle_fast_ok`，画面上从新底图
        切回 19 层老皮（两张静息帧差 84% 像素）—— 点一下等于换一次脸。
        现在：点身上 → 坐下 / 挥手 轮换，点头顶 → 摸头反应 / 捂脸偷看 轮换
        （狂戳时都不轮换，只眨眼）；其余部位、首次预热尚未完成时只眨眼。
        已就绪过但被缓存淘汰的点击动作异步重载，真正开播才更新轮换记录。
        ★ 每个触发点都必须先查 `rig.seqs.get(name)`：序列没装好时 `Rig.render`
          会在主线程同步读整沓 PNG，点一下卡死 3~4 秒。
        ★ 蹦跳（hop）2026-09-30 从点击路径摘掉，只留菜单触发 —— 它的帽檐比待机
          宽 12.2%，一天被点几十次就把这个差值放大几十次（台账 #45）。
        """
        cand = () if rapid else self.CLICK_SEQS.get(part, ())
        pool = [(n, f) for n, f in cand if self.rig.seqs.get(n) is not None]
        if not pool:
            pool = [(n, f) for n, f in cand if self._loader.was_evicted(n)]
        if not pool:
            self.play(A.blink_double(), Priority.CLICK, force=True)
            return
        # 换的是"这个部位上次真演过的那条"，不是全局计数器：只剩一条就绪时它反复演自己，
        # 以后第二条热好了下一点立刻能轮到（不会被空转的指针推歪）。
        # 锚点必须按部位存：身上和头顶共用一个的话，中间夹一下身上就把头顶的锚点覆盖了，
        # 头顶于是永远演池首那条（tools/click_wiring_check.py 第 5b 节守这个）。
        pick = (pool[1] if (len(pool) > 1 and pool[0][0] == self._click_last.get(part))
                else pool[0])
        if self.play(pick[1](), Priority.CLICK, force=True):
            self._click_last[part] = pick[0]
        elif (self._pending_action is not None and
              self._pending_action['action'].name == pick[0]):
            self._pending_action['click_part'] = part

    def _settle_head_pats(self):
        self._track_head_pats(self.context.clock())

    def _track_head_pats(self, now, part=None, rapid=False):
        if self._closing:
            return
        if not hasattr(self, '_head_pats'):
            if part != 'head':
                return
            from core.pat_gesture import HeadPats
            self._head_pats = HeadPats()
            self._pat_timer = QTimer(self)
            self._pat_timer.setSingleShot(True)
            self._pat_timer.timeout.connect(self._settle_head_pats)
        count, heart = self._head_pats.advance(now, part, rapid)
        delay = self._head_pats.remaining(now)
        if delay is None:
            self._pat_timer.stop()
        else:
            self._pat_timer.start(max(1, int(delay * 1000) + 1))
        if count:
            soothed = self._valid_head_pat(count)
            if heart and not soothed:
                self._offer_context('head_pat', uuid.uuid4().hex)

    def _handle_click(self, part):
        from core.pat_gesture import RAPID_SECONDS
        now = time.time()
        pressed = self.context.clock()
        self.click_times = [t for t in self.click_times if pressed < t + RAPID_SECONDS]
        self.click_times.append(pressed)
        self.last_interaction = now
        self.last_activity = now
        st = self.state
        # 隔了很久才回来戳第一下：先"你怎么突然…"，别一上来就熟络
        long_back = now - st.last_interaction > 2400.0
        st.add("click_" + part)         # _part_at 只会给 head / cheek / body

        # 1.1 秒内第 3 下就算狂戳。cooldown 只决定"要不要再喊一次烦"，
        # 不决定要不要收手：第 4、5 下还在窗口里时也必须继续只眨眼 ——
        # 让它走正常分支就会把 5 秒的坐下/挥手一场场互相打断，读成抽搐。
        rapid = len(self.click_times) >= 3
        self._track_head_pats(pressed, part, rapid)
        if rapid and now > self.rapid_cooldown:
            self.rapid_cooldown = now + 2.4
            self._react_click(part, rapid=True)
            st.add("rapid")
            # 心情已经很差还被狂戳 = 真生气，不是"哎呀好烦"那种撒娇
            cat = "angry" if st.mood_tier == 0 else "rapid"
            self.say(random.choice(LINES[cat]))
            return

        self._react_click(part, rapid)
        if long_back:
            self.say(random.choice(LINES["surprise"]))
        else:
            self.say(random.choice(LINES[line_category(st, "click_" + part)]))

    # ------------------------------------------------------------ 悬停反应（已删）
    # 2026-09-29：光标划过她的窗口原本会抽 45% 「前倾」、25% 「挥手」，两条都是
    # 骨骼动作（torso/head/hat/arm_r）—— 一动就过不了 `Rig._idle_fast_ok`，画面上
    # 从新底图"啪"切回老骨骼皮（两张静息帧 84% 的像素不一样），1.6~1.9 s 后再切回来。
    #  desktop pet 的窗口一天要被鼠标扫过几十次，等于一天换几十次脸，所以整条删掉。
    # "她注意到你了"这件事由视线跟随光标来做（只写 eye_*/iris_*，一直在新底图上）。
    #
    # 同一天补刀：不止悬停，**所有**骨骼触发都下架了（点击 16 条、拖拽 3 条、
    # 菜单 40 条、托盘 4 条、见面招呼、「托腮看你」）。判据只有一条 ——
    # 只要动到 IDLE_EYE_BONES 以外的骨骼，就会掉回老皮，那就不该出现在运行时。
    # 现在还剩的可见反馈：只动眼睛的眨眼 / 已烘好的整帧序列（挥手、坐下、打字、
    # 被拎起；蹦跳 2026-09-30 起只从菜单触发，不再跟着点击走）。

    def wheelEvent(self, ev):
        ev.ignore()

    def contextMenuEvent(self, ev):
        self.menu.exec(ev.globalPos())

    # ================================================================ 气泡
    def set_user_visible(self, visible):
        self._visibility_generation += 1
        self._temporary_hidden = False
        if visible:
            QWidget.show(self)
            self.raise_()
        else:
            self._enter_hidden()
            QWidget.hide(self)

    def hide(self):
        if self._flag_changing:
            return QWidget.hide(self)
        self.set_user_visible(False)

    def show(self):
        if self._flag_changing:
            return QWidget.show(self)
        self.set_user_visible(True)

    def hideEvent(self, ev):
        # Bubble is an independent top-level window, so Qt does not hide it with us.
        self.bubble.hide()
        if not (self._closing or self._temporary_hidden or self._flag_changing):
            self._enter_hidden()
        super().hideEvent(ev)

    def _enter_hidden(self):
        if self._user_hidden:
            return
        self._stop_roam()
        if self.quick_notes:
            self.quick_notes.hide()
        self._cancel_drag_motion()
        self._cancel_scene()
        self.schedule.rest()
        self._visibility_generation += 1
        self._continuous_next = None
        self._handoff = None
        self._display_image = None
        self._hidden_was_ready = self.resources_idle()
        self._user_hidden = True
        self._guard_story()
        self._hidden_intervals = (self.timer.interval() if self.timer.isActive() else None,
                                  self.gaze_timer.interval() if self.gaze_timer.isActive() else None)
        self.timer.stop()
        self.gaze_timer.stop()
        self._pending_action = None
        self._loader.cancel_pending()
        self._prewarm_started = False
        self._warmer = None
        self._greeted = True
        self._sleep_gen += 1
        self._hidden_timer.start(1000)

    def _maintain_hidden_state(self):
        if not self._user_hidden or self._closing:
            return
        now = time.time()
        wall = max(0.0, now-self.last_tick)
        self.last_tick = now
        self.state.tick(wall)
        self.state.save()

    def showEvent(self, ev):
        super().showEvent(ev)
        if self.passthrough.active:
            self.passthrough.apply_window()
        if hasattr(self, '_display_watch'):
            self._display_watch.attach_window(self.windowHandle())
        if not getattr(self, '_user_hidden', False) or self._flag_changing or self._closing:
            return
        self._maintain_hidden_state()
        self._hidden_timer.stop()
        self._user_hidden = False
        self._visibility_generation += 1
        self.last_tick = time.time()
        self.typing_until = self.last_keypress = 0.0
        self.engine.stop_action()
        self._yawn_pending = self._lie_pending = self._doze = None
        self.engine.reset()
        if self.sleeping:
            self._maybe_wake()
        if self.sleeping:
            self.engine.set_hold(blink_pose(depth_for_alpha(0)), tag='sleep')
            self._resume_sleep_hold = True
            self._sleep_chain_step()
        else:
            self.engine.clear_hold()
            self._resume_sleep_hold = False
        self._play_next_at = time.time()+15
        self.idle_cooldown = 20
        self._warm_seqs()
        self.engine.step(0)
        self._render()
        self._apply_mask()
        self.update()
        for timer, interval in zip((self.timer, self.gaze_timer), self._hidden_intervals):
            if interval is not None:
                timer.start(interval)

    def closeEvent(self, ev):
        if self._controls is not None:
            self._controls.chat.services.close()
        self.passthrough.close()
        if self.quick_notes:
            self.quick_notes.close()
        self._cancel_drag_motion()
        self._settle_focus_task()
        self.setProperty('single_instance_closed',True)
        if getattr(self, '_close_quits', False) and not self._closing:
            self._quit()
        self._closing = True
        self.focus_timer.stop()
        self.context_timer.stop()
        if self._controls is not None:
            self._controls.close()
        self._display_watch.close()
        self.timer.stop()
        self.gaze_timer.stop()
        self._hidden_timer.stop()
        self._position_save_timer.stop()
        self._scale_timer.stop()
        super().closeEvent(ev)

    def say(self, text, ms=2600):
        if not self.isVisible() or not self.cfg.get("bubble", True):
            return
        self.bubble.show_text(text, ms)
        self._reposition_bubble()

    def _reposition_bubble(self):
        if not self.bubble.isVisible():
            return
        head = self.mapToGlobal(QPoint(self.rig.pad_l + self.rig.w // 2,
                                       self.rig.pad_t + int(self.rig.h * 0.06)))
        bw = self.bubble.width()
        scr = self._screen_at()
        x = head.x() - bw // 2
        x = max(scr.left() + 6, min(x, scr.right() + 1 - bw - 6))
        y = head.y() - self.bubble.height() - 4
        y = max(scr.top() + 6, min(y, scr.bottom() + 1 - self.bubble.height() - 6))
        self.bubble.move(x, y)

    # ================================================================ 动作入口
    @Slot(str)
    def _on_sequence_ready(self, name):
        if self._closing:
            return
        if name == 'drag_held' and getattr(self, '_drag_reload_generation', None) is not None:
            generation = self._drag_reload_generation
            self._drag_reload_generation = None
            if (generation == self._loader.generation and self.isVisible() and
                    self.dragging and self.drag_moved and not self._quiet and not self.sleeping):
                self._drag_hold_start()
        self._try_pending_action()

    @Slot(str, str)
    def _on_sequence_failed(self, name, reason):
        pending = self._pending_action
        if pending is not None and pending['action'].name == name:
            self._pending_action = None
            if self.isVisible():
                self.say("动作素材读取失败，已回到待机", 2200)
        self.storage_status.setText("动作素材读取失败，可重试加载：" + name)

    def _retry_sequence_loads(self):
        for name in list(self.rig._seq_errors):
            self._loader.request(name, priority=100, retry=True)

    def _try_pending_action(self):
        pending = self._pending_action
        if pending is None:
            return
        if (self._closing or pending['generation'] != self._loader.generation or
            time.monotonic() >= pending['expires'] or not self.isVisible() or
            self._quiet or self.dragging or self.sleeping):
            self._pending_action = None
            return
        action = pending['action']
        if getattr(action,'from_chat',False) and not self._chat_allowed(action.name):
            self._pending_action = None
            return
        typing = action.loop and action.tag == 'typing'
        # Typing responds to input and is governed by the companion switch.
        # The warm and cold paths must agree when the idle playlist is off.
        if (action.priority == Priority.AUTONOMOUS and not typing and
                (not self.cfg.get('auto_play', True) or
                 action.name in self.cfg.get('disabled_auto_actions', ()))):
            self._pending_action = None
            return
        if self.focus.quiet and action.priority <= Priority.AUTONOMOUS:
            self._pending_action = None
            return
        if (typing and
            (not self.cfg.get('companion', True) or self.last_keypress <= 0 or
             time.time()-self.last_keypress >= self.cfg.get('typing_exit_after', 2))):
            self._pending_action = None
            return
        if self._loader.status(action.name) != 'ready':
            return
        if self.engine.action is not None and self.engine.action.priority > action.priority:
            return
        self._pending_action = None
        started = self.play(action, force=pending['force'])
        if started and pending.get('click_part') is not None:
            self._click_last[pending['click_part']] = action.name
        if started and action.loop and action.tag == 'typing':
            self.state.add("companion")
            self._companion_line(time.time())

    def play(self, action, priority=None, force=False, replace_auto=False):
        if action is None:
            return
        if priority is not None:
            action.priority = priority
        cur = self.engine.action
        # 同名的待机/自主动作正在放就别重头来——
        # 否则"打字陪聊"这类每帧可能重复触发的逻辑会把动画一直拽回 t=0。
        if cur is not None and cur.name == action.name \
                and action.priority <= Priority.AUTONOMOUS:
            return
        # 自主小动作之间互相无条件顶替，免得排队等半天
        if replace_auto and cur is not None \
                and cur.priority <= Priority.AUTONOMOUS:
            force = True
        # 拖拽期间不接受外部动作（除非明确 force）
        if cur is not None and cur.tag == "drag" and not force:
            return
        if isinstance(action, FrameSeq) and not self.rig.seqs.get(action.name):
            self._loader.cache.pinned.add(action.name)
            status = self._loader.request(action.name, priority=100 if action.priority >= Priority.CLICK else 30)
            if status == 'failed':
                if action.priority >= Priority.CLICK:
                    self.say("动作素材不可用，可在菜单重试加载", 2200)
                return False
            pending = self._pending_action
            if pending is not None and pending['action'].priority > action.priority:
                return False
            if pending is None or pending['action'].name != action.name:
                self._pending_action = dict(action=action, force=force,
                                            generation=self._loader.generation,
                                            expires=time.monotonic()+5)
            # Keep the visible clip running while its replacement is decoded.
            if action.priority >= Priority.CLICK and cur is None:
                self.engine.play(A.blink_double(), force=True)
            return False
        # 记账放在所有闸门之后：被挡掉的播放不该扣她的体力。
        if isinstance(action, StoryAction):
            if len(self.rig.seqs.get(action.name) or ()) != action.count:
                return False
            action.generation = self._loader.generation
        # touch=False —— 她自己动一下不算"你在搭理她"，否则 last_interaction
        # 会被自主动作一直刷新，她就永远睡不着了。
        accepted = self.engine.play(action, force=force)
        if accepted:
            if action.name in ('shell_secret','precious_pebble','tomorrow_candy'):
                action.collection_id = uuid.uuid4().hex
            if action.name in self.AUTO_COOLDOWN:
                self._auto_started[action.name] = time.monotonic()
            self._handoff = None
            if (isinstance(action, FrameSeq)
                    and (cur is None or cur.tag not in ('drag', 'lie', 'doze'))
                    and action.tag not in ('drag', 'lie', 'doze')
                    and not self.engine.hold
                    and not self.sleeping and not self.dragging and self._display_image is not None):
                self._handoff = (action, self._display_image)
            pending = self._pending_action
            if pending is not None and action.priority >= pending['action'].priority:
                self._pending_action = None
            if getattr(action, 'record_effect', True):
                self.state.add(action.name, touch=False)
            self._protect_sequence_cache()
        return accepted

    # ================================================================ 菜单
    def moveEvent(self, event):
        super().moveEvent(event)
        panel = getattr(self,'quick_notes',None)
        if panel and panel.isVisible():
            panel.follow()

    def open_quick_notes(self):
        if self.quick_notes is None:
            from core.note_widgets import QuickNotes
            self.quick_notes = QuickNotes(self)
        self.quick_notes.show()
        self.quick_notes.follow()
        self.quick_notes.raise_()
        self.quick_notes.input.setFocus()
        return self.quick_notes

    def open_controls(self, page='actions'):
        if self._controls is None:
            from core.control_center import ControlCenter
            self._controls = ControlCenter(self)
        self._controls.tabs.setCurrentWidget(self._controls.pages[page])
        self._controls.show()
        self._controls.raise_()
        self._controls.activateWindow()
        self._controls.refresh()
        return self._controls

    def _chat_allowed(self, name):
        return (name in ('wave','quiet_applause','self_award','draw_heart')
                and name in SPECS and self.cfg.get('auto_play')
                and name not in self.cfg.get('disabled_auto_actions',())
                and not isinstance(self.engine.action,StoryAction)
                and not self._drag_motion.active and not self._editing_note
                and self._context_allowed(text=False))

    def chat_action(self, name):
        if not self._chat_allowed(name) or self._pending_action:
            return False
        factory = dict(self.CONTINUOUS_PLAY_SEQS).get(name)
        if not factory:
            return False
        action = factory()
        action.record_effect = False
        action.from_chat = True
        return bool(self.play(action,Priority.AUTONOMOUS,replace_auto=True))

    def cancel_chat_action(self):
        if self._pending_action and getattr(self._pending_action['action'],'from_chat',False):
            self._pending_action = None

    def add_control_entries(self, menu):
        menu.addAction('随身便签').triggered.connect(self.open_quick_notes)
        for label, page in [('动作预览与管理', 'actions'), ('统一设置', 'settings'),
                            ('专注陪伴', 'focus'), ('相处记录','records'), ('和她聊天','chat')]:
            entry = menu.addAction(label)
            entry.triggered.connect(lambda _=False, p=page: self.open_controls(p))
        menu.addSeparator()

    def add_local_task(self, title, due=None):
        from core.tasks import edit_deadline
        title = ' '.join(title.split())[:120]
        if not title or len(self.cfg['tasks']) >= 128:
            return False
        row = dict(id=uuid.uuid4().hex, title=title, done=False, seconds=0)
        if due is not None:
            row = edit_deadline(row, 'change', self.schedule.local_now(), due)
        self.apply_preferences({'tasks': self.cfg['tasks'] + [row]})
        return True

    def edit_deadline(self, identifier, operation, due=None):
        from core.tasks import edit_deadline
        now = self.schedule.local_now()
        self.apply_preferences({'tasks': [
            edit_deadline(t, operation, now, due) if t['id'] == identifier else t
            for t in self.cfg['tasks']]})

    def _deadline_tick(self):
        if not self.cfg.get('tasks') or self._closing or self.sleeping or self._quiet:
            return
        if self._user_hidden or self.focus.quiet or not self.isVisible() or self.dragging:
            return
        from core.tasks import collect_reminders
        before = self.cfg['tasks']
        records, notices = collect_reminders(before, self.schedule.local_now())
        if not notices or is_fullscreen_video() or self.bubble.isVisible():
            return
        # Commit before announcing. A failed write must leave the reminder retryable.
        self.cfg['tasks'] = records
        if not self._save_settings():
            self.cfg['tasks'] = before
            return
        title, due = notices[0]
        message = (f'有 {len(notices)} 条待办需要留意，去专注页看看吧。' if len(notices) > 1
                   else f'待办 · {due:%m月%d日 %H:%M}  {title[:32]}')
        if self.cfg.get('bubble', True):
            self.say(message, 6500)
        elif getattr(self, '_tray', None) and self._tray.isVisible():
            self._tray.showMessage('待办提醒', message)
        self._refresh_controls()

    def change_local_task(self, identifier, delete=False):
        from core.tasks import toggle_completion
        if identifier == self.focus_task_id:
            return
        notify = False
        records = []
        for task in self.cfg['tasks']:
            if task['id'] == identifier:
                if delete:
                    continue
                task, notify = toggle_completion(task)
            records.append(task)
        self.apply_preferences({'tasks': records})
        if notify:
            self._offer_context('task_complete', identifier)

    def _settle_focus_task(self):
        settlement = self.focus.take_settlement()
        if settlement is None:
            return
        session_id, seconds = settlement
        identifier = self.focus_task_id
        self.focus_task_id = None
        if identifier is not None:
            self.apply_preferences({'tasks': [dict(task, seconds=task['seconds'] + seconds)
                if task['id'] == identifier else task for task in self.cfg['tasks']]})
        self._record_focus(session_id, seconds)
        return session_id

    def _context_allowed(self, ignore_action=False, text=True):
        action = self.engine.action
        return (not self._closing and self.isVisible() and not self._user_hidden
                and not self._quiet and not self.dragging and not self.sleeping
                and not self.focus.quiet
                and (not text or self.cfg.get('bubble', True) and not self.bubble.isVisible())
                and (ignore_action or action is None or action.priority <= Priority.AUTONOMOUS)
                and not is_fullscreen_video())

    def _context_tick(self):
        if self._closing:
            return
        enabled = self.cfg.get('context_companion', True)
        idle = system_idle_seconds()
        message = self.context.observe(idle, enabled=enabled,
                                       allowed=enabled and self._context_allowed(text=False))
        if message:
            self._offer_context('return', uuid.uuid4().hex)
            if self._context_allowed():
                self.say(message, 5000)
            self.idle_cooldown = max(self.idle_cooldown, 30)
        waiting = (not self._greeted or (self.focus.kind == 'break' and self.focus.status == 'running')
                   or (getattr(self.engine.action, 'name', None) == 'wave'
                       and self.engine.action.priority == Priority.EMOTE))
        available = (not message and not self._scenes.current()
                     and self._context_allowed(text=False) and not self._drag_motion.active)
        cue = self.schedule.poll(idle, enabled=enabled and not waiting and self.cfg.get('auto_play', True),
                                 available=available, seen=self.cfg.get('scene_dates', {}))
        if cue:
            self._offer_context(*cue)

    def start_focus_session(self, kind, task_id=None):
        if self.focus.status in ('running', 'paused'):
            return
        self._settle_focus_task()
        task = next((t for t in self.cfg['tasks'] if t['id'] == task_id and not t['done']), None)
        self.focus_task_id = task['id'] if task and kind == 'focus' else None
        self.focus_task_title = task['title'] if self.focus_task_id else ''
        self.focus.start(kind, self.cfg['focus_minutes' if kind == 'focus' else 'break_minutes']*60)
        if kind == 'break':
            self.schedule.rest()
        self._enter_focus_quiet()
        self.focus_timer.start()
        self._refresh_controls()

    def _enter_focus_quiet(self):
        if self.focus.quiet:
            self._cancel_scene()
            self.bubble.hide()
            if self._pending_action is not None and self._pending_action['action'].priority <= Priority.AUTONOMOUS:
                self._pending_action = None
            self._maybe_companion()

    def pause_focus_session(self):
        if self.focus.status == 'paused':
            self.focus.resume()
            self._enter_focus_quiet()
            self.focus_timer.start()
        else:
            self.focus.pause(); self.focus_timer.stop()
            if self.focus.status == 'complete':
                self.focus_timer.start()
            self._focus_tick()
        self._refresh_controls()

    def cancel_focus_session(self):
        self._settle_focus_task()
        self.focus.cancel(); self.focus_timer.stop(); self._refresh_controls()

    def snooze_focus_session(self):
        self.focus.snooze(); self.bubble.hide(); self.focus_timer.start(); self._refresh_controls()

    def _focus_tick(self):
        if self._closing:
            return
        self.focus.tick()
        if self.focus.status == 'complete':
            session_id = self._settle_focus_task()
            if session_id is not None:
                self._offer_context('focus_complete', session_id)
            allowed = (self.isVisible() and not self._user_hidden and not self.sleeping
                       and not self.dragging and not self._quiet and self.cfg.get('bubble', True))
            if allowed:
                allowed = not is_fullscreen_video()
            kind = self.focus.take_reminder(allowed)
            if kind:
                text = '这一段专注完成啦，休息一下吧。' if kind == 'focus' else '休息结束啦，按你的节奏继续。'
                if kind == 'focus' and self.cfg.get('context_companion', True) and self.focus_task_title:
                    title = self.focus_task_title[:24] + ('…' if len(self.focus_task_title) > 24 else '')
                    text = f'为「{title}」专注了一段时间，辛苦啦！休息一下吧。'
                self.say(text, 7000)
                self.context.mark_message()
                self.focus_timer.stop()
        self._refresh_controls()

    def _refresh_controls(self):
        if self._controls is not None and self._controls.isVisible():
            self._controls.refresh()

    def do_action(self, fn):
        self.story_memory.clear()
        self._stop_roam()
        """菜单 / 托盘的统一入口：先记一次"你主动逗她"，再播。

        顺手 wake()：睡着时从菜单点"跳舞"，以前会让她一边挂着睡眠姿态一边跳
        （hold 在底下，动作叠在上面），看起来像抽风。
        """
        if self._user_hidden:
            self.show()
        self._cancel_scene()
        self.schedule.touch()
        self.wake()
        self.state.add("menu")
        self.play(fn(), Priority.CLICK, force=True)

    def _build_menu(self):
        self.menu = QMenu()
        self.add_control_entries(self.menu)
        self.add_action_menu(self.menu)
        self.menu.setToolTipsVisible(True)
        self.menu.addSeparator()

        # 这一条是给"状态层到底有没有在动"留的窗口：没有它，心情/精力只能
        # 靠猜或者去翻 json，改参数的时候等于闭眼调。
        act = QAction("她现在的状态", self)
        act.triggered.connect(self._say_state)
        self.menu.addAction(act)

        egg = self.menu.addMenu("整蛊")
        for label, fn in [("躲猫猫", self._peekaboo),
                          ("强制睡觉", self._sleep_now)]:
            act = QAction(label, self)
            act.triggered.connect(lambda _c=False, f=fn: f())
            egg.addAction(act)

        self.menu.addSeparator()

        speed = self.menu.addMenu("待机活跃度")
        self._speed_acts = []
        for label, v in [("安静", 0.55), ("正常", 1.0), ("活泼", 1.6),
                         ("多动症", 2.4)]:
            act = QAction(label, self, checkable=True)
            act.setChecked(abs(self.cfg.get("idle_speed", 1.0) - v) < 0.01)
            act.triggered.connect(lambda _c=False, val=v: self._set_speed(val))
            self._speed_acts.append((act, v))
            speed.addAction(act)

        for attr, key, label in [
            ("act_top", "always_on_top", "窗口置顶"),
            ("act_bubble", "bubble", "显示气泡"),
            ("act_mask", "mask", "透明区穿透"),
            ("act_comp", "companion", "打字陪聊"),
            ("act_talk", "idle_talk", "偶尔说话"),
            ("act_auto", "auto_play", "没人理时自己演动作"),
        ]:
            a = QAction(label, self, checkable=True)
            a.setChecked(bool(self.cfg.get(key, DEFAULT_CONFIG[key])))
            a.triggered.connect(
                lambda _c=False, k=key, act=a: self._toggle(k, act))
            setattr(self, attr, a)
            self.menu.addAction(a)

        self.menu.addSeparator()
        self.storage_status = QAction(_CONFIG_NOTICES[-1] if _CONFIG_NOTICES else "设置保存正常", self)
        self.storage_status.setEnabled(False)
        self.menu.addAction(self.storage_status)
        retry = QAction("重试保存设置", self)
        retry.triggered.connect(lambda: self._save_settings(manual=True))
        self.menu.addAction(retry)
        retry_assets = QAction("重试加载素材", self)
        retry_assets.triggered.connect(self._retry_sequence_loads)
        self.menu.addAction(retry_assets)
        self.menu.addAction("回到放置点").triggered.connect(self.return_to_placement)
        a = QAction("回到右下角", self)
        a.triggered.connect(self._reset_pos)
        self.menu.addAction(a)
        a = QAction("退出程序", self)
        a.triggered.connect(self._quit)
        self.menu.addAction(a)

    # -------------------------------------------------------- 菜单动作
    def _save_settings(self, manual=False):
        ok = save_config(self.cfg)
        if ok:
            self.storage_status.setText("设置保存正常")
            return True
        reason = _CONFIG_SAVE_ERROR or "无法写入配置文件"
        self.storage_status.setText("设置未保存：本次生效，重启可能丢失")
        if reason not in self._storage_logged_errors:
            self._storage_logged_errors.add(reason)
            log_diagnostic(os.path.join(os.path.dirname(CONFIG_PATH),NAME+'_diagnostics.jsonl'),
                           'config_save_failed',reason)
        if manual and reason not in self._storage_errors_seen:
            self._storage_errors_seen.add(reason)
            if self.isVisible() and not self._quiet:
                QMessageBox.warning(self, "设置未保存", "设置本次生效，但重启可能丢失。\n" + reason +
                                    "\n请检查保存目录是否可写，或使用与配置对应的程序版本。\n可在右键菜单重试保存设置。")
        return False

    def _toggle(self, key, act):
        self.apply_preferences({key: act.isChecked()}, manual=True)

    def apply_preferences(self, updates, manual=False):
        previous = dict(self.cfg)
        normalized = normalize_settings(dict(self.cfg, **updates), DEFAULT_CONFIG, (HEIGHT_MIN, HEIGHT_MAX))
        for key in updates:
            if key in DEFAULT_CONFIG:
                self.cfg[key] = normalized[key]
        if updates.keys() & {'category_weights', 'disabled_auto_actions', 'auto_play', 'continuous_play'}:
            self._continuous_next = None
            self._scene_row = None
        if 'tasks' in updates:
            linked = self.notes.unlink_missing(self.cfg['tasks'])
            if self._controls:
                self._controls.notes.refresh()
                if not linked:
                    self._controls.notes.status.setText('关联未保存，重开时将重试。')
            if self.quick_notes:
                self.quick_notes.refresh()
        if updates.keys() & {'context_companion', 'auto_play', 'continuous_play'}:
            self._cancel_scene()
            self._impacts.cancel()
        if updates.get('impact_reactions') is False:
            self._impacts.cancel()
            if self._scenes.current() == 'thrown':
                self._cancel_scene()
                self._continuous_next = None
        if updates.get('slingshot') is False and self._sling_armed:
            self._cancel_drag_motion()
        if 'roaming_mode' in updates and previous['roaming_mode'] != self.cfg['roaming_mode']:
            self._stop_roam()
            if self._roam_displaced and self.cfg['roaming_mode'] != 'explore':
                self._place_initial()
        if 'height' in updates:
            self.set_height(self.cfg['height'])
        if self.cfg['always_on_top'] != previous['always_on_top']:
            visible = self.isVisible()
            self._flag_changing = True
            try:
                self.setWindowFlag(Qt.WindowStaysOnTopHint, self.cfg['always_on_top'])
                if visible:
                    self.show()
            finally:
                self._flag_changing = False
        if not self.cfg['bubble']:
            self.bubble.hide()
        if self.cfg['mask'] != previous['mask']:
            self._mask_bool = None
            self._apply_mask(force=True)
        for key, attr in {'always_on_top': 'act_top', 'bubble': 'act_bubble', 'mask': 'act_mask',
                          'companion': 'act_comp', 'idle_talk': 'act_talk', 'auto_play': 'act_auto'}.items():
            getattr(self, attr).setChecked(self.cfg[key])
        self.engine.idle.speed = self.cfg['idle_speed']
        self.engine.idle.motion_enabled = self.cfg['idle_motion']
        for act, value in self._speed_acts:
            act.setChecked(abs(value-self.cfg['idle_speed']) < .01)
        self._save_settings(manual=manual)
        self._refresh_controls()

    def _set_speed(self, v):
        self.apply_preferences({'idle_speed': v}, manual=True)

    def set_height(self, h):
        h = max(HEIGHT_MIN, min(HEIGHT_MAX, int(h)))
        self._set_render_height(h)

    def _set_render_height(self, h):
        """Internal resolution/geometry checks; user size is fixed by set_height."""
        h = max(180, min(900, int(h)))
        if h == self.height_px and h == self.cfg.get("height"):
            return
        self._pending_h = h
        self._apply_pending_scale()

    def _apply_pending_scale(self, target_area=None, save=True):
        requested = self._pending_h
        if requested is None:
            return
        self._pending_h = None
        area = target_area or self._screen_at().getRect()
        estimate = (self.rig.canvas_w * requested / self.height_px,
                    self.rig.canvas_h * requested / self.height_px)
        h = fitted_height(requested, area, estimate, requested)
        self.cfg["height"] = requested
        if h == self.height_px:
            if save:
                self._save_settings(manual=True)
            return
        old_h = self.height_px
        self._cancel_drag_motion()
        # 保持脚底位置不动
        anchor = self._anchor_global()
        scale = h / float(old_h)

        self.height_px = h
        self._continuous_next = None
        self._handoff = None
        self._display_image = None
        self.rig = Rig(RIG_DIR, work_h=h, lazy_seqs=True, runtime_mode=True)
        self._loader.replace_rig(self.rig)
        self._pending_action = None
        self._warmer = None
        self._prewarm_started = False
        self.engine.idle.scale(h)
        # 平滑器里的当前值是按旧分辨率算的位移，按比例换算，避免跳一下
        new_cur = {}
        for k, v in self.engine.smooth.cur.items():
            ch = k.split(".", 1)[1]
            new_cur[k] = v * scale if ch in ("tx", "ty") else v
        self.engine.smooth.cur = new_cur
        if save:
            self._save_settings(manual=True)
        if h != requested:
            self.storage_status.setText(f"显示适配为 {h}px，{requested}px 大小偏好已保留")

        self.resize(self.rig.canvas_w, self.rig.canvas_h)
        position = (anchor.x() - self.rig.pad_l - self.rig.w // 2,
                    anchor.y() - self.rig.pad_t - self.rig.h)
        self.move(*clamp_position(area, (self.width(), self.height()), position))
        self._mask_bool = None
        # Publish a pose in the new size, including the initial idle channels.
        # An empty/stale pose can select the legacy skeletal fallback for one frame.
        self.engine.step(0)
        self._render()
        self._apply_mask(force=True)
        self.update()
        QTimer.singleShot(800, self._warm_seqs)     # 新分辨率下的帧序列重新预热
        if save:
            self._schedule_position_save()

    def add_action_menu(self, parent):
        actions = parent.addMenu("动作")
        actions.setToolTipsVisible(True)
        for label, factory in self.action_menu:
            row = actions.addAction(label)
            row.triggered.connect(lambda _c=False, f=factory: self.do_action(f))
            name = factory().name
            if name in self.rig._seq_errors:
                row.setEnabled(False)
                row.setToolTip("素材不可用，恢复素材后重启：" + self.rig._seq_errors[name])
        return actions

    def _say_state(self):
        m, e, a = self.state.describe()
        st = self.state
        self.say(f"心情 {m}｜精力 {e}｜和你 {a}"
                 f"（{st.mood:.0f}/{st.energy:.0f}/{st.affection:.0f}）", 3600)

    def _peekaboo(self):
        if self._user_hidden or self._closing:
            return
        self._visibility_generation += 1
        generation = self._visibility_generation
        self.wake()
        # 这里原来是 `_react_click("head")`：头顶接上 5.17 秒的摸头序列之后，那一下
        # 会被 0.7 秒后的 `hide()` 截成七分之一，读起来像演到一半被人拽走。
        # 所以招呼这一下写死成眨眼（就是头顶还没有素材时它本来的样子）。
        self.play(A.blink_double(), Priority.CLICK, force=True)
        self.say("不、不许看…", 1600)

        def _hide():
            if self._closing or self._user_hidden or generation != self._visibility_generation:
                return
            self.bubble.hide()
            self._temporary_hidden = True
            QWidget.hide(self)

        def _show():
            if self._closing or self._user_hidden or generation != self._visibility_generation:
                return
            self._temporary_hidden = False
            QWidget.show(self)
            self.raise_()
            # 冒出来这一下原来是蹦跳（`jump_video`），2026-09-30 跟着点击路径一起
            # 摘了。这里不走 `_react_click`：那条会轮换，"突然出现然后坐下"读着怪，
            # 招呼就该是挥手 —— 而且同样不能现场同步加载序列。
            if self.rig.seqs.get("wave") is not None:
                self.play(A.wave_video(), Priority.CLICK, force=True)
            else:
                self.play(A.blink_double(), Priority.CLICK, force=True)
            self.say("哇！", 1400)

        QTimer.singleShot(700, _hide)
        QTimer.singleShot(2000, _show)

    def _sleep_now(self):
        # 直接躺下。走 _maybe_sleep 的话要过 sleep_after>0 那道闸，
        # 把"睡着后"关掉的用户点这条就没反应了。
        if not self.sleeping:
            self.last_interaction = -1e9
            self._fall_asleep(forced=True)

    def _reset_pos(self):
        self._place_initial(reset=True)
        self._snap_to_ground()
        self._persist_position()

    def _quit(self):
        if self._closing:
            return
        self.passthrough.close()
        if self.quick_notes:
            self.quick_notes.close()
        self._settle_focus_task()
        self._persist_position()
        self.state.save(force=True)
        self._closing = True
        if self._controls is not None:
            self._controls.chat.services.close()
        self.focus_timer.stop()
        self.context_timer.stop()
        self.focus.cancel()
        if self._controls is not None:
            self._controls.close()
        self._pending_action = None
        self.timer.stop()
        self.gaze_timer.stop()
        self.bubble.close()
        self._loader.close(timeout=0)
        self._hidden_timer.stop()
        self._finish_quit()

    def _finish_quit(self):
        if self._loader.workers_running:
            QTimer.singleShot(20, self._finish_quit)
        else:
            QApplication.quit()


# ================================================================ 托盘
def build_tray(app, pet):
    ico = os.path.join(ASSETS, "front.png")
    if not os.path.exists(ico):
        ico = os.path.join(RIG_DIR, "head.png")
    tray = QSystemTrayIcon(QIcon(ico), app)
    tray.setToolTip(NAME + " 桌宠")

    m = QMenu()
    pet.add_control_entries(m)
    toggle = m.addAction("整只穿透（再次点击恢复）")
    toggle.setCheckable(True)
    toggle.setChecked(pet.passthrough.active)
    toggle.triggered.connect(pet.passthrough.set_active)
    pet.passthrough.tray_action = toggle
    a = m.addAction("显示 / 隐藏")
    a.triggered.connect(lambda: pet.hide() if pet.isVisible()
                        else (pet.show(), pet.raise_()))
    m.addAction("回到放置点").triggered.connect(pet.return_to_placement)
    reset = m.addAction("回到右下角")
    reset.triggered.connect(pet._reset_pos)
    m.addSeparator()
    # 和右键菜单同一张表（A.MENU_LIVE），免得托盘偷偷留后门：
    # 原来的摸头/开心/跳舞/伸懒腰全是骨骼动作，点一下就把她拽回 19 层老皮。
    pet.add_action_menu(m)
    m.setToolTipsVisible(True)
    m.addSeparator()
    act = m.addAction("睡觉")
    act.triggered.connect(pet._sleep_now)
    act = m.addAction("躲猫猫")
    act.triggered.connect(pet._peekaboo)
    m.addSeparator()
    q = m.addAction("退出")
    q.triggered.connect(pet._quit)
    tray.setContextMenu(m)
    tray.activated.connect(
        lambda r: (pet.show(), pet.raise_())
        if r == QSystemTrayIcon.Trigger else None)
    tray.show()
    pet._tray = tray
    return tray


# ================================================================ 入口
_LOG_PATH = str(_DATA_PATHS.log)


def _write_crash_log(text):
    """pythonw 启动时没有控制台，崩溃信息只能落到文件里。"""
    try:
        os.makedirs(os.path.dirname(_LOG_PATH), exist_ok=True)
        with open(_LOG_PATH, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass


def _main():
    global STATE_PATH
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(NAME)

    check_required_assets(RIG_DIR)

    # ---- 单实例保护 ----
    # 启动咕咕嘎嘎.bat 每次双击都会 start 一个新进程，**没有互斥**。开两个会
    # 落在同一个位置（_place_initial 是固定算式），上面那个的窗口把下面那个
    # 的角色挡住一块 —— 看起来就是"手臂被裁掉一截"。
    # 而且旧版 gugugaga.py / dist 里的 exe 也是同一个标题、同一个落点，
    # 一旦被误启动就和骨骼版叠在一起。
    if _instance_guard() is False:
        request_recall()
        return

    cfg = load_config()
    migrated_state, notice = migrate_state(_DATA_PATHS)
    STATE_PATH = str(migrated_state)
    if notice:
        _CONFIG_NOTICES.append(notice)
        log_diagnostic(os.path.join(os.path.dirname(CONFIG_PATH),NAME+'_diagnostics.jsonl'),
                       'state_migration',notice)
    log_diagnostic(os.path.join(os.path.dirname(CONFIG_PATH),NAME+'_diagnostics.jsonl'),
                   'data_paths',f'mode={_DATA_PATHS.mode}; config={CONFIG_PATH}; state={STATE_PATH}')
    pet = GugugagaSkel(cfg)
    pet._close_quits = True
    start_recall_listener(pet)
    pet.show()
    tray = build_tray(app, pet) if cfg.get("show_tray", True) else None
    app.aboutToQuit.connect(pet.stop_warmup)    # 退出别干等帧序列读完
    app.aboutToQuit.connect(lambda: pet.state.save(force=True))
    app.aboutToQuit.connect(pet._persist_position)

    QTimer.singleShot(900, lambda: pet.say("你好呀～我是 " + NAME + "！", 2800))
    QTimer.singleShot(1400, lambda: pet.engine.idle.poke_blink(True))
    sys.exit(app.exec())


_INSTANCE_GUARD = None          # 必须持有引用，否则共享内存会被提前释放


def _instance_guard():
    """True = 本进程是唯一实例；False = 已经有一个在跑。

    用 QSharedMemory 做互斥：Windows 下它落在内核的 file mapping 上，
    进程被强杀也会随句柄关闭自动清理，不会留下"永远启动不了"的残锁。
    """
    return acquire_process_instance()


def main():
    """包一层全局异常捕获：闪退时把 traceback 写进 咕咕嘎嘎_error.log，
    并尽量弹一个对话框，免得"黑框一闪"什么都看不到。"""
    try:
        _main()
    except SystemExit:
        raise
    except BaseException:
        import traceback
        tb = (f"{NAME} 启动/运行异常\n"
              f"python: {sys.executable}\n"
              f"version: {sys.version}\n"
              f"cwd: {os.getcwd()}\n"
              f"{'-' * 60}\n{traceback.format_exc()}")
        _write_crash_log(tb)
        print(tb, file=sys.stderr)
        try:
            box = QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(None, NAME + " 启动失败",
                                 tb[-1800:] + f"\n\n完整日志：{_LOG_PATH}")
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
