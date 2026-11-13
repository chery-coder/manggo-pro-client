# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller 打包配置（Win / macOS / Linux 共用一份）。

要点：
- 窗口程序（console=False），不弹黑框，与“后台静默启动”一致；
  调试日志仍写 debug_app.log，托盘里有诊断控制台可看。
- 只打包 assets/，绝不打包 history.sqlite3（用户翻译历史）、
  config.json（含 API Key）、debug_app.log、.app.pid。
- RapidOCR 是函数内懒导入，PyInstaller 静态分析扫不到，必须用
  collect_all 显式收进来，否则截图 OCR 在包里一调用就崩。
- onedir（不是 onefile）：启动快，RapidOCR 模型与 Qt 插件都能原地找到。
- macOS：工作流先用 assets/app.png 生成 app.icns（见工作流），
  有 icns 就用它，没有就用默认图标；BUNDLE 只在 macOS 生成 .app。
- Linux：不设图标（各发行版图标规范不一，托盘内仍用 assets/app.ico
  的运行时绘制兜底，见 ui/icons.py）。
"""
import os
import sys

from PyInstaller.utils.hooks import collect_all

block_cipher = None
root = os.path.abspath(SPECPATH)

# VERSION 一并打进程序：core/version.py 靠它在关于页显示真实版本、
# 更新检查拿它跟 Release 比对。只读文本文件，不含任何用户数据。
datas = [("assets", "assets"), ("packaging/VERSION", ".")]

tmp_ret = collect_all("rapidocr_onnxruntime")
datas += tmp_ret[0]
binaries = tmp_ret[1]
hiddenimports = tmp_ret[2]

tmp_ret = collect_all("onnxruntime")
datas += tmp_ret[0]
binaries += tmp_ret[1]
hiddenimports += tmp_ret[2]

# Linux 全局划词依赖 python-xlib。requirements.txt 里写了
# `python-xlib>=0.33; sys_platform == "linux"`，但 requirements-lock.txt 是在
# Windows 上 compile 出来的，平台标记被求值为假 -> lock 里一行 python-xlib 都
# 没有 -> Linux 流水线照着 lock 装，装不到 -> 产物启动报
#   [ERROR] [HOOK] linux hook NOT started: python-xlib 未安装
# 划词/取词直接不可用，而主窗口照常起来，冒烟完全看不出来。
# 依赖侧已在 tools/ci/build-deb-linux.sh 里显式补装；这里再显式收模块：
# core/hook_linux.py 是函数内延迟导入，且 Xlib.ext.record / xtest 走 C 扩展，
# 静态分析容易漏。
try:
    from PyInstaller.utils.hooks import collect_submodules as _collect_sub

    _xlib_mods = _collect_sub("Xlib")
    if _xlib_mods:
        hiddenimports += _xlib_mods
except Exception:  # Windows/macOS 没装 python-xlib，跳过即可
    pass

# Qt 平台插件兜底（2026-11-05 实测：PySide6 6.12 + PyInstaller 6.22 在 Linux 上
# hook 一个插件都没收，产物启动直接
#   qt.qpa.plugin: Could not find the Qt platform plugin "offscreen" in ""
# 然后 abort。Analysis-00.toc 里 PySide6/Qt/plugins 零引用，说明不是被 prune 删的，
# 是压根没收集。这里按运行时钩子的路径规则显式补一份：
#   - pyi_rth_pyside6.py：Windows 用 <MEIPASS>/PySide6/plugins，
#     其他平台用 <MEIPASS>/PySide6/Qt/plugins；
#   - 源目录两种布局都试（轮子里有的在 Qt/plugins，有的直接在 plugins）。
# 收全平台插件比只挑需要的大几 MB，但换来"换个发行版不用重打"。
import PySide6  # noqa: E402  （放在这里是因为前面只用 collect_all）

_pyside_dir = os.path.dirname(PySide6.__file__)
_plugin_dsts = (
    os.path.join("PySide6", "plugins")
    if sys.platform == "win32"
    else os.path.join("PySide6", "Qt", "plugins")
)
for _src_root in (
    os.path.join(_pyside_dir, "Qt", "plugins"),
    os.path.join(_pyside_dir, "plugins"),
):
    if not os.path.isdir(_src_root):
        continue
    for _cat in sorted(os.listdir(_src_root)):
        _src = os.path.join(_src_root, _cat)
        if os.path.isdir(_src):
            datas.append((_src, os.path.join(_plugin_dsts, _cat)))

if sys.platform == "win32":
    icon = os.path.join(root, "assets", "app.ico")
    if not os.path.exists(icon):
        icon = None
elif sys.platform == "darwin":
    icns = os.path.join(root, "assets", "app.icns")
    icon = icns if os.path.exists(icns) else None
else:
    icon = None

a = Analysis(
    ["main.py"],
    pathex=[root],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 只 import QtCore/QtGui/QtWidgets；其余 Qt 模块与 tkinter/unittest
    # 从不被引用，排除后不再被收进包。Qt 的 Quick/Qml/Pdf/Svg 等
    # C++ 库不在 excludes 的管辖内，由 packaging/prune.py 在打包后删。
    excludes=[
        "tkinter",
        "unittest",
        # 本项目不用 torch；2026-11-13 本机环境装了 torch 2.12.1 后被
        # 依赖分析误收（+364MB，zip 从 108MB 涨到 364MB），显式排除。
        "torch",
        "functorch",
        # 2026-11-13：环境无关包被依赖分析误收（代码与 requirements 均
        # 零引用）。tqdm._tqdm_pandas try-import 拉进 pandas；cryptography
        # 是 PyInstaller hook 自动收；其余是 pydantic/email_validator/
        # tzdata/click/lxml 链。1.1.2 的 Python 3.12 环境没有这些包。
        "pandas",
        "lxml",
        "cryptography",
        "pydantic",
        "pydantic_core",
        "email_validator",
        "tzdata",
        "click",
        "PySide6.QtQuick",
        "PySide6.QtQml",
        "PySide6.QtPdf",
        "PySide6.QtSvg",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineCore",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ManggoProClient",
    debug=False,
    bootloader_ignore_signals=False,
    # strip / UPX 三平台一律关掉。这是踩过两次的坑，别再按平台开关：
    #
    # Windows（2026-10-27）：对 python312.dll 又 strip 又 UPX（压成 UPX0/UPX1
    #   段，6.9 MB -> 1.8 MB）后，用户真机启动报 Failed to load Python DLL、
    #   LoadLibrary 内存位置访问无效。不 strip 不 UPX 的 python312.dll 是
    #   正常 .text/.rdata/.data 段。
    #
    # Linux（2026-11-05）：GNU strip 会重写 .so 的段表，破坏 numpy 2.x 自带的
    #   numpy.libs/libscipy_openblas64_*.so 的页内偏移关系
    #   （p_vaddr % 4096 == p_offset % 4096 变成不相等），dlopen 直接报
    #   "ELF load command address/offset not page-aligned"。后果是 numpy 导不
    #   进来 -> OpenCV 不可用 -> OCR 全废，而进程本身还能起，冒烟看不出来。
    #   已用「同一份上游 .so，strip 前 dlopen OK、strip 后必炸」复现确认。
    #
    # 代价只有 libpython3.12.so 28.5 MB（不 strip）而不是 6.5 MB，且
    # 193 MB 的包本来就要切分卷，体积增长不改变分卷数量。宁可多 22 MB。
    strip=False,
    upx=False,
    console=False,
    # 打包版提权走系统 manifest：双击时系统直接弹 UAC，与右键管理员
    # 启动走同一条路；应用内不再做 runas 自重启（见 main.py）。
    uac_admin=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ManggoProClient",
)
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="ManggoProClient.app",
        icon=icon,
        bundle_identifier="top.izuna.manggoproclient",
        info_plist={
            "CFBundleName": "ManggoProClient",
            "CFBundleDisplayName": "Manggo Pro Client",
            "NSHighResolutionCapable": True,
            # 托盘工具：不占程序坞（Dock）图标、不出应用菜单，
            # 只在菜单栏托盘里驻留（用户 1.0.35 实测反馈）。
            "LSUIElement": True,
        },
    )
