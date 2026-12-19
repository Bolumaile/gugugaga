# -*- coding: utf-8 -*-
"""咕咕嘎嘎 骨骼动作库。

约定（改之前先读）:
  * 每个动作返回**新的 Action 实例**，可以放心 play / 改属性。
  * 轨道值全部是**绝对通道值**，不是偏移量。
  * 循环动作**首尾关键帧必须相同**，否则会在接缝处跳。
  * 单位：tx/ty 写的是 **ACTION_REF_H(=360) 档身高下的裸像素**，播放时由
    SkelEngine 乘 hscale 换算到当前身高（见 anim_skel 的"位移单位"注释）；
    rot 用度，sx/sy 是倍率。所以调幅度时按 360 高的观感来定，别按 180。
  * 左右镜像：arm_l 正角度 = 向外，arm_r 正角度 = 向内（y 轴朝下的缘故）。
    foot_l 同理。

动作集合（约 45 个）按用途分组，菜单里直接引用这里的函数名。
"""
import math
from functools import partial

from .anim import Priority
from .anim_skel import Action, Track, FrameSeq
from .rig import seq_frame_count
from .sequence_catalog import sequence_fps, STORY_BATCH3, STORY_BATCH4

# 常用优先级别名
IDLE, AUTO, EMOTE, DRAG, CLICK = (
    Priority.IDLE, Priority.AUTONOMOUS, Priority.EMOTE,
    Priority.DRAG, Priority.CLICK)


def t_(keys, easing="inout"):
    return Track(keys, easing)


# ================================================================ 表情覆盖表
# **为什么要一张覆盖表，而不是去改各个动作的 tracks**：
#   ① 动作库里几十个动作混着"eye.sy 压扁"的眯眼写法，逐个改容易碰坏；
#   ② "这个动作该配哪张脸"是**表现层**的决策，集中放一处才好维护。
#   所以 _action() 建完动作后，按名字把这里的轨道并进去（已存在的通道不覆盖）。
#
# 通道是**虚拟骨骼** ex_<表情>.alpha（0..1 的混合权重），
# 由 anim_skel.face_fix() 展开到左右两片补丁 ex_<表情>_l / _r。
# 可用表情见 anim_skel.EXPR_BONES，素材由 tools/make_face.py 从 frames/ 里的
# AI 表情帧裁出。**只有 ex_smile / ex_smirk 两种**：
#   闭眼（真正闭合）不用表情补丁，压扁 eye.sy 即可 —— face_fix 会让
#   闭眼补丁 eye_shut 顶上，那份素材（face_gen）比 frames/ 里的闭眼帧更贴。
FACE_OVERRIDE = {
    # ---- 笑眼（AI 重绘的弯月眼，比压扁好看太多）----
    "emote_happy":        {"ex_smile.alpha": [(0, 0), (0.22, 1.0), (0.78, 1.0), (1, 0)]},
    "emote_laugh":        {"ex_smile.alpha": [(0, 0), (0.14, 1.0), (0.84, 1.0), (1, 0)]},
    "click_head_pat":     {"ex_smile.alpha": [(0, 0), (0.26, 1.0), (0.80, 1.0), (1, 0)]},
    "click_head_happy":   {"ex_smile.alpha": [(0, 0), (0.20, 1.0), (0.80, 1.0), (1, 0)]},
    "click_body_hug":     {"ex_smile.alpha": [(0, 0), (0.30, 1.0), (0.82, 1.0), (1, 0)]},
    "jump_joy":           {"ex_smile.alpha": [(0, 0), (0.18, 1.0), (0.78, 1.0), (1, 0)]},
    # ---- 半眯抿嘴（得意 / 无奈 / 傲娇 / 犯困）----
    "emote_shy":          {"ex_smirk.alpha": [(0, 0), (0.30, 1.0), (0.80, 1.0), (1, 0)]},
    "click_cheek_smirk":  {"ex_smirk.alpha": [(0, 0), (0.24, 1.0), (0.82, 1.0), (1, 0)]},
    "click_head_tsundere": {"ex_smirk.alpha": [(0, 0), (0.22, 1.0), (0.82, 1.0), (1, 0)]},
    "auto_show_pose":     {"ex_smirk.alpha": [(0, 0), (0.28, 1.0), (0.76, 1.0), (1, 0)]},
    # 困倦组：眼皮沉 = 半眯；真闭眼交给"压扁 eye.sy"（见下方 emote_sleepy/emote_yawn）。
    # **emote_sleepy 故意不给表情**：它自己已经把 eye.sy 压到 0.15
    # （= 眼睛真正闭上，走闭眼补丁）。再叠一层 ex_smirk 会把"闭上"盖成"半眯"，
    # 反而丢掉"点几下头然后睡着"的层次。
    "emote_dizzy":        {"ex_smirk.alpha": [(0, 0), (0.20, 0.9), (0.78, 0.85), (1, 0)]},
    "auto_typing_watch":  {"ex_smirk.alpha": [(0, 0), (0.30, 0.9), (0.86, 0.9), (1, 0)]},
    # auto_typing_self **故意不列在这里**：ex_smirk 不是"嘴角得意"，它是整双眼睛的
    # 替换补丁（face_fix：top 一到，真眼 alpha = 1-top*1.6 淡出）。给它 0.55 实测
    # 把真眼淡到 0.12、补丁又只显一半 → 脸上两只眼睛都没了。
    # 参考图 assets/ref/typing_sit.png 里她本来就是睁着眼往下看屏幕，走默认眼睛即可。
    "auto_sit":           {"ex_smirk.alpha": [(0, 0), (0.35, 0.8), (0.85, 0.75), (1, 0)]},
}


# ================================================================ 通用小工具
def _loop_wave(amp, period_keys=None, phase=0.0, n=8):
    """生成首尾闭合的正弦关键帧，用于循环动作"""
    ks = []
    for i in range(n + 1):
        u = i / float(n)
        ks.append((u, amp * math.sin(2 * math.pi * (u + phase))))
    return ks


def _action(name, dur, tracks, loop=False, priority=AUTO, tag=""):
    extra = FACE_OVERRIDE.get(name)
    if extra:
        tr = dict(tracks)
        for ch, keys in extra.items():
            tr.setdefault(ch, Track(keys, "inout"))
        tracks = tr
    return Action(name, dur, tracks, loop=loop, priority=priority, tag=tag)


# ================================================================ 待机
def idle_breathe():
    """基础呼吸：已经在 IdleDrive 里常驻了，这里只做一层轻微叠加备用"""
    return _action("idle_breathe", 4.0, {
        "torso.sy": t_([(0, 1.0), (0.5, 1.012), (1, 1.0)], "inout"),
        "torso.ty": t_([(0, 0), (0.5, -2.0), (1, 0)], "inout"),
        "head.ty": t_([(0, 0), (0.55, -1.2), (1, 0)], "inout"),
    }, loop=True, priority=IDLE, tag="idle")


def idle_look_around():
    """发呆：慢慢把脸转向一边再回来"""
    return _action("idle_look_around", 5.2, {
        "head.rot": t_([(0, 0), (0.22, 8), (0.45, 7), (0.68, -7), (0.88, -5), (1, 0)]),
        "neck.rot": t_([(0, 0), (0.22, 3), (0.68, -3), (1, 0)]),
        "head.ty": t_([(0, 0), (0.35, -1.5), (0.75, -1.0), (1, 0)]),
        "iris_l.tx": t_([(0, 0), (0.22, 9), (0.68, -9), (1, 0)]),
        "iris_r.tx": t_([(0, 0), (0.22, 9), (0.68, -9), (1, 0)]),
        "hat.rot": t_([(0, 0), (0.25, 6), (0.7, -5), (1, 0)]),
    }, priority=IDLE, tag="idle")


def idle_shift_weight():
    """换个重心站：胯挪一下，肩膀跟过去"""
    return _action("idle_shift_weight", 3.4, {
        "hips.tx": t_([(0, 0), (0.4, 7), (0.72, 6.5), (1, 0)], "inout"),
        "torso.rot": t_([(0, 0), (0.42, -2.6), (1, 0)], "inout"),
        "head.rot": t_([(0, 0), (0.45, 2.2), (1, 0)], "inout"),
        "foot_l.rot": t_([(0, 0), (0.45, 2.0), (1, 0)], "inout"),
    }, priority=IDLE, tag="idle")


def idle_fidget_scarf():
    """拽一下围巾"""
    return _action("idle_fidget_scarf", 2.2, {
        "arm_r.rot": t_([(0, 0), (0.3, 26), (0.62, 30), (1, 0)], "out"),
        "arm_r.ty": t_([(0, 0), (0.35, -8), (1, 0)], "out"),
        "scarf.rot": t_([(0, 0), (0.4, -3), (0.7, 3), (1, 0)]),
        "head.rot": t_([(0, 0), (0.45, -4), (1, 0)]),
        "torso.rot": t_([(0, 0), (0.4, 1.6), (1, 0)]),
    }, tag="idle")


# ================================================================ 眼睛 / 头
def blink():
    return _action("blink", 0.30, {
        "eye_l.sy": t_([(0, 1.0), (0.22, 0.06), (0.42, 0.06), (1, 1.0)], "inout"),
        "eye_r.sy": t_([(0, 1.0), (0.22, 0.06), (0.42, 0.06), (1, 1.0)], "inout"),
        "iris_l.sy": t_([(0, 1.0), (0.22, 0.06), (0.42, 0.06), (1, 1.0)], "inout"),
        "iris_r.sy": t_([(0, 1.0), (0.22, 0.06), (0.42, 0.06), (1, 1.0)], "inout"),
        "eye_l.ty": t_([(0, 0), (0.32, -2.6), (1, 0)], "inout"),
        "eye_r.ty": t_([(0, 0), (0.32, -2.6), (1, 0)], "inout"),
    }, priority=IDLE, tag="blink")


def blink_double():
    return _action("blink_double", 0.62, {
        "eye_l.sy": t_([(0, 1), (0.12, 0.06), (0.24, 1), (0.4, 0.06), (0.52, 1), (1, 1)], "inout"),
        "eye_r.sy": t_([(0, 1), (0.12, 0.06), (0.24, 1), (0.4, 0.06), (0.52, 1), (1, 1)], "inout"),
        "iris_l.sy": t_([(0, 1), (0.12, 0.06), (0.24, 1), (0.4, 0.06), (0.52, 1), (1, 1)], "inout"),
        "iris_r.sy": t_([(0, 1), (0.12, 0.06), (0.24, 1), (0.4, 0.06), (0.52, 1), (1, 1)], "inout"),
    }, priority=IDLE, tag="blink")


def head_nod():
    """点头"""
    return _action("head_nod", 0.72, {
        "head.rot": t_([(0, 0), (0.35, 13), (0.72, -5), (1, 0)], "out"),
        "neck.rot": t_([(0, 0), (0.35, 5), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.35, 5), (1, 0)], "out"),
        "hat.ty": t_([(0, 0), (0.30, 6), (0.62, 1), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.35, 0.72), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.35, 0.72), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.35, 0.72), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.35, 0.72), (1, 1)], "out"),
    }, priority=EMOTE, tag="nod")


def head_shake():
    """摇头"""
    return _action("head_shake", 0.85, {
        "head.rot": t_([(0, 0), (0.16, 12), (0.38, -12), (0.6, 10), (0.8, -6), (1, 0)], "inout"),
        "neck.rot": t_([(0, 0), (0.2, 4), (0.44, -4), (0.66, 3), (1, 0)], "inout"),
        "hat.rot": t_([(0, 0), (0.2, 9), (0.42, -9), (0.64, 7), (1, 0)], "inout"),
        "torso.rot": t_([(0, 0), (0.3, 2), (0.55, -2), (1, 0)], "inout"),
    }, priority=EMOTE, tag="shake")


def head_tilt(direction=1):
    """歪头。direction=1 向右歪（画布右）"""
    d = direction
    return _action("head_tilt", 1.5, {
        "head.rot": t_([(0, 0), (0.3, 15 * d), (0.7, 14 * d), (1, 0)], "out"),
        "neck.rot": t_([(0, 0), (0.3, 4 * d), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.35, 12 * d), (0.75, 11 * d), (1, 0)], "out"),
        "iris_l.tx": t_([(0, 0), (0.35, -5 * d), (1, 0)], "out"),
        "iris_r.tx": t_([(0, 0), (0.35, -5 * d), (1, 0)], "out"),
    }, priority=EMOTE, tag="tilt")


def look_up():
    return _action("look_up", 1.1, {
        "head.rot": t_([(0, 0), (0.3, -10), (0.68, -9), (1, 0)], "out"),
        "neck.rot": t_([(0, 0), (0.3, -4), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.3, -6), (1, 0)], "out"),
        "iris_l.ty": t_([(0, 0), (0.3, -7), (1, 0)], "out"),
        "iris_r.ty": t_([(0, 0), (0.3, -7), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.35, 1.08), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.35, 1.08), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.35, 1.08), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.35, 1.08), (1, 1)], "out"),
        "hat.ty": t_([(0, 0), (0.35, -5), (0.8, -3), (1, 0)], "out"),
    }, priority=EMOTE, tag="look")


def look_down():
    return _action("look_down", 1.1, {
        "head.rot": t_([(0, 0), (0.3, 11), (0.68, 10), (1, 0)], "out"),
        "neck.rot": t_([(0, 0), (0.3, 4), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.3, 5), (1, 0)], "out"),
        "iris_l.ty": t_([(0, 0), (0.3, 5.5), (1, 0)], "out"),
        "iris_r.ty": t_([(0, 0), (0.3, 5.5), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.35, 0.84), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.35, 0.84), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.35, 0.84), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.35, 0.84), (1, 1)], "out"),
    }, priority=EMOTE, tag="look")


def head_turn(direction=1):
    """转头看左右。转过去停一下再回来，带眼球先行。"""
    d = direction
    return _action("head_turn", 2.0, {
        "iris_l.tx": t_([(0, 0), (0.12, 11 * d), (0.78, 11 * d), (1, 0)], "out"),
        "iris_r.tx": t_([(0, 0), (0.12, 11 * d), (0.78, 11 * d), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.3, 24 * d), (0.75, 22 * d), (1, 0)], "out"),
        "neck.rot": t_([(0, 0), (0.3, 8 * d), (0.75, 7 * d), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.34, 5 * d), (0.78, 4 * d), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.34, 20 * d), (0.8, 18 * d), (1, 0)], "out"),
        "eye_l.sx": t_([(0, 1), (0.3, 0.88), (0.78, 0.92), (1, 1)], "out"),
        "eye_r.sx": t_([(0, 1), (0.3, 0.88), (0.78, 0.92), (1, 1)], "out"),
        "iris_l.sx": t_([(0, 1), (0.3, 0.88), (1, 1)], "out"),
        "iris_r.sx": t_([(0, 1), (0.3, 0.88), (1, 1)], "out"),
    }, priority=EMOTE, tag="turn")


# ================================================================ 帽子
def hat_lift():
    """抬手把帽子顶起来（露出头顶）"""
    return _action("hat_lift", 1.6, {
        "hat.ty": t_([(0, 0), (0.3, -26), (0.62, -25), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.3, -7), (0.62, -6), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.28, -34), (0.62, -33), (1, 0)], "out"),
        "arm_r.ty": t_([(0, 0), (0.28, -14), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.3, 3), (0.66, 2), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.32, 1.06), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.32, 1.06), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.32, 1.06), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.32, 1.06), (1, 1)], "out"),
    }, priority=EMOTE, tag="hat")


def hat_bounce():
    """帽子颠一下"""
    return _action("hat_bounce", 0.9, {
        "hat.ty": t_([(0, 0), (0.25, -11), (0.5, 0), (0.68, -5), (0.85, 0), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.28, -4), (0.6, 2), (1, 0)], "out"),
    }, priority=EMOTE, tag="hat")


# ================================================================ 手臂
def wave():
    """挥手"""
    return _action("wave", 1.5, {
        # ★ 峰值必须越过 ~90°：60° 以下旋转中心还在旧 pivot、bend 还吃着，鳍根不
        #   抬起来（实测 -70° 时鳍尖顶 y 与垂手时一样）。-125° 才读得出"举手"。
        "arm_r.rot": t_([(0, 0), (0.22, -125), (0.5, -108), (1, 0)], "out"),
        "arm_r.sx": t_([(0, 1), (0.3, 0.94), (0.8, 0.96), (1, 1)], "out"),
    }, priority=EMOTE, tag="wave")


def wave_loop():
    """挥手（摆动版，接在 arm_r 抬起之后）"""
    return _action("wave_loop", 1.9, {
        # 同上：整段摆动搬到 -105..-138，才有"举起来再左右挥"的弧线；
        # 原来 -38..-60 那档在肩点插值阈值以下，看着只是肩膀抖两下。
        "arm_r.rot": t_([(0, 0), (0.22, -118),
                         (0.36, -138), (0.5, -105), (0.64, -138), (0.78, -105),
                         (0.9, -126), (1, 0)], "inout"),
        "head.rot": t_([(0, 0), (0.3, -3), (0.72, -2), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.32, -3), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.4, 0.86), (0.62, 1), (1, 1)], "inout"),
        "eye_r.sy": t_([(0, 1), (0.4, 0.86), (0.62, 1), (1, 1)], "inout"),
        "iris_l.sy": t_([(0, 1), (0.4, 0.86), (0.62, 1), (1, 1)], "inout"),
        "iris_r.sy": t_([(0, 1), (0.4, 0.86), (0.62, 1), (1, 1)], "inout"),
    }, priority=EMOTE, tag="wave")


def wave_video(count=None, fps=None):
    """挥手（AI 视频帧序列版，混合路线）。

    2026-09-26 更新：骨骼版的"臂层一转就脱离身体"已经修掉（`core/rig.py` 的
    bend 大角度退刚体 + 肩点插值，加上 `tools/rig_fix_arm_bleed.py` 删掉臂层根部
    那块奶白刀刃），`wave_loop` 现在能演出完整的"举起→挥→放下"。
    留着这条序列的理由不再是"骨骼做不到"，而是视频里**全身都参与**（身体前倾、
    头歪、张嘴笑、鳍举到帽檐高度），骨骼版只有鳍在动。要不要用它替掉骨骼版，
    是"招牌动作值不值这条素材"的取舍，不是能力问题。

    ★ `count` 默认从素材目录现算，**不要写死**：上一版素材 121 帧，换成
      97 帧之后写死的 121 会让末段 idx 越界，`Rig.render` 取模绕回第 0 帧，
      于是收尾 1 秒看得见角色重播"起手"，永远落不回站姿。

    ★ `loop` 必须是 False：`FrameSeq.finished` 只在非循环时才置位，循环版
      永远不会结束 —— 点一次「挥手」就永远挥下去；而且交叉淡化整段写在
      `if not self.loop` 分支里，循环版连首尾衔接的淡化都没有。素材本身
      f000 与末帧同为垂手站姿，播一遍就是一次完整的挥手，不需要引擎再替它循环。
    """
    fps = sequence_fps("wave", 24.0) if fps is None else fps
    return FrameSeq("wave", count=count or seq_frame_count("wave") or 1,
                    fps=fps, loop=False,
                    priority=EMOTE, tag="wave")


def arms_up():
    """双手举高（欢呼 / 投降）"""
    return _action("arms_up", 1.5, {
        "arm_l.rot": t_([(0, 0), (0.28, 78), (0.68, 76), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.28, -78), (0.68, -76), (1, 0)], "out"),
        "arm_l.ty": t_([(0, 0), (0.28, -16), (1, 0)], "out"),
        "arm_r.ty": t_([(0, 0), (0.28, -16), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.3, -6), (0.7, -5), (1, 0)], "out"),
        "torso.ty": t_([(0, 0), (0.3, -3), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.3, 1.1), (0.75, 1.08), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.3, 1.1), (0.75, 1.08), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.3, 1.1), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.3, 1.1), (1, 1)], "out"),
    }, priority=EMOTE, tag="arms")


def arm_swing(side="both", amp=16, cycles=1.0):
    """摆臂（走路 / 摇摆）。侧别 'l' / 'r' / 'both'"""
    tr = {}
    n = max(4, int(8 * cycles))
    phases = {"l": 0.0, "r": 0.5}
    for s, ph in phases.items():
        if side not in ("both", s):
            continue
        sign = 1 if s == "l" else -1
        # 用 0.25 相位差的正弦，首尾闭合
        tr["arm_%s.rot" % s] = Track([(i / n, sign * amp * math.sin(2 * math.pi * (i / n + ph)))
                                      for i in range(n + 1)], "inout")
    tr["scarf.rot"] = Track([(i / n, 1.6 * math.sin(2 * math.pi * i / n)) for i in range(n + 1)], "inout")
    return _action("arm_swing", 1.6, tr, loop=True, priority=AUTO, tag="walk")


def hug_self():
    """抱住自己（冷 / 害羞）"""
    return _action("hug_self", 1.8, {
        "arm_l.rot": t_([(0, 0), (0.3, -14), (0.7, -13), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.3, 14), (0.7, 13), (1, 0)], "out"),
        "arm_l.tx": t_([(0, 0), (0.3, 10), (1, 0)], "out"),
        "arm_r.tx": t_([(0, 0), (0.3, -10), (1, 0)], "out"),
        "torso.sy": t_([(0, 1), (0.32, 0.985), (0.72, 0.988), (1, 1)], "out"),
        "head.rot": t_([(0, 0), (0.32, 6), (0.72, 5), (1, 0)], "out"),
    }, priority=EMOTE, tag="hug")


def arms_back():
    """手背到身后（装乖 / 挺胸）"""
    return _action("arms_back", 1.6, {
        "arm_l.rot": t_([(0, 0), (0.3, -22), (0.7, -21), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.3, 22), (0.7, 21), (1, 0)], "out"),
        "torso.sy": t_([(0, 1), (0.3, 1.015), (0.7, 1.012), (1, 1)], "out"),
        "root.ty": t_([(0, 0), (0.3, -2), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.35, -3), (1, 0)], "out"),
    }, priority=EMOTE, tag="pose")


# ================================================================ 情绪
def emote_happy():
    """开心：原地小蹦 + 眯眼"""
    return _action("emote_happy", 1.7, {
        "root.ty": t_([(0, 0), (0.18, -22), (0.32, 0), (0.5, -17), (0.64, 0),
                       (0.8, -8), (0.9, 0), (1, 0)], "out"),
        "torso.sy": t_([(0, 1), (0.16, 1.03), (0.30, 0.96), (0.48, 1.025), (0.62, 0.97),
                        (0.86, 1.01), (1, 1)], "out"),
        "arm_l.rot": t_([(0, 0), (0.2, 34), (0.6, 28), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.2, -34), (0.6, -28), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.2, -5), (0.5, -3), (1, 0)], "out"),
        "hat.ty": t_([(0, 0), (0.26, -7), (0.6, -2), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.25, 0.30), (0.7, 0.34), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.25, 0.30), (0.7, 0.34), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.25, 0.30), (0.7, 0.34), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.25, 0.30), (0.7, 0.34), (1, 1)], "out"),
    }, priority=EMOTE, tag="happy")


def emote_shy():
    """害羞：低头 + 缩肩 + 手内收"""
    return _action("emote_shy", 2.0, {
        "head.rot": t_([(0, 0), (0.28, 17), (0.72, 15), (1, 0)], "out"),
        "neck.rot": t_([(0, 0), (0.28, 6), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.28, 7), (1, 0)], "out"),
        "torso.sy": t_([(0, 1), (0.3, 0.975), (0.72, 0.98), (1, 1)], "out"),
        "torso.rot": t_([(0, 0), (0.3, -4), (0.72, -3.5), (1, 0)], "out"),
        "arm_l.rot": t_([(0, 0), (0.3, -18), (0.72, -16), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.3, 18), (0.72, 16), (1, 0)], "out"),
        "arm_l.tx": t_([(0, 0), (0.3, 12), (1, 0)], "out"),
        "arm_r.tx": t_([(0, 0), (0.3, -12), (1, 0)], "out"),
        "iris_l.ty": t_([(0, 0), (0.3, 4), (1, 0)], "out"),
        "iris_r.ty": t_([(0, 0), (0.3, 4), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.3, 0.8), (0.75, 0.82), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.3, 0.8), (0.75, 0.82), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.3, 0.8), (0.75, 0.82), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.3, 0.8), (0.75, 0.82), (1, 1)], "out"),
    }, priority=EMOTE, tag="shy")


def emote_sad():
    """委屈：肩膀垮下来，头垂着"""
    return _action("emote_sad", 2.6, {
        "head.rot": t_([(0, 0), (0.22, 14), (0.78, 13), (1, 0)], "out"),
        "neck.rot": t_([(0, 0), (0.22, 5), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.22, 8), (0.8, 7), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.24, 5), (0.8, 4.5), (1, 0)], "out"),
        "torso.sy": t_([(0, 1), (0.24, 0.982), (0.8, 0.985), (1, 1)], "out"),
        "arm_l.rot": t_([(0, 0), (0.24, 8), (0.8, 7), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.24, -8), (0.8, -7), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.28, 11), (0.82, 10), (1, 0)], "out"),
        "hat.ty": t_([(0, 0), (0.28, 5), (1, 0)], "out"),
        "iris_l.ty": t_([(0, 0), (0.3, 3), (1, 0)], "out"),
        "iris_r.ty": t_([(0, 0), (0.3, 3), (1, 0)], "out"),
    }, priority=EMOTE, tag="sad")


def emote_angry():
    """生气：叉腰 + 抖动"""
    n = 12
    jitter = [(i / n, (3.0 if i % 2 else -3.0) * (1.0 - i / n)) for i in range(n + 1)]
    return _action("emote_angry", 2.2, {
        "head.rot": t_([(0, 0), (0.15, 8), (0.85, 7), (1, 0)], "out"),
        "torso.rot": Track(jitter, "linear"),
        "hips.tx": Track([(i / n, (2.6 if i % 2 else -2.6) * (1.0 - i / n)) for i in range(n + 1)], "linear"),
        "arm_l.rot": t_([(0, 0), (0.18, 22), (0.85, 20), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.18, -22), (0.85, -20), (1, 0)], "out"),
        "hat.rot": Track([(i / n, (4.0 if i % 2 else -4.0) * (1.0 - i / n)) for i in range(n + 1)], "linear"),
        "eye_l.sy": t_([(0, 1), (0.15, 0.72), (0.85, 0.74), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.15, 0.72), (0.85, 0.74), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.15, 0.72), (0.85, 0.74), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.15, 0.72), (0.85, 0.74), (1, 1)], "out"),
    }, priority=EMOTE, tag="angry")


def emote_surprised():
    """惊讶：整个人向后弹一下，眼睛睁大"""
    return _action("emote_surprised", 1.3, {
        "root.ty": t_([(0, 0), (0.12, -14), (0.35, -6), (0.6, -9), (0.85, 0), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.14, -6), (0.5, -3), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.14, -12), (0.5, -8), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.14, -6), (1, 0)], "out"),
        "hat.ty": t_([(0, 0), (0.16, -12), (0.5, -3), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.16, -6), (1, 0)], "out"),
        "arm_l.rot": t_([(0, 0), (0.16, 44), (0.6, 40), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.16, -44), (0.6, -40), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.14, 1.30), (0.7, 1.22), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.14, 1.30), (0.7, 1.22), (1, 1)], "out"),
        "eye_l.sx": t_([(0, 1), (0.14, 1.14), (0.7, 1.08), (1, 1)], "out"),
        "eye_r.sx": t_([(0, 1), (0.14, 1.14), (0.7, 1.08), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.14, 1.30), (0.7, 1.22), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.14, 1.30), (0.7, 1.22), (1, 1)], "out"),
        "iris_l.sx": t_([(0, 1), (0.14, 1.14), (0.7, 1.08), (1, 1)], "out"),
        "iris_r.sx": t_([(0, 1), (0.14, 1.14), (0.7, 1.08), (1, 1)], "out"),
    }, priority=EMOTE, tag="surprise")


def emote_cry():
    """要哭了：抽鼻子 + 抖"""
    n = 10
    sob = [(i / n, (1.8 if i % 2 else -1.8) * (1.0 - i / n)) for i in range(n + 1)]
    return _action("emote_cry", 2.6, {
        "head.rot": t_([(0, 0), (0.2, 15), (0.8, 14), (1, 0)], "out"),
        "head.ty": Track([(i / n, 7 + 1.6 * (1 if i % 2 else -1) * (1 - i / n)) for i in range(n + 1)], "linear"),
        "torso.rot": Track(sob, "linear"),
        "arm_l.rot": t_([(0, 0), (0.2, 12), (0.8, 11), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.2, -12), (0.8, -11), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.2, 0.42), (0.8, 0.45), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.2, 0.42), (0.8, 0.45), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.2, 0.42), (0.8, 0.45), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.2, 0.42), (0.8, 0.45), (1, 1)], "out"),
    }, priority=EMOTE, tag="cry")


def emote_laugh():
    """笑：身子一抖一抖"""
    n = 14
    tr = {}
    for i in range(n + 1):
        u = i / n
        d = math.sin(math.pi * u) ** 0.6 * math.sin(2 * math.pi * 3.2 * u)
        tr.setdefault("torso.ty", []).append((u, -3.2 * d))
        tr.setdefault("head.ty", []).append((u, -2.6 * d))
        tr.setdefault("torso.rot", []).append((u, 2.2 * d))
        tr.setdefault("hat.ty", []).append((u, -3.0 * d))
    tracks = {k: Track(v, "linear") for k, v in tr.items()}
    tracks["head.rot"] = t_([(0, 0), (0.2, -7), (0.8, -6), (1, 0)], "out")
    tracks["eye_l.sy"] = t_([(0, 1), (0.15, 0.22), (0.85, 0.25), (1, 1)], "out")
    tracks["eye_r.sy"] = t_([(0, 1), (0.15, 0.22), (0.85, 0.25), (1, 1)], "out")
    tracks["iris_l.sy"] = t_([(0, 1), (0.15, 0.22), (0.85, 0.25), (1, 1)], "out")
    tracks["iris_r.sy"] = t_([(0, 1), (0.15, 0.22), (0.85, 0.25), (1, 1)], "out")
    return _action("emote_laugh", 2.4, tracks, priority=EMOTE, tag="laugh")


def emote_dizzy():
    """头晕：头绕圈"""
    n = 24
    tr = {
        "head.rot": Track([(i / n, 16 * math.sin(2 * math.pi * i / n)) for i in range(n + 1)], "linear"),
        "head.tx": Track([(i / n, 7 * math.cos(2 * math.pi * i / n)) for i in range(n + 1)], "linear"),
        "head.ty": Track([(i / n, -4 + 7 * math.sin(2 * math.pi * i / n)) for i in range(n + 1)], "linear"),
        "hat.rot": Track([(i / n, 13 * math.sin(2 * math.pi * i / n - 0.5)) for i in range(n + 1)], "linear"),
        "neck.rot": Track([(i / n, 5 * math.sin(2 * math.pi * i / n)) for i in range(n + 1)], "linear"),
        "torso.rot": Track([(i / n, 3.4 * math.cos(2 * math.pi * i / n)) for i in range(n + 1)], "linear"),
        "root.tx": Track([(i / n, 5 * math.cos(2 * math.pi * i / n - 0.4)) for i in range(n + 1)], "linear"),
    }
    tr["eye_l.sy"] = t_([(0, 1), (0.08, 0.45), (0.92, 0.45), (1, 1)], "out")
    tr["eye_r.sy"] = t_([(0, 1), (0.08, 0.45), (0.92, 0.45), (1, 1)], "out")
    tr["iris_l.sy"] = t_([(0, 1), (0.08, 0.45), (0.92, 0.45), (1, 1)], "out")
    tr["iris_r.sy"] = t_([(0, 1), (0.08, 0.45), (0.92, 0.45), (1, 1)], "out")
    return _action("emote_dizzy", 3.0, tr, priority=EMOTE, tag="dizzy")


def emote_sleepy():
    """犯困：头一点一点往下掉，再惊醒"""
    return _action("emote_sleepy", 4.0, {
        "head.rot": t_([(0, 0), (0.18, 9), (0.34, 20), (0.42, 20),
                        (0.54, 4), (0.66, 15), (0.74, 15), (0.88, 0), (1, 0)], "inout"),
        "neck.rot": t_([(0, 0), (0.34, 7), (0.42, 7), (0.6, 2), (0.74, 6), (0.9, 0), (1, 0)], "inout"),
        "head.ty": t_([(0, 0), (0.34, 9), (0.42, 9), (0.54, 1), (0.74, 7), (0.9, 0), (1, 0)], "inout"),
        "torso.rot": t_([(0, 0), (0.34, 4), (0.42, 4), (0.6, 0), (0.74, 3), (0.9, 0), (1, 0)], "inout"),
        "hat.ty": t_([(0, 0), (0.34, 6), (0.5, -3), (0.74, 5), (0.9, 0), (1, 0)], "inout"),
        "eye_l.sy": t_([(0, 1), (0.3, 0.15), (0.48, 1.05), (0.72, 0.15), (0.9, 1), (1, 1)], "inout"),
        "eye_r.sy": t_([(0, 1), (0.3, 0.15), (0.48, 1.05), (0.72, 0.15), (0.9, 1), (1, 1)], "inout"),
        "iris_l.sy": t_([(0, 1), (0.3, 0.15), (0.48, 1.05), (0.72, 0.15), (0.9, 1), (1, 1)], "inout"),
        "iris_r.sy": t_([(0, 1), (0.3, 0.15), (0.48, 1.05), (0.72, 0.15), (0.9, 1), (1, 1)], "inout"),
    }, priority=EMOTE, tag="sleepy")


def emote_yawn():
    """打哈欠：仰头、眯眼、伸懒腰"""
    return _action("emote_yawn", 2.6, {
        "head.rot": t_([(0, 0), (0.2, -14), (0.6, -12), (1, 0)], "out"),
        "neck.rot": t_([(0, 0), (0.2, -5), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.2, -6), (1, 0)], "out"),
        "mouth.sy": t_([(0, 1), (0.25, 1.7), (0.6, 1.6), (1, 1)], "out"),
        "mouth.ty": t_([(0, 0), (0.25, 3), (0.6, 2.6), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.22, 0.16), (0.62, 0.2), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.22, 0.16), (0.62, 0.2), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.22, 0.16), (0.62, 0.2), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.22, 0.16), (0.62, 0.2), (1, 1)], "out"),
        "arm_l.rot": t_([(0, 0), (0.25, 62), (0.7, 58), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.25, -62), (0.7, -58), (1, 0)], "out"),
        "arm_l.ty": t_([(0, 0), (0.25, -12), (1, 0)], "out"),
        "arm_r.ty": t_([(0, 0), (0.25, -12), (1, 0)], "out"),
        "torso.sy": t_([(0, 1), (0.3, 1.022), (0.75, 1.018), (1, 1)], "out"),
    }, priority=EMOTE, tag="yawn")


# ================================================================ 身体姿态
def bow():
    """鞠躬。

    正面视角下**不能用躯干旋转**表现鞠躬——绕 y=0.62 转 26°，
    头会横向甩出 0.16H，看起来像"侧倒"而不是弯腰，还会顶穿画布。
    改走纵向压缩：root 压一点(全身矮下去、脚底不动) + torso 再压一点
    (上半身尤其头部往前塌) + 头低、眼往下看。
    """
    return _action("bow", 1.8, {
        "root.sy": t_([(0, 1), (0.28, 0.94), (0.62, 0.945), (1, 1)], "inout"),
        "torso.sy": t_([(0, 1), (0.28, 0.92), (0.62, 0.925), (1, 1)], "inout"),
        "torso.ty": t_([(0, 0), (0.28, 3), (1, 0)], "inout"),
        "head.rot": t_([(0, 0), (0.3, 14), (0.64, 13), (1, 0)], "inout"),
        "head.ty": t_([(0, 0), (0.3, 7), (0.64, 6.5), (1, 0)], "inout"),
        "neck.rot": t_([(0, 0), (0.3, 5), (1, 0)], "inout"),
        "hat.ty": t_([(0, 0), (0.32, 9), (0.66, 8), (1, 0)], "inout"),
        "hat.rot": t_([(0, 0), (0.32, 7), (0.66, 6), (1, 0)], "inout"),
        "arm_l.rot": t_([(0, 0), (0.3, 7), (0.64, 6), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.3, -7), (0.64, -6), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.3, 0.3), (0.68, 0.34), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.3, 0.3), (0.68, 0.34), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.3, 0.3), (0.68, 0.34), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.3, 0.3), (0.68, 0.34), (1, 1)], "out"),
        "iris_l.ty": t_([(0, 0), (0.32, 4.5), (1, 0)], "out"),
        "iris_r.ty": t_([(0, 0), (0.32, 4.5), (1, 0)], "out"),
    }, priority=EMOTE, tag="bow")


def stretch():
    """伸懒腰"""
    return _action("stretch", 2.4, {
        "torso.sy": t_([(0, 1), (0.3, 1.05), (0.7, 1.045), (1, 1)], "out"),
        "torso.rot": t_([(0, 0), (0.3, -5), (0.7, -4), (1, 0)], "out"),
        "root.ty": t_([(0, 0), (0.32, -8), (0.7, -7), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.3, -12), (0.7, -10), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.3, -7), (1, 0)], "out"),
        "arm_l.rot": t_([(0, 0), (0.28, 92), (0.72, 88), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.28, -92), (0.72, -88), (1, 0)], "out"),
        "arm_l.ty": t_([(0, 0), (0.28, -10), (1, 0)], "out"),
        "arm_r.ty": t_([(0, 0), (0.28, -10), (1, 0)], "out"),
        "hat.ty": t_([(0, 0), (0.34, -9), (0.75, -6), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.3, 0.18), (0.72, 0.22), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.3, 0.18), (0.72, 0.22), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.3, 0.18), (0.72, 0.22), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.3, 0.18), (0.72, 0.22), (1, 1)], "out"),
    }, priority=EMOTE, tag="stretch")


def hop():
    """原地跳一下"""
    return _action("hop", 1.0, {
        "root.ty": t_([(0, 0), (0.14, 6), (0.24, -34), (0.44, -40),
                       (0.68, 4), (0.8, 0), (0.9, -3), (1, 0)], "out"),
        "root.sy": t_([(0, 1), (0.14, 0.93), (0.3, 1.05), (0.55, 1.0),
                       (0.72, 0.94), (0.85, 1.0), (1, 1)], "out"),
        "torso.sy": t_([(0, 1), (0.14, 0.94), (0.32, 1.02), (0.72, 0.96), (1, 1)], "out"),
        "arm_l.rot": t_([(0, 0), (0.16, 40), (0.5, 26), (0.75, 12), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.16, -40), (0.5, -26), (0.75, -12), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.2, -6), (0.5, 3), (0.75, -2), (1, 0)], "out"),
        "hat.ty": t_([(0, 0), (0.3, -10), (0.62, 3), (0.8, -3), (1, 0)], "out"),
        "foot_l.rot": t_([(0, 0), (0.24, 6), (0.6, -5), (1, 0)], "out"),
        "foot_r.rot": t_([(0, 0), (0.24, -6), (0.6, 5), (1, 0)], "out"),
    }, priority=EMOTE, tag="hop")


def jump_joy():
    """开心地连续跳"""
    n = 12
    tr = {
        "root.ty": Track([(i / n, -30 * abs(math.sin(math.pi * 2 * i / n))) for i in range(n + 1)], "inout"),
        "root.sy": Track([(i / n, 1.0 + 0.05 * math.sin(math.pi * 2 * i / n + 1.2)) for i in range(n + 1)], "inout"),
        "torso.sy": Track([(i / n, 1.0 - 0.035 * abs(math.sin(math.pi * 2 * i / n))) for i in range(n + 1)], "inout"),
        "arm_l.rot": Track([(i / n, 34 * abs(math.sin(math.pi * 2 * i / n))) for i in range(n + 1)], "inout"),
        "arm_r.rot": Track([(i / n, -34 * abs(math.sin(math.pi * 2 * i / n))) for i in range(n + 1)], "inout"),
        "hat.ty": Track([(i / n, -9 * abs(math.sin(math.pi * 2 * i / n + 0.6))) for i in range(n + 1)], "inout"),
        "head.rot": Track([(i / n, -5 * math.sin(math.pi * 2 * i / n)) for i in range(n + 1)], "inout"),
    }
    for s in ("l", "r"):
        tr["eye_%s.sy" % s] = t_([(0, 1), (0.1, 0.28), (0.9, 0.3), (1, 1)], "out")
        tr["iris_%s.sy" % s] = t_([(0, 1), (0.1, 0.28), (0.9, 0.3), (1, 1)], "out")
    return _action("jump_joy", 2.2, tr, priority=EMOTE, tag="jump")


def jump_video(count=None, fps=None):
    """蹦跳（AI 视频帧序列版，混合路线）。

    骨骼版 `jump_joy` 只能做 `root.ty` 上下平移 + 手臂旋转 —— 脚不离地、
    身体不形变、手臂还是"脱开的桨"，所以看着像"整张图在上下弹"。
    这个版本走 `rig/seq/hop/` 的整帧序列：真离地（实测脚底从 1211 升到
    1051，约身高的 24%）、落地压扁回弹、围巾和帽子带惯性滞后，是两下小跳
    后回到静息。

    素材链：`assets/gen/jump_green.png`（纯绿底立绘，头顶留 68% 余量）
    → 图生视频 → `assets/gen/jump2/raw/` 抽帧
    → `vid_to_seq.py --mode chroma --auto-bg --fit-frame 1` → `seq_clean.py`。
    首尾与骨骼待机做交叉淡化（FrameSeq.FADE）。
    """
    fps = sequence_fps("hop", 24.0) if fps is None else fps
    return FrameSeq("hop", count=count or seq_frame_count("hop") or 1,
                    fps=fps, loop=False,
                    priority=EMOTE, tag="jump")


def squat():
    """蹲下（保持）"""
    return _action("squat", 0.8, {
        "root.sy": t_([(0, 1), (0.7, 0.72), (1, 0.73)], "out"),
        "root.ty": t_([(0, 0), (0.7, 4), (1, 4)], "out"),
        "torso.sy": t_([(0, 1), (0.7, 1.03), (1, 1.03)], "out"),
        "torso.rot": t_([(0, 0), (0.7, 6), (1, 6)], "out"),
        "head.rot": t_([(0, 0), (0.7, -5), (1, -5)], "out"),
        "arm_l.rot": t_([(0, 0), (0.7, 18), (1, 18)], "out"),
        "arm_r.rot": t_([(0, 0), (0.7, -18), (1, -18)], "out"),
        "eye_l.sy": t_([(0, 1), (0.7, 0.72), (1, 0.72)], "out"),
        "eye_r.sy": t_([(0, 1), (0.7, 0.72), (1, 0.72)], "out"),
        "iris_l.sy": t_([(0, 1), (0.7, 0.72), (1, 0.72)], "out"),
        "iris_r.sy": t_([(0, 1), (0.7, 0.72), (1, 0.72)], "out"),
    }, priority=EMOTE, tag="squat")


def transition_stand():
    """回到站立"""
    return _action("transition_stand", 0.6, {
        "root.sy": t_([(0, 0.73), (1, 1.0)], "out"),
        "root.ty": t_([(0, 4), (1, 0)], "out"),
        "torso.rot": t_([(0, 6), (1, 0)], "out"),
        "torso.sy": t_([(0, 1.03), (1, 1.0)], "out"),
        "head.rot": t_([(0, -5), (1, 0)], "out"),
        "arm_l.rot": t_([(0, 18), (1, 0)], "out"),
        "arm_r.rot": t_([(0, -18), (1, 0)], "out"),
    }, priority=EMOTE, tag="stand")


def lean(direction=1, amp=9):
    """整体侧倾（站稳不稳的样子）"""
    d = direction
    return _action("lean", 1.6, {
        "root.rot": t_([(0, 0), (0.3, amp * d), (0.68, amp * 0.92 * d), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.34, -amp * 0.28 * d), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.34, -amp * 0.35 * d), (1, 0)], "out"),
        "hips.tx": t_([(0, 0), (0.3, -amp * 0.6 * d), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.36, amp * 0.7 * d), (1, 0)], "out"),
        "arm_l.rot": t_([(0, 0), (0.32, 12 * d if d > 0 else 4), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.32, -12 * d if d < 0 else -4), (1, 0)], "out"),
    }, priority=EMOTE, tag="lean")


def turn_body(direction=1):
    """整体转过身一点点（原地转身）。

    正面视角下"转身"没有别的表现手段，只能靠横向收窄。
    但**不能压 root.sx** —— 那会把脚也一起压扁，就是最典型的"整张贴纸缩了一下"。
    压 `torso.sx`：髋以下（脚）不动，上半身（连带头/帽子/手臂，因为是子级）
    一起收窄，读起来才像"上身转过去"。
    root.tx 保留，由引擎的 plant_feet 转成"脚踩地、身子蹭过去"。
    """
    d = direction
    return _action("turn_body", 2.0, {
        "torso.sx": t_([(0, 1.0), (0.3, 0.86), (0.7, 0.88), (1, 1.0)], "inout"),
        "root.tx": t_([(0, 0), (0.3, 12 * d), (0.7, 11 * d), (1, 0)], "inout"),
        "torso.rot": t_([(0, 0), (0.3, 6 * d), (0.7, 5 * d), (1, 0)], "inout"),
        "head.rot": t_([(0, 0), (0.34, 10 * d), (0.72, 9 * d), (1, 0)], "inout"),
        "hat.rot": t_([(0, 0), (0.38, 8 * d), (0.76, 7 * d), (1, 0)], "inout"),
    }, priority=EMOTE, tag="turn")


def wobble():
    """摇摇晃晃站不稳"""
    n = 14
    tr = {
        "root.rot": Track([(i / n, 5.5 * math.sin(2 * math.pi * 1.6 * i / n) *
                             (1 - i / (2.0 * n))) for i in range(n + 1)], "inout"),
        "torso.rot": Track([(i / n, -2.5 * math.sin(2 * math.pi * 1.6 * i / n)) for i in range(n + 1)], "inout"),
        "hips.tx": Track([(i / n, -3.0 * math.sin(2 * math.pi * 1.6 * i / n)) for i in range(n + 1)], "inout"),
        "hat.rot": Track([(i / n, 4.5 * math.sin(2 * math.pi * 1.6 * i / n - 0.6)) for i in range(n + 1)], "inout"),
        "head.rot": Track([(i / n, -3.5 * math.sin(2 * math.pi * 1.6 * i / n - 0.3)) for i in range(n + 1)], "inout"),
        "arm_l.rot": Track([(i / n, 16 * abs(math.sin(2 * math.pi * 1.6 * i / n))) for i in range(n + 1)], "inout"),
        "arm_r.rot": Track([(i / n, -16 * abs(math.sin(2 * math.pi * 1.6 * i / n))) for i in range(n + 1)], "inout"),
    }
    return _action("wobble", 1.8, tr, priority=EMOTE, tag="wobble")


# ================================================================ 拖拽 / 落地
def drag_lifted():
    """被拎起来（循环）：手脚往下垂，身子轻微摆"""
    n = 16
    tr = {
        "arm_l.rot": Track([(i / n, 30 + 7 * math.sin(2 * math.pi * i / n)) for i in range(n + 1)], "inout"),
        "arm_r.rot": Track([(i / n, -30 - 7 * math.sin(2 * math.pi * i / n)) for i in range(n + 1)], "inout"),
        "arm_l.ty": t_([(0, -8), (1, -8)]),
        "arm_r.ty": t_([(0, -8), (1, -8)]),
        "torso.rot": Track([(i / n, 5.0 * math.sin(2 * math.pi * i / n)) for i in range(n + 1)], "inout"),
        "hips.tx": Track([(i / n, 4.5 * math.sin(2 * math.pi * i / n - 0.5)) for i in range(n + 1)], "inout"),
        "hips.rot": Track([(i / n, -4.0 * math.sin(2 * math.pi * i / n - 0.5)) for i in range(n + 1)], "inout"),
        "head.rot": Track([(i / n, -4.0 * math.sin(2 * math.pi * i / n - 0.9)) for i in range(n + 1)], "inout"),
        "hat.rot": Track([(i / n, -5.0 * math.sin(2 * math.pi * i / n - 1.1)) for i in range(n + 1)], "inout"),
        "hat.ty": t_([(0, -7), (1, -7)]),
        "eye_l.sy": t_([(0, 1.18), (1, 1.18)], "out"),
        "eye_r.sy": t_([(0, 1.18), (1, 1.18)], "out"),
        "eye_l.sx": t_([(0, 1.08), (1, 1.08)], "out"),
        "eye_r.sx": t_([(0, 1.08), (1, 1.08)], "out"),
        "iris_l.sy": t_([(0, 1.18), (1, 1.18)], "out"),
        "iris_r.sy": t_([(0, 1.18), (1, 1.18)], "out"),
        "iris_l.sx": t_([(0, 1.08), (1, 1.08)], "out"),
        "iris_r.sx": t_([(0, 1.08), (1, 1.08)], "out"),
    }
    return _action("drag_lifted", 1.6, tr, loop=True, priority=DRAG, tag="drag")


def drag_edge_peek():
    """被拎到屏幕边上（循环）：扒着边往下看"""
    n = 16
    tr = {k: Track([(i / n, v + a * math.sin(2 * math.pi * i / n)) for i in range(n + 1)], "inout")
          for k, v, a in [
              ("arm_l.rot", 42, 6), ("arm_r.rot", -42, 6),
              ("torso.rot", 3, 3), ("head.rot", 8, 4),
              ("head.ty", 5, 2), ("hat.rot", 7, 4),
          ]}
    tr["eye_l.sy"] = t_([(0, 0.9), (1, 0.9)], "out")
    tr["eye_r.sy"] = t_([(0, 0.9), (1, 0.9)], "out")
    tr["iris_l.sy"] = t_([(0, 0.9), (1, 0.9)], "out")
    tr["iris_r.sy"] = t_([(0, 0.9), (1, 0.9)], "out")
    return _action("drag_edge_peek", 1.8, tr, loop=True, priority=DRAG, tag="drag")


def drop_land():
    """落地：被压扁一下再弹回来"""
    return _action("drop_land", 1.1, {
        "root.sy": t_([(0, 1.12), (0.16, 0.86), (0.36, 1.04), (0.56, 0.98), (0.78, 1.0), (1, 1.0)], "out"),
        "torso.sy": t_([(0, 1.0), (0.16, 1.04), (0.4, 0.985), (1, 1.0)], "out"),
        "root.ty": t_([(0, -12), (0.16, 4), (0.4, -2), (0.7, 0), (1, 0)], "out"),
        "head.rot": t_([(0, -8), (0.2, 8), (0.5, -3), (0.8, 1), (1, 0)], "out"),
        "hat.ty": t_([(0, -10), (0.2, 6), (0.5, -3), (0.8, 1), (1, 0)], "out"),
        "arm_l.rot": t_([(0, 44), (0.2, 6), (0.5, 14), (1, 0)], "out"),
        "arm_r.rot": t_([(0, -44), (0.2, -6), (0.5, -14), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1.2), (0.2, 0.3), (0.5, 0.95), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1.2), (0.2, 0.3), (0.5, 0.95), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1.2), (0.2, 0.3), (0.5, 0.95), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1.2), (0.2, 0.3), (0.5, 0.95), (1, 1)], "out"),
    }, priority=DRAG, tag="drop")


# ================================================================ 点击交互
def click_head_pat():
    """被摸头"""
    return _action("click_head_pat", 2.2, {
        "head.rot": t_([(0, 0), (0.2, 7), (0.45, 5), (0.7, 6), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.18, 8), (0.42, 2), (0.66, 6), (1, 0)], "out"),
        "neck.rot": t_([(0, 0), (0.2, 3), (1, 0)], "out"),
        "hat.ty": t_([(0, 0), (0.15, 7), (0.35, -3), (0.6, 4), (1, 0)], "out"),
        "torso.sy": t_([(0, 1), (0.2, 0.99), (0.6, 1.0), (1, 1)], "out"),
        "eye_l.sy": t_([(0, 1), (0.2, 0.2), (0.7, 0.24), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.2, 0.2), (0.7, 0.24), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.2, 0.2), (0.7, 0.24), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.2, 0.2), (0.7, 0.24), (1, 1)], "out"),
    }, priority=CLICK, tag="pat")


def click_head_shy():
    return _action("click_head_shy", 2.2, {
        "head.rot": t_([(0, 0), (0.2, 16), (0.7, 14), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.2, 7), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.25, -5), (0.72, -4), (1, 0)], "out"),
        "torso.sy": t_([(0, 1), (0.25, 0.975), (1, 1)], "out"),
        "hat.rot": t_([(0, 0), (0.25, 12), (0.75, 11), (1, 0)], "out"),
        "arm_l.rot": t_([(0, 0), (0.25, -16), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.25, 16), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.25, 0.68), (0.75, 0.72), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.25, 0.68), (0.75, 0.72), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.25, 0.68), (0.75, 0.72), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.25, 0.68), (0.75, 0.72), (1, 1)], "out"),
    }, priority=CLICK, tag="shy")


def click_head_tsundere():
    return _action("click_head_tsundere", 2.0, {
        "head.rot": t_([(0, 0), (0.12, -9), (0.45, -8), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.15, 4), (0.5, 4), (1, 0)], "out"),
        "arm_l.rot": t_([(0, 0), (0.18, 20), (0.55, 18), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.2, -8), (0.55, -7), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.15, 0.55), (0.6, 0.6), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.15, 0.55), (0.6, 0.6), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.15, 0.55), (0.6, 0.6), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.15, 0.55), (0.6, 0.6), (1, 1)], "out"),
    }, priority=CLICK, tag="tsun")


def click_head_happy():
    return _action("click_head_happy", 1.8, {
        "head.rot": t_([(0, 0), (0.2, 6), (0.5, 3), (0.8, 5), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.2, -4), (0.6, -2), (1, 0)], "out"),
        "root.ty": t_([(0, 0), (0.25, -9), (0.6, 0), (1, 0)], "out"),
        "hat.ty": t_([(0, 0), (0.28, -6), (0.65, 1), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.25, 0.16), (0.7, 0.2), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.25, 0.16), (0.7, 0.2), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.25, 0.16), (0.7, 0.2), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.25, 0.16), (0.7, 0.2), (1, 1)], "out"),
    }, priority=CLICK, tag="happy")


def click_cheek_puff():
    """戳脸颊 → 鼓腮"""
    return _action("click_cheek_puff", 2.0, {
        "head.rot": t_([(0, 0), (0.15, 9), (0.55, 8), (1, 0)], "out"),
        "head.sx": t_([(0, 1), (0.2, 1.06), (0.6, 1.05), (1, 1)], "out"),
        "torso.sy": t_([(0, 1), (0.2, 0.975), (1, 1)], "out"),
        "arm_l.rot": t_([(0, 0), (0.2, 14), (0.6, 12), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.2, -14), (0.6, -12), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.2, 0.62), (0.65, 0.66), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.2, 0.62), (0.65, 0.66), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.2, 0.62), (0.65, 0.66), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.2, 0.62), (0.65, 0.66), (1, 1)], "out"),
    }, priority=CLICK, tag="cheek")


def click_cheek_startle():
    return _action("click_cheek_startle", 1.6, {
        "root.ty": t_([(0, 0), (0.1, -13), (0.4, -4), (0.75, 0), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.12, -7), (0.45, -3), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.12, -11), (0.45, -6), (1, 0)], "out"),
        "hat.ty": t_([(0, 0), (0.14, -11), (0.5, -2), (1, 0)], "out"),
        "arm_l.rot": t_([(0, 0), (0.14, 40), (0.55, 32), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.14, -40), (0.55, -32), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.12, 1.3), (0.6, 1.2), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.12, 1.3), (0.6, 1.2), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.12, 1.3), (0.6, 1.2), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.12, 1.3), (0.6, 1.2), (1, 1)], "out"),
    }, priority=CLICK, tag="startle")


def click_cheek_swat():
    """戳脸 → 挥手拍开"""
    return _action("click_cheek_swat", 1.7, {
        "arm_r.rot": t_([(0, 0), (0.15, -30), (0.35, -52), (0.55, -20), (0.75, -38), (1, 0)], "out"),
        "arm_r.ty": t_([(0, 0), (0.3, -12), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.2, -7), (0.6, -6), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.2, -3), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.22, -6), (1, 0)], "out"),
    }, priority=CLICK, tag="swat")


def click_cheek_smirk():
    return _action("click_cheek_smirk", 2.0, {
        "head.rot": t_([(0, 0), (0.25, 8), (0.7, 7), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.28, -3), (0.72, -2.5), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.3, 0.55), (0.55, 1.0), (0.75, 0.6), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.3, 0.55), (0.55, 1.0), (0.75, 0.6), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.3, 0.55), (0.55, 1.0), (0.75, 0.6), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.3, 0.55), (0.55, 1.0), (0.75, 0.6), (1, 1)], "out"),
        "hat.rot": t_([(0, 0), (0.3, 6), (1, 0)], "out"),
    }, priority=CLICK, tag="smirk")


def click_body_hop():
    return hop()


def click_body_spin():
    """原地转一圈（用横向压缩模拟）"""
    return _action("click_body_spin", 2.2, {
        "root.sx": t_([(0, 1.0), (0.15, 0.72), (0.35, 0.30), (0.5, 0.22),
                       (0.65, 0.30), (0.85, 0.72), (1, 1.0)], "inout"),
        "root.sy": t_([(0, 1), (0.3, 1.04), (0.5, 1.05), (0.7, 1.03), (1, 1)], "out"),
        "root.ty": t_([(0, 0), (0.3, -6), (0.5, -7), (0.7, -5), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.2, 6), (0.5, 0), (0.8, -6), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.2, 6), (0.5, 0), (0.8, -6), (1, 0)], "out"),
        "arm_l.rot": t_([(0, 0), (0.25, 22), (0.6, 16), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.25, -22), (0.6, -16), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.3, 0.45), (0.75, 0.5), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.3, 0.45), (0.75, 0.5), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.3, 0.45), (0.75, 0.5), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.3, 0.45), (0.75, 0.5), (1, 1)], "out"),
    }, priority=CLICK, tag="spin")


def click_body_bow():
    return bow()


def click_body_hug():
    """被戳 → 张开手要抱抱"""
    return _action("click_body_hug", 1.9, {
        "arm_l.rot": t_([(0, 0), (0.22, 54), (0.66, 50), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.22, -54), (0.66, -50), (1, 0)], "out"),
        "arm_l.ty": t_([(0, 0), (0.22, -8), (1, 0)], "out"),
        "arm_r.ty": t_([(0, 0), (0.22, -8), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.25, -4), (0.7, -3), (1, 0)], "out"),
        "torso.sy": t_([(0, 1), (0.25, 1.012), (0.7, 1.008), (1, 1)], "out"),
        "eye_l.sy": t_([(0, 1), (0.25, 0.2), (0.72, 0.24), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.25, 0.2), (0.72, 0.24), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.25, 0.2), (0.72, 0.24), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.25, 0.2), (0.72, 0.24), (1, 1)], "out"),
    }, priority=CLICK, tag="hug")


def rapid_panic():
    """连点 → 惊慌乱摆"""
    n = 18
    tr = {
        "root.rot": Track([(i / n, 6.5 * math.sin(2 * math.pi * 3.0 * i / n)) for i in range(n + 1)], "linear"),
        "root.tx": Track([(i / n, 7 * math.sin(2 * math.pi * 3.0 * i / n + 0.5)) for i in range(n + 1)], "linear"),
        "torso.rot": Track([(i / n, -5 * math.sin(2 * math.pi * 3.0 * i / n)) for i in range(n + 1)], "linear"),
        # 摆幅 46±16（峰值 62°）会让右侧鳍尖正好顶到画布右缘
        # （实测余量只剩 1px；画布留白 0.155H 是按 78° 定的，
        #   但这里还要叠 torso.rot 与 root.rot，合成角更靠外）。
        # 收到 43±14（峰值 57°）后余量正常，肉眼看不出差别。
        "arm_l.rot": Track([(i / n, 43 + 14 * math.sin(2 * math.pi * 3.0 * i / n)) for i in range(n + 1)], "linear"),
        "arm_r.rot": Track([(i / n, -43 - 14 * math.sin(2 * math.pi * 3.0 * i / n)) for i in range(n + 1)], "linear"),
        "head.rot": Track([(i / n, -9 * math.sin(2 * math.pi * 3.0 * i / n - 0.6)) for i in range(n + 1)], "linear"),
        "hat.rot": Track([(i / n, -11 * math.sin(2 * math.pi * 3.0 * i / n - 0.9)) for i in range(n + 1)], "linear"),
        "hat.ty": Track([(i / n, -6 * abs(math.sin(2 * math.pi * 3.0 * i / n))) for i in range(n + 1)], "linear"),
        "torso.ty": Track([(i / n, -5 * abs(math.sin(2 * math.pi * 3.0 * i / n))) for i in range(n + 1)], "linear"),
        "eye_l.sy": t_([(0, 1.25), (0.85, 1.2), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1.25), (0.85, 1.2), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1.25), (0.85, 1.2), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1.25), (0.85, 1.2), (1, 1)], "out"),
    }
    return _action("rapid_panic", 2.2, tr, priority=CLICK, tag="rapid")


def rapid_angry():
    n = 16
    tr = {
        "torso.rot": Track([(i / n, (4.2 if i % 2 else -4.2) * (1 - i / (2.0 * n))) for i in range(n + 1)], "linear"),
        "hips.tx": Track([(i / n, (3.4 if i % 2 else -3.4) * (1 - i / (2.0 * n))) for i in range(n + 1)], "linear"),
        "head.rot": t_([(0, 0), (0.15, 10), (0.85, 9), (1, 0)], "out"),
        "arm_l.rot": t_([(0, 0), (0.15, 24), (0.85, 22), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.15, -24), (0.85, -22), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.15, 0.68), (0.85, 0.7), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.15, 0.68), (0.85, 0.7), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.15, 0.68), (0.85, 0.7), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.15, 0.68), (0.85, 0.7), (1, 1)], "out"),
    }
    return _action("rapid_angry", 2.0, tr, priority=CLICK, tag="rapid")


def rapid_dizzy():
    return emote_dizzy()


def rapid_flee():
    """跑掉（原地快速小跑）"""
    n = 18
    tr = {
        "root.tx": Track([(i / n, 14 * math.sin(2 * math.pi * 2.4 * i / n)) for i in range(n + 1)], "linear"),
        "root.ty": Track([(i / n, -6 * abs(math.sin(2 * math.pi * 4.0 * i / n))) for i in range(n + 1)], "linear"),
        "torso.rot": Track([(i / n, 7 * math.sin(2 * math.pi * 2.4 * i / n)) for i in range(n + 1)], "linear"),
        "arm_l.rot": Track([(i / n, 34 * math.sin(2 * math.pi * 4.0 * i / n)) for i in range(n + 1)], "linear"),
        "arm_r.rot": Track([(i / n, -34 * math.sin(2 * math.pi * 4.0 * i / n + 0.5)) for i in range(n + 1)], "linear"),
        "foot_l.rot": Track([(i / n, 16 * math.sin(2 * math.pi * 4.0 * i / n)) for i in range(n + 1)], "linear"),
        "foot_r.rot": Track([(i / n, -16 * math.sin(2 * math.pi * 4.0 * i / n)) for i in range(n + 1)], "linear"),
        "hat.ty": Track([(i / n, -7 * abs(math.sin(2 * math.pi * 4.0 * i / n + 0.4))) for i in range(n + 1)], "linear"),
        "eye_l.sy": t_([(0, 1.2), (0.8, 1.15), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1.2), (0.8, 1.15), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1.2), (0.8, 1.15), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1.2), (0.8, 1.15), (1, 1)], "out"),
    }
    return _action("rapid_flee", 2.4, tr, priority=CLICK, tag="rapid")


# ================================================================ 悬停 / 自主
def hover_lean():
    """光标靠近 → 微微前倾看你"""
    return _action("hover_lean", 1.6, {
        "torso.rot": t_([(0, 0), (0.3, 5), (0.7, 4.5), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.3, -3), (0.7, -2.5), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.3, -3), (1, 0)], "out"),
        "root.ty": t_([(0, 0), (0.3, -2), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.3, 1.06), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.3, 1.06), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.3, 1.06), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.3, 1.06), (1, 1)], "out"),
    }, priority=AUTO, tag="hover")


def hover_wave():
    return wave_loop()


def hover_shy():
    return emote_shy()


def auto_dance():
    """跳舞：整体左右摇摆 + 手脚跟拍"""
    n = 24
    tr = {
        "root.rot": Track([(i / n, 7.5 * math.sin(2 * math.pi * 1.5 * i / n)) for i in range(n + 1)], "inout"),
        "root.ty": Track([(i / n, -7 * abs(math.sin(2 * math.pi * 3.0 * i / n))) for i in range(n + 1)], "inout"),
        "hips.tx": Track([(i / n, -8 * math.sin(2 * math.pi * 1.5 * i / n)) for i in range(n + 1)], "inout"),
        "torso.rot": Track([(i / n, -6 * math.sin(2 * math.pi * 1.5 * i / n)) for i in range(n + 1)], "inout"),
        "head.rot": Track([(i / n, -7 * math.sin(2 * math.pi * 1.5 * i / n - 0.5)) for i in range(n + 1)], "inout"),
        "head.ty": Track([(i / n, -4 * abs(math.sin(2 * math.pi * 3.0 * i / n + 0.3))) for i in range(n + 1)], "inout"),
        "hat.rot": Track([(i / n, -8 * math.sin(2 * math.pi * 1.5 * i / n - 0.8)) for i in range(n + 1)], "inout"),
        "hat.ty": Track([(i / n, -8 * abs(math.sin(2 * math.pi * 3.0 * i / n + 0.6))) for i in range(n + 1)], "inout"),
        "arm_l.rot": Track([(i / n, 38 + 30 * math.sin(2 * math.pi * 3.0 * i / n)) for i in range(n + 1)], "inout"),
        "arm_r.rot": Track([(i / n, -38 - 30 * math.sin(2 * math.pi * 3.0 * i / n + 0.4)) for i in range(n + 1)], "inout"),
        "arm_l.ty": Track([(i / n, -8 - 6 * abs(math.sin(2 * math.pi * 3.0 * i / n))) for i in range(n + 1)], "inout"),
        "arm_r.ty": Track([(i / n, -8 - 6 * abs(math.sin(2 * math.pi * 3.0 * i / n + 0.4))) for i in range(n + 1)], "inout"),
        "foot_l.rot": Track([(i / n, 10 * math.sin(2 * math.pi * 3.0 * i / n)) for i in range(n + 1)], "inout"),
        "foot_r.rot": Track([(i / n, -10 * math.sin(2 * math.pi * 3.0 * i / n + 0.4)) for i in range(n + 1)], "inout"),
        "scarf.rot": Track([(i / n, 5 * math.sin(2 * math.pi * 1.5 * i / n - 1.0)) for i in range(n + 1)], "inout"),
    }
    for s in ("l", "r"):
        tr["eye_%s.sy" % s] = t_([(0, 1), (0.12, 0.3), (0.88, 0.32), (1, 1)], "out")
        tr["iris_%s.sy" % s] = t_([(0, 1), (0.12, 0.3), (0.88, 0.32), (1, 1)], "out")
    return _action("auto_dance", 3.2, tr, loop=True, priority=AUTO, tag="dance")


def auto_walk_bob():
    """原地走路（配合窗口位移）"""
    n = 16
    tr = {
        "root.ty": Track([(i / n, -5 * abs(math.sin(2 * math.pi * 2.0 * i / n))) for i in range(n + 1)], "linear"),
        "hips.tx": Track([(i / n, 5 * math.sin(2 * math.pi * 2.0 * i / n)) for i in range(n + 1)], "linear"),
        "torso.rot": Track([(i / n, -3.5 * math.sin(2 * math.pi * 2.0 * i / n)) for i in range(n + 1)], "linear"),
        "arm_l.rot": Track([(i / n, 26 * math.sin(2 * math.pi * 2.0 * i / n)) for i in range(n + 1)], "linear"),
        "arm_r.rot": Track([(i / n, -26 * math.sin(2 * math.pi * 2.0 * i / n)) for i in range(n + 1)], "linear"),
        "foot_l.rot": Track([(i / n, 15 * math.sin(2 * math.pi * 2.0 * i / n)) for i in range(n + 1)], "linear"),
        "foot_r.rot": Track([(i / n, -15 * math.sin(2 * math.pi * 2.0 * i / n)) for i in range(n + 1)], "linear"),
        "head.rot": Track([(i / n, -2.5 * math.sin(2 * math.pi * 2.0 * i / n - 0.5)) for i in range(n + 1)], "linear"),
        "hat.ty": Track([(i / n, -5 * abs(math.sin(2 * math.pi * 2.0 * i / n + 0.5))) for i in range(n + 1)], "linear"),
    }
    return _action("auto_walk_bob", 2.0, tr, loop=True, priority=AUTO, tag="walk")


def auto_sit():
    """坐下（保持姿态 + 轻轻晃腿）"""
    n = 16
    tr = {
        "root.sy": t_([(0, 1), (0.6, 0.74), (1, 0.74)], "out"),
        "root.ty": t_([(0, 0), (0.6, 6), (1, 6)], "out"),
        "torso.sy": t_([(0, 1), (0.6, 1.02), (1, 1.02)], "out"),
        "torso.rot": Track([(i / n, 2.4 * math.sin(2 * math.pi * i / n)) for i in range(n + 1)], "inout"),
        "head.rot": Track([(i / n, -2.0 * math.sin(2 * math.pi * i / n - 0.5)) for i in range(n + 1)], "inout"),
        "arm_l.rot": t_([(0, 0), (0.6, 16), (1, 16)], "out"),
        "arm_r.rot": t_([(0, 0), (0.6, -16), (1, -16)], "out"),
        "foot_l.rot": Track([(i / n, 6 + 7 * math.sin(2 * math.pi * 1.5 * i / n)) for i in range(n + 1)], "inout"),
        "foot_r.rot": Track([(i / n, -6 - 7 * math.sin(2 * math.pi * 1.5 * i / n + 0.6)) for i in range(n + 1)], "inout"),
        "eye_l.sy": t_([(0, 1), (0.6, 0.86), (1, 0.86)], "out"),
        "eye_r.sy": t_([(0, 1), (0.6, 0.86), (1, 0.86)], "out"),
        "iris_l.sy": t_([(0, 1), (0.6, 0.86), (1, 0.86)], "out"),
        "iris_r.sy": t_([(0, 1), (0.6, 0.86), (1, 0.86)], "out"),
    }
    return _action("auto_sit", 3.4, tr, loop=True, priority=AUTO, tag="sit")


def sit_video(fps=None):
    """坐下（AI 整帧序列版）。

    `snap=True` 是必须的：这份素材是从 121 帧的 5 秒视频里每 4 帧挑 1 张出来的
    稀疏关键帧，帧间隔 160 ms。不 snap 的话 `Rig.render` 会在相邻两帧之间线性
    插值，坐下去那一下就成了"两个姿势互相溶解"，正是要避免的视频感。

    `fps=6.2` = 31 帧 / 原片 5.0 秒，保持真实节奏；改成 8 会把整条压到 3.9 秒。
    """
    fps = sequence_fps("sit_down", 6.2) if fps is None else fps
    return FrameSeq("sit_down", count=seq_frame_count("sit_down") or 1,
                    fps=fps, loop=False, snap=True,
                    priority=EMOTE, tag="sit")


def auto_squat():
    return squat()


def auto_salute():
    """敬礼"""
    return _action("auto_salute", 2.0, {
        "arm_r.rot": t_([(0, 0), (0.25, -62), (0.7, -60), (1, 0)], "out"),
        "arm_r.ty": t_([(0, 0), (0.25, -20), (1, 0)], "out"),
        "arm_r.tx": t_([(0, 0), (0.25, -12), (0.7, -11), (1, 0)], "out"),
        "torso.sy": t_([(0, 1), (0.3, 1.018), (0.72, 1.015), (1, 1)], "out"),
        "torso.rot": t_([(0, 0), (0.3, -2), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.3, -5), (0.72, -4), (1, 0)], "out"),
        "hat.ty": t_([(0, 0), (0.35, -4), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.25, 0.45), (0.72, 0.5), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.25, 0.45), (0.72, 0.5), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.25, 0.45), (0.72, 0.5), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.25, 0.45), (0.72, 0.5), (1, 1)], "out"),
    }, priority=EMOTE, tag="salute")


def auto_show_pose():
    """摆个 pose：叉腰挺胸"""
    return _action("auto_show_pose", 2.4, {
        "arm_l.rot": t_([(0, 0), (0.25, 30), (0.72, 28), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.25, -30), (0.72, -28), (1, 0)], "out"),
        "arm_l.tx": t_([(0, 0), (0.25, 12), (1, 0)], "out"),
        "arm_r.tx": t_([(0, 0), (0.25, -12), (1, 0)], "out"),
        "torso.sy": t_([(0, 1), (0.28, 1.025), (0.75, 1.022), (1, 1)], "out"),
        "root.ty": t_([(0, 0), (0.3, -4), (0.75, -3), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.32, -4), (0.78, -3), (1, 0)], "out"),
        "hat.ty": t_([(0, 0), (0.35, -5), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.3, 0.64), (0.78, 0.7), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.3, 0.64), (0.78, 0.7), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.3, 0.64), (0.78, 0.7), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.3, 0.64), (0.78, 0.7), (1, 1)], "out"),
    }, priority=EMOTE, tag="pose")


def auto_coffee():
    """递咖啡：抬手往前送"""
    return _action("auto_coffee", 2.6, {
        "arm_l.rot": t_([(0, 0), (0.25, 46), (0.66, 42), (1, 0)], "out"),
        "arm_l.ty": t_([(0, 0), (0.25, -16), (0.7, -14), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.28, 4), (0.7, 3.5), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.3, -7), (0.7, -6), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.34, -6), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.3, 0.34), (0.72, 0.38), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.3, 0.34), (0.72, 0.38), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.3, 0.34), (0.72, 0.38), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.3, 0.34), (0.72, 0.38), (1, 1)], "out"),
    }, priority=EMOTE, tag="coffee")


def auto_typing_watch():
    """托腮看你打字"""
    return _action("auto_typing_watch", 3.2, {
        "arm_r.rot": t_([(0, 0), (0.2, -52), (0.8, -50), (1, 0)], "out"),
        "arm_r.ty": t_([(0, 0), (0.2, -22), (1, 0)], "out"),
        "arm_r.tx": t_([(0, 0), (0.2, -10), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.25, 7), (0.55, 6), (0.8, 7), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.25, 4), (1, 0)], "out"),
        "torso.rot": t_([(0, 0), (0.25, -3), (0.8, -2.5), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.28, 6), (0.82, 5), (1, 0)], "out"),
        "eye_l.sy": t_([(0, 1), (0.2, 0.7), (0.62, 0.72), (0.8, 0.78), (1, 1)], "out"),
        "eye_r.sy": t_([(0, 1), (0.2, 0.7), (0.62, 0.72), (0.8, 0.78), (1, 1)], "out"),
        "iris_l.sy": t_([(0, 1), (0.2, 0.7), (0.62, 0.72), (1, 1)], "out"),
        "iris_r.sy": t_([(0, 1), (0.2, 0.7), (0.62, 0.72), (1, 1)], "out"),
    }, priority=AUTO, tag="watch")


def auto_typing_self():
    """她自己敲键盘（构图照 assets/ref/typing_sit.png）

    和 auto_typing_watch 不是一回事：那个只抬 arm_r 托腮、头歪着**看你**；
    这个两条前肢都收在腹前一块想象中的键盘上、低头盯自己的"屏幕"。

    已知妥协：键盘是想象中的。参考图量下来，"打字"这个读感其实是那块
    键盘给的（近白横条，占角色高 0.53..0.59H、宽 0.51W），不是手的位置给的。
    要真读得出来得加一个键盘道具层，见任务 #26。
    """
    M, TAPS = 30, 11.0           # 采样点数 / 全程敲几下
    IN, OUT = 0.18, 0.86         # 起手、收尾，中间才是敲键盘

    def env(u):
        """敲击强度 0→1→0。没有它，第 0 帧手就已经悬在键盘上了。"""
        if u <= 0.06 or u >= 0.96:
            return 0.0
        return max(0.0, min(1.0, (u - 0.06) / (IN - 0.06),
                            (0.96 - u) / (0.96 - OUT)))

    def tap(base, amp, phase):
        """base=搭在键盘上的高度，amp=抬起量；只用正弦正半周 → 抬起是主动、落下像自由落体"""
        out = []
        for i in range(M + 1):
            u = i / float(M)
            s = max(0.0, math.sin(2 * math.pi * TAPS * (u - phase)))
            out.append((u, -env(u) * (base + amp * s)))
        return out

    # 两条前肢的落点是**量出来**的，不是对称猜的。用 tools/typing_self_solve.py
    # 拿真实渲染像素反解（rig 的 arm_l / arm_r 图层本来就不镜像：静止指尖
    # (212,430) 与 (402,427)，图层高 115 vs 63px，同一组数值左右是两个姿势）。
    # 目标 = 两指尖关于画布中心 299.5 对称、同高，H=440：
    #   arm_l  rot -30.2  tx -1.3  ty -9.0  sy 1.28 → 指尖 (257,451)，肩端离家  3px
    #   arm_r  rot +31.7  tx +0.3  ty -8.8  sy 1.41 → 指尖 (342,451)，肩端离家 17px
    # 为什么带 sy：图层是侧视画的，前肢真正伸向斜前方时被透视压短，沿自身长轴
    # 拉长去够中线，比拿 tx 整层平移干净 —— 同样落点用 tx 肩端要走 17~26px，
    # 直接脱肩（#16 的老问题）。改幅度可以，改完请重跑那个脚本重新量。
    # 为什么还要 top：围巾图层排在 arm 之后（_stack.json order_back_to_front），
    # 两条带小熊的穗子实测占 x 231..295 / 338..391、y 到 478，正好把指尖盖住，
    # 不提到最前就完全看不见手 —— 看图会以为手臂根本没动。
    return _action("auto_typing_self", 4.0, {
        "arm_l.rot": t_([(0, 0), (0.16, -30), (0.88, -30), (1, 0)], "out"),
        "arm_r.rot": t_([(0, 0), (0.16, 32), (0.88, 31), (1, 0)], "out"),
        "arm_l.tx": t_([(0, 0), (0.16, -1.3), (0.88, -1.3), (1, 0)], "out"),
        "arm_r.tx": t_([(0, 0), (0.16, 0.3), (0.88, 0.3), (1, 0)], "out"),
        "arm_l.sy": t_([(0, 1), (0.16, 1.28), (0.88, 1.28), (1, 1)], "out"),
        "arm_r.sy": t_([(0, 1), (0.16, 1.41), (0.88, 1.41), (1, 1)], "out"),
        "arm_l.top": t_([(0, 0), (0.14, 1), (0.9, 1), (1, 0)], "out"),
        "arm_r.top": t_([(0, 0), (0.14, 1), (0.9, 1), (1, 0)], "out"),
        # 左右手错开半个敲击周期，才不会拍成"一起抬一起放"的拍手。
        # base 就是上面解出来的落点 ty，敲击量叠在它上面。
        "arm_l.ty": Track(tap(9.0, 6.0, 0.0), "linear"),
        "arm_r.ty": Track(tap(8.8, 6.0, 0.5 / TAPS), "linear"),
        # 2D 骨骼里 rot 是**侧倾**不是低头。参考图里她头是正的、眼睛往下看，
        # 所以"低头盯键盘"靠往下挪 + 瞳孔朝下，head/hat 只留 2° 给一点生气，
        # 再多就看着像帽子要掉。
        "head.rot": t_([(0, 0), (0.22, 2), (0.78, 2), (1, 0)], "out"),
        "neck.rot": t_([(0, 0), (0.22, 1), (0.86, 1), (1, 0)], "out"),
        "head.ty": t_([(0, 0), (0.22, 6), (0.86, 6), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.26, 2), (0.84, 2), (1, 0)], "out"),
        "iris_l.ty": t_([(0, 0), (0.24, 5), (0.86, 5), (1, 0)], "out"),
        "iris_r.ty": t_([(0, 0), (0.24, 5), (0.86, 5), (1, 0)], "out"),
        # 眼睛**一条通道都不写**：参考图里她就是睁着眼往下看，靠 iris.ty 就够。
        # 自己声明 eye.sy 反而会抢掉 IdleDrive 的眨眼（眨眼走 eye/iris/shut 三层
        # 的 alpha 交叉，被动作的 eye.sy 恒定值一压就成了"四秒不眨"的死眼）。
    }, priority=AUTO, tag="typing")


# ============================================================ 「她自己打字」两条路
# A/B 实测（tools/typing_ab.py，证据图 rig/_check/_typing_ab_zoom.png）静图完胜：
#   * 骨骼版 auto_typing_self：19 层现搭，能眨眼能视线跟随，但两只前肢要靠
#     tools/typing_self_solve.py 反解数值才够得着中线，指尖全程只走 7px，键盘
#     是想象出来的；`arm_r` 单层就有 16% 半透边（2314 px 里 376 个），被 `top`
#     提到最前后糊在奶白肚子上成一块灰。
#   * 静图版 下面这两条：整张图 AI 一次画完，遮挡、体积、键盘全对。代价是这
#     期间她的眼睛是**画上去的** —— 视线跟随和眨眼还在底下的骨骼层跑，只是被
#     整帧图盖住看不见（SkelEngine.step 里帧永远叠在 base 之上）。
# 素材 rig/seq/typing_still 现在是 3 帧（`f_00` 双爪搭键 / `f_01` 抬爪 /
# `f_02` 双爪搭键另一张），5fps 硬切轮播；再加帧也是丢进同一个目录重跑 make_seq，
# 这两个函数都不用改。

def typing_still(hold=6.0):
    """有界版：菜单里点一下，定格挂 hold 秒再淡出回待机。

    菜单只能要这种"会自己结束"的：常驻逻辑交给 typing_loop。
    """
    return FrameSeq("typing_still",
                    count=seq_frame_count("typing_still") or 1,
                    hold=hold, loop=False, priority=AUTO, tag="typing")


def typing_loop(fps=None):
    """常驻版：陪用户打字，她一直挂着，长度由外部叫停（FrameSeq.stop_soon）。

    为什么这里不能是 `hold=N`：这个动作演多久取决于**用户敲多久**，事先没有
    秒数可给；而 loop 版自己永远不会 `finished`，退出时走 0.16s 淡出。
    淡出是必须的 —— 打字定格和底下的站姿轮廓只重合 82.7%（窄 20px、脚低 5px），
    硬切就是"啪"一下跳帧。现在垫在下面的是整帧站姿底图（`Rig._render_idle_front`），
    不是 19 层骨骼，见 `core/rig.py` 的 `_render_full`。

    `snap=True`：几张定格之间硬切，不要线性插值（插值会把 5Hz 的抬手糊成
    一路溶解）。
    """
    fps = sequence_fps("typing_still", 5.0) if fps is None else fps
    return FrameSeq("typing_still",
                    count=seq_frame_count("typing_still") or 1,
                    fps=fps, loop=True, snap=True, priority=AUTO, tag="typing")


def drag_held(fps=None):
    """被拎起（AI 整帧序列版）—— 和 typing_loop 同类的**状态**素材。

    `loop=True`：这条演多久取决于**你拖多久**，事先没有秒数可给，所以它自己永远
    不会 finished，退出靠外部叫停（`FrameSeq.stop_soon()`，0.16s 淡出）。淡出是
    必须的：素材的静息姿态和整帧站姿底图几乎重合（轮廓 IoU 0.98），硬切看不出来，
    但序列停在"晃到一边"的那一帧再切回去就是"啪"一下位移。
    `snap=True`：素材是从 121 帧 / 5.056 秒的源片每 4 帧挑 1 张（6.13 fps），
    间隔 160 ms，插值会把钟摆晃成"两个姿势互相溶解"（同 `sit_video` 的理由）。
    帧数不写死（从目录现算）：2026-09-29 真机看过，你说"前摇有点长"，砍掉了开头
    8 帧 —— 那 8 帧实测 1.31 秒里水平只位移 0.2 显示像素，等于站着不动。
    砍后 23 帧 = 3.75 秒一圈，节拍不变所以 fps 不动。
    """
    fps = sequence_fps("drag_held", 6.13) if fps is None else fps
    return FrameSeq("drag_held", count=seq_frame_count("drag_held") or 1,
                    fps=fps, loop=True, snap=True, priority=DRAG, tag="drag")


def yawn(fps=None):
    """打哈欠（AI 整帧序列版）—— 入睡前的身体前摇，接 #50 的眼睛前摇。

    `loop=False`：和 drag_held / typing_loop 那两条**状态**素材相反，哈欠是一段
    **过程**（抬手 → 张嘴仰头 → 回落 → 站资，首末同姿），打完就该自己收尾，
    所以它能 `finished`，`gugugaga_skel._maybe_sleep` 靠这个信号接上"顺势闭上"。
    `snap=True`：素材是 24.12fps 源片每 4 帧挑 1 张（真播放率 24.1196/4 = 6.03），
    间隔 166 ms，插值会把仰头那一下糊成溶解（同 `sit_video` 的理由）。
    23 帧 / 6.03 = 3.81 秒 + 0.30 秒收尾淡化。用户砍过开头的前摇，所以第 3 帧
    就开始抬手了 —— 一条"要睡了"的预告不该有半秒的定住。
    """
    fps = sequence_fps("yawn", 6.03) if fps is None else fps
    return FrameSeq("yawn", count=seq_frame_count("yawn") or 1,
                    fps=fps, snap=True, loop=False, priority=AUTO, tag="yawn")


# ---- 入睡链条的两条身体素材（#66）：趴下 = 过程，趴着打盹 = 状态 ----
# 两条都**不许**进 `_maybe_idle_play` 的无聊池：那条线要求"首末同姿"（演完接回
# 站资，看不出手忙脚乱），而这两条一条收尾是趴姿、一条压根没有站资。
# 真实节拍都是 6.03 fps：源片 121 帧 / 5.017 秒（24.12 fps）被 SVL 每 4 帧挑 1 张，
# 帧间隔 166 ms —— 和 `yawn`/`drag_held` 同一档，`snap=True` 的理由也同源。

def lie_down(fps=None):
    """趴下睡觉（AI 整帧序列版）—— 站着闭眼之后接上的那一段**身体**。

    `loop=False`：它是"过程"（站 → 往下伏 → 趴好），演完把常驻交给 `doze_loop`。
    首帧就是素材里第一帧"还站着"的姿态，和整帧站资底图重合，所以进场不需要淡化。
    ★ 尾巴上那 0.16 秒是**淡回站资**（`FrameSeq` 对非循环序列的默认处理），这条链
      不想要它 —— 交接点在最后那一帧上还挂着的时候就切给 `doze_loop`，见
      `gugugaga_skel._sleep_chain_step`。
    只取了源片"开始往下趴"到"完全趴好"那 16 帧 ⇒ 2.65 秒，前面那 9 帧是站着磨蹭，
    后面那 6 帧是趴平后的抖动（留给 `doze_loop` 当原料）。
    """
    fps = sequence_fps("sleep_down", 6.03) if fps is None else fps
    return FrameSeq("sleep_down", count=seq_frame_count("sleep_down") or 1,
                    fps=fps, snap=True, loop=False, priority=AUTO, tag="lie")


def doze_loop(fps=None):
    """趴着打盹（3 张定格的循环）—— 睡着期间的**常驻状态**。

    `loop=True`：演多久取决于你什么时候回来，自己永不 `finished`，退出靠外部
    `stop_soon()`（0.16 秒淡回站资；趴和站的轮廓差得远，硬切就是"啪"一下）。
    `fps=1.2`：三张实测是"同一个姿势的微变"（逐帧差 <0.5 %），要的不是动画而是
    **一口气的起伏**，2.5 秒一圈刚好。
    比例锚是**借**来的（`make_seq --fit-from sleep_down`）：这三张里没有任何一站是
    站姿，拿自己的并集框当静息框会把她放大到站着那么高 —— 两条素材同锚才接得上。
    """
    fps = sequence_fps("doze_loop", 1.2) if fps is None else fps
    return FrameSeq("doze_loop", count=seq_frame_count("doze_loop") or 1,
                    fps=fps, snap=True, loop=True, priority=AUTO, tag="doze")


def peek_video(fps=None):
    """托腮看你（AI 整帧序列版）—— 菜单里那条「托腮看你」的新皮。

    骨骼版（`auto_typing_watch`）2026-09-29 从陪打字里删过：抬 arm_r 托腮 + 歪头
    全是**眼以外**的骨骼，一插就掉回 19 层老皮，坐在键盘前的整帧构图立刻换成另一张脸。
    这条走整帧路径，绕开那个限制；但它**不接管陪打字那个槽** —— 那个位置属于
    `typing_loop`（你一敲字她就坐过去），菜单这条是你主动点出来的"她凑过来看你"。

    `loop=False` + 首末同姿（实测首末轮廓重合 0.995、水平差 0.0 px）：探身 → 托腮
    → 收回去站好，所以演完能自己接回站资，也够格进无聊池（本轮先进菜单，池子等
    真机看过再说）。
    """
    fps = sequence_fps("peek", 6.03) if fps is None else fps
    return FrameSeq("peek", count=seq_frame_count("peek") or 1,
                    fps=fps, snap=True, loop=False, priority=EMOTE, tag="peek")


# ---- 头顶的两条反应（#68 / #74）：摸头 与 捂脸偷看 ----
# 都是 121 帧 / 5.0 秒源片每 4 帧挑 1 张 ⇒ 31 帧，`fps=6.0` 保持原片节奏
# （5.17 秒一圈，和 sit_down 的 5.00 秒同档，不会显得比坐下拖沓）。
# `snap=True` 的理由和 `sit_video` 同源：帧间隔 166 ms，插值会把"手抬到头上"
# 那一下糊成两个姿势互相溶解。
# 两条都 `loop=False` 且首末同姿（验收实测轮廓重合：patpat 0.997、shy_peek 0.995，
# 门槛 0.88）⇒ 演完能自己接回站资，帽檐最直帧相对待机 −1.2 %/+2.4 %（记一笔线 3 %、
# 拒收线 8 %）。到货验收的数字在 `docs/整帧素材提示词卡.md` §5.8 / §5.10。

def patpat_video(fps=None):
    """摸头反应（AI 整帧序列版）—— 点她头顶轮换里的第一条。"""
    fps = sequence_fps("patpat", 6.0) if fps is None else fps
    return FrameSeq("patpat", count=seq_frame_count("patpat") or 1,
                    fps=fps, snap=True, loop=False, priority=EMOTE, tag="patpat")


def shy_peek_video(fps=None):
    """捂脸偷看（AI 整帧序列版）—— 点她头顶轮换里的第二条。

    素材语义是"双手捂脸 → 从缝里偷看"，卡片当初是照着躲猫猫那句「不、不许看…」
    写的；真机里它先挂在头顶轮换的第二下（躲猫猫那条 0.7 秒就隐身，塞进去会被截断，
    见 `tools/click_wiring_check.py` 第 9 节）。
    """
    fps = sequence_fps("shy_peek", 6.0) if fps is None else fps
    return FrameSeq("shy_peek", count=seq_frame_count("shy_peek") or 1,
                    fps=fps, snap=True, loop=False, priority=EMOTE, tag="shy_peek")


def tumble_video(fps=None):
    """小跑绊倒起身（AI 整帧序列版）—— #73 拒收的那条，先只给菜单试看。

    31 帧 / `fps=6.0` = 5.17 秒一圈，和 sit_down 同档。`loop=False`：首末轮廓重合
    0.967（线 0.88），演完能自己接回站资，不需要循环。

    ★ 这条没验收通过，装进来只为让你真机看一眼观感（台账 #76）：
      帽檐最直帧相对待机 **+11.0 %**（拒收线 8 %，屏幕上约 9 px），全片最宽能到 +57 %
      —— 那是她整个人被拍平那几帧，顶部三成带子里横向铺满，不算新的缺陷，但说明
      "大小和待机不一样"在演的时候是看得见的。
      `seq_accept_check` 的"双脚水平零平移"也 FAIL（显示 28.9 px）：这条本来就是要
      往前扑出去的，滑步是动作本身，不是素材坏了；窗口包络逐帧量过 443 帧越界 0，
      所以扑出去不会切到身体。要留下它得换参考图重生成（要积分，见 #73）。
    """
    fps = sequence_fps("tumble", 6.0) if fps is None else fps
    return FrameSeq("tumble", count=seq_frame_count("tumble") or 1,
                    fps=fps, snap=True, loop=False, priority=EMOTE, tag="tumble")


def walk_left_video(fps=None):
    """侧身走动（AI 整帧序列版）—— #73 拒收的那条，先只给菜单试看。

    31 帧 / `fps=6.0` = 5.17 秒一圈。`loop=False`：首末轮廓重合只有 **0.854**
    （线 0.88），硬循环会在首末之间"啪"地跳一下。

    ★ 这条没验收通过，装进来只为让你真机看一眼观感（台账 #76）。它"走不出去"是
      素材本身的事，量过了：剪影水平行程只有 **40 源 px = 显示 12.2 px**（她身高
      180），而且来回晃、不是单向推进 ⇒ 看着就是原地踏步。#73 另外记着两条硬伤，
      本轮复量对得上：帽檐最直帧 **+13.4 %**（线 8 %，全片 +12.2~+15.9 %）；
      帽球在 f21/f24 被削 —— 这两帧剪影顶沿确实落在第 0 行，而 `src_box` 的顶就是 0，
      说明切在源视频那一步，不是裁图这一步。真要"看出移动"得走路时平移窗口
      （卡 §5.9 的 ≈17 px/s），或者换参考图重生成（要积分）。
    """
    fps = sequence_fps("walk_left", 6.0) if fps is None else fps
    return FrameSeq("walk_left", count=seq_frame_count("walk_left") or 1,
                    fps=fps, snap=True, loop=False, priority=EMOTE, tag="walk_left")


def stretch_video(fps=None):
    """用户授权的伸懒腰试播；素材尚未通过正式验收。"""
    fps = sequence_fps("stretch", 6.0) if fps is None else fps
    return FrameSeq("stretch", count=seq_frame_count("stretch") or 1,
                    fps=fps, snap=True, loop=False, priority=EMOTE, tag="stretch",
                    record_effect=False)


def drink_water_video(fps=None):
    """捧杯喝水试播，保留原始透明像素和 6fps 采样节奏。"""
    fps = sequence_fps("drink_water", 6.0) if fps is None else fps
    return FrameSeq("drink_water", count=seq_frame_count("drink_water") or 1,
                    fps=fps, snap=True, loop=False, priority=EMOTE, tag="drink_water",
                    record_effect=False)


def blow_bubbles_video(fps=None):
    """原地吹泡泡试播，半透明泡泡随整帧播放。"""
    fps = sequence_fps("blow_bubbles", 6.0) if fps is None else fps
    return FrameSeq("blow_bubbles", count=seq_frame_count("blow_bubbles") or 1,
                    fps=fps, snap=True, loop=False, priority=EMOTE, tag="blow_bubbles",
                    record_effect=False)


def scarf_nuzzle_video(fps=None):
    """用户接受现有瑕疵后接入的围巾动作；仅手动试看。"""
    fps = sequence_fps('scarf_nuzzle', 8700/361) if fps is None else fps
    return FrameSeq('scarf_nuzzle', count=seq_frame_count('scarf_nuzzle') or 1,
                    fps=fps, loop=False, priority=EMOTE, tag='scarf_nuzzle', record_effect=False)


def march_in_place_video(fps=None):
    """原地认真踏步，保留全 145 帧及约六秒的节奏。"""
    fps = sequence_fps('march_in_place', 8700/361) if fps is None else fps
    return FrameSeq('march_in_place', count=seq_frame_count('march_in_place') or 1,
                    fps=fps, loop=False, priority=EMOTE, tag='march_in_place', record_effect=False)


def watch_paper_plane_video(fps=None):
    """追看纸飞机；源片裁边已告知并获用户同意接入，仍保留试看标记。"""
    fps = sequence_fps('watch_paper_plane', 8700/361) if fps is None else fps
    return FrameSeq('watch_paper_plane', count=seq_frame_count('watch_paper_plane') or 1,
                    fps=fps, loop=False, priority=EMOTE, tag='watch_paper_plane', record_effect=False)


def _story_video(name, fps=None):
    """Small story trials share playback rules, without repeated care rewards."""
    fps = sequence_fps(name, 11580/481) if fps is None else fps
    return FrameSeq(name, count=seq_frame_count(name) or 1, fps=fps,
                    loop=False, priority=EMOTE, tag=name, record_effect=False)


STORY_BATCH3_FACTORIES = tuple((name, partial(_story_video, name)) for name in STORY_BATCH3)
STORY_BATCH4_FACTORIES = tuple((name, partial(_story_video, name)) for name in STORY_BATCH4)


def practice_fierce_video(fps=None):
    return _story_video('practice_fierce', fps)


def self_award_video(fps=None):
    return _story_video('self_award', fps)


def keep_cloud_video(fps=None):
    return _story_video('keep_cloud', fps)


def sneak_cake_video(fps=None):
    return _story_video('sneak_cake', fps)


def wait_bloom_video(fps=None):
    return _story_video('wait_bloom', fps)


def treasure_paper_video(fps=None):
    return _story_video('treasure_paper', fps)


def rehearse_hello_video(fps=None):
    return _story_video('rehearse_hello', fps)


def timely_rain_video(fps=None):
    return _story_video('timely_rain', fps)


def idle_fiddle_ribbon():
    """整理帽子上的蝴蝶结"""
    return _action("idle_fiddle_ribbon", 2.4, {
        "arm_r.rot": t_([(0, 0), (0.25, -58), (0.6, -56), (0.85, -50), (1, 0)], "out"),
        "arm_r.ty": t_([(0, 0), (0.25, -20), (1, 0)], "out"),
        "arm_r.tx": t_([(0, 0), (0.25, -14), (1, 0)], "out"),
        "hat.rot": t_([(0, 0), (0.35, 3), (0.55, -3), (0.75, 3), (1, 0)], "out"),
        "head.rot": t_([(0, 0), (0.3, 5), (0.7, 4), (1, 0)], "out"),
    }, priority=AUTO, tag="idle")


# ================================================================ 整理成菜单可用的表
# (菜单标签, 构造函数)
#
# ★ 下面三张表现在是**测量清单**，不是右键菜单的内容。2026-09-29 整帧化第 6 步
#   把骨骼动作的触发点全删了（`gugugaga_skel` 的「悬停反应（已删）」/`_react_click`/
#   `mouseReleaseEvent`/`_greet_once`），运行时一条骨骼动作都不会播 —— 播了就
#   过不了 `Rig._idle_fast_ok`，人立刻从整帧底图掉回 19 层老皮（两张静息帧差
#   84% 像素）。三张表留着是因为 `tools/mask_envelope.py`、`pad_need.py`、
#   `seam_probe.py` 那一类"按动作摆姿态量包络/留白/接缝"的脚本要遍历它们，
#   窗口开洞的包络宁可算宽（多几 px 空白）也别算窄（手伸出去被裁）。
#   右键菜单只读文件末尾的 MENU_LIVE。
MENU_POSE = [
    ("站立", transition_stand),
    ("坐下", sit_video),
    ("坐下·骨骼版", auto_sit),
    ("蹲下", auto_squat),
    ("伸懒腰", stretch),
    ("跳舞", auto_dance),
    ("敬礼", auto_salute),
    ("挥手", wave_video),
    ("摆 pose", auto_show_pose),
    ("鞠躬", bow),
    ("举手", arms_up),
    ("抱自己", hug_self),
    ("背手", arms_back),
    ("转一圈", click_body_spin),
    ("摇摇晃晃", wobble),
]

MENU_FACE = [
    ("开心", emote_happy),
    ("害羞", emote_shy),
    ("委屈", emote_sad),
    ("生气", emote_angry),
    ("惊讶", emote_surprised),
    ("要哭了", emote_cry),
    ("大笑", emote_laugh),
    ("打哈欠", emote_yawn),
    ("犯困", emote_sleepy),
    ("头晕", emote_dizzy),
    ("点头", head_nod),
    ("摇头", head_shake),
    ("歪头", head_tilt),
    ("抬头看", look_up),
    ("低头看", look_down),
    ("眨眼", blink_double),
    ("蹦跳", jump_video),
]

MENU_EGG = [
    ("帽子抬起来", hat_lift),
    ("帽子颠一下", hat_bounce),
    ("摸头", click_head_pat),
    ("鼓腮", click_cheek_puff),
    ("递咖啡", auto_coffee),
    ("托腮看你·骨骼版", auto_typing_watch),  # 菜单里那条「托腮看你」已经是整帧版（MENU_LIVE）
    ("自己打字", typing_still),            # 定格演示；常驻"陪你打字"由键盘检测驱动，见 gugugaga_skel._maybe_companion
    ("自己打字·骨骼版", auto_typing_self),  # A/B 已输给上面那条，留作对照（见 tools/typing_ab.py）
    ("整理帽子", idle_fiddle_ribbon),
    ("翻身跌倒", drop_land),
    ("原地走路", auto_walk_bob),
]

# ================================================================ 右键菜单真正给的
# 只有这几条不会把她从整帧底图上拽回 19 层骨骼：整帧帧序列 + 1 条只动眼睛。
# 以后每补一条整帧素材就往这里加一行，骨骼那 40 条不再回到菜单（等序列齐了整批作废）。
MENU_LIVE = [
    ("坐下", sit_video),
    ("挥手", wave_video),
    ("摸头反应", patpat_video),
    ("捂脸偷看", shy_peek_video),
    ("蹦跳", jump_video),
    ("小跑绊倒", tumble_video),   # #73 拒收那条，先只在这里给你看观感（台账 #76）
    ("侧身走动", walk_left_video),  # 同上：素材只有 12 显示 px 的晃动，走不出位移
    ("伸懒腰", stretch_video),
    ("捧杯喝水", drink_water_video),
    ("原地吹泡泡", blow_bubbles_video),
    ("围巾蹭蹭脸", scarf_nuzzle_video),
    ("认真踏小步", march_in_place_video),
    ("追看纸飞机", watch_paper_plane_video),
    ("练习凶一点", practice_fierce_video),
    ("给自己颁奖", self_award_video),
    ("留住一朵云", keep_cloud_video),
    ("偷偷吃一口", sneak_cake_video),
    ("等一朵花开", wait_bloom_video),
    ("纸团也有好位置", treasure_paper_video),
    ("排练了很久的招呼", rehearse_hello_video),
    ("小雨停得太及时", timely_rain_video),
    *((STORY_BATCH3[name], factory) for name, factory in STORY_BATCH3_FACTORIES),
    *((STORY_BATCH4[name], factory) for name, factory in STORY_BATCH4_FACTORIES),
    ("自己打字", typing_still),
    ("托腮看你", peek_video),
    ("打哈欠", yawn),
    ("眨眼", blink_double),
]
