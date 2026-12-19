@echo off
cd /d "%~dp0"

rem ---- 咕咕嘎嘎 调试启动（排查问题时用，保留控制台窗口）----

set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%PY%" goto found

set "PY=%USERPROFILE%\.workbuddy\binaries\python\envs\doro\Scripts\python.exe"
if exist "%PY%" goto found

echo [错误] 找不到带 PySide6 的 Python 解释器，先双击 setup.bat。
pause
exit /b 1

:found
"%PY%" "%~dp0tools\environment_check.py"
if errorlevel 1 (
    pause
    exit /b 1
)
echo [咕咕嘎嘎] 解释器: %PY%
"%PY%" -c "import PySide6; print('[咕咕嘎嘎] PySide6', PySide6.__version__)"
echo.

"%PY%" "%~dp0gugugaga_skel.py"
set "RC=%errorlevel%"

echo.
echo ============ 咕咕嘎嘎 已退出，退出码 = %RC% ============
if not "%RC%"=="0" (
    echo 有异常退出，把上面的报错文字截图发出来。
)
pause
exit /b %RC%
