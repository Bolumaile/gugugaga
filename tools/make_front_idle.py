"""从整帧正视图切出"待机底图 + 两只眼球层"（整帧化第 4/5 步的素材侧）。

为什么不是搬骨骼现成的眼层：`tools/_scratch/rig_eyes_on_new.py` 已经把
rig/eye_*.png 按身高归一贴到这张图上，落点整体偏高约 80 源像素、还小一圈，
贴上去会多出一双眼睛。所以眼层必须从**这张图自己**切。

切法：每只眼一个椭圆（长半轴 rx、短半轴 ry），
  底图 = 原图把**硬**椭圆填成周围皮肤（粗到细的皮肤归一化卷积，见下面注释）；
  眼层 = 原图 ∩ 把该椭圆外扩 2*FEATHER 再做高斯的 alpha。
两者故意不同宽：羽化带整个落在底图没碰过的像素上，静止时合成结果逐像素
等于原图（反过来让羽化带压在补过的皮肤上，会在眼眶留一圈淡影）。
底图保留上睫毛弧和下眼线，所以闭眼时露出的是"睫毛框里一片皮肤"，
和骨骼路线"淡开眼层露出 eye_shut"的观感同构。

椭圆参数的判据见下面 EYES 处的注释：**必须吃掉整只眼艺**，只留上睫毛弧。
上一版按"含巩膜角"肉眼读小了 35 px，静止时看不出来、一眨眼就漏出白巩膜。

  python tools/make_front_idle.py --preview   # 只画框，看落点对不对
  python tools/make_front_idle.py             # 出素材 + 自检
"""
from pathlib import Path as _ProjectPath
_PROJECT_DIR = _ProjectPath(__file__).resolve().parents[1]
_LOCAL_ART = _PROJECT_DIR / 'assets' / 'local'
if not _LOCAL_ART.is_dir():
    _LOCAL_ART = (_PROJECT_DIR.parent.parent / '咕咕嘎嘎')

import argparse
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SRC = str(_LOCAL_ART / '无背景黑粉咕正视图.png')

# 整图源坐标下的眼球椭圆：(中心x, 中心y, 长半轴, 短半轴)
# ★ 判据是"吃掉**整只眼艺**"：虹膜 + 巩膜 + 那圈深色眼线全要在椭圆里，只把
#   上睫毛弧留在外面。上一版按"含虹膜圆盘 + 巩膜角"肉眼读，两只都整体偏右约
#   35 源像素、内侧还窄一截 —— 静止时完全看不出来（眼层盖得住，自检也过），
#   一眨眼眼层淡掉，那弯白色巩膜和半圈黑眼线就凭空冒出来。
#   真机证据 rig/_check/_realscreen_eye.png，几何对拍 _front_eye_leak.png。
#   新数由"逐列取第二段非皮肤游程（第一段是睫毛）→ 0.5/99.5 分位盒 → 外扩 4 px
#   → 再往下挪 12 px 让上沿停在下睫毛处，别啃睫毛"拟合出来。
EYES = {
    "idle_eye_l": (1105, 675, 67, 63),
    "idle_eye_r": (1349, 671, 66, 60),
}
FEATHER = 4      # 眼层边缘羽化（源像素）


def make_ellipse(shape, cx, cy, rx, ry):
    """整张 bool 掩码上的一个椭圆。"""
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    return (((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2) <= 1.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=DEFAULT_SRC)
    ap.add_argument("--preview", action="store_true")
    args = ap.parse_args()

    im = Image.open(args.src).convert("RGBA")
    a = np.asarray(im)
    W0, H0 = im.size
    R0, G0, B0 = a[..., 0].astype(np.int16), a[..., 1].astype(np.int16), a[..., 2].astype(np.int16)

    def solid_box(arr):
        """角色**实心**外框（alpha>200）；只有下缘加了"这一行至少 20 个像素"的门槛。

        ★ 为什么只卡下缘：清完地面之后最底一行只剩 2 个残留像素，拿它当脚底线，
          整只角色的缩放和落点就被这 2 个像素绑架（身高少算 7 px = 大 0.5%）。
        ★ 上缘**不能**卡：帽球就是一小撮窄窄的突出，按 20 px/行 会被整条切掉
          （帽球的历史见 #12 和「帽球只认帽冠行」）。左右同理，不卡。
        """
        solid = arr[..., 3] > 200
        ys, xs = np.nonzero(solid)
        rows = np.nonzero(solid.sum(1) >= 20)[0]
        return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(rows.max()) + 1

    # ---- 先清地面阴影和悬空碎屑，再量角色框 ----
    # 正视图是 AI 在绿幕前生成的，脚底留了一摊**深绿地面**：两脚之间那一块
    # 4832 px（y 1497..1557）、左脚底 533 px、右脚底 112 px，证据
    # rig/_check/_front_floor_mask.png。骨骼路线当年踩过同一个坑（#9）。
    # ★ 条带锚点必须是**角色自己的实心下缘**（脚底那一行），不是画布下缘。
    #   第一版用"连通块碰到图底"当判据，结果全落空又全误伤：她脚底那摊影子
    #   停在 y=1557，离画布底 1664 还差 107 行，够不着；而画布最下面那 10863 px
    #   是投在地面上的**半透明**投影（alpha 只有 10~200），本来就不在实心框里。
    # ★ 条带上沿取"脚底往上 5.5% 身高"：两脚之间那块影子从脚底往上伸 60 px，
    #   要够得着；而肚皮/头发交界处的绿味在脚底往上 165 px 以上，不能碰。
    bx0, by0, bx1, by1 = solid_box(a)
    band0 = (by1 - 1) - int(0.055 * (by1 - by0))
    greenish = (a[..., 3] > 10) & (G0 > R0 + 10) & (G0 > B0 + 10)
    lab, n = ndimage.label(greenish)
    hit = [i + 1 for i, o in enumerate(ndimage.find_objects(lab))
           if o is not None and o[0].start is not None and o[0].start >= band0]
    floor = np.isin(lab, hit) if hit else np.zeros((H0, W0), bool)
    # ★ 绿味判据只管到"够绿"的那几块，影子**远边**是一条偏灰的暗拉丝
    #   （3~4 px 粗，横在两只脚中间那块空上），既不绿又连着脚，两条老判据
    #   都够不着 —— 实测整张图抠完只剩 1 个连通块，7x7 局部覆盖率也卡在
    #   阈值下面（只删掉 103 px）。换一条物理判据：**它头顶上没有东西**。
    #   她的身体和脚都是从上往下长的实心体，条带里任何头顶 21 行全空的像素
    #   只可能是画在地板上的投影，不是长在身上的毛。
    rows = np.arange(H0)[:, None]
    opaque = (a[..., 3] > 10).astype(np.float32)
    above = np.roll(ndimage.uniform_filter(opaque, size=(41, 1)), 21, axis=0)
    floaty = (a[..., 3] > 10) & (above < 0.10) & (rows >= band0)
    n_thin = int((floaty & ~floor).sum())
    floor |= floaty
    keep = (a[..., 3] > 10) & ~floor
    # 抠完再挑一次"还连着主体吗"：主体 = 最大连通块，其余是悬空碎屑
    lab2, n2 = ndimage.label(keep)
    if n2 > 1:
        sizes = np.bincount(lab2.ravel())
        sizes[0] = 0
        keep &= lab2 == int(sizes.argmax())
    cut = (~keep) & (a[..., 3] > 10)
    if cut.any():
        print("清地面/碎屑：绿味+拉丝 %d px（条带 y>=%d，其中拉丝 %d）+ 悬空 %d px"
              % (int((cut & floor).sum()), band0, n_thin, int((cut & ~floor).sum())))
        a = a.copy()
        a[cut, 3] = 0
        im = Image.fromarray(a)
        bx0, by0, bx1, by1 = solid_box(a)

    char = im.crop((bx0, by0, bx1, by1))
    W, H = char.width, char.height
    print("整图 %dx%d  角色实心框 (%d,%d)-(%d,%d)  %dx%d"
          % (im.width, im.height, bx0, by0, bx1, by1, W, H))

    eyes = {k: (v[0] - bx0, v[1] - by0, v[2], v[3]) for k, v in EYES.items()}

    if args.preview:
        d = ImageDraw.Draw(char)
        for name, (cx, cy, rx, ry) in eyes.items():
            col = (255, 60, 60) if name.endswith("l") else (60, 120, 255)
            d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], outline=col, width=3)
            d.line([cx - 12, cy, cx + 12, cy], fill=(0, 230, 0), width=3)
            d.line([cx, cy - 12, cx, cy + 12], fill=(0, 230, 0), width=3)
        pc = char.crop((200, 480, 720, 760)).resize((520 * 2, 280 * 2), Image.LANCZOS)
        # 同一把尺子：每格 20 源像素（放大后 40px），整百的加粗并标数
        dr = ImageDraw.Draw(pc)
        for gx in range(200 - 200 % 20, 721, 20):
            px = (gx - 200) * 2
            maj = gx % 100 == 0
            dr.line([(px, 0), (px, pc.height)],
                    fill=(255, 255, 0) if maj else (255, 255, 0), width=2 if maj else 1)
            if maj:
                dr.text((px + 2, 2), "x%d" % (gx + bx0), fill=(255, 255, 0))
        for gy in range(480 - 480 % 20, 761, 20):
            py = (gy - 480) * 2
            maj = gy % 100 == 0
            dr.line([(0, py), (pc.width, py)], fill=(0, 255, 255),
                    width=2 if maj else 1)
            if maj:
                dr.text((2, py + 2), "y%d" % (gy + by0), fill=(0, 255, 255))
        out = os.path.join(ROOT, "rig", "_check", "_front_idle_preview.png")
        pc.save(out)
        print("椭圆落点预览（角色图裁 x200-720 y480-760，标注是整图坐标）->", out)
        return

    layers = {}

    # ---- 底图：把硬椭圆填成皮肤 ----
    # ★ 不能用 cv2.inpaint：TEA 是"把边界颜色往里扩散"，而椭圆边界压在
    #   深酒红的睫毛弧、下眼线和灰白巩膜上，补出来眼窝里是一团灰黑楔形。
    # ★ 也不能"先皮肤扩散再细化的两轮"：第二轮的权重场已经不含皮肤/非皮肤
    #   的区分了，直接对**原图颜色**做加权平均 = 把虹膜瞳孔又吸了回来，
    #   眼窝正中照样一团灰黑（实测过）。
    # 所以做成**粗到细的归一化卷积**：可信样本集初始只有皮肤，每一档 sigma
    # 只更新"这一档有足够皮肤投票"的像素，更新完立刻把它当新可信样本喂给
    # 下一档。睫毛/虹膜/高光从头到尾没有一票，颜色只能从皮肤那边长过来；
    # 小 sigma 在洞中心拿不到票（den 太小）就自动停在粗档的平滑值上，
    # 于是边缘接得上真实明暗过渡、中间是一片干净皮肤。
    rgb = np.asarray(char.convert("RGB")).astype(np.float64)
    R, G, B = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    skin = ((R - B > 16) & (R > 128) & (R >= G) & (G >= B - 6)) \
        & (np.asarray(char)[..., 3] > 200)
    hard = np.zeros((H, W), bool)
    for cx, cy, rx, ry in eyes.values():
        hard |= make_ellipse((H, W), cx, cy, rx, ry)
    # ★ 皮肤判据会把虹膜下缘那圈**琥珀色**收进来（R>G>B、够亮，和肤色同一支）。
    #   所以"可信"必须是 skin & ~hard：洞里的像素无条件当未知，否则它保留自己
    #   的原色又被标成可信，paste 回去就是一块琥珀斑（实测过）。
    #   求解只在外扩 70 px 的带内做，洞以外的非皮肤（头发、衣服）不参与，
    #   免得整张图被抹平；带外的皮肤就是这一维 Dirichlet 问题的边值。
    dom = ndimage.binary_dilation(hard, iterations=70)
    trusted = skin & ~hard
    f = rgb.copy()
    f[hard | ~skin] = 0.0
    seed = trusted.astype(np.float64)
    todo = dom & (hard | ~skin)
    # ★ sigma 阶梯必须**从短开始**。第一版用 sigma=80 一把铺满，洞中心一次
    #   就"看到"了整张脸，于是把腮红和左侧脸影平均进来 —— 眼窝变成一块
    #   比周围深一档的平色斑，椭圆边还留着一圈硬轮廓。
    #   改成 24→3 逐级推进：每一档只有离可信像素不到一档 sigma 的像素能拿到
    #   票，拿到票就转成可信，颜色于是从紧贴眼眶的那圈皮肤往里长，
    #   保住上亮下暗的真实过渡，代价只是多几趟。
    for sig in (24.0, 18.0, 14.0, 11.0, 8.0, 6.0, 5.0, 4.0, 3.0,
                40.0, 80.0):    # 后两档只兜住短阶梯投不到票的洞心
        den = ndimage.gaussian_filter(seed, sig)
        est = np.stack([ndimage.gaussian_filter(f[..., c] * seed, sig) for c in range(3)], -1)
        est /= np.maximum(den[..., None], 1e-6)
        take = todo & (den > 0.02)
        f[take] = np.clip(est[take], 0, 255)
        seed[take] = 1.0
        todo &= ~take
    fill = np.clip(f, 0, 255)
    # ---- 把洞心的均色拉回眼眶那一圈皮肤 ----
    # ★ 归一化卷积保的是**局部**过渡，洞心离边界远了就会整体沉下去一档
    #   （量出来洞里 (200,159,150) vs 眼皮 (220,178,169)，差 20）。静止时看不见
    #   （眼层在硬椭圆内 alpha 恒为 255），一眨眼就是一块比脸暗的椭圆形"淤青"。
    # ★ 权重按"离边界多远"给，边界上为 0：边界那一圈本来就和邻肤接得上，
    #   硬拉反而会在椭圆边留一道接缝；只把最暗的洞心抬起来。
    ring0 = ndimage.binary_dilation(hard, iterations=10) \
        & ~ndimage.binary_dilation(hard, iterations=2)
    ring0 &= skin
    sat = 14.0
    wgt = np.minimum(1.0, ndimage.distance_transform_edt(hard) / sat)
    core = hard & (wgt >= 0.999)
    delta = rgb[ring0].mean(0) - fill[core].mean(0)
    fill = np.clip(fill + delta * wgt[..., None], 0, 255)
    base = char.copy()
    base.paste(Image.fromarray(fill.astype(np.uint8)), (0, 0),
               Image.fromarray((hard * 255).astype(np.uint8)))
    # 色差体检：洞里 vs 眼眶外紧邻的一圈皮肤。显示缩放 0.12，
    # 所以源像素差 20 到屏上只有 2.4 —— 但闭眼是"整块出现"，按面看不是按点看。
    inside = fill[hard].mean(0)
    outside = rgb[ring0].mean(0)
    print("皮肤权重 %.1f%%  擦除 %d px  未解 %d px"
          % (100.0 * skin.mean(), hard.sum(), int((todo & hard).sum())))
    print("洞里均色 (%.0f,%.0f,%.0f)  眼眶外圈均色 (%.0f,%.0f,%.0f)  差 %+.0f/%+.0f/%+.0f"
          % (*inside, *outside, *(inside - outside)))
    # 两只眼分开报：合在一起的均值会被面积大的那只掩盖
    for name, (cx, cy, rx, ry) in eyes.items():
        e = make_ellipse((H, W), cx, cy, rx, ry)
        rr = ndimage.binary_dilation(e, iterations=10) \
            & ~ndimage.binary_dilation(e, iterations=2) & skin
        dv = fill[e].mean(0) - rgb[rr].mean(0)
        print("  %-11s 洞-皮 差 %+.0f/%+.0f/%+.0f（各通道绝对值最大 %.0f）"
              % (name, *dv, np.abs(dv).max()))

    # ---- 眼层：原图 ∩ "外扩后再模糊"的椭圆 ----
    # ★ 擦除用**硬**椭圆，alpha 却用向外扩过 2*FEATHER 再高斯的椭圆。
    #   这样 α<1 的那圈羽化带整个落在"底图没动过"的像素上，
    #   静止时 layer 和 base 是同一份像素，混多少次都还是原图 ——
    #   反过来（羽化带压在补过的皮肤上）会在眼眶留一圈淡影，
    #   实测那圈是 1471 px / 最大色差 132。
    #   代价：眨眼时眼层会多带走 2*FEATHER 源像素（≈1 屏幕像素）的邻肤，看不见。
    for name, (cx, cy, rx, ry) in eyes.items():
        m = make_ellipse((H, W), cx, cy, rx + 2 * FEATHER, ry + 2 * FEATHER)
        m = np.asarray(Image.fromarray(m.astype(np.uint8) * 255).filter(
            ImageFilter.GaussianBlur(FEATHER)))
        piece = char.copy()
        piece.putalpha(Image.fromarray(m))
        layers[name] = piece
        bb = Image.fromarray(m).getbbox()
        print("  %-11s 椭圆中心(%d,%d) 半径 %dx%d  内容框 %s  alpha>200 %d px"
              % (name, cx, cy, rx, ry, bb, int((m > 200).sum())))

    # ---- 自检：底图 + 眼层 必须逐像素还原原图 ----
    rec = base.copy()
    for piece in layers.values():
        rec = Image.alpha_composite(rec, piece)
    diff = np.abs(np.asarray(rec).astype(np.int16) - np.asarray(char).astype(np.int16))
    dk = diff[..., :3].max(axis=2)
    print("自检 合成回原图：最大色差 %d  >8 的像素 %d (%.3f%%)"
          % (dk.max(), int((dk > 8).sum()), 100.0 * (dk > 8).sum() / (W * H)))

    outdir = os.path.join(ROOT, "rig")
    base.save(os.path.join(outdir, "idle_front_base.png"))
    for name, piece in layers.items():
        piece.save(os.path.join(outdir, "%s.png" % name))
    meta = {"src": os.path.basename(args.src), "w": W, "h": H,
            "feather": FEATHER,
            # pivot = 眼球**底端**中心，归一到角色框。
            # 对拍结论（_front_idle_zoom.png）：压扁往底边走 = 上眼睑往下落、
            # 眼球坐进下眼线，是眨眼；往顶边走 = 整只眼往上滑出眼窝；往中间 =
            # 一条横杠切过瞳孔。注意这**不是**骨骼路线 eye_l 的顶边约定，
            # 那张图闭眼时靠的是烘进底图的 eye_shut，压扁方向无所谓；
            # 新底图眼窝是干净皮肤，压扁方向就是唯一的方向线索。
            "eyes": {k: {"ellipse": [v[0], v[1], v[2], v[3]],
                         "pivot": [v[0] / float(W), (v[1] + v[3]) / float(H)]}
                     for k, v in eyes.items()}}
    with open(os.path.join(outdir, "idle_front.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print("素材 -> rig/idle_front_base.png + rig/idle_eye_[lr].png + idle_front.json")

    # ---- 证据图：上排真实显示尺寸(H=180)，下排眼区放大 ----
    def on_grey(x):
        o = Image.new("RGB", x.size, (236, 232, 226))
        o.paste(x, (0, 0), x)
        return o

    def posed(depth, dx=0, pivot="bottom", fade=0.0):
        """竖直压扁 + 水平平移。pivot 定"往哪收"：

          bottom = 眼球坐在下眼线上不动、上眼睑往下落（选定）；
          top    = 骨骼路线原来的约定，眼球往上滑出眼窝；
          mid    = 一条横杠切过瞳孔。
        fade=1 时眼层整体淡掉，露出底图的干净眼窝。
        """
        o = base.copy()
        sy = 1.0 - depth
        for name, (cx, cy, rx, ry) in eyes.items():
            x0, y0, x1, y1 = cx - rx - 12, cy - ry - 12, cx + rx + 12, cy + ry + 12
            py = {"top": cy - ry, "bottom": cy + ry, "mid": cy}[pivot]
            win = layers[name].crop((x0, y0, x1, y1))
            win = win.resize((win.width, max(1, int(round(win.height * sy)))),
                             Image.LANCZOS)
            if fade:
                al = win.getchannel("A").point(lambda v: int(v * (1.0 - fade)))
                win.putalpha(al)
            g = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            g.paste(win, (x0 + dx, int(round(py - (py - y0) * sy))))
            o = Image.alpha_composite(o, g)
        return o

    tiles = [("原图", char), ("底图（眼已擦）", base),
             ("pivot=top 85%", posed(0.85, 0, "top")),
             ("pivot=bottom 85%", posed(0.85, 0, "bottom")),
             ("bottom+淡出 85%", posed(0.85, 0, "bottom", 0.85)),
             ("纯淡出 100%", posed(0.0, 0, "bottom", 1.0)),
             ("视线右移 14px", posed(0.0, 14))]
    RH = 180                                    # 真实显示高度
    row1 = [on_grey(x).resize((int(x.width * RH / x.height), RH), Image.LANCZOS)
            for _, x in tiles]
    gap = 8
    tw1 = sum(t.width for t in row1) + gap * (len(tiles) + 1)
    sheet = Image.new("RGB", (tw1, RH + 30), (24, 26, 30))
    d2 = ImageDraw.Draw(sheet)
    x = gap
    for i, timg in enumerate(row1):
        d2.text((x + 2, 8), tiles[i][0], fill=(235, 235, 235))
        sheet.paste(timg, (x, 26))
        x += timg.width + gap
    ev = os.path.join(ROOT, "rig", "_check", "_front_idle_assets.png")
    sheet.save(ev)
    print("证据图（真实显示尺寸 H=%d）->" % RH, ev, sheet.size)

    # 眼区放大单独出一张 3 列网格：单行横排会被 Read 缩到看不出细节
    FZ = 2.0
    fbox = (205, 530, 465, 715)                 # 只框左眼（角色图坐标）
    z = [on_grey(x).crop(fbox).resize((int((fbox[2] - fbox[0]) * FZ),
                                       int((fbox[3] - fbox[1]) * FZ)),
                                      Image.LANCZOS) for _, x in tiles]
    cols = 3
    rows = (len(z) + cols - 1) // cols
    zs = Image.new("RGB", (cols * z[0].width + (cols + 1) * gap,
                           rows * (z[0].height + 22) + gap), (24, 26, 30))
    zd = ImageDraw.Draw(zs)
    for i, timg in enumerate(z):
        cx = gap + (i % cols) * (timg.width + gap)
        cy = gap + (i // cols) * (timg.height + 22)
        zd.text((cx + 2, cy + 4), tiles[i][0], fill=(235, 235, 235))
        zs.paste(timg, (cx, cy + 20))
    zev = os.path.join(ROOT, "rig", "_check", "_front_idle_zoom.png")
    zs.save(zev)
    print("眼区放大 %.1fx ->" % FZ, zev, zs.size)


if __name__ == "__main__":
    main()
