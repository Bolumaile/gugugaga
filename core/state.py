# -*- coding: utf-8 -*-
"""咕咕嘎嘎 内在状态层：心情 / 精力 / 好感。

**为什么要这一层**（GitHub 桌宠调研里四个项目不约而同都做了的东西）：
台词是 uniform 抽、睡着只看"多久没被碰"，所以第 3 分钟和第 3 小时看到的
她一模一样。这一层把"三个持续变化的数"接进台词和作息里。
（作息那条 2026-10-02 由台账 #62 又改了一次：入睡改看**整个桌面多久没输入**，
这一层只留下"精力档把阈值打折"这一个作用。）

★ 2026-09-29（台账 #38）起它**不再管选片**：那批骨骼小动作整条删掉了（动到眼睛以外的骨头
就掉回 19 层骨骼老皮 = 屏幕上换脸，判据是 `core/rig.py` 的 `Rig._idle_fast_ok`），
原先为选片准备的 `weight_scale` / `PetState.tier` / `scale_for` / `walk_chance` 一起删掉，
三个量各自的 `mood_tier` / `energy_tier` / `love_tier` 还在用。
★ 2026-10-02（台账 #62）**自主行为以"整帧动作池"的形式回来了**，但**不看这一层**：
没人碰她时从 `AUTO_PLAY_SEQS`（挥手 / 坐下）随机挑一条，挑哪条是等概率的，
精力档不参与选片。精力只在这两处还管事：**台词路由**（line_category）、
**入睡阈值**（sleep_gate，档 0 时阈值 ×0.45），外加眨眼节律
（`_tick` 把 energy 换算成 IdleDrive.set_drowsy 的困倦量）和动作后果记账（ACTION_EFFECT）。

公式直接抄现成的，不自己发明：
  * **VPet**：离线惩罚用"向目标靠拢"而不是"按缺席时长线性扣光"。
    线性扣的话隔天打开必然砸到最差档，一周没开就永远是最差档，
    玩家只会觉得惩罚是随机生成的。指数靠拢自带"越久越不敏感"。

三个量都是 0..100，各分 4 档（tier 0..3），**全部按真实流逝时间推进**：
合盖、关机、挂着不玩都照常走，所以第二天打开她"记得"发生了什么。
"""
import json
import math
import os
import random
import time

MAX = 100.0
TIER_CUTS = (25.0, 50.0, 75.0)      # → 档 0 / 1 / 2 / 3
AXES = ("mood", "energy", "affection")

# ---------------------------------------------------------------- 漂移速率
# 单位是**每分钟**。
ENERGY_AWAKE = 1.0        # 醒着自然掉：一小时 -60（原来 0.42=一小时 -25）
                          # ★ 2026-10-02 按台账 #58 调快：那条"困"链的前提是精力能掉到
                          #   第 1 档（打哈欠）/ 第 0 档（sleep_gate 砍到 45%）。
                          #   25/小时 ⇒ 从满精力走到要打哈欠要 2 小时以上，而入睡计时
                          #   只要碰一次键盘就清零，两个条件在真实使用里凑不齐。
ENERGY_ASLEEP = 5.2       # 睡着回血：约 19 分钟回满一档
ENERGY_OFFLINE = 3.0      # 程序没开 = 当她在睡，但比真睡慢一点
MOOD_TAU_MIN = 70.0       # 心情向目标靠拢的时间常数（约 80 分钟走到 e^-1）
AFFECTION_HALF_LIFE_MIN = 220.0     # 好感只按真实时间淡，3.7 小时减半
AFFECTION_FLOOR = 12.0    # 淡到底也留一点：没见面 ≠ 重新变回陌生人
MAX_CATCHUP_MIN = 60.0 * 24 * 30    # 补算上限 30 天，见 _advance 的说明

# 心情目标 = 底 + 精力贡献 + 好感贡献。
# 为什么**不**让"缺席"直接进这一项：缺席的代价已经落在好感上了，
# 再扣一次就是同一个 bug 罚两遍。三个量各管一件事，出问题才知道是哪个。
MOOD_BASE = 14.0
MOOD_W_ENERGY = 0.45
MOOD_W_AFFECTION = 0.40
# 自检：睡饱(A=80,E=90) → 86 档3；一周没开(A→12,E=100) → 64 档2（歇够了但生分）；
# 又累又生(A=15,E=5) → 23 档0。


def clamp(v):
    return MAX if v > MAX else (0.0 if v < 0.0 else v)


def tier_of(v):
    """0..100 → 0..3 档"""
    for i, cut in enumerate(TIER_CUTS):
        if v < cut:
            return i
    return len(TIER_CUTS)


# ================================================================ 动作后果
# 动作名（**Action.name**，不是工厂名）→ (Δ心情, Δ精力, Δ好感)。
# 这是让循环闭合的那一半 —— 只有偏好没有消耗的话，精力永远是满的。
# 挂在 gugugaga_skel.play() 上，所以菜单点出来的和她自己挑的都算。
#
# ⚠ 工厂名和动作名不是一回事（emote_shy 出自 hover_shy()、hop 出自
#   jump_video()、wave 出自 wave_video()）。这张表按**动作名**键入，因为
#   play() 那里只拿得到 action.name；tools/state_probe.py 会逐条核对键存在。
ACTION_EFFECT = {
    "auto_dance":    (6.0, -5.0, 0.6),
    "jump_joy":      (5.0, -4.0, 0.5),
    "hop":           (5.0, -4.0, 0.5),
    "wave":          (2.5, -1.5, 0.4),
    "wave_loop":     (2.5, -1.5, 0.4),
    "auto_coffee":   (4.0, 9.0, 0.5),     # 喝咖啡回精力，天经地义
    "stretch":       (2.0, -1.5, 0.2),
    "squat":         (1.0, -2.5, 0.2),
    "emote_cry":     (-4.0, -1.0, 0.8),   # 哭完反而被安慰到一点
    "emote_laugh":   (7.0, -2.0, 0.8),
    "emote_angry":   (-3.0, -1.5, -0.3),
    "emote_sleepy":  (-1.0, -3.0, 0.0),
}


# ================================================================ 台词选类
# (条件, 换成哪一类, 命中概率) —— 按顺序试，第一个命中的生效。
#
# **只换类别，不碰文案**：台词正文全在 gugugaga.py 的 LINES 里，这里只说
# "她这个状态更可能说哪一类"。所以新增一条规则不需要写文案，
# 改文案也不需要动规则。
#
# 顺序是有意的："跟你还不熟"要盖过"心情好"，否则熟络程度这条轴永远不生效。
# happy / shy / sad 三条正好接上 LINES 里**六条从来没人引用的死类别**
# （drag / angry / surprise 由 gugugaga_skel 的拖拽、狂戳、久别重逢三处直接取）。
LINE_RULES = [
    (lambda st: st.affection < 30.0, "shy", 0.35),
    (lambda st: st.mood_tier == 0, "sad", 0.35),
    (lambda st: st.mood_tier == 3, "happy", 0.30),
    (lambda st: st.energy_tier == 0, "sleep", 0.30),
]


def line_category(st, base, rng=None):
    rng = random if rng is None else rng
    for cond, cat, p in LINE_RULES:
        if cond(st) and rng.random() < p:
            return cat
    return base


# ================================================================ 交互事件
# 事件名 → (Δ心情, Δ精力, Δ好感)
EVENTS = {
    "click_head":   (4.0, -0.3, 1.6),
    "click_cheek":  (3.0, -0.3, 1.2),
    "click_body":   (3.5, -0.5, 1.4),
    "rapid":        (-6.0, -1.0, -1.2),   # 被连着狂戳会烦，好感也掉
    "drag_lift":    (-2.0, -0.4, 0.0),
    "drop":         (0.8, -0.6, 0.2),
    "menu":         (1.5, -0.2, 0.3),     # 你主动点菜单逗她 = 陪她玩
    "companion":    (1.2, -0.2, 0.5),     # 看你打字陪着你
    "idle_talk":    (0.4, 0.0, 0.1),
    "wake":         (2.0, 0.0, 0.3),
    "fell_asleep":  (0.5, 0.0, 0.0),
    "greet":        (3.0, 0.0, 0.8),
}


class PetState:
    """三个持续变化的数 + 落盘。不依赖 Qt，可以单独跑。"""

    def __init__(self, path, now=None):
        self.path = path
        self.mood = 62.0
        self.energy = 70.0
        self.affection = 26.0
        self.sleeping = False
        now = time.time() if now is None else now
        self.last_interaction = now     # 上次**真交互**（点/拖/菜单）的时间
        self.last_seen = now            # 上次程序活着的时间，用来补算离线
        self._dirty = False
        # 把"上次写盘"当成 45 秒前：否则刚起来的头 45 秒正好处在节流窗口里，
        # 用户玩两分钟就强杀的话等于什么都没存下来。
        self._last_save = now - 45.0
        self._load(now)

    # ------------------------------------------------------------ 读写盘
    def _load(self, now):
        raw = None
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            return                      # 没有/坏了都当第一次见面，不报错
        if not isinstance(raw, dict):
            return
        for k in AXES:
            try:
                v = float(raw[k])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(v):
                setattr(self, k, clamp(v))
        try:
            interaction = float(raw.get("last_interaction", now))
            if math.isfinite(interaction):
                self.last_interaction = min(now, interaction)
        except (TypeError, ValueError, OverflowError):
            pass
        try:
            seen = float(raw.get("ts", now))
        except (TypeError, ValueError, OverflowError):
            return
        if not math.isfinite(seen):
            return
        # 离线补算：把上次退出到现在这段时间照常推一遍。
        self._advance(max(0.0, now - seen), offline=True)

    def snapshot(self, now=None):
        now = time.time() if now is None else now
        return {
            "ver": 1,
            "ts": now,
            "last_interaction": self.last_interaction,
            "mood": round(self.mood, 3),
            "energy": round(self.energy, 3),
            "affection": round(self.affection, 3),
        }

    def save(self, force=False, now=None):
        """限流写盘：至少隔 45 秒，或者 force（退出 / 交互这类关键时刻）。

        先写 .tmp 再 os.replace —— 直接覆写的话，写到一半崩了就得到一个
        解析不了的 json，而"坏文件"会被 _load 静默当成第一次见面，
        攒出来的好感凭空清零，这种丢法查都不知道查什么。
        """
        now = time.time() if now is None else now
        if not force:
            # 没变化就别写；有变化也最多 45 秒一次。
            # 不节流的话这条路径在 _tick 里每帧都会落一次盘。
            if not self._dirty or now - self._last_save < 45.0:
                return False
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.snapshot(now), f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except Exception:
            return False                # 存档失败不能把主循环带崩
        self._last_save = now
        self._dirty = False
        return True

    # ------------------------------------------------------------ 时间推进
    def _advance(self, seconds, offline=False, now=None):
        """把真实流逝的 seconds 走完。offline=True 表示这段是程序没开着。

        补算上限 30 天：超过之后三个量都已经贴到各自的上/下限，
        再多算一分钟结果也一样，所以截断是**无损**的 —— 别让改系统时间
        或者一放假回来变成一次几小时的循环。
        """
        minutes = min(seconds, MAX_CATCHUP_MIN * 60.0) / 60.0
        if minutes <= 0.0:
            return
        if offline:
            self.energy = clamp(self.energy + ENERGY_OFFLINE * minutes)
        elif self.sleeping:
            self.energy = clamp(self.energy + ENERGY_ASLEEP * minutes)
        else:
            self.energy = clamp(self.energy - ENERGY_AWAKE * minutes)
        self.affection = max(AFFECTION_FLOOR, self.affection *
                             0.5 ** (minutes / AFFECTION_HALF_LIFE_MIN))
        target = (MOOD_BASE + MOOD_W_ENERGY * self.energy
                  + MOOD_W_AFFECTION * self.affection)
        k = 1.0 - math.exp(-minutes / MOOD_TAU_MIN)
        self.mood = clamp(self.mood + (target - self.mood) * k)
        if now is not None:
            self.last_seen = now
        self._dirty = True

    def tick(self, dt, now=None):
        now = time.time() if now is None else now
        self._advance(dt, now=now)

    # ------------------------------------------------------------ 事件
    def add(self, event, now=None, touch=True):
        """吃一个事件名（EVENTS / ACTION_EFFECT 里的键），两个表共用一套键名。

        touch=False 是给**她自己**用的：play() 里每播一个动作都记一次"被搭理"
        的话，last_interaction 就永远在刷新，她就永远睡不着 —— 好感衰减和
        睡眠判定都会废掉。只有真人做出来的事才要 touch。
        """
        d = EVENTS.get(event) or ACTION_EFFECT.get(event)
        if d is None:
            return
        self.mood = clamp(self.mood + d[0])
        self.energy = clamp(self.energy + d[1])
        self.affection = clamp(self.affection + d[2])
        self._dirty = True
        if touch:
            self.last_interaction = time.time() if now is None else now

    def touch(self, now=None):
        """记一次"她在被搭理"——好感按真实时间淡，这条决定衰减从哪算起。"""
        self.last_interaction = time.time() if now is None else now
        self._dirty = True

    def set_sleeping(self, flag, now=None):
        if bool(flag) == self.sleeping:
            return
        self.sleeping = bool(flag)
        self.add("fell_asleep" if self.sleeping else "wake", now)

    # ------------------------------------------------------------ 查询
    @property
    def mood_tier(self):
        return tier_of(self.mood)

    @property
    def energy_tier(self):
        return tier_of(self.energy)

    @property
    def love_tier(self):
        return tier_of(self.affection)

    def sleep_gate(self, base_sec):
        """该睡了没：困到档 0 时阈值缩到 45%，会提前找觉睡。"""
        if base_sec <= 0:
            return 0.0
        return base_sec * (0.45 if self.energy_tier == 0 else 1.0)

    MOOD_WORDS = ["很低落", "有点闷", "还不错", "开心得要飞起来"]
    ENERGY_WORDS = ["困得要死", "有点累", "挺精神", "精力旺盛"]
    LOVE_WORDS = ["还不熟", "开始习惯你了", "挺喜欢你的", "最喜欢你了"]

    def describe(self):
        return (self.MOOD_WORDS[self.mood_tier],
                self.ENERGY_WORDS[self.energy_tier],
                self.LOVE_WORDS[self.love_tier])

    def __repr__(self):
        return (f"PetState(mood={self.mood:.1f}/{self.mood_tier} "
                f"energy={self.energy:.1f}/{self.energy_tier} "
                f"affection={self.affection:.1f}/{self.love_tier})")
