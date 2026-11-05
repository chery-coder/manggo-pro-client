# -*- coding: utf-8 -*-
"""Manggo Pro 桌面端 UI 一比一还原 · 离屏渲染夹具（QA 验收工具）。

本文件在 `feat/harmony-hap-build` 分支从零编写，未引用 master 任何代码或脚本。

职责
----
在 ``QT_QPA_PLATFORM=offscreen`` 下直接构造 ``ui/`` 下的窗口类，注入
``tools/fixtures/ui_fixtures.json`` 的静态展示数据，产出 10 张 PNG 供人工
逐页对照 8 页设计稿。**绝不 import ``main.py`` 的 ``AppCoordinator``**（会启动
键盘钩子 / OCR 预热 / 托盘 / 单实例互斥，离屏会挂）。

安全约定
--------
* 不调用 ``start_snipping()`` / ``start_listening()`` / ``exec()`` / ``display()``
  的落库链路；``SnippingWidget`` 直接给 ``full_screen_pixmap`` 等属性后 ``grab()``。
* ``HistoryWindow`` / ``FloatResultWindow`` 用 ``unittest.mock.patch`` 换成
  ``FakeDB``，``history.sqlite3`` 零写入（脚本首尾校验 mtime）。
* ``SettingsWindow._load_values()`` 会读开机自启状态，Windows 下将触发
  ``schtasks.exe``（本机程序黑名单）。这里用 ``mock.patch`` 跳过该外部依赖，
  **不重试、不绕过、不寻找等价替代命令**。
* 不构造 ``TrayManager`` 的系统托盘图标副作用：``QSystemTrayIcon.show`` /
  ``showMessage`` 用 mock 置空，仅取 ``_menu`` 渲染。

输出
----
``docs/ui-redesign/preview/page-*.png`` 共 10 张，名称见 ``OUTPUT_NAMES``。
夹具只负责完整渲染；设计稿右侧 1/3 绿幕剪裁与 x<580 区域比对由 QA 人工完成。
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from pathlib import Path
from unittest import mock

# ---- 环境变量必须在 import PySide6 之前设置 -------------------------------
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_SCALE_FACTOR", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.*=false")

# offscreen 平台插件默认不带字体数据库：实测 QFontDatabase.families() == 0，
# 所有文字（含 ASCII）都会渲染成方块（tofu），截图无法用于文案逐字比对。
# 指向系统字体目录后字体族可达 64 个（含 DengXian / FangSong 等中文字形）。
# 必须在 QApplication 创建之前设置；创建后 main() 还会再显式
# addApplicationFont(msyh.ttc) + setFont(Microsoft YaHei 9) 双保险。
if sys.platform == "win32":
    import os.path as _osp
    _fonts_dir = _osp.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    if _osp.isdir(_fonts_dir):
        os.environ.setdefault("QT_QPA_FONTDIR", _fonts_dir)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from ui import history_window, main_window, theme
from ui.float_window import FloatResultWindow
from ui.main_window import MainWindow
from ui.settings_window import SettingsWindow
from ui.snipping import SnippingWidget
from ui.update_dialog import UpdateDialog
from ui.voice_window import VoiceInputWindow

OUTPUT_NAMES = (
    "page-0001-light.png",
    "page-0002-dark.png",
    "page-0003-settings-engine.png",
    "page-0004-settings-hotkeys.png",
    "page-0005-history.png",
    "page-0006-float.png",
    "page-0007-snipping.png",
    "page-0008-tray.png",
    "page-0008-update.png",
    "page-0008-voice.png",
)


# ---------------------------------------------------------------------------
# 假数据 / 展示层注入
# ---------------------------------------------------------------------------

class FakeDB:
    """只读假库：``list_records`` 返回 fixture，写方法只记调用、不落盘。

    ``HistoryWindow.__init__ -> refresh_data() -> db.list_records()`` 是唯一
    必须的接口；其余方法为业务冒烟与按钮接线保留（同样不碰真实 sqlite）。
    """

    def __init__(self, records: list[dict]):
        self._records = [dict(r) for r in records]
        self.calls: list[tuple] = []

    def list_records(self, keyword: str = "", only_starred: bool = False) -> list[dict]:
        self.calls.append(("list_records", keyword, only_starred))
        result = [dict(r) for r in self._records]
        if only_starred:
            result = [r for r in result if r.get("is_starred")]
        if keyword:
            kw = str(keyword)
            result = [
                r for r in result
                if kw in str(r.get("source_text", ""))
                or kw in str(r.get("target_text", ""))
            ]
        return result

    def toggle_star(self, rec_id) -> bool:
        self.calls.append(("toggle_star", rec_id))
        for record in self._records:
            if int(record.get("id", -1)) == int(rec_id):
                record["is_starred"] = not bool(record.get("is_starred"))
                return bool(record["is_starred"])
        return False

    def clear_all(self) -> None:
        self.calls.append(("clear_all",))
        self._records = [r for r in self._records if r.get("is_starred")]

    def sync_from_original_manggo(self) -> int:
        self.calls.append(("sync_from_original_manggo",))
        return 0

    def add_record(self, *args, **kwargs) -> int:
        self.calls.append(("add_record", args, kwargs))
        return 1


class FakeTranslator:
    """占位翻译管理器：``MainWindow.__init__`` 不调用其任何方法。"""


def _relative_time_from_fixture(records: list[dict]):
    """把展示层 ``_relative_time`` 换成 fixture 的静态时间文案。

    设计稿的「10 分钟前 / 今天 14:20 / 昨天 18:35」是静态示意；源码
    ``_relative_time`` 依当前系统时间计算，会让渲染图随日期漂移。此处用
    fixture 的 ``time_label`` 锁定稿面文案（纯展示层注入，不改业务）。
    """
    mapping = {
        str(record["created_at"]): str(record.get("time_label") or record["created_at"])[:16]
        for record in records
    }

    def _fake(created_at) -> str:
        key = str(created_at or "")
        return mapping.get(key, key[:16] or "—")

    return _fake


def _vocab_from_fixture(fixtures: dict) -> dict:
    """按 fixture 覆盖 ``main_window._VOCAB_DATA``（保持 light/dark 两键结构）。"""
    out = {}
    for mode, key in (("light", "main_light"), ("dark", "main_dark")):
        vocab = fixtures[key]["vocab"]
        out[mode] = (vocab["word"], vocab["phonetic"], vocab["pos"], vocab["definition"])
    return out


def _labels_from_fixture(fixtures: dict) -> dict:
    """在源码 ``_LANG_LABELS`` 深拷贝上用 fixture 覆盖展示文案。

    ``addItems`` 的数量 / 顺序 / index 必须保持不变，故只替换已有键的文案，
    不重建列表结构。
    """
    labels = copy.deepcopy(main_window._LANG_LABELS)
    for mode, key in (("light", "main_light"), ("dark", "main_dark")):
        data = fixtures[key]
        labels[mode]["capsule"] = data["capsule"]
        labels[mode]["src_counter"] = data["src_counter"]
        labels[mode]["tgt_lang"] = data["tgt_lang_green"]
        labels[mode]["src"][0] = data["src_label"]
    return labels


# ---------------------------------------------------------------------------
# 抓取辅助
# ---------------------------------------------------------------------------

def _grab(widget, path: Path, *, show: bool = True) -> tuple[int, int]:
    """布局稳定后 ``grab()`` 存 PNG，返回 (宽, 高)。"""
    widget.ensurePolished()
    if show and not widget.isVisible():
        widget.show()
    QApplication.processEvents()
    QApplication.processEvents()
    pixmap = widget.grab()
    if pixmap.isNull() or pixmap.width() < 10 or pixmap.height() < 10:
        raise RuntimeError(
            f"grab 失败：{path.name} 得到 {pixmap.width()}x{pixmap.height()}"
        )
    if not pixmap.save(str(path), "PNG"):
        raise RuntimeError(f"PNG 写入失败：{path}")
    return pixmap.width(), pixmap.height()


def _grab_menu(menu: QMenu, path: Path) -> tuple[int, int]:
    """QMenu 需先 adjustSize 再显示，否则离屏下 grab 尺寸为零/空白。"""
    menu.ensurePolished()
    menu.adjustSize()
    try:
        menu.popup(QPoint(0, 0))
    except Exception:
        try:
            menu.show()
        except Exception:
            pass
    QApplication.processEvents()
    QApplication.processEvents()
    pixmap = menu.grab()
    if pixmap.isNull() or pixmap.width() < 10 or pixmap.height() < 10:
        raise RuntimeError(f"菜单 grab 失败：{path.name}")
    if not pixmap.save(str(path), "PNG"):
        raise RuntimeError(f"PNG 写入失败：{path}")
    return pixmap.width(), pixmap.height()


def _make_desktop_pixmap(width: int, height: int, selection: dict) -> QPixmap:
    """自造桌面快照：浅灰渐变 + 一张 release notes 文档卡 + 选区内白卡。

    不调 ``grabWindow``（离屏无屏）；选区位置画高对比内容，便于验证
    ``paintEvent`` 的挖空高亮逻辑仍生效。
    """
    pixmap = QPixmap(width, height)
    pixmap.fill(QColor("#F4F6FA"))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)

    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#E7EAF1"))
    painter.drawRoundedRect(112, 80, 676, 640, 14, 14)

    title_font = QFont("Microsoft YaHei", 20)
    title_font.setBold(True)
    painter.setFont(title_font)
    painter.setPen(QColor("#1F2430"))
    painter.drawText(150, 160, "Release notes · v1.0.49")

    body_font = QFont("Microsoft YaHei", 11)
    painter.setFont(body_font)
    painter.setPen(QColor("#5B6472"))
    lines = (
        "Latency spikes were traced to cold starts on the first request. We now keep the",
        "connection warm per channel, so repeated translations return in under 200 ms.",
    )
    for index, line in enumerate(lines):
        painter.drawText(150, 212 + index * 28, line)

    # 选区内的白底提示卡：挖空后清晰显示，接近设计稿页 7 的对照效果
    sx, sy = selection["x"], selection["y"]
    sw, sh = selection["width"], selection["height"]
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#FFFFFF"))
    painter.drawRoundedRect(sx, sy, sw, sh, 4, 4)
    painter.setPen(QColor("#1F2430"))
    hint_font = QFont("Microsoft YaHei", 10)
    painter.setFont(hint_font)
    painter.drawText(sx + 10, sy + 24,
                     "Known issue: Invalid API key provided. Check your credentials in")
    painter.drawText(sx + 10, sy + 46,
                     "enabling the large-model channel.")
    painter.end()
    return pixmap


# ---------------------------------------------------------------------------
# 各页渲染
# ---------------------------------------------------------------------------

def _render_main(fixtures: dict, out_dir: Path) -> list[tuple[str, tuple[int, int]]]:
    """页 1 浅 / 页 2 深：同一 MainWindow 经 apply_theme 整体切换。"""
    results = []
    vocab_patch = mock.patch.object(main_window, "_VOCAB_DATA", _vocab_from_fixture(fixtures))
    labels_patch = mock.patch.object(main_window, "_LANG_LABELS", _labels_from_fixture(fixtures))
    with vocab_patch, labels_patch:
        window = MainWindow(FakeTranslator(), hotkeys=None)
        light = fixtures["main_light"]
        window.txt_source.setPlainText(light["source"])
        window.txt_target.setPlainText(light["target"])
        window.title_bar.set_status_text(light["capsule"])
        # 目标语言下拉按 fixture 稿面值做幂等确认：K02 收口后源码默认
        # 就是「中文 (简体)」(index 2 / zh-CN)，深色为 English (index 1 / en)，
        # 与 fixture 一致；这里再 setCurrentIndex 一次只为防止 fixture 漂移，
        # 不触发任何业务信号。
        _light_tgt = window.cmb_tgt.findText(light["tgt_label"])
        if _light_tgt >= 0:
            window.cmb_tgt.setCurrentIndex(_light_tgt)
        results.append((OUTPUT_NAMES[0], _grab(window, out_dir / OUTPUT_NAMES[0])))

        dark = fixtures["main_dark"]
        theme.apply_theme("dark")
        window.txt_source.setPlainText(dark["source"])
        window.txt_target.setPlainText(dark["target"])
        window.title_bar.set_status_text(dark["capsule"])
        _dark_tgt = window.cmb_tgt.findText(dark["tgt_label"])
        if _dark_tgt >= 0:
            window.cmb_tgt.setCurrentIndex(_dark_tgt)
        QApplication.processEvents()
        results.append((OUTPUT_NAMES[1], _grab(window, out_dir / OUTPUT_NAMES[1])))

        theme.apply_theme("light")
        window.close()
        window.deleteLater()
    return results


def _render_settings(fixtures: dict, out_dir: Path) -> list[tuple[str, tuple[int, int]]]:
    """页 3 AI 通道 / 页 4 快捷键：QStackedWidget 索引 2 / 1。

    ``SettingsWindow._load_values()`` 在 Windows 会经
    ``core.autostart.is_autostart_enabled()`` 触发 ``schtasks.exe``；此处按
    QA 约定用 mock 跳过该外部依赖（不重试、不绕过、不替代）。
    """
    results = []
    with mock.patch("core.autostart.is_autostart_enabled", return_value=False):
        window = SettingsWindow()
    # nav_list.currentRowChanged -> _on_nav_changed -> stack.setCurrentIndex
    window.nav_list.setCurrentRow(2)  # AI 翻译通道
    QApplication.processEvents()
    results.append((OUTPUT_NAMES[2], _grab(window, out_dir / OUTPUT_NAMES[2])))
    window.nav_list.setCurrentRow(1)  # 快捷键管理
    QApplication.processEvents()
    results.append((OUTPUT_NAMES[3], _grab(window, out_dir / OUTPUT_NAMES[3])))
    window.close()
    window.deleteLater()
    return results


def _render_history(fixtures: dict, out_dir: Path) -> list[tuple[str, tuple[int, int]]]:
    """页 5 历史双栏：patch 模块级 db 单例，绝不碰 history.sqlite3。"""
    records = fixtures["history"]["records"]
    fake = FakeDB(records)
    with mock.patch.object(history_window, "db", fake), \
            mock.patch.object(history_window, "_relative_time",
                              _relative_time_from_fixture(records)):
        window = history_window.HistoryWindow()
        result = (OUTPUT_NAMES[4], _grab(window, out_dir / OUTPUT_NAMES[4]))
        window.close()
        window.deleteLater()
    return [result]


def _render_float(fixtures: dict, out_dir: Path) -> list[tuple[str, tuple[int, int]]]:
    """页 6 划词浮窗：只设展示控件，不调 display()（避免 add_record 落库）。"""
    data = fixtures["float"]
    fake = FakeDB([])
    with mock.patch("ui.float_window.db", fake):
        window = FloatResultWindow()
        window.lbl_title.setText(data["title"])
        window.lbl_lang.setText(data["lang_direction"])
        window.txt_target.setPlainText(data["target"])
        window.lbl_engine.setText(data["engine"])
        window.current_target_text = data["target"]
        result = (OUTPUT_NAMES[5], _grab(window, out_dir / OUTPUT_NAMES[5]))
        window.close()
        window.deleteLater()
    return [result]


def _render_snipping(fixtures: dict, out_dir: Path) -> list[tuple[str, tuple[int, int]]]:
    """页 7 遮罩：直接注入全屏 pixmap 与选区坐标，不调 start_snipping()。"""
    data = fixtures["snipping"]
    selection = data["selection"]
    widget = SnippingWidget()
    widget.full_screen_pixmap = _make_desktop_pixmap(1200, 800, selection)
    widget.begin_point = QPoint(selection["x"], selection["y"])
    # QRect(QPoint, QPoint).normalized() 的宽高含两端点（right-left+1），
    # 故 end_point 需减 1 才能让 chip 显示 fixture 的 632 × 68（否则 633 × 69）。
    widget.end_point = QPoint(selection["x"] + selection["width"] - 1,
                              selection["y"] + selection["height"] - 1)
    widget.is_snipping = True
    widget.resize(1200, 800)
    # 遮罩是 FramelessWindowHint | WindowStaysOnTopHint | Qt.Tool，
    # 离屏下不 show 也能 grab（预检已验证），避免全屏置顶副作用。
    result = (OUTPUT_NAMES[6], _grab(widget, out_dir / OUTPUT_NAMES[6], show=False))
    widget.close()
    widget.deleteLater()
    return [result]


def _tray_is_branded() -> bool:
    """检测工程师并行的 ``ui/tray.py`` 改版是否落地（QA 不改该文件）。"""
    try:
        source = (ROOT / "ui" / "tray.py").read_text(encoding="utf-8")
    except OSError:
        return False
    return ("TrayBrand" in source) or ("#TrayMenu" in source)


def _fixture_menu(fixtures: dict) -> QMenu:
    """回退路径：按 fixture 10 项文案构造设计稿期望的 QMenu。"""
    menu = QMenu()
    menu.setStyleSheet(theme.TRAY_MENU_STYLESHEET)
    brand = menu.addAction("Manggo Pro   ● 运行中")
    brand.setEnabled(False)
    menu.addSeparator()
    items = fixtures["tray"]["items"]
    for index, item in enumerate(items):
        if index in (5, 8):
            menu.addSeparator()
        text = item["text"]
        if item.get("hotkey"):
            text = f"{text}\t{item['hotkey']}"
        action = menu.addAction(text)
        if item.get("danger"):
            action.setProperty("danger", True)
    return menu


def _render_tray(fixtures: dict, out_dir: Path, notes: list[str]):
    """页 8 托盘：取当前 ``ui/tray.py`` 的真实 QMenu 渲染。

    若改版特征（TrayBrand / #TrayMenu）尚未出现，说明拍到的是改版前外观，
    按约定照常渲染并在报告中标注「需收口时统一重跑」。
    """
    branded = _tray_is_branded()
    if not branded:
        notes.append("托盘页可能拍到改版前外观，需收口时统一重跑"
                     "（ui/tray.py 尚无 TrayBrand / #TrayMenu 特征）")

    menu = None
    try:
        # 延迟 import：工程师正在并行改 tray.py，避免半写状态影响其余 9 张图。
        from ui.tray import TrayManager
        with mock.patch.object(QSystemTrayIcon, "show", lambda self: None), \
                mock.patch.object(QSystemTrayIcon, "showMessage",
                                  lambda *args, **kwargs: None):
            # hotkeys=None → 走 core.hotkeys.DEFAULT_HOTKEYS 的真实默认实现
            # （Alt+M / Alt+Q / Alt+W / Alt+Space），如实渲染线上文案。
            # 设计稿/fixture 里的 "Alt M" 是排版空格，属已裁定的「有意差异」：
            # 不伪造稿面、不改 DEFAULT_HOTKEYS 数据，差异在 QA 报告标注。
            manager = TrayManager(
                initial_enabled=True,
                engine_label="DeepSeek-V3",
                hotkeys=None,
            )
        menu = manager._menu
    except Exception as exc:  # 仅托盘页降级，不影响其余 9 张
        notes.append(f"TrayManager 离屏构造失败（{type(exc).__name__}: {exc}），"
                     "托盘页回退到 fixture 构造菜单")
        menu = _fixture_menu(fixtures)

    result = (OUTPUT_NAMES[7], _grab_menu(menu, out_dir / OUTPUT_NAMES[7]))
    try:
        menu.close()
    except Exception:
        pass
    return [result]


def _render_update(fixtures: dict, out_dir: Path) -> list[tuple[str, tuple[int, int]]]:
    """页 8 更新弹窗：``grab()`` 而非 ``exec()``（模态会阻塞离屏脚本）。"""
    data = fixtures["update"]
    notes_text = "\n".join(data["notes"])
    dialog = UpdateDialog(None, data["local"], data["remote"], notes_text, prepared=False)
    result = (OUTPUT_NAMES[8], _grab(dialog, out_dir / OUTPUT_NAMES[8]))
    dialog.close()
    dialog.deleteLater()
    return [result]


def _render_voice(fixtures: dict, out_dir: Path) -> list[tuple[str, tuple[int, int]]]:
    """页 8 语音听写：只设文案并 show，不调 start_listening()（Win+H / 线程）。"""
    data = fixtures["voice"]
    window = VoiceInputWindow()
    window.lbl_title.setText(data["title"])
    window.lbl_hint.setText(data["hint"])
    result = (OUTPUT_NAMES[9], _grab(window, out_dir / OUTPUT_NAMES[9]))
    window.close()
    window.deleteLater()
    return [result]


def render_all(fixtures: dict, out_dir: Path):
    """渲染 10 张 PNG，返回 (results, notes)。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    results: list[tuple[str, tuple[int, int]]] = []
    results += _render_main(fixtures, out_dir)
    results += _render_settings(fixtures, out_dir)
    results += _render_history(fixtures, out_dir)
    results += _render_float(fixtures, out_dir)
    results += _render_snipping(fixtures, out_dir)
    results += _render_tray(fixtures, out_dir, notes)
    results += _render_update(fixtures, out_dir)
    results += _render_voice(fixtures, out_dir)
    return results, notes


def _sqlite_mtime() -> float | None:
    path = ROOT / "history.sqlite3"
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Manggo Pro UI 离屏渲染夹具")
    parser.add_argument("--fixtures",
                        default=str(ROOT / "tools" / "fixtures" / "ui_fixtures.json"))
    parser.add_argument("--out", default=str(ROOT / "docs" / "ui-redesign" / "preview"))
    args = parser.parse_args()

    fixtures_path = Path(args.fixtures)
    out_dir = Path(args.out)
    fixtures = json.loads(fixtures_path.read_text(encoding="utf-8"))

    sqlite_before = _sqlite_mtime()
    app = QApplication.instance() or QApplication([])  # noqa: F841 - 需保持实例存活

    # 显式加载中文字体（团队 T05 托盘改版实测口径）：offscreen 平台插件的
    # 字体数据库可能为空，QFontDatabase.families() == 0 时文字全变方块。
    # 文件头的 QT_QPA_FONTDIR 已挂上系统字体目录作为主字体库；这里再显式
    # 注册微软雅黑并把应用默认字体设为 Microsoft YaHei 9pt，双保险确保中文
    # 字形与稿面一致、避免回退字体造成的尺寸漂移。必须在任何窗口构造前执行。
    _msyh = os.path.join(os.environ.get("WINDIR", r"C:\Windows"),
                         "Fonts", "msyh.ttc")
    if os.path.isfile(_msyh):
        _font_id = QFontDatabase.addApplicationFont(_msyh)
        if _font_id >= 0:
            app.setFont(QFont("Microsoft YaHei", 9))

    # 字体守卫：offscreen 下字体库为空时文字全是方块，拒绝产出无效截图。
    font_families = QFontDatabase.families()
    if not font_families:
        print("[ERROR] offscreen 字体数据库为空，文字会渲染成方块；"
              "请检查 QT_QPA_FONTDIR / msyh.ttc 是否可用。")
        return 1
    print(f"  字体族 {len(font_families)} 个 | "
          f"应用默认字体 {app.font().family()!r} | "
          f"QT_QPA_FONTDIR={os.environ.get('QT_QPA_FONTDIR', '未设置')}")

    results, notes = render_all(fixtures, out_dir)
    sqlite_after = _sqlite_mtime()

    print("=" * 72)
    print("Manggo Pro · 离屏渲染结果（feat/harmony-hap-build，offscreen）")
    print("=" * 72)
    for name, (width, height) in results:
        print(f"  {name:36s} {width:5d} x {height:<5d}  {out_dir / name}")
    print(f"  合计 {len(results)} 张 PNG")
    expected = set(OUTPUT_NAMES)
    got = {name for name, _ in results}
    if expected != got:
        print(f"  [ERROR] 输出不全：缺少 {sorted(expected - got)}")
        return 1

    if sqlite_before is not None and sqlite_after is not None:
        if sqlite_before == sqlite_after:
            print("  history.sqlite3 mtime 未变化 → 真实数据库零污染 ✓")
        else:
            print("  [ERROR] history.sqlite3 mtime 发生变化 → 疑似污染！")
            return 1
    else:
        print("  history.sqlite3 不存在或不可读 → 未创建、未写入 ✓")

    for note in notes:
        print(f"  [NOTE] {note}")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
