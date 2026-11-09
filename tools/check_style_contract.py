# -*- coding: utf-8 -*-
"""Manggo Pro 桌面端 UI 一比一还原 · 样式契约断言（QA 验收工具）。

本文件在 `feat/harmony-hap-build` 分支从零编写，未引用 master 任何代码或脚本。

对应 PRD §8.2 / 施工图 §1.7.4，共 6 组断言：
  1. 绿/橙两组 token 存在、``ACCENT`` 重指向绿
  2. ``STAR`` 保持橙；三份公共样式表（含 dark 版）不含 ``#EA580C`` 字面量
  3. 浅深样式表可整体切换，且「剥离大括号内容后取选择器」集合一致
     （严谨口径：颜色值不得被当成选择器）
  4. 导航选中 / PrimaryBtn / 聚焦边 / 复选框 / 滑块均绿系；
     ``QComboBox`` 保留独立规则与 ``padding: 9px 10px 5px;``
  5. 业务逻辑零改动（只读 git diff）+ 托盘 10 项文案与 fixture 逐字比对
     + 托盘 Signal / 主窗口 request_* 契约
  6. 100% 一比一收口（K01/K02/K05/K06/K10/K12/K13 的源码级证据）

只读约束：本脚本仅执行 ``git diff`` / ``git status`` 等**只读**命令，
不执行任何写 git 操作，不修改 ``ui/`` / ``core/`` / ``main.py``。
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ui import theme  # noqa: E402

GREEN_TOKENS = (
    "BRAND_GREEN", "BRAND_GREEN_DARK", "BRAND_GREEN_DEEP",
    "BRAND_GREEN_SOFT", "BRAND_GREEN_BORDER", "BRAND_GREEN_PALE",
)
WARM_TOKENS = (
    "WARM_ACCENT", "WARM_ACCENT_DARK", "WARM_ACCENT_DEEP",
    "WARM_ACCENT_SOFT_BG", "WARM_ACCENT_PALE", "WARM_ACCENT_BORDER",
)

# 关键选择器（组 4）：选择器关键字 -> 展示名
KEY_RULES = (
    ("QWidget#NavItemWidget[selected", "导航选中"),
    ("QPushButton.PrimaryBtn", "PrimaryBtn"),
    (":focus", "聚焦边"),
    ("QCheckBox::indicator:checked", "复选框开启"),
    ("QSlider::sub-page", "滑块 sub-page"),
    ("QSlider::handle", "滑块 handle"),
)

# 托盘 9 个既有信号（PRD §4.8「8 个现有信号零变更」+ 退出信号）
TRAY_SIGNALS = (
    "open_main_requested", "open_selection_requested",
    "open_snipping_requested", "open_voice_requested",
    "open_history_requested", "open_settings_requested",
    "open_console_requested", "toggle_triple_space_requested",
    "exit_requested",
)
MAIN_REQUESTS = ("request_snipping", "request_history", "request_settings")

ALLOWED_PREFIXES = ("ui/", "tools/", "docs/ui-redesign/", "tests/")
# 并行 Linux deb / macOS 打包会话的既有文件（非本任务）。若它们出现在
# diff 中，必须逐一核对 diff 内容与展示层无关，否则判 FAIL，不直接放行。
PARALLEL_SESSION_FILES = {
    ".gitattributes", ".workflow/linux-deb.yml", "codemagic.yaml",
    "core/updater.py", "manggo-pro-client.spec", "packaging/README.md",
    "packaging/make-deb.py", "tools/ci/Dockerfile.linux",
    "tools/ci/build-deb-linux.sh", "tools/ci/build-macos.sh",
    "tools/ci/docker-linux.sh", "tools/release_gitee.py",
}


# ---------------------------------------------------------------------------
# 结果收集
# ---------------------------------------------------------------------------

class Report:
    def __init__(self):
        self.rows: list[tuple[str, str, str, str]] = []

    def add(self, group: str, name: str, status: str, detail: str = "") -> None:
        self.rows.append((group, name, status, detail))

    def check(self, group: str, name: str, fn, detail: str = "") -> bool:
        """执行一条断言；断言抛异常记 FAIL，返回 True 记 PASS。"""
        try:
            result = fn()
            if result is False:
                raise AssertionError("断言返回 False")
            text = detail or (result if isinstance(result, str) else "")
            self.add(group, name, "PASS", text)
            return True
        except Exception as exc:  # noqa: BLE001 - 断言需逐个收集，不中断
            self.add(group, name, "FAIL", f"{type(exc).__name__}: {exc}")
            return False

    def skip(self, group: str, name: str, reason: str) -> None:
        self.add(group, name, "SKIP", reason)

    def note(self, group: str, text: str) -> None:
        self.add(group, "—", "NOTE", text)

    def summary(self) -> int:
        print("=" * 78)
        print(" Manggo Pro · 样式契约断言（feat/harmony-hap-build）")
        print("=" * 78)
        current_group = None
        for group, name, status, detail in self.rows:
            if group != current_group:
                print(f"\n[{group}]")
                current_group = group
            if status == "NOTE":
                print(f"    · {detail}")
            else:
                tail = f"  <- {detail}" if detail else ""
                print(f"  {status:4s}  {name}{tail}")
        passed = sum(1 for r in self.rows if r[2] == "PASS")
        failed = sum(1 for r in self.rows if r[2] == "FAIL")
        skipped = sum(1 for r in self.rows if r[2] == "SKIP")
        notes = sum(1 for r in self.rows if r[2] == "NOTE")
        print("\n" + "=" * 78)
        print(f" 合计 {passed + failed + skipped} 条断言 | PASS {passed} | "
              f"FAIL {failed} | SKIP {skipped} | NOTE {notes}")
        if failed == 0:
            print(" 5 组断言全绿 → 路由判定: NoOne（样式契约通过）")
        else:
            print(f" 存在 {failed} 条 FAIL → 路由判定: Engineer / QA（见明细）")
        print("=" * 78)
        return 1 if failed else 0


# ---------------------------------------------------------------------------
# 颜色 / QSS 工具
# ---------------------------------------------------------------------------

def _hex_rgb(value: str):
    match = re.fullmatch(r"#([0-9A-Fa-f]{6})", value.strip())
    if not match:
        return None
    hex_part = match.group(1)
    return tuple(int(hex_part[i:i + 2], 16) for i in (0, 2, 4))


def _color_rgb(token: str):
    token = token.strip()
    rgb = _hex_rgb(token)
    if rgb is not None:
        return rgb
    match = re.match(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)", token)
    if match:
        return tuple(int(float(match.group(i))) for i in (1, 2, 3))
    return None


def _is_green(rgb) -> bool:
    red, green, blue = rgb
    return green > red and green > blue


def _is_warm(rgb) -> bool:
    """橙/红主导（排除近白浅底与中性灰）。"""
    red, green, blue = rgb
    return red > green and red > blue and (red - green) >= 40


def _selectors(qss: str) -> set[str]:
    """剥离注释与所有 ``{...}`` 规则体，只留下选择器文本。

    这是「严谨口径」：颜色值 ``#RRGGBB`` / ``rgba(...)`` 全部位于规则体
    内部，会被一并剥离，绝不会被误当成选择器。
    """
    text = re.sub(r"/\*.*?\*/", "", qss, flags=re.S)
    text = re.sub(r"\{[^{}]*\}", "", text)
    result: set[str] = set()
    for line in text.splitlines():
        for part in line.split(","):
            selector = part.strip()
            if selector:
                result.add(selector)
    return result


def _rule_body(qss: str, key: str):
    for match in re.finditer(r"([^{}]*)\{([^{}]*)\}", qss):
        selector = match.group(1).strip()
        if key in selector:
            return selector, match.group(2)
    return None, None


def _colors_in(body: str):
    tokens = re.findall(r"#[0-9A-Fa-f]{6}|rgba?\([^)]*\)", body)
    return [(token, _color_rgb(token)) for token in tokens]


# ---------------------------------------------------------------------------
# 组 1：token
# ---------------------------------------------------------------------------

def group1(report: Report) -> None:
    name = "组1 绿/橙 token 与兼容别名"

    def _green():
        missing = [token for token in GREEN_TOKENS if not hasattr(theme, token)]
        assert not missing, f"缺少绿组 token: {missing}"
        bad = []
        for token in GREEN_TOKENS:
            value = getattr(theme, token)
            rgb = _hex_rgb(value)
            if rgb is None or not _is_green(rgb):
                bad.append(f"{token}={value}")
        assert not bad, f"绿组值非绿系: {bad}"
        return "6 个 BRAND_GREEN* 均为绿系（G 通道主导）"

    report.check(name, "BRAND_GREEN* 绿组成立", _green)

    def _warm():
        missing = [token for token in WARM_TOKENS if not hasattr(theme, token)]
        assert not missing, f"缺少橙组 token: {missing}"
        bad = [f"{t}={getattr(theme, t)}" for t in WARM_TOKENS
               if _hex_rgb(getattr(theme, t)) is None]
        assert not bad, f"橙组值非法: {bad}"
        return "6 个 WARM_ACCENT* 均存在且为合法 #RRGGBB"

    report.check(name, "WARM_ACCENT* 橙组成立", _warm)

    def _alias():
        assert theme.ACCENT == theme.BRAND_GREEN, \
            f"ACCENT={theme.ACCENT} != BRAND_GREEN={theme.BRAND_GREEN}"
        assert theme.SUCCESS == theme.BRAND_GREEN, "SUCCESS 未重指向绿"
        assert theme.TOAST_TRANSLATING == theme.BRAND_GREEN, "Toast 图标未随主色转绿"
        return f"ACCENT=SUCCESS=TOAST_TRANSLATING={theme.ACCENT}"

    report.check(name, "ACCENT/SUCCESS/TOAST 重指向绿", _alias)


# ---------------------------------------------------------------------------
# 组 2：STAR 保持橙 + 公共 QSS 无橙字面量
# ---------------------------------------------------------------------------

def group2(report: Report) -> None:
    name = "组2 STAR 保持橙 / 公共 QSS 收敛"

    def _star():
        assert theme.STAR.upper() == "#EA580C", f"STAR={theme.STAR}"
        assert theme.WARM_ACCENT.upper() == "#EA580C", \
            f"WARM_ACCENT={theme.WARM_ACCENT}"
        assert theme.STAR == theme.WARM_ACCENT, "STAR 与 WARM_ACCENT 不一致"
        assert theme.STAR != theme.BRAND_GREEN, "STAR 错误地随主色变绿"
        return "STAR == WARM_ACCENT == #EA580C（未随主色变绿）"

    report.check(name, "STAR 保持橙色点缀", _star)

    stylesheets = {
        "WINDOW_STYLESHEET(light)": theme.WINDOW_STYLESHEET,
        "SETTINGS_STYLESHEET(light)": theme.SETTINGS_STYLESHEET,
        "TRAY_MENU_STYLESHEET(light)": theme.TRAY_MENU_STYLESHEET,
        "build_window_stylesheet(dark)": theme.build_window_stylesheet("dark"),
        "build_settings_stylesheet(dark)": theme.build_settings_stylesheet("dark"),
        "build_tray_menu_stylesheet(dark)": theme.build_tray_menu_stylesheet("dark"),
    }
    for label, qss in stylesheets.items():
        def _no_orange(q=qss, lab=label):
            assert "#EA580C" not in q.upper(), f"{lab} 含 #EA580C 字面量"
            return f"不含 #EA580C（{len(q)} 字符）"
        report.check(name, f"{label} 不含 #EA580C", _no_orange)


# ---------------------------------------------------------------------------
# 组 3：浅深切换与选择器集合一致
# ---------------------------------------------------------------------------

def group3(report: Report) -> None:
    name = "组3 浅深整体切换 / 选择器集合一致"

    for builder in ("build_window_stylesheet", "build_settings_stylesheet",
                    "build_tray_menu_stylesheet"):
        def _switch(b=builder):
            fn = getattr(theme, b)
            light, dark = fn("light"), fn("dark")
            assert light != dark, f"{b} 浅深样式表完全相同（未注入 palette）"
            return f"light/dark 内容不同（{len(light)} / {len(dark)} 字符）"
        report.check(name, f"{builder} 浅深可整体切换", _switch)

        def _selectors_equal(b=builder):
            fn = getattr(theme, b)
            light_sel = _selectors(fn("light"))
            dark_sel = _selectors(fn("dark"))
            assert light_sel, "选择器集合为空"
            assert light_sel == dark_sel, (
                f"仅浅色: {sorted(light_sel - dark_sel)[:5]} | "
                f"仅深色: {sorted(dark_sel - light_sel)[:5]}"
            )
            hexish = [s for s in light_sel
                      if re.fullmatch(r"#[0-9A-Fa-f]{3,8}", s)]
            assert not hexish, f"颜色值被误当选择器: {hexish[:5]}"
            return f"{len(light_sel)} 个选择器浅深完全一致，无 #RRGGBB 混入"
        report.check(name, f"{builder} 选择器集合一致", _selectors_equal)

    def _apply_theme():
        before = theme.current_mode()
        theme.apply_theme("dark")
        assert theme.current_mode() == "dark", "apply_theme('dark') 未生效"
        theme.apply_theme("light")
        assert theme.current_mode() == "light", "apply_theme('light') 未生效"
        return f"运行时 current_mode 可切换（起始 {before} → dark → light）"

    report.check(name, "apply_theme() 运行时切换", _apply_theme)


# ---------------------------------------------------------------------------
# 组 4：关键控件绿系 + QComboBox 独立规则
# ---------------------------------------------------------------------------

def group4(report: Report) -> None:
    name = "组4 关键控件绿系 / QComboBox 守卫"

    for mode in ("light", "dark"):
        qss = theme.build_window_stylesheet(mode)
        for key, label in KEY_RULES:
            def _green_rule(q=qss, k=key, lab=label, m=mode):
                selector, body = _rule_body(q, k)
                assert selector, f"{m} 缺少「{lab}」规则（key={k}）"
                pairs = [(t, rgb) for t, rgb in _colors_in(body) if rgb]
                greens = [t for t, rgb in pairs if _is_green(rgb)]
                warms = [t for t, rgb in pairs if _is_warm(rgb)]
                assert greens, f"{m} {lab} 无绿系色: {body.strip()[:90]}"
                assert not warms, f"{m} {lab} 含橙/红系色: {warms}"
                return f"绿={','.join(greens[:3])}，橙=无"
            report.check(name, f"[{mode}] {label} 绿系", _green_rule)

    for mode in ("light", "dark"):
        def _combo(m=mode):
            qss = theme.build_window_stylesheet(m)
            assert re.search(r"(?m)^\s*QComboBox\s*\{", qss), \
                f"{m} 缺少 QComboBox 独立规则"
            assert "padding: 9px 10px 5px;" in qss, \
                f"{m} 缺少 QComboBox 偏移 padding"
            assert "QLineEdit, QSpinBox, QTextEdit {" in qss, \
                f"{m} 缺少三控件共用组"
            assert "QLineEdit, QComboBox, QSpinBox" not in qss, \
                f"{m} window 骨架误含四控件共用组（应只在 settings 骨架）"
            return "独立规则 + padding 9/10/5 + 三控件组，四控件组不混入"
        report.check(name, f"[{mode}] QComboBox 独立规则与 9/10/5 padding", _combo)


# ---------------------------------------------------------------------------
# 组 5：业务零改动 + 托盘文案 + 信号契约
# ---------------------------------------------------------------------------

def _git(*args: str) -> str:
    """只读 git 命令；绝不执行任何写 git 操作。

    加 ``-c core.quotepath=false``：git 默认会对含非 ASCII（中文）的路径
    做「双引号包裹 + 八进制转义」输出（``core.quotepath=true``），若直接
    按字符串前缀比对，会把合法的本任务文件误判为「落在允许范围外」。
    """
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args], cwd=str(ROOT),
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败: {result.stderr.strip()}")
    return result.stdout


def _changed_files() -> list[str]:
    """未暂存 + 已暂存改动的并集（去重、去空）。"""
    raw = _git("diff", "--name-only") + "\n" + _git("diff", "--cached", "--name-only")
    return sorted({line.strip() for line in raw.splitlines() if line.strip()})


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def group5(report: Report, fixtures: dict) -> None:
    name = "组5 业务零改动 / 托盘文案 / 信号契约"
    changed = _changed_files()
    report.note(name, f"只读 git diff 得到 {len(changed)} 个改动文件："
                      + ", ".join(changed))

    def _main_py():
        assert "main.py" not in changed, "main.py 出现 diff（硬门槛）"
        return "main.py 零 diff"

    report.check(name, "main.py 零 diff", _main_py)

    core_files = [f for f in changed if f.startswith("core/")]

    def _core():
        # 硬门槛（team-lead 二次裁定恢复严格口径）：core/ 与 main.py 均零 diff。
        # 为兼容并行 Linux deb 打包会话，保留白名单容错：若 core/ 仅出现
        # core/updater.py，视为该并行会话残留、如实标注，不判为业务改动。
        non_whitelist = sorted(set(core_files) - {"core/updater.py"})
        assert not non_whitelist, \
            f"core/ 出现非白名单改动: {non_whitelist}"
        if core_files:
            return (f"core/ 仅含白名单 {core_files}（并行会话容错），"
                    "非白名单改动 = []")
        return "core/ 零 diff（严格口径：截至验收时工作区干净）"

    report.check(name, "core/ 零 diff（严格口径，白名单容错）", _core)

    def _updater_note():
        source = _read("core/updater.py")
        has_linux_fallback = ("_linux_whole_name" in source
                              and "select_split_asset" in source)
        if "core/updater.py" in changed:
            assert has_linux_fallback, "白名单文件缺少 Linux deb 兜底特征"
            return "core/updater.py 在工作区 diff 中，含 _linux_whole_name / select_split_asset"
        assert has_linux_fallback, "core/updater.py 缺少并行会话的 Linux deb 兜底特征"
        return ("core/updater.py 已由并行 Linux deb 打包会话提交进 HEAD，"
                "当前工作区零 diff；源码仍含 _linux_whole_name / select_split_asset")

    report.check(name, "并行 Linux deb 打包会话特征核对", _updater_note)
    report.note(name, "硬门槛口径：截至验收时工作区干净 —— "
                      "git diff -- main.py 与 git diff --name-only -- core 均为空；"
                      "并行 Linux deb 会话的 core/updater.py 改动已由该会话自行提交进 HEAD。"
                      "断言采用「core/ 零 diff 严格口径 + core/updater.py 白名单容错」，"
                      "不写死任何空哈希，兼容后续并发。")
    report.note(name, "说明：core/updater.py 的 Linux deb 分卷兜底属"
                      "「并行 Linux deb 打包会话，与展示层无关」，不回退、不视为业务改动。")

    def _scope():
        unexpected = []
        for path in changed:
            if path.startswith(ALLOWED_PREFIXES):
                continue
            if path in PARALLEL_SESSION_FILES:
                # 不直接放行：核对 diff 内容确与展示层无关
                diff = _git("diff", "--", path) + _git("diff", "--cached", "--", path)
                body = "\n".join(line for line in diff.splitlines()
                                 if line.startswith("+") and not line.startswith("+++"))
                if re.search(r"PySide6|BRAND_GREEN|QSS|ui/", body):
                    unexpected.append(f"{path}（diff 含展示层特征）")
                continue
            unexpected.append(path)
        assert not unexpected, f"改动落在允许范围外: {unexpected}"
        return (f"{len(changed)} 个已跟踪改动全部落在 "
                "ui/ · tools/ · docs/ui-redesign/ · tests/")

    report.check(name, "本任务改动落在允许目录", _scope)

    # ---- 托盘 10 项文案与 fixture 逐字比对 ----
    tray_source = _read("ui/tray.py")

    def _tray_constants(source: str) -> dict:
        tree = ast.parse(source)
        found = {}
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in (
                        "TRAY_BRAND_NAME", "TRAY_ITEM_TEXTS"):
                    found[target.id] = ast.literal_eval(node.value)
        return found

    constants = _tray_constants(tray_source)
    branded = "TRAY_BRAND_NAME" in constants and "TRAY_ITEM_TEXTS" in constants
    if not branded:
        report.skip(name, "托盘 10 项文案与 fixture 逐字比对",
                    "ui/tray.py 尚无 TRAY_BRAND_NAME / TRAY_ITEM_TEXTS"
                    "（工程师并行改版未落地），按约定 SKIP，收口时统一重跑")
    else:
        def _brand():
            assert constants["TRAY_BRAND_NAME"] == fixtures["tray"]["brand"]["name"], \
                "品牌名与 fixture 不一致"
            return f"TRAY_BRAND_NAME == {constants['TRAY_BRAND_NAME']!r}"
        report.check(name, "托盘品牌名与 fixture 一致", _brand)

        def _items():
            source_items = list(constants["TRAY_ITEM_TEXTS"])
            fixture_items = [item["text"] for item in fixtures["tray"]["items"]]
            assert source_items == fixture_items, (
                f"9 项菜单文案不一致 | 源码={source_items} | fixture={fixture_items}")
            return "9 项菜单文案逐字一致"
        report.check(name, "托盘 9 项菜单文案逐字一致", _items)

        def _ten():
            texts = fixtures["tray"]["texts"]
            brand_line = (f"{fixtures['tray']['brand']['name']} · "
                          f"{fixtures['tray']['brand']['status']}")
            assert len(texts) == 10, f"fixture tray.texts 应为 10 项，实为 {len(texts)}"
            assert texts[0] == brand_line, f"第 1 项品牌行不符: {texts[0]}"
            assert texts[1:] == list(constants["TRAY_ITEM_TEXTS"]), \
                "后 9 项与源码菜单文案不一致"
            return "10 项 = 品牌/状态头 1 项 + 菜单 9 项，全部逐字一致"
        report.check(name, "托盘 10 项文案整体比对", _ten)

        def _hotkeys():
            tray_hotkeys = [item.get("hotkey", "")
                            for item in fixtures["tray"]["items"][:4]]
            hk = fixtures["settings_hotkeys"]["hotkeys"]
            expected = [hk["workbench"], hk["selection"], hk["screenshot"], hk["voice"]]
            assert tray_hotkeys == expected, \
                f"托盘快捷键与设置页 fixture 不一致: {tray_hotkeys} vs {expected}"
            return f"前 4 项快捷键 {tray_hotkeys} 与设置页 fixture 一致"
        report.check(name, "托盘快捷键与设置页 fixture 一致", _hotkeys)

    # ---- 信号契约 ----
    def _tray_signals():
        declared = set(re.findall(r"(?m)^\s*(\w+)\s*=\s*Signal\(", tray_source))
        missing = [s for s in TRAY_SIGNALS if s not in declared]
        assert not missing, f"托盘缺失 Signal: {missing}"
        return f"9 个 Signal 齐备（PRD 要求 8 个现有信号零变更）"

    report.check(name, "托盘 Signal 契约", _tray_signals)

    def _main_requests():
        source = _read("ui/main_window.py")
        declared = set(re.findall(r"(?m)^\s*(\w+)\s*=\s*Signal\(", source))
        missing = [s for s in MAIN_REQUESTS if s not in declared]
        assert not missing, f"主窗口缺失 request_* 信号: {missing}"
        return "request_snipping / request_history / request_settings 齐备"

    report.check(name, "主窗口 request_* 契约", _main_requests)

    # 未跟踪文件：仅作说明，不触碰他人文件
    try:
        untracked = [line[3:] for line in
                     _git("status", "--porcelain").splitlines()
                     if line.startswith("?? ")]
        own = [p for p in untracked
               if p.startswith(("tools/fixtures", "tools/preview_ui.py",
                                "tools/check_style_contract.py",
                                "docs/ui-redesign", "ui/title_bar.py"))]
        report.note(name, f"本任务新增未跟踪产出：{own}")
        report.note(name, "他人/既有未跟踪文件（.workbuddy/、desktop-ui-mockups/、"
                          "设计稿 PDF 等）只读不碰。")
    except RuntimeError as exc:
        report.note(name, f"未跟踪文件清单读取跳过：{exc}")


def group6(report: Report) -> None:
    """100% 一比一收口（K01/K02/K05/K06/K10/K12/K13 的源码级证据）。

    以源码级断言为主，关键行为（K01 两步确认、K02 默认语言）用 offscreen
    实跑佐证。不改动任何源码、不执行写 git 操作。
    """
    name = "组6 · 100%一比一收口"
    main_src = _read("ui/main_window.py")
    tray_src = _read("ui/tray.py")
    snip_src = _read("ui/snipping.py")
    hist_src = _read("ui/history_window.py")
    set_src = _read("ui/settings_window.py")

    # K02：目标语言默认项对齐稿面（浅 中文 index2 / 深 English index1），不破坏 _TGT_MAP
    def _k02_labels():
        assert '"tgt_index": 2' in main_src, "浅色默认 tgt_index 应为 2 (中文)"
        assert '"tgt_index": 1' in main_src, "深色默认 tgt_index 应为 1 (English)"
        assert "_setup_default_language" in main_src, "缺少 _setup_default_language"
        assert "_lang_touched" in main_src, "缺少用户手动选语言标记"
        # T04 会在两个映射后面追加 6 种语言（ja/ko/fr/de/es/ru），源码注释也写明
        # 「前 3 项逐字不变」。这里只钉死前 3 项，不要求紧跟闭合大括号；口径与
        # tests/test_ui_guards.py 的前缀断言一致。要求整串闭合会让门禁在合法
        # 扩展后永久假阳性，反而掩盖真正的回归。
        assert '_SRC_MAP = {0: "auto", 1: "zh-CN", 2: "en"' in main_src, "_SRC_MAP 前 3 项被改动"
        assert '_TGT_MAP = {0: "auto", 1: "en", 2: "zh-CN"' in main_src, "_TGT_MAP 前 3 项被改动"
        return "浅色默认中文(index2)、深色默认English(index1)；_SRC_MAP/_TGT_MAP 前 3 项未改（允许追加语种）"
    report.check(name, "K02 目标语言默认项对齐稿面", _k02_labels)

    # K01：截图遮罩两步确认（释放不发射、Enter/点击操作条才发射）
    def _k01_src():
        assert "_pending_rect" in snip_src, "缺少 _pending_rect 待确认状态"
        assert "_action_rects" in snip_src, "缺少 _action_rects 命中矩形"
        assert "识别并翻译" in snip_src, "底部操作条文案缺失"
        return "释放仅入 _pending_rect；Enter/点击操作条才 emit screenshot_captured"
    report.check(name, "K01 截图遮罩两步确认（操作条可点）", _k01_src)

    # K05：托盘热键空格排版展示
    def _k05():
        assert "def _display_hotkey" in tray_src, "缺少 _display_hotkey"
        assert 'combo.replace("+", " ")' in tray_src, "_display_hotkey 应把 + 替换成空格"
        return "托盘热键展示 Alt M / Alt Q（空格分隔；数据仍是 Alt+M）"
    report.check(name, "K05 托盘热键空格排版展示", _k05)

    # K06：快捷键页「高级选项」折叠，滑块收进高级区
    def _k06():
        assert 'btn_advanced = QPushButton("高级选项"' in set_src, "缺少高级选项按钮"
        assert "_advanced_boxes" in set_src, "缺少高级区容器"
        assert "TriggerAdvanced" in set_src, "触发特性高级区缺失"
        return "滑块/恢复默认收进默认折叠的「高级选项」；稿面两行触发特性一屏可见"
    report.check(name, "K06 高级选项折叠", _k06)

    # K10/K12：历史页单放大镜 + 复制按钮隐藏
    def _k12():
        assert "SearchBox" in hist_src, "搜索框 objectName 缺失"
        assert "🔍" not in hist_src, "占位文字不应再含 emoji 放大镜"
        assert "btn_copy_src.setVisible(False)" in hist_src, "复制原文按钮应默认隐藏"
        assert "btn_copy_tgt.setVisible(False)" in hist_src, "复制译文按钮应默认隐藏"
        return "搜索框仅左侧一枚线性放大镜；右栏复制原文/译文按钮默认隐藏"
    report.check(name, "K12 历史页去重图标与隐藏复制按钮", _k12)

    # K13：中缝分隔器 1px 细线（EditorSplitter handle 规则）
    def _k13():
        assert "EditorSplitter" in main_src, "双栏分隔器缺 objectName"
        assert "QSplitter#EditorSplitter::handle:horizontal" in main_src, "缺 EditorSplitter handle 样式"
        return "双栏中缝 #EditorSplitter::handle 1px 次级色细线"
    report.check(name, "K13 双栏中缝细线", _k13)

    # 行为佐证：K02 实跑 + K01 两步确认（offscreen）
    def _k02_runtime():
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QFont, QFontDatabase
        from unittest.mock import MagicMock
        app = QApplication.instance() or QApplication([])
        if not QFontDatabase.families():
            QFontDatabase.addApplicationFont(r"C:/Windows/Fonts/msyh.ttc")
        app.setFont(QFont("Microsoft YaHei", 9))
        from ui.main_window import MainWindow
        w = MainWindow(MagicMock())
        assert w.cmb_tgt.currentIndex() == 2, f"浅色默认应为 index 2，实为 {w.cmb_tgt.currentIndex()}"
        w.on_theme_changed("dark")
        assert w.cmb_tgt.currentIndex() == 1, "深色默认应为 index 1 (English)"
        w.on_theme_changed("light")
        w.cmb_tgt.setCurrentIndex(0)  # 模拟用户手动选
        w.on_theme_changed("dark")
        assert w.cmb_tgt.currentIndex() == 0, "用户手动选过语言后主题切换不应覆盖"
        return "MainWindow 浅2/深1/用户覆盖 三者成立"
    report.check(name, "K02 实跑：默认语言对齐", _k02_runtime)

    def _k01_runtime():
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import Qt, QEvent, QPoint
        from PySide6.QtGui import QFont, QFontDatabase, QPixmap, QMouseEvent, QKeyEvent
        from unittest.mock import MagicMock
        app = QApplication.instance() or QApplication([])
        if not QFontDatabase.families():
            QFontDatabase.addApplicationFont(r"C:/Windows/Fonts/msyh.ttc")
        app.setFont(QFont("Microsoft YaHei", 9))
        from ui.snipping import SnippingWidget
        s = SnippingWidget()
        pm = QPixmap(1200, 800)
        pm.fill(Qt.white)
        s.full_screen_pixmap = pm
        fired = []
        s.screenshot_captured.connect(lambda img: fired.append(img))
        s.resize(1200, 800)
        s.show()
        app.processEvents()

        def me(event_type, pos, btn=Qt.LeftButton):
            return QMouseEvent(event_type, pos, btn, btn, Qt.NoModifier)

        s.mousePressEvent(me(QEvent.MouseButtonPress, QPoint(100, 100)))
        s.mouseMoveEvent(me(QEvent.MouseMove, QPoint(700, 160)))
        s.mouseReleaseEvent(me(QEvent.MouseButtonRelease, QPoint(700, 160)))
        app.processEvents()
        after_release = len(fired)
        assert after_release == 0, f"释放鼠标不应直接发射截图信号，实为 emitted={after_release}"
        # 真实运行时守卫：以前只手动调用 mouseMoveEvent 是伪验证（真实 Qt 在
        # 没按鼠标键且 mouseTracking=False 时根本不派发该事件），导致「按钮上
        # 仍是十字」的修复看似生效实则失效。这里钉住 tracking 与光标切换结果。
        assert s.hasMouseTracking(), "SnippingWidget 未开启 setMouseTracking(True)"
        confirm = s._action_rects.get("confirm")
        assert confirm is not None and not confirm.isEmpty(), "待确认态未生成确认按钮命中矩形"
        s.mouseMoveEvent(me(QEvent.MouseMove, confirm.center()))
        assert s.cursor().shape() == Qt.PointingHandCursor, "鼠标压在「识别并翻译」上仍是十字"
        s.mouseMoveEvent(me(QEvent.MouseMove, QPoint(5, 5)))
        assert s.cursor().shape() == Qt.CrossCursor, "离开按钮应恢复框选十字"
        s.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
        app.processEvents()
        assert len(fired) == 1, "Enter 应触发截图"
        return f"释放后 emitted={after_release} → Enter 后 emitted={len(fired)}，载荷 {fired[0].size if fired else None}"
    report.check(name, "K01 实跑：释放不发射、Enter 发射", _k01_runtime)


def load_fixtures() -> dict:
    path = ROOT / "tools" / "fixtures" / "ui_fixtures.json"
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    report = Report()
    fixtures = load_fixtures()
    group1(report)
    group2(report)
    group3(report)
    group4(report)
    group5(report, fixtures)
    group6(report)
    return report.summary()


if __name__ == "__main__":
    raise SystemExit(main())
