# -*- coding: utf-8 -*-
"""
部件清单与抠图参数 —— 单一事实来源

每个部件的背景类型不同(有的AI画了棋盘格, 有的是纯亮底),
统一用"亮+低饱和+从边界连通"判定, 参数逐件微调。
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(ROOT, "身体组件")
PARTS_DIR = os.path.join(ROOT, "layers", "parts")

# key: 输出名
#   file        源文件名
#   mode        "flood" 从边界连通判定背景 / "key" 全局按"暗于或饱和于背景"算alpha
#   period      是否要求"棋盘格周期性"
#   hi_lum      亮度下限, 高于此值才可能是背景
#   hi_sat      饱和度上限, 低于此值才可能是背景
#   lo_lum_off  过渡带宽度: 比背景暗这么多就算完全不透明
#   keep_small  是否保留小连通块(眼睛/嘴/围巾的小熊星星)
PARTS = {
    "head":      dict(file="头.png",     mode="flood", period=True,  hi_lum=205, hi_sat=12, erode=3, feather=1.6),
    "hat":       dict(file="帽子.png",   mode="flood", period=True,  hi_lum=210, hi_sat=12, erode=2, close_px=90),
    "eye":       dict(file="眼睛.png",   mode="flood", period=False, hi_lum=214, hi_sat=14, erode=1, feather=1.0),
    "mouth":     dict(file="嘴.png",     mode="lum",   floor_off=34, ramp=76, erode=2, feather=1.2),
    "body":      dict(file="躯干.png",   mode="flood", period=True,  hi_lum=208, hi_sat=9,  erode=3, feather=1.6),
    "scarf":     dict(file="围巾.png",   mode="flood", period=False, hi_lum=232, hi_sat=7,  erode=2, feather=1.4),
    "arm_l":     dict(file="左臂.png",   mode="lum",   floor_off=32, ramp=80, erode=3, feather=1.6),
    "foot_l":    dict(file="左脚.png",   mode="sat",   sat_off=18, sat_ramp=40, erode=2, feather=1.4),
    "body_back": dict(file="背部..png",  mode="flood", period=True,  hi_lum=205, hi_sat=12, erode=3, feather=1.6),
}

# 需要再生成一张左右镜像的部件
MIRROR = {"arm_l": "arm_r", "foot_l": "foot_r"}


def src_path(key):
    return os.path.join(SRC_DIR, PARTS[key]["file"])


def out_path(key):
    return os.path.join(PARTS_DIR, key + ".png")
