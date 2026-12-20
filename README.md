<h1 align="center">咕咕嘎嘎桌宠</h1>

<p align="center">一只住在 Windows 桌面上的小企鹅，陪你敲键盘，也陪你摸鱼。</p>

<p align="center">
  <img src="docs/preview/study.gif" width="26%" title="专注学习" alt="咕咕嘎嘎坐在小书桌前写字，写累了伸个懒腰">
  <img src="docs/preview/heart.gif" width="26%" title="画一颗心给你" alt="咕咕嘎嘎用红笔画出爱心，举起画纸给你看">
  <img src="docs/preview/cake.gif" width="26%" title="偷偷吃一口" alt="咕咕嘎嘎捧起草莓蛋糕，吃完后偷偷藏起盘子">
</p>

<p align="center">
  <a href="https://github.com/Bolumaile/gugugaga/releases/download/v1.0/gugugaga-desktop-pet-win64.zip"><img src="docs/preview/download.svg" width="256" alt="下载 Windows 64 位版 ZIP"></a>
</p>

<p align="center">
  <a href="https://github.com/Bolumaile/gugugaga/releases/tag/v1.0">v1.0 发布说明</a> · 约 1.52 GiB · <a href="https://github.com/Bolumaile/gugugaga/releases/download/v1.0/SHA256SUMS.txt">SHA-256 校验文件</a>
</p>

## 第一次启动

1. [下载 Windows 64 位压缩包](https://github.com/Bolumaile/gugugaga/releases/download/v1.0/gugugaga-desktop-pet-win64.zip)，右键选择 **全部解压**。无需安装 Python，可以离线使用。
2. 打开解压后的 `gugugaga` 文件夹，双击 **`gugugaga.exe`**。请保留旁边的 `_internal` 文件夹。
3. 右键桌宠，选择 **动作预览与管理**，搜索「专注学习」「画一颗心给你」或「偷偷吃一口」即可点播。

> 当前版本未做代码签名，Windows 可能显示安全提示。请从本项目的发布页下载，并核对 SHA-256。

## 和她玩一会儿

- **拖动和甩出**　轻轻放下，她就留在那里。快速甩向相邻屏幕，她会滑过去，碰到桌面边缘还会反弹。
- **挑选动作**　右键打开「动作」就能点播。她默认连续轮播 77 条动作，在「陪伴小屋 → 动作」里可以预览、收藏，或关掉某个动作的自动播放。
- **发现彩蛋**　8 套互动故事里，推荐先试「偷吃被发现」。等她拿起饼干再点一下她，看看她会怎么做。钓鱼、看书和画画也有不同的结局。
- **一起专注**　在「专注陪伴」里关联待办，勾选「专注时播放学习故事」。开始计时，她就搬来小书桌。
- **盖好毯子**　在「统一设置」里找到「下一次入睡的睡姿」，选择「盖毯子」。目前选择「抱枕睡」时会回到趴睡。

## 使用帮助

<details>
<summary><b>找不到她、点不到她，或者想退出？</b></summary>

在 Windows 系统托盘里找到企鹅图标，必要时先展开隐藏的图标。右键打开菜单。

- **显示 / 隐藏** 可以让她重新出现。
- **整只穿透（再次点击恢复）** 可以恢复鼠标互动。
- **退出** 会关闭桌宠。同一时间只能运行一只，切换版本前请先退出旧版。

</details>

<details>
<summary><b>存档在哪里？更新时如何保留？</b></summary>

Windows 版默认把设置和存档放在 `%LOCALAPPDATA%\Gugugaga`。把这段路径粘贴到文件资源管理器的地址栏即可打开。更新前请退出桌宠，备份存档，再将新版解压到新文件夹。

需要便携模式时，在首次启动前于 `gugugaga.exe` 旁创建空文件 `portable.flag`。便携模式将数据写在程序旁边，文件夹需要可写。源码版通常存放在项目根目录。

聊天使用本地预设回复，语音界面仅演示操作流程。主动保存的长期记忆以明文存储在本机，请勿写入密码等敏感信息。分享桌宠时请使用发布页的原始压缩包，避免带上个人存档。

</details>

<details>
<summary><b>从源码运行、测试与打包</b></summary>

准备 Windows、Git 和 Python 3.11 至 3.13。首次运行时双击 `setup.bat`，安装完成后双击 `启动咕咕嘎嘎.bat`。启动遇到问题时，运行 `调试启动咕咕嘎嘎.bat` 查看错误信息。

在项目根目录打开 PowerShell，安装开发依赖后运行检查并打包。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe tools\public_tree_check.py
.\.venv\Scripts\python.exe tools\check_runner.py --group full
.\.venv\Scripts\python.exe build.py --output dist\release
```

每次打包请指定新的输出目录。面向 Windows 用户分发时，使用生成的 `gugugaga-desktop-pet-win64.zip`。

仓库包含桌宠入口、运行库、制作工具、测试和全部 86 个运行序列。原始视频、参考图、开发记录与本地缓存未收录。部分素材制作工具需要另行提供原图或视频，日常运行无需这些文件。

</details>
