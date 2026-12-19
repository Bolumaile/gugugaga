# -*- coding: utf-8 -*-
"""帽檐切线扫描：逐个 BRIM_C 重新抠帽子 + 重新装配，出整身对照表。

只看帽子本身不好判断 —— 必须放到整身里看，才知道帽檐落在眼睛还是下巴。
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw  # noqa: E402

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = _ROOT
PY = sys.executable
# (BRIM_C, BRIM_S, 是否复用上一步的帽子产物, HAT_W, HAT_SY)
# 思路：源图是"俯视看碗"拍的高角度帽，戴在正面头上要**纵向压扁**才自然，
# 而不是硬切帽檐。所以 C 加大（少切）靠 sy 收高度。
VARIANTS = [
    (0.72, 0.80, False, 0.66, 0.62),
    (0.72, 0.80, True, 0.66, 0.78),
    (0.88, 0.94, False, 0.66, 0.50),
    (0.88, 0.94, True, 0.66, 0.64),
    (1.00, 1.00, False, 0.68, 0.44),
    (0.88, 0.94, True, 0.58, 0.58),
]


def run(script, env_extra=None):
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    r = subprocess.run([PY, os.path.join(ROOT, "tools", script)],
                       cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        print(r.stdout[-800:], r.stderr[-800:])
    return r


cells = []
prev = None
for c, s, reuse, w, sy in VARIANTS:
    if not (reuse and prev == (c, s)):
        run("hat_fix.py", {"HAT_BRIM_C": str(c), "HAT_BRIM_S": str(s)})
        prev = (c, s)
    run("parts_layout.py", {"HAT_W": str(w), "HAT_SY": str(sy)})
    im = Image.open(os.path.join(ROOT, "layers", "_composite.png")).convert("RGBA")
    t = im.copy()
    t.thumbnail((400, 10000), Image.LANCZOS)
    cells.append((c, s, w, sy, t))
    print("done C=%.2f S=%.2f W=%.2f SY=%.2f" % (c, s, w, sy))

cw = max(t.width for *_, t in cells)
ch = max(t.height for *_, t in cells)
PAD, LBL = 8, 28
cols = 3
rows = (len(cells) + cols - 1) // cols
sheet = Image.new("RGB", (cols * (cw + PAD), rows * (ch + PAD + LBL)), (252, 251, 254))
d = ImageDraw.Draw(sheet)
for i, (c, s, w, sy, t) in enumerate(cells):
    r_, c_ = divmod(i, cols)
    x = c_ * (cw + PAD) + (cw - t.width) // 2
    y = r_ * (ch + PAD + LBL)
    sheet.paste(t, (x, y + LBL), t)
    d.text((c_ * (cw + PAD) + 8, y + 8),
           "C=%.2f S=%.2f W=%.2f SY=%.2f" % (c, s, w, sy), fill=(20, 20, 20))
out = os.path.join(ROOT, "layers", "_hat_sweep.png")
sheet.save(out)
print("写出", out, sheet.size)
