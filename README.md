# DisableCloseButton

> 让指定程序的「关闭（X）」按钮变灰失效 —— 一个只依赖 Python 标准库与 Win32 API 的 Windows 小工具。

你维护一份**可执行程序（.exe）路径清单**，程序启动后在后台轮询这些进程；
一旦它们运行起来，就把其窗口右上角的关闭按钮变成**灰色不可用**——点了不会退出程序。
适合需要让某个程序「一直开着」的场景，比如挂机、值守、演示机。

运行时**零第三方依赖**：界面用 tkinter，托盘用 `Shell_NotifyIconW`，
进程/窗口操作全部通过 `ctypes` 调 user32 / kernel32 / psapi / dwmapi。

## 功能特性

- **按路径守护**：清单里任一程序启动后，其顶层窗口的关闭按钮立即被禁用（也可按程序名添加，同名进程全部命中）。
- **两档强度**：默认只把 X 置灰；勾选「彻底隐藏关闭按钮」后连图标一起移除。
- **可选拦截 Alt+F4**：低级键盘钩子，只拦目标窗口。
- **常驻托盘**：点关闭只是收进托盘，左键唤出，右键菜单「显示主界面 / 退出」。
- **开机自启**：写入当前用户的 `Run` 注册表项，不需要管理员权限，无需写系统目录。
- **便携**：`config.json` 与 `logs\` 始终跟运行体（脚本或 exe）同目录，拷走即用。
- **可视化日志**：界面下半部分实时显示最近 500 条日志。

## 运行环境

- Windows 7 / 10 / 11（32 位与 64 位均可）。
- **直接运行 exe**：不需要安装任何东西（Python 运行时已打包在内）。
- **从源码运行**：Python 3.8+，且解释器自带 tkinter（python.org 官方安装包、Anaconda 均自带）。
- 权限：普通用户即可；若目标程序以管理员身份运行，本工具也需要以管理员身份启动。

## 快速开始

1. 获取可执行文件：自行构建（见下节）后得到 `dist\DisableCloseButton-<版本号>-win64\DisableCloseButton\DisableCloseButton.exe`，或直接双击 `scripts\run.bat` 以源码方式启动。
2. 点「添加…」选择要保护的程序；也可以点「手动输入」，只填一个程序名（如 `notepad.exe`），
   这样凡是同名进程都会被保护。
3. 保持默认的「开始监听」状态（启动后会自动开始监听）。
4. 目标程序运行时，其窗口的关闭按钮即变灰失效；点「立即恢复所有窗口」可随时还原。

## 从源码运行

```bat
:: 无控制台窗口（推荐，脚本会自动寻找带 tkinter 的解释器）
scripts\run.bat

:: 直接指定解释器
pythonw disable_close_button.py

:: 带控制台，便于看报错
scripts\调试启动.bat
```

命令行参数：

| 参数 | 说明 |
| --- | --- |
| `--minimized` | 启动即隐藏到托盘并自动监听（开机自启用的就是它） |
| `--selftest` | 无界面自检：用记事本验证「禁用 / 恢复 / 托盘」是否真的生效，结果写入 `logs\selftest_report.txt` |

## 界面与托盘

| 操作 | 说明 |
| --- | --- |
| 添加… | 文件选择框挑一个 .exe，加入受保护列表 |
| 手动输入 | 只填程序名（如 `notepad.exe`），生成「同名匹配」条目：凡是该名字的进程都命中，列表路径列显示“匹配所有同名程序” |
| 删除 | 移除选中项 |
| 修改 | 重选选中条目的 exe 路径；若该条目是「同名匹配」，则改为修改程序名 |
| 左侧复选框 | 勾选 = 启用该条目，取消勾选 = 临时停用（不用删掉） |
| 打开所在目录 | 方便确认路径对不对 |
| 保存配置 | 立即写入 `config.json`（改选项、退出程序时也会自动保存） |
| 开始 / 停止监听 | 默认启动即监听；停止时可按选项自动恢复所有窗口 |
| 隐藏到托盘 | 收起主窗口，缩到系统托盘继续后台监听 |
| 立即恢复所有窗口 | 一键把被改过的窗口还原成正常状态 |

托盘行为：

- **点主窗口的关闭按钮**：不退出，而是隐藏到托盘；首次会弹气泡提示。
- **左键单击托盘图标**：重新显示并激活主窗口，界面状态（几何位置、列表、选项）保持不变。
- **右键托盘图标**：「显示主界面 / 退出」，**只有选“退出”才真正结束进程**，
  退出时会保存配置、停止监听线程与键盘钩子、移除托盘图标。
- 程序有单实例互斥，重复启动只会提示「已在运行中」。
- 极少数情况下托盘创建失败（如被安全软件拦截）：会退化为「关窗口即退出」模式并写日志。

## 条目类型与选项

列表里的条目有两种：

- **按完整路径**（「添加…」选择 exe 得到）：只守护该路径下的那一个程序。程序升级 / 换安装目录后需要重新添加。
- **同名匹配**（「手动输入」只填程序名得到）：只比程序文件名、不看目录，凡是同名进程都会被保护，
  列表路径列显示“匹配所有同名程序”。缺点是同名 exe（如多个 `python.exe`）会被一起命中。

选项：

- **彻底隐藏关闭按钮**：默认只把 X 置灰；勾上后去掉 `WS_SYSMENU` 样式，关闭按钮连图标一起消失
  （更彻底，但少数程序界面会轻微变化）。
- **拦截 Alt+F4**：用 `WH_KEYBOARD_LL` 低级键盘钩子阻止用键盘关闭目标窗口（默认开启）。
- **停止监听时恢复窗口**：取消勾选则停止后窗口仍保持禁用状态，直到重启程序再恢复。
- **轮询间隔**：默认 1 秒，范围 0.2–10 秒。

## 配置文件

`config.json` 与运行体同目录（源码运行在项目根，运行 exe 在 exe 所在目录），首次启动自动生成：

```json
{
  "items": [
    { "path": "C:\\Program Files\\SomeApp\\SomeApp.exe", "match_by_name": false, "enabled": true },
    { "path": "notepad.exe", "match_by_name": true, "enabled": true }
  ],
  "options": {
    "poll_interval": 1.0,
    "hide_close_button": false,
    "block_alt_f4": true,
    "restore_on_stop": true,
    "autostart_monitor": true
  }
}
```

## 工作原理

1. **进程发现**：`EnumProcesses`（psapi）取全部 PID，对新增 PID 用
   `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` + `QueryFullProcessImageNameW` 取完整路径，
   与清单做归一化比较（忽略大小写 / 斜杠方向）；「同名匹配」条目则只比较进程文件名。
   结果缓存，只对新 PID 查询。
2. **窗口定位**：`EnumWindows` 遍历顶层窗口，`GetWindowThreadProcessId` 取所属 PID；
   只处理「可见 + 有标题 + 无属主窗口 + 未被 DWM 隐藏（UWP 幽灵窗口）」的窗口，并跳过本程序自己。
3. **让关闭按钮失效**：`GetSystemMenu(hwnd, FALSE)` 取系统菜单，
   `EnableMenuItem(menu, SC_CLOSE, MF_BYCOMMAND|MF_DISABLED|MF_GRAYED)` 禁用并灰显关闭项，
   再 `DrawMenuBar` 重绘标题栏；「彻底隐藏」模式额外清掉 `GWL_STYLE` 里的 `WS_SYSMENU` 位并
   `SetWindowPos(...SWP_FRAMECHANGED)`。恢复时 `GetSystemMenu(hwnd, TRUE)` 还原默认菜单 + 还原样式 + 重绘。
4. **抗恢复**：部分程序在窗口激活、最大化、切换标签页时会重建系统菜单，所以每 10 轮强制重刷一次；
   轮询线程异常只记日志、不中断。
5. **Alt+F4**：`SetWindowsHookEx(WH_KEYBOARD_LL, ...)`。低级键盘钩子运行在安装者自己的线程里，
   不需要 DLL 注入，纯 Python 即可拦截；钩子线程跑 `GetMessage` 循环，
   发现 `VK_F4 + LLKHF_ALTDOWN` 且前台窗口属于目标进程时直接吞掉按键。
6. **界面与线程**：tkinter 做界面，监听在后台守护线程；日志经 `queue.Queue` + `after()` 回到主线程刷新，
   避免跨线程操作控件。

## 已知限制

- **这只挡「关闭按钮」，不是防退出**：任务管理器结束进程、`taskkill`、程序自己的「文件 → 退出」菜单、
  `WM_CLOSE` 广播、系统关机 / 注销，仍然会关掉程序。要连这些一起拦，需要 DLL 注入去拦截
  `WM_CLOSE` / `WM_QUERYENDSESSION`，复杂度高且容易被杀软拦截，本项目没有采用。
- **自绘标题栏的程序可能无效**：Chrome、Edge、Electron 应用、部分 WPF/Qt 自绘窗口的 X 是自己画的，
  不走系统菜单，对它们通常无效。标准 Win32 / WinForms / 原生窗口效果最好（记事本、资源管理器已验证）。
- **UWP / 应用商店程序**：窗口常被 DWM 标记为 cloaked，已做过滤；若路径匹配不上，可用「手动输入」按程序名添加。
- **权限要对等**：目标程序以管理员运行时，本工具也必须以管理员启动，否则拿不到它的窗口信息。
- **别把自己加进列表**：代码会跳过自身 PID，但以同名匹配方式加入 `python.exe` 会让所有 Python 程序
  一起被禁用。
- **管理员 / 系统进程**：`OpenProcess` 访问被拒会静默跳过，日志里看不到对应命中，属正常现象。
- **多窗口**：同一进程的多个顶层窗口都会被保护；对话框（有属主窗口）不处理。
- 轮询是「周期性生效」，程序刚启动的 1 秒内窗口还没被禁用，属正常现象；把间隔调小可更快生效。

## 常见问题

**Q：关闭按钮还是能点？**
A：确认该进程路径与清单一致（可用「打开所在目录」核对）；确认不是自绘标题栏程序；确认权限对等；
再检查日志里有没有「已锁定窗口」记录。

**Q：想让程序一开机就生效？**
A：同时勾选「随 Windows 开机自启」和「程序启动后自动开始监听」，两项保存后即可。

**Q：日志在哪？**
A：源码运行看 `logs\disable_close_button.log`；运行 exe 看 exe 同目录下的 `logs\disable_close_button.log`。
日志超过 1 MB 会自动清空重写。

**Q：卸载 / 还原？**
A：先点「停止监听」或「立即恢复所有窗口」，或直接退出程序（默认恢复），再删除目录；
若开过机自启，先在界面取消勾选（会清理注册表项）。

## 构建 exe

产物为单文件、无控制台、内嵌图标的 `dist\DisableCloseButton-<版本号>-win64\DisableCloseButton\DisableCloseButton.exe`，
同时生成一个可直接分发的压缩包 `dist\DisableCloseButton-<版本号>-win64.zip`（解压得到同样的
`DisableCloseButton-<版本号>-win64\DisableCloseButton\` 结构）；
中间文件落在 `build\pyinstaller`，构建用虚拟环境在 `build\env`（两者都可随时删除）。

一键构建（Windows）：

```bat
scripts\build.bat
```

它会依次完成：创建/复用 `build\env` → 从源码解析 `VERSION` 常量 → 检查图标 → 清理旧产物 →
PyInstaller 打包到 `dist\DisableCloseButton-<版本号>-win64\DisableCloseButton\` → 用 PowerShell 的
`Compress-Archive` 生成 zip。版本号只在源码 `VERSION` 里维护一份，脚本自动读取。

手动构建：

```bat
cd /d <项目目录>

:: 1) 创建构建环境（复用系统 Python 的 tkinter，PyInstaller 只装在 venv 里）
python -m venv --system-site-packages build\env
build\env\Scripts\python.exe -m pip install -U pip pyinstaller

:: 2) 生成图标（需要 Pillow；仓库已带 assets\app.ico，可跳过）
build\env\Scripts\python.exe packaging\make_icon.py

:: 3) 打包（单文件 exe 输出到 dist\DisableCloseButton-<版本号>-win64\DisableCloseButton\）
build\env\Scripts\python.exe -m PyInstaller --noconfirm --clean ^
  --distpath dist\DisableCloseButton-<版本号>-win64\DisableCloseButton --workpath build\pyinstaller ^
  packaging\disable_close_button.spec

:: 4) 生成分发压缩包（解压后是 DisableCloseButton-<版本号>-win64\DisableCloseButton\ 结构）
powershell -NoProfile -Command "Compress-Archive -Path 'dist\DisableCloseButton-<版本号>-win64' -DestinationPath 'dist\DisableCloseButton-<版本号>-win64.zip' -Force"
```

`packaging\disable_close_button.spec` 的关键配置：

| 配置 | 作用 |
| --- | --- |
| `ROOT = os.path.dirname(SPECPATH)` | 所有路径基于 spec 自身位置推导，任意工作目录下均可构建 |
| `datas=[(assets\app.ico, 'assets')]` | 图标被打进 exe 的 `assets\` 子目录，运行时经 `sys._MEIPASS` + `resource_path()` 读取 |
| `icon=` | 设置 exe 文件图标 / 任务栏图标 |
| `console=False` | 不弹命令行黑框 |
| `runtime_tmpdir=None` | 单文件模式必须为 None（运行时解包到临时目录） |
| `hiddenimports=['winreg', '_tkinter']` | 显式声明可能被静态分析漏收的模块 |
| `binaries=[...]` | 若使用 Anaconda 作为基础环境，需显式带上 `ffi.dll` / `tcl86t.dll` / `tk86t.dll` / `zlib.dll`；目录用环境变量 `ANACONDA_LIB_BIN` 指定 |
| `excludes=[...]` | 排除 numpy / PIL / matplotlib 等无关大包，控制体积（约 11 MB） |

## 目录结构

```
DisableCloseButton\
├─ disable_close_button.py          主程序（界面 + 后台监听 + 系统托盘，纯标准库实现）
├─ config.json                      配置文件（首次启动自动生成）
├─ requirements.txt                 依赖说明（运行零第三方依赖；构建需 PyInstaller）
├─ assets\
│  └─ app.ico                       程序图标（打包进 exe，也用于托盘）
├─ packaging\
│  ├─ disable_close_button.spec     PyInstaller 打包配置（单文件 / 无控制台 / 内嵌图标）
│  └─ make_icon.py                  生成 assets\app.ico（构建期一次性使用）
├─ scripts\
│  ├─ run.bat                       双击启动（无黑框，自动寻找带 tkinter 的 Python）
│  ├─ 调试启动.bat                  带控制台启动，报错可见
│  └─ build.bat                     一键重新打包 exe 并生成分发 zip
├─ dist\                            分发产物（.gitignore 忽略）
│  ├─ DisableCloseButton-0.1-win64\
│  │  └─ DisableCloseButton\
│  │     └─ DisableCloseButton.exe  单文件、无控制台的 exe
│  └─ DisableCloseButton-0.1-win64.zip  可直接分发的压缩包（同一层结构）
├─ build\                           构建中间文件与虚拟环境（.gitignore 忽略）
└─ logs\                            运行日志（.gitignore 忽略）
```

`scripts\` 下的 `.bat` 为 **GBK(ANSI) + CRLF** 编码（cmd.exe 的要求），改动时请保持该编码与换行风格，
否则中文会乱码、脚本会报「不是内部或外部命令」。

## 反馈

发现问题或有建议，欢迎在 [GitHub](https://github.com/Yjun233/DisableCloseButton) 提 Issue；
提交前可先跑一遍 `--selftest`，并把 `logs\selftest_report.txt` 的内容一并附上。

## 作者

Y_jun · [GitHub](https://github.com/Yjun233/DisableCloseButton)
