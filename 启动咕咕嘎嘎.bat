@echo off
cd /d "%~dp0"

rem ---- 咕咕嘎嘎 日常启动（双击用这个）----
rem 解释器找法：先用本项目自带的 .venv（setup.bat 建的），
rem 再退回开发机上那个专用环境。两个都没有就提示去跑 setup.bat。

set "PYW=%~dp0.venv\Scripts\pythonw.exe"
if exist "%PYW%" goto found

set "PYW=%USERPROFILE%\.workbuddy\binaries\python\envs\doro\Scripts\pythonw.exe"
if exist "%PYW%" goto found

echo [错误] 找不到带 PySide6 的 Python 解释器。
echo        先双击 setup.bat 建好本项目专用的虚拟环境。
pause
exit /b 1

:found
for %%I in ("%PYW%") do set "PYC=%%~dpIpython.exe"
"%PYC%" "%~dp0tools\environment_check.py"
if errorlevel 1 (
    pause
    exit /b 1
)
set "LOGFILE=%~dp0咕咕嘎嘎_error.log"
if exist "%LOGFILE%" del "%LOGFILE%" >nul 2>&1

rem pythonw 启动 = 不弹控制台窗口
start "" "%PYW%" "%~dp0gugugaga_skel.py"

rem 等 2 秒：崩了会留下错误日志，就地打印出来，别让失败静悄悄
ping -n 3 127.0.0.1 >nul
if exist "%LOGFILE%" (
    echo.
    echo ============ 咕咕嘎嘎 启动失败，报错信息如下 ============
    type "%LOGFILE%"
    echo ====================================================
    echo.
    echo 完整日志: %LOGFILE%
    pause
)
exit /b 0
