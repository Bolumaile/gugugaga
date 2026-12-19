# -*- coding: utf-8 -*-
"""骨骼动画层：通道关键帧 + 缓动 + 分层混合 + 帧率无关平滑。

设计要点（改之前先读）:
  1. 姿态用**扁平字典**表示：`{"head.rot": 12.0, "torso.sy": 1.01}`。
     缺省 = 静息。只有核心/宿主边界上才转成 Rig 要的嵌套格式。
     扁平的好处：混合、平滑、关键帧都是"逐通道"操作，不用层层嵌套判断。
  2. **不做显式淡入淡出**。最终输出统一过一遍指数平滑，
     动作切换时的姿态跳变自然被摊成几百毫秒的过渡——
     等于每个动作白送一个 fade，省掉一整套权重管理。
  3. 合成顺序 base(待机) → hold(保持动作) → action(当前动作)，
     后者**整体覆写**前者中它声明过的通道。没声明的通道继续沿用它下面的值，
     所以"只动头"的动作不会把眨眼停掉。
  4. 平滑到静息附近的通道**吸附回静息**，让 Rig 的层缓存能命中
     （差 0.03px 也算"变过"，不吸附的话待机时眼层全在重绘，
      底图快路径也永远退不回"只贴一张图"）。
"""
import math
import random

from .anim import (Priority, EASINGS, ease_in_out_sine, ease_out_cubic,  # noqa: F401
                   ease_out_back, ease_out_elastic, ease_out_bounce)

CHANNELS = ("tx", "ty", "rot", "sx", "sy", "alpha", "top")
# 倍率类通道（静息 1）；其余偏移类静息 0。alpha 是透明度，静息 1。
SCALE_CH = ("sx", "sy", "alpha")

# 吸附阈值：小于它就当作静息，允许 Rig 命中缓存
# top 是"这一层提到最前"的开关（见 core.rig._draw_layers），静息 0 = 不提。
SNAP = {"tx": 0.05, "ty": 0.05, "rot": 0.02, "sx": 0.0005, "sy": 0.0005,
        "alpha": 0.002, "top": 0.02}

# ---------------------------------------------------------------- 位移单位
# 动作库里的 tx/ty 写的是**裸像素**，按 ACTION_REF_H 那档身高调出来的。
# 角色可以缩到 180 也可以放到 900（HEIGHT_MIN/MAX），裸像素不跟着缩的话，
# 同一套动作在最小尺寸上相对体型大 5 倍 —— 实测 idle_look_around 的 9px
# 虹膜行程在 H=180 下等于虹膜自身宽的 0.64 倍（眼白只剩 4px 余量，瞳孔直接
# 滑出眼白），在 H=360 下才是 0.32 倍。
# 所以 Action.sample() 出 tx/ty 时统一乘 hscale = 当前 H / ACTION_REF_H。
# rot / sx / sy 本来就是比例或角度，不参与。
ACTION_REF_H = 360.0


# ================================================================ 跟随滞后总则
# **这一节是"活"与"死"的分水岭，改之前先读**
#
# 图层是从一张立绘里切出来的，每层都是一块**硬图片**。如果所有骨骼用同一个
# 平滑时间常数，躯干 / 头 / 帽子 / 手脚会在**同一时刻**到达目标 —— 画面里
# 能读到的就只剩"一整块东西在平移"，也就是反复被指出的"贴纸感 / 拼接平移"。
#
# 真实运动里末端永远慢半拍：
#     躯干先动 → 脖子跟上 → 头再跟上 → 帽子最后甩一下；
#     手臂被肩膀带着走 → 停下来时还往回荡一点。
# 动画里叫 overlapping action（跟随滞后 / 交叠动作）。分两层实现：
#
#   A. **按骨骼给不同平滑时间常数**（BONE_LAG）
#      —— 让"该骨骼自己声明过的通道"晚到。
#   B. **按父骨骼角速度反向补偿**（FollowThrough）
#      —— 父骨骼动了、子骨骼没声明通道时 A 完全无效（子骨骼只是刚性跟随），
#         B 补上真正的惯性。
#
# A/B 都作用在**平滑之后的最终姿态**上，不回写平滑器状态，所以不会自激。

# A. 时间常数倍率。越靠末端越迟钝。1.0 = 基准。
# **别把间距压小**：第一版取的 0.55/0.62/0.92/1.30/1.45/2.05（间距 ~1.3 倍），
# 实测"头-躯干相对角"几乎没变（12.48° vs 12.42°）—— 因为动作里头的关键帧
# 本来就跟着躯干一起写，同步到达，光靠微小的 tau 差别读不出来。
# 现在拉到 2 倍以上间距（0.50 → 2.40），头/帽子明显晚到。
BONE_LAG = {
    "root": 0.50, "hips": 0.55, "torso": 0.85,
    "neck": 1.35, "head": 1.65, "hat": 2.40,
    "scarf": 1.85, "mouth": 1.25,
    "arm_l": 1.70, "arm_r": 1.70,
    "foot_l": 1.25, "foot_r": 1.25,
    # 眼睛必须"跟得上"，不能拖 —— 视线追视本来就有自己的平滑
    "eye_l": 0.50, "eye_r": 0.50, "iris_l": 0.35, "iris_r": 0.35,
}
DEFAULT_LAG = 1.0

# B. 层级（父在前，顺序有意义）与"拖拽时间常数"（秒）。
CHAIN = (
    ("hips", "root"),
    ("torso", "hips"),
    ("neck", "torso"),
    ("head", "neck"),
    ("hat", "head"),
    ("mouth", "head"),
    ("scarf", "torso"),
    ("arm_l", "torso"),
    ("arm_r", "torso"),
    ("foot_l", "hips"),
    ("foot_r", "hips"),
)
# 父骨骼角速度 × 该系数 = 子骨骼被反向拽的角度（度 / (度/秒) = 秒）。
# 0 = 刚性跟随；越大越"软"。
# **量级参考**：动作里 20° 的转动大约在 0.2~0.3s 内完成 => 角速度 70~100°/s，
# 乘 0.075 得 5~7.5°，肉眼刚好能看出"末端甩了一下"。取 0.02~0.03 时
# 只有 1~2°，等于没做（第一版就是这个问题）。
FT_GAIN = {
    "torso": 0.030, "neck": 0.055, "head": 0.095, "hat": 0.110,
    "mouth": 0.050, "scarf": 0.085,
    "arm_l": 0.095, "arm_r": 0.095,
    "foot_l": 0.035, "foot_r": 0.035,
}
# 单骨骼补偿上限（度）。**必须逐骨骼给**，不能一个全局值：
#   头只挨着脖子，偏 10° 就会在颈根拉出缝（看得出来"头和身子分家"）；
#   帽子本来就松松搭在头上，摆十几度反而更像毛绒玩偶。
FT_MAX = {
    "torso": 5.0, "neck": 4.0, "head": 6.0, "hat": 13.0,
    "mouth": 5.0, "scarf": 9.0,
    "arm_l": 12.0, "arm_r": 12.0,
    "foot_l": 5.0, "foot_r": 5.0,
}

# ---- 脚踩地 ----
# root.tx 是"整块平移"，是最刺眼的滑动来源，全部抵消；
# hips.tx 是重心转移，只抵消一部分（留一部分给脚，才像真的换重心）。
# 拖拽 / 被拎起来的动作必须关掉（脚是离地的，应该跟着甩）。
PLANT_ROOT = 1.00
PLANT_HIPS = 0.50
PLANT_MAX = 0.05          # 抵消上限（× H）


def rest_of(chan):
    return 1.0 if chan in SCALE_CH else 0.0


def key(bone, chan):
    return bone + "." + chan


def split(k):
    return k.split(".", 1)


# ---------------------------------------------------------------- 扁平姿态工具
def copy_pose(p):
    return dict(p)


def to_nested(flat):
    """扁平 -> Rig.world_matrices 需要的嵌套格式"""
    out = {}
    for k, v in flat.items():
        b, ch = split(k)
        out.setdefault(b, {})[ch] = v
    return out


def overlay(base, top):
    """top 覆写 base（不改动入参），返回新的扁平姿态"""
    out = dict(base)
    out.update(top)
    return out


def mix(a, b, w):
    """逐通道线性混合。w=0 取 a，w=1 取 b。"""
    if w <= 0.0:
        return dict(a)
    if w >= 1.0:
        return dict(b)
    out = {}
    for k in set(a) | set(b):
        va = a.get(k, rest_of(split(k)[1]))
        vb = b.get(k, rest_of(split(k)[1]))
        out[k] = va + (vb - va) * w
    return out


# ---------------------------------------------------------------- 关键帧轨道
class Track:
    """单通道关键帧。keys = [(归一化时间, 值), ...]"""

    __slots__ = ("keys", "easing", "fn")

    def __init__(self, keys, easing="inout"):
        self.keys = sorted(keys, key=lambda k: k[0])
        self.easing = easing
        self.fn = EASINGS.get(easing, ease_in_out_sine) if isinstance(easing, str) else easing

    def at(self, t):
        ks = self.keys
        if not ks:
            return 0.0
        if t <= ks[0][0]:
            return ks[0][1]
        if t >= ks[-1][0]:
            return ks[-1][1]
        for i in range(len(ks) - 1):
            t0, v0 = ks[i]
            t1, v1 = ks[i + 1]
            if t0 <= t <= t1:
                if t1 <= t0:
                    return v1
                return v0 + (v1 - v0) * self.fn((t - t0) / (t1 - t0))
        return ks[-1][1]


def t_(keys, easing="inout"):
    """简写：t_([(0,0),(1,1)]) -> Track"""
    return Track(keys, easing)


# ---------------------------------------------------------------- 动作
class FrameSeq:
    """整帧序列动作：直接播放预生成的整帧图，**绕过骨骼管线**。

    为什么要有它：骨骼版对"动手动脚"的动作有结构极限 —— 图层是从一张
    静止立绘硬切的，只在静息姿态下互相咬合，臂层一转就漏缝（实测 10°
    就开始，40° 全断开）。而 AI 生成的**整帧序列**（frames/out_final 那批）
    天然没有这个问题：每一帧都是完整重画的角色，体积、遮挡、形变全对。

    素材由 tools/make_seq.py 归一化到 rig/seq/<名字>/，Rig 装载时铺到画布上。
    姿态输出两个特殊键：`__frame.seq` / `__frame.idx`，Rig.render 见到就走
    帧路径。动作首尾各留 FADE 秒做与骨骼层的交叉淡化，掩盖"帧几何 ≠
    立绘几何"的跳变。

    注意：帧播放期间**视线跟随/眨眼暂停**（整张脸都在帧里），这是该路线
    已知的代价；换回来的是"动手动脚"终于自然。
    """

    FADE = 0.16              # 首尾交叉淡化时长（秒）

    def __init__(self, name, count, fps=8.0, loop=False,
                 priority=Priority.EMOTE, tag="frames", hold=None, snap=False,
                 record_effect=True):
        self.name = name
        # 试播素材可以与旧骨骼动作同名，但不继承旧动作的养成数值。
        self.record_effect = record_effect
        self.count = int(count)
        self.fps = max(0.5, float(fps))
        # 定格时长应当是**意图**，不是帧率的副产品。不写 hold 时它等于 count/fps，
        # 于是被上面那道 0.5 下限卡住：单帧素材最多只能停 2s（一张图想停 4 秒做不到，
        # 很荒谬）。给了 hold 就反推帧率绕开下限 —— 对真视频（fps 本来就高）无影响。
        if hold is not None:
            self.fps = self.count / max(0.1, float(hold))
        self.loop = loop
        # snap=True：相邻整帧之间**硬切**，不做线性插值。给"两张定格轮播"这种
        # 设计出来的交替用 —— 插值会把 5Hz 的抬手糊成一路溶解，看着像穿模。
        # 真视频（wave/hop）不开：帧多、相邻差得小，插值是为了 60Hz 引擎上不顺。
        self.snap = snap
        self.priority = priority
        self.tag = tag
        self.duration = self.count / self.fps + (0.0 if loop else 0.30)
        self.elapsed = 0.0
        self.speed = 1.0
        self._out_at = None       # 循环序列被叫停的时刻；None = 没停过

    def reset(self):
        self.elapsed = 0.0
        self._out_at = None

    def stop_soon(self):
        """叫一条**循环**序列收尾：再淡出 FADE 秒才算结束。

        为什么需要它：循环序列天生永不 finished（见 actions_skel.wave_video 里
        那条"loop 必须是 False"的教训），可"陪打字"要的正是永不自己结束、
        由外部叫停。而直接换掉动作 = 硬切 —— 静图和骨骼两套几何差 20px 宽、
        5px 脚低，肉眼就是"啪"地跳一下。所以停之前先淡出。
        幂等：已经在收尾就不再改锚点。非循环序列会自己结束，这里什么都不做。
        """
        if self.loop and self._out_at is None:
            self._out_at = self.elapsed + self.FADE

    def resume(self):
        """撤销 stop_soon()：淡出刚起头用户又敲起来了，别"啪"一下重坐回去。

        只在 loop 上有意义（非循环的自己会结束）。幂等。
        """
        if self.loop:
            self._out_at = None

    @property
    def progress(self):
        if self.loop:
            return (self.elapsed * self.fps / max(1, self.count)) % 1.0
        return min(1.0, self.elapsed / self.duration)

    @property
    def finished(self):
        if self.loop:
            # 循环序列只有被 stop_soon() 叫停、并且淡出走完才算结束
            return self._out_at is not None and self.elapsed >= self._out_at
        return self.elapsed >= self.duration

    def advance(self, dt):
        self.elapsed += dt * self.speed

    def sample(self, t=None):
        if t is None:
            t = self.progress
        # 浮点 idx（不取整）：Rig.render 会在相邻帧之间做线性插值，
        # 避免 60fps 引擎跑 24fps 视频时每 2.5 帧跳一次的"闪动"。
        # 非循环序列封顶到 count-1：t=1 时 idx 正好等于 count，取模会绕回第 0 帧，
        # 收尾那一下角色会闪回站姿。
        n = max(1, self.count)
        # Progress includes the short final-frame hold; frame cadence still uses fps.
        idx = t * n if self.loop else min(t * self.duration * self.fps, n - 1)
        if self.snap:
            idx = float(math.floor(min(idx, n - 1)))
        out = {"__frame.seq": self.name, "__frame.idx": float(idx),
               "__frame.wrap": 1.0 if self.loop else 0.0}
        if not self.loop:
            # 首尾交叉淡化：淡入/淡出期不遮住骨骼层（alpha<1 时 rig 会
            # 先画骨骼层再叠帧），中段才完全替换。
            tail0 = 1.0 - self.FADE / self.duration
            if t < self.FADE / self.duration:
                out["__frame.alpha"] = max(0.0, t / (self.FADE / self.duration))
                out["__frame.only"] = 0.0
            elif t > tail0:
                out["__frame.alpha"] = max(0.0, (1.0 - t) / (1.0 - tail0))
                out["__frame.only"] = 0.0
        else:
            # 循环序列中段是**帧独占**（素材自己首尾相接，不需要淡化）。
            # 但"陪打字"这种由外部叫停的循环不一样：进场/退场都是把整帧图
            # 盖到、撤出骨骼角色，两套几何不重合（实测轮廓重合 82.7%，
            # 静图窄 20px、脚低 5px），硬切就是"啪"一下跳。所以这里按**秒**淡。
            if self._out_at is not None:
                k = (self._out_at - self.elapsed) / self.FADE
            elif self.elapsed < self.FADE:
                k = self.elapsed / self.FADE
            else:
                k = 1.0
            if k < 1.0:
                out["__frame.alpha"] = max(0.0, min(1.0, k))
                out["__frame.only"] = 0.0     # 淡化期把骨骼层画在下面
        return out


class Action:
    """一个动作 = 若干 `"bone.chan" -> Track` + 时长 + 循环标记。

    轨道里的值是**绝对值**（不是偏移量），所以动作只声明它关心的通道。
    tx/ty 例外：它们是 ACTION_REF_H 档身高下的裸像素，sample() 会乘 hscale
    换算到当前身高（见上面的"位移单位"注释）。
    """

    def __init__(self, name, duration, tracks=None, loop=False,
                 priority=Priority.AUTONOMOUS, tag=""):
        self.name = name
        self.duration = max(0.001, float(duration))
        self.tracks = tracks or {}
        self.loop = loop
        self.priority = priority
        self.tag = tag
        self.elapsed = 0.0
        self.speed = 1.0
        self.hscale = 1.0

    # ---- 时间
    def reset(self):
        self.elapsed = 0.0

    @property
    def progress(self):
        if self.loop:
            return (self.elapsed / self.duration) % 1.0
        return min(1.0, self.elapsed / self.duration)

    @property
    def finished(self):
        return (not self.loop) and self.elapsed >= self.duration

    def advance(self, dt):
        self.elapsed += dt * self.speed

    def sample(self, t=None):
        """当前时刻的**部分**姿态（只含本动作声明过的通道）"""
        if t is None:
            t = self.progress
        out = {}
        s = self.hscale
        for k, tr in self.tracks.items():
            v = tr.at(t) if isinstance(tr, Track) else float(tr)
            if s != 1.0 and split(k)[1] in ("tx", "ty"):
                v *= s
            out[k] = v
        return out


# ---------------------------------------------------------------- 平滑器
class Smoother:
    """帧率无关的指数平滑，**每个骨骼有自己的时间常数**（见 BONE_LAG）。

    每个通道独立收敛；收敛到静息附近就**吸附**，让 Rig 层缓存能命中。
    """

    def __init__(self, tau=0.075, lag=None):
        self.tau = tau
        self.lag = BONE_LAG if lag is None else lag
        self.cur = {}

    def _k(self, dt, key_=None):
        if self.tau <= 0:
            return 1.0
        t = self.tau
        if key_ is not None:
            t *= self.lag.get(split(key_)[0], DEFAULT_LAG)
        if t <= 1e-6:
            return 1.0
        return 1.0 - math.exp(-dt / t)

    def step(self, target, dt):
        cur = self.cur
        for key_, tgt in target.items():
            c = cur.get(key_)
            if c is None:
                cur[key_] = tgt
                continue
            k = self._k(dt, key_)
            v = c + (tgt - c) * k
            ch = split(key_)[1]
            r = rest_of(ch)
            if abs(v - r) <= SNAP[ch]:
                v = r
            cur[key_] = v
        # 目标里没有的通道：收敛回静息后删掉
        for key_ in list(cur):
            if key_ in target:
                continue
            ch = split(key_)[1]
            r = rest_of(ch)
            v = cur[key_] + (r - cur[key_]) * self._k(dt, key_)
            if abs(v - r) <= SNAP[ch]:
                del cur[key_]
            else:
                cur[key_] = v
        return cur

    def snap_to(self, pose):
        """直接跳到目标（切换角色大小/重置时用）"""
        self.cur = dict(pose)


# ---------------------------------------------------------------- 惯性 / 踩地
class FollowThrough:
    """按父骨骼角速度给子骨骼一个**反向**补偿 —— 真正的交叠动作。

    为什么不能只靠 BONE_LAG：BONE_LAG 只让"自己声明过的通道"晚到。
    父骨骼动了、子骨骼没在动作里声明，子骨骼仍然刚性跟随（还是贴纸）。
    这里用一阶惯性：`comp = -gain × d(父世界角)/dt`。
    父骨骼转得越快，子骨骼被拽得越远；父骨骼停下，补偿自然回零。

    只读**姿态**不写平滑器状态，所以不会自激振荡。
    """

    def __init__(self):
        self.prev = {}

    def apply(self, p, dt):
        if dt <= 0.0:
            return
        # ① 先用**补偿前**的纯动作姿态算各骨骼世界角。
        #    为什么不把上一级的补偿算进来：那样每一级的补偿又成了下一级求导的
        #    输入，形成级联负反馈，1~3Hz 的动作会被放大好几倍
        #    （实测帽子相对摆幅 5.9° 理论值 → 量到 28.6°，帽子像要飞出去）。
        #    各级独立后，comp 就是干净的 `-gain × 父角速度`，可控且可预测。
        wrot = {"root": float(p.get("root.rot", 0.0))}
        for b, par in CHAIN:
            wrot[b] = float(p.get(b + ".rot", 0.0)) + wrot[par]

        inv = 1.0 / dt
        for b, par in CHAIN:
            g = FT_GAIN.get(b, 0.0)
            if g <= 0.0:
                continue
            pw = wrot[par]
            pv = (pw - self.prev.get(par, pw)) * inv       # 父世界角速度 deg/s
            comp = -g * pv
            lim = FT_MAX.get(b, 10.0)
            if comp > lim:
                comp = lim
            elif comp < -lim:
                comp = -lim
            if comp:
                p[b + ".rot"] = float(p.get(b + ".rot", 0.0)) + comp
        self.prev = wrot

    def reset(self):
        self.prev = {}


def plant_feet(p, H):
    """把"整块水平平移"从脚上摘掉，让下半身站在地上。

    root.tx / hips.tx 是**父级平移**，图层是硬图片 ⇒ 脚会被一起拖走，
    就是"贴纸在桌面上滑"。这里给脚加一个反向位移。
    被拎起来 / 悬空时不要调用（脚本来就应该跟着甩）。
    """
    dx = (PLANT_ROOT * float(p.get("root.tx", 0.0))
          + PLANT_HIPS * float(p.get("hips.tx", 0.0)))
    lim = PLANT_MAX * H
    if dx > lim:
        dx = lim
    elif dx < -lim:
        dx = -lim
    if abs(dx) < 0.01:
        return
    for s in ("l", "r"):
        k = "foot_%s.tx" % s
        p[k] = float(p.get(k, 0.0)) - dx


# ---------------------------------------------------------------- 待机驱动
class IdleDrive:
    """眼部待机驱动；身体循环由 SkelEngine.nested 提供时钟给整图渲染。

    幅度全部用**角色高度 H 的比例**表示，换分辨率不用改参数。

    ★ 2026-09-27 整帧化第 2 步：呼吸、重心摆动、自主转头、帽子滞后、围巾跟摆、
      惯性摆臂**全部删掉**。180px 的显示高度下这些换算下来是 1~3px 的亚像素位移
      （证据 rig/_check/_idle_motion_ab.png：站定时眼框外每帧 385 px 在变，
      全部来自这 13 条骨骼），肉眼读不出少了什么，却害渲染器每帧重拼 19 层。
      整体刚体变换（拖拽倾斜、起跳离地）由动作层写 root.*，不受影响。

    ★ 第 3 步之后，骨骼待机层只负责眨眼节律和视线。
      这两样的参数必须真，改回去之前先读 `tools/blink_gaze_check.py` 那七道闸门。
      并且它们**只许碰那 4 只眼睛** —— 写了别的骨骼就会把第 2 步的快路径打回原形
      （闸门⑥在盯着这件事）。
      2026-11-28：恢复轻呼吸与轻晃，但对合成后的正视图做脚底锚定变换，
      不恢复上述身体骨骼，也不破坏快路径。motion_enabled 可单独关闭身体动作。
    """

    # ---- 眨眼节律 ----------------------------------------------------
    # 真人实测：间隔是**对数正态**、平均 5.97 秒、而且**成簇**（刚眨完短时间内
    # 很容易再来一次）。原来写的是 uniform(1.8, 5.4)：均值 3.6 秒（太勤），方差被
    # 压成一个矩形（没簇、没长尾），读起来像节拍器。
    # 归一化关系：混合分布均值 = median × (p×短倍率 + 1−p) × e^(σ²/2)。
    BLINK_MEAN = 5.97
    BLINK_SIGMA = 0.45         # 对数正态的形状参数（ln 域标准差），越大越散
    BLINK_MAX = 11.0           # 截断：真实长尾会到 20s+，但她站着时除了眼睛什么都不动，
                               # 十几秒不眨会被读成"程序卡住了"
    CLUSTER_P = 0.30           # 这一跳是"紧跟上一眼的补眨"的概率
    CLUSTER_SHORT = 0.22       # 簇内间隔缩到几成
    # BLINK_MAX 那道截断是**重采**而不是夹死（夹死会在 11 秒处堆一根尖刺），
    # 重采会把混合分布的均值往下拽。BLINK_TRIM 是补偿倍率，拿验收脚本对着 20000
    # 次抽样实测校出来的：1.34 时均值 5.96 秒、CV 0.50、11% 是簇内的短间隔。
    BLINK_TRIM = 1.34
    BLINK_MEDIAN = (BLINK_MEAN * BLINK_TRIM
                    / ((CLUSTER_P * CLUSTER_SHORT + 1.0 - CLUSTER_P)
                       * math.exp(BLINK_SIGMA * BLINK_SIGMA / 2.0)))

    # ---- 视线 --------------------------------------------------------
    GAZE_DEAD = 0.055          # 指针方向变化小于此值（满量程 [-1,1]，1.0=300px）不接
    GAZE_SETTLE = 20.0         # 指针安静这么久 => 不再死盯，飘去随机驻留点
    DWELL_R = 0.55             # 驻留点离中心的最大比例
    DWELL_MIN, DWELL_MAX = 3.2, 8.5   # 一个驻留点停留多久（秒）

    def __init__(self, H=620.0, seed=None):
        self.H = float(H)
        self.rng = random.Random(seed)

        # ---- 眨眼 ----
        self.blink_t = -1.0
        self.blink_len = 0.155     # 一次眨眼的总时长（闭 35% / 开 65%）
        self.blink_span = 0.155    # 这一次实际用的时长（犯困时拉长）
        self.next_blink = 1.2
        self.blink_depth = 0.93
        self.drowsy = 0.0          # 0=精神，1=困得要死（见 set_drowsy）

        # ---- 视线 ----
        self.gaze = [0.0, 0.0]        # 宿主给的最新指针方向
        self.gaze_eff = [0.0, 0.0]    # 这一帧**实际在往哪儿看**（死区/驻留都算进来）
        self.gaze_cur = [0.0, 0.0]    # 平滑后 -> 真正画出来的
        self.gaze_lock = [0.0, 0.0]   # 上一次被接受的指针方向；死区按它比
        self.gaze_moved = -1e9        # 最后一次"指针真的动了"的时刻
        self.dwell = [0.0, 0.0]       # 当前驻留点
        self.dwell_at = 0.0           # 下一次换驻留点的时刻
        self.in_dwell = False
        self.gaze_tau = 0.16
        self.iris_range = 0.0135     # ×H，虹膜水平行程的一半
        self.iris_range_y = 0.0075

        self.t = 0.0
        self.clock = 0.0
        self.enabled = True
        self.motion_enabled = True  # Composed-image motion; eyes remain independent.
        self.speed = 1.0             # 待机动作频率倍率（1.0 = 正常）
        # 表情补丁的目标值（0..1）。动作层会覆盖它；待机层负责把静息值钉在 0。
        self.expr = {n: 0.0 for n in EXPR_BONES}

    # -------------------------------------------------- 外部输入
    def set_expression(self, name, v):
        """name ∈ EXPR_BONES；v=0 关闭。传 None 表示全部关闭。"""
        if name is None:
            for n in self.expr:
                self.expr[n] = 0.0
            return
        if name in self.expr:
            self.expr[name] = max(0.0, min(1.0, float(v)))

    def set_gaze(self, dx, dy, force=False):
        """dx/dy ∈ [-1,1]：光标相对角色的方向（宿主按 300px 归一）。

        ★ 死区：指针**小幅挪动**不当"你在动"。宿主是 30Hz 在采光标的，手搭在鼠标上
          也有 1~3px 的高频抖；原来每一个像素都改成目标，于是虹膜以 0.16 秒的时间
          常数在眼眶里不停擦动 —— 换算到 H=180 是亚像素颤动，读起来"眼神发飘"，
          而不是"在看你"。
        ★ 死区是跟**上一次被接受的方向**比，所以慢慢挪还是会攒够量跟上去，
          不是"挪一小段就再也不跟"。
        force=True 绕开死区（睡着时要把视线按回正中）。
        """
        dx = max(-1.0, min(1.0, float(dx)))
        dy = max(-1.0, min(1.0, float(dy)))
        if not force and math.hypot(dx - self.gaze_lock[0],
                                    dy - self.gaze_lock[1]) < self.GAZE_DEAD:
            return
        # ★ 死区没接住的东西**不能落到 self.gaze**：那是视线真正在追的目标。
        #   第一版把赋值写在了判断之前，于是"目标"照样每帧被微抖改写，
        #   死区只剩"延长 gaze_moved"一个作用 —— 闸门⑤量出来改前改后一模一样。
        self.gaze = [dx, dy]
        self.gaze_lock = [dx, dy]
        self.gaze_moved = self.clock

    def set_drowsy(self, v):
        """困倦程度 0..1：眨眼**变慢变长**、驻留点往下掉。

        ★ 故意**不增加眨眼次数** —— 计划里定死的：犯困的标志是"闭眼时间变长、
          睁不太开"，不是眨得更勤。次数一多就变成"紧张"而不是"困"。
        """
        self.drowsy = max(0.0, min(1.0, float(v)))

    def poke_blink(self, force=False):
        self.blink_t = 0.0
        if force:
            self.next_blink = 999.0

    def scale(self, H):
        self.H = float(H)

    # -------------------------------------------------- 主循环
    def step(self, dt):
        self.t += dt * self.speed
        self.clock += dt
        H = self.H
        p = {}

        # 眼睛平滑跟随
        gk = 1.0 - math.exp(-dt / self.gaze_tau)
        self.gaze_cur[0] += (self.gaze_eff[0] - self.gaze_cur[0]) * gk
        self.gaze_cur[1] += (self.gaze_eff[1] - self.gaze_cur[1]) * gk

        if not self.enabled:
            return p

        self._step_gaze()

        # ---- 视线：虹膜位移 ----
        gx, gy = self.gaze_cur
        irx = self.iris_range * H * gx
        iry = self.iris_range_y * H * gy
        for side in ("l", "r"):
            p["iris_%s.tx" % side] = irx
            p["iris_%s.ty" % side] = iry
        # 眼球整体也极轻微跟一点，避免"只有瞳孔在飘"
        p["eye_l.tx"] = 0.30 * irx
        p["eye_r.tx"] = 0.30 * irx
        # 上下看时轻微眯眼
        p["eye_l.sy"] = 1.0 - 0.05 * max(0.0, -gy)
        p["eye_r.sy"] = 1.0 - 0.05 * max(0.0, -gy)

        # ---- 眨眼 ----
        self._step_blink(dt, p)

        # ---- 表情补丁：常驻写 0，动作层可以覆盖它 ----
        # 为什么待机层也要写：Smoother 对"目标里没有的通道"是收敛回**静息值**，
        # 而 alpha 的静息值是 1.0 —— 动作结束后表情反而会涨到满。
        # 在 base 里写 0，等于给这三个通道一个正确的静息值。
        for n in EXPR_BONES:
            p[n + ".alpha"] = self.expr.get(n, 0.0)
        return p

    def _step_gaze(self):
        """决定这一帧往哪儿看：指针还活跃就跟，安静够了就飘去驻留点。"""
        dwell_now = self.clock - self.gaze_moved > self.GAZE_SETTLE
        if dwell_now:
            if not self.in_dwell:
                self.in_dwell = True
                # 从当前指针方向**滑开**，不要"啪"地瞬移到一个随机点
                self.dwell = list(self.gaze)
                self.dwell_at = self.clock
            if self.clock >= self.dwell_at:
                self.dwell = self._pick_dwell()
                slow = 1.0 + 0.6 * self.drowsy
                self.dwell_at = self.clock + self.rng.uniform(
                    self.DWELL_MIN, self.DWELL_MAX) * slow
            self.gaze_eff = self.dwell
        else:
            self.in_dwell = False
            self.gaze_eff = self.gaze

    def _pick_dwell(self):
        """随机驻留点：一个中心偏内的圆盘，犯困时整体往下掉。

        为什么要有：你不动她也不动、眼睛还钉在你上一次的位置上，180px 下就是
        "贴纸盯人"。真人看久了会自己飘走 —— 发呆、扫一下别处再回来。
        停留 3~8 秒换一次点，配上 0.16 秒的平滑时间常数，落点之间读起来就是
        一次小扫视（saccade），不用再单独做扫视模型。
        """
        a = self.rng.uniform(0.0, 2.0 * math.pi)
        r = self.DWELL_R * math.sqrt(self.rng.random())   # sqrt：圆内均匀，中心偏密
        return [r * math.cos(a),
                r * math.sin(a) * 0.55 + 0.30 * self.drowsy]

    def _next_blink_gap(self):
        """这一次眨完，隔多久再眨。"""
        cluster = self.rng.random() < self.CLUSTER_P
        med = self.BLINK_MEDIAN * (self.CLUSTER_SHORT if cluster else 1.0)
        for _ in range(16):
            g = med * math.exp(self.rng.gauss(0.0, self.BLINK_SIGMA))
            if g <= self.BLINK_MAX:
                return g
        return self.BLINK_MAX * 0.92

    def _step_blink(self, dt, p):
        if self.blink_t < 0.0:
            self.next_blink -= dt
            if self.next_blink <= 0.0:
                self.blink_t = 0.0
                # 困的时候闭得更久（实测犯困的标志就是闭眼时长涨，不是次数涨）
                self.blink_span = self.blink_len * (1.0 + 1.6 * self.drowsy)
        else:
            self.blink_t += dt
            if self.blink_t >= self.blink_span:
                self.blink_t = -1.0
                self.next_blink = self._next_blink_gap() * (1.0 + 0.5 * self.drowsy)
                return

        if self.blink_t < 0.0:
            return
        u = self.blink_t / self.blink_span
        # 闭得快、开得慢：闭 35%，开 65%；犯困时开眼那段再拖（半睁着才像没睡醒）
        shut = 0.35 + 0.10 * self.drowsy
        if u < shut:
            a = ease_out_cubic(u / shut)
        else:
            a = 1.0 - ease_in_out_sine((u - shut) / (1.0 - shut))
        sy = 1.0 - self.blink_depth * a
        sq = sy
        for side in ("l", "r"):
            p["eye_%s.sy" % side] = sq
            p["iris_%s.sy" % side] = sq
            # 虹膜跟着上收，否则会从下眼睑漏出来
            p["iris_%s.ty" % side] = p.get("iris_%s.ty" % side, 0.0) \
                - self.H * 0.011 * (1.0 - sq)
            p["eye_%s.ty" % side] = -self.H * 0.0008 * (1.0 - sq)


# ---------------------------------------------------------------- 引擎
# 这些 tag 的动作里角色是**离地**的，脚不该被"踩在地上"的补偿拉回来
NO_PLANT_TAGS = ("drag",)


class SkelEngine:
    """base(待机) + hold(保持) + action(当前动作) → 平滑 → 惯性 → 表情 → 最终姿态。"""

    def __init__(self, idle=None, tau=0.075):
        self.idle = idle or IdleDrive()
        self.base = {}
        self.hold = None
        self.hold_tag = ""
        self.action = None
        self.queue = []
        self.smooth = Smoother(tau)
        self.ft = FollowThrough()
        self.grounded = True      # 拖拽 / 悬空时置 False（见 NO_PLANT_TAGS）
        self.pose = {}            # 平滑后的最终扁平姿态
        self.last_raw = {}
        self.on_finish = None

    # -------------------------------------------------- 控制
    def play(self, action, force=False, queue=False):
        """切换动作。force=True 时无视优先级直接切（菜单/拖拽用）。"""
        if action is None:
            return False
        if not force and self.action is not None \
                and self.action.priority > action.priority:
            if queue:
                self.queue.append(action)
            return False
        action.reset()
        self.action = action
        return True

    def set_hold(self, pose, tag=""):
        """常驻姿态（睡觉、坐下这类"状态"）。pose 为扁平字典或 None。"""
        self.hold = dict(pose) if pose else None
        self.hold_tag = tag

    def clear_hold(self):
        self.hold = None
        self.hold_tag = ""

    def stop_action(self):
        self.action = None
        self.queue.clear()

    # -------------------------------------------------- 每帧
    def step(self, dt):
        # 1. 待机层
        self.base = self.idle.step(dt)

        # 2. 动作推进
        a = self.action
        if a is not None:
            a.advance(dt)
            if a.finished:
                self.action = None
                if self.on_finish:
                    self.on_finish(a)
                if self.queue:
                    nxt = self.queue.pop(0)
                    nxt.reset()
                    self.action = nxt
                    a = nxt

        # 3. 合成：base -> hold -> action
        raw = self.base
        if self.hold:
            raw = overlay(raw, self.hold)
        act = self.action
        if act is not None:
            # 位移单位换算挂在这里而不是 play()：改窗口大小时 idle.H 会变，
            # 而动作可能正在播，那时已经没有 play() 可调了。
            if not isinstance(act, FrameSeq):
                act.hscale = self.idle.H / ACTION_REF_H
            raw = overlay(raw, act.sample())
        self.last_raw = raw

        # ★ 帧序列动作：整帧图替换整个角色，绕过骨骼管线。
        # - 帧本身"已经平滑过"，不能再过 Smoother（会去插值帧号）；
        # - FT 的 prev 要清零，否则动作结束回到骨骼时会被上一帧的零速度
        #   甩出一个大补偿；
        # - 交叉淡化期（__frame.alpha<1）保留骨骼层在下面，帧叠在上面。
        if isinstance(self.action, FrameSeq):
            self.ft.reset()
            self.pose = dict(raw)
            return self.pose

        # 4. 平滑
        # 注意：Smoother.step 返回的是它**内部的 cur 字典本身**（不是副本）。
        # 所以下面改姿态前必须复制一份，否则派生出来的 alpha 键会写进平滑器的
        # 状态里，下一帧被当成"待收敛通道"处理（曾直接 KeyError: 'alpha'）。
        self.pose = dict(self.smooth.step(raw, dt))

        # 4.5 惯性跟随 + 脚踩地
        # 必须在平滑之后：这两步是**姿态级**后处理，写回去会污染平滑器状态。
        self.ft.apply(self.pose, dt)
        grounded = self.grounded
        if self.action is not None and self.action.tag in NO_PLANT_TAGS:
            grounded = False
        if grounded:
            plant_feet(self.pose, self.idle.H)

        # 5. 眼睛/表情后处理（在平滑之后做：alpha 由已平滑的 eye.sy 派生，天然连续）
        face_fix(self.pose, self.idle.H)
        return self.pose

    def reset(self):
        """清空平滑/惯性状态（换窗口尺寸、程序重启时用）"""
        self.smooth.cur.clear()
        self.ft.reset()
        self.pose = {}

    def nested(self):
        pose = to_nested(self.pose)
        # Animate the composed front image without reactivating skeletal layers.
        # Keep this clock running through clips so their fade-out rejoins the
        # same moving idle backdrop. Holds (sleep/lying) remain stationary.
        if self.idle.enabled and self.idle.motion_enabled and not self.hold:
            pose['__idle'] = {'time': self.idle.t}
        return pose


# ---------------------------------------------------------------- 眼睛/表情后处理
# eye.sy 压到 1-LID_FULL 以下即视为"完全闭合"
LID_FULL = 0.60
# `face_fix` 里那两处 1.60 的唯一出处：眼睛淡出速率 = 补丁淡入速率，
# 保证"眼睛完全消失"早于"补丁完全显形"（否则同时半透明 = 重影）。
LID_GAIN = 1.60


def lid_alpha(depth):
    """闭眼深度(0..1) → 眼睛层的不透明度。**这条才是"看得见的闭"。**

    整帧待机路径只读 `eye_<侧>.alpha`（`Rig._render_idle_front` 明确不接 `sy`：
    新底图眼窝是平的皮肤，压扁看不出来）。这条曲线在
    depth ≥ LID_FULL/LID_GAIN = 0.375 就**饱和成 0** —— 再往深挖没有任何视觉变化。

    ★ 所以凡是要"分几档沉下去"的东西必须按 alpha 排，不能按深度排。
      台账 #50 栽过一次：四档深度 0.30/0.55/0.20/0.94 画出来是
      0.20/0.0/0.47/0.0 —— 第一档就已快闭死，第二、第四档是同一张图，
      观感等于"啪一下闭眼"。
    """
    return max(0.0, 1.0 - min(1.0, max(0.0, depth)) / LID_FULL * LID_GAIN)


def depth_for_alpha(a):
    """`lid_alpha` 的反函数：想让她睁到某个 alpha，`blink_pose` 该填多深。"""
    return max(0.0, min(1.0, (1.0 - a) * LID_FULL / LID_GAIN))


# 表情补丁的**虚拟骨骼名**：一对图层 ex_<名>_l / ex_<名>_r 共用一个通道。
# 动作里写 {"ex_smile.alpha": 1.0} 就行，face_fix 负责展开到左右两片。
# 增删表情：改 tools/make_face.py 的 EXPRS 表，并同步这一行。
# **只有两个**：frames/ 里能对齐的只有"笑眼"和"半眯"两种眼形，
# 闭眼交给闭眼补丁（eye_shut），原因见 tools/make_face.py 顶部注释。
EXPR_BONES = ("ex_smile", "ex_smirk")


def face_fix(p, H=340.0):
    """统一决定"眼睛这一片"由谁显示。就地改 p。

    三个来源，同一时刻只留一个（**先让位、再淡出**）：
      A. **闭眼补丁**（eye_shut_l/r）
         —— 眨眼 / 眯眼。动作库里几十处用 `eye.sy` 压扁表示闭眼，不逐个改动作，
            统一在这里翻译成"淡出眼睛 + 让闭眼补丁兜底"。
      B. **表情补丁**（ex_smile / ex_drowsy / ex_smirk）
         —— 笑眼、闭眼、半眯这类要靠 AI 重绘的眼睛，骨骼给不了。
      C. 正常眼睛（eye_l/r + iris_l/r）—— 没人顶上来的时候。

    **alpha 键名必须是 rig 真正读的那个**：
      rig.render 用 `LAYER_BONE[图层名]` 反查骨骼，eye_shut_l -> "shut_l"，
      所以这里要写 `shut_l.alpha`。写成 `eye_shut_l.alpha` 会**静默失效**
      （rig 读不到，补丁永远 alpha=1），表现是"所有表情看起来都一样"。
      踩过：写错键时闭眼补丁恒亮，把 ex_* 表情全盖住了。

    **关键设计：补丁是"常驻底"，不是"淡入的另一半"**（改之前先读）
      补丁图层在 _stack.json 里排在 head 之上、眼睛之下。闭眼时**只改变眼睛这一层**，
      背景始终恒定 => 不会出现"睁眼和闭眼同时半透明"的重影。
      反过来让补丁从 0 淡入（试过）会同时看见蓝瞳和闭眼弧线，很怪。

      但**表情之间**必须交接：闭眼补丁和表情补丁都是"闭着/半闭"的画，
      两个闭眼图之间互相交叉渐变不会有重影问题，所以
      `shut = 1 - top*LID_GAIN` —— top=0（纯眨眼）时 shut 恒为 1（背景恒定），
      有表情时 shut 快速让位给 ex_*。眼睛淡出速率同样取 LID_GAIN（=1.60），
      保证"眼睛完全消失"早于"补丁完全显形"。
    """
    stated = {}
    for n in EXPR_BONES:
        stated[n] = min(1.0, max(0.0, float(p.get(n + ".alpha", 0.0))))
    top = max(stated.values()) if stated else 0.0

    sy = float(p.get("eye_l.sy", 1.0))
    d = min(1.0, max(0.0, (1.0 - sy) / LID_FULL))

    hide = max(d, top)
    # top=0（纯眨眼、没有表情）时这一行**逐像素等于 `lid_alpha(1 - sy)`** ——
    # 排分档的人应该用 `lid_alpha` / `depth_for_alpha` 算，不要在这里改曲线。
    ea = max(0.0, 1.0 - hide * LID_GAIN)
    for k in ("eye_l", "eye_r", "iris_l", "iris_r"):
        p[k + ".alpha"] = min(p.get(k + ".alpha", 1.0), ea)

    for n in EXPR_BONES:
        a = stated[n]
        p[n + "_l.alpha"] = a
        p[n + "_r.alpha"] = a
        p.pop(n + ".alpha", None)      # 虚拟骨骼本身不进 rig，别残留

    shut = max(0.0, 1.0 - top * LID_GAIN)
    p["shut_l.alpha"] = shut           # 注意键名，见上面 docstring
    p["shut_r.alpha"] = shut


# 旧名保留（外部脚本可能还在用）
lid_fix = face_fix


# ---------------------------------------------------------------- 常用姿态片段
def blink_pose(depth=0.93):
    return {"eye_l.sy": 1.0 - depth, "eye_r.sy": 1.0 - depth,
            "iris_l.sy": 1.0 - depth, "iris_r.sy": 1.0 - depth}
