# -*- mode: python ; coding: utf-8 -*-
# DisableCloseButton 的 PyInstaller 打包配置（单文件、无控制台）
#
# 构建：双击 scripts\build.bat（或按 README「构建 exe」手动执行）
# 产物：dist\DisableCloseButton-<版本号>-win64\DisableCloseButton\DisableCloseButton.exe
#       build.bat 还会生成分发包 dist\DisableCloseButton-<版本号>-win64.zip
# 中间文件：build\pyinstaller（--distpath / --workpath 由构建命令指定）
#
# 要点：
#   1) datas 把 assets\app.ico 打进 exe 的 assets\ 子目录，运行时经 sys._MEIPASS
#      读取（见 resource_path(ICON_REL)）；
#   2) icon= 同时设置 exe 文件图标与任务栏/托盘缺省图标；
#   3) console=False 去掉命令行黑框；
#   4) hiddenimports 显式列出 winreg（脚本内 try-import，静态分析可能漏收）；
#      binaries 显式带上 Anaconda 特有的运行时 DLL（venv 打包时不在搜索路径上，
#      缺了会报 “DLL load failed”：_ctypes 缺 ffi.dll；tkinter 缺 tcl86t/tk86t/zlib）；
#   5) 所有路径都基于 SPECPATH 推导，因此在任意工作目录下调用本 spec 都能正确解析。
import os

ROOT = os.path.dirname(SPECPATH)
SRC = os.path.join(ROOT, "disable_close_button.py")
ICON = os.path.join(ROOT, "assets", "app.ico")

ANACONDA_BIN = os.environ.get("ANACONDA_LIB_BIN", r"E:\ruanjian\Anaconda3\Library\bin")
binaries = []
for _dll in ("ffi.dll", "libffi-8.dll", "tcl86t.dll", "tk86t.dll", "zlib.dll"):
    _p = os.path.join(ANACONDA_BIN, _dll)
    if os.path.exists(_p):
        binaries.append((_p, "."))

a = Analysis(
    [SRC],
    pathex=[ROOT],
    binaries=binaries,
    datas=[(ICON, "assets")],
    hiddenimports=['winreg', '_tkinter'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'pystray', 'PIL', 'numpy', 'pandas', 'matplotlib', 'scipy',
        'pytest', 'IPython', 'jedi', 'PyQt5', 'PySide2', 'PyQt6',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='DisableCloseButton',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,      # 单文件模式必须为 None
    console=False,            # 不弹命令行窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON,
)
