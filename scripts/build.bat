@echo off
rem DisableCloseButton 一键构建脚本（本文件为 GBK/ANSI 编码，请勿另存为 UTF-8）
rem 产物：dist\DisableCloseButton-<版本号>-win64\DisableCloseButton\DisableCloseButton.exe
rem 分发包：dist\DisableCloseButton-<版本号>-win64.zip（解压得到同一层结构）
rem 版本号取自 disable_close_button.py 的 VERSION 常量
rem 中间文件：build\pyinstaller；构建用虚拟环境：build\env
setlocal
set "ROOT=%~dp0.."
for %%i in ("%ROOT%") do set "ROOT=%%~fi"
cd /d "%ROOT%"

set "ENV=%ROOT%\build\env"
set "PY=%ENV%\Scripts\python.exe"

set "VER="
for /f "tokens=2 delims== " %%v in ('findstr /b /c:"VERSION = " "%ROOT%\disable_close_button.py"') do set "VER=%%~v"
if not defined VER (
  echo [build] 无法从 disable_close_button.py 解析 VERSION 常量，构建中止。
  pause
  exit /b 1
)

set "VERDIR=%ROOT%\dist\DisableCloseButton-%VER%-win64"
set "OUTDIR=%VERDIR%\DisableCloseButton"
set "ZIP=%ROOT%\dist\DisableCloseButton-%VER%-win64.zip"

if not exist "%PY%" (
  echo [build] 构建环境不存在，正在用 Anaconda Python 创建 %ENV% ...
  "E:\ruanjian\Anaconda3\python.exe" -m venv --system-site-packages "%ENV%"
  "%PY%" -m pip install -U pip pyinstaller
)

echo [build] 版本：%VER%
echo [build] 1/4 检查图标 assets\app.ico ...
if exist "%ROOT%\assets\app.ico" (
  echo [build] 已存在，跳过生成。
) else (
  "%PY%" "%ROOT%\packaging\make_icon.py"
  if errorlevel 1 (
    echo [build] 图标生成失败（生成图标需要 Pillow）。
    pause
    exit /b 1
  )
)

echo [build] 2/4 清理旧产物 ...
if exist "%VERDIR%" rd /s /q "%VERDIR%"
if exist "%ZIP%" del /q "%ZIP%"

echo [build] 3/4 PyInstaller 打包（单文件 / 无控制台）...
"%PY%" -m PyInstaller --noconfirm --clean --distpath "%OUTDIR%" --workpath "%ROOT%\build\pyinstaller" "%ROOT%\packaging\disable_close_button.spec"
if errorlevel 1 (
  echo [build] 打包失败，请检查上方错误信息。
  pause
  exit /b 1
)

echo [build] 4/4 生成分发压缩包 ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path '%VERDIR%' -DestinationPath '%ZIP%' -Force"
if errorlevel 1 (
  echo [build] 压缩包生成失败。
  pause
  exit /b 1
)

echo.
echo [build] 完成：
echo [build]   exe : %OUTDIR%\DisableCloseButton.exe
echo [build]   zip : %ZIP%
pause