#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
DisableCloseButton —— 让指定程序的窗口右上角“关闭(X)”按钮失效。

用法：
    dist\\DisableCloseButton-0.1-win64\\DisableCloseButton\\DisableCloseButton.exe   打包后的单文件 exe（无控制台）
    pythonw disable_close_button.py             源码方式启动图形界面
    pythonw disable_close_button.py --minimized 启动即隐藏到托盘并自动监听（开机自启用）
    python  disable_close_button.py --selftest  无界面自检（记事本验证禁用/恢复 + 托盘可用性）

托盘行为：
    - 点主窗口右上角关闭按钮 → 隐藏到系统托盘（首次给出气泡提示），程序继续在后台监听；
    - 左键单击托盘图标 → 重新显示并激活主窗口（保留原有界面状态）；
    - 右键托盘图标 → 菜单「显示主界面 / 退出」，只有选“退出”才真正结束进程；
    - 托盘用纯 ctypes 调 Shell_NotifyIconW 实现，无第三方依赖，图标从 exe 内嵌资源读取。

原理：
    1. 定时轮询系统进程，按配置的 exe 路径找出目标进程 PID；
    2. 用 EnumWindows 找到这些进程的顶层可见窗口；
    3. 取得窗口的系统菜单（GetSystemMenu），把 SC_CLOSE 项置为“禁用+灰显”，
       并 DrawMenuBar 重绘标题栏 —— 关闭按钮变灰且点击无效；
       可选“彻底隐藏”模式：再去掉 WS_SYSMENU 样式，关闭按钮直接消失；
    4. 可选安装 WH_KEYBOARD_LL 低级键盘钩子，拦截目标窗口上的 Alt+F4。

依赖：仅 Python 标准库（tkinter 做界面）+ Windows 系统 API（ctypes 直接调用），
      无需 pip 安装任何第三方包。
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime

try:
    import winreg  # 仅 Windows，标准库
except Exception:  # pragma: no cover
    winreg = None

# ---------------------------------------------------------------- 常量 / 目录

APP_NAME = "DisableCloseButton"
VERSION = "0.1"
AUTHOR_TEXT = "作者：Y_jun"
GITHUB_TEXT = "GitHub"
GITHUB_URL = "https://github.com/Yjun233/DisableCloseButton"
IS_FROZEN = getattr(sys, "frozen", False)
# 打包成单文件 exe 后：__file__ 在临时解包目录，配置/日志应跟着 exe 走
if IS_FROZEN:
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")
LOG_DIR = os.path.join(BASE_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "disable_close_button.log")
LOG_MAX_BYTES = 1_000_000
ICON_REL = os.path.join("assets", "app.ico")


def resource_path(rel: str) -> str:
    """定位内嵌资源：打包后从 PyInstaller 的解包目录(_MEIPASS)读，源码运行从脚本目录读。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        p = os.path.join(base, rel)
        if os.path.exists(p):
            return p
    return os.path.join(BASE_DIR, rel)

# Win32
GWL_STYLE = -16
WS_SYSMENU = 0x00080000
WS_MAXIMIZEBOX = 0x00010000     # 最大化按钮
WS_THICKFRAME = 0x00040000      # 可拉伸边框
SC_CLOSE = 0xF060
MF_BYCOMMAND = 0x00000000
MF_GRAYED = 0x00000001
MF_DISABLED = 0x00000002
MFS_GRAYED = 0x00000003

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020

GW_OWNER = 4
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MAX_PATH = 260

WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_QUIT = 0x0012
WH_KEYBOARD_LL = 13
VK_F4 = 0x73
LLKHF_ALTDOWN = 0x00000020

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

# ---------------------------------------------------------------- Win32 包装

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_psapi = ctypes.WinDLL("psapi", use_last_error=True)
try:
    _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
except Exception:  # pragma: no cover
    _dwmapi = None

HWND = wt.HWND
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_int, wt.WPARAM, wt.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


_user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
_user32.EnumWindows.restype = wt.BOOL
_user32.IsWindow.restype = wt.BOOL
_user32.IsWindowVisible.restype = wt.BOOL
_user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
_user32.GetWindowThreadProcessId.restype = wt.DWORD
_user32.GetWindowTextLengthW.argtypes = [wt.HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.GetWindow.argtypes = [wt.HWND, ctypes.c_uint]
_user32.GetWindow.restype = wt.HWND
_user32.GetSystemMenu.argtypes = [wt.HWND, wt.BOOL]
_user32.GetSystemMenu.restype = ctypes.c_void_p
_user32.EnableMenuItem.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
_user32.EnableMenuItem.restype = ctypes.c_int
_user32.GetMenuState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
_user32.GetMenuState.restype = ctypes.c_uint
_user32.GetMenuItemCount.argtypes = [ctypes.c_void_p]
_user32.GetMenuItemCount.restype = ctypes.c_int
_user32.DrawMenuBar.argtypes = [wt.HWND]
_user32.DrawMenuBar.restype = wt.BOOL
_user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
_user32.GetWindowLongW.restype = ctypes.c_long
_user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
_user32.SetWindowLongW.restype = ctypes.c_long
_user32.SetWindowPos.argtypes = [
    wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint
]
_user32.SetWindowPos.restype = wt.BOOL
_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wt.HWND
_user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
_user32.SetWindowsHookExW.restype = ctypes.c_void_p
_user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
_user32.CallNextHookEx.restype = ctypes.c_long
_user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
_user32.UnhookWindowsHookEx.restype = wt.BOOL
_user32.PostThreadMessageW.argtypes = [wt.DWORD, ctypes.c_uint, wt.WPARAM, wt.LPARAM]
_user32.PostThreadMessageW.restype = wt.BOOL
_user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, ctypes.c_uint, ctypes.c_uint]
_user32.GetMessageW.restype = ctypes.c_int

_kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_kernel32.OpenProcess.restype = wt.HANDLE
_kernel32.CloseHandle.argtypes = [wt.HANDLE]
_kernel32.CloseHandle.restype = wt.BOOL
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)
]
_kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
_kernel32.GetCurrentThreadId.argtypes = []
_kernel32.GetCurrentThreadId.restype = wt.DWORD
_psapi.EnumProcesses.argtypes = [ctypes.POINTER(wt.DWORD), wt.DWORD, ctypes.POINTER(wt.DWORD)]
_psapi.EnumProcesses.restype = wt.BOOL

if _dwmapi is not None:
    _dwmapi.DwmGetWindowAttribute.argtypes = [
        wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD
    ]
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_shell32.IsUserAnAdmin.restype = wt.BOOL
_shell32.ShellExecuteW.argtypes = [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR,
                                   wt.LPCWSTR, ctypes.c_int]
_shell32.ShellExecuteW.restype = wt.HINSTANCE

# ---- 托盘相关常量
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B
WM_COMMAND = 0x0111
WM_CLOSE_MSG = 0x0010
WM_DESTROY = 0x0002
WM_NULL = 0x0000
WM_USER_TRAY = 0x0400 + 1          # WM_USER + 1

NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2
NIF_MESSAGE = 0x01
NIF_ICON = 0x02
NIF_TIP = 0x04
NIF_INFO = 0x10
NIIF_INFO = 0x01
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x10
LR_DEFAULTSIZE = 0x40
TPM_RIGHTBUTTON = 0x0002
TPM_BOTTOMALIGN = 0x0020
TPM_RETURNCMD = 0x0100
HWND_MESSAGE = -3                  # 仅消息窗口
MF_STRING = 0x0000
MF_SEPARATOR = 0x0800


class NOTIFYICONDATAW(ctypes.Structure):
    class _UNION(ctypes.Union):
        _fields_ = [("uTimeout", wt.DWORD), ("uVersion", wt.DWORD)]

    _anonymous_ = ("u",)
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("u", _UNION),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
        ("guidItem", ctypes.c_ubyte * 16),
        ("hBalloonIcon", wt.HICON),
    ]


LRESULT = ctypes.c_ssize_t       # 与指针等宽的有符号整数（x64 下 8 字节）
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", ctypes.c_void_p),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


_shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
_shell32.Shell_NotifyIconW.restype = wt.BOOL
_user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
_user32.LoadImageW.restype = wt.HANDLE
_user32.DestroyIcon.argtypes = [wt.HICON]
_user32.DestroyIcon.restype = wt.BOOL
_user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
_user32.RegisterClassExW.restype = wt.ATOM
_user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
]
_user32.CreateWindowExW.restype = wt.HWND
_user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
_user32.DefWindowProcW.restype = LRESULT
_user32.DestroyWindow.argtypes = [wt.HWND]
_user32.DestroyWindow.restype = wt.BOOL
_user32.PostQuitMessage.argtypes = [ctypes.c_int]
_user32.SetForegroundWindow.argtypes = [wt.HWND]
_user32.SetForegroundWindow.restype = wt.BOOL
_user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
_user32.GetCursorPos.restype = wt.BOOL
_user32.CreatePopupMenu.argtypes = []
_user32.CreatePopupMenu.restype = wt.HMENU
_user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
_user32.AppendMenuW.restype = wt.BOOL
_user32.TrackPopupMenuEx.argtypes = [
    wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, wt.HWND, ctypes.c_void_p
]
_user32.TrackPopupMenuEx.restype = wt.BOOL
_user32.DestroyMenu.argtypes = [wt.HMENU]
_user32.DestroyMenu.restype = wt.BOOL
_user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
_user32.PostMessageW.restype = wt.BOOL
_user32.GetSystemMetrics.argtypes = [ctypes.c_int]
_user32.GetSystemMetrics.restype = ctypes.c_int


def _set_dpi_aware() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            _user32.SetProcessDPIAware()
        except Exception:
            pass


# ---------------------------------------------------------------- 通用小工具

def norm_path(p: str) -> str:
    """统一路径写法，便于比较（忽略大小写、斜杠方向）。"""
    try:
        return os.path.normcase(os.path.abspath(os.path.expanduser(str(p))))
    except Exception:
        return os.path.normcase(str(p))


def item_name(it: dict) -> str:
    """条目的程序文件名（不含目录）；同名匹配条目存的本身就是文件名。"""
    return os.path.basename(str(it.get("path", "")))


def is_admin() -> bool:
    """当前进程是否以管理员权限运行。"""
    try:
        return bool(_shell32.IsUserAnAdmin())
    except Exception:
        return False


def now_str() -> str:
    return datetime.now().strftime("%H:%M:%S")


def enum_pids() -> list:
    buf_len = 4096
    while True:
        buf = (wt.DWORD * buf_len)()
        needed = wt.DWORD(0)
        if not _psapi.EnumProcesses(buf, ctypes.sizeof(buf), ctypes.byref(needed)):
            return []
        got = needed.value // ctypes.sizeof(wt.DWORD)
        if got < buf_len:
            return list(buf[:got])
        buf_len *= 2


def get_process_path(pid: int) -> str:
    h = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(MAX_PATH * 2)
        size = wt.DWORD(MAX_PATH * 2)
        if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        _kernel32.CloseHandle(h)


def get_window_pid(hwnd: int) -> int:
    pid = wt.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def get_window_title(hwnd: int) -> str:
    n = _user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def is_cloaked(hwnd: int) -> bool:
    """过滤 UWP / 虚拟桌面的隐藏窗口。"""
    if _dwmapi is None:
        return False
    val = wt.DWORD(0)
    try:
        r = _dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val)
        )
        return r == 0 and val.value != 0
    except Exception:
        return False


def enum_top_windows() -> list:
    out = []

    def _cb(hwnd, _lparam):
        out.append(hwnd)
        return True

    cb = WNDENUMPROC(_cb)
    _user32.EnumWindows(cb, 0)
    return out


def is_protectable_window(hwnd: int) -> bool:
    """顶层、可见、有标题、无属主、未隐藏的窗口。"""
    if not _user32.IsWindowVisible(hwnd):
        return False
    if _user32.GetWindow(hwnd, GW_OWNER):
        return False
    if not get_window_title(hwnd):
        return False
    if is_cloaked(hwnd):
        return False
    return True


# ---------------------------------------------------------------- 日志

_log_lock = threading.Lock()


def write_log(msg: str) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    with _log_lock:
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > LOG_MAX_BYTES:
                with open(LOG_FILE, "w", encoding="utf-8") as f:
                    f.write("")
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


# ---------------------------------------------------------------- 配置

DEFAULT_CONFIG = {
    # [{"path": r"C:\...\app.exe", "enabled": True},
    #  {"path": "notepad.exe", "match_by_name": True, "enabled": True}]  ← 同名匹配条目
    "items": [],
    "options": {
        "poll_interval": 1.0,        # 轮询间隔（秒）
        "block_alt_f4": True,        # 拦截目标窗口的 Alt+F4
        "autostart_monitor": True,   # 程序启动即开始监听
    },
}


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))  # 深拷贝
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data.get("items"), list):
                cfg["items"] = [
                    {"path": str(it.get("path", "")),
                     "match_by_name": bool(it.get("match_by_name", False)),
                     "enabled": bool(it.get("enabled", True))}
                    for it in data["items"]
                    if it.get("path")
                ]
            if isinstance(data.get("options"), dict):
                cfg["options"].update(
                    {k: v for k, v in data["options"].items() if k in cfg["options"]}
                )
    except Exception:
        traceback.print_exc()
    return cfg


def save_config(cfg: dict) -> bool:
    try:
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_FILE)
        return True
    except Exception:
        traceback.print_exc()
        return False


# ---------------------------------------------------------------- 开机自启

def autostart_command() -> str:
    if IS_FROZEN:
        # 打包成 exe 后：自启的就是 exe 本身
        return f'"{sys.executable}" --minimized'
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        pw = exe[: -len("python.exe")] + "pythonw.exe"
        if os.path.exists(pw):
            exe = pw
    script = os.path.abspath(__file__)
    return f'"{exe}" "{script}" --minimized'


def get_autostart() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, APP_NAME)
            return bool(val)
    except Exception:
        return False


def set_autostart(enable: bool) -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_WRITE) as k:
            if enable:
                winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(k, APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        traceback.print_exc()
        return False


# ---------------------------------------------------------------- 核心守护

class Guardian:
    """定时轮询 + 修改目标窗口系统菜单，使关闭按钮失效。"""

    def __init__(self, cfg_provider, log_fn):
        self._cfg = cfg_provider          # callable -> dict
        self._log = log_fn                # callable(str)
        self._stop = threading.Event()
        self._thread = None
        self._hook_thread = None
        self._hook_id = None
        self._hook_thread_id = 0
        self._hook_proc_ref = None
        self._pid_cache = {}              # pid -> image path
        self.locked = {}                  # hwnd -> {"title":..., "pid":..., "style":...}
        self._tick_count = 0
        self.target_pids = {}             # pid -> 命中的 exe 路径（供 Alt+F4 钩子用）
        self.running = False

    # -------- 生命周期

    def start(self):
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="guardian")
        self._thread.start()
        self.running = True

    def stop(self, restore: bool = True):
        self._stop.set()
        self._stop_hook()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)
        self._thread = None
        self.running = False
        if restore:
            self.restore_all()

    def restore_all(self):
        for hwnd in list(self.locked.keys()):
            self.unlock_window(hwnd)
        self.target_pids.clear()

    # -------- 主循环

    def _loop(self):
        self._start_hook()
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception:
                self._log("轮询异常：" + traceback.format_exc(limit=2).strip().splitlines()[-1])
            interval = float(self._cfg()["options"].get("poll_interval", 1.0) or 1.0)
            self._stop.wait(max(0.2, interval))

    def _tick(self):
        self._tick_count += 1
        cfg = self._cfg()
        items = [it for it in cfg["items"] if it.get("enabled", True) and it.get("path")]

        # 1) 找出目标进程
        self.target_pids = self._find_target_pids(items)

        # 2) 清理已消失的窗口记录
        for hwnd in list(self.locked.keys()):
            if not _user32.IsWindow(hwnd):
                self.locked.pop(hwnd, None)

        if not self.target_pids:
            return

        # 3) 锁定这些进程的顶层窗口
        force = (self._tick_count % 10 == 0)  # 周期性重刷，防止程序自行恢复菜单
        for hwnd in enum_top_windows():
            pid = get_window_pid(hwnd)
            if pid == 0 or pid == os.getpid():
                continue
            if pid not in self.target_pids:
                continue
            if not is_protectable_window(hwnd):
                continue
            self.lock_window(hwnd, pid, force=force)

    def _find_target_pids(self, items) -> dict:
        if not items:
            return {}
        path_set = {}
        name_set = set()
        for it in items:
            if it.get("match_by_name"):
                # 同名匹配条目：只比程序文件名，不看目录
                name_set.add(item_name(it).lower())
            else:
                np = norm_path(it["path"])
                path_set[np] = it["path"]
        if not path_set and not name_set:
            return {}

        # 增量维护 pid -> path 缓存
        current = set(enum_pids())
        for dead in [p for p in self._pid_cache if p not in current]:
            self._pid_cache.pop(dead, None)
        for pid in current:
            if pid in self._pid_cache:
                continue
            p = get_process_path(pid)
            if p:
                self._pid_cache[pid] = p

        hits = {}
        for pid, p in self._pid_cache.items():
            np = norm_path(p)
            if np in path_set:
                hits[pid] = p
            elif name_set and os.path.basename(np).lower() in name_set:
                hits[pid] = p
        return hits

    # -------- 窗口加锁 / 解锁

    def lock_window(self, hwnd: int, pid: int, hide: bool = False,
                    force: bool = False) -> bool:
        if hwnd in self.locked and not force:
            return False
        is_new = hwnd not in self.locked
        title = get_window_title(hwnd)
        info = self.locked.get(hwnd) or {"title": title, "pid": pid}

        ok = False
        hmenu = _user32.GetSystemMenu(hwnd, False)
        if hmenu:
            old = _user32.EnableMenuItem(
                hmenu, SC_CLOSE, MF_BYCOMMAND | MF_DISABLED | MF_GRAYED
            )
            if old != -1:
                _user32.DrawMenuBar(hwnd)
                ok = True

        if hide:
            style = _user32.GetWindowLongW(hwnd, GWL_STYLE)
            if style & WS_SYSMENU:
                info["orig_style"] = style
                _user32.SetWindowLongW(hwnd, GWL_STYLE, style & ~WS_SYSMENU)
                _user32.SetWindowPos(
                    hwnd, None, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
                )
                ok = True

        if ok:
            info["title"] = title
            info["pid"] = pid
            self.locked[hwnd] = info
            if is_new:
                self._log(f"已锁定窗口：{title[:40]} (pid={pid})")
        return ok

    def unlock_window(self, hwnd: int) -> None:
        info = self.locked.pop(hwnd, None)
        try:
            _user32.GetSystemMenu(hwnd, True)  # 恢复默认系统菜单
            if info and "orig_style" in info:
                _user32.SetWindowLongW(hwnd, GWL_STYLE, info["orig_style"])
                _user32.SetWindowPos(
                    hwnd, None, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
                )
            _user32.DrawMenuBar(hwnd)
            if info:
                self._log(f"已恢复窗口：{str(info.get('title', ''))[:40]}")
        except Exception:
            pass

    # -------- Alt+F4 低级键盘钩子（无需注入 DLL，可在 Python 中安装）

    def _start_hook(self):
        def _proc(nCode, wParam, lParam):
            try:
                if nCode >= 0 and wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    kb = ctypes.cast(
                        ctypes.c_void_p(lParam), ctypes.POINTER(KBDLLHOOKSTRUCT)
                    ).contents
                    if kb.vkCode == VK_F4 and (kb.flags & LLKHF_ALTDOWN):
                        if self._cfg()["options"].get("block_alt_f4", True):
                            hwnd = _user32.GetForegroundWindow()
                            if hwnd and get_window_pid(hwnd) in self.target_pids:
                                self._log("已拦截 Alt+F4 关闭请求")
                                return 1  # 吞掉按键
            except Exception:
                pass
            return _user32.CallNextHookEx(self._hook_id, nCode, wParam, lParam)

        def _thread():
            self._hook_thread_id = _kernel32.GetCurrentThreadId()
            self._hook_proc_ref = HOOKPROC(_proc)
            self._hook_id = _user32.SetWindowsHookExW(
                WH_KEYBOARD_LL, self._hook_proc_ref, None, 0
            )
            if not self._hook_id:
                self._log("Alt+F4 钩子安装失败（不影响关闭按钮禁用）")
                return
            msg = wt.MSG()
            while not self._stop.is_set():
                r = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if r <= 0:
                    break
            _user32.UnhookWindowsHookEx(self._hook_id)
            self._hook_id = None

        self._hook_thread = threading.Thread(target=_thread, daemon=True, name="kbdhook")
        self._hook_thread.start()

    def _stop_hook(self):
        if self._hook_thread_id:
            _user32.PostThreadMessageW(self._hook_thread_id, WM_QUIT, 0, 0)
        if self._hook_thread and self._hook_thread.is_alive():
            self._hook_thread.join(timeout=2)
        self._hook_thread = None
        self._hook_thread_id = 0


# ---------------------------------------------------------------- 系统托盘

class TrayIcon:
    """纯 ctypes 实现的系统托盘（Shell_NotifyIconW），无第三方依赖。

    - 回调事件通过 App 提供的线程安全队列转发到 tkinter 主线程；
    - stop() 会移除图标、销毁消息窗口并结束消息泵线程。
    """

    CMD_SHOW = 2001
    CMD_EXIT = 2002

    def __init__(self, icon_path, tip, on_show, on_exit, log_fn):
        self._icon_path = icon_path
        self._tip = tip
        self._on_show = on_show
        self._on_exit = on_exit
        self._log = log_fn
        self._thread = None
        self._hwnd = None
        self._hicon = None
        self._added = False
        self._nid = None
        self._wndproc_ref = None

    @property
    def ready(self) -> bool:
        return bool(self._added and self._hwnd)

    def start(self) -> bool:
        self._thread = threading.Thread(target=self._run, daemon=True, name="tray")
        self._thread.start()
        for _ in range(60):                     # 最多等 3 秒
            if self.ready or not self._thread.is_alive():
                break
            time.sleep(0.05)
        return self.ready

    def stop(self) -> None:
        if self._hwnd:
            _user32.PostMessageW(self._hwnd, WM_CLOSE_MSG, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)
        self._thread = None

    def show_balloon(self, title: str, text: str) -> None:
        if not self.ready or not self._nid:
            return
        nid = self._nid
        nid.uFlags = NIF_INFO
        nid.szInfo = (text or "")[:255]
        nid.szInfoTitle = (title or APP_NAME)[:63]
        nid.dwInfoFlags = NIIF_INFO
        nid.uTimeout = 5000
        if not _shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid)):
            self._log("托盘：气泡提示显示失败")

    # ---- 内部实现

    def _run(self) -> None:
        hinst = _kernel32.GetModuleHandleW(None)
        self._wndproc_ref = WNDPROC(self._wndproc)

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = f"{APP_NAME}TrayWnd"
        if not _user32.RegisterClassExW(ctypes.byref(wc)) and ctypes.get_last_error() != 1410:
            self._log(f"托盘：注册窗口类失败（error={ctypes.get_last_error()}）")
            return

        self._hwnd = _user32.CreateWindowExW(
            0, wc.lpszClassName, f"{APP_NAME}Tray", 0,
            0, 0, 0, 0, HWND_MESSAGE, None, hinst, None,
        )
        if not self._hwnd:
            self._log(f"托盘：创建消息窗口失败（error={ctypes.get_last_error()}）")
            return

        self._hicon = _user32.LoadImageW(
            None, self._icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
        )
        if not self._hicon:
            self._log(f"托盘：加载图标失败（{self._icon_path}）")

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | (NIF_ICON if self._hicon else 0) | NIF_TIP
        nid.uCallbackMessage = WM_USER_TRAY
        nid.hIcon = self._hicon
        nid.szTip = self._tip[:127]
        if not _shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
            self._log(f"托盘：图标添加失败（error={ctypes.get_last_error()}）")
            return
        self._nid = nid
        self._added = True
        self._log("托盘图标已创建")

        msg = wt.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _user32.TranslateMessage(ctypes.byref(msg))
            _user32.DispatchMessageW(ctypes.byref(msg))

        # 消息循环结束：清理
        if self._added:
            _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            self._added = False
        if self._hicon:
            _user32.DestroyIcon(self._hicon)
            self._hicon = None
        self._log("托盘图标已移除")

    def _wndproc(self, hwnd, umsg, wparam, lparam):
        try:
            if umsg == WM_USER_TRAY:
                self._on_tray_event(lparam)
                return 0
            if umsg == WM_CLOSE_MSG:
                _user32.DestroyWindow(hwnd)
                return 0
            if umsg == WM_DESTROY:
                _user32.PostQuitMessage(0)
                return 0
        except Exception:
            traceback.print_exc()
        return _user32.DefWindowProcW(hwnd, umsg, wparam, lparam)

    def _on_tray_event(self, event) -> None:
        if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
            self._fire(self._on_show)                 # 左键：显示主界面
        elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
            self._show_menu()                         # 右键：弹出菜单

    def _show_menu(self) -> None:
        pt = wt.POINT()
        _user32.GetCursorPos(ctypes.byref(pt))
        _user32.SetForegroundWindow(self._hwnd)       # 让菜单能收到第一次点击
        menu = _user32.CreatePopupMenu()
        if not menu:
            return
        _user32.AppendMenuW(menu, MF_STRING, self.CMD_SHOW, "显示主界面")
        _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        _user32.AppendMenuW(menu, MF_STRING, self.CMD_EXIT, "退出")
        cmd = _user32.TrackPopupMenuEx(
            menu, TPM_RIGHTBUTTON | TPM_BOTTOMALIGN | TPM_RETURNCMD,
            pt.x, pt.y, self._hwnd, None,
        )
        _user32.DestroyMenu(menu)
        _user32.PostMessageW(self._hwnd, WM_NULL, 0, 0)
        if cmd == self.CMD_SHOW:
            self._fire(self._on_show)
        elif cmd == self.CMD_EXIT:
            self._fire(self._on_exit)

    def _fire(self, fn) -> None:
        if fn:
            try:
                fn()
            except Exception:
                traceback.print_exc()


# ---------------------------------------------------------------- 界面

class App:
    def __init__(self, root, start_monitor: bool = False, start_hidden: bool = False):
        import tkinter as tk
        from tkinter import ttk, filedialog, messagebox

        self.tk = tk
        self.ttk = ttk
        self.filedialog = filedialog
        self.messagebox = messagebox

        self.root = root
        self.cfg = load_config()
        self.msgq = queue.Queue()
        self.uiq = queue.Queue()          # 托盘线程 -> UI 线程的事件队列
        self.guard = Guardian(lambda: self.cfg, self.log)
        self.tray = None
        self._balloon_shown = False

        root.title(f"{APP_NAME} {VERSION}")     # 标题栏：DisableCloseButton 0.1
        root.geometry("760x580")
        root.resizable(False, False)            # 禁止调整窗口大小（同时去掉最大化按钮）

        self._build_ui()
        self._refresh_list()
        self._setup_tray()
        self.root.after(80, self._lock_window_size)  # 再从窗口样式上彻底禁掉最大化/拉伸

        # 点关闭按钮 = 隐藏到托盘，不退出程序
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self.root.after(150, self._drain_queue)

        if start_hidden:
            root.withdraw()               # 开机自启：直接藏在托盘里
            self.log("已以后台模式启动（主窗口隐藏，托盘图标可唤出）")
        if start_monitor or self.cfg["options"].get("autostart_monitor", True):
            self.start_monitor()

    # -------- 窗口样式 / 链接

    def _lock_window_size(self):
        """从窗口样式上彻底移除“最大化”按钮和可拉伸边框（保留最小化）。"""
        try:
            hwnd = int(self.root.winfo_id())
            style = _user32.GetWindowLongW(hwnd, GWL_STYLE)
            style &= ~WS_MAXIMIZEBOX
            style &= ~WS_THICKFRAME
            _user32.SetWindowLongW(hwnd, GWL_STYLE, style)
            _user32.SetWindowPos(
                hwnd, None, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
            )
        except Exception:
            pass

    def _make_link(self, parent, text, url):
        """可点击的链接标签（手型光标 + 悬停下划线）。"""
        tk = self.tk
        lbl = tk.Label(parent, text=text, foreground="#1565C0", cursor="hand2",
                       font=("Segoe UI", 9))
        lbl.bind("<Button-1>", lambda e: self._open_url(url))
        lbl.bind("<Enter>", lambda e: lbl.configure(
            foreground="#0D47A1", font=("Segoe UI", 9, "underline")))
        lbl.bind("<Leave>", lambda e: lbl.configure(
            foreground="#1565C0", font=("Segoe UI", 9)))
        return lbl

    def _open_url(self, url):
        try:
            webbrowser.open(url)
            self.log(f"已打开链接：{url}")
        except Exception:
            traceback.print_exc()

    # -------- 托盘

    def _setup_tray(self):
        icon = resource_path(ICON_REL)
        if not os.path.exists(icon):
            self.log(f"托盘图标资源缺失：{icon}，将退化为无托盘模式")
            icon = None
        self.tray = TrayIcon(
            icon_path=icon,
            tip=f"{APP_NAME} {VERSION} — 关闭按钮守护（运行中）",
            on_show=lambda: self.uiq.put(("show", None)),
            on_exit=lambda: self.uiq.put(("exit", None)),
            log_fn=self.log,
        )
        if icon and self.tray.start():
            try:
                self.root.iconbitmap(icon)   # 主窗口标题栏 / 任务栏也用同一图标
            except Exception:
                pass
        else:
            self.tray = None
            self.log("系统托盘不可用：点主窗口关闭按钮将直接退出程序")

    def show_main(self):
        """从托盘唤出主窗口，恢复原有界面状态。"""
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.attributes("-topmost", True)
            self.root.after(150, lambda: self.root.attributes("-topmost", False))
        except Exception:
            pass
        self.root.focus_force()

    def hide_to_tray(self):
        """点关闭按钮：隐藏窗口、缩到托盘，程序继续在后台监听。"""
        if not self.tray:
            self.quit_app()          # 托盘不可用时退化为直接退出
            return
        self.root.withdraw()
        self.log("主窗口已隐藏到系统托盘，监听仍在后台进行")
        if not self._balloon_shown:
            self._balloon_shown = True
            self.tray.show_balloon(APP_NAME, "程序仍在后台运行，点击托盘图标可重新打开界面。")

    def quit_app(self):
        """托盘菜单“退出”：释放后台线程、托盘与窗口资源后真正退出。"""
        try:
            self.save()
            if self.guard.running:
                self.guard.stop(restore=True)
            if self.tray:
                self.tray.stop()
            self.log("已退出，资源已释放")
        finally:
            try:
                self.root.destroy()
            except Exception:
                pass

    def restart_as_admin(self):
        """以管理员身份重启：先请求提权，成功后再走正常退出流程。

        顺序很重要：提权被拒绝时本进程不能有任何退出动作，
        否则就会留下“已退出但没起来”的半退出状态。
        """
        if is_admin():
            self.messagebox.showinfo(APP_NAME, "当前已经是管理员权限运行，无需重启。")
            return
        if IS_FROZEN:
            exe = sys.executable
            args = ["--wait-instance", *sys.argv[1:]]
        else:
            exe = sys.executable
            args = [os.path.abspath(__file__), "--wait-instance", *sys.argv[1:]]
        try:
            rc = _shell32.ShellExecuteW(None, "runas", exe,
                                        subprocess.list2cmdline(args), BASE_DIR, 1)
        except Exception as e:
            rc = 0
            self.log(f"提权启动异常：{e}")
        if rc > 32:  # ShellExecuteW 返回值 > 32 才算成功
            self.log("已以管理员身份重启，当前实例退出（窗口已恢复）")
            self.quit_app()          # 正常退出：恢复窗口、释放托盘并释放单实例互斥
        else:
            self.log(f"提权被取消或失败（ShellExecuteW={rc}）")
            self.messagebox.showwarning(
                APP_NAME,
                "未能以管理员身份启动：UAC 提示被取消或提权失败。\n\n"
                "程序仍以当前权限继续运行，可稍后再试。",
            )

    # -------- UI

    def _build_ui(self):
        tk, ttk = self.tk, self.ttk
        root = self.root

        head = ttk.Frame(root, padding=(12, 10, 12, 4))
        head.pack(fill="x")
        ttk.Label(head, text=f"{APP_NAME} {VERSION}",
                  font=("Segoe UI", 15, "bold")).pack(side="left")
        ttk.Label(
            head, text="让指定程序的窗口右上角“关闭”按钮失效",
            foreground="#666666",
        ).pack(side="left", padx=(10, 0))

        # 右上角：作者 / GitHub（链接可点击）
        about = ttk.Frame(head)
        about.pack(side="right")
        ttk.Label(about, text=AUTHOR_TEXT, foreground="#666666",
                  font=("Segoe UI", 9)).pack(anchor="e")
        self._make_link(about, GITHUB_TEXT, GITHUB_URL).pack(anchor="e")

        # 列表区
        box = ttk.LabelFrame(root, text="受保护的软件（可执行文件路径）", padding=8)
        box.pack(fill="both", expand=True, padx=12, pady=(4, 6))

        # 列表：第一列是复选框，点一下切换启用/停用
        self.tree = ttk.Treeview(
            box, columns=("enabled", "name", "detail"),
            show="headings", selectmode="browse", height=10,
        )
        self.tree.heading("enabled", text="启用")
        self.tree.heading("name", text="程序")
        self.tree.heading("detail", text="路径 / 匹配方式")
        self.tree.column("enabled", width=52, anchor="center", stretch=False)
        self.tree.column("name", width=170, anchor="w", stretch=False)
        self.tree.column("detail", width=360, anchor="w")
        self.tree.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        sb.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<Button-1>", self._on_list_click)

        btns = ttk.Frame(box)
        btns.pack(side="right", fill="y", padx=(8, 0))
        for text, cmd in [
            ("添加…", self.add_item),
            ("手动输入", self.add_manual),
            ("修改", self.edit_item),
            ("删除", self.remove_item),
            ("打开所在目录", self.open_dir),
        ]:
            ttk.Button(btns, text=text, command=cmd, width=13).pack(pady=2)

        # 控制区
        ctrl = ttk.Frame(root, padding=(12, 0))
        ctrl.pack(fill="x")
        self.btn_monitor = ttk.Button(ctrl, text="开始监听", command=self.toggle_monitor)
        self.btn_monitor.pack(side="left")
        ttk.Button(ctrl, text="保存配置", command=self.save).pack(side="left", padx=6)
        ttk.Button(ctrl, text="隐藏到托盘", command=self.hide_to_tray).pack(side="left", padx=6)
        ttk.Button(ctrl, text="以管理员身份重启",
                   command=self.restart_as_admin).pack(side="left", padx=6)
        self.status_var = tk.StringVar(value="未开始监听")
        ttk.Label(ctrl, textvariable=self.status_var, foreground="#0a6c2e").pack(side="left", padx=12)

        # 选项区
        opt = ttk.LabelFrame(root, text="选项", padding=8)
        opt.pack(fill="x", padx=12, pady=8)
        o = self.cfg["options"]

        self.var_altf4 = tk.BooleanVar(value=o.get("block_alt_f4", True))
        self.var_automon = tk.BooleanVar(value=o.get("autostart_monitor", True))
        self.var_autorun = tk.BooleanVar(value=get_autostart())
        self.var_interval = tk.StringVar(value=str(o.get("poll_interval", 1.0)))

        ttk.Checkbutton(opt, text="拦截 Alt+F4", variable=self.var_altf4,
                        command=self.save).grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(opt, text="程序启动后自动开始监听", variable=self.var_automon,
                        command=self.save).grid(row=0, column=1, sticky="w")
        ttk.Checkbutton(opt, text="随 Windows 开机自启", variable=self.var_autorun,
                        command=self.on_autorun).grid(row=1, column=0, sticky="w")

        ttk.Label(opt, text="轮询间隔(秒)：").grid(row=2, column=0, sticky="e", pady=(6, 0))
        ttk.Entry(opt, textvariable=self.var_interval, width=6).grid(
            row=2, column=1, sticky="w", pady=(6, 0))

        # 日志区
        logbox = ttk.LabelFrame(root, text="运行日志", padding=6)
        logbox.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self.logtext = tk.Text(logbox, height=6, relief="solid", bd=1,
                               font=("Consolas", 9), wrap="none")
        self.logtext.pack(side="left", fill="both", expand=True)
        lsb = ttk.Scrollbar(logbox, orient="vertical", command=self.logtext.yview)
        lsb.pack(side="right", fill="y")
        self.logtext.configure(yscrollcommand=lsb.set, state="disabled")

    # -------- 列表操作

    def _refresh_list(self):
        sel = self._sel_index()
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        for idx, it in enumerate(self.cfg["items"]):
            mark = "☑" if it.get("enabled", True) else "☐"
            if it.get("match_by_name"):
                detail = "匹配所有同名程序"
            else:
                detail = it["path"]
                if not os.path.exists(it["path"]):
                    detail += "  (文件不存在)"
            self.tree.insert("", "end", iid=str(idx), values=(mark, item_name(it), detail))
        if sel is not None and sel < len(self.cfg["items"]):
            self.tree.selection_set(str(sel))

    def _sel_index(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _on_list_click(self, event):
        """点第一列的复选框：切换该条目的启用状态。"""
        row = self.tree.identify_row(event.y)
        if not row:
            return
        if self.tree.identify_column(event.x) == "#1":
            self.tree.selection_set(row)
            self._toggle_index(int(row))

    def _toggle_index(self, i: int):
        it = self.cfg["items"][i]
        it["enabled"] = not it.get("enabled", True)
        self._refresh_list()
        self.save()

    def add_item(self):
        path = self.filedialog.askopenfilename(
            title="选择要保护的程序",
            filetypes=[("可执行文件", "*.exe"), ("所有文件", "*.*")],
        )
        if path:
            self._add_path(path)

    def add_manual(self):
        import tkinter.simpledialog as sd
        name = sd.askstring(
            "按程序名添加",
            "输入程序名（如 notepad.exe）：\n"
            "凡是同名进程都会被保护，与程序装在哪个目录无关。",
        )
        if not name or not name.strip():
            return
        name = os.path.basename(name.strip().strip('"'))
        if not name:
            return
        if not name.lower().endswith(".exe"):
            name += ".exe"
        for it in self.cfg["items"]:
            if it.get("match_by_name") and item_name(it).lower() == name.lower():
                self.messagebox.showinfo(APP_NAME, f"{name} 已在列表中。")
                return
        self.cfg["items"].append({"path": name, "match_by_name": True, "enabled": True})
        self._refresh_list()
        self.save()
        self.log(f"已添加同名匹配：{name}")

    def _add_path(self, path: str):
        path = os.path.abspath(path)
        for it in self.cfg["items"]:
            if norm_path(it["path"]) == norm_path(path):
                self.messagebox.showinfo(APP_NAME, "该程序已在列表中。")
                return
        self.cfg["items"].append({"path": path, "enabled": True})
        self._refresh_list()
        self.save()
        self.log(f"已添加：{path}")

    def edit_item(self):
        """修改选中条目：按路径的条目重选 exe，同名匹配的条目改程序名。"""
        i = self._sel_index()
        if i is None:
            self.messagebox.showinfo(APP_NAME, "请先在列表里选中一个条目。")
            return
        it = self.cfg["items"][i]
        if it.get("match_by_name"):
            import tkinter.simpledialog as sd
            name = sd.askstring("修改程序名", "程序名（如 notepad.exe）：",
                                initialvalue=item_name(it))
            if not name or not name.strip():
                return
            name = os.path.basename(name.strip().strip('"'))
            if not name:
                return
            if not name.lower().endswith(".exe"):
                name += ".exe"
            for j, other in enumerate(self.cfg["items"]):
                if j != i and other.get("match_by_name") and item_name(other).lower() == name.lower():
                    self.messagebox.showinfo(APP_NAME, f"{name} 已在列表中。")
                    return
            it["path"] = name
            self.log(f"已修改程序名：{name}")
        else:
            path = self.filedialog.askopenfilename(
                title="重新选择要保护的程序",
                initialdir=os.path.dirname(it["path"]) or None,
                filetypes=[("可执行文件", "*.exe"), ("所有文件", "*.*")],
            )
            if not path:
                return
            path = os.path.abspath(path)
            for j, other in enumerate(self.cfg["items"]):
                if j != i and not other.get("match_by_name") and \
                        norm_path(other["path"]) == norm_path(path):
                    self.messagebox.showinfo(APP_NAME, "该程序已在列表中。")
                    return
            it["path"] = path
            self.log(f"已修改路径：{path}")
        self._refresh_list()
        self.save()

    def remove_item(self):
        i = self._sel_index()
        if i is None:
            return
        it = self.cfg["items"].pop(i)
        self._refresh_list()
        self.save()
        self.log(f"已删除：{it['path']}")

    def open_dir(self):
        i = self._sel_index()
        if i is None:
            return
        it = self.cfg["items"][i]
        if it.get("match_by_name"):
            self.log("同名匹配条目没有固定目录")
            return
        d = os.path.dirname(it["path"])
        if os.path.isdir(d):
            os.startfile(d)

    # -------- 监听控制

    def toggle_monitor(self):
        if self.guard.running:
            self.stop_monitor()
        else:
            self.start_monitor()

    def start_monitor(self):
        if not self.cfg["items"]:
            self.log("列表为空，请先添加要保护的程序。")
        self.guard.start()
        self.btn_monitor.configure(text="停止监听")
        self.status_var.set("监听中…")
        self.log("开始监听")

    def stop_monitor(self):
        # 停止监听总是恢复所有被改过的窗口
        self.guard.stop(restore=True)
        self.btn_monitor.configure(text="开始监听")
        self.status_var.set("已停止")
        self.log("停止监听（已恢复所有窗口）")

    # -------- 选项回调

    def on_autorun(self):
        ok = set_autostart(bool(self.var_autorun.get()))
        if ok:
            self.log("开机自启：" + ("已开启" if self.var_autorun.get() else "已关闭"))
        else:
            self.messagebox.showwarning(APP_NAME, "写入注册表失败，请以普通用户权限重试。")

    def save(self):
        o = self.cfg["options"]
        o["block_alt_f4"] = bool(self.var_altf4.get())
        o["autostart_monitor"] = bool(self.var_automon.get())
        try:
            val = float(self.var_interval.get())
            o["poll_interval"] = min(10.0, max(0.2, val))
        except Exception:
            o["poll_interval"] = 1.0
        if save_config(self.cfg):
            self.log("配置已保存到 config.json")
        else:
            self.log("配置保存失败！")

    # -------- 日志

    def log(self, msg: str):
        write_log(msg)
        self.msgq.put(f"{now_str()}  {msg}")

    def _drain_queue(self):
        try:
            while True:
                line = self.msgq.get_nowait()
                self.logtext.configure(state="normal")
                self.logtext.insert("end", line + "\n")
                if int(self.logtext.index("end-1c").split(".")[0]) > 500:
                    self.logtext.delete("1.0", "100.0")
                self.logtext.see("end")
                self.logtext.configure(state="disabled")
        except queue.Empty:
            pass
        # 托盘线程转发的 UI 事件
        try:
            while True:
                ev, _data = self.uiq.get_nowait()
                if ev == "show":
                    self.show_main()
                elif ev == "exit":
                    self.quit_app()
                    return
        except queue.Empty:
            pass
        # 状态刷新
        if self.guard.running:
            n_win = len(self.guard.locked)
            n_pid = len(self.guard.target_pids)
            self.status_var.set(f"监听中 · 命中进程 {n_pid} 个 · 已锁定窗口 {n_win} 个")
        self.root.after(300, self._drain_queue)

    # -------- 退出（真正的退出只来自托盘菜单“退出”，见 quit_app）


# ---------------------------------------------------------------- 自检

def selftest() -> int:
    r"""无界面自检：用记事本验证“禁用关闭按钮 / 恢复”是否真的生效。

    打包成无控制台 exe 后 print 不可见，因此结果同时写入 logs\selftest_report.txt。
    """
    report = os.path.join(LOG_DIR, "selftest_report.txt")
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(report, "w", encoding="utf-8") as f:
            f.write(f"== DisableCloseButton 自检 {datetime.now():%Y-%m-%d %H:%M:%S} ==\n")
    except Exception:
        pass

    def log(m):
        print(m)
        try:
            with open(report, "a", encoding="utf-8") as f:
                f.write(str(m) + "\n")
        except Exception:
            pass

    log("== DisableCloseButton 自检 ==")
    cfg = {"items": [], "options": {"poll_interval": 0.5,
                                    "block_alt_f4": False,
                                    "autostart_monitor": False}}

    g = Guardian(lambda: cfg, log)

    notepad = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "notepad.exe")
    if not os.path.exists(notepad):
        notepad = "notepad.exe"
    log(f"1) 启动测试进程：{notepad}")
    p = subprocess.Popen([notepad])
    time.sleep(1.5)

    try:
        cfg["items"] = [{"path": os.path.abspath(notepad), "enabled": True}]
        g._tick()
        time.sleep(0.3)

        hwnds = list(g.locked.keys())
        log(f"2) 命中的目标窗口数量：{len(hwnds)}")
        if not hwnds:
            log("    ! 未找到窗口，自检失败（可能被 UWP 版记事本接管，请确认 notepad.exe 路径）")
            return 2
        hwnd = hwnds[0]
        title = get_window_title(hwnd)
        hmenu = _user32.GetSystemMenu(hwnd, False)
        state = _user32.GetMenuState(hmenu, SC_CLOSE, MF_BYCOMMAND)
        log(f"3) 目标窗口：{title!r} / hwnd={hwnd}")
        log(f"4) SC_CLOSE 菜单项状态 = 0x{int(state) & 0xFFFFFFFF:08X} "
            f"(MF_GRAYED=0x{MF_GRAYED:X}, MF_DISABLED=0x{MF_DISABLED:X})")
        ok = bool(int(state) & MFS_GRAYED)
        log("5) 关闭按钮是否已置灰失效：" + ("是" if ok else "否"))

        g.restore_all()
        hmenu2 = _user32.GetSystemMenu(hwnd, False)
        state2 = _user32.GetMenuState(hmenu2, SC_CLOSE, MF_BYCOMMAND)
        log(f"6) 恢复后 SC_CLOSE 状态 = 0x{int(state2) & 0xFFFFFFFF:08X} "
            f"(应为 0，即已恢复正常)")

        log("7) 键盘钩子安装测试…")
        g._start_hook()
        time.sleep(0.5)
        log("    钩子线程存活：" + str(bool(g._hook_thread and g._hook_thread.is_alive()))
            + " / 句柄：" + str(bool(g._hook_id)))
        g._stop_hook()

        log("8) 系统托盘测试…")
        ico = resource_path(ICON_REL)
        tray = TrayIcon(ico, f"{APP_NAME} 自检", None, None, log)
        ok_tray = tray.start() and os.path.exists(ico)
        log(f"    图标文件存在：{os.path.exists(ico)} / 托盘可用：{tray.ready}")
        if tray.ready:
            tray.show_balloon(APP_NAME, "托盘气泡自检（可忽略）")
            time.sleep(1.0)
            tray.stop()
        log(f"== 自检结束：{'通过' if (ok and ok_tray) else '未通过'} ==")
        return 0 if (ok and ok_tray) else 1
    finally:
        p.terminate()
        try:
            p.wait(timeout=5)
        except Exception:
            p.kill()


# ---------------------------------------------------------------- 入口

def _single_instance(wait_seconds: float = 0.0) -> bool:
    """单实例互斥：返回 True 表示这是第一个实例，避免出现两个托盘图标。

    wait_seconds > 0 时，若互斥体已被占用会在该时间内轮询等待——
    供“以管理员身份重启”使用：新实例先起来等旧实例退出。
    """
    _kernel32.CreateMutexW.restype = wt.HANDLE
    _kernel32.CreateMutexW.argtypes = [wt.HANDLE, wt.BOOL, wt.LPCWSTR]
    deadline = time.time() + max(0.0, wait_seconds)
    while True:
        h = _kernel32.CreateMutexW(None, False, f"Local\\{APP_NAME}_SingleInstance")
        err = ctypes.get_last_error()
        if not (h and err == 183):        # ERROR_ALREADY_EXISTS
            return True
        if time.time() >= deadline:
            return False
        time.sleep(0.2)


def main():
    _set_dpi_aware()
    args = [a.lower() for a in sys.argv[1:]]

    if "--selftest" in args:
        sys.exit(selftest())

    try:
        import tkinter  # noqa: F401
    except ImportError:
        print("当前 Python 缺少 tkinter，无法启动图形界面。")
        print("请改用自带 tkinter 的 Python（如 Anaconda 或 python.org 官方安装包）运行：")
        print(f"  pythonw \"{os.path.abspath(__file__)}\"")
        sys.exit(1)

    if not _single_instance(15.0 if "--wait-instance" in args else 0.0):
        _user32.MessageBoxW(None, f"{APP_NAME} 已在运行中（请查看系统托盘）。",
                            APP_NAME, 0x40)  # MB_ICONINFORMATION
        sys.exit(0)

    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista" if "vista" in ttk.Style().theme_names() else "clam")
    except Exception:
        pass
    App(root, start_monitor=("--minimized" in args), start_hidden=("--minimized" in args))
    root.mainloop()
    sys.exit(0)


if __name__ == "__main__":
    main()
