# -*- coding: utf-8 -*-
"""
从一张定稿立绘切出骨骼动画用的图层（取代"九张独立部件图拼装"）。

为什么换做法:
  独立生成的部件图彼此不在同一坐标系 —— 相机角度、比例、姿态、光照全不同，
  拼装只能平移/缩放/裁切，修不了长宽比也修不了视角，必然错位。
  而**同一张图里切出来的图层**天然共享透视、比例、光照，拼装零误差。

核心约定:
  每个图层都保持**全画布尺寸**，位置信息编码在图层自身里。
  => 不需要站位表，不需要装配参数，合成 = 按顺序 alpha_composite。

图层 z 序（后 -> 前）:
  body -> foot_l -> foot_r -> arm_l -> arm_r -> head
       -> eye_l -> eye_r -> iris_l -> iris_r -> mouth -> scarf -> hat
 
抠层流程:
  前 -> 后 逐层取出，每取出一层就把该区域从工作画布上"补掉"（扩散补绘），
  于是后一层拿到的画布已经近似"它前面那一层不存在"的样子。
  补绘用的已知像素**只取角色不透明处**，否则帽子顶上的洞会被背景拉成半透明。
"""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rig_params import EYE_ELL, IRIS_ELL, BODY_TOP  # noqa: E402

SRC = os.path.join(ROOT, "assets", "front.png")
OUT = os.path.join(ROOT, "rig")

# ---------------------------------------------------------------- 可调参数
# 全部用"内容框归一化坐标"：0..1，x 向右，y 向下
# ★★ 内容框 2026-09-24 由 588x1102 变为 622x1108（修素材裁切）⇒ 全部数值已按
#    x' = 0.069132 + 0.945338x ,  y' = 0.002587 + 0.996022y  折算过。
#    **x 不是纯平移**，所以 `1.0 - x` 这种镜像写法不再成立（见 arm_x_lo/hi）。
P = {
    # 帽子：从最顶端逐列下灌，遇到超过 hat_gap 的暗段就停（头发是暗的，会挡住灌入）
    "hat_lum": float(os.environ.get("HAT_LUM", 138)),
    "hat_ymax": 0.4010,
    "hat_gap": float(os.environ.get("HAT_GAP", 20)),
    # 拟合曲线微微下放，兜住帽檐那圈卷边；下方是刘海的话会被 hair_dark 剔除，不会吃进头发
    "hat_margin": float(os.environ.get("HAT_MARGIN", 8)),
    # 眼睛/虹膜不用这里的参数 —— 它们是"实量椭圆"，见 rig_params.py
    # 嘴：框内暗像素
    "mouth_box": (0.4454, 0.3970, 0.5739, 0.4548),
    "mouth_lum": float(os.environ.get("MOUTH_LUM", 172)),
    # 头：内容框上部，扣掉帽/眼/嘴/臂/围巾
    "head_ymax": 0.4976,
    # 臂：暗色 + 横向超出身体（上界要低于两侧头发的下缘，否则会带一缕头发出走）
    "arm_ymin": 0.4986, "arm_ymax": 0.7197,
    # ★ 左右臂**各给一个独立界**（旧写法是 x < arm_x 与 x > 1-arm_x，隐含内容框左右对称）。
    #   新内容框左边多出 43px 的鳍/帽檐、右边少了 9px 阴影 ⇒ 不对称，镜像写法会把右臂判据
    #   从 0.865 挪到 0.781（多吃进 84px 宽的躯干），必须拆开。
    "arm_x_lo": float(os.environ.get("ARM_X_LO", 0.2185)),
    "arm_x_hi": float(os.environ.get("ARM_X_HI", 0.8651)),
    # 脚：下部暖黄
    "foot_ymin": 0.8412,
    # 围巾：中部暖白
    "scarf_ymin": 0.3930, "scarf_ymax": 0.8313,
    # 围巾实测 RGB(208,206,194) rb=14；肚皮 rb=4；脸颊皮肤 rb=41。
    # 所以 rb 必须**双边**卡：下界排除肚皮，上界排除皮肤。
    "scarf_lum": float(os.environ.get("SCARF_LUM", 182)),
    "scarf_rb_lo": float(os.environ.get("SCARF_RB_LO", 8)),
    "scarf_rb_hi": float(os.environ.get("SCARF_RB_HI", 30)),
    # 围巾是多块连通的外形（脖圈 + 两条垂带），必须多点取种子再并起来，
    # 只用"最大连通块"会只切出一条垂带。
    "scarf_seeds": [(0.4473, 0.6799), (0.6600, 0.6998), (0.6127, 0.5285)],
    "head_seed": (0.2582, 0.3512),       # 左侧头发上的一点
    # 补绘收尾：全分辨率最近邻修正的迭代次数 + 之后的平滑次数
    "fine_fill": float(os.environ.get("FINE_FILL", 0)),
    "fine_smooth": float(os.environ.get("FINE_SMOOTH", 0)),
}

# 后 -> 前
# 眼睛拆成两层：**眼（睫毛+眼白+虹膜）** 负责眨眼（纵向压扁）与跟随转头；
# **虹膜（含瞳孔）** 单独一层、排在最前，负责视线移动（只动虹膜才是真的"看"）。
# 若把整个"眼"平移做视线，睫毛和眼白会一起跑，一眼就穿帮。
ORDER = ["body", "foot_l", "foot_r", "arm_l", "arm_r",
         "head", "eye_l", "eye_r", "iris_l", "iris_r",
         "mouth", "scarf", "hat"]


# ---------------------------------------------------------------- 基础工具
def lum(rgb):
    return 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]


def blur3(a):
    """3x3 均值模糊，2D / 3D 通用（den 权重是 2D，图像是 3D）"""
    n = a.ndim
    p = np.pad(a, ((1, 1), (1, 1)) + ((0, 0),) * (n - 2), mode="edge")
    s = (p[:-2, :-2] + p[:-2, 1:-1] + p[:-2, 2:]
         + p[1:-1, :-2] + p[1:-1, 1:-1] + p[1:-1, 2:]
         + p[2:, :-2] + p[2:, 1:-1] + p[2:, 2:])
    return s * (1.0 / 9.0)


def halve(a, is_mask=False):
    h, w = a.shape[:2]
    h2, w2 = h // 2, w // 2
    a = a[:h2 * 2, :w2 * 2]
    if a.ndim == 3:
        r = a.reshape(h2, 2, w2, 2, a.shape[2])
        return r.max(axis=(1, 3)) if is_mask else r.mean(axis=(1, 3))
    r = a.reshape(h2, 2, w2, 2)
    return r.max(axis=(1, 3)) if is_mask else r.mean(axis=(1, 3))


def resize_to(a, hw):
    h, w = hw
    if a.shape[0] == h and a.shape[1] == w:
        return a.astype(np.float32).copy()
    if a.ndim == 2:
        im = Image.fromarray(a.astype(np.float32), "F").resize((w, h), Image.BILINEAR)
        return np.asarray(im, dtype=np.float32)
    out = np.zeros((h, w, a.shape[2]), np.float32)
    for c in range(a.shape[2]):
        im = Image.fromarray(a[:, :, c].astype(np.float32), "F").resize((w, h), Image.BILINEAR)
        out[:, :, c] = np.asarray(im, dtype=np.float32)
    return out


def shift2(a, dy, dx):
    """整体平移，空出来的地方补 0（用于取 8 邻域之和）"""
    out = np.zeros_like(a)
    ys0, ys1 = max(0, dy), a.shape[0] + min(0, dy)
    xs0, xs1 = max(0, dx), a.shape[1] + min(0, dx)
    out[ys0:ys1, xs0:xs1] = a[ys0 - dy:ys1 - dy, xs0 - dx:xs1 - dx]
    return out


def nearest_fill(rgba, hole, valid, maxit=4096, limit_bbox=False):
    """洞内像素 = **离它最近的有效像素**的颜色（最近邻填充）。

    为什么不能用均值：均值填充会把大洞拉成一块**平色**。眼睛是个 110x70 的洞，
    填成一片死板的脸之后，一眨眼就是一块边界可见的色块。
    最近邻填充取的是**洞边界上**的颜色，天然跟随局部肤色/毛色。

    maxit 次没填到的像素保持传入的 rgba 值（所以可以直接拿金字塔结果当底）。
    limit_bbox=True 时只在洞的外接框内做——头层那种 500x550 的大洞才跑得动。
    """
    if not hole.any():
        return rgba.copy()
    known = (~hole) & valid
    if not known.any():
        return rgba.copy()
    if limit_bbox:
        ys, xs = np.where(hole)
        m = 2
        y0, y1 = max(0, int(ys.min()) - m), min(rgba.shape[0], int(ys.max()) + 1 + m)
        x0, x1 = max(0, int(xs.min()) - m), min(rgba.shape[1], int(xs.max()) + 1 + m)
    else:
        y0, y1, x0, x1 = 0, rgba.shape[0], 0, rgba.shape[1]

    base = rgba[y0:y1, x0:x1]
    hole_c = hole[y0:y1, x0:x1]
    know_c = known[y0:y1, x0:x1]
    val = base * know_c[..., None]
    kf = know_c.astype(np.float32)
    todo = hole_c & ~know_c
    for _ in range(maxit):
        if not todo.any():
            break
        acc = np.zeros_like(val)
        cnt = np.zeros(know_c.shape, np.float32)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                acc += shift2(val, dy, dx)
                cnt += shift2(kf, dy, dx)
        new = todo & (cnt > 0)
        if not new.any():
            break
        val[new] = acc[new] / cnt[new][..., None]
        know_c = know_c | new
        kf = know_c.astype(np.float32)
        todo = hole_c & ~know_c

    out = rgba.copy()
    out[y0:y1, x0:x1] = np.where(know_c[..., None], val, base)
    return out


def diffuse(img, hole, iters, w0=None, src_img=None):
    """归一化卷积扩散：只用洞外**被允许的**已知像素反复模糊，往洞里渗。

    w0      : 哪些像素可以作为来源（0/1）
    src_img : 来源像素的"纯净颜色"。多尺度下必须显式给 —— 粗层的 img 是均值
              降采样的结果，同块里的非来源像素会污染它（补绘发灰的根因）。
              这里把加权和与权重分别降采样再相除，得到只由来源像素构成的均值。
    """
    w = (~hole).astype(np.float32) if w0 is None else w0.copy()
    if w.sum() < 1e-6:
        # 一点可用来源都没有：保持原样（洞内已是上一级的估计）。
        # **绝不**退回"洞外全部可用"——那会绕过来源门，把不该用的颜色渗进来。
        return img.copy()
    base = img if src_img is None else src_img
    num = base * w[..., None]
    den = w.copy()
    for _ in range(iters):
        num = blur3(num)
        den = blur3(den)
        np.minimum(den, 1.0, out=den)
    out = img.copy()
    # 关键：den 为 0 的像素说明"迭代次数内没渗到"，此时**保留 img 里已有的值**
    # （即上一级/最近邻播种给出的估计）。绝不能退回**全局来源均值** ——
    # 那会把大洞的深处重新压成一块平色，等于把上一级的局部颜色丢掉。
    # 也只有这里不能写 num/den，否则 den=0 会得到 inf。
    d = den[..., None]
    fill = np.where(d > 1e-6, num / np.maximum(d, 1e-6), img)
    out[hole] = fill[hole]
    return out


def inpaint(rgba, hole, src=None, iters_per_level=24, tag=""):
    """金字塔扩散补绘。hole 内像素从四周已知像素平滑长出内容。

    src: 可选。限定"可以作为来源"的像素。例如抹掉手臂后只许用**黑毛**补,
    否则会把旁边围巾的浅色吸进肩窝, 一摆臂就显出一道浅色接缝。

    注意 src 必须由调用方排除掉"**已经补绘过的**"像素。否则前面几层补出来的
    灰白填充会顶着"黑毛"的名号被当成来源，均值被拉高，补绘区整体发灰。
    """
    if not hole.any():
        return rgba.copy()
    w0 = (~hole).astype(np.float32)
    if src is not None:
        w0 = w0 * src.astype(np.float32)

    # 洞内底色 = 来源像素的全局均值（同材质的"平均颜色"）。
    # 必须显式给，不能让洞保留原内容：金字塔最粗那几层往往一个来源都没有，
    # 若此时"保持原样"，带上来的就是**降采样后的原图**——手臂与旁边围巾/背景的
    # 混色，正好是补绘区那层灰的来源。
    wf = w0 > 0
    mean_col = rgba[wf].mean(0) if wf.any() else rgba[~hole].mean(0)
    if os.environ.get("INPAINT_DEBUG"):
        print("      补绘 %-6s 洞 %5.2f%%  来源像素 %7d  底色 RGB(%3d,%3d,%3d)"
              % (tag, 100.0 * hole.mean(), int(wf.sum()),
                 mean_col[0] * 255, mean_col[1] * 255, mean_col[2] * 255))

    # 金字塔携带 4 样东西：加权和 num、权重和 den、原图 orig、洞掩码。
    # 关键：**num 与 den 分别降采样再相除**，得到"只由来源像素构成的平均色"。
    # 若改成"图像做均值降采样、掩码做最大值降采样"（一开始的错误写法），
    # 粗层的来源色会被同一块里的非来源像素污染 —— 手臂旁边的白围巾就会以灰的形式
    # 渗进补绘区。
    lv = []
    num = rgba * w0[..., None]
    den = w0
    orig = rgba
    m = hole
    while min(num.shape[:2]) > 6:
        lv.append((num.copy(), den.copy(), orig.copy(), m.copy()))
        num, den, orig = halve(num), halve(den), halve(orig)
        m = halve(m, True)
        if num.shape[0] < 3 or num.shape[1] < 3:
            break
    lv.append((num.copy(), den.copy(), orig.copy(), m.copy()))

    cur = None
    for num_l, den_l, orig_l, m_l in reversed(lv):
        src_img = num_l / np.maximum(den_l, 1e-6)[..., None]   # 纯净的来源颜色
        w_l = (den_l > 1e-6).astype(np.float32)
        work = orig_l.copy()                 # 洞外保持原始像素，细节不被模糊
        if cur is None:
            # **最粗一级用"最近有效像素"播种**（不是全局均值）。
            # 用均值播种的话，各级只是把这个平均值往上细化，大洞内部必然是一块平色。
            # 用最近邻播种，粗层就带上了"洞边界附近是什么颜色"的信息，
            # 逐级细化后补绘区自然跟随局部肤色/毛色。
            work[m_l] = nearest_fill(src_img, m_l, w_l > 0)[m_l]
        else:
            # 用上一级（更粗）的结果作为洞内初值，做强于本级的细化
            work[m_l] = resize_to(cur, work.shape[:2])[m_l]
        cur = diffuse(work, m_l, iters_per_level, w_l, src_img)

    # 洞一定是角色**内部**（所有掩码都是从角色不透明像素里长出来的），所以补绘区
    # 必须是实心的。不强制的话，金字塔的加权平均会把实心区域稀释成半透明，
    # 换底色一看就是一层灰雾。
    cur[..., 3][hole] = 1.0

    # 收尾：金字塔最粗一级的格子很大（1 格 ≈ 原图 64x128 px），颜色被块平均掉了，
    # 补绘区因此偏白/偏灰。在**全分辨率**上再用"最近有效像素"修正一遍——
    # 限制在洞的外接框内，所以很快（眼睛那种小洞几乎不花时间）。
    # 代价是 Voronoi 式的硬折痕，所以紧接着轻度平滑把它抹掉。
    valid = (~hole) if src is None else ((~hole) & src)
    cur = nearest_fill(cur, hole, valid, maxit=int(P["fine_fill"]), limit_bbox=True)
    for _ in range(int(P["fine_smooth"])):
        b = blur3(cur)
        cur[hole] = b[hole]
    cur[..., 3][hole] = 1.0
    return cur


def fill_holes(binmask):
    h, w = binmask.shape
    im = Image.fromarray((binmask * 255).astype(np.uint8), "L").copy()
    for s in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]:
        ImageDraw.floodfill(im, s, 64, thresh=0)
    reach = np.asarray(im) == 64
    return binmask | (~reach & ~binmask)


def comp_at(binmask, seed):
    """取含 seed 的 4 连通块（seed 不是前景时自动找最近前景点）"""
    h, w = binmask.shape
    if not binmask[seed[1], seed[0]]:
        ys, xs = np.where(binmask)
        if len(ys) == 0:
            return np.zeros_like(binmask)
        d = (ys - seed[1]) ** 2 + (xs - seed[0]) ** 2
        i = int(np.argmin(d))
        seed = (int(xs[i]), int(ys[i]))
    im = Image.fromarray((binmask * 255).astype(np.uint8), "L").copy()
    ImageDraw.floodfill(im, seed, 128, thresh=0)
    return np.asarray(im) == 128


def close_mask(m, r):
    """形态学闭运算：填小洞、搭细缝，但不会像 fill_holes 那样把整块外部区域吞进来"""
    im = Image.fromarray((m * 255).astype(np.uint8), "L")
    im = im.filter(ImageFilter.MaxFilter(2 * r + 1)).filter(ImageFilter.MinFilter(2 * r + 1))
    return np.asarray(im) > 127


def biggest(binmask):
    ys, xs = np.where(binmask)
    if len(ys) == 0:
        return np.zeros_like(binmask)
    return comp_at(binmask, (int(xs[0]), int(ys[0])))


def soften(mask, r=1.2):
    im = Image.fromarray((mask * 255).astype(np.uint8), "L")
    return np.asarray(im.filter(ImageFilter.GaussianBlur(r))).astype(np.float32) / 255.0


def grid(h, w):
    yy = (np.arange(h, dtype=np.float32) + 0.5) / h
    xx = (np.arange(w, dtype=np.float32) + 0.5) / w
    return np.repeat(yy[:, None], w, 1), np.repeat(xx[None, :], h, 0)


# ---------------------------------------------------------------- 前置清理
def strip_bg_band(argb, y_from=0.88, lum_t=196.0, sat_t=30.0):
    """清掉内容框**底边**连成一片的近白残留背景（三视图抠图遗留的亮底）。

    症状：切层后 body 图层底部有一条 ~15px、横跨全宽、RGB≈(228,228,225) 的
    近白带，顶边是锯齿。渲染出来就是**脚下一根白条，每一帧都在**（踩过）。

    为什么不能只按颜色删：角色自己的白肚皮/围巾/帽顶毛球同样是近白近中性
    （白肚皮实测 RGB(217,220,213)，L=218 sat=7）。区别是**连通性 + 位置**：
      残留背景带 → 沿内容框底边连成一片，且只在最下面那段；
      白肚皮等   → 被黑色毛边包住，不连到底边。
    所以：只在内容框下半部、从底边与左右缘做 flood fill。

    注意：**必须在"已按原内容框裁好"之后做，且不要重算内容框** ——
    否则内容框高度变了（1102→1085），rig_params.py 里全部归一化坐标都会失准。
    """
    h, w = argb.shape[:2]
    a = argb * 255.0
    al, L = argb[..., 3], lum(argb[..., :3] * 255.0)
    sat = a[..., :3].max(2) - a[..., :3].min(2)
    ys, xs = np.nonzero(al > 60.0 / 255.0)
    if len(ys) == 0:
        return argb, 0
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())

    cand = (al > 100.0 / 255.0) & (L > lum_t) & (sat < sat_t)
    win = np.zeros((h, w), bool)
    win[y0 + int(y_from * (y1 - y0 + 1)):y1 + 1, x0:x1 + 1] = True
    cand &= win

    seed = np.zeros((h, w), bool)
    seed[y1, x0:x1 + 1] = True
    seed[y0 + int(y_from * (y1 - y0 + 1)):y1 + 1, x0] = True
    seed[y0 + int(y_from * (y1 - y0 + 1)):y1 + 1, x1] = True

    # 4 邻域 flood fill（np.nonzero 返回的是 (rows, cols) -> 直接 zip 得到 (y,x)）
    region = np.zeros((h, w), bool)
    stack = list(zip(*np.nonzero(seed & cand)))
    for y, x in stack:
        if region[y, x]:
            continue
        region[y, x] = True
        if y > 0 and cand[y - 1, x] and not region[y - 1, x]:
            stack.append((y - 1, x))
        if y + 1 < h and cand[y + 1, x] and not region[y + 1, x]:
            stack.append((y + 1, x))
        if x > 0 and cand[y, x - 1] and not region[y, x - 1]:
            stack.append((y, x - 1))
        if x + 1 < w and cand[y, x + 1] and not region[y, x + 1]:
            stack.append((y, x + 1))

    out = argb.copy()
    out[..., 3][region] = 0.0

    # 第二道：flood 只能吃掉"连成一片"的，底边还常剩几撮**孤立碎屑**
    # （实测 y≥1096 还剩约 150px）。清完之后角色真实的最低行就露出来了，
    # 比它更低的像素必然是背景 —— 直接归零。
    ys2, _ = np.nonzero(out[..., 3] > 60.0 / 255.0)
    if len(ys2):
        y_real_bot = int(ys2.max())
        guard = y0 + int(0.90 * (y1 - y0 + 1))
        if y_real_bot + 1 < h and y_real_bot >= guard:
            below = np.zeros((h, w), bool)
            below[y_real_bot + 1:, :] = True
            out[..., 3][below] = 0.0
            return out, int(region.sum() + below.sum())
    return out, int(region.sum())


# ---------------------------------------------------------------- 各层掩码
def build_masks(argb, alpha):
    H, W = alpha.shape
    Y, X = grid(H, W)
    # 注意：图像已归一到 0~1，所有颜色阈值统一换算到 0~255 来比较
    rgb = argb[..., :3] * 255.0
    L = lum(rgb)
    sat = rgb.max(2) - rgb.min(2)
    rb = rgb[..., 0] - rgb[..., 2]
    op = alpha > 0.02
    ys, xs = np.where(op)
    ymin = int(ys.min())
    # 纯中性近黑 = 头发。这条判据帽子、眼睛、眉毛三处都要用：
    # 帽面的暗部是"灰"（有饱和或不够黑），睫毛是"暗红"（R-G 大），都能和它分开。
    hair_dark = op & (L < 48) & (np.abs(rgb[..., 0] - rgb[..., 1]) < 12)

    # ---- 帽子 ----（三次踩坑的结论，改这里前先读完）
    # ① 不能用 fill_holes：帽檐是环形，会把帽子**下面的头发**当成"洞"一起吞掉,
    #    掀帽子时头发跟着走、头顶露背景。
    # ② 也不能用闭运算：帽面有深色缝线，闭运算跨不过去，帽子会被切成几块。
    # ③ **"逐列从顶端灌到该列最深的亮像素"也是错的**（两个独立原因）：
    #    a) 额头的皮肤也亮(L=214)，在"额头没被刘海挡住"的列上灌入会**跨过刘海**
    #       一直灌到脸，把刘海塞进帽子；
    #    b) 帽子正面有**两条竖缝**，会把掩码切成两半，连通域只取到右半；
    #       耳洞那种长暗段又会让某些列提前截止，帽檐左边整块漏掉。
    # 正确做法：逐列灌入**只用来产生候选边界**（允许 hat_gap 的暗缝通过），
    # 再对全部候选做**稳健二次拟合**——帽檐本来就是一条圆弧——用拟合曲线当边界。
    # 个别坏列被拟合吸收掉，不再破坏连通性；刘海因为落在曲线下方而天然被排除。
    ok = op & (L > P["hat_lum"])
    ymax_px = int(P["hat_ymax"] * H)
    gapmax = int(P["hat_gap"])
    depth = np.full(W, -1, np.int32)
    for x in range(W):
        d, gap, started = -1, 0, False
        for y in range(0, ymax_px):
            if ok[y, x]:
                d, gap, started = y, 0, True
            elif started:
                gap += 1
                if gap > gapmax:
                    break
        depth[x] = d
    xsx = np.arange(W, dtype=np.float64)
    sel = depth > 0
    for _ in range(6):
        coef = np.polyfit(xsx[sel], depth[sel], 2)
        res = np.abs(np.polyval(coef, xsx) - depth)
        nsel = sel & (res < 25)
        if nsel.sum() < 50 or (nsel == sel).all():
            break
        sel = nsel
    coef = np.polyfit(xsx[sel], depth[sel], 2)
    print("  帽子: 候选列 %d 参与拟合 %d  边界 %.3f/%.3f/%.3f"
          % (int((depth > 0).sum()), int(sel.sum()),
             np.polyval(coef, 0.1 * W) / H, np.polyval(coef, 0.5 * W) / H,
             np.polyval(coef, 0.9 * W) / H))
    depth_fit = np.clip(np.polyval(coef, xsx) + P["hat_margin"], 0, ymax_px).astype(np.int32)
    hat = (np.arange(H, dtype=np.int32)[:, None] <= depth_fit[None, :]) & op
    hat = comp_at(hat, (int(np.median(xs[ys == ymin])), ymin))
    hat = fill_holes(hat)
    hat = close_mask(hat, 3)
    # 兜底：纯中性黑一定是头发（帽面的暗部是灰，不是纯黑）
    hat = hat & ~hair_dark

    # ---- 眼睛 / 虹膜 ----
    # 为什么不用"框内非肤色"：这个角色的刘海+大眼几乎占满整张脸，实测眼睛框内 86%
    # 都不是肤色（刘海、眉毛、睫毛、虹膜全在内），于是"非肤色"等于整个框 ——
    # 抠出来是个**矩形**，一眨眼就在头发上盖一块皮肤色方块。
    #
    # 改用**实量椭圆 + 三道排除**：
    #   ① 绝不吃纯黑头发（L<46 且 |R-G|<10）。虹膜顶部那一片深色也落进来，
    #      但它被睫毛和虹膜包住，后面的 fill_holes 会把它补回来。
    #   ② 绝不吃腮红（高饱和粉）。
    #   ③ 绝不吃眉毛/暖阴影（R-G>10 且 L 在 100~176）。眉毛与眼睛上缘只差 2px。
    def ell(cx, cy, rx, ry):
        return ((X - cx) / rx) ** 2 + ((Y - cy) / ry) ** 2 <= 1.0

    hair_core = hair_dark
    blush = op & (rb > 55) & (L > 150)
    warm_mid = op & (rgb[..., 0] - rgb[..., 1] > 10) & (L > 100) & (L < 176)
    eyes, irises = {}, {}
    for k, (cx, cy, rx, ry) in EYE_ELL.items():
        m = ell(cx, cy, rx, ry) & op & ~hair_core & ~blush & ~warm_mid
        m = fill_holes(m)
        m = comp_at(m, (int(round(cx * W)), int(round(cy * H))))
        print("  %-6s 椭圆 %.3f,%.3f r=%.3f,%.3f  面积%5.2f%%  残留头发 %.2f%%"
              % (k, cx, cy, rx, ry, 100.0 * m.mean(),
                 100.0 * (m & hair_core).sum() / max(m.sum(), 1)))
        eyes[k] = soften(m, 1.0)
    for k, (cx, cy, rx, ry) in IRIS_ELL.items():
        m = ell(cx, cy, rx, ry) & op
        print("  %-6s 椭圆 %.4f,%.3f r=%.4f,%.3f  面积%5.2f%%"
              % (k, cx, cy, rx, ry, 100.0 * m.mean()))
        irises[k] = soften(m, 0.8)

    # ---- 嘴：框内暗像素 ----
    mx0, my0, mx1, my1 = P["mouth_box"]
    mbox = (X >= mx0) & (X < mx1) & (Y >= my0) & (Y < my1)
    mouth = fill_holes(biggest(mbox & op & (L < P["mouth_lum"])))

    # ---- 脚：下部暖黄 ----
    foot = op & (Y > P["foot_ymin"]) & (rb > 42) & (L > 105)
    foot = fill_holes(foot)
    fl = biggest(foot & (X < 0.5))
    fr = biggest(foot & (X >= 0.5))

    # ---- 臂：暗色 + 横向超出身体 ----
    # ★ 左右各用独立界（不要写 1.0 - arm_x_lo，内容框左右不对称）
    band = (Y > P["arm_ymin"]) & (Y < P["arm_ymax"])
    dark = op & (L < 118)
    al = band & dark & (X < P["arm_x_lo"])
    ar = band & dark & (X > P["arm_x_hi"])

    def seed_px(seed):
        return (int(round(seed[0] * W)), int(round(seed[1] * H)))

    # ---- 围巾：中部暖白（多点种子取连通块再并起来） ----
    gate = op & (L > P["scarf_lum"]) & (rb > P["scarf_rb_lo"]) & (rb < P["scarf_rb_hi"]) \
        & (Y > P["scarf_ymin"]) & (Y < P["scarf_ymax"])
    sm = np.zeros_like(gate)
    for s in P["scarf_seeds"]:
        sx, sy = seed_px(s)
        print("  围巾种子 (%.3f,%.3f) RGB%s 命中=%s"
              % (s[0], s[1], tuple(int(v) for v in rgb[sy, sx]), gate[sy, sx]))
        sm |= comp_at(gate, (sx, sy))
    scarf = fill_holes(sm)
    scarf = soften(scarf, 1.0)

    # ---- 头：内容框上部剩余（包含帽子所占区域）
    # 头顶在视觉上属于"头"，不属于帽子。帽子只是盖在上面的一层：
    # 所以这里**不扣掉帽子**，头层会连头顶一起带走（头顶内容由补绘长出），
    # 帽子掀起来时才不会露出背景。
    # 注意：**也要包含眼睛和嘴所占的区域**。它们不是"别的部件"，而是脸上的一个洞：
    # 若把它们从头的掩码里扣掉，眼睛层一旦移开就会露出透明背景。
    # 头层取的是"已把眼睛补绘成皮肤"的画布，所以洞里天然是一片皮肤。
    h0 = op & (Y < P["head_ymax"])
    print("  头: op&y<ymax        %6.2f%%" % (100.0 * h0.mean()))
    for nm, m in (("arm_l", al), ("arm_r", ar), ("scarf", scarf)):
        n0 = h0.sum()
        h0 = h0 & (m < 0.35)
        print("  头: 扣掉 %-6s    %6.2f%%  (-%.2f%%)"
              % (nm, 100.0 * h0.mean(), 100.0 * (n0 - h0.sum()) / h0.size))
    hs = seed_px(P["head_seed"])
    print("  头: 种子 %s 命中=%s" % (hs, h0[hs[1], hs[0]]))
    cc = comp_at(h0, hs)
    print("  头: comp_at          %6.2f%%" % (100.0 * cc.mean()))
    head = fill_holes(cc)
    print("  头: fill_holes       %6.2f%%" % (100.0 * head.mean()))
    head = soften(head, 1.0)

    return {
        "hat": soften(hat, 1.0),
        "mouth": soften(mouth, 1.0),
        "foot_l": soften(fl, 1.0), "foot_r": soften(fr, 1.0),
        "arm_l": soften(fill_holes(al), 1.0), "arm_r": soften(fill_holes(ar), 1.0),
        "scarf": scarf,
        "head": head,
        **eyes, **irises,
    }


# ---------------------------------------------------------------- 主流程
def main():
    os.makedirs(OUT, exist_ok=True)
    im = Image.open(SRC).convert("RGBA")
    a0 = np.asarray(im)
    ys, xs = np.where(a0[:, :, 3] > 60)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    sub = im.crop((x0, y0, x1 + 1, y1 + 1))
    W, H = sub.size
    print("源 %s -> 内容框 %dx%d" % (im.size, W, H))

    argb = np.asarray(sub).astype(np.float32) / 255.0
    # 前置清理：去掉内容框底边残留的近白背景带。
    # **必须在裁好之后、建掩码之前做，且不能再重算内容框**（见 strip_bg_band 注释）
    argb, n_band = strip_bg_band(argb)
    print("前置清理：去掉底部残留背景带 %d px (%.2f%%)" % (n_band, 100.0 * n_band / (W * H)))
    alpha = argb[..., 3]
    YY, XX = grid(H, W)

    # 采样几个关键点的颜色，便于校阈值
    print("\n--- 关键点采样 ---")
    for name, (fx, fy) in [("帽子", (0.50, 0.20)), ("头发", (0.20, 0.35)),
                           ("脸颊", (0.47, 0.455)), ("眼虹膜", (0.31, 0.372)),
                           ("嘴", (0.465, 0.425)), ("围巾", (0.40, 0.68)),
                           ("肚皮", (0.47, 0.72)), ("身体黑", (0.20, 0.80)),
                           ("脚", (0.30, 0.94))]:
        px = argb[int(fy * H), int(fx * W)] * 255
        if px[3] < 6:
            print("  %-6s 透明" % name)
        else:
            print("  %-6s RGB(%3d,%3d,%3d)" % (name, px[0], px[1], px[2]))

    masks = build_masks(argb, alpha)
    print("\n--- 掩码覆盖率 ---")
    for k, m in masks.items():
        print("  %-8s %6.2f%%" % (k, 100.0 * (m > 0.3).mean()))

    # 补绘来源门：抹掉某个部件后，只许用**同材质**的像素去补它留下的洞。
    # 不加这道门的话，肩窝会从旁边的围巾吸浅色，一摆臂就露一道接缝。
    #
    # **两个坑（都是发灰的根因，改这里前必读）**：
    # ① 只让**完全不透明**的像素当来源。角色轮廓那圈半透明抗锯齿边是"角色色与
    #    背景色的混色"，拿它当来源会把背景色拖进补绘区。
    # ② 必须再排除掉"**已经补绘过的**"像素。门是按**原图**算的，可 work 画布
    #    已经被前面几层改过了：躯干/脚那一大片原本是黑毛（DARKF=True），补绘成
    #    灰白之后**仍然**落在 DARKF 里，于是被当成黑毛来源，把均值拉灰。
    #    所以每一步都要拿 done（已补绘像素）把它剔出去。
    Lf = lum(argb[..., :3] * 255.0)
    opq = argb[..., 3] > 0.90
    rbf = argb[..., 0] * 255.0 - argb[..., 2] * 255.0
    satf = argb[..., :3].max(2) * 255.0 - argb[..., :3].min(2) * 255.0
    DARKF = opq & (Lf < 132)                      # 黑毛 / 头发
    # 眼白门：亮 + 低饱和 + **偏冷（rb<25）**。
    # 只写"亮+低饱和"会把脸颊皮肤（sat=41）也算进来，虹膜洞就被填成暖肤色。
    SCLERAF = opq & (Lf > 170) & (satf < 45) & (rbf < 25)
    # 皮肤门：**以"偏红(rb)"为主判据**，亮度门槛必须放低。
    # 早先写 L>150 把眼睛周围偏暗的皮肤（实测 L≈148）全排除了，
    # 最近邻只能跑到很远的鼻梁取色，于是眼睛洞被填成一块偏白的脸。
    #   rb>25 排除围巾(14)/帽(8)/眼白(0)/头发(2)；L>95 排除睫毛(21)；
    #   sat<80 排除腮红(sat≈90)。
    SKINF = opq & (Lf > 95) & (rbf > 25) & (satf < 80)
    SRC_GATE = {
        "arm_l": DARKF, "arm_r": DARKF, "foot_l": DARKF, "foot_r": DARKF,
        "hat": DARKF,             # 帽子底下是头顶毛发
        "head": DARKF,            # 头底下是脖子/肩（深色毛）
        "eye_l": SKINF, "eye_r": SKINF,          # 眼底下是皮肤（眨眼时露出来的就是它）
        "iris_l": SCLERAF, "iris_r": SCLERAF,    # 虹膜底下是眼白
        "mouth": SKINF,
    }

    # 前 -> 后 逐层取出
    work = argb.copy()
    done = np.zeros((H, W), bool)      # 已经被补绘过的像素：绝不能再当来源
    out_layers = {}
    for key in reversed(ORDER):
        if key == "body":
            continue
        m = masks[key] > 0.5
        # 从 work 取像素而不是从原图取：这样"已经补绘过的"内容（例如帽子下的头顶）
        # 会正确地落到后面的图层里，而不是把帽子原样复制一遍。
        lay = work.copy()
        lay[..., 3] = work[..., 3] * masks[key]
        out_layers[key] = lay
        gate = SRC_GATE.get(key)
        if gate is not None:
            gate = gate & ~done          # ← 关键：补绘产物不是来源
        work = inpaint(work, m, gate, tag=key)
        done |= m                        # 这一层留下的洞，从现在起算"补绘产物"

    # body = 剩下的一切。但**上边界必须卡住**：
    # 头一转开、帽子一抬，头顶那一带露出来的应该是**透明背景**，不是一团深色。
    # 所以 body 的不透明范围限制在 y>BODY_TOP；0.44~0.497 与头层重叠，
    # 头层在前，静止时看不出来，头一转开就有身体兜住（不会破洞）。
    lay = work.copy()
    lay[..., 3] = work[..., 3] * (YY > BODY_TOP)
    out_layers["body"] = lay

    # ---- 写出 ----
    for k, l in out_layers.items():
        Image.fromarray((np.clip(l, 0, 1) * 255).astype(np.uint8), "RGBA").save(
            os.path.join(OUT, k + ".png"))
    with open(os.path.join(OUT, "_stack.json"), "w", encoding="utf-8") as f:
        json.dump({"order_back_to_front": ORDER, "canvas": [W, H],
                   "src_bbox": [int(x0), int(y0), int(x1), int(y1)]}, f, indent=2)

    # ---- 校验：按 z 序重新合成，应与"清理后的原图"一致 ----
    # 注意：基准必须是**清理后的** argb，不是 sub。
    # 前置清理有意删掉了底部残留背景带，拿带白带的 sub 当基准会凭空多出
    # 5 个灰阶的"误差"（踩过：0.83 -> 5.51），那是假报警。
    rec = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for k in ORDER:
        rec.alpha_composite(
            Image.fromarray((np.clip(out_layers[k], 0, 1) * 255).astype(np.uint8), "RGBA"))
    ref = Image.fromarray((np.clip(argb, 0, 1) * 255).astype(np.uint8), "RGBA")
    orig_p = os.path.join(OUT, "_check_recompose.png")

    def _premul(img):
        """预乘 alpha 的 RGB。

        为什么不能直接比 RGB：透明像素的 RGB 是**不可见的**，但仍会算进差值。
        实测踩过：之前用 mean(|ΔRGB|) 报 0.83，其实忽略了"该透明的地方透不透明"；
        而清理白带后，被清掉的像素 alpha=0、RGB 仍是 229，反而报出 5.51 的假误差。
        预乘之后，覆盖率与颜色在同一个尺度上比较，才是真误差。
        """
        arr = np.asarray(img).astype(np.float32)
        return arr[..., :3] * (arr[..., 3:4] / 255.0)

    err = np.abs(_premul(rec) - _premul(ref)).mean()
    err_raw = np.abs(_premul(rec) - _premul(sub)).mean()
    print("\n[校验] 重合成 vs 清理后原图  预乘 RGB 误差 %.2f / 255" % err)
    print("       （vs 未清理原图 %.2f —— 差值就是被清掉的背景带，不是新引入的误差）" % err_raw)
    bg = Image.new("RGB", (W * 2 + 24, H + 16), (250, 249, 252))
    bg.paste(sub, (8, 8), sub)
    bg.paste(rec, (W + 16, 8), rec)
    bg.save(orig_p)

    # ---- 图层总览 ----
    keys = [k for k in ORDER if k != "body"]
    cell = 210
    cols = 4
    rows = (len(keys) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows * cell), (250, 249, 252))
    for i, k in enumerate(keys):
        t = Image.open(os.path.join(OUT, k + ".png")).convert("RGBA")
        t.thumbnail((cell - 14, cell - 14), Image.LANCZOS)
        r_, c_ = divmod(i, cols)
        px = c_ * cell + (cell - t.width) // 2
        py = r_ * cell + (cell - t.height) // 2
        sheet.paste(t, (px, py), t)
        ImageDraw.Draw(sheet).text((c_ * cell + 6, r_ * cell + 5), k,
                                   fill=(30, 30, 30))
    sheet.save(os.path.join(OUT, "_layers_sheet.png"))
    print("输出: %s/  (11 个图层 + _layers_sheet.png + _check_recompose.png)" % OUT)


if __name__ == "__main__":
    main()
