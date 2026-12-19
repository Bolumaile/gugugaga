# -*- coding: utf-8 -*-
"""
咕咕嘎嘎 桌宠 —— 动作库
把需求里的 100+ 动作映射为"通道轨道"定义。
偏移类通道单位: px / deg ; 倍率类通道: 1.0 = 原始大小
"""
import math
import random

from .anim import Action, Priority, Track, EASINGS


def T(*keys, easing="inout"):
    """快捷构造轨道"""
    return Track(list(keys), easing)


# 循环动画的轨道必须首尾闭合(t=0 与 t=1 值相同), 否则会跳帧
def loopT(*keys, easing="inout"):
    ks = list(keys)
    if ks and ks[0][1] != ks[-1][1]:
        # 自动闭合成环: 用两端均值收口
        ks.append((1.0, ks[0][1]))
    return Track(ks, easing)


# ================================================================ 动作工厂
# 每个函数返回一个 Action。参数用于随机化, 让同一动作每次表现略不同。

def idle_breathe():
    """基础呼吸: 身体轻微起伏 + 缓慢眨眼"""
    return Action(
        "呼吸", 4.0, loop=True, priority=Priority.IDLE, fade=0.6, tag="idle",
        tracks={
            "sy":   loopT((0.0, 1.0), (0.5, 1.022), (1.0, 1.0), easing="inout"),
            "squash": loopT((0.0, 1.0), (0.5, 1.012), (1.0, 1.0), easing="inout"),
            "y":    loopT((0.0, 0.0), (0.5, -2.0), (1.0, 0.0), easing="inout"),
            "eye_open": loopT((0.0, 1.0), (0.42, 1.0), (0.48, 0.08),
                              (0.54, 1.0), (1.0, 1.0), easing="out"),
            "blush": loopT((0.0, 0.12), (1.0, 0.12)),
            "head_r": loopT((0.0, 0.0), (0.5, 0.6), (1.0, 0.0), easing="inout"),
        })


def idle_sway():
    """哼小曲: 身体轻微左右摇摆"""
    d = random.uniform(3.2, 4.5)
    a = random.uniform(3.0, 5.0)
    return Action(
        "哼小曲", d, loop=True, priority=Priority.IDLE, fade=0.5, tag="idle",
        tracks={
            "x":    loopT((0.0, 0.0), (0.25, a), (0.5, 0.0), (0.75, -a), (1.0, 0.0), easing="inout"),
            "rot":  loopT((0.0, 0.0), (0.25, a * 0.55), (0.5, 0.0), (0.75, -a * 0.55), (1.0, 0.0), easing="inout"),
            "head_r": loopT((0.0, 0.0), (0.25, a * 0.9), (0.5, 0.0), (0.75, -a * 0.9), (1.0, 0.0), easing="inout"),
            "eye_open": loopT((0.0, 0.35), (0.5, 0.28), (1.0, 0.35), easing="inout"),
            "blush": loopT((0.0, 0.35), (1.0, 0.35)),
            "y": loopT((0.0, 0.0), (0.5, -2.5), (1.0, 0.0)),
        })


def idle_look_around():
    """四处张望: 左右转头 + 歪头打量"""
    return Action(
        "四处张望", 4.2, priority=Priority.AUTONOMOUS, fade=0.3, tag="look",
        tracks={
            "head_r": T((0.0, 0.0), (0.18, -16), (0.34, -16), (0.5, 15),
                        (0.66, 15), (0.82, -8), (1.0, 0.0), easing="inout"),
            "head_x": T((0.0, 0.0), (0.18, -7), (0.5, 7), (0.82, -4), (1.0, 0.0)),
            "eye_x":  T((0.0, 0.0), (0.18, -0.85), (0.5, 0.85), (0.82, -0.45), (1.0, 0.0)),
            "rot":    T((0.0, 0.0), (0.18, -3), (0.5, 3), (0.82, -1.5), (1.0, 0.0)),
            "blush":  T((0.0, 0.1), (1.0, 0.1)),
        })


def idle_zone_out():
    """发呆放空: 视线飘远 + 小幅晃身体"""
    return Action(
        "发呆", 5.5, priority=Priority.AUTONOMOUS, fade=0.7, tag="idle",
        tracks={
            "eye_x": T((0.0, 0.0), (0.25, 0.35), (0.75, 0.42), (1.0, 0.0), easing="inout"),
            "eye_y": T((0.0, 0.0), (0.3, -0.3), (0.8, -0.35), (1.0, 0.0), easing="inout"),
            "eye_open": T((0.0, 1.0), (0.25, 0.62), (0.8, 0.55), (1.0, 1.0), easing="inout"),
            "rot": T((0.0, 0.0), (0.3, -2.2), (0.7, 2.2), (1.0, 0.0), easing="inout"),
            "head_r": T((0.0, 0.0), (0.3, -3), (0.7, 3), (1.0, 0.0), easing="inout"),
            "x": T((0.0, 0.0), (0.3, -2), (0.7, 2), (1.0, 0.0), easing="inout"),
        })


def idle_yawn():
    """打哈欠 -> 揉眼睛 -> 伸懒腰"""
    return Action(
        "打哈欠", 5.0, priority=Priority.AUTONOMOUS, fade=0.25, tag="emote",
        tracks={
            "eye_open": T((0.0, 1.0), (0.2, 0.15), (0.4, 0.05), (0.56, 0.05),
                          (0.68, 0.75), (0.78, 0.3), (0.88, 0.9), (1.0, 1.0), easing="inout"),
            "head_r": T((0.0, 0.0), (0.25, -4), (0.5, -2), (0.75, 5), (1.0, 0.0), easing="inout"),
            "y": T((0.0, 0.0), (0.2, 4), (0.5, 5), (0.75, -6), (0.9, -2), (1.0, 0.0), easing="inout"),
            "sy": T((0.0, 1.0), (0.2, 0.97), (0.5, 0.96), (0.75, 1.05), (1.0, 1.0), easing="inout"),
            "sx": T((0.0, 1.0), (0.2, 1.02), (0.5, 1.03), (0.75, 0.97), (1.0, 1.0), easing="inout"),
            "rot": T((0.0, 0.0), (0.3, -3), (0.7, 3), (1.0, 0.0), easing="inout"),
            "blush": T((0.0, 0.1), (0.5, 0.3), (1.0, 0.12)),
        })


def idle_shuffle():
    """原地小碎步 / 轻轻跺脚"""
    return Action(
        "跺脚", 2.2, priority=Priority.AUTONOMOUS, fade=0.15, tag="emote",
        tracks={
            "x": T((0.0, 0.0), (0.12, -4), (0.25, 3), (0.37, -3), (0.5, 3),
                   (0.62, -3), (0.75, 3), (0.88, -2), (1.0, 0.0), easing="out"),
            "y": T((0.0, 0.0), (0.12, -5), (0.25, 0), (0.37, -5), (0.5, 0),
                   (0.62, -5), (0.75, 0), (0.88, -3), (1.0, 0), easing="out"),
            "squash": T((0.0, 1.0), (0.12, 0.96), (0.25, 1.02), (0.5, 0.97),
                        (0.75, 1.01), (1.0, 1.0), easing="out"),
            "head_r": T((0.0, 0.0), (0.25, -3), (0.75, 3), (1.0, 0.0)),
            "blush": T((0.0, 0.2), (1.0, 0.2)),
        })


def idle_fiddle_ribbon():
    """整理头发 / 把玩蝴蝶结"""
    return Action(
        "整理头发", 4.0, priority=Priority.AUTONOMOUS, fade=0.3, tag="emote",
        tracks={
            "head_r": T((0.0, 0.0), (0.2, 8), (0.45, 11), (0.7, 5), (1.0, 0.0), easing="inout"),
            "head_x": T((0.0, 0.0), (0.2, 6), (0.45, 8), (0.7, 3), (1.0, 0.0), easing="inout"),
            "eye_x":  T((0.0, 0.0), (0.2, 0.5), (0.45, 0.6), (0.7, 0.3), (1.0, 0.0), easing="inout"),
            "eye_y":  T((0.0, 0.0), (0.2, -0.35), (0.45, -0.4), (0.7, -0.2), (1.0, 0.0), easing="inout"),
            "sx":     T((0.0, 1.0), (0.3, 0.985), (0.6, 1.01), (1.0, 1.0), easing="inout"),
            "blush":  T((0.0, 0.15), (0.5, 0.32), (1.0, 0.15)),
        })


def idle_sleepy():
    """困倦低头 -> 眼皮耷拉"""
    return Action(
        "犯困", 4.5, priority=Priority.AUTONOMOUS, fade=0.5, tag="sleep",
        tracks={
            "eye_open": T((0.0, 1.0), (0.15, 0.55), (0.3, 0.72), (0.5, 0.3),
                          (0.65, 0.55), (0.8, 0.2), (1.0, 0.35), easing="inout"),
            "head_r": T((0.0, 0.0), (0.25, -6), (0.5, 5), (0.75, -3), (1.0, 0.0), easing="inout"),
            "y": T((0.0, 0.0), (0.3, 3), (0.6, 1), (1.0, 2), easing="inout"),
            "sy": T((0.0, 1.0), (0.4, 0.975), (0.8, 0.985), (1.0, 0.98), easing="inout"),
        })


def idle_wall_rest():
    """靠墙小憩(用于贴边)"""
    return Action(
        "靠墙小憩", 4.0, loop=True, priority=Priority.IDLE, fade=0.6, tag="sleep",
        tracks={
            "eye_open": loopT((0.0, 0.12), (0.5, 0.05), (1.0, 0.12), easing="inout"),
            "rot": loopT((0.0, -5.0), (1.0, -5.0)),
            "y": loopT((0.0, 2.0), (0.5, 3.5), (1.0, 2.0), easing="inout"),
            "sy": loopT((0.0, 0.985), (0.5, 0.975), (1.0, 0.985), easing="inout"),
            "blush": loopT((0.0, 0.2), (1.0, 0.2)),
        })


def sleep_deep():
    """趴下睡着(长时间无操作)"""
    return Action(
        "睡熟", 5.0, loop=True, priority=Priority.IDLE, fade=1.0, tag="sleep",
        tracks={
            "eye_open": 0.0,
            "rot": loopT((0.0, -8.0), (0.5, -10.0), (1.0, -8.0), easing="inout"),
            "y": loopT((0.0, 10.0), (0.5, 13.0), (1.0, 10.0), easing="inout"),
            "sy": loopT((0.0, 0.93), (0.5, 0.90), (1.0, 0.93), easing="inout"),
            "sx": loopT((0.0, 1.04), (0.5, 1.06), (1.0, 1.04), easing="inout"),
            "blush": loopT((0.0, 0.3), (1.0, 0.3)),
        })


# ---------------------------------------------------------------- 光标悬停
def hover_watch():
    """好奇注视光标(由外层实时写入 eye_x/eye_y, 这里只做姿态)"""
    return Action(
        "注视", 0.6, loop=True, priority=Priority.IDLE, fade=0.25, tag="hover",
        tracks={
            "eye_open": loopT((0.0, 1.05), (0.5, 1.0), (1.0, 1.05), easing="inout"),
            "sx": loopT((0.0, 1.012), (0.5, 1.004), (1.0, 1.012), easing="inout"),
            "head_y": loopT((0.0, -1.0), (0.5, 0.5), (1.0, -1.0), easing="inout"),
            "blush": loopT((0.0, 0.25), (1.0, 0.25)),
        })


def hover_lean():
    """微微前倾"""
    return Action(
        "前倾", 0.9, priority=Priority.AUTONOMOUS, fade=0.2, tag="hover",
        tracks={
            "sy": T((0.0, 1.0), (0.5, 1.028), (1.0, 1.01), easing="out"),
            "head_y": T((0.0, 0.0), (0.5, -4), (1.0, -2), easing="out"),
            "blush": T((0.0, 0.15), (1.0, 0.3)),
            "eye_open": T((0.0, 1.0), (1.0, 1.05)),
        })


def hover_wave():
    """小幅挥手打招呼"""
    return Action(
        "招手", 1.6, priority=Priority.AUTONOMOUS, fade=0.2, tag="hover",
        tracks={
            "rot": T((0.0, 0.0), (0.15, 4), (0.35, -3), (0.55, 3), (0.75, -2), (1.0, 0.0), easing="inout"),
            "x": T((0.0, 0.0), (0.15, 4), (0.5, 2), (1.0, 0.0), easing="out"),
            "head_r": T((0.0, 0.0), (0.2, 6), (0.6, 4), (1.0, 0.0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.2, 1.1), (0.7, 1.05), (1.0, 1.0)),
            "blush": T((0.0, 0.2), (0.5, 0.5), (1.0, 0.3)),
        })


def hover_shy():
    """害羞躲闪, 视线飘开"""
    return Action(
        "害羞躲闪", 1.5, priority=Priority.AUTONOMOUS, fade=0.25, tag="hover",
        tracks={
            "eye_x": T((0.0, 0.0), (0.3, -0.8), (1.0, -0.5), easing="out"),
            "eye_y": T((0.0, 0.0), (0.3, 0.4), (1.0, 0.3), easing="out"),
            "head_r": T((0.0, 0.0), (0.3, -10), (1.0, -7), easing="out"),
            "x": T((0.0, 0.0), (0.3, -7), (1.0, -4), easing="out"),
            "blush": T((0.0, 0.2), (0.3, 0.85), (1.0, 0.7), easing="out"),
            "eye_open": T((0.0, 1.0), (0.3, 0.8), (1.0, 0.85)),
        })


# ---------------------------------------------------------------- 点击: 头部
def click_head_pat():
    """摸头: 舒服眯眼 + 蹭手"""
    return Action(
        "摸头", 2.0, priority=Priority.CLICK, fade=0.12, tag="click_head",
        tracks={
            "eye_open": T((0.0, 1.0), (0.12, 0.1), (0.35, 0.15), (0.7, 0.25), (1.0, 1.0), easing="inout"),
            "head_r": T((0.0, 0.0), (0.15, 5), (0.4, -4), (0.65, 3), (1.0, 0.0), easing="inout"),
            "head_y": T((0.0, 0.0), (0.2, 3), (0.5, 2), (1.0, 0.0), easing="out"),
            "yb": 0.0,
            "y": T((0.0, 0.0), (0.2, 2), (0.6, 1), (1.0, 0.0), easing="out"),
            "sy": T((0.0, 1.0), (0.2, 0.985), (0.6, 0.995), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.2), (0.2, 0.9), (0.7, 0.75), (1.0, 0.3), easing="out"),
        })


def click_head_shy():
    """害羞脸红 + 低头扭捏"""
    return Action(
        "害羞", 2.4, priority=Priority.CLICK, fade=0.15, tag="click_head",
        tracks={
            "head_r": T((0.0, 0.0), (0.2, -9), (0.55, -6), (0.8, -11), (1.0, 0.0), easing="inout"),
            "head_y": T((0.0, 0.0), (0.2, 6), (0.7, 5), (1.0, 0.0), easing="inout"),
            "eye_x": T((0.0, 0.0), (0.2, -0.8), (0.7, -0.6), (1.0, 0.0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.2, 0.6), (0.7, 0.72), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.2), (0.25, 1.0), (0.8, 0.9), (1.0, 0.3), easing="out"),
            "x": T((0.0, 0.0), (0.25, -3), (0.6, -1.5), (1.0, 0.0), easing="inout"),
            "rot": T((0.0, 0.0), (0.25, -4), (0.7, -2), (1.0, 0.0), easing="inout"),
        })


def click_head_tsundere():
    """傲娇别开脸 + 哼哼"""
    return Action(
        "傲娇", 2.2, priority=Priority.CLICK, fade=0.12, tag="click_head",
        tracks={
            "head_r": T((0.0, 0.0), (0.12, -6), (0.3, 22), (0.7, 20), (1.0, 0.0), easing="out"),
            "x": T((0.0, 0.0), (0.12, -3), (0.3, 6), (0.7, 5), (1.0, 0.0), easing="out"),
            "eye_x": T((0.0, 0.0), (0.15, 0.9), (0.7, 0.85), (1.0, 0.0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.15, 0.7), (0.5, 0.62), (0.8, 0.8), (1.0, 1.0)),
            "blush": T((0.0, 0.2), (0.2, 0.8), (0.8, 0.55), (1.0, 0.25), easing="out"),
            "rot": T((0.0, 0.0), (0.3, -3), (0.7, -2), (1.0, 0.0), easing="inout"),
        })


def click_head_happy():
    """开心点头 + 抬手回应"""
    return Action(
        "开心回应", 1.8, priority=Priority.CLICK, fade=0.1, tag="click_head",
        tracks={
            "head_y": T((0.0, 0.0), (0.18, 7), (0.36, -3), (0.54, 5), (0.72, -2), (1.0, 0.0), easing="out"),
            "y": T((0.0, 0.0), (0.18, -3), (0.36, 1), (0.54, -2), (0.72, 0), (1.0, 0.0), easing="out"),
            "rot": T((0.0, 0.0), (0.3, 4), (0.7, -3), (1.0, 0.0), easing="inout"),
            "eye_open": T((0.0, 1.0), (0.2, 0.35), (0.5, 0.4), (0.8, 0.9), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.2), (0.3, 0.75), (1.0, 0.35), easing="out"),
        })


# ---------------------------------------------------------------- 点击: 脸颊
def click_cheek_puff():
    """戳脸: 脸颊鼓起 鼓腮帮子(用 sx 局部膨胀近似)"""
    return Action(
        "鼓腮", 1.8, priority=Priority.CLICK, fade=0.1, tag="click_cheek",
        tracks={
            "sx": T((0.0, 1.0), (0.15, 1.075), (0.55, 1.06), (0.8, 1.02), (1.0, 1.0), easing="back"),
            "sy": T((0.0, 1.0), (0.15, 0.975), (0.55, 0.978), (0.8, 0.995), (1.0, 1.0), easing="back"),
            "eye_open": T((0.0, 1.0), (0.15, 0.75), (0.6, 0.8), (1.0, 1.0), easing="out"),
            "head_y": T((0.0, 0.0), (0.15, 2), (0.6, 1), (1.0, 0.0), easing="out"),
            "blush": T((0.0, 0.25), (0.15, 1.0), (0.7, 0.8), (1.0, 0.3), easing="out"),
        })


def click_cheek_startle():
    """受惊后仰 + 睁大眼睛"""
    return Action(
        "受惊", 1.2, priority=Priority.CLICK, fade=0.06, tag="click_cheek",
        tracks={
            "y": T((0.0, 0.0), (0.12, -9), (0.45, -4), (1.0, 0.0), easing="back"),
            "rot": T((0.0, 0.0), (0.12, -8), (0.5, -3), (1.0, 0.0), easing="back"),
            "sx": T((0.0, 1.0), (0.12, 1.06), (1.0, 1.0), easing="out"),
            "sy": T((0.0, 1.0), (0.12, 0.94), (1.0, 1.0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.1, 1.35), (0.55, 1.2), (1.0, 1.0), easing="out"),
            "eye_y": T((0.0, 0.0), (0.12, -0.3), (1.0, 0.0), easing="out"),
            "blush": T((0.0, 0.2), (0.12, 0.55), (1.0, 0.25)),
        })


def click_cheek_swat():
    """轻轻拍开你的手"""
    return Action(
        "拍开", 1.3, priority=Priority.CLICK, fade=0.08, tag="click_cheek",
        tracks={
            "x": T((0.0, 0.0), (0.12, -8), (0.3, 5), (0.5, -3), (0.7, 2), (1.0, 0.0), easing="out"),
            "rot": T((0.0, 0.0), (0.15, 9), (0.4, -6), (0.65, 4), (1.0, 0.0), easing="out"),
            "head_r": T((0.0, 0.0), (0.15, -7), (0.5, 4), (1.0, 0.0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.15, 0.8), (0.5, 0.9), (1.0, 1.0)),
            "blush": T((0.0, 0.25), (0.2, 0.7), (1.0, 0.3)),
        })


def click_cheek_smirk():
    """歪嘴轻笑"""
    return Action(
        "轻笑", 1.6, priority=Priority.CLICK, fade=0.15, tag="click_cheek",
        tracks={
            "head_r": T((0.0, 0.0), (0.25, 8), (0.65, 6), (1.0, 0.0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.25, 0.55), (0.65, 0.5), (1.0, 1.0), easing="out"),
            "eye_x": T((0.0, 0.0), (0.25, 0.5), (0.7, 0.45), (1.0, 0.0), easing="out"),
            "blush": T((0.0, 0.2), (0.3, 0.6), (1.0, 0.3)),
            "x": T((0.0, 0.0), (0.25, 2), (1.0, 0.0), easing="out"),
        })


# ---------------------------------------------------------------- 点击: 身体
def click_body_hop():
    """原地蹦一下"""
    return Action(
        "蹦跳", 1.0, priority=Priority.CLICK, fade=0.08, tag="click_body",
        tracks={
            "y": T((0.0, 0.0), (0.1, 5), (0.3, -22), (0.62, 0), (0.75, -6),
                   (0.88, 0), (1.0, 0), easing="out"),
            "sy": T((0.0, 1.0), (0.1, 1.06), (0.28, 0.94), (0.62, 1.08),
                    (0.8, 0.98), (1.0, 1.0), easing="out"),
            "sx": T((0.0, 1.0), (0.1, 0.95), (0.28, 1.05), (0.62, 0.94),
                    (0.8, 1.01), (1.0, 1.0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.25, 0.3), (0.6, 0.5), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.2), (0.3, 0.7), (1.0, 0.3)),
        })


def click_body_spin():
    """原地转圈"""
    return Action(
        "转圈", 1.5, priority=Priority.CLICK, fade=0.1, tag="click_body",
        tracks={
            "sx": T((0.0, 1.0), (0.25, 0.15), (0.5, -1.0), (0.75, 0.15), (1.0, 1.0), easing="inout"),
            "y": T((0.0, 0.0), (0.25, -6), (0.5, -8), (0.75, -6), (1.0, 0.0), easing="inout"),
            "rot": T((0.0, 0.0), (0.25, -6), (0.75, 6), (1.0, 0.0), easing="inout"),
            "eye_open": T((0.0, 1.0), (0.4, 0.45), (0.8, 0.7), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.25), (0.5, 0.75), (1.0, 0.35)),
        })


def click_body_bow():
    """鞠躬问好"""
    return Action(
        "鞠躬", 1.6, priority=Priority.CLICK, fade=0.12, tag="click_body",
        tracks={
            "sy": T((0.0, 1.0), (0.3, 0.9), (0.55, 0.885), (0.8, 0.97), (1.0, 1.0), easing="out"),
            "head_y": T((0.0, 0.0), (0.3, 8), (0.55, 9), (0.8, 2), (1.0, 0.0), easing="out"),
            "head_r": T((0.0, 0.0), (0.3, 3), (0.55, 3), (1.0, 0.0), easing="out"),
            "y": T((0.0, 0.0), (0.3, 3), (0.55, 4), (0.8, 1), (1.0, 0.0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.3, 0.25), (0.7, 0.4), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.2), (0.4, 0.55), (1.0, 0.3)),
        })


def click_body_hug():
    """张开双臂求抱抱(用水平拉宽近似)"""
    return Action(
        "求抱抱", 2.0, priority=Priority.CLICK, fade=0.15, tag="click_body",
        tracks={
            "sx": T((0.0, 1.0), (0.25, 1.11), (0.7, 1.07), (1.0, 1.0), easing="back"),
            "sy": T((0.0, 1.0), (0.25, 0.965), (0.7, 0.98), (1.0, 1.0), easing="back"),
            "y": T((0.0, 0.0), (0.25, -4), (0.6, -2), (1.0, 0.0), easing="out"),
            "head_r": T((0.0, 0.0), (0.3, -5), (0.65, 5), (1.0, 0.0), easing="inout"),
            "eye_open": T((0.0, 1.0), (0.25, 1.2), (0.7, 1.1), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.3), (0.3, 0.85), (1.0, 0.4)),
        })


# ---------------------------------------------------------------- 连点骚动
def rapid_panic():
    """慌乱躲闪 左右扭动"""
    return Action(
        "慌乱", 1.4, priority=Priority.CLICK, fade=0.06, tag="rapid",
        tracks={
            "x": T((0.0, 0.0), (0.1, -9), (0.25, 8), (0.4, -7), (0.55, 6),
                   (0.7, -4), (0.85, 3), (1.0, 0), easing="out"),
            "rot": T((0.0, 0.0), (0.12, -7), (0.3, 7), (0.5, -6), (0.7, 4), (1.0, 0), easing="out"),
            "head_r": T((0.0, 0.0), (0.12, 9), (0.35, -11), (0.6, 8), (1.0, 0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.15, 1.3), (0.6, 1.15), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.25), (0.3, 0.75), (1.0, 0.3)),
        })


def rapid_angry():
    """佯装生气叉腰"""
    return Action(
        "佯怒", 1.8, priority=Priority.CLICK, fade=0.1, tag="rapid",
        tracks={
            "sx": T((0.0, 1.0), (0.2, 1.06), (0.75, 1.04), (1.0, 1.0), easing="back"),
            "head_r": T((0.0, 0.0), (0.2, -4), (0.5, -6), (0.8, 3), (1.0, 0), easing="inout"),
            "eye_open": T((0.0, 1.0), (0.2, 0.5), (0.75, 0.55), (1.0, 1.0), easing="out"),
            "y": T((0.0, 0.0), (0.2, -3), (0.5, 0), (0.7, -2), (1.0, 0), easing="out"),
            "blush": T((0.0, 0.3), (0.2, 0.9), (0.8, 0.7), (1.0, 0.35), easing="out"),
            "rot": T((0.0, 0.0), (0.25, -3), (0.6, 3), (1.0, 0), easing="inout"),
        })


def rapid_dizzy():
    """头晕转圈 眼冒金星"""
    return Action(
        "头晕", 2.6, priority=Priority.CLICK, fade=0.1, tag="rapid",
        tracks={
            "rot": T((0.0, 0.0), (0.2, -12), (0.45, 12), (0.7, -8), (0.9, 4), (1.0, 0), easing="inout"),
            "head_r": T((0.0, 0.0), (0.2, 14), (0.45, -14), (0.7, 9), (1.0, 0), easing="inout"),
            "eye_open": T((0.0, 1.0), (0.25, 0.2), (0.55, 0.15), (0.85, 0.5), (1.0, 1.0), easing="out"),
            "y": T((0.0, 0.0), (0.3, 5), (0.7, 3), (1.0, 0), easing="out"),
            "sx": T((0.0, 1.0), (0.3, 1.05), (0.7, 1.03), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.3), (0.5, 0.9), (1.0, 0.35)),
        })


def rapid_flee():
    """假装逃跑后退"""
    return Action(
        "逃跑", 1.6, priority=Priority.CLICK, fade=0.08, tag="rapid",
        tracks={
            "x": T((0.0, 0.0), (0.25, -26), (0.6, -22), (1.0, -24), easing="out"),
            "y": T((0.0, 0.0), (0.12, -7), (0.3, 0), (0.45, -6), (0.62, 0),
                   (0.78, -5), (1.0, 0), easing="out"),
            "rot": T((0.0, 0.0), (0.25, -6), (1.0, -4), easing="out"),
            "head_r": T((0.0, 0.0), (0.3, 12), (0.7, 8), (1.0, 6), easing="out"),
            "eye_open": T((0.0, 1.0), (0.2, 1.25), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.3), (0.3, 0.8), (1.0, 0.5)),
        })


# ---------------------------------------------------------------- 拖拽
def drag_lifted():
    """被拎起: 双脚悬空 慌张蹬腿"""
    return Action(
        "被拎起", 0.7, loop=True, priority=Priority.DRAG, fade=0.1, tag="drag",
        tracks={
            "rot": loopT((0.0, -6.0), (0.5, 6.0), (1.0, -6.0), easing="inout"),
            "sy": loopT((0.0, 1.03), (0.5, 0.98), (1.0, 1.03), easing="inout"),
            "head_y": loopT((0.0, -2.0), (0.5, 2.0), (1.0, -2.0), easing="inout"),
            "eye_open": loopT((0.0, 1.25), (0.5, 1.15), (1.0, 1.25), easing="inout"),
            "blush": loopT((0.0, 0.55), (1.0, 0.55)),
            "y": -8.0,
        })


def drag_settle_stagger():
    """落地踉跄站稳"""
    return Action(
        "踉跄", 1.3, priority=Priority.DRAG, fade=0.1, tag="drag",
        tracks={
            "x": T((0.0, 0.0), (0.15, 7), (0.35, -5), (0.55, 4), (0.75, -2), (1.0, 0), easing="out"),
            "y": T((0.0, -6), (0.18, 4), (0.4, 0), (0.6, -2), (1.0, 0), easing="out"),
            "rot": T((0.0, 4), (0.2, -8), (0.45, 5), (0.7, -3), (1.0, 0), easing="out"),
            "sy": T((0.0, 1.02), (0.2, 0.94), (0.45, 1.02), (0.7, 0.99), (1.0, 1.0), easing="out"),
            "eye_open": T((0.0, 1.3), (0.5, 0.9), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.5), (0.5, 0.6), (1.0, 0.3)),
        })


def drag_settle_fall():
    """摔倒坐地上"""
    return Action(
        "摔倒", 2.0, priority=Priority.DRAG, fade=0.08, tag="drag",
        tracks={
            "y": T((0.0, -6), (0.25, 8), (0.5, 10), (0.85, 10), (1.0, 8), easing="bounce"),
            "sy": T((0.0, 1.02), (0.25, 0.86), (0.5, 0.88), (0.9, 0.9), (1.0, 0.92), easing="bounce"),
            "sx": T((0.0, 1.0), (0.25, 1.13), (0.5, 1.1), (1.0, 1.08), easing="bounce"),
            "rot": T((0.0, 3), (0.25, -9), (0.6, -7), (1.0, -6), easing="out"),
            "head_r": T((0.0, 0.0), (0.3, 8), (1.0, 5), easing="out"),
            "eye_open": T((0.0, 1.3), (0.3, 0.35), (0.7, 0.5), (1.0, 0.6), easing="out"),
            "blush": T((0.0, 0.5), (0.3, 0.85), (1.0, 0.5)),
        })


def drag_edge_peek():
    """拖到边缘: 扒住边框探头(挂件模式)"""
    return Action(
        "扒边探头", 1.2, loop=True, priority=Priority.DRAG, fade=0.2, tag="drag",
        tracks={
            "head_x": loopT((0.0, 0.0), (0.5, -4.0), (1.0, 0.0), easing="inout"),
            "head_y": loopT((0.0, 3.0), (0.5, 1.0), (1.0, 3.0), easing="inout"),
            "eye_x": loopT((0.0, 0.6), (0.5, 0.75), (1.0, 0.6), easing="inout"),
            "rot": loopT((0.0, 4.0), (0.5, 6.0), (1.0, 4.0), easing="inout"),
            "eye_open": loopT((0.0, 1.1), (0.5, 1.0), (1.0, 1.1)),
            "blush": loopT((0.0, 0.4), (1.0, 0.4)),
        })


def drag_tidy_up():
    """拖拽结束静置: 拍拍衣服整理仪容"""
    return Action(
        "整理仪容", 2.2, priority=Priority.DRAG, fade=0.2, tag="drag",
        tracks={
            "sx": T((0.0, 1.0), (0.2, 0.975), (0.45, 1.02), (0.7, 0.99), (1.0, 1.0), easing="out"),
            "sy": T((0.0, 1.0), (0.2, 1.02), (0.45, 0.985), (0.7, 1.005), (1.0, 1.0), easing="out"),
            "head_r": T((0.0, 0.0), (0.2, -6), (0.5, 6), (0.8, -3), (1.0, 0), easing="inout"),
            "y": T((0.0, 0.0), (0.25, 2), (0.6, 1), (1.0, 0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.3, 0.5), (0.7, 0.7), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.35), (0.5, 0.4), (1.0, 0.25)),
        })


# ---------------------------------------------------------------- 情绪
def emote_happy():
    """开心: 蹦跳 + 转圈 + 爱心"""
    return Action(
        "开心", 2.2, priority=Priority.EMOTE, fade=0.12, tag="emote",
        tracks={
            "y": T((0.0, 0.0), (0.14, 4), (0.3, -18), (0.46, 0), (0.6, -12),
                   (0.76, 0), (0.9, -5), (1.0, 0), easing="out"),
            "sy": T((0.0, 1.0), (0.14, 1.06), (0.3, 0.93), (0.46, 1.07),
                    (0.62, 0.95), (0.78, 1.05), (1.0, 1.0), easing="out"),
            "sx": T((0.0, 1.0), (0.14, 0.95), (0.3, 1.06), (0.46, 0.94),
                    (0.62, 1.04), (0.78, 0.97), (1.0, 1.0), easing="out"),
            "rot": T((0.0, 0.0), (0.3, -5), (0.7, 5), (1.0, 0), easing="inout"),
            "eye_open": T((0.0, 1.0), (0.25, 0.2), (0.5, 0.25), (0.8, 0.85), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.4), (0.3, 0.95), (1.0, 0.45)),
        })


def emote_happy_wave():
    """开心挥手 / 比耶"""
    return Action(
        "比耶", 1.6, priority=Priority.EMOTE, fade=0.12, tag="emote",
        tracks={
            "rot": T((0.0, 0.0), (0.15, 6), (0.4, -5), (0.65, 4), (1.0, 0), easing="out"),
            "x": T((0.0, 0.0), (0.15, 5), (0.5, 3), (1.0, 0), easing="out"),
            "head_r": T((0.0, 0.0), (0.2, 8), (0.65, 6), (1.0, 0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.2, 0.28), (0.7, 0.35), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.4), (0.3, 0.9), (1.0, 0.45)),
        })


def emote_surprised():
    """惊讶: 后仰 + 睁大眼 + 捂嘴"""
    return Action(
        "惊讶", 1.4, priority=Priority.EMOTE, fade=0.05, tag="emote",
        tracks={
            "y": T((0.0, 0.0), (0.12, -10), (0.45, -6), (1.0, 0), easing="back"),
            "rot": T((0.0, 0.0), (0.12, -7), (0.5, -3), (1.0, 0), easing="back"),
            "sy": T((0.0, 1.0), (0.12, 1.04), (1.0, 1.0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.1, 1.5), (0.5, 1.35), (0.85, 1.05), (1.0, 1.0), easing="out"),
            "eye_y": T((0.0, 0.0), (0.12, -0.35), (1.0, 0), easing="out"),
            "blush": T((0.0, 0.25), (0.15, 0.8), (1.0, 0.3)),
        })


def emote_sad():
    """委屈: 耷拉肩膀 + 低头 + 小声叹气"""
    return Action(
        "委屈", 2.8, priority=Priority.EMOTE, fade=0.35, tag="emote",
        tracks={
            "head_y": T((0.0, 0.0), (0.3, 9), (0.75, 8), (1.0, 0), easing="inout"),
            "head_r": T((0.0, 0.0), (0.3, -5), (0.75, -4), (1.0, 0), easing="inout"),
            "sy": T((0.0, 1.0), (0.3, 0.955), (0.75, 0.96), (1.0, 1.0), easing="inout"),
            "sx": T((0.0, 1.0), (0.3, 1.025), (0.75, 1.03), (1.0, 1.0), easing="inout"),
            "y": T((0.0, 0.0), (0.3, 4), (0.55, 5), (0.7, 1), (0.85, 3), (1.0, 0), easing="inout"),
            "eye_open": T((0.0, 1.0), (0.3, 0.45), (0.75, 0.42), (1.0, 1.0), easing="inout"),
            "eye_y": T((0.0, 0.0), (0.3, 0.35), (0.75, 0.3), (1.0, 0), easing="inout"),
            "blush": T((0.0, 0.15), (0.4, 0.45), (1.0, 0.2)),
        })


def emote_angry():
    """小生气: 叉腰 + 鼓脸 + 扭头 + 跺脚"""
    return Action(
        "生气", 2.4, priority=Priority.EMOTE, fade=0.15, tag="emote",
        tracks={
            "head_r": T((0.0, 0.0), (0.2, 20), (0.65, 18), (1.0, 0), easing="out"),
            "x": T((0.0, 0.0), (0.2, 5), (0.65, 4), (1.0, 0), easing="out"),
            "sx": T((0.0, 1.0), (0.2, 1.07), (0.65, 1.06), (1.0, 1.0), easing="back"),
            "y": T((0.0, 0.0), (0.2, -2), (0.4, 0), (0.55, -3), (0.7, 0),
                   (0.82, -3), (1.0, 0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.2, 0.42), (0.7, 0.45), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.3), (0.25, 0.95), (0.75, 0.85), (1.0, 0.35), easing="out"),
        })


def emote_shy_cover():
    """害羞: 捂脸 + 转身背对 + 偷瞟"""
    return Action(
        "捂脸", 2.6, priority=Priority.EMOTE, fade=0.18, tag="emote",
        tracks={
            "sx": T((0.0, 1.0), (0.25, 0.92), (0.6, 0.94), (1.0, 1.0), easing="inout"),
            "rot": T((0.0, 0.0), (0.25, -9), (0.65, -7), (1.0, 0), easing="inout"),
            "head_r": T((0.0, 0.0), (0.25, -7), (0.65, -5), (1.0, 0), easing="inout"),
            "eye_open": T((0.0, 1.0), (0.25, 0.15), (0.55, 0.12), (0.8, 0.7), (1.0, 1.0), easing="inout"),
            "eye_x": T((0.0, 0.0), (0.3, -0.7), (0.6, -0.6), (0.85, 0.5), (1.0, 0), easing="inout"),
            "blush": T((0.0, 0.4), (0.3, 1.0), (1.0, 0.4)),
        })


# ---------------------------------------------------------------- 自主行为
def auto_walk(steps=4, direction=-1):
    """自主散步(位移由外层控制, 这里做步态)"""
    return Action(
        "散步", 1.0, loop=True, priority=Priority.AUTONOMOUS, fade=0.25, tag="walk",
        tracks={
            "y":     loopT((0.0, 0.0), (0.25, -5.0), (0.5, 0.0), (0.75, -5.0), (1.0, 0.0), easing="inout"),
            "rot":   loopT((0.0, -2.5 * direction), (0.25, 0.0), (0.5, 2.5 * direction),
                           (0.75, 0.0), (1.0, -2.5 * direction), easing="inout"),
            "sy":    loopT((0.0, 1.01), (0.25, 0.985), (0.5, 1.01), (0.75, 0.985), (1.0, 1.01), easing="inout"),
            "sx":    loopT((0.0, 0.99), (0.25, 1.012), (0.5, 0.99), (0.75, 1.012), (1.0, 0.99), easing="inout"),
            "head_r": loopT((0.0, 2.0 * direction), (0.5, -2.0 * direction), (1.0, 2.0 * direction), easing="inout"),
            "eye_open": loopT((0.0, 1.0), (0.5, 0.92), (1.0, 1.0), easing="inout"),
            "blush": loopT((0.0, 0.25), (1.0, 0.25)),
        })


def auto_gaze():
    """走到边角停下眺望"""
    return Action(
        "眺望", 3.0, loop=True, priority=Priority.AUTONOMOUS, fade=0.4, tag="look",
        tracks={
            "eye_y": loopT((0.0, -0.45), (0.5, -0.55), (1.0, -0.45), easing="inout"),
            "eye_x": loopT((0.0, 0.3), (0.5, 0.45), (1.0, 0.3), easing="inout"),
            "head_r": loopT((0.0, -2.0), (0.5, 2.0), (1.0, -2.0), easing="inout"),
            "sy": loopT((0.0, 1.0), (0.5, 1.012), (1.0, 1.0), easing="inout"),
            "blush": loopT((0.0, 0.2), (1.0, 0.2)),
        })


def auto_sit():
    """坐下休息"""
    return Action(
        "坐下", 0.55, priority=Priority.AUTONOMOUS, fade=0.25, tag="pose",
        tracks={
            "y": T((0.0, 0.0), (1.0, 9.0), easing="out"),
            "sy": T((0.0, 1.0), (1.0, 0.9), easing="out"),
            "sx": T((0.0, 1.0), (1.0, 1.07), easing="out"),
            "head_y": T((0.0, 0.0), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.2), (1.0, 0.28)),
        })


def auto_squat():
    """蹲下"""
    return Action(
        "蹲下", 0.55, priority=Priority.AUTONOMOUS, fade=0.22, tag="pose",
        tracks={
            "y": T((0.0, 0.0), (1.0, 14.0), easing="out"),
            "sy": T((0.0, 1.0), (1.0, 0.82), easing="out"),
            "sx": T((0.0, 1.0), (1.0, 1.11), easing="out"),
            "eye_open": T((0.0, 1.0), (1.0, 0.9), easing="out"),
        })


def auto_sit_observe():
    """蹲下观察桌面"""
    return Action(
        "观察", 1.8, loop=True, priority=Priority.AUTONOMOUS, fade=0.3, tag="pose",
        tracks={
            "y": loopT((0.0, 14.0), (1.0, 14.0)),
            "sy": loopT((0.0, 0.82), (1.0, 0.82)),
            "sx": loopT((0.0, 1.11), (1.0, 1.11)),
            "head_r": loopT((0.0, -6.0), (0.5, 6.0), (1.0, -6.0), easing="inout"),
            "eye_y": loopT((0.0, 0.5), (0.5, 0.6), (1.0, 0.5), easing="inout"),
            "eye_open": loopT((0.0, 1.15), (0.5, 1.1), (1.0, 1.15)),
            "blush": loopT((0.0, 0.3), (1.0, 0.3)),
        })


def auto_peekaboo_out():
    """躲猫猫: 移出画面"""
    return Action(
        "躲起来", 0.6, priority=Priority.EMOTE, fade=0.1, tag="egg",
        tracks={
            "alpha": T((0.0, 1.0), (1.0, 0.0), easing="out"),
            "sx": T((0.0, 1.0), (1.0, 0.7), easing="out"),
            "sy": T((0.0, 1.0), (1.0, 0.7), easing="out"),
            "eye_open": T((0.0, 1.0), (1.0, 0.0), easing="out"),
        })


def auto_peekaboo_in():
    """躲猫猫: 探头出现"""
    return Action(
        "探头出现", 0.7, priority=Priority.EMOTE, fade=0.05, tag="egg",
        tracks={
            "alpha": T((0.0, 0.0), (0.6, 1.0), (1.0, 1.0), easing="out"),
            "sx": T((0.0, 0.7), (0.7, 1.08), (1.0, 1.0), easing="back"),
            "sy": T((0.0, 0.7), (0.7, 1.06), (1.0, 1.0), easing="back"),
            "y": T((0.0, 6.0), (0.7, -4.0), (1.0, 0.0), easing="out"),
            "eye_open": T((0.0, 0.2), (0.5, 1.3), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.4), (0.7, 0.8), (1.0, 0.35)),
        })


def auto_dance():
    """跳舞(配合音乐)"""
    return Action(
        "跳舞", 1.2, loop=True, priority=Priority.EMOTE, fade=0.2, tag="egg",
        tracks={
            "x":   loopT((0.0, 0.0), (0.25, 11.0), (0.5, 0.0), (0.75, -11.0), (1.0, 0.0), easing="inout"),
            "y":   loopT((0.0, 0.0), (0.12, -7.0), (0.25, 0.0), (0.37, -7.0),
                         (0.5, 0.0), (0.62, -7.0), (0.75, 0.0), (0.87, -7.0), (1.0, 0.0), easing="inout"),
            "rot": loopT((0.0, -7.0), (0.25, 0.0), (0.5, 7.0), (0.75, 0.0), (1.0, -7.0), easing="inout"),
            "head_r": loopT((0.0, 8.0), (0.5, -8.0), (1.0, 8.0), easing="inout"),
            "sx":  loopT((0.0, 1.03), (0.5, 0.97), (1.0, 1.03), easing="inout"),
            "sy":  loopT((0.0, 0.97), (0.5, 1.03), (1.0, 0.97), easing="inout"),
            "eye_open": loopT((0.0, 0.4), (0.5, 0.35), (1.0, 0.4), easing="inout"),
            "blush": loopT((0.0, 0.7), (1.0, 0.7)),
        })


def auto_salute():
    """敬礼"""
    return Action(
        "敬礼", 1.4, priority=Priority.EMOTE, fade=0.12, tag="pose",
        tracks={
            "head_r": T((0.0, 0.0), (0.25, 7), (0.6, 6), (1.0, 0), easing="out"),
            "y": T((0.0, 0.0), (0.2, -3), (0.6, -2), (1.0, 0), easing="out"),
            "sy": T((0.0, 1.0), (0.2, 1.02), (1.0, 1.0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.25, 0.3), (0.6, 0.35), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.25), (0.4, 0.6), (1.0, 0.3)),
        })


def auto_show_pose():
    """展示 pose / 单脚跳跃旋转"""
    return Action(
        "展示", 2.0, priority=Priority.EMOTE, fade=0.15, tag="pose",
        tracks={
            "y": T((0.0, 0.0), (0.2, 4), (0.4, -20), (0.6, -6), (0.75, -14), (1.0, 0), easing="out"),
            "rot": T((0.0, 0.0), (0.2, 0), (0.6, -12), (0.8, 8), (1.0, 0), easing="inout"),
            "sy": T((0.0, 1.0), (0.2, 1.07), (0.4, 0.93), (0.6, 1.05), (1.0, 1.0), easing="out"),
            "sx": T((0.0, 1.0), (0.2, 0.95), (0.4, 1.06), (0.6, 0.97), (1.0, 1.0), easing="out"),
            "head_r": T((0.0, 0.0), (0.4, 10), (0.7, 8), (1.0, 0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.35, 1.25), (0.7, 1.1), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.3), (0.4, 0.85), (1.0, 0.4)),
        })


def auto_goodbye():
    """挥手告别"""
    return Action(
        "告别", 2.0, priority=Priority.EMOTE, fade=0.15, tag="eggs",
        tracks={
            "rot": T((0.0, 0.0), (0.15, 5), (0.3, -4), (0.45, 5), (0.6, -4),
                     (0.75, 3), (1.0, 0), easing="inout"),
            "x": T((0.0, 0.0), (0.2, 4), (0.7, 2), (1.0, 0), easing="out"),
            "head_r": T((0.0, 0.0), (0.25, 7), (0.7, 5), (1.0, 0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.25, 0.3), (0.7, 0.4), (1.0, 1.0), easing="out"),
            "blush": T((0.0, 0.35), (0.4, 0.8), (1.0, 0.4)),
        })


def auto_typing_watch():
    """检测到打字: 托腮静静看着"""
    return Action(
        "托腮看着", 3.0, loop=True, priority=Priority.AUTONOMOUS, fade=0.5, tag="companion",
        tracks={
            "head_r": loopT((0.0, 6.0), (0.5, 8.0), (1.0, 6.0), easing="inout"),
            "head_y": loopT((0.0, 2.0), (0.5, 3.0), (1.0, 2.0), easing="inout"),
            "sx": loopT((0.0, 0.99), (1.0, 0.99)),
            "sy": loopT((0.0, 1.0), (0.5, 1.012), (1.0, 1.0), easing="inout"),
            "eye_open": loopT((0.0, 0.85), (0.5, 0.8), (1.0, 0.85), easing="inout"),
            "eye_x": loopT((0.0, 0.35), (0.5, 0.5), (1.0, 0.35), easing="inout"),
            "blush": loopT((0.0, 0.3), (1.0, 0.3)),
        })


def auto_coffee():
    """长时间操作: 叹气 + 递咖啡"""
    return Action(
        "递咖啡", 3.2, priority=Priority.EMOTE, fade=0.25, tag="companion",
        tracks={
            "sy": T((0.0, 1.0), (0.15, 1.02), (0.35, 0.965), (0.55, 1.02),
                    (0.8, 1.0), (1.0, 1.0), easing="inout"),
            "head_y": T((0.0, 0.0), (0.15, -2), (0.4, 5), (0.7, -3), (1.0, 0), easing="inout"),
            "x": T((0.0, 0.0), (0.35, 0), (0.6, 9), (0.85, 6), (1.0, 0), easing="out"),
            "rot": T((0.0, 0.0), (0.35, 0), (0.6, 6), (0.85, 4), (1.0, 0), easing="out"),
            "eye_open": T((0.0, 1.0), (0.35, 0.35), (0.7, 0.95), (0.88, 0.6), (1.0, 1.0), easing="inout"),
            "blush": T((0.0, 0.2), (0.5, 0.6), (1.0, 0.3)),
        })


def transition_stand():
    """回到站立(所有姿态类动作的收尾)"""
    return Action(
        "站立", 0.5, priority=Priority.IDLE, fade=0.3, tag="pose",
        tracks={
            "y": T((0.0, 0.0), (1.0, 0.0), easing="out"),
            "sy": T((0.0, 1.0), (1.0, 1.0), easing="out"),
            "sx": T((0.0, 1.0), (1.0, 1.0), easing="out"),
            "rot": T((0.0, 0.0), (1.0, 0.0), easing="out"),
            "head_r": T((0.0, 0.0), (1.0, 0.0), easing="out"),
            "head_y": T((0.0, 0.0), (1.0, 0.0), easing="out"),
            "x": T((0.0, 0.0), (1.0, 0.0), easing="out"),
            "eye_open": T((0.0, 1.0), (1.0, 1.0)),
            "blush": T((0.0, 0.0), (1.0, 0.15)),
            "alpha": T((0.0, 1.0), (1.0, 1.0)),
        })
