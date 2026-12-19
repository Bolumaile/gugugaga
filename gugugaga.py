# -*- coding: utf-8 -*-
"""
咕咕嘎嘎 桌宠 —— 主程序
透明置顶窗口 + 动作状态机 + 光标追踪 + 拖拽物理 + 右键菜单 + 气泡对话
"""
import json
import math
import os
import random
import sys
import time

from PySide6.QtCore import (Qt, QTimer, QPoint, QPointF, QRect, QSize, Signal,
                            QPropertyAnimation, QEasingCurve)
from PySide6.QtGui import (QAction, QColor, QFont, QFontMetrics, QIcon, QImage,
                           QPainter, QPainterPath, QPen, QPixmap, QTransform,
                           QCursor, QGuiApplication)
from PySide6.QtWidgets import (QApplication, QMenu, QWidget, QSystemTrayIcon,
                               QLabel, QVBoxLayout)

# ================================================================ 路径与配置
def _app_root():
    """兼容 PyInstaller 打包后的资源路径"""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


ROOT = _app_root()
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.anim import Action, Pose, Priority, Track          # noqa: E402
from core import actions as A                                 # noqa: E402
from core.render import Sprite, draw_sprite                   # noqa: E402
from core.watcher import InputWatcher, is_fullscreen_video     # noqa: E402

# 源码模式: assets 在项目根; 打包模式: assets 在 _MEIPASS/assets
ASSETS = os.path.join(ROOT, "assets")

# 角色的名字。**所有给人看的文案都从这里取**，别再往字符串里硬写 ——
# 2026-09-26 改名时数过：窗口标题、托盘提示、问候气泡、冲突弹窗、崩溃弹窗
# 一共 8 处，硬写的话下一次改名必然漏几处。
NAME = "咕咕嘎嘎"

# 配置文件始终写到 exe 同目录(可持久化), 不写进临时解包目录
if getattr(sys, "frozen", False):
    CONFIG_PATH = os.path.join(os.path.dirname(sys.executable), NAME + "_config.json")
else:
    CONFIG_PATH = os.path.join(ROOT, "config.json")

DEFAULT_CONFIG = {
    "scale": 0.34,          # 角色显示缩放
    "always_on_top": True,
    "click_through": False,
    "idle_speed": 1.0,       # 待机动作频率倍率
    "bubble": True,          # 是否显示气泡
    "show_tray": True,
}

# ================================================================ 台词库
LINES = {
    "click_head": [
        "唔…好舒服…", "再摸摸嘛～", "嘿嘿…", "别、别摸啦…", "嗯…有点痒…",
        "你手好暖…", "喜、喜欢…", "就一下哦…",
    ],
    "click_cheek": [
        "呀！", "别戳啦～", "我、我要生气了！", "戳疼了啦…", "唔…你干嘛～",
        "嘿嘿…", "我的脸很好捏吗…",
    ],
    "click_body": [
        "嘿咻！", "你看我！", "转一圈～", "你好呀～", "抱抱～",
        "嗯…有事吗？", "我在这儿！",
    ],
    "rapid": [
        "别、别戳了！", "我要晕了…", "救命～", "呜…你好烦哦", "跑啦跑啦！",
        "哼！不理你了", "再戳就翻脸了哦",
    ],
    "drag": [
        "哇啊——", "放我下来！", "我会摔的…", "你轻点！", "诶诶诶？",
        "好高…好高…",
    ],
    "drop": [
        "呼…站住脚了", "吓死我了…", "你倒是说一声啊", "哼！", "我没事…",
    ],
    "happy": [
        "嘿嘿嘿～", "今天心情真好～", "贴贴！", "爱你哟～", "好开心！",
    ],
    "shy": [
        "别、别看我…", "唔…我脸好热", "讨厌啦～", "你、你在看哪里…",
    ],
    "sad": [
        "唔…好难过", "有点委屈…", "唉…", "我想静静…",
    ],
    "angry": [
        "哼！生气的！", "不理你了！", "你太过分了…", "自己玩去吧！",
    ],
    "surprise": [
        "哇！", "吓我一跳…", "诶诶诶？", "你怎么突然…",
    ],
    "idle": [
        "……", "嗯……", "困了…", "好安静啊", "你在忙什么呀？",
        "这桌面好大呀", "外面天气怎么样？", "要不要休息一下…",
        "我一直在这儿哦", "你的桌面好乱哦～",
    ],
    "walk": [
        "散步中～", "溜达溜达", "这里逛逛～", "我去那边看看",
    ],
    "sleep": [
        "Zzz…", "困死了…", "我先眯一会儿…", "晚安…",
    ],
    "companion": [
        "打字好快呀…", "你工作好认真哦", "我在这儿陪你～", "喝点水吧？",
        "要不要休息一下…", "认真的人最帅了",
    ],
    "coffee": [
        "给你～提提神！", "喝杯咖啡吧～", "别太累了哦", "加油！", "休息一会儿嘛…",
    ],
}


# ================================================================ 气泡
class Bubble(QWidget):
    """对话气泡(独立置顶小窗)"""

    POPUP_W = 220
    PAD = 10
    TAIL = 8

    def __init__(self, parent=None):
        super().__init__(None,
                         Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.Tool | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.text = ""
        self.font = QFont("Microsoft YaHei", 10)
        self.font.setHintingPreference(QFont.PreferFullHinting)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def show_text(self, text, ms=2600):
        self.text = text
        fm = QFontMetrics(self.font)
        # 自动换行
        max_w = self.POPUP_W - self.PAD * 2
        lines = self._wrap(text, fm, max_w)
        tw = max((fm.horizontalAdvance(l) for l in lines), default=0)
        th = fm.height() * len(lines)

        self._lines = lines
        self._tw = tw
        self._th = th
        self.resize(tw + self.PAD * 2, th + self.PAD * 2 + self.TAIL)
        self.show()
        self.raise_()
        self._hide_timer.start(ms)

    @staticmethod
    def _wrap(text, fm, max_w):
        out = []
        cur = ""
        for ch in text:
            if fm.horizontalAdvance(cur + ch) <= max_w:
                cur += ch
            else:
                out.append(cur)
                cur = ch
        if cur:
            out.append(cur)
        return out or [""]

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        w = self.width()
        h = self.height() - self.TAIL
        r = 12

        path = QPainterPath()
        path.addRoundedRect(0.5, 0.5, w - 1, h - 1, r, r)
        # 下方小尖角
        cx = w * 0.32
        path.moveTo(cx - 7, h - 1)
        path.lineTo(cx, h + self.TAIL - 1)
        path.lineTo(cx + 7, h - 1)
        path.closeSubpath()

        p.setPen(QPen(QColor(210, 200, 215), 1.4))
        p.setBrush(QColor(255, 253, 255, 246))
        p.drawPath(path)

        p.setFont(self.font)
        p.setPen(QColor(78, 68, 82))
        fm = QFontMetrics(self.font)
        y = self.PAD + fm.ascent()
        for line in self._lines:
            p.drawText(self.PAD, y, line)
            y += fm.height()
        p.end()


# ================================================================ 桌宠主窗口
class GugugagaPet(QWidget):

    def __init__(self, cfg):
        from core.single_instance import require_new_pet,register_pet
        require_new_pet()
        super().__init__(None,
                         Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.Tool)
        register_pet(self)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setMouseTracking(True)

        self.cfg = cfg
        self.scale = float(cfg.get("scale", 0.34))

        # ---- 立绘 ----
        self.sprites = {}
        for k in ("front", "side", "back"):
            p = os.path.join(ASSETS, f"{k}.png")
            if os.path.exists(p):
                self.sprites[k] = Sprite(p)
        if not self.sprites:
            raise SystemExit("缺少 assets/front.png, 请先运行 tools/prepare_assets.py")

        self.cur_sprite = "front"

        # ---- 姿态与动作状态机 ----
        self.pose = Pose()
        self.render_pose = Pose()      # 实际绘制用(带过渡)
        self.current = A.idle_breathe()
        self.current.priority = Priority.IDLE
        self.queue = []                # 待播放动作
        self.locked_until = 0.0        # 姿态保持(如坐下)
        self.locked_tag = ""

        # ---- 交互状态 ----
        self.dragging = False
        self.drag_offset = QPoint()
        self.hover = False
        self.click_times = []          # 连点检测
        self.last_click_part = ""
        self.rapid_cooldown = 0.0

        # ---- 自主行为 ----
        self.walk_target = None
        self.walk_speed = 0.0
        self.auto_cooldown = 2.5
        self.idle_cooldown = 3.0
        self.last_interaction = time.time()
        self.sleeping = False

        # ---- 光标追踪 ----
        self.gaze = QPointF(0, 0)
        self.gaze_smooth = QPointF(0, 0)
        self.gaze_timer = QTimer(self)
        self.gaze_timer.timeout.connect(self._track_cursor)
        self.gaze_timer.start(33)

        # ---- 键盘/活动联动 ----
        self.input_watcher = InputWatcher()
        self.last_activity = time.time()
        self.typing_until = 0.0
        self.typing_watch_until = 0.0
        self.coffee_done_at = 0.0
        self.work_start = time.time()
        self._quiet_mode = False    # 全屏时不打扰

        # ---- 气泡 ----
        self.bubble = Bubble()
        self.bubble_alpha = 0.0
        self.bubble_pos = (0, 0)

        # ---- 主循环 ----
        self.last_tick = time.time()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(16)          # ~60fps

        self._build_menu()
        self._place_initial()

    # ------------------------------------------------------------ 初始位置
    def _place_initial(self):
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(int(self.sprites["front"].w * self.scale),
                    int(self.sprites["front"].h * self.scale))
        self.move(scr.width() - self.width() - 120,
                  scr.height() - self.height() - 40)

    # ------------------------------------------------------------ 右键菜单
    def _build_menu(self):
        self.menu = QMenu()

        # 菜单是明确的用户指令, 一律 force 立即执行
        def menu_play(fn, locked="", loop=None):
            def _go():
                a = fn()
                if loop is not None:
                    a.loop = loop
                self.play(a, Priority.CLICK, locked=locked, force=True)
            return _go

        pose_menu = self.menu.addMenu("动作")
        for label, fn, lk in [
            ("站立", A.transition_stand, "stand"),
            ("坐下", A.auto_sit, "sit"),
            ("蹲下", A.auto_squat, "squat"),
            ("躺下睡觉", None, ""),
            ("跳舞", A.auto_dance, ""),
            ("敬礼", A.auto_salute, ""),
            ("挥手", A.auto_goodbye, ""),
            ("展示 pose", A.auto_show_pose, ""),
        ]:
            a = QAction(label, self)
            if label == "躺下睡觉":
                a.triggered.connect(self._sleep)
            else:
                a.triggered.connect(menu_play(fn, locked=lk))
            pose_menu.addAction(a)

        emo_menu = self.menu.addMenu("表情")
        for label, fn in [
            ("开心", A.emote_happy), ("害羞", A.emote_shy_cover),
            ("委屈", A.emote_sad), ("生气", A.emote_angry),
            ("惊讶", A.emote_surprised), ("比耶", A.emote_happy_wave),
            ("摸头", A.click_head_pat), ("鼓腮", A.click_cheek_puff),
            ("蹦跳", A.click_body_hop), ("头晕", A.rapid_dizzy),
        ]:
            a = QAction(label, self)
            a.triggered.connect(menu_play(fn))
            emo_menu.addAction(a)

        egg_menu = self.menu.addMenu("彩蛋")
        for label, fn in [
            ("躲猫猫", self._peekaboo),
            ("递咖啡", A.auto_coffee),
            ("托腮看你", A.auto_typing_watch),
            ("整理头发", A.idle_fiddle_ribbon),
        ]:
            a = QAction(label, self)
            if label == "躲猫猫":
                a.triggered.connect(fn)
            else:
                a.triggered.connect(menu_play(fn))
            egg_menu.addAction(a)

        self.menu.addSeparator()

        size_menu = self.menu.addMenu("调整大小")
        for label, s in [("小 (25%)", 0.25), ("中 (34%)", 0.34),
                         ("大 (45%)", 0.45), ("特大 (60%)", 0.60)]:
            a = QAction(label, self)
            a.triggered.connect(lambda _c=False, v=s: self.set_scale(v))
            size_menu.addAction(a)

        self.act_top = QAction("窗口置顶", self, checkable=True)
        self.act_top.setChecked(bool(self.cfg.get("always_on_top", True)))
        self.act_top.triggered.connect(self.toggle_top)
        self.menu.addAction(self.act_top)

        self.act_bubble = QAction("显示气泡", self, checkable=True)
        self.act_bubble.setChecked(bool(self.cfg.get("bubble", True)))
        self.act_bubble.triggered.connect(self.toggle_bubble)
        self.menu.addAction(self.act_bubble)

        self.act_through = QAction("鼠标穿透", self, checkable=True)
        self.act_through.setChecked(False)
        self.act_through.triggered.connect(self.toggle_through)
        self.menu.addAction(self.act_through)

        self.menu.addSeparator()
        a = QAction("回到原位", self)
        a.triggered.connect(self._place_initial)
        self.menu.addAction(a)

        a = QAction("退出程序", self)
        a.triggered.connect(self._quit)
        self.menu.addAction(a)

    # ------------------------------------------------------------ 菜单动作
    def set_scale(self, s):
        cx, cy = self.x() + self.width() // 2, self.y() + self.height() // 2
        self.scale = s
        self.cfg["scale"] = s
        save_config(self.cfg)
        self.resize(int(self.sprites[self.cur_sprite].w * s),
                    int(self.sprites[self.cur_sprite].h * s))
        self.move(cx - self.width() // 2, cy - self.height() // 2)
        self.update()

    def toggle_top(self, checked):
        self.cfg["always_on_top"] = checked
        save_config(self.cfg)
        self.setWindowFlag(Qt.WindowStaysOnTopHint, checked)
        self.show()

    def toggle_bubble(self, checked):
        self.cfg["bubble"] = checked
        save_config(self.cfg)
        if not checked:
            self.bubble.hide()

    def toggle_through(self, checked):
        # 鼠标穿透: 让点击落到下层窗口, 但仍可用托盘菜单关闭
        self.setAttribute(Qt.WA_TransparentForMouseEvents, checked)
        if checked:
            self.say("开启鼠标穿透啦～ 用托盘菜单关掉哦", 3200)

    def _sleep(self):
        self.sleeping = True
        self.play(A.sleep_deep(), Priority.CLICK, loop=True, locked="sleep",
                  force=True)
        self.say(random.choice(LINES["sleep"]))

    def _peekaboo(self):
        self.play(A.auto_peekaboo_out(), Priority.CLICK)
        QTimer.singleShot(650, self.hide)
        def back():
            self.show()
            self.raise_()
            self.play(A.auto_peekaboo_in(), Priority.CLICK)
            self.say("呀！被你找到啦～")
        QTimer.singleShot(1400, back)

    def _quit(self):
        save_config(self.cfg)
        self.bubble.close()
        QApplication.quit()

    # ------------------------------------------------------------ 气泡
    def say(self, text, ms=2600):
        if not self.cfg.get("bubble", True) or not text:
            return
        self.bubble.show_text(text, ms)
        self._reposition_bubble()

    def _reposition_bubble(self):
        bw, bh = self.bubble.width(), self.bubble.height()
        bx = self.x() + int(self.width() * 0.35) - 40
        by = self.y() - bh + 6
        scr = QGuiApplication.primaryScreen().availableGeometry()
        bx = max(4, min(bx, scr.width() - bw - 4))
        if by < 4:
            by = self.y() + self.height() - 10
        self.bubble.move(bx, by)

    # ------------------------------------------------------------ 动作调度
    def play(self, action, priority=None, loop=None, locked="", force=False):
        """
        切换动作。调度规则:
          1. 低优先级不能打断高优先级(待机不会打断拖拽/点击)
          2. 同优先级: 直接抢占 —— 用户点击必须即时响应
          3. 高优先级可打断低优先级, 并清空待播队列
          4. force=True: 无视优先级强制播放(拖拽等must-have场景)
        """
        if priority is not None:
            action.priority = priority

        # 睡觉状态只能被点击级以上的动作唤醒
        if self.sleeping and action.priority < Priority.CLICK and not force:
            return

        cur = self.current
        if cur is not None and not cur.finished and not force:
            if action.priority < cur.priority:
                # 优先级不足: 排队等待(限同类, 避免堆积)
                if len(self.queue) < 3:
                    self.queue.append(action)
                return
            if action.priority > cur.priority:
                # 抢占: 清空待播队列
                self.queue.clear()

        action.reset()
        self.current = action
        self.locked_tag = locked
        self.last_interaction = time.time()

        # "sleep" tag 的动作保持睡眠态; 其他非待机动作视为唤醒
        if action.tag not in ("idle", "sleep"):
            self.sleeping = False

        return action

    def _advance(self, dt):
        """推进当前动作, 完成后取队列或回落到待机"""
        if self.current:
            self.current.elapsed += dt
            if self.current.finished:
                if self.queue:
                    nxt = self.queue.pop(0)
                    nxt.reset()
                    self.current = nxt
                else:
                    # 回落到待机: 若锁定了姿态则保持
                    if self.locked_tag in ("sit", "squat", "stand", "sleep"):
                        keep = {
                            "sit": A.auto_sit, "squat": A.auto_squat,
                            "stand": A.transition_stand,
                        }.get(self.locked_tag)
                        if keep:
                            a = keep()
                            a.duration = 1e6      # 常驻
                            a.loop = True
                            self.current = a
                            return
                    if self.locked_tag == "sleep":
                        return
                    self.locked_tag = ""
                    self.current = self._pick_idle()

    def _pick_idle(self):
        """随机挑一个待机动作"""
        now = time.time()
        idle_gap = now - self.last_interaction

        pool = [
            (A.idle_breathe, 5.0),
            (A.idle_look_around, 2.4),
            (A.idle_zone_out, 1.8),
            (A.idle_sway, 1.6),
        ]
        if idle_gap > 12:
            pool.append((A.idle_yawn, 2.2))
            pool.append((A.idle_fiddle_ribbon, 1.8))
        if idle_gap > 25:
            pool.append((A.idle_shuffle, 1.6))
        if idle_gap > 60:
            pool.append((A.idle_sleepy, 2.4))

        fns, ws = zip(*pool)
        fn = random.choices(fns, weights=ws, k=1)[0]
        a = fn()
        a.priority = Priority.IDLE
        return a

    # ------------------------------------------------------------ 自主行为
    def _maybe_autonomous(self, dt):
        if self.dragging or self.sleeping:
            return
        if self.current and self.current.priority > Priority.AUTONOMOUS:
            return
        if self.locked_tag:
            return
        if self.walk_target is not None:
            return

        self.auto_cooldown -= dt
        if self.auto_cooldown > 0:
            return

        idle_gap = time.time() - self.last_interaction
        self.auto_cooldown = random.uniform(6.0, 16.0)

        # 久无操作 -> 睡觉
        if idle_gap > 120 and random.random() < 0.55:
            self._sleep()
            return

        r = random.random()
        if r < 0.34:
            # 自主散步
            scr = QGuiApplication.primaryScreen().availableGeometry()
            tx = random.randint(40, max(60, scr.width() - self.width() - 40))
            self.walk_target = tx
            self.walk_speed = random.uniform(26, 52) * random.choice([-1, 1])
            self.play(A.auto_walk(
                direction=1 if self.walk_speed > 0 else -1),
                Priority.AUTONOMOUS, loop=True)
            if random.random() < 0.35:
                self.say(random.choice(LINES["walk"]))
        elif r < 0.55:
            # 走到边角眺望
            self.cur_sprite = "side"
            self.play(A.auto_gaze(), Priority.AUTONOMOUS, loop=True)
            self._gaze_hold = time.time() + random.uniform(4, 7)
        elif r < 0.72:
            # 主动追光标
            scr = QGuiApplication.primaryScreen().availableGeometry()
            cx = QCursor.pos().x() - self.width() // 2
            cx = max(20, min(cx, scr.width() - self.width() - 20))
            self.walk_target = cx
            self.walk_speed = 40 * (1 if cx > self.x() else -1)
            self.play(A.auto_walk(direction=1 if self.walk_speed > 0 else -1),
                      Priority.AUTONOMOUS, loop=True)
        elif r < 0.86:
            # 蹲下观察桌面
            self.play(A.auto_sit_observe(), Priority.AUTONOMOUS, loop=True)
            self._gaze_hold = time.time() + random.uniform(5, 9)
        else:
            # 自言自语
            self.say(random.choice(LINES["idle"]), 3000)

    def _maybe_idle_talk(self, dt):
        if self.dragging or self.sleeping or not self.cfg.get("bubble"):
            return
        if self.bubble.isVisible():
            return
        self.idle_cooldown -= dt
        if self.idle_cooldown > 0:
            return
        self.idle_cooldown = random.uniform(38, 90)
        self.say(random.choice(LINES["idle"]), 3000)

    # ------------------------------------------------------------ 光标追踪
    def _track_cursor(self):
        c = QCursor.pos()
        cx = self.x() + self.width() * 0.5
        cy = self.y() + self.height() * 0.30      # 头部大致位置
        dx = (c.x() - cx) / 260.0
        dy = (c.y() - cy) / 260.0
        self.gaze = QPointF(max(-1, min(1, dx)), max(-1, min(1, dy)))

    # ------------------------------------------------------------ 键盘联动
    def _poll_input(self, dt):
        """轮询键盘状态, 维护打字时间窗"""
        typing, act = self.input_watcher.poll()
        if act > 0:
            self.last_activity = act
        if typing:
            self.typing_until = time.time() + self.input_watcher.window

    def _maybe_companion(self, dt):
        now = time.time()
        if self.dragging or self.sleeping or self.hover or self._quiet_mode:
            return
        if self.current and self.current.priority > Priority.AUTONOMOUS:
            return

        # 持续打字 -> 托腮看着你
        if now < self.typing_until:
            if not (self.current.tag == "companion" and self.current.loop):
                self.typing_watch_until = now + 8.0
                self.play(A.auto_typing_watch(), Priority.AUTONOMOUS, loop=True)
            else:
                self.typing_watch_until = now + 8.0
            return
        else:
            if self.current.tag == "companion" and now > self.typing_watch_until:
                self.play(self._pick_idle(), Priority.IDLE)
                return

        # 长时间连续工作 -> 递咖啡
        if (now - self.work_start > 2700 and
                now - self.coffee_done_at > 3600):
            self.coffee_done_at = now
            self.play(A.auto_coffee(), Priority.EMOTE)
            self.say(random.choice(LINES["coffee"]))

    # ------------------------------------------------------------ 主循环
    def _tick(self):
        now = time.time()
        dt = min(0.1, now - self.last_tick)
        self.last_tick = now

        # 1. 动作推进
        self._advance(dt)
        self._poll_input(dt)

        # 全屏(看视频/打游戏)时进入安静模式, 不做自主动作打扰
        self._quiet_mode = is_fullscreen_video()

        if not self._quiet_mode:
            self._maybe_autonomous(dt)
            self._maybe_companion(dt)
            self._maybe_idle_talk(dt)

        # 2. 处理行走位移
        if self.walk_target is not None:
            cur_x = self.x()
            step = self.walk_speed * dt
            new_x = cur_x + step
            done = False
            if (self.walk_speed > 0 and new_x >= self.walk_target) or \
               (self.walk_speed < 0 and new_x <= self.walk_target):
                new_x = self.walk_target
                done = True
            scr = QGuiApplication.primaryScreen().availableGeometry()
            new_x = max(0, min(new_x, scr.width() - self.width()))
            self.move(int(new_x), self.y())
            # 面向行走方向
            self.cur_sprite = "side" if self.walk_speed > 0 else "side"

            if done:
                self.walk_target = None
                self.cur_sprite = "front"
                self.play(A.transition_stand(), Priority.IDLE)

        # 3. 姿态采样
        self.pose = Pose()
        if self.current:
            self.current.apply(self.pose)

        # 4. 光标追踪覆盖眼球 / 悬停姿态
        if self.hover and not self.dragging:
            self.pose["eye_x"] = self.gaze.x() * 0.85
            self.pose["eye_y"] = self.gaze.y() * 0.7
            self.pose["head_x"] = self.gaze.x() * 4.0
            self.pose["head_y"] = self.gaze.y() * 3.0
        else:
            self.pose["eye_x"] = self.gaze.x() * 0.30
            self.pose["eye_y"] = self.gaze.y() * 0.22

        # 5. 平滑插值(让所有通道变化连续)
        k = 1.0 - math.pow(0.0016, dt)      # 帧率无关的指数平滑
        for ch in self.pose.v:
            cur = self.render_pose[ch]
            tgt = self.pose[ch]
            self.render_pose[ch] = cur + (tgt - cur) * k

        # 6. 窗口尺寸跟随姿态(轻微)
        self._resize_for_pose()

        # 7. 重绘 + 气泡
        self.update()
        if self.bubble.isVisible():
            self._reposition_bubble()

    def _resize_for_pose(self):
        sp = self.sprites[self.cur_sprite]
        sx = self.render_pose["sx"] * self.render_pose["squash"]
        sy = self.render_pose["sy"] * self.render_pose["squash"]
        w = int(sp.w * self.scale * max(0.5, sx)) + int(abs(self.render_pose["x"])) * 2 + 40
        h = int(sp.h * self.scale * max(0.5, sy)) + int(abs(self.render_pose["y"])) * 2 + 40
        # 防止无限增长
        want_w = max(int(sp.w * self.scale) + 60, w)
        want_h = max(int(sp.h * self.scale) + 60, h)
        if abs(want_w - self.width()) > 4 or abs(want_h - self.height()) > 4:
            cx = self.x() + self.width() // 2
            bx = self.x() + self.width() // 2
            by = self.y() + self.height()
            self.resize(want_w, want_h)
            self.move(bx - want_w // 2, by - want_h)

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, ev):
        p = QPainter(self)
        draw_sprite(p, self.sprites[self.cur_sprite], self.render_pose, self.scale)
        p.end()

    # ------------------------------------------------------------ 鼠标交互
    def _part_at(self, pos):
        """判断点击部位: head / cheek / body"""
        h = self.height()
        ry = pos.y() / max(1.0, h)
        if ry < 0.40:
            # 上半部分: 左右两侧 -> 脸颊, 中间 -> 头
            rx = pos.x() / max(1.0, self.width())
            if rx < 0.22 or rx > 0.78:
                return "cheek"
            return "head"
        return "body"

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.dragging = True
            self.drag_offset = ev.position().toPoint()
            self.drag_start = ev.globalPosition().toPoint()
            self.drag_moved = False
            self.last_activity = time.time()
            self.last_interaction = time.time()
            # 按住即时反馈: 被拎起(force: 拖拽必须立即响应)
            self.play(A.drag_lifted(), Priority.DRAG, loop=True, force=True)
            ev.accept()
        elif ev.button() == Qt.RightButton:
            self.menu.exec(ev.globalPosition().toPoint())
            ev.accept()

    def mouseMoveEvent(self, ev):
        if self.dragging:
            gp = ev.globalPosition().toPoint()
            if (gp - self.drag_start).manhattanLength() > 5:
                self.drag_moved = True
            new_pos = gp - self.drag_offset
            self.move(new_pos)
            if self.drag_moved:
                self.last_activity = time.time()
            ev.accept()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.dragging = False

            if self.drag_moved:
                # 拖拽结束: 随机 落地踉跄 / 摔倒
                scr = QGuiApplication.primaryScreen().availableGeometry()
                near_edge = (self.x() < 30 or
                             self.x() + self.width() > scr.width() - 30)
                if near_edge and random.random() < 0.5:
                    self.play(A.drag_edge_peek(), Priority.DRAG, loop=True)
                    self.say("我扒住啦～")
                    QTimer.singleShot(1600, self._after_drag_tidy)
                elif random.random() < 0.5:
                    self.play(A.drag_settle_stagger(), Priority.DRAG)
                    QTimer.singleShot(1400, self._after_drag_tidy)
                else:
                    self.play(A.drag_settle_fall(), Priority.DRAG)
                    QTimer.singleShot(2100, self._after_drag_tidy)
                self.say(random.choice(LINES["drop"]), 1800)

                # 保持在地面线
                self._snap_to_ground()
            else:
                # 单击: 按部位反应
                part = self._part_at(ev.position().toPoint())
                self._handle_click(part)
            ev.accept()

    def _after_drag_tidy(self):
        if self.dragging:
            return
        self.play(A.drag_tidy_up(), Priority.DRAG)
        self._snap_to_ground()

    def _snap_to_ground(self):
        """让角色贴回屏幕底部区域(不遮挡任务栏)"""
        scr = QGuiApplication.primaryScreen().availableGeometry()
        bottom = scr.height() - self.height() - 10
        if self.y() > bottom:
            self.move(self.x(), bottom)

    def _handle_click(self, part):
        now = time.time()
        # 连点检测: 1.1 秒内 >= 3 次
        self.click_times = [t for t in self.click_times if now - t < 1.1]
        self.click_times.append(now)
        rapid = len(self.click_times) >= 3

        self.last_interaction = now
        self.last_activity = now

        if rapid and now > self.rapid_cooldown:
            self.rapid_cooldown = now + 2.4
            fn = random.choice([A.rapid_panic, A.rapid_angry,
                                A.rapid_dizzy, A.rapid_flee])
            self.play(fn(), Priority.CLICK)
            self.say(random.choice(LINES["rapid"]))
            return

        if part == "head":
            fn = random.choice([A.click_head_pat, A.click_head_shy,
                                A.click_head_tsundere, A.click_head_happy])
            self.play(fn(), Priority.CLICK)
            self.say(random.choice(LINES["click_head"]))
        elif part == "cheek":
            fn = random.choice([A.click_cheek_puff, A.click_cheek_startle,
                                A.click_cheek_swat, A.click_cheek_smirk])
            self.play(fn(), Priority.CLICK)
            self.say(random.choice(LINES["click_cheek"]))
        else:
            fn = random.choice([A.click_body_hop, A.click_body_spin,
                                A.click_body_bow, A.click_body_hug])
            self.play(fn(), Priority.CLICK)
            self.say(random.choice(LINES["click_body"]))

    def enterEvent(self, ev):
        self.hover = True
        if not self.dragging:
            r = random.random()
            if r < 0.4:
                self.play(A.hover_lean(), Priority.AUTONOMOUS)
            elif r < 0.62:
                self.play(A.hover_wave(), Priority.AUTONOMOUS)
            elif r < 0.78:
                self.play(A.hover_shy(), Priority.AUTONOMOUS)

    def leaveEvent(self, ev):
        self.hover = False

    def wheelEvent(self, ev):
        d = ev.angleDelta().y()
        step = 0.03 if d > 0 else -0.03
        self.scale = max(0.15, min(0.85, self.scale + step))
        self.cfg["scale"] = round(self.scale, 3)
        save_config(self.cfg)
        ev.accept()

    def contextMenuEvent(self, ev):
        self.menu.exec(ev.globalPos())


# ================================================================ 托盘
def build_tray(app, pet):
    if not QIcon:
        return None
    ico_path = os.path.join(ASSETS, "front.png")
    tray = QSystemTrayIcon(QIcon(ico_path), app)
    tray.setToolTip(NAME + " 桌宠")

    m = QMenu()
    a = m.addAction("显示 / 隐藏")
    a.triggered.connect(lambda: pet.hide() if pet.isVisible() else (pet.show(), pet.raise_()))
    m.addSeparator()
    for label, fn in [
        ("摸头", A.click_head_pat), ("开心", A.emote_happy),
        ("跳舞", A.auto_dance), ("睡觉", pet._sleep),
        ("躲猫猫", pet._peekaboo),
    ]:
        act = m.addAction(label)
        act.triggered.connect(lambda _c=False, f=fn: pet.play(f(), Priority.CLICK))
    m.addSeparator()
    q = m.addAction("退出")
    q.triggered.connect(pet._quit)

    tray.setContextMenu(m)
    tray.activated.connect(
        lambda r: pet.show() and pet.raise_() if r == QSystemTrayIcon.Trigger else None)
    tray.show()
    return tray


# ================================================================ 配置
def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ================================================================ 入口
def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(NAME)
    from core.single_instance import acquire_process_instance, request_recall, start_recall_listener
    if not acquire_process_instance():
        request_recall()
        return

    cfg = load_config()
    pet = GugugagaPet(cfg)
    start_recall_listener(pet)
    pet.show()

    tray = build_tray(app, pet) if cfg.get("show_tray", True) else None

    # 启动问候
    QTimer.singleShot(900, lambda: pet.say("你好呀～我是 " + NAME + "！", 2800))

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
