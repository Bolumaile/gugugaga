# -*- coding: utf-8 -*-
"""骨骼渲染核心：把 rig/ 里切好的图层，按骨骼层级变换后合成。

设计要点（改之前先读）:
  1. **图层是全画布尺寸**，位置编码在图层自身里 => 不需要站位表。
     所以"世界变换"直接作用在整层上，静止时天然等于原图。
  2. 骨骼是**层级**的：W(bone) = W(parent) · M(bone)，
     M = T(pivot+t) · R(rot) · S(sx,sy) · T(-pivot)。
     眼睛挂头上、帽子挂头上，于是转头时它们自动跟着转，不用各写一遍。
  3. **性能**：13 张全画布图层，每帧都做仿射变换在 Python 里是撑不到 60fps 的。
     两个手段：
       a) 只变换图层自己的**外接框**（眼睛层只有 130x90，而不是 588x1102）；
       b) 按"该骨骼的世界矩阵是否变过"**缓存**结果——待机时每帧真正变的
          通常只有躯干、眼睛、虹膜、头四层。
"""
import json
import math
import os
import hashlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import threading
from io import BytesIO

import numpy as np
from PIL import Image

# 待机底图要按"程序里真正出现的那一帧"来烘，而 alpha 分配是 anim_skel 决定的，
# 所以这里反向依赖它（anim_skel 只依赖 anim，不成环）。
from .anim_skel import SCALE_CH, SNAP, face_fix, to_nested
from .sequence_catalog import frame_files, scan_sequences
from .sequence_pack import frame_reader

_DEFAULT_RIG_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rig")
_STALE_SEQ_WARNED = set()


def seq_frame_count(name, rig_dir=None):
    """磁盘上这条序列到底有多少帧。

    动作工厂（`actions_skel.wave_video`）以前把帧数写死在参数默认值里，换一次
    素材就得记得改代码 —— 忘了就出现"末段绕回第 0 帧"。让它自己问素材。
    """
    d = os.path.join(rig_dir or _DEFAULT_RIG_DIR, "seq", name)
    try:
        return len(frame_files(d))
    except (OSError,ValueError):
        return 0


def _warn_seq_stale_count(name, n, raw):
    """序列 count 写少了/多了：只叫一次，免得每帧刷屏。"""
    key = (name, n)
    if key in _STALE_SEQ_WARNED:
        return
    _STALE_SEQ_WARNED.add(key)
    print("!! seq/%s 只有 %d 帧，但动作按更大的 count 在播（idx 已到 %.0f）。"
          "末段会被封顶停在最后一帧 —— 请把动作的 count 改成 %d，"
          "或用 A.wave_video(seq_frame_count('wave'))。"
          % (name, n, raw, n))


_STALE_SEQ_WARNED = set()


def frame_key(name):
    """帧文件名 -> 数字序号，用于序列帧排序。

    ★★ **绝对不能用 `sorted()` 的字符串序**：帧名是 `f_%02d`（0~120），
      字符串序下 `f_100` 排在 `f_11` **前面**，于是 121 帧的序列在 Rig 里
      实际按 f_00..f_09, f_10, f_100..f_109, f_11, f_110..f_119, f_12, f_120, f_13, …
      播放 —— 帧序整个错乱。实测把"相邻帧平均绝对差"抬高了
      **1.5×（wave）/ 1.1×（hop）**，表现是动作节奏发抖、一顿一顿。
      数字序后恢复正常。凡是要列出 `rig/seq/<名>/*.png` 的地方都必须用这个键。
    """
    base = os.path.splitext(os.path.basename(name))[0]
    tail = base.split("_")[-1]
    return int(tail) if tail.isdigit() else (1 << 30)

# ---------------------------------------------------------------- 骨骼定义
# pivot / 通道单位：pivot 用画布归一化坐标；tx,ty 用画布像素；rot 用度；sx,sy 是倍率
# 顺序即层级，父必须在前。
BONES = [
    # name,     parent,   pivot(归一化)
    # ★★ 这里的 pivot 是**内容框归一化坐标**（最终像素 = pv * self.w/h，w/h 随 _stack.json
    #    的 canvas 变）。2026-09-24 内容框由 588x1102 变 622x1108（修正面立绘左缘被切 43px）
    #    ⇒ 全部 pivot 已按下面的仿射折算过。**改了 canvas 就必须重新折算**，否则支点整体偏左。
    #      x' = 0.069132 + 0.945338*x    y' = 0.002587 + 0.996022*y
    #    （x 的系数与几何模型 43/622+588/622·x 一致；两条独立路径互证，见 MEMORY.md）
    ("root",    None,     (0.5134, 0.9588)),   # 整体（拖拽倾斜 / 起跳）
    ("hips",    "root",   (0.5134, 0.8990)),
    ("torso",   "hips",   (0.5134, 0.6201)),   # 呼吸、左右摆
    ("scarf",   "torso",  (0.5134, 0.5006)),
    ("arm_l",   "torso",  (0.2109, 0.5056)),
    ("arm_r",   "torso",  (0.8774, 0.5056)),
    ("foot_l",  "hips",   (0.3527, 0.9289)),
    ("foot_r",  "hips",   (0.7309, 0.9289)),
    ("neck",    "torso",  (0.5134, 0.5006)),
    ("head",    "neck",   (0.5134, 0.5006)),   # 转头绕脖子
    ("hat",     "head",   (0.5134, 0.5006)),   # 帽子挂头，另加"帽抬"通道
    ("mouth",   "head",   (0.5134, 0.4209)),
    # 眼睛的 pivot 取**上睫毛**：眨眼是"绕上睫毛纵向压扁"，
    # 睫毛线留在原处、下面的内容向上收，看起来才像闭眼。
    # 绕眼睛中心压会留下一个大鼓包。
    ("eye_l",   "head",   (0.3556, 0.3293)),
    ("eye_r",   "head",   (0.6590, 0.3293)),
    ("iris_l",  "head",   (0.3655, 0.3731)),
    ("iris_r",  "head",   (0.6590, 0.3661)),
    # 闭眼补丁：AI 重绘的闭眼素材，专供眨眼淡入。
    # pivot 与同侧眼睛一致，保证跟着头转时和眼睛同步。
    ("shut_l",  "head",   (0.3556, 0.3293)),
    ("shut_r",  "head",   (0.6590, 0.3293)),
]

# 图层 -> 骨骼
LAYER_BONE = {
    "body": "torso", "scarf": "scarf",
    "arm_l": "arm_l", "arm_r": "arm_r",
    "foot_l": "foot_l", "foot_r": "foot_r",
    "head": "head", "hat": "hat", "mouth": "mouth",
    "eye_l": "eye_l", "eye_r": "eye_r",
    "iris_l": "iris_l", "iris_r": "iris_r",
    "eye_shut_l": "shut_l", "eye_shut_r": "shut_r",
}

# ---- 待机底图快路径（整帧化第 2 步）------------------------------------
# 站着不动时只有这 4 层还需要现场变换，其余 15 层烘进一张底图。
# ★ 闭眼补丁 eye_shut_* **不在**这里：它是"常驻底"（待机时 alpha 恒为 1，
#   见 anim_skel.face_fix 的 docstring），所以烘进底图。眨眼时这 4 层淡出，
#   露出来的就是底图里那张闭着眼 —— 和骨骼路线的观感逐像素一致。
IDLE_EYE_LAYERS = ("eye_l", "eye_r", "iris_l", "iris_r")
IDLE_EYE_BONES = tuple(LAYER_BONE[k] for k in IDLE_EYE_LAYERS)

# ---- 整帧正视图待机底图（整帧化第 4/5 步）--------------------------------
# tools/make_front_idle.py 从「无背景黑粉咕正视图」切出来的
#   rig/idle_front_base.png  整张角色（眼眶里是干净皮肤）
#   rig/idle_eye_l.png / _r  两只眼球，alpha 是羽化过的椭圆
#   rig/idle_front.json      角色框尺寸 + 每只眼的椭圆和 pivot
# 磁盘上有这三张就用它当待机底图，没有就回落到"烘骨骼静息帧"那条老路。
# ★ 为什么值得换：骨骼静息帧本身是 19 张分别缩放、分别裁边的 PNG 拼出来的，
#   层与层交界处有 1px 的缝；正视图是一张原图，待机时逐像素等于原画。
FRONT_IDLE_META = "idle_front.json"
FRONT_EYE_SIDES = ("l", "r")

# 通道。bend 是"根部锚定弯曲"（见 _warp_bend）：
#   0 = 旧行为，整层绕 pivot 刚性旋转（贴纸感、大角度会脱离身体）
#   1 = 根部完全锚定，旋转量沿层轴从根部 0 渐变到远端 rot
CHANNELS = ("tx", "ty", "rot", "sx", "sy", "bend")

# 弯曲量沿轴的增长指数：>1 让根部更"硬"（近根处几乎不动），远端才起来。
# 实现上用 `s*sqrt(s)`（= s^1.5）而不是 `s**1.45`：视觉无差，但 pow 慢一个量级，
# 而这个函数每帧要在几万个像素上跑。**正向和逆向必须用同一个 g()**，
# 否则"算目标框用的曲线"和"真正采样用的曲线"不一致，目标框会偏。
BEND_POW = 1.5


def _bend_g(s, k):
    """弯曲的角度渐变系数 g(s) = (1-k) + k·s^1.5，s ∈ [0,1]。"""
    return (1.0 - k) + k * (s * np.sqrt(s))

# 默认弯曲：手臂/鳍是"硬切件"，刚性旋转一定在肩部裂开（实测 10° 就有
# 65% 的臂像素离家 >3px），所以手臂默认走根部锚定弯曲。动作库里 110 个
# 动作都只写了 arm_x.rot，靠这个默认值一次性受益；姿势里显式给 bend
# 就以显式值为准（bend=0 可随时退回旧行为做对照）。
BEND_DEFAULT = {"arm_l": 1.0, "arm_r": 1.0}

# ★ bend 只在**小角度**下成立，大角度必须退回刚体，否则手臂会"越转越少"。
# `_warp_bend` 的逆映射拿**目的地**的轴向投影当 s（rig.py:894），而 R(θ) 本身
# 会改变点的轴向投影：一旦某点被转过接近垂直，s 被 clip 到 0 ⇒ ph=0 ⇒ 去采一个
# 根本不是源的位置 ⇒ 那半截手臂直接变透明。实测（H=300，只留 arm_r 一层）：
#   rot=-40/-70/-100/-130/-160 时手臂外接框顶 y **恒为 230~231**（静息 230，
#   肩膀 pivot 画布 y=224）—— 完全没抬起来；同时自身像素 918→566，掉到 39%。
#   同一素材 bend=0 刚体：顶 y 236→217→195→177→167，像素一个不丢。
# 所以"骨骼举不起手臂"不是素材短，是这个逆解在 |rot|>~60° 失效。
# s=1 处 ph 恒等于 rot ⇒ 参数化只在 |rot| ≤ 90° 内有效，故 60°→90° 线性退到刚体。
BEND_FADE_DEG = 60.0
BEND_RIGID_DEG = 90.0


def eff_bend(k, rot_deg):
    """按转角衰减根部锚定量：小角度保留弯曲藏肩缝，大角度退回刚体（能抬起来）。"""
    if k <= 0.002:
        return 0.0
    a = abs(float(rot_deg))
    if a <= BEND_FADE_DEG:
        return k
    if a >= BEND_RIGID_DEG:
        return 0.0
    return k * (BEND_RIGID_DEG - a) / (BEND_RIGID_DEG - BEND_FADE_DEG)


# 抬过这个角度把手臂画到最上层。`_stack.json` 里 arm 排在 head/hat/scarf **之前**，
# 手一举到头顶附近就钻到自己帽子后面：实测 rot=-160° 刚体下有 56% 的手臂像素被挡住，
# 提到最上层只剩 7%；而 -40~-130° 手臂本来就在轮廓之外，两种叠放完全一致，
# 所以这个阈值只在"手举过头"时才起作用。
ARM_TOP_DEG = 135.0
ARM_LAYERS = ("arm_l", "arm_r")

# ★ 手臂的**旋转中心**只在高角度挪到真正的肩点（图层顶端最靠近躯干中线那撮像素）。
# 为什么不直接把 BONES 里 arm_l/arm_r 的 pivot 改成肩点：`_axis_of()` 的弯曲轴是对
# 图层像素**相对 pivot** 做 PCA 得来的，搬 pivot 会连带改弯曲轴 ⇒ 实测（`tools/_scratch/pivot_blast.py`，
# H=360，逐动作采样）57/70 个动作的渲染都变了，连臂角峰值只有 7° 的 `bow` 都差 2202 px。
# 所以 pivot 原样不动（弯曲轴保持现状），只在大角度把旋转中心插值到肩点：
#   rot=-110° 时旧中心让鳍根离家 ~35px ⇒ 看着像"一根黑桨飘在头旁边、和肩膀断开"。
# 60° 以下权重恒为 0 ⇒ 那 9 个小角度动作逐字节不变；只有本来就已经坏掉的大角度动作受影响。
ARM_SHOULDER_FADE_DEG = 60.0
ARM_SHOULDER_FULL_DEG = 90.0


def shoulder_w(rot_deg):
    """旋转中心向肩点插值的权重：|rot|<=60° 为 0，>=90° 为 1，中间线性。"""
    a = abs(float(rot_deg))
    if a <= ARM_SHOULDER_FADE_DEG:
        return 0.0
    if a >= ARM_SHOULDER_FULL_DEG:
        return 1.0
    return ((a - ARM_SHOULDER_FADE_DEG)
            / (ARM_SHOULDER_FULL_DEG - ARM_SHOULDER_FADE_DEG))

# 帧序列动作自动缩放时，内容距画布边缘至少留这么多像素。
# ★ 别改成 1：`tools/anim_bench.py` 的贴边判据是"距边 ≤1px 即算被裁"。
SEQ_EDGE_MARGIN = 3

# 单条帧序列的**常驻内存预算**（字节）。紧凑帧 = 内容框大小，通常 121 帧
# 在 H<=560 时本来就放得下；但 HEIGHT_MAX=900 时单条要 220MB，两条 440MB
# 会把桌宠直接撑爆。超预算就等比降采样存（显示几何不变，贴的时候双线性放大），
# 24fps 的毛绒角色放大 1.3 倍肉眼读不出来。
SEQ_MEM_BUDGET = 128 << 20


def _mat_t(x, y):
    m = np.eye(3, dtype=np.float64)
    m[0, 2] = x
    m[1, 2] = y
    return m


def _mat_rs(rot_deg, sx, sy):
    a = math.radians(rot_deg)
    c, s = math.cos(a), math.sin(a)
    m = np.eye(3, dtype=np.float64)
    m[0, 0], m[0, 1] = c * sx, -s * sy
    m[1, 0], m[1, 1] = s * sx, c * sy
    return m


def _bilinear(arr, x, y):
    """双线性采样。arr:(H,W,C) float32；x,y:(h,w) float32 -> (h,w,C)。

    **越界返回 0（透明）而不是钳到边缘** —— 采到框外的点是真的"没有像素"，
    钳边缘会把边界色拉成一条拖尾。

    性能：把坐标摊平成一维、用 `take` 沿行索引取点，比 `arr[y0, x0]` 这种
    二维 fancy index 快 5 倍以上（实测同样点数 19.6ms -> 3ms）。
    """
    H, W = arr.shape[:2]
    C = arr.shape[2]
    shp = x.shape
    x = np.asarray(x, dtype=np.float32).ravel()
    y = np.asarray(y, dtype=np.float32).ravel()
    ok = (x >= 0.0) & (x <= W - 1.0) & (y >= 0.0) & (y <= H - 1.0)
    x = np.clip(x, 0.0, W - 1.0)
    y = np.clip(y, 0.0, H - 1.0)
    x0 = x.astype(np.int32)
    y0 = y.astype(np.int32)
    fx = (x - x0).astype(np.float32)
    fy = (y - y0).astype(np.float32)
    x1 = np.minimum(x0 + 1, W - 1)
    y1 = np.minimum(y0 + 1, H - 1)
    base = y0 * W
    flat = arr.reshape(-1, C)
    p00 = flat.take(base + x0, axis=0)
    p01 = flat.take(base + x1, axis=0)
    p10 = flat.take(y1 * W + x0, axis=0)
    p11 = flat.take(y1 * W + x1, axis=0)
    w00 = ((1.0 - fx) * (1.0 - fy))[:, None]
    w01 = (fx * (1.0 - fy))[:, None]
    w10 = ((1.0 - fx) * fy)[:, None]
    w11 = (fx * fy)[:, None]
    v = p00 * w00 + p01 * w01 + p10 * w10 + p11 * w11
    v *= ok[:, None]
    return v.reshape(shp + (C,))


def _scale_alpha(im, k):
    """返回整层 alpha 乘 k 的副本（不动原图的缓存）。

    用查表而不是 numpy 广播，是因为小图层上 numpy 的固定开销比查表还大。
    """
    lut = [int(round(i * k)) for i in range(256)]
    r, g, b, a = im.split()
    return Image.merge("RGBA", (r, g, b, a.point(lut)))


def blend_display_frames(previous, current, progress):
    """Blend complete displayed RGBA images without darkening transparent edges."""
    return _blend_frames(previous, current, progress)


def _blend_frames(a, b, w, cache=None):
    """两帧整图线性混合（w=0 取 a, w=1 取 b）。

    用于 FrameSeq 帧间插值：引擎 60fps 跑 24fps 视频时直接取整会跳帧，
    在相邻帧之间做 alpha 混合让每帧都有微移。

    **必须在预乘 alpha 空间混合**。实测直通混合与预乘结果在半透明边缘差到
    127 级（平均 19.7），黑色鳍的边会被拉暗一条。

    性能：这是每帧都跑的热点，旧写法一次调用要分配 ~10 块全画布 float32，
    分配本身就是瓶颈（H=560 实测 74ms）。现在
      ① 只混合**紧凑内容框**（画布的 33%，见 load_seq）；
      ② 预乘结果按帧缓存（cache 由调用方给，Rig 只留 4 槽：一帧源帧会被连续
         ~2.5 个渲染帧用到，两槽就够转，留 4 槽防抖动）；
      ③ numpy 写入尽量复用缓冲，不产生中间数组。
    实测 H=560：74ms -> 8ms。
    """
    if w <= 1e-3:
        return a
    if w >= 1.0 - 1e-3:
        return b
    if cache is None:
        cache = {}
    A = _premul_f32(a, cache)
    B = _premul_f32(b, cache)
    out = np.empty(A.shape, dtype=np.float32)
    np.multiply(A, 1.0 - w, out=out)
    out += B * w
    oa = out[..., 3]
    out[..., :3] *= (255.0 / np.maximum(oa, 1.0))[..., None]
    np.clip(out, 0.0, 255.0, out=out)
    return Image.fromarray(out.astype(np.uint8), "RGBA")


def _premul_f32(im, cache):
    """取（或算）某帧的 0..255 预乘 float32。cache 是 {id: (源图, 数组)}。

    键用 id(im) 但**同时握住源图引用**：源图不被 GC，id 就不会被回收复用，
    换分辨率重建 Rig 后也不会拿到上一世的脏数据。
    """
    k = id(im)
    hit = cache.get(k)
    if hit is not None and hit[0] is im:
        return hit[1]
    arr = np.asarray(im, dtype=np.float32)
    pre = np.empty(arr.shape, dtype=np.float32)
    pre[..., :3] = arr[..., :3] * (arr[..., 3:4] * (1.0 / 255.0))
    pre[..., 3] = arr[..., 3]
    if len(cache) >= 4:
        cache.pop(next(iter(cache)))
    cache[k] = (im, pre)
    return pre


# ---------------------------------------------------------------- 边缘净化
# ★★ 这两个函数是"残影 / 黑边 / 贴纸边缘"的总根因，动 rig 之前先读完。
#
# 图层是**直通 alpha**（RGB 与 A 独立），而 PNG 里 alpha=0 的像素 RGB
# 并不是"那片区域的真实颜色"，是抠图留下的残留。实测（源图 588x1102）：
#     body   透明区 RGB ( 62, 57, 52)      scarf  (75,69,63)
#     arm_l  (101,95,86)                   hat    (102,95,86)
# 更关键的是**半透明边缘像素的 RGB 与 alpha 不一致**（实测 arm_l 源文件：
# 不透明区 RGB(27,28,31)，半透明边缘 RGB(86,87,87)，差 58 个灰阶；
# 按"与白底混合"预测应为 ~221，也不符）——即图层用的是"观测色 + 覆盖度"
# 的存储约定。
# 而 _warp 用 BILINEAR 插值 ⇒ 旋转/缩放时，边缘像素的 RGB 会把相邻的
# 脏色一起插进来，每个会动的图层都长出一圈脏边：
#     实测 arm_l 转 45°：不透明区 RGB(26,27,30)，半透明边缘 RGB(72,73,73)
#     => 黑鳍长出灰边；反过来 scarf/hat 这种浅色图层长出**黑边**。
#      看起来就是"残影 / 一刀切下来的贴纸"。
# **静止时看不出来**：矩阵是单位阵、采样正好落在整数像素上，不触发插值。
# 所以这个 bug 只在动作里现形 —— `_anim_sheet.png` 取的是每个动作最夸张的
# 一帧，于是那一版"每个动作都有黑边"。
BLEED_ITERS = 3
#
# 修法：`bleed_rgb` 把不透明像素的颜色**向外渗满**透明区 ——
# 于是跨过 alpha 边缘的 RGB 基本是同一个颜色，直通 alpha 的双线性插值结果
# 也就基本正确了。**只改 RGB、绝不碰 alpha**，这是它的安全边界。
#
# ★★ 试过但**不要**用的做法：先 `_premul` -> 在预乘空间 LANCZOS 缩放 ->
#    `_unpremul`。理论上更"正确"，实测**更差**：
#      1) LANCZOS 有负瓣，alpha 会振铃 —— 本该 alpha=0 的大片区域出现 alpha=2~3；
#      2) `_unpremul` 要用这个极小的 alpha 做除法，数值直接炸掉，
#         贴出来是一大块**灰色半透明污斑**（伸懒腰/抬手这类大角度动作最明显）。
#    实测边缘偏离：直通缩放 +49.1 灰阶，预乘缩放 +65.9 灰阶 —— 预乘反而更脏。
#    故保留 `_premul`/`_unpremul` 仅供诊断，**装载流程不调用**。
def _premul(im):
    """直通 alpha -> 预乘 alpha（RGB *= A/255）。仅供诊断，勿用于装载。"""
    arr = np.asarray(im).astype(np.float32)
    arr[..., :3] *= (arr[..., 3:4] / 255.0)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")


def _unpremul(im):
    """预乘 alpha -> 直通 alpha（RGB /= A/255）。仅供诊断，勿用于装载。"""
    arr = np.asarray(im).astype(np.float32)
    a = arr[..., 3]
    m = a > 0
    out = np.zeros_like(arr[..., :3])
    out[m] = arr[..., :3][m] * 255.0 / a[m, None]
    arr[..., :3] = np.clip(out, 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def bleed_rgb(im, iters=4):
    """把图层的 RGB 向外渗进全透明区域（只改 RGB，不动 alpha）。

    用 4 邻域逐圈扩张，`iters` 就是渗出的像素数。
    **iters 只要 2~3 就够**：双线性插值最多只会采到边缘外 1 像素，
    取 8 既慢又没有额外收益（实测 crop 上 3 次 ≈ 0.003s，8 次 ≈ 0.037s）。
    栽的是 np.roll 会**首尾环绕**（右缘的颜色会被当成左缘的邻居），
    所以用 np.pad 补边后切片取邻居。
    """
    if iters <= 0:
        return im
    arr = np.asarray(im).astype(np.float32)
    a = arr[..., 3]
    known = a > 0.5
    if known.all() or not known.any():
        return im
    rgb = arr[..., :3].copy()
    for _ in range(iters):
        empty = ~known
        if not empty.any():
            break
        prgb = np.pad(rgb, ((1, 1), (1, 1), (0, 0)))
        pk = np.pad(known, 1)
        acc = np.zeros_like(rgb)
        cnt = np.zeros(a.shape, np.float32)
        for sl in ((slice(0, -2), slice(1, -1)), (slice(2, None), slice(1, -1)),
                   (slice(1, -1), slice(0, -2)), (slice(1, -1), slice(2, None))):
            nk = pk[sl]
            m = nk & empty
            if not m.any():
                continue
            acc[m] += prgb[sl][m]
            cnt[m] += 1.0
        fill = empty & (cnt > 0)
        if not fill.any():
            break
        rgb[fill] = acc[fill] / cnt[fill][:, None]
        known = known | fill
    arr[..., :3] = np.clip(rgb, 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def decode_sequence(meta, should_stop=None):
    """Pure PIL decode: never touches shared Rig state or Qt objects."""
    bx,by,bw,bh=meta['box']
    stopped=threading.Event()
    def cancelled():
        return stopped.is_set() or (should_stop is not None and should_stop())
    def read_frame(path):
        if cancelled():
            return None
        # Read a PNG once; its chunk parsing and seeks then stay in memory.
        with Image.open(BytesIO(read_bytes(path))) as source:
            if bx+bw>source.width or by+bh>source.height:
                raise ValueError('Sequence box exceeds source image: '+path.name)
            image=source.convert('RGBA')
        return image.crop((bx,by,bx+bw,by+bh)).resize(meta['store'],Image.LANCZOS)
    # Bound read-ahead to four frames. Consume futures in numeric frame order,
    # regardless of disk completion order; do not queue a whole second clip.
    files=frame_files(meta['dir'])
    reader=frame_reader(meta['dir'],files)
    read_bytes=reader.__enter__()
    paths=iter(files)
    frames=[]
    pool=ThreadPoolExecutor(max_workers=4,thread_name_prefix='pet-frame')
    pending=deque()
    try:
        for path in paths:
            pending.append(pool.submit(read_frame,path))
            if len(pending)==4:
                break
        while pending:
            image=pending.popleft().result()
            if image is None or cancelled():
                return None
            frames.append(image)
            progress=meta.get('_decoded_progress')
            if progress is not None:
                progress(len(frames)*meta['store'][0]*meta['store'][1]*4)
            if cancelled():
                return None
            path=next(paths,None)
            if path is not None:
                pending.append(pool.submit(read_frame,path))
    finally:
        stopped.set()
        pool.shutdown(wait=True,cancel_futures=True)
        reader.__exit__(None,None,None)
    if should_stop is not None and should_stop():
        return None
    if not frames:
        raise ValueError('Sequence has no frames')
    return frames


class Rig:
    """加载 rig/ 图层，按骨骼姿态合成。

    画布 = 角色本体 + 一圈留白(pad)。留白是给"整体位移/倾斜"用的：
    角色在源图里是顶天立地的，不加留白的话 root 一往上跳、身子一歪，
    头/帽子就被画布边缘裁掉了。
    """

    def __init__(self, rig_dir, work_h=620, pad=True, clean_edges=True,
                 pad_gain=1.0, lazy_seqs=False, runtime_mode=False):
        """clean_edges: 是否做"预乘缩放 + RGB 外渗"的边缘净化。

        留这个开关是为了能**同帧对照**证明它确实治好了残影（tools/rim_ab.py），
        正常跑一律 True —— 关掉就会出现黑色描边（见模块顶部说明）。

        pad_gain: 留白放大倍数，**只给测量工具用**（tools/pad_need.py）。
        正常跑不动它。量"动作最多越界多少"时先把留白放大，
        否则内容已经被画布裁掉了，量出来的越界量是"裁掉之后"的假值。

        lazy_seqs: **帧序列只登记名字、不读图**，等真正播到那一条时才装载。
        ★ 为什么需要：每条序列是 121 张 672x1250 的 PNG，光解码 + LANCZOS
          就要 3~4 秒，两条一起装把启动时间从 0.5s 拖到 **7.0s**。
          用户双击后半天不见角色，很容易以为没启动而反复双击。
          桌宠用 True（runtime_mode 下骨骼层也推迟到实际需要时装载），
          离线工具（体检/导出/包络）保持 False，行为与以前逐字一致。
        """
        meta_path = os.path.join(rig_dir, "_stack.json")
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        self.order = meta["order_back_to_front"]
        self.src_w, self.src_h = meta["canvas"]
        self.work_h = int(work_h)
        s = self.work_h / float(self.src_h)
        self.w = max(2, int(round(self.src_w * s)))
        self.h = self.work_h
        self.scale = s
        self.clean_edges = bool(clean_edges)

        # 留白：按**实测余量**定，不是拍脑袋。
        #
        # ★★ 2026-09-23 修正：原来左右各 0.155H 是"按摆幅估算"的，实测不够。
        #   tools/margin_check.py 量"剪影到画布边缘的最近距离"：
        #     H=300 最小 2px（勉强）  →  H=180 时 举手/伸懒腰/开心/打哈欠/
        #     蹦跳/递咖啡 **最小 0px**，也就是臂/鳍被画布边缘切掉了一截。
        #   用户看到的就是"像有个竖屏框，一抬手就被框挡住一部分"。
        #   原因：画布是竖的（宽 ≈ 0.69×高），左右余量本来就只有 0.155H，
        #   而角色本体宽的 0.53H 里鳍占了一大截，横向摆出去就出界。
        #
        #   修法：**把画布补成正方形**（用户建议的 1:1）。左右留白 =
        #   (画布高 − 角色框宽)/2，H=180 时每侧 28px → 61px，余量翻倍还多，
        #   而且不留"竖屏"这个形状暗示。上的留白仍按"跳起+抬帽"给。
        #   修法：**把画布补成正方形**（用户建议的 1:1），上下留白按实测给。
        #   tools/pad_need.py 放大留白 4 倍后量出的**真实越界量**（占 H）：
        #       左 0.150  右 0.141  上 0.256  下 0.022   （最差都出现在 H=180，
        #   因为 H 小的时候整数取整的相对误差最大，所以按小尺寸定设计值）
        #   取 上 0.290 / 下 0.070 各留一点余量（0.034·H ≈ 6px，正好等于
        #   mask_envelope 的膨胀半径）；左右由"正方形"自动推出
        #   (画布高 − 角色宽)/2，H=180 时每侧 71px，远超需要的 0.150H=27px。
        #
        #   上留白从 0.240 涨到 0.290 是因为 2026-09-26 回补了帽球：hat 层允许
        #   比内容框高（见下面 _lpad），多出来的 56 行 = 0.0505·H，实测需要的上
        #   留白正好从 0.206 涨到 0.256 —— 一分不差就是那颗球吃掉的。
        #
        #   ★ 2026-10-06 下留白从 0.070 涨到 0.090：原来的 0.022·H 是按**骨骼摆幅**
        #   量的，整帧序列里"躺下"这一类天生超出——sleep_down 的并集剪影比脚底线
        #   还低 34 源 px、doze_loop 低 35 源 px（站着量不到，因为她躺平时身体是
        #   横着铺开 55 %）。下面能给的净空 = pad_b − SEQ_EDGE_MARGIN = 13 − 3 = 10 px，
        #   而理想缩比 0.3273 需要 34×0.3273 ≈ 11.1 px ⇒ 上面那段安全缩比把整条入睡链
        #   压到 90 %/87 %（162、157 px），她一开口趴下就先小一号，就是 #45 那一类。
        #   0.090·H 在 H=180 时给到 16 px → 净空 13 px > 11.1 px，两条同缩比、
        #   且都缩到满 180 px。代价：脚底线相对窗口底抬高 3 px（8 px 悬浮间距
        #   是从画布底算的），桌宠尺寸下看不出，不额外补偿。
        if pad:
            self.pad_t = int(round(self.h * 0.290 * pad_gain))
            self.pad_b = int(round(self.h * 0.090 * pad_gain))
            _need = max(0, (self.h + self.pad_t + self.pad_b) - self.w)
            self.pad_l = _need // 2
            self.pad_r = _need - self.pad_l         # 奇数时差 1px，保证绝对正方形
        else:
            self.pad_l = self.pad_r = self.pad_t = self.pad_b = 0
        self.canvas_w = self.w + self.pad_l + self.pad_r
        self.canvas_h = self.h + self.pad_t + self.pad_b

        # 预缩放 + 裁到内容外框（外框留 4px 余量，避免双线性采样削边）
        self.crops = {}          # layer -> (Image RGBA, (x0, y0))
        self.layers = {}         # layer -> 缩放后的全画布图（用于兜底/调试）
        self._lpad = {}          # layer -> 内容框**上方**多出来的行数（见下）
        self._layer_dir = rig_dir
        self._layers_loaded = False

        self.pivot = {}
        for name, parent, pv in BONES:
            self.pivot[name] = (pv[0] * self.w, pv[1] * self.h)
        self.parent = {name: parent for name, parent, _ in BONES}

        # ---- 后加图层自动挂骨骼 ------------------------------------------
        # 表情补丁（ex_<表情>_<l|r>，由 tools/make_face.py 生成）不该逼着这里改代码，
        # 所以自动注册：挂到 head 下、pivot 与该侧眼睛一致（跟头转时和眼睛同步）。
        # 这样增删表情**只动 tools/make_face.py 的 EXPRS 表**，rig.py 一行不用改。
        self._bones = [(n, p) for n, p, _ in BONES]
        self._cache = {}         # layer -> (矩阵 key, 图, 落点)
        self._world = {}
        self._alpha = {}
        self._bend = {}          # layer/bone -> 根部锚定系数 0..1
        self._local = {}         # bone -> (rot, sx, sy, tx, ty) 局部参数（弯曲要反解）
        self._ecenter = {}       # bone -> 实际旋转中心（手臂高角度会插值到肩点）
        self._axis = {}          # bone -> (px, py, ux, uy, span) 弯曲轴（惰性）
        self._cbox = {}          # bone -> 图层内容框（弯曲目标区域用，惰性）
        self._pre = {}           # bone -> 预乘 RGBA float32（弯曲采样源，惰性）
        self._top = {}           # bone -> 1 表示这一层强制提到最前（见 top 通道）

        # ---- 待机底图快路径（整帧化第 2 步）----
        # 烘好的整帧底图 + 姿态里只有眼睛在动 => 贴一张图就够，不用拼 19 层。
        # 惰性烘（第一次 render 时），因为烘一次 = 走一遍全量渲染。
        self.fast_idle = True
        self._idle_base = None           # 画布尺寸的 RGBA，除 4 个眼层以外的一切
        self._base_rest = {}             # 烘底图时那个姿态，快路径的"对照物"
        self._idle_layers = [n for n in self.order if n in IDLE_EYE_LAYERS]
        # ---- 整帧正视图底图（第 4 步）----
        # front_idle=False 用来做同帧 A/B 对拍：关掉就回到骨骼烘的那张。
        self.front_idle = True
        self._front_dir = rig_dir
        self._front = None               # (base, {side: (crop, (x, y))})，见 load_front_idle()

        # ---- 肩点：手臂图层"顶端最靠近躯干中线"那撮像素的重心 ----------------
        # 只在 |rot| >= ARM_SHOULDER_FADE_DEG 时参与旋转中心插值（见 shoulder_w）。
        # 用顶端 8px 带 + 内侧 6px 收窄，是为了躲开鳍尖和残留的毛边；
        # 图层里那块奶白刀刃已由 tools/rig_fix_arm_bleed.py 删掉，否则臂顶会被
        # 它拽到肚皮上去。
        self._shoulder = {}
        if not runtime_mode:
            self._load_layers()

        # ---- 整帧序列（帧动画动作用，见 anim_skel.FrameSeq）----------------
        # rig/seq/<名字>/f_XX.png + meta.json {box:[x,y,w,h], fit_box:[x0,y0,x1,y1]?}
        # box 是"全部帧共用的内容框"，坐标在**磁盘上那张 PNG 里**（不是裁完之后），
        # 所以 x/y 可以非零（hop 就是 [68,0,516,904]）。装载时才按它裁。
        #
        # ★★ fit_box（可选）= **静息姿态那一帧的内容框**，用来定缩放/脚底/水平居中。
        #   为什么需要它：box 是"全动作并集"，像**跳跃**这种整只离地的动作，
        #   并集框里含整个跳跃弧（实测 1036px），而静息角色只有 724px。
        #   按框高缩放 ⇒ 角色全程只有 h 的 70% 大，与骨骼角色一比就"缩水"了；
        #   而且并集框底边贴地也不对（跳跃帧的脚在框里更高处）。
        #   fit_box 给出"静息脚底"和"静息身高"两个真值：
        #     s = self.h / fit_box 高          —— 静息身高 -> 角色本体高
        #     脚底 = pad_t + self.h            —— fit_box 底边贴到脚底线
        #     水平 = 按 fit_box 中心居中（比按并集框中心准，手臂摆动不再拉偏）
        #   不给 fit_box 时把并集框自己当静息框，**同样**走下面的安全缩比
        #   （旧版那条支路会把 nh 钉成 self.h，宽画幅就从左右被裁）。
        self.runtime_mode = runtime_mode
        self.seqs = {}
        self._seq_meta = {}      # name -> dict(dir/box/disp/store/pos/n)
        self._seq_errors = {}
        self._seq_pre = {}       # id(帧图) -> (源图, 预乘 float32)，混合用的 4 槽小缓存
        seq_root = os.path.join(rig_dir, "seq")
        if os.path.isdir(seq_root):
            signatures = {}
            entries, self._seq_errors = scan_sequences(rig_dir, signatures=signatures)
            for name in sorted(entries):
                d = os.path.join(seq_root, name)
                mp = os.path.join(d, "meta.json")
                if not os.path.isdir(d) or not os.path.exists(mp):
                    continue
                sm, source_frames = entries[name]
                bx, by, bw, bh = sm["box"]
                fb = sm.get("fit_box")
                cx0, cy0 = float(bx), float(by)
                cx1, cy1 = float(bx + bw), float(by + bh)
                if fb:
                    fx0, fy0, fx1, fy1 = [float(v) for v in fb]
                else:
                    # 没有 fit_box：把并集框当静息框（旧行为），但**照样**要走下面的
                    # 安全缩比。旧代码在这条支路里直接把 nh 钉成 self.h，素材一宽
                    # 就从左右被裁 —— 换个画幅就切角色，这个坑必须堵掉。
                    fx0, fy0, fx1, fy1 = cx0, cy0, cx1, cy1
                s = self.h / max(1.0, fy1 - fy0)
                # ---- 内容不得越出画布：越出就整体等比缩到刚好放下 ----
                # 画布的留白（pad_t/pad_b）是按**骨骼角色**的摆幅定的；帧序列
                # 动作可能伸得更高（跳跃实测顶到画布上边，超出约 2px 被裁）。
                # box 已被 seq_clean 收紧到真实内容并集，所以可以拿它当边界用。
                # 约束对 s 是线性的，直接解出上限取最小即可（脚底锚点不动）。
                m = SEQ_EDGE_MARGIN
                kx = (fx0 + fx1) / 2.0
                base_x = self.canvas_w / 2.0
                base_y = self.pad_t + self.h
                lim = s
                if cy0 - fy1 < 0:
                    lim = min(lim, (base_y - m) / (fy1 - cy0))
                if cy1 - fy1 > 0:
                    lim = min(lim, (self.canvas_h - m - base_y) / (cy1 - fy1))
                if cx0 - kx < 0:
                    lim = min(lim, (base_x - m) / (kx - cx0))
                if cx1 - kx > 0:
                    lim = min(lim, (base_x - m) / (cx1 - kx))
                if lim < s * 0.5:
                    # box 没收紧会算出很小的上限，角色跟着缩一号。宁可缩，也不能像
                    # 以前那样"宁可不动"然后真的把角色裁掉——小一点是能接受的，缺块是。
                    print("!! seq/%s 的 box 可能偏松（算出的缩放上限只有 %.0f%%），"
                          "请跑 tools/seq_clean.py 收紧" % (name, 100 * lim / s))
                s = min(s, lim)
                nw = max(1, int(round(bw * s)))
                nh = max(1, int(round(bh * s)))
                # Legacy clips such as wave use crop-local anchors. Full-canvas
                # anchors must include the crop offset at placement time.
                anchored = sm.get('fit_space') == 'canvas'
                px = int(round(base_x - (kx - (bx if anchored else 0)) * s))
                py = int(round(base_y - (fy1 - (by if anchored else 0)) * s))
                self._seq_meta[name] = {"dir": d, "box": (bx, by, bw, bh),
                                        "disp": (nw, nh), "pos": (px, py),
                                        "fps": sm["fps"], "count": len(source_frames)}
                # ---- 存储尺寸：常驻内存超预算就降采样存 ----
                n = len(source_frames)
                sw, sh = nw, nh
                # The loader reserves RGBA frames plus four float32 RGBA
                # interpolation arrays. Include the same headroom when choosing
                # stored dimensions, otherwise a clip can fit by itself yet
                # exceed 128MiB as soon as its decode reservation is made.
                need = sw * sh * (max(1, n) * 4 + 16 * 4)
                if need > SEQ_MEM_BUDGET:
                    k = math.sqrt(SEQ_MEM_BUDGET / float(need))
                    sw = max(1, int(nw * k))          # 向下取整，宁可小不可超
                    sh = max(1, int(nh * k))
                self._seq_meta[name]["store"] = (sw, sh)
                # The catalogue scan already got a fresh size/mtime for every
                # frame. Consume its snapshot instead of walking 12k files twice.
                signature = signatures.pop(name)
                self._seq_meta[name]['cache_key'] = (
                    hashlib.sha256((json.dumps(sm, sort_keys=True) + repr(signature)).encode()).hexdigest(),
                    self.h, (sw, sh), (nw, nh))
                if lazy_seqs:
                    self.seqs[name] = None   # 只登记名字，帧等用到再读
                else:
                    self.load_seq(name)

    def _load_layers(self):
        """Prepare legacy skeletal rendering only when a pose needs it.

        Runtime idle and frame sequences use the front image; offline tools
        retain eager layer loading. No source images or old-size Rig are cached.
        """
        if self._layers_loaded:
            return
        for name in self.order:
            im = Image.open(os.path.join(self._layer_dir, name + ".png")).convert("RGBA")
            # ★ 允许某张图层比内容框高：多出来的行是"长在内容框上面"的像素。
            #   为什么需要：帽球在源立绘里就是残的（右上被绿底咬掉、整体只有权威
            #   参考的一半大，量法 tools/_scratch/pom_ref_ratio.py）。要按参考补成
            #   完整圆球，像素必须往内容框**上方**长 —— 而整框放大要重算 BONES 的
            #   归一化支点和帧序列 fit_box 落点，影响面太大；只给这一层开余量，
            #   其余 18 张的 (w,h) 与落点逐字节不变。渲染画布本来就有 pad_t=0.240h
            #   的留白接得住（H=360 时 86px，帽球只需再往上 23px）。
            lp = int(round(max(0, im.height - self.src_h) * self.scale))
            im = im.resize((self.w, self.h + lp), Image.LANCZOS)
            self._lpad[name] = lp
            bb = im.getbbox()
            if bb is None:
                continue
            m = 4
            x0 = max(0, bb[0] - m)
            # 内容框坐标：图里第 r 行 = 内容框 y = r - lp，所以 y0 可以是负的
            y0 = max(-lp, bb[1] - m - lp)
            x1 = min(self.w, bb[2] + m)
            y1 = min(self.h, bb[3] + m - lp)
            crop = im.crop((x0, y0 + lp, x1, y1 + lp))
            if self.clean_edges:
                # ★ 把不透明像素的颜色渗满透明区，跨边缘的双线性插值才不会采到脏色
                crop = bleed_rgb(crop, BLEED_ITERS)
            self.crops[name] = (crop, (x0, y0))
            self.layers[name] = im

        for name in self.order:
            # LAYER_BONE 里已经显式指过骨骼的图层不要重复注册
            # （eye_shut_l/r 在 BONES 里叫 shut_l/r，重复注册会多出一个
            #  永远读不到的假骨骼，pivot 也是错的）
            if name in self.parent or name in LAYER_BONE or name not in self.crops:
                continue
            side = name[-1] if name[-1] in ("l", "r") else None
            ref = ("eye_" + side) if (name.startswith("ex_") and side) else None
            self.pivot[name] = self.pivot.get(ref, (0.5134 * self.w, 0.5006 * self.h))
            self.parent[name] = "head"
            self._bones.append((name, "head"))

        mid = 0.5134 * self.w
        for ln in ARM_LAYERS:
            if ln not in self.crops:
                continue
            crop, (bx, by) = self.crops[ln]
            al = np.asarray(crop)[..., 3]
            ys, xs = np.nonzero(al > 16)
            if len(xs) < 9:
                continue
            y0 = int(ys.min())
            band = ys <= y0 + 8
            inner = xs[band].min() if ln.endswith("r") else xs[band].max()
            near = band & (np.abs(xs - inner) <= 6)
            self._shoulder[ln] = (float(bx + xs[near].mean()),
                                  float(by + ys[near].mean()))

        self._layers_loaded = True

    def load_seq(self, name, should_stop=None):
        """装载（或取回）一条帧序列，幂等。返回 frames 列表，空/失败返回 None。

        每帧只存**紧凑内容框**大小（`meta["store"]`），落点存在 `meta["pos"]`，
        由 render 在合成时 `alpha_composite(img, (px, py))` 贴上去。

        ★ 为什么不预铺全画布（2026-09-25 改）：
          1. **内存**：121 帧 × 全画布 RGBA，H=560 时单条 260MB、两条 520MB；
             紧凑框只占画布 33%，直接降到 171MB。HEIGHT_MAX=900 更夸张。
          2. **速度**：帧间插值要遍历整幅，全画布等于白算 3 倍像素。
          3. **正确性**：旧写法用 `canvas.paste(crop, pos, crop)` 铺透明底，
             而 paste 会把 RGB **乘一遍自己的 alpha**（只有 alpha_composite 才
             保持直通）。于是存进去的帧已经是预乘的，`_blend_frames` 再预乘一次
             只除回一次 —— 帧动画的半透明边缘一直**暗一档**（实测边缘 RGB 只有
             正确值的 0.505 倍，而该区 alpha/255 均值 0.495，完全对得上）。
             改走 alpha_composite 后直通语义统一，这个偏差自动消失。

        lazy_seqs=True 时由 render 在第一次播到该序列时调用（会卡一下，
        所以角色启动后会另起线程预热，见 gugugaga_skel._SeqWarmer）。

        should_stop: 可选回调，返回 True 就放弃本次装载（不写回 self.seqs）。
        给预热线程用 —— 否则用户退出时得干等一整条序列读完（3~4 秒）。
        """
        got = self.seqs.get(name)
        if got:
            return got
        if name in self._seq_errors:
            return None
        m = self._seq_meta.get(name)
        if m is None:
            return None
        try:
            frames = decode_sequence(m, should_stop)
        except (OSError,ValueError,Image.DecompressionBombError) as exc:
            self._seq_errors[name] = "帧读取失败：" + str(exc)
            return None
        if frames:
            self._seq_pre.clear()           # 换了一批新图，混合缓存作废
            self.seqs[name] = frames        # 一次性赋值，多线程读到的是 None 或完整列表
            return frames
        self._seq_meta.pop(name, None)      # 空序列别每次 render 都重试
        return None

    # ------------------------------------------------------------ 姿态 -> 世界矩阵
    def world_matrices(self, pose):
        """pose: {bone: {chan: value}}，缺省即静息。返回 {bone: 3x3}

        顺带把各骨骼的 alpha 收进 self._alpha —— alpha 不是几何量，
        不进矩阵，只在合成时乘到该层的 alpha 通道上（眨眼淡入淡出用）。
        """
        self._load_layers()
        out = {}
        for name, parent in self._bones:
            c = pose.get(name) or {}
            px, py = self.pivot[name]
            rot = float(c.get("rot", 0.0))
            sh = self._shoulder.get(name)
            if sh is not None:
                wgt = shoulder_w(rot)
                if wgt > 0.0:
                    px = px + (sh[0] - px) * wgt
                    py = py + (sh[1] - py) * wgt
            self._ecenter[name] = (px, py)
            sx = float(c.get("sx", 1.0))
            sy = float(c.get("sy", 1.0))
            tx = float(c.get("tx", 0.0))
            ty = float(c.get("ty", 0.0))
            self._alpha[name] = float(c.get("alpha", 1.0))
            self._top[name] = float(c.get("top", 0.0)) >= 0.5
            self._bend[name] = eff_bend(max(0.0, min(1.0, float(
                c.get("bend", BEND_DEFAULT.get(name, 0.0))))), rot)
            self._local[name] = (rot, sx, sy, tx, ty)
            m = _mat_t(px + tx, py + ty) @ _mat_rs(rot, sx, sy) @ _mat_t(-px, -py)
            out[name] = (out[parent] @ m) if parent else m
        return out

    # ------------------------------------------------------------ 合成
    def render(self, pose, bg=None):
        """按姿态出一帧。

        待机走**底图快路径**：站着不动时贴一张烘好的整帧底图 + 只变换 4 个眼层，
        不再逐帧拼 19 层。判据见 `_idle_fast_ok` —— 只要眼睛之外有任何一个
        骨骼被挪动过，就立刻回全量路径，所以骨骼动作/表情/拖拽都不受影响。
        """
        if self.fast_idle:
            if self._idle_base is None:
                self.bake_idle_base()
            if self._idle_fast_ok(pose):
                return self._render_idle(pose, bg)
        return self._render_full(pose, bg)

    def _render_full(self, pose, bg=None):
        canvas = Image.new("RGBA", (self.canvas_w, self.canvas_h), (0, 0, 0, 0))
        ox, oy = self.pad_l, self.pad_t

        # ---- 整帧序列动作：帧图替换整个角色 ----
        # pose["__frame"] = {"seq": 名字, "idx": 帧号, "alpha": 整体透明度,
        #                    "only": 1 表示完全遮住骨骼层（交叉淡化中间值时不带它）,
        #                    "wrap": 1 表示循环（末帧可以和首帧混合）}
        fr = pose.get("__frame")
        if isinstance(fr, dict) and "idx" in fr:
            sname = str(fr.get("seq", ""))
            frames = self.seqs.get(sname)
            if frames is None and not self.runtime_mode:
                # lazy_seqs 时这里才真正读图（首次播到会卡一下，咕咕嘎嘎启动后
                # 会起后台线程预热，正常情况下轮不到这条路径）
                frames = self.load_seq(sname)
            if frames:
                fa = max(0.0, min(1.0, float(fr.get("alpha", 1.0))))
                if fa > 0.002:
                    # 帧间线性插值：idx 是浮点，在相邻两帧之间做 alpha 混合。
                    # 引擎 60fps 跑 24fps 视频时，直接 int 取整会每 2.5 帧跳一次，
                    # 画面"停一下跳一下" = 闪动感。插值后每帧都有微移，顺滑。
                    n = len(frames)
                    raw = float(fr["idx"])
                    wrap = float(fr.get("wrap", 1.0)) >= 1.0
                    if not wrap and raw > n - 1.0:
                        _warn_seq_stale_count(sname, n, raw)
                    # 非循环序列取帧**不能回绕**：动作工厂里的 count 是手写的，
                    # 素材一旦换帧数（wave 121 -> 97）末段就会绕回第 0 帧，
                    # 收尾那 1 秒看得见角色重播"起手"。这里以磁盘上的真实
                    # 帧数为准封顶，并叫一声提醒去改 count。
                    fi = raw % n if wrap else min(raw, n - 1.0)
                    i0 = int(fi)
                    w = fi - i0
                    if w < 1e-3:
                        fim = frames[i0]
                    else:
                        # 非循环序列**不能**回绕到第 0 帧：末帧和首帧混一下，
                        # 收尾那一下会看见角色闪回站姿（旧代码就是这么漏的）。
                        i1 = i0 + 1
                        if i1 >= n:
                            if not wrap:
                                i1 = n - 1
                                w = 1.0
                            else:
                                i1 = 0
                        fim = frames[i1] if w >= 1.0 - 1e-3 else \
                            _blend_frames(frames[i0], frames[i1], w, self._seq_pre)
                    meta = self._seq_meta.get(sname)
                    sw, sh = meta["store"]
                    nw, nh = meta["disp"]
                    if (sw, sh) != (nw, nh):
                        # 超内存预算时存的是降采样帧，贴之前放大回显示尺寸
                        fim = fim.resize((nw, nh), Image.BILINEAR)
                    if fa < 0.998:
                        fim = _scale_alpha(fim, fa)
                    if not float(fr.get("only", 1.0)) >= 1.0:
                        # 交叉淡化：帧图半透明时底下必须有人垫着，不然淡入淡出
                        # 中间那 0.16s 是"透明的她"。
                        # ★ 垫的是**整帧底图**，不是 19 层骨骼。2026-09-29 改：
                        #   原来这里画 `_draw_layers`（骨骼静息），而骨骼静息和新
                        #   底图有 84% 的实心像素不一样（平均色差 37.4），于是每条
                        #   序列进出场都先 dissolve 到老脸上、再"啪"切回新底图 ——
                        #   换脸只是被 0.16s 的淡化包了一层，并没有消失。
                        #   序列结束后 pose 里没有 `__frame`，走的正是同一张底图，
                        #   所以这样接才真的连续。
                        if self._front is not None:
                            canvas = self._render_idle_front(pose)
                        else:
                            self._draw_layers(canvas, self.world_matrices(pose), ox, oy)
                    canvas.alpha_composite(fim, (meta["pos"][0], meta["pos"][1]))
                    if bg is not None:
                        back = Image.new("RGB", canvas.size, bg)
                        back.paste(canvas, (0, 0), canvas)
                        return back
                    return canvas
            # 走到这里 = 这条序列**一个像素都不画**：素材没装上（frames 空），
            # 或者淡化已经走到 alpha≈0。原来这里直接掉到下面的 `_draw_layers`，
            # 于是每条序列收尾的那一两帧会"啪"地显出 19 层老皮 —— 姿态本身就在
            # 静息位，画出来就是骨骼静息那张脸（真机实测：离骨骼静息 2.64、
            # 离整帧底图 36.43，两张脸差 84% 像素，见 sweep_watch 的 _sweep_bone_00.png）。
            # 垫底和交叉淡化同一张：整帧底图。`_front is None`（骨骼 A/B 对拍）
            # 时才留在老皮那一路。
            if self._front is not None:
                return self._render_idle_front(pose, bg)
        return self._draw_layers(canvas, self.world_matrices(pose), ox, oy, bg=bg)

    def _draw_layers(self, canvas, world, ox, oy, bg=None, order=None):
        if order is None:
            order = self.order
            for ln in ARM_LAYERS:
                bone = LAYER_BONE.get(ln)
                if not bone or ln not in self.crops:
                    continue
                # 举过肩（ARM_TOP_DEG）会被自己的帽子挡住，见 ARM_TOP_DEG 上方注释；
                # top 通道则是**动作自己点名**要压在最前，理由各不相同：
                # auto_typing_self 要把两只前肢搭到身前，而围巾图层排在 arm 之后，
                # 两条穗子（实测 x 231..295 / 338..391，y 到 478）正好盖住指尖。
                if self._top.get(bone) or \
                        abs(self._local.get(bone, (0.0,))[0]) >= ARM_TOP_DEG:
                    order = [n for n in order if n != ln] + [ln]
        for name in order:
            if name not in self.crops:
                continue
            bone = LAYER_BONE.get(name)
            if bone is None:
                # 后加图层（表情补丁等）：自己就是骨骼名
                bone = name if name in self.parent else None
            if bone is None:
                continue
            M = world[bone]
            al = self._alpha.get(bone, 1.0)
            if al <= 0.002:
                continue
            crop, (cx, cy) = self.crops[name]
            bd = self._bend.get(bone, 0.0)
            key = tuple(np.round(M.ravel(), 5).tolist()) + (round(bd, 4),)
            hit = self._cache.get(name)
            if hit is not None and hit[0] == key:
                piece, pos = hit[1], hit[2]
            else:
                if bd > 0.002:
                    piece, pos = self._warp_bend(name, bone, world, crop, (cx, cy),
                                                 M, bd)
                else:
                    piece, pos = self._warp(crop, (cx, cy), M)
                self._cache[name] = (key, piece, pos)
            if al < 0.998:
                piece = _scale_alpha(piece, al)
            canvas.alpha_composite(piece, (pos[0] + ox, pos[1] + oy))
        if bg is not None:
            back = Image.new("RGB", canvas.size, bg)
            back.paste(canvas, (0, 0), canvas)
            return back
        return canvas

    # ------------------------------------------------------------ 待机底图
    def bake_idle_base(self):
        """按**当前显示高度**烘一张"站着不动"的整帧底图，并记下烘它时用的姿态。

        ★ 静息必须过 `face_fix`：`world_matrices` 读 alpha 的缺省值是 1.0，
          拿空姿态直接渲染会把 ex_smile / ex_smirk 两块表情补丁也开满 ——
          烘出来的是一张程序里从没出现过的脸。
        ★ 4 个眼骨骼要**显式压 alpha=0**，同样不能只是"不写它们"（踩过，见下面）。
        ★ 底图**不落盘**：它是按 self.h 渲染出来的，换个显示高度就要重烘，
          存成 PNG 会在缩放时糊掉；而且 #9 补地面 / #12 回补帽球 / #5 清碎屑
          这些修补只写在 `rig/*.png` 层图上，上游原图一个字都没改，
          拿 `assets/front_hd.png` 当底图会跟骨骼剪影差 29.5% 像素。
        四条正确性闸门的推导与实测在 tools/bake_idle_base.py（第 1 步已验收）。
        """
        flat = {}
        face_fix(flat, self.h)
        rest = to_nested(flat)
        pose = {b: dict(c) for b, c in rest.items() if b not in IDLE_EYE_BONES}
        # ★ 4 个眼骨骼必须**显式写 alpha=0**，不能把它们从姿态里删掉：
        #   `world_matrices` 读 alpha 的缺省值是 1.0，删掉 = 照原样画上去，
        #   于是底图里睁着一双的眼，运行时眨眼就永远闭不上。
        #   （静息帧两条路都对，所以逐帧差分看不出来，只有"和全量逐像素对拍"能抓。）
        for b in IDLE_EYE_BONES:
            pose[b] = {"alpha": 0.0}
        self._base_rest = pose
        if self.load_front_idle():
            return
        self._idle_base = self._render_full(pose)

    def load_front_idle(self):
        """装载 tools/make_front_idle.py 切的整帧正视图。成功 True、素材不全 False。

        对齐约定：**按身高归一 + 水平居中**。角色内容框 (self.w x self.h) 是
        19 张骨骼层的并集外框，正视图的实心框是这张图的 alpha 外框，两者都是
        "整只角色"，所以等高对齐 = 脚底对脚底、帽顶对帽顶。
        正视图比骨骼剪影窄约 4%（量的过程 tools/_scratch/front_overlap.py），
        居中比贴左/贴右都少一个偏置方向。
        """
        if not self.front_idle:
            return False
        d = self._front_dir
        jp, bp = os.path.join(d, FRONT_IDLE_META), os.path.join(d, "idle_front_base.png")
        eps = [os.path.join(d, "idle_eye_%s.png" % s) for s in FRONT_EYE_SIDES]
        if not os.path.exists(jp) or not os.path.exists(bp) \
                or not all(os.path.exists(p) for p in eps):
            return False
        with open(jp, encoding="utf-8") as f:
            meta = json.load(f)
        s = self.h / float(meta["h"])
        nw = max(2, int(round(float(meta["w"]) * s)))
        dx = (self.w - nw) // 2

        def to_canvas(im):
            """角色框坐标的整张图 -> 画布坐标的整张画布。"""
            o = Image.new("RGBA", (self.canvas_w, self.canvas_h), (0, 0, 0, 0))
            o.paste(im.resize((nw, self.h), Image.LANCZOS),
                    (self.pad_l + dx, self.pad_t))
            return o

        # 底图必须是**整张画布尺寸**（_render_idle 拿它 copy 出来当画布），
        # 眼层反过来要裁到内容外框 —— 每帧只贴那一小块，不是整张画布。
        base = to_canvas(Image.open(bp).convert("RGBA"))
        eyes = {}
        for side, p in zip(FRONT_EYE_SIDES, eps):
            o = to_canvas(Image.open(p).convert("RGBA"))
            bb = o.getbbox() or (0, 0, 0, 0)
            eyes[side] = (o.crop(bb), (bb[0], bb[1]))
        self._front = (base, eyes)
        self._idle_base = base
        # Affine interpolation over the transparent padding costs more than
        # drawing the character. Keep a fixed crop with room for the whole sway
        # and interpolation edge support; never use a per-frame changing content box.
        x0, y0, x1, y1 = base.getbbox() or (0, 0, self.canvas_w, self.canvas_h)
        margin = int(math.ceil(self.h * .025)) + 3
        self._front_motion_box = (max(0, x0 - margin), max(0, y0 - 3),
                                  min(self.canvas_w, x1 + margin), min(self.canvas_h, y1 + 3))
        return True

    def _idle_fast_ok(self, pose):
        """这一帧能不能只贴底图 + 4 个眼层。

        判据：**除了那 4 只眼睛**，姿态里每个骨骼的每个通道都必须等于
        烘底图那一刻的值（姿态里没写这个骨骼就按 rig 缺省算 —— 缺省即静息，
        和烘的时候本来就一致）。
        底图是"烘死的像素"，任何还在挪动它的骨骼都必须把这一帧推回全量路径，
        否则那一层会停在底图里那个位置上 = 半透明残影。
        """
        if "__frame" in pose:
            return False
        for bone in set(pose) | set(self._base_rest):
            if bone in IDLE_EYE_BONES or bone == '__idle':
                continue
            a = pose.get(bone) or {}
            b = self._base_rest.get(bone) or {}
            for ch in set(a) | set(b):
                r = 1.0 if ch in SCALE_CH else 0.0
                # 容差直接取 Smoother 的吸附阈值：低于它的偏差本来就会被吸附回
                # 静息，落到 180px 的画幅上是亚像素 / 1 个灰阶，画出来没区别。
                if abs(float(a.get(ch, r)) - float(b.get(ch, r))) > SNAP.get(ch, 0.0):
                    return False
        return True

    def _render_idle(self, pose, bg=None):
        if self._front is not None:
            return self._render_idle_front(pose, bg)
        world = self.world_matrices(pose)
        # 底图本身就是画布尺寸的成品，copy 一份当画布 = 省掉整张的 alpha_composite。
        # 落点仍要加 pad：_warp 返回的是**内容框**坐标，而底图是画布坐标的图。
        canvas = self._idle_base.copy()
        return self._draw_layers(canvas, world, self.pad_l, self.pad_t,
                                 bg=bg, order=self._idle_layers)

    def _render_idle_front(self, pose, bg=None):
        """整帧正视图底图 + 两只眼球层。骨骼那套世界矩阵在这里用不上。

        读的还是同一批通道，所以待机引擎 / face_fix / 眨眼节律一行都不用改：
          eye_<侧>.alpha  —— 眨眼里"淡出睁着的眼"，露出底图里那片干净眼窝。
            正视图的底图**没有**烘 eye_shut 的闭眼弧线（那是骨骼素材），
            闭眼靠的是椭圆外那圈原图自带的上睫毛弧 + 下眼线。
          iris_<侧>.tx/ty —— 视线行程。新素材是一张整眼，没有独立虹膜层，
            所以把整只眼平移当视线。±0.0135H 在 180px 下是 ±2.4px，
            眼白让位给皮肤看不出来。
        压扁（sy）故意不接：新底图眼窝是平的皮肤，压扁方向就是唯一的方向线索，
        而对拍结论（rig/_check/_front_idle_zoom.png）是淡出比压扁干净。
        """
        base, eyes = self._front
        canvas = base.copy()
        for side in FRONT_EYE_SIDES:
            al = float((pose.get("eye_" + side) or {}).get("alpha", 1.0))
            if al <= 0.002:
                continue
            ib = pose.get("iris_" + side) or {}
            piece, (x, y) = eyes[side]
            if al < 0.998:
                piece = _scale_alpha(piece, al)
            canvas.alpha_composite(
                piece, (x + int(round(float(ib.get("tx", 0.0)))),
                        y + int(round(float(ib.get("ty", 0.0))))))
        motion = pose.get('__idle')
        if motion:
            # One six-second loop: two soft breaths and one side-to-side sway.
            # The feet stay on their baseline; the head never exceeds its normal
            # height. Transform the eyes with the body to avoid sliding features.
            phase = (float(motion.get('time', 0.0)) % 6.0) * (2.0 * math.pi / 6.0)
            breath = .5 - .5 * math.cos(2.0 * phase)
            sx, sy = 1.0 + .006 * breath, 1.0 - .018 * breath
            shear = .014 * math.sin(phase)
            if abs(shear) > 1e-12 or breath > 1e-12:
                x0, y0, x1, y1 = self._front_motion_box
                crop = canvas.crop((x0, y0, x1, y1))
                cx, ground = self.canvas_w / 2.0 - x0, self.pad_t + self.h - y0
                cross = shear / (sx * sy)
                crop = crop.transform(crop.size, Image.Transform.AFFINE,
                    (1.0 / sx, cross, cx * (1.0 - 1.0 / sx) - cross * ground,
                     0.0, 1.0 / sy, ground * (1.0 - 1.0 / sy)),
                    resample=Image.Resampling.BILINEAR)
                canvas = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
                canvas.paste(crop, (x0, y0))
        if bg is not None:
            back = Image.new("RGB", canvas.size, bg)
            back.paste(canvas, (0, 0), canvas)
            return back
        return canvas

    def _warp(self, crop, off, M):
        """把图层外框按世界矩阵 M 变换，返回 (变换后的图, 落点)。

        PIL 的 AFFINE 给的是**目标->源**的映射，所以传 M 的逆。
        推导：设目标区域左上角落在画布 (x0,y0)，目标像素 (out) 对应的画布点是
        (x0,y0)+out；画布点 -> 图层点用 M^-1；图层点 -> 框内点再减 (cx,cy)。
        于是 框内点 = T(-cx,-cy) · M^-1 · T(x0,y0) · out。
        **注意 T(x0,y0) 必须在 M^-1 的右边**——乘到左边等于对"框内点"又做了一次
        平移，采样点会整体飞出图外，得到一张全透明的空图（踩过）。
        """
        cx, cy = off
        inv = np.linalg.inv(M)
        # 目标区域 = 外框四角变换后的外接框
        cw, ch = crop.size
        pts = []
        for u, v in ((0, 0), (cw, 0), (0, ch), (cw, ch)):
            p = M @ np.array([u + cx, v + cy, 1.0])
            pts.append((p[0], p[1]))
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0 = int(math.floor(min(xs))) - 2
        y0 = int(math.floor(min(ys))) - 2
        x1 = int(math.ceil(max(xs))) + 2
        y1 = int(math.ceil(max(ys))) + 2
        dw, dh = x1 - x0, y1 - y0
        if dw < 1 or dh < 1:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), (0, 0)
        A = (np.array([[1.0, 0, -cx], [0, 1, -cy], [0, 0, 1]])
             @ inv
             @ np.array([[1.0, 0, x0], [0, 1, y0], [0, 0, 1]]))
        data = (A[0, 0], A[0, 1], A[0, 2], A[1, 0], A[1, 1], A[1, 2])
        out = crop.transform((dw, dh), Image.AFFINE, data, resample=Image.BILINEAR)
        return out, (x0, y0)

    # ------------------------------------------------------------ 根部锚定弯曲
    # 为什么需要它：单图切出来的手臂/鳍是**硬切件**，绕 pivot 刚性旋转时
    # 整块像门一样转开，肩部立刻裂开（实测 arm_l 转 10° 就有 65% 的臂像素
    # 离家 >3px，40° 时最大缝隙 54px）。真实角色抬手臂时，靠近肩的部分几乎
    # 不动、越往远端摆得越多——这是"形变"，不是"刚体旋转"。
    # 所以把刚性旋转 R(rot) 换成**按轴渐变的扇形旋转** R(rot·g(s))：
    #   s = 沿弯曲轴归一化位置（pivot 处 0，远端 1）
    #   g(s) = (1-bend) + bend·s^BEND_POW
    # bend=0 退化成原来的刚性旋转（向后兼容）；bend=1 根部完全锚定。
    def _axis_of(self, bone):
        """弯曲轴：该骨骼对应图层像素相对 pivot 的主方向（PCA），指向远端。"""
        hit = self._axis.get(bone)
        if hit is not None:
            return hit
        px, py = self.pivot[bone]
        ux, uy, span = 0.0, 1.0, 1.0
        im, src_ln = None, None
        for ln, b in LAYER_BONE.items():
            if b == bone and ln in self.layers:
                im, src_ln = self.layers[ln], ln
                break
        if im is None:
            im, src_ln = self.layers.get(bone), bone
        if im is not None:
            a = np.asarray(im)[..., 3]
            ys, xs = np.nonzero(a > 16)
            # 带顶部余量的图层（见 __init__ 的 _lpad）行号要折回内容框坐标
            ys = ys - self._lpad.get(src_ln, 0)
            if len(xs) > 8:
                dx = xs.astype(np.float64) - px
                dy = ys.astype(np.float64) - py
                cxx = float((dx * dx).mean())
                cyy = float((dy * dy).mean())
                cxy = float((dx * dy).mean())
                tr = cxx + cyy
                det = cxx * cyy - cxy * cxy
                lam = tr / 2.0 + math.sqrt(max(0.0, tr * tr / 4.0 - det))
                vx, vy = lam - cyy, cxy
                if abs(vx) < 1e-9 and abs(vy) < 1e-9:
                    vx, vy = 0.0, 1.0
                L = math.hypot(vx, vy) or 1.0
                vx, vy = vx / L, vy / L
                proj = dx * vx + dy * vy
                if proj.mean() < 0:            # 统一指向远端
                    vx, vy = -vx, -vy
                    proj = -proj
                span = max(1.0, float(proj.max()))
                ux, uy = vx, vy
        out = (px, py, ux, uy, span)
        self._axis[bone] = out
        return out

    def _warp_bend(self, layer, bone, world, crop, off, M, k):
        cx, cy = off
        px, py, ux, uy, span = self._axis_of(bone)
        rot, sx, sy, tx, ty = self._local[bone]
        # ★ 旋转中心用**有效中心**而不是 pivot：`_warp_bend` 自己从 `_local`+轴重建
        #   变换，不看传进来的 M。第一版只改了 world_matrices 里的 pivot，结果
        #   肩点插值只在 >=90°（bend 归零、走刚性 `_warp`）才生效 —— 实测 61~89°
        #   的手臂外接框在开/关两种模式下逐字节相同。弯曲轴原点仍留在 pivot，
        #   否则又会牵动 57/70 个动作（见 shoulder_w 上方注释）。
        ex, ey = self._ecenter.get(bone, (px, py))
        ox, oy = ex + tx, ey + ty

        Wp = None
        par = self.parent.get(bone)
        if par:
            Wp = world.get(par)

        def bend_fwd(bx, by):
            """图层/本体坐标 -> 弯曲后的本体坐标"""
            d0 = bx - ox
            d1 = by - oy
            s = np.clip((d0 * ux + d1 * uy) / span, 0.0, 1.0)
            g = _bend_g(s, k)
            ph = np.radians(rot * g)
            c, sn = np.cos(ph), np.sin(ph)
            e0, e1 = d0 * sx, d1 * sy
            return ox + c * e0 - sn * e1, oy + sn * e0 + c * e1

        def to_canvas(bx, by):
            if Wp is None:
                return bx, by
            return (Wp[0, 0] * bx + Wp[0, 1] * by + Wp[0, 2],
                    Wp[1, 0] * bx + Wp[1, 1] * by + Wp[1, 2])

        # ---- 目标框：用**内容框**（不是 crop 外框）正向弯曲后取外接框。
        #      用 crop 外框会让目标区域远大于实际内容（实测 33.6k 像素 vs 16k），
        #      白白采样一堆必定透明的点。
        cb = self._cbox.get(bone)
        if cb is None:
            ca = np.asarray(crop)[..., 3]
            cys, cxs = np.nonzero(ca > 16)
            if len(cxs) > 0:
                cb = (float(cxs.min()), float(cys.min()),
                      float(cxs.max()) + 1.0, float(cys.max()) + 1.0)
            else:
                cb = (0.0, 0.0, float(crop.size[0]), float(crop.size[1]))
            self._cbox[bone] = cb
        c0, e0, c1m, e1m = cb
        mx = 5.0 + 0.04 * span
        gx = np.linspace(c0, c1m, 13) + cx
        gy = np.linspace(e0, e1m, 13) + cy
        GX, GY = np.meshgrid(gx, gy)
        fx, fy = bend_fwd(GX, GY)
        CCX, CCY = to_canvas(fx, fy)
        x0 = int(math.floor(CCX.min() - mx))
        y0 = int(math.floor(CCY.min() - mx))
        x1 = int(math.ceil(CCX.max() + mx))
        y1 = int(math.ceil(CCY.max() + mx))
        dw, dh = x1 - x0, y1 - y0
        if dw < 1 or dh < 1:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), (0, 0)

        # ---- 逆向映射：目标像素 -> 画布 -> 本体（去父矩阵）-> 去弯曲 -> 框内 ----
        # 全用 float32 + 可分的仿射（Qx = a·X + b·Y + c），不建齐次矩阵、不做矩阵乘；
        # s**1.45 换成 s*sqrt(s)（=s^1.5，视觉无差但 pow 慢一个量级）。
        X = np.arange(x0, x1, dtype=np.float32)[None, :]
        Y = np.arange(y0, y1, dtype=np.float32)[:, None]
        if Wp is None:
            qx = np.broadcast_to(X, (dh, dw))
            qy = np.broadcast_to(Y, (dh, dw))
        else:
            W = Wp.astype(np.float32)
            qx = W[0, 0] * X + W[0, 1] * Y + W[0, 2]
            qy = W[1, 0] * X + W[1, 1] * Y + W[1, 2]
        q0 = qx - ox
        q1 = qy - oy
        s = np.clip((q0 * ux + q1 * uy) * (1.0 / span), 0.0, 1.0)
        g = _bend_g(s, k)
        ph = (rot * math.pi / 180.0) * g
        c = np.cos(ph)
        sn = np.sin(ph)
        r0 = c * q0 + sn * q1          # R(-phi) · d
        r1 = c * q1 - sn * q0
        srcx = ox + (r0 * (1.0 / sx) if sx else r0) - cx
        srcy = oy + (r1 * (1.0 / sy) if sy else r1) - cy

        # 一次采 4 通道（预乘 RGBA 存在一起），比采两次省一半 gather
        pre = self._premul_of(bone, crop)
        v = _bilinear(pre, srcx, srcy)
        av = v[..., 3:4]
        o8 = np.empty((dh, dw, 4), np.uint8)
        o8[..., :3] = np.clip(v[..., :3] / np.maximum(av, 1e-4) * 255.0,
                              0, 255).astype(np.uint8)
        o8[..., 3] = np.clip(av[..., 0] * 255.0, 0, 255).astype(np.uint8)
        return Image.fromarray(o8, "RGBA"), (x0, y0)

    def _premul_of(self, bone, crop):
        """图层 -> 0..1 范围的**预乘** RGBA float32（按骨骼缓存一次）。

        预乘是为了让双线性插值在透明边缘上正确；缓存是为了别每帧重算。
        """
        hit = self._pre.get(bone)
        if hit is None:
            arr = np.asarray(crop, dtype=np.float32)
            a = arr[..., 3] * (1.0 / 255.0)
            out = np.empty(arr.shape, np.float32)
            out[..., :3] = arr[..., :3] * (1.0 / 255.0) * a[..., None]
            out[..., 3] = a
            hit = out
            self._pre[bone] = hit
        return hit

    # ------------------------------------------------------------ 关节位置（给外部用）
    def point(self, bone, world):
        """骨骼 pivot 变换后的**画布**坐标（已含留白偏移）"""
        wx, wy = self.point_body(bone, world)
        return (wx + self.pad_l, wy + self.pad_t)

    def point_body(self, bone, world):
        """骨骼 pivot 变换后的**角色本体**坐标（不含留白）"""
        px, py = self.pivot[bone]
        m = world.get(bone)
        if m is None:
            return (px, py)
        p = m @ np.array([px, py, 1.0])
        return (float(p[0]), float(p[1]))
