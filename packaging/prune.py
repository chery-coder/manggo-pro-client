#!/usr/bin/env python3
"""打包后瘦身：删掉 PyInstaller 收进来、但本应用用不到的死重。

用法：python packaging/prune.py dist/ManggoProClient
      python packaging/prune.py dist/ManggoProClient.app   （macOS）

删什么、为什么（均以 Linux 包实测 + ldd/readelf 验证，见 packaging/README.md）：
- Qt 翻译文件 *.qm：应用从未安装 QTranslator，99 个翻译文件一个都不会
  被加载，QMessageBox 等标准按钮本来就是英文。
- Qt 库 Quick / Qml / Pdf / Svg / VirtualKeyboard / Designer / Lottie /
  OpenGL / Network：应用只 import QtCore/QtGui/QtWidgets，QtGui/QtWidgets
  的 NEEDED 里没有这些库；只有它们自己的插件引用它们，所以库和插件成对删。
  2026-11-12 追加（Windows offscreen 实测 QApplication/主窗/托盘/图标全过）：
  Designer、Lottie、QuickVectorImageGenerator、Qt6Network（+tls/networkinfo
  插件，应用网络走 requests/OpenSSL，全仓 grep 无 QtNetwork 引用）、
  Qt6OpenGL（Windows 上 desktop GL 走系统 opengl32.dll，Quick 删掉后无引用）。
  2026-11-12 修复：mac 框架二进制叫 "QtQuick"/"QtQml"（无 libQt6 前缀、
  无 Qt6 前缀），旧通配符在 mac 上一个都匹配不到——补裸名通配。
- opengl32sw.dll（Windows）：Qt 的软件 OpenGL 兜底渲染器，20 MB。应用是
  普通桌面 widgets，ANGLE(libEGL/libGLESv2) 仍在包里兜底，不差这一个。
- opencv_videoio_ffmpeg*.dll（**仅 Windows**）：cv2.pyd 对它是延迟加载，
  2026-11-12 用 dist 里的 cv2 5.0.0 实测：删掉后 import/cvtColor/imencode
  全过。Linux/mac 的 cv2 二进制启动时就直接链接 ffmpeg 全家桶
  （libavcodec/libx265 等），删了 import cv2 直接炸——别加到这两个平台。
- Qt 插件：qpdf/qsvg/qtga/qtiff/qwbmp/qwebp/qicns 图片格式（应用只用
  .ico/.png，PNG 是 Qt6 内置格式，不靠插件）、eglfs/linuxfb/vnc/minimalegl
  嵌入式平台后端（桌面包用 xcb/wayland/cocoa/windows）、
  egldeviceintegrations、Wayland 客户端装饰（删了走服务端装饰）、
  虚拟键盘输入法插件（桌面用 ibus/fcitx，ibus 插件保留）、
  designer/qmltooling/vectorimageformats/tls/networkinformation 整目录
  （前三者服务 Quick/Designer，后两者服务 QtNetwork）。
- 刻意不删：onnxruntime、numpy、ICU 数据同理。
- Windows 额外：pythonwin 目录（PythonWin IDE 的死重，运行时不碰）。

只按文件名匹配（跨 Win/mac/Linux 的 .dll/.dylib/.so 命名都覆盖），
删之前先算总大小，删完打印省了多少；找不到也不报错。
"""

import fnmatch
import sys
from pathlib import Path

# 文件名通配（不区分大小写比对，Windows 上 DLL 名大小写不一）。
# 注意 mac 的框架二进制是裸名（QtQuick/QtQml，无 libQt6/Qt6 前缀），
# 每一项都要同时覆盖 Windows(No prefix Qt6*) / Linux(libQt6*) / mac(裸名)。
LIB_PATTERNS = [
    "libQt6Quick*", "Qt6Quick*", "QtQuick*",
    "libQt6Qml*", "Qt6Qml*", "QtQml*",
    "libQt6Pdf*", "Qt6Pdf*", "QtPdf*",
    "libQt6Svg*", "Qt6Svg*", "QtSvg*",
    "libQt6VirtualKeyboard*", "Qt6VirtualKeyboard*", "QtVirtualKeyboard*",
    # 2026-11-12 追加：Designer / Lottie / QuickVectorImageGenerator /
    # QuickWidgets / QmlWorkerScript / OpenGL / Network / opengl32sw
    "libQt6Designer*", "Qt6Designer*", "QtDesigner*",
    "libQt6Lottie*", "Qt6Lottie*", "QtLottie*",
    "libQt6QuickVectorImageGenerator*", "Qt6QuickVectorImageGenerator*",
    "QtQuickVectorImageGenerator*",
    "libQt6QuickWidgets*", "Qt6QuickWidgets*", "QtQuickWidgets*",
    "libQt6QmlWorkerScript*", "Qt6QmlWorkerScript*", "QtQmlWorkerScript*",
    "libQt6OpenGL*", "Qt6OpenGL*", "QtOpenGL*",
    "libQt6Network*", "Qt6Network*", "QtNetwork*",
    "opengl32sw*",
    # 2026-11-13 追加：WebEngine 系（Python 3.14 环境的 PySide6 完整版带
    # WebEngine，PyInstaller hook 会把 Qt6WebEngineCore.dll 195MB 收进包，
    # 但代码 excludes 了 QtWebEngine 模块、完全不用——excludes 管不了
    # C++ DLL，只能在这里删）
    "libQt6WebEngine*", "Qt6WebEngine*",
]

# 整目录删除（目录名精确匹配，不区分大小写）
DIR_PATTERNS = [
    "qmltooling",       # QML 工具插件
    "designer",         # Qt Designer 插件
    "vectorimageformats",  # QtQuick 矢量图格式插件
    "tls",              # Qt TLS 插件（QtNetwork 一族；应用网络走 requests/OpenSSL）
    "networkinformation",  # QtNetwork 一族
    "webview",          # QtWebEngine 一族的 webview 插件（应用不用 WebEngine）
]

# Windows-only：cv2 的 ffmpeg 视频库是延迟加载（实测见文件头注释）；
# Linux/mac 的 cv2 启动即链接，删了 OCR 直接废，绝不能加到通用列表里。
WIN_ONLY_LIB_PATTERNS = [
    "opencv_videoio_ffmpeg*",
]

# Windows-only 目录：PythonWin IDE 死重
WIN_ONLY_DIR_PATTERNS = [
    "pythonwin",
]
PLUGIN_PATTERNS = [
    # imageformats（保留 qjpeg/qico/qgif；PNG 内置）
    "libqpdf*", "qpdf*",
    "libqsvg*", "qsvg*",
    "libqtga*", "qtga*",
    "libqtiff*", "qtiff*",
    "libqwbmp*", "qwbmp*",
    "libqwebp*", "qwebp*",
    "libqicns*", "qicns*",
    # 嵌入式平台后端
    "libqeglfs*", "qeglfs*",
    "libqlinuxfb*", "qlinuxfb*",
    "libqvnc*", "qvnc*",
    "libqminimalegl*", "qminimalegl*",
    # egldeviceintegrations 整目录
    "libqeglfs-*-integration*", "qeglfs-*-integration*",
    # Wayland 客户端装饰（服务端装饰兜底）
    "libadwaita*", "adwaita*",
    "libbradient*", "bradient*",
    # 虚拟键盘输入法插件（ibus 插件不在此列，保留）
    "libqtvirtualkeyboardplugin*", "qtvirtualkeyboardplugin*",
    # svg 图标引擎（图标是 .ico/.png，不用 svg）
    "libqsvgicon*", "qsvgicon*",
]


def _match(name: str, patterns) -> bool:
    lower = name.lower()
    return any(fnmatch.fnmatchcase(lower, p.lower()) for p in patterns)


def main() -> int:
    # Windows runner 的 stdout 默认是 cp1252，中文汇总一打印就
    # UnicodeEncodeError（2026-10-27 实测：删完了、打印时崩，整个 job 失败）。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    if len(sys.argv) != 2:
        print("用法：python packaging/prune.py <dist 目录或 .app>")
        return 2
    root = Path(sys.argv[1])
    if not root.exists():
        print(f"prune：{root} 不存在，跳过")
        return 0

    def _size(p: Path) -> int:
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())

    before = _size(root)
    removed = []

    # 平台专属列表（ffmpeg / pythonwin 只在 Windows 上删，见文件头注释）
    lib_patterns = list(LIB_PATTERNS)
    dir_patterns = list(DIR_PATTERNS)
    if sys.platform == "win32":
        lib_patterns += WIN_ONLY_LIB_PATTERNS
        dir_patterns += WIN_ONLY_DIR_PATTERNS

    # 1. 翻译文件：任何 translations 目录下的 *.qm 全删
    for f in root.rglob("*.qm"):
        if "translations" in f.parts:
            removed.append(f)

    # 2. Qt 库 + 插件：按文件名删
    for f in root.rglob("*"):
        if not f.is_file():
            continue
        if _match(f.name, lib_patterns) or _match(f.name, PLUGIN_PATTERNS):
            if f not in removed:
                removed.append(f)

    # 3. 整目录删（designer/qmltooling/tls/…）
    dirs_removed = []
    for d in root.rglob("*"):
        if d.is_dir() and d.name.lower() in [p.lower() for p in dir_patterns]:
            dirs_removed.append(d)

    freed = 0
    for f in removed:
        try:
            freed += f.stat().st_size
            f.unlink()
        except OSError as exc:  # 删不掉就留着，别让打包失败
            print(f"prune：删不掉 {f}：{exc}")
    for d in dirs_removed:
        try:
            sz = _size(d)
            freed += sz
            import shutil
            shutil.rmtree(d)
            print(f"prune：整目录删 {d.relative_to(root)}（{sz / 1048576:.1f} MB）")
        except OSError as exc:
            print(f"prune：删不掉目录 {d}：{exc}")

    after = _size(root)
    print(
        f"prune：删 {len(removed)} 个文件，"
        f"{before / 1048576:.1f} MB -> {after / 1048576:.1f} MB，"
        f"省 {freed / 1048576:.1f} MB"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
