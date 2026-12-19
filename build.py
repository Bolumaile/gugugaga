# -*- coding: utf-8 -*-
"""
打包成"下载解压就能跑"的文件夹，再压成 zip。
用法: python build.py
产物: dist/gugugaga/gugugaga.exe（连 _internal/）
      dist/gugugaga-desktop-pet-win64.zip（给人下载的那一个）
"""
import os
import shutil
import subprocess
import sys
import time
import zipfile
import argparse
import hashlib
import json
from pathlib import Path
import importlib.metadata
import platform
import uuid
import importlib
from core.sequence_catalog import runtime_sequence_files
from core.environment import check_required_assets

ROOT = os.path.dirname(os.path.abspath(__file__))
# 入口是骨骼版（当前主线）。以前这里写的是 gugugaga.py = 旧的单图通道版，
# 于是打出来的 exe 永远是 9:16 竖屏那一张立绘 —— dist/ 里作废的那个 exe 就是这么来的。
ENTRY = os.path.join(ROOT, "gugugaga_skel.py")
DIST = os.path.join(ROOT, "dist")
# 包名用 ASCII：exe 名会进 zip 的目录项，中文文件名在压缩工具之间的编码史上出过事，
# 而界面里那些"咕咕嘎嘎"是 gugugaga.NAME 出的，跟 exe 叫什么无关。
PKG = "gugugaga"
ZIP_NAME = "gugugaga-desktop-pet-win64.zip"


def pick_workdir():
    """
    每次打包用全新的构建目录。
    PyInstaller 覆盖已有中间文件时会触发部分环境的批量删除防护,
    用新目录可完全规避, 同时保证构建干净。
    """
    stamp = time.strftime("%Y%m%d_%H%M%S")+'-'+uuid.uuid4().hex[:8]
    wd = os.path.join(ROOT, "build", "pyi_" + stamp)
    os.makedirs(wd, exist_ok=True)
    return wd


def cleanup_old_workdirs(keep=2):
    """只保留最近几次构建目录, 避免堆积"""
    base = os.path.join(ROOT, "build")
    if not os.path.isdir(base):
        return
    dirs = sorted(
        [d for d in os.listdir(base) if d.startswith("pyi_")],
        reverse=True)
    for d in dirs[keep:]:
        try:
            shutil.rmtree(os.path.join(base, d))
        except Exception:
            pass


def dir_mb(path):
    return sum(os.path.getsize(os.path.join(r, f))
               for r, _, fs in os.walk(path) for f in fs) / 1024 / 1024


def cleanup_old_backups(keep=1):
    """备份一次 250 MB，攒三次就吃掉一个多 G，而旧备份没人回头看。"""
    if not os.path.isdir(DIST):
        return
    olds = sorted([d for d in os.listdir(DIST) if d.startswith(PKG + "-备份")],
                  reverse=True)
    for d in olds[keep:]:
        try:
            shutil.rmtree(os.path.join(DIST, d))
        except Exception:
            pass


def backup_existing_build():
    """打包前把已有产物挪开，避免覆盖时触发安全防护。

    onedir 时代产物是一个文件夹（里面才是 exe），老脚本只认 `NAME.exe`，
    换成文件夹布局后那条判断会静悄悄什么都不做，然后 PyInstaller 撞见
    非空目录 —— 所以这里按"目录优先"处理，顺带兼容历史上那两个散装 exe。
    """
    stamp = time.strftime("%Y%m%d_%H%M")
    d = os.path.join(DIST, PKG)
    if os.path.isdir(d):
        mb = dir_mb(d)
        backup = os.path.join(DIST, f"{PKG}-备份{stamp}-{mb:.0f}MB")
        try:
            os.replace(d, backup)
            print(f"旧版已备份: {os.path.basename(backup)}/")
        except Exception as e:
            print("备份旧版失败:", e)
    for leftover in (os.path.join(DIST, PKG + ".exe"),
                     os.path.join(DIST, "咕咕嘎嘎桌宠.exe")):
        if os.path.exists(leftover):
            os.replace(leftover, leftover + f".旧单文件备份{stamp}")
            print(f"旧的单文件 exe 已挪开: {os.path.basename(leftover)}")


# zip 里附一页给"只拿到压缩包"的人：仓库里的 README 他们看不到，
# 而下面这两条（SmartScreen、别放在解压一半的文件夹里）是第一次跑最容易卡住的地方。
README_TXT = """咕咕嘎嘎 桌宠 —— 解压后先看这一页

跑：双击 gugugaga 文件夹里的 gugugaga.exe。
    不需要装 Python，不需要联网，桌面上会出现一只企鹅女孩。

右键桌宠或托盘可以打开“陪伴小屋”：
    动作预览与管理：搜索、收藏、预览和点播动作。
    统一设置：调整大小、活跃度、动作频率和陪伴开关。
    专注陪伴：专注/休息计时，可关联待办并记录投入时间。
待机时会轻呼吸、轻晃并自然接续动作，可在统一设置中关闭身体运动。
“实验动作（未验收）”中提供伸懒腰、喝水、泡泡、围巾蹭脸、
踏小步和追看纸飞机。试看素材保留已说明的小瑕疵。
每次只能运行一只；更新时先从托盘退出旧版，再启动新版。

第一次双击如果弹「Windows 已保护你的电脑」：
    本地构建未做代码签名。请先确认下载来源是本项目的发布页；
    确认后可通过「更多信息」继续运行。

没反应 / 找不到她：
    她在屏幕右下角，也可能在上一次关掉时的位置；
    右下角托盘（时间旁边的小箭头）里有「咕咕嘎嘎 桌宠」图标，
    右键 → 显示 / 隐藏，可以把她召回来。

设置与相处状态默认保存在 %LOCALAPPDATA%\\Gugugaga。
需要便携存储时，在 exe 同目录创建空文件 portable.flag，再启动；
便携模式把设置和状态保存在 exe 同目录，该目录需要可写。
旧版 exe 旁的配置/状态会在首次运行时复制迁移，原文件保留。

可以删的：gugugaga 文件夹以外的东西都是构建中间产物。
要挪位置：整个 gugugaga 文件夹一起挪，别只拿 exe。
"""


def make_zip():
    """把 dist/gugugaga/ 压成一个 zip（台账 #52 的交付物）。

    顶层保留 gugugaga/ 这一层，解压出来是个文件夹而不是 800 个文件撒一地。
    路径一律写正斜杠：zipfile 不会替你把 os.sep 换成 "/"，
    留着反斜杠，非 Windows 的解压工具会当成文件名的一部分。
    """
    src = os.path.join(DIST, PKG)
    zpath = os.path.join(DIST, ZIP_NAME)
    if os.path.exists(zpath):
        os.remove(zpath)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, _, files in os.walk(src):
            for fn in sorted(files):
                p = os.path.join(root, fn)
                z.write(p, os.path.relpath(p, DIST).replace(os.sep, "/"))
        z.writestr("README.txt", README_TXT.encode("utf-8-sig"))
    return zpath


def source_manifest(resource_files):
    files=[Path(ENTRY),Path(ROOT)/'gugugaga.py']+sorted((Path(ROOT)/'core').glob('*.py'))+list(resource_files)
    hashes={str(p.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in files}
    def git(*args):
        return subprocess.run(['git',*args],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace').stdout.strip()
    versions={}
    for name,module in (('PySide6','PySide6'),('numpy','numpy'),('Pillow','PIL'),('pyinstaller','PyInstaller')):
        try:
            versions[name]=dict(version=importlib.metadata.version(name),source='distribution')
        except importlib.metadata.PackageNotFoundError:
            versions[name]=dict(version=importlib.import_module(module).__version__,source='module')
    return dict(schema=1,created_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),
                python=sys.version,platform=platform.platform(),git_head=git('rev-parse','HEAD'),
                dirty=bool(git('status','--short')),files=hashes,
                dependencies=versions)


def build_environment():
    """Do not resolve Qt system dependencies from unrelated tools on PATH."""
    qt=Path(importlib.import_module('PySide6').__file__).parent
    shiboken=Path(importlib.import_module('shiboken6').__file__).parent
    system=Path(os.environ['SystemRoot'])
    paths=[Path(sys.base_prefix),Path(sys.executable).parent,qt,shiboken,
           system/'System32',system]
    return dict(os.environ,PATH=os.pathsep.join(str(p) for p in paths),PYTHONIOENCODING='utf-8')


def main(argv=None):
    global DIST
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args(argv)
    if args.output:
        target=args.output.resolve()
        if not target.is_relative_to(Path(ROOT).resolve()/'dist'):
            parser.error('Build output must stay under this project dist directory')
        DIST=str(target)
    check_required_assets(Path(ROOT)/'rig')
    # 收集要打进包里的资源
    # 骨骼版只用 assets/front.png 当托盘图标（gugugaga_skel.build_tray，
    # 找不到会退回 rig/head.png）。那一串 *_hd.png 是旧单图版的渲染素材，
    # 现在没有一条运行路径会读它们 —— 收进来就是白背 5 MB 下载量。
    assets = os.path.join(ROOT, "assets")
    keep = ["front.png"]
    sep = ";" if sys.platform == "win32" else ":"
    add_data = []
    for f in keep:
        p = os.path.join(assets, f)
        if os.path.exists(p):
            add_data.append(f"{p}{sep}assets")
    for p in sorted((Path(ROOT)/'core').glob('*.py')):
        add_data.append(f"{p}{sep}core")

    # ---- 骨骼版素材 --------------------------------------------------
    # gugugaga_skel.py 找不到 rig/ 会直接 SystemExit，所以**必须**打进去。
    # 只收 rig/ 顶层的图层 PNG 与 _stack.json：
    #   rig/_check/ 是几十张诊断图、rig/_orphan/ 是废图层，
    #   一起打进去会把 exe 撑大好几倍（而且完全用不到）。
    #   下划线开头的诊断产物（_check_recompose.png / _layers_sheet.png 等）
    #   也一律跳过，只留 _stack.json。
    #   ★★ 唯一例外 `_mask_envelope.png`：它是**运行时必需**的窗口包络
    #   （见 gugugaga_skel._apply_mask），不是诊断产物。漏掉它会让打包版的
    #   _load_envelope() 返回 None → clearMask() → 整个窗口都接收鼠标点击，
    #   桌面那块区域点不动。
    rig = os.path.join(ROOT, "rig")
    n_rig = 0
    if os.path.isdir(rig):
        for fn in sorted(os.listdir(rig)):
            p = os.path.join(rig, fn)
            if not os.path.isfile(p):
                continue
            if fn in ("_stack.json", "_mask_envelope.png", "_mask_envelope.json", "idle_front.json"):
                add_data.append(f"{p}{sep}rig")
                n_rig += 1
            elif fn.endswith(".png") and not fn.startswith("_"):
                add_data.append(f"{p}{sep}rig")
                n_rig += 1
    if n_rig == 0:
        print("!! rig/ 里没有图层，请先跑 tools/layer_cut.py + make_blink.py + make_face.py")
    else:
        print(f"打包 rig/ 顶层素材：{n_rig} 个文件")

    # ---- 帧序列素材（rig/seq/<名>/f_XX.png + meta.json）----------------
    # 混合路线：大幅肢体动作走整帧序列（见 tools/vid_to_seq.py）。
    # 每个 seq 子目录整体收进来，目标路径保留 seq/<名>/ 结构。
    seq_root = os.path.join(rig, "seq")
    n_seq = 0
    if os.path.isdir(seq_root):
        for p in runtime_sequence_files(rig):
            add_data.append(f"{p}{sep}rig/seq/{p.parent.name}")
            n_seq += 1
    if n_seq:
        print(f"打包 rig/seq/ 帧序列：{n_seq} 个文件")

    WORK = pick_workdir()
    resources=[Path(d.split(sep)[0]) for d in add_data if not d.endswith(sep+'core')]
    manifest=source_manifest(resources)
    manifest_path=Path(WORK)/'build-manifest.json'
    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    add_data.append(f"{manifest_path}{sep}.")

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        # onedir 而不是 onefile：素材是 800 多张 PNG / 250 MB，单文件模式每次启动
        # 都要把这一坨解压到 %LOCALAPPDATA%\\_MEIPXXXX 再跑 —— 启动慢几十秒、
        # 残留目录越堆越多，而且杀毒软件会盯上"每次落地一堆可执行文件"的行为。
        "--onedir",
        "--windowed",                     # 不弹黑窗
        "--name", PKG,
        "--distpath", DIST,
        "--workpath", WORK,
        "--specpath", WORK,
        # 只用 QtCore/QtGui/QtWidgets, 其余全部排除(体积能砍掉近一半)
        "--exclude-module", "tkinter",
        "--exclude-module", "unittest",
        "--exclude-module", "pydoc",
        "--exclude-module", "doctest",
        "--exclude-module", "PySide6.QtNetwork",
        "--exclude-module", "PySide6.QtQml",
        "--exclude-module", "PySide6.QtQuick",
        "--exclude-module", "PySide6.QtQuick3D",
        "--exclude-module", "PySide6.QtQuickWidgets",
        "--exclude-module", "PySide6.QtWebEngineCore",
        "--exclude-module", "PySide6.QtWebEngineWidgets",
        "--exclude-module", "PySide6.QtWebEngineQuick",
        "--exclude-module", "PySide6.QtWebChannel",
        "--exclude-module", "PySide6.QtWebSockets",
        "--exclude-module", "PySide6.QtMultimedia",
        "--exclude-module", "PySide6.QtMultimediaWidgets",
        "--exclude-module", "PySide6.QtCharts",
        "--exclude-module", "PySide6.QtDataVisualization",
        "--exclude-module", "PySide6.QtGraphs",
        "--exclude-module", "PySide6.Qt3DCore",
        "--exclude-module", "PySide6.Qt3DRender",
        "--exclude-module", "PySide6.Qt3DAnimation",
        "--exclude-module", "PySide6.Qt3DExtras",
        "--exclude-module", "PySide6.Qt3DInput",
        "--exclude-module", "PySide6.Qt3DLogic",
        "--exclude-module", "PySide6.QtBluetooth",
        "--exclude-module", "PySide6.QtNfc",
        "--exclude-module", "PySide6.QtPositioning",
        "--exclude-module", "PySide6.QtLocation",
        "--exclude-module", "PySide6.QtSerialPort",
        "--exclude-module", "PySide6.QtSql",
        "--exclude-module", "PySide6.QtTest",
        "--exclude-module", "PySide6.QtDesigner",
        "--exclude-module", "PySide6.QtHelp",
        "--exclude-module", "PySide6.QtUiTools",
        "--exclude-module", "PySide6.QtSvgWidgets",
        "--exclude-module", "PySide6.QtOpenGL",
        "--exclude-module", "PySide6.QtOpenGLWidgets",
        "--exclude-module", "PySide6.QtPdf",
        "--exclude-module", "PySide6.QtPdfWidgets",
        "--exclude-module", "PySide6.QtRemoteObjects",
        "--exclude-module", "PySide6.QtScxml",
        "--exclude-module", "PySide6.QtSensors",
        "--exclude-module", "PySide6.QtStateMachine",
        "--exclude-module", "PySide6.QtTextToSpeech",
        "--exclude-module", "PySide6.QtHttpServer",
        "--exclude-module", "PySide6.QtConcurrent",
        "--exclude-module", "PySide6.QtDBus",
        # 排除第三方大包
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
        "--exclude-module", "IPython",
        "--exclude-module", "setuptools",
        "--exclude-module", "pip",
    ]
    for d in add_data:
        cmd += ["--add-data", d]
    cmd.append(ENTRY)
    # Hundreds of exact asset arguments exceed Windows' command-line limit.
    # Preserve the same explicit inventory in a spec instead of adding whole
    # folders (which could include diagnostics or private working files).
    excludes=[cmd[i+1] for i,value in enumerate(cmd) if value=='--exclude-module']
    datas=[tuple(d.split(sep,1)) for d in add_data]
    spec=Path(WORK)/(PKG+'.spec')
    spec.write_text(
        f'a = Analysis([{ENTRY!r}], pathex=[{ROOT!r}], binaries=[], datas={datas!r}, '
        f'hiddenimports=[], hookspath=[], excludes={excludes!r}, noarchive=False)\n'
        'pyz = PYZ(a.pure)\n'
        f'exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name={PKG!r}, '
        'debug=False, bootloader_ignore_signals=False, strip=False, upx=True, console=False)\n'
        f'coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=True, name={PKG!r})\n',encoding='utf-8')
    cmd=[sys.executable,'-m','PyInstaller','--noconfirm','--distpath',DIST,
         '--workpath',WORK,str(spec)]

    print("=" * 60)
    print("开始打包...")
    print("=" * 60)
    # Use --output with a fresh project-local staging directory for acceptance.
    # Default invocation still preserves an existing package before replacement.
    if (Path(DIST)/PKG).exists():
        if args.output:
            raise RuntimeError('Choose an empty staging output; refusing to overwrite an existing package')
        backup_existing_build()

    r = subprocess.run(cmd, cwd=ROOT,env=build_environment())
    if r.returncode != 0:
        print("打包失败")
        return r.returncode

    # Keep old workdirs/backups until the real package smoke check succeeds.

    exe = os.path.join(DIST, PKG, PKG + ".exe")
    if not os.path.exists(exe):
        print(f"!! PyInstaller 报成功，但 {exe} 不在 —— 别看日志了，先确认这个")
        return 1
    zpath = make_zip()
    (Path(DIST)/'artifact-sha256.json').write_text(json.dumps({
        'exe':hashlib.sha256(Path(exe).read_bytes()).hexdigest(),
        'zip':hashlib.sha256(Path(zpath).read_bytes()).hexdigest(),
        'manifest':manifest},ensure_ascii=False,indent=2),encoding='utf-8')
    zm = os.path.getsize(zpath) / 1024 / 1024
    fm = dir_mb(os.path.join(DIST, PKG))
    print()
    print("=" * 60)
    print(f"打包完成: {exe}")
    print(f"解压后体积: {fm:.1f} MB")
    print(f"给人下载的那一个: {zpath}")
    print(f"zip 体积: {zm:.1f} MB")
    print("双击 gugugaga/gugugaga.exe 即可运行, 无需安装 Python")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
