@echo off
cd /d "%~dp0"

rem ---- 咕咕嘎嘎 首次使用：建一个本项目专用的虚拟环境并装依赖 ----
rem 只需要双击这一次。建好以后日常用 启动咕咕嘎嘎.bat。

set "VENV=%~dp0.venv"
set "PYV=%VENV%\Scripts\python.exe"

if exist "%PYV%" goto repair


rem 先找 Python：优先 py 启动器，其次 PATH 上的 python
set "SYS="
where py >nul 2>&1
if not errorlevel 1 set "SYS=py -3"
if not defined SYS (
    where python >nul 2>&1
    if not errorlevel 1 set "SYS=python"
)

rem 这一步专门挡 Windows 商店那个假 python：它在 PATH 上，但一跑就弹商店
if defined SYS (
    %SYS% -c "import sys" >nul 2>&1
    if errorlevel 1 set "SYS="
)

if not defined SYS (
    echo [错误] 没找到能用的 Python。
    echo        去 python.org 装 3.11 到 3.13 都行，安装时勾上 "Add python.exe to PATH"，
    echo        装完重新双击这个 setup.bat。
    pause
    exit /b 1
)

echo [咕咕嘎嘎] 用 %SYS% 建虚拟环境：%VENV%
%SYS% -m venv "%VENV%"
if not exist "%PYV%" (
    echo [错误] 虚拟环境没建起来，上面有原因。
    pause
    exit /b 1
)

:repair
"%PYV%" "%~dp0tools\environment_check.py" --repair
set "RC=%errorlevel%"
if not "%RC%"=="0" (
    echo Environment setup failed. Run setup.bat again to retry.
    pause
    exit /b %RC%
)
echo Runtime is ready. Use the launcher to start the pet.
pause
exit /b 0
