@echo off
rem DisableCloseButton 调试启动（本文件为 GBK/ANSI 编码，请勿另存为 UTF-8）
rem 带控制台窗口启动，报错信息直接可见，用于排障
set "ROOT=%~dp0.."
for %%i in ("%ROOT%") do set "ROOT=%%~fi"
cd /d "%ROOT%"
title DisableCloseButton - debug

set "PY="
if defined PYTHON_EXE call :pick "%PYTHON_EXE%"
call :pick "E:\ruanjian\Anaconda3\python.exe"
call :pick "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
for /f "delims=" %%i in ('where python 2^>nul') do if not defined PY call :pick "%%i"

if not defined PY (
  echo [DisableCloseButton] 未找到可用的 Python（需要 Python 3.8+ 且自带 tkinter）。
  echo 请安装 Python 后重试，或设置环境变量 PYTHON_EXE 指向你的 python.exe。
  echo.
  pause
  exit /b 1
)

echo [DisableCloseButton] 使用解释器：%PY%
echo.
"%PY%" "%ROOT%\disable_close_button.py" %*
echo.
echo 程序已退出（退出码 %ERRORLEVEL%）。按任意键关闭窗口。
pause >nul
exit /b 0

:pick
if defined PY exit /b 0
if "%~1"=="" exit /b 0
if not exist "%~1" exit /b 0
"%~1" -c "import tkinter" >nul 2>&1
if errorlevel 1 exit /b 0
set "PY=%~1"
exit /b 0