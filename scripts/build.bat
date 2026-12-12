@echo off
rem DisableCloseButton 一键构建脚本（本文件为 GBK/ANSI 编码，请勿另存为 UTF-8）
rem 产物：dist\DisableCloseButton.exe；中间文件：build\pyinstaller；构建用虚拟环境：build\env
set "ROOT=%~dp0.."
for %%i in ("%ROOT%") do set "ROOT=%%~fi"
cd /d "%ROOT%"

set "ENV=%ROOT%\build\env"
set "PY=%ENV%\Scripts\python.exe"

if not exist "%PY%" (
  echo [build] 构建环境不存在，正在用 Anaconda Python 创建 %ENV% ...
  "E:\ruanjian\Anaconda3\python.exe" -m venv --system-site-packages "%ENV%"
  "%PY%" -m pip install -U pip pyinstaller
)

echo [build] 1/3 检查图标 assets\app.ico ...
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

echo [build] 2/3 PyInstaller 打包（单文件 / 无控制台）...
"%PY%" -m PyInstaller --noconfirm --clean --distpath "%ROOT%\dist" --workpath "%ROOT%\build\pyinstaller" "%ROOT%\packaging\disable_close_button.spec"
if errorlevel 1 (
  echo [build] 打包失败，请检查上方错误信息。
  pause
  exit /b 1
)

echo [build] 3/3 完成：%ROOT%\dist\DisableCloseButton.exe
pause