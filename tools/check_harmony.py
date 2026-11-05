#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
HarmonyOS ArkTS 工程全量静态验收脚本（Manggo Pro / mobile/harmony）。

用途：
本机没有 DevEco / HarmonyOS SDK，无法真编译 HAP。本脚本把「能被静态证明的契约」
全部断言掉，最后 FAIL=0 才算通过。逐项打印 PASS/FAIL + 说明，最后打印
FAIL=n  WARN=n，有 FAIL 时 sys.exit(1)。

设计约束：
- 只用标准库（json / re / sys / pathlib）；json5 未安装，自写轻量 JSON5 预处理。
- 仓库根目录由 Path(__file__).resolve().parents[1] 推导，不硬编码绝对路径。
- 只读、不写、不改任何源码 / 文档 / 配置；文件缺失一律给清晰结论，绝不抛异常崩溃。
- 代码尚未全部落盘时首次运行必然大量 FAIL —— 这是基线，如实打印即可，
  不要为了让它通过而改源码或放宽断言。

用法：
    python tools/check_harmony.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# 仓库根目录：tools/check_harmony.py 的上一级。
REPO_ROOT = Path(__file__).resolve().parents[1]
HARMONY = REPO_ROOT / "mobile" / "harmony"
ETS = HARMONY / "entry" / "src" / "main" / "ets"
PAGES = ETS / "pages"
DOCS = REPO_ROOT / "docs"


# ---------------------------------------------------------------------------
# 结果收集：逐项 PASS / FAIL / WARN / INFO，最后统一汇总
# ---------------------------------------------------------------------------
class Report:
    def __init__(self):
        self.items: list[tuple[str, str, str]] = []  # (级别, 名称, 详情)

    def add(self, level: str, name: str, detail: str = ""):
        self.items.append((level, name, detail))
        line = f"  {level}: {name}"
        if detail:
            line += f" — {_short(detail)}"
        print(line)

    def check(self, ok: bool, name: str, detail: str = "") -> bool:
        self.add("PASS" if ok else "FAIL", name, detail)
        return ok

    def warn(self, name: str, detail: str = ""):
        self.add("WARN", name, detail)

    def info(self, name: str, detail: str = ""):
        self.add("INFO", name, detail)

    @property
    def failed(self) -> int:
        return sum(1 for lv, _, _ in self.items if lv == "FAIL")

    @property
    def warned(self) -> int:
        return sum(1 for lv, _, _ in self.items if lv == "WARN")

    @property
    def passed(self) -> int:
        return sum(1 for lv, _, _ in self.items if lv == "PASS")

    @property
    def infos(self) -> int:
        return sum(1 for lv, _, _ in self.items if lv == "INFO")

    @property
    def total(self) -> int:
        return len(self.items)


def _short(s: str, limit: int = 240) -> str:
    s = str(s).replace("\n", " ").replace("\r", " ").strip()
    return s if len(s) <= limit else s[:limit] + "…"


# ---------------------------------------------------------------------------
# 轻量 JSON5 预处理 -> 合法 JSON
#  - 去 // 与 /* */ 注释（逐字符状态机，字符串里的 http:// 不会被误伤）
#  - 单引号字符串统一成双引号字符串
#  - 未加引号的对象键补双引号
#  - 去尾逗号（字符串感知）
# ---------------------------------------------------------------------------
def json5_to_json(text: str) -> str:
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]

        # ---- 字符串（双引号 / 单引号），整个吞掉，注释判断天然在字符串外 ----
        if c == '"' or c == "'":
            quote = c
            i += 1
            buf = ['"']
            while i < n:
                ch = text[i]
                if ch == "\\":
                    if i + 1 >= n:                       # 孤立末尾反斜杠
                        buf.append("\\\\")
                        i += 1
                        continue
                    nxt = text[i + 1]
                    if nxt == quote:                     # \' / \" -> 字面引号
                        buf.append(nxt)
                    elif quote == '"' and nxt == "'":    # 双引号串里的 \' 非法，降级为 '
                        buf.append("'")
                    else:
                        buf.append("\\")
                        buf.append(nxt)
                    i += 2
                    continue
                if ch == quote:
                    i += 1
                    break
                if ch == '"':                            # 单引号串里未转义的 " 必须转义
                    buf.append('\\"')
                    i += 1
                    continue
                if ch in ("\n", "\r"):                   # 裸换行，JSON 不允许
                    buf.append("\\n" if ch == "\n" else "\\r")
                    i += 1
                    continue
                buf.append(ch)
                i += 1
            buf.append('"')
            out.append("".join(buf))
            continue

        # ---- 行注释 / 块注释（仅字符串外）----
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i = min(i + 2, n)
            continue

        # ---- 未加引号的键：标识符 + 可选空白 + 冒号 ----
        if c.isalpha() or c in ("_", "$"):
            j = i
            while j < n and (text[j].isalnum() or text[j] in "_-$"):
                j += 1
            word = text[i:j]
            k = j
            while k < n and text[k] in " \t\r\n":
                k += 1
            out.append('"' + word + '"' if (k < n and text[k] == ":") else word)
            i = j
            continue

        out.append(c)
        i += 1
    s1 = "".join(out)

    # ---- 第二遍：字符串感知地删尾逗号 ----
    out2: list[str] = []
    i, n = 0, len(s1)
    while i < n:
        c = s1[i]
        if c == '"':
            j = i + 1
            while j < n:
                if s1[j] == "\\":
                    j += 2
                    continue
                if s1[j] == '"':
                    j += 1
                    break
                j += 1
            out2.append(s1[i:j])
            i = j
            continue
        if c == ",":
            k = i + 1
            while k < n and s1[k] in " \t\r\n":
                k += 1
            if k < n and s1[k] in "}]":                  # 尾逗号，丢弃
                i += 1
                continue
            out2.append(c)
            i += 1
            continue
        out2.append(c)
        i += 1
    return "".join(out2)


def load_json5(rel) -> tuple[dict | None, str]:
    """返回 (解析出的 dict, 错误说明)。任何异常都转成说明，不向外抛。"""
    p = rel if isinstance(rel, Path) else REPO_ROOT / str(rel)
    if not p.is_file():
        return None, "文件不存在"
    try:
        raw = p.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        return None, f"读取失败: {exc}"
    try:
        data = json.loads(json5_to_json(raw))
    except (ValueError, TypeError) as exc:
        return None, f"JSON5 解析失败: {exc}"
    if not isinstance(data, dict):
        return None, "解析结果不是对象(dict)"
    return data, ""


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------
def read_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8-sig", errors="replace")
    except (OSError, UnicodeError):
        return ""


def rp(p: Path, base: Path = REPO_ROOT) -> str:
    try:
        return p.relative_to(base).as_posix()
    except ValueError:
        return p.as_posix()


def list_ets(d: Path) -> list[Path]:
    return sorted(d.rglob("*.ets")) if d.is_dir() else []


def all_ets() -> list[Path]:
    return sorted(ETS.rglob("*.ets")) if ETS.is_dir() else []


IMPORT_FROM_RE = re.compile(r"\bfrom\s*['\"]([^'\"]+)['\"]")
IMPORT_BARE_RE = re.compile(r"^\s*import\s*['\"]([^'\"]+)['\"]", re.M)


def import_specs(text: str) -> list[tuple[str, int]]:
    """返回 [(模块名, 行号)]，覆盖 `from 'x'` 与副作用 `import 'x'`。"""
    specs: list[tuple[str, int]] = []
    for m in IMPORT_FROM_RE.finditer(text):
        specs.append((m.group(1), text.count("\n", 0, m.start()) + 1))
    for m in IMPORT_BARE_RE.finditer(text):
        specs.append((m.group(1), text.count("\n", 0, m.start()) + 1))
    return specs


TEXT_SUFFIXES = {
    ".md", ".markdown", ".rst", ".adoc", ".txt", ".text",
    ".html", ".htm", ".json", ".json5", ".yaml", ".yml", ".toml",
    ".ini", ".cfg", ".conf", ".properties", ".env", ".example",
    ".ts", ".ets", ".js", ".jsx", ".tsx", ".mjs", ".cjs", ".vue",
    ".dart", ".py", ".ps1", ".sh", ".bash", ".cmd", ".bat",
    ".gradle", ".kts", ".java", ".kt", ".swift", ".m", ".mm",
    ".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".cs", ".go", ".rs",
    ".rb", ".php", ".xml", ".plist", ".cmake", ".sql", ".proto",
    ".css", ".scss", ".less",
}
BASE_EXCLUDES = (
    ".workbuddy/memory", "mobile-ui-mockups", "node_modules",
    ".git/", "__pycache__", ".dart_tool", ".idea",
)


def walk_text_files(excludes: tuple[str, ...]) -> list[tuple[Path, str]]:
    """遍历仓库内可读文本文件，按相对路径排序；跳过二进制 / 大文件 / 排除目录。"""
    found: list[tuple[Path, str]] = []
    for p in REPO_ROOT.rglob("*"):
        try:
            if not p.is_file():
                continue
        except OSError:
            continue
        rel = rp(p)
        # 验收脚本自身必然含有被检查的关键字字面量（规则定义、注释示例），
        # 必须排除，否则 D33/D34/D35 会永远命中自己而自相矛盾。
        if rel == "tools/check_harmony.py":
            continue
        if any(x in rel for x in excludes):
            continue
        if p.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            if p.stat().st_size > 512 * 1024:
                continue
        except OSError:
            continue
        found.append((p, rel))
    return sorted(found, key=lambda x: x[1])


def md_files(excludes: tuple[str, ...]) -> list[tuple[Path, str]]:
    return [(p, rel) for p, rel in walk_text_files(excludes)
            if p.suffix.lower() in (".md", ".markdown")]


# ===========================================================================
# A. 工程配置可解析 / 无悬空引用
# ===========================================================================
A1_FILES = [
    ("mobile/harmony/AppScope/app.json5", True),
    ("mobile/harmony/build-profile.json5", True),
    ("mobile/harmony/oh-package.json5", True),
    ("mobile/harmony/hvigor/hvigor-config.json5", False),   # 若存在
    ("mobile/harmony/entry/build-profile.json5", True),
    ("mobile/harmony/entry/oh-package.json5", True),
    ("mobile/harmony/entry/src/main/module.json5", True),
    # lock 骨架是「依赖闭合」的一环，工程里已落盘，按必检处理；
    # 仓库根不存在同名 lock，不要再留一个可选分支产生误导性的 INFO。
    ("mobile/harmony/oh-package-lock.json5", True),
]

A7_REF_RE = re.compile(r"\$(media|string):([A-Za-z0-9_]+)")


def group_a(r: Report) -> None:
    # --- A1：JSON5 可解析成 dict ---
    for rel, required in A1_FILES:
        data, err = load_json5(rel)
        if data is not None:
            r.check(True, f"A1 JSON5 可解析 · {rel}", "dict 解析成功")
        elif not required and err == "文件不存在":
            r.info(f"A1 JSON5 可解析（可选）· {rel}", "文件不存在，跳过")
        else:
            r.check(False, f"A1 JSON5 可解析 · {rel}", err)

    # --- A2：build-profile 的 signingConfig 引用不悬空 ---
    bp, bp_err = load_json5("mobile/harmony/build-profile.json5")
    if bp is None:
        r.check(False, "A2-1 signingConfigs=[] 时 products 不含 signingConfig 字段", bp_err)
        r.check(False, "A2-2 products[].signingConfig 均能解析到 signingConfigs[].name", bp_err)
    else:
        app = bp.get("app") if isinstance(bp.get("app"), dict) else {}
        scs = app.get("signingConfigs") if isinstance(app.get("signingConfigs"), list) else []
        names = {x.get("name") for x in scs
                 if isinstance(x, dict) and isinstance(x.get("name"), str)}
        products = app.get("products") if isinstance(app.get("products"), list) else []
        with_field = [p for p in products
                      if isinstance(p, dict) and "signingConfig" in p]
        refs = [p.get("signingConfig") for p in with_field]

        if not names:
            bad = [f"{i}:{p.get('signingConfig')!r}" for i, p in enumerate(with_field)]
            r.check(not bad,
                    "A2-1 signingConfigs=[] 时 products 不含 signingConfig 字段（悬空引用）",
                    ("悬空字段 " + ", ".join(bad)) if bad
                    else "signingConfigs 为空且无悬空字段")
        else:
            r.info("A2-1 signingConfigs=[] 时 products 不含 signingConfig 字段",
                   f"signingConfigs 非空（{sorted(names)}），此约束不适用")
        bad_refs = [str(v) for v in refs if v not in names]
        r.check(not bad_refs,
                "A2-2 products[].signingConfig 均能解析到 signingConfigs[].name",
                ("无法解析 " + ", ".join(bad_refs)) if bad_refs
                else (f"共 {len(refs)} 处引用，均可解析" if refs else "无引用"))

    # --- A3：一体化工程（modelVersion 模式）的 hvigor 依赖声明 ---
    # 起因（2026-11-05 自备 Linux 主机实测）：@ohos/hvigor-ohos-plugin 只发布在 npm 源
    # （repo.harmonyos.com/npm），ohpm 源上不存在；而 ohpm install 会把 oh-package.json5 的
    # devDependencies 也当 ohpm 包去 repo.harmonyos.com/ohpm 解析，于是
    #   ohpm ERROR: NOTFOUND package '@ohos/hvigor-ohos-plugin@5.0.0' ...
    # 构建在 [6/9] 直接中断。一体化工程改用 modelVersion，插件由 hvigor 自带，两处都不许声明。
    pkg, pkg_err = load_json5("mobile/harmony/oh-package.json5")
    hvc, hvc_err = load_json5("mobile/harmony/hvigor/hvigor-config.json5")
    pkg = pkg if isinstance(pkg, dict) else {}
    hvc = hvc if isinstance(hvc, dict) else {}

    root_model = pkg.get("modelVersion")
    hv_model = hvc.get("modelVersion")
    root_ok = isinstance(root_model, str) and root_model.strip() != ""
    hv_ok = isinstance(hv_model, str) and hv_model.strip() != ""

    r.check(root_ok, "A3-1 工程级 oh-package.json5 声明 modelVersion",
            f"modelVersion={root_model!r}" if root_ok
            else (pkg_err or "缺失 / 非字符串 / 空值"))
    r.check(hv_ok, "A3-2 hvigor/hvigor-config.json5 声明 modelVersion",
            f"modelVersion={hv_model!r}" if hv_ok
            else (hvc_err or "缺失 / 非字符串 / 空值"))
    same = root_ok and hv_ok and root_model.strip() == hv_model.strip()
    r.check(same, "A3-3 两处 modelVersion 一致",
            (f"均为 {root_model!r}" if same else f"{root_model!r} != {hv_model!r}"))

    def _forbidden(data: dict, field: str) -> str:
        """返回该字段里违规声明的键名（空串表示合规）。"""
        block = data.get(field)
        if not isinstance(block, dict):
            return ""
        return ", ".join(sorted(str(k) for k in block if "hvigor" in str(k)))

    bad_dev = _forbidden(pkg, "devDependencies")
    r.check(not bad_dev,
            "A3-4 oh-package.json5 的 devDependencies 不声明 hvigor 插件（ohpm 源没有它）",
            f"违规键: {bad_dev}" if bad_dev
            else "未声明 hvigor 相关依赖（插件由 hvigor 自带）")
    bad_hv = _forbidden(hvc, "dependencies")
    r.check(not bad_hv,
            "A3-5 hvigor-config.json5 的 dependencies 不声明 hvigor 插件（一体化工程）",
            f"违规键: {bad_hv}" if bad_hv
            else "dependencies 为空（modelVersion 模式下插件随 hvigor 提供）")

    # modelVersion 必须与被编译的 SDK 同代，否则 hvigor 会以「工程模型版本与工具链不匹配」失败。
    # compileSdkVersion 允许缺省（华为口径：缺省即用配套 SDK），缺省时本条只作 INFO。
    compile_sdk = ""
    if isinstance(bp, dict):
        _app = bp.get("app") if isinstance(bp.get("app"), dict) else {}
        _prods = _app.get("products") if isinstance(_app.get("products"), list) else []
        for _p in _prods:
            if isinstance(_p, dict) and isinstance(_p.get("compileSdkVersion"), str):
                compile_sdk = _p["compileSdkVersion"].strip()
                break
    if not compile_sdk:
        r.info("A3-6 compileSdkVersion 与 modelVersion 同代",
               "未显式声明 compileSdkVersion（hvigor 默认用配套 SDK），按华为口径允许")
    else:
        platform = compile_sdk.split("(", 1)[0].strip()
        aligned = root_ok and platform == root_model.strip()
        r.check(aligned,
                "A3-6 compileSdkVersion 与 modelVersion 同代",
                f"compileSdkVersion={compile_sdk!r} / modelVersion={root_model!r}")

    # --- A4：仓库不许手写伪造的 hvigor wrapper ---
    wrappers = [
        "mobile/harmony/hvigorw",
        "mobile/harmony/hvigorw.bat",
        "mobile/harmony/hvigor/hvigor-wrapper.js",
    ]
    for rel in wrappers:
        p = REPO_ROOT / rel
        r.check(not p.exists(), f"A4 无伪造 hvigor wrapper · {rel}",
                "由 DevEco 首次打开生成，仓库不得手写" if not p.exists()
                else "仓库中存在手写 wrapper 文件")

    # --- A5：仓库不许出现签名私钥材料 ---
    secrets = sorted(
        rp(p) for p in HARMONY.rglob("*")
        if p.is_file() and p.suffix.lower() in (".p12", ".cer", ".p7b")
    ) if HARMONY.is_dir() else []
    r.check(not secrets, "A5 mobile/harmony/** 下无 *.p12 / *.cer / *.p7b 签名私钥",
            ("命中 " + ", ".join(secrets)) if secrets else "扫描无命中")

    # --- A6：BUILD.md 存在且说明「CI 自动出包 + 本地 DevEco」双轨 ---
    build_md = HARMONY / "BUILD.md"
    btext = read_text(build_md)
    low = btext.lower()
    kws = ["deveco", "signing configs", "build hap"]
    missing = [k for k in kws if k not in low]
    r.check(build_md.is_file() and not missing,
            "A6-1 BUILD.md 存在且含 DevEco / Signing Configs / Build Hap",
            ("文件不存在" if not build_md.is_file() else
             ("缺少关键字 " + ", ".join(missing) if missing else "三个关键字齐全")))
    # 正向契约：BUILD.md 必须同时讲清 CI 出包（GitHub Actions / workflow_dispatch
    # 触发 / signingConfigs 注入）与本地 DevEco 两条路径。
    # 旧口径的否定式断言已废弃，且不得残留过期的否定表述。
    dual_kws = ["github actions", "workflow_dispatch", "signingconfigs", "deveco", "build hap"]
    dual_missing = [k for k in dual_kws if k not in low]
    stale_neg = [k for k in ("不提供 ci", "不纳入 ci", "不走 ci", "不在 ci 出包")
                 if k in low]
    dual_ok = build_md.is_file() and not dual_missing and not stale_neg
    r.check(dual_ok,
            "A6-2 BUILD.md 同时说明 CI 自动出包与本地 DevEco 双轨（GitHub Actions / workflow_dispatch / signingConfigs）",
            ("文件不存在" if not build_md.is_file() else
             ("缺关键字 " + ", ".join(dual_missing) if dual_missing else
              ("仍残留过期否定口径 " + ", ".join(stale_neg) if stale_neg else
               "CI 与本地 DevEco 双轨关键字齐全，且无过期『不提供 CI』表述"))))

    # --- A7：$media / $string 资源引用不悬空 ---
    refs_media: set[str] = set()
    refs_string: set[str] = set()
    for rel in ("mobile/harmony/AppScope/app.json5",
                "mobile/harmony/entry/src/main/module.json5"):
        raw = read_text(REPO_ROOT / rel)
        for kind, name in A7_REF_RE.findall(raw):
            (refs_media if kind == "media" else refs_string).add(name)

    media_stems: set[str] = set()
    if HARMONY.is_dir():
        for d in HARMONY.rglob("media"):
            if d.is_dir() and "resources" in d.parts:
                for f in d.iterdir():
                    if f.is_file():
                        media_stems.add(f.stem)

    string_names: set[str] = set()
    if HARMONY.is_dir():
        for f in HARMONY.rglob("string.json"):
            if f.is_file() and "resources" in f.parts and "element" in f.parts:
                data, _ = load_json5(f)
                if data and isinstance(data.get("string"), list):
                    for item in data["string"]:
                        if isinstance(item, dict) and isinstance(item.get("name"), str):
                            string_names.add(item["name"])

    if not refs_media and not refs_string:
        r.info("A7 资源引用不悬空", "app.json5 / module.json5 未扫描到 $media / $string 引用")
    for name in sorted(refs_media):
        r.check(name in media_stems, f"A7 $media:{name} 资源文件存在",
                (f"找到 {name}.*" if name in media_stems
                 else f"在 AppScope/entry 的 resources/**/media/ 下均缺 {name}.*"))
    for name in sorted(refs_string):
        r.check(name in string_names, f"A7 $string:{name} 已在 string.json 定义",
                (f"name={name} 已定义" if name in string_names else "所有 string.json 中均无此 name"))


# ===========================================================================
# B. 分层架构 / import 纪律
# ===========================================================================
def _kit_hits(files: list[Path], pred) -> list[str]:
    hits: list[str] = []
    for f in files:
        for spec, ln in import_specs(read_text(f)):
            if pred(spec):
                hits.append(f"{rp(f, ETS)}:{ln} {spec}")
    return hits


def group_b(r: Report) -> None:
    common = list_ets(ETS / "common")
    pages = list_ets(PAGES)
    everything = all_ets()

    # --- B8：common 纯数据层零 @kit. / @ohos. import ---
    if not common:
        r.warn("B8-1 common/** 零 @kit. import", "common 目录不存在或为空，未实质验证")
        r.warn("B8-2 common/** 零 @ohos. import", "common 目录不存在或为空，未实质验证")
    else:
        kit = _kit_hits(common, lambda s: s.startswith("@kit."))
        ohos = _kit_hits(common, lambda s: s.startswith("@ohos."))
        r.check(not kit, "B8-1 common/** 零 @kit. import（纯数据层）",
                ("违规 " + ", ".join(kit)) if kit else f"扫描 {len(common)} 个 .ets，无命中")
        r.check(not ohos, "B8-2 common/** 零 @ohos. import（纯数据层）",
                ("违规 " + ", ".join(ohos)) if ohos else f"扫描 {len(common)} 个 .ets，无命中")

    # --- B9：pages 零 @kit. import；@ohos.router 例外 ---
    if not pages:
        r.warn("B9-1 pages/** 零 @kit. import", "pages 目录不存在或为空，未实质验证")
        r.warn("B9-2 pages/** 的 @ohos. import 仅 @ohos.router", "pages 目录不存在或为空，未实质验证")
    else:
        kit = _kit_hits(pages, lambda s: s.startswith("@kit."))
        other_ohos = _kit_hits(
            pages, lambda s: s.startswith("@ohos.") and not s.startswith("@ohos.router"))
        routers = _kit_hits(pages, lambda s: s.startswith("@ohos.router"))
        r.check(not kit, "B9-1 pages/** 零 @kit. import（页面只读 AppStorage / 调服务层）",
                ("违规 " + ", ".join(kit)) if kit
                else f"扫描 {len(pages)} 个页面，无命中")
        r.check(not other_ohos, "B9-2 pages/** 的 @ohos. import 仅 @ohos.router 例外",
                ("非 router 违规 " + ", ".join(other_ohos)) if other_ohos
                else f"仅 {len(routers)} 处 @ohos.router，符合例外")

    # --- B10：所有相对 import 必须解析到真实存在的 .ets ---
    if not everything:
        r.warn("B10 相对 import 可解析", "ets/ 下无任何 .ets 文件，未实质验证")
    for f in everything:
        text = read_text(f)
        rels = [(spec, ln) for spec, ln in import_specs(text) if spec.startswith(".")]
        broken: list[str] = []
        for spec, ln in rels:
            target = (f.parent / spec).resolve()
            if target.suffix == "":
                target = Path(str(target) + ".ets")
            if not target.is_file():
                broken.append(f"L{ln} {spec} -> {rp(target, REPO_ROOT)}(缺)")
        r.check(not broken, f"B10 相对 import 可解析 · {rp(f, ETS)}",
                ("悬空 " + ", ".join(broken)) if broken
                else (f"{len(rels)} 个相对 import 均解析成功" if rels else "无相对 import"))

    # --- B11：Kit import 白名单 ---
    allowed_prefixes = ("platform/", "inputmethod/", "entryability/")
    viol: list[str] = []
    for f in everything:
        rel = rp(f, ETS)
        allowed = rel.startswith(allowed_prefixes) or rel == "services/TranslationService.ets"
        for spec, ln in import_specs(read_text(f)):
            if spec.startswith("@kit.") and not allowed:
                viol.append(f"{rel}:{ln} {spec}")
    r.check(not viol,
            "B11 Kit import 白名单（仅 platform / inputmethod / entryability + TranslationService）",
            ("越界 " + ", ".join(viol)) if viol
            else f"扫描 {len(everything)} 个 .ets，@kit. 均在白名单内")

    ts = ETS / "services" / "TranslationService.ets"
    if ts.is_file():
        kits = [s for s, _ in import_specs(read_text(ts)) if s.startswith("@kit.")]
        bad = [s for s in kits if not s.startswith("@kit.NetworkKit")]
        r.check(not bad, "B11-2 TranslationService 的 Kit import 仅 @kit.NetworkKit(http)",
                ("越界 " + ", ".join(bad)) if bad
                else (f"Kit import: {', '.join(kits)}" if kits else "无 @kit. import"))
    else:
        r.info("B11-2 TranslationService 的 Kit import 仅 @kit.NetworkKit",
               "文件尚不存在，跳过（见 E37）")

    # --- B12：services 除 TranslationService 外不得出现 @kit. ---
    svc = list_ets(ETS / "services")
    others = [f for f in svc if rp(f, ETS) != "services/TranslationService.ets"]
    if not svc:
        r.warn("B12 services/** 除 TranslationService 外零 @kit. import",
               "services 目录不存在或为空，未实质验证（见 E37）")
    else:
        hits = _kit_hits(others, lambda s: s.startswith("@kit."))
        r.check(not hits, "B12 services/** 除 TranslationService 外零 @kit. import",
                ("违规 " + ", ".join(hits)) if hits
                else f"扫描 {len(others)} 个 services 文件，无命中")


# ===========================================================================
# C. 页面不再是静态占位
# ===========================================================================
# 任务 13–24 实际列出 11 条占位串，此处 1:1 逐条断言（不虚构第 12 条）。
PLACEHOLDERS = [
    "你好，世界", "Hello, world", "serendipity", "ubuntu", "schadenfreude",
    "hinode", "今天天气真好", "请帮我翻译这段", "刚刚", "10 分钟前", "将文本放入框内",
]


def group_c(r: Report) -> None:
    page_files = list_ets(PAGES)
    page_texts = [(f, read_text(f)) for f in page_files]

    # --- C13–C23：逐条占位串必须消失，命中要给出文件名 + 行号 ---
    for idx, s in enumerate(PLACEHOLDERS, start=13):
        if not page_texts:
            r.check(False, f"C{idx} 占位串已消失 · 「{s}」", "pages/ 下无 .ets，无法验证")
            continue
        hits = [f"{rp(f, ETS)}:{ln}" for f, t in page_texts
                for ln, line in enumerate(t.splitlines(), 1) if s in line]
        r.check(not hits, f"C{idx} 占位串已消失 · 「{s}」",
                (f"命中 {', '.join(hits)}" + (f" …共{len(hits)}处" if len(hits) > 8 else ""))
                if hits else f"pages/ 全量扫描({len(page_texts)} 文件)无命中")

    def page(name: str) -> str:
        return read_text(PAGES / name)

    # --- C25：TranslatePage FAB 等 onClick 次数 >= 5 ---
    t = page("TranslatePage.ets")
    n = t.count("onClick")
    r.check(bool(t) and n >= 5, "C25 TranslatePage FAB/语言 chip/交换/快捷操作 onClick 次数 >= 5",
            ("文件不存在" if not t else f"onClick 出现 {n} 次"))

    # --- C26：OcrPage 快门 Button 带 onClick ---
    t = page("OcrPage.ets")
    n = t.count("onClick")
    r.check(bool(t) and n >= 1, "C26 OcrPage 快门 Button 带 .onClick",
            ("文件不存在" if not t else f"onClick 出现 {n} 次"))

    # --- C27：SettingsPage 深色开关写 AppStorage / StorageLink ---
    t = page("SettingsPage.ets")
    ok = bool(t) and ("AppStorage" in t or "StorageLink" in t)
    r.check(ok, "C27 SettingsPage 深色开关持久化（AppStorage 或 StorageLink）",
            ("文件不存在" if not t else
             ("已出现 AppStorage / StorageLink" if ok else "仅有孤立 @State darkMode，未持久化")))

    # --- C28：LanguageSelectPage 真搜索 + ✓ 条件渲染 ---
    t = page("LanguageSelectPage.ets")
    has_search = bool(t) and ("TextInput" in t or "Search" in t)
    r.check(has_search, "C28-1 LanguageSelectPage 含 TextInput / Search 真搜索",
            ("文件不存在" if not t else
             ("已含搜索控件" if has_search else "无 TextInput / Search")))
    ifs = t.count("if (") if t else 0
    r.check(bool(t) and ifs >= 3, "C28-2 LanguageSelectPage if ( 次数 >= 3（✓ 非无条件恒显）",
            ("文件不存在" if not t else f"if ( 出现 {ifs} 次"))

    # --- C29：HistoryPage / VocabPage 不得再自定义 class ---
    for fname, cls in (("HistoryPage.ets", "HistoryItem"), ("VocabPage.ets", "VocabItem")):
        t = page(fname)
        bad = bool(t) and re.search(rf"\bclass\s+{cls}\b", t) is not None
        r.check(bool(t) and not bad, f"C29 {fname} 不再文件内自定义 class {cls}",
                ("文件不存在" if not t else
                 (f"仍存在 class {cls}，须改用 common/Models.ets" if bad else "已改用共享类型")))

    # --- C30：Index 保留 5 个 TabContent 且页面 import 齐全 ---
    t = page("Index.ets")
    tabs = t.count("TabContent()") if t else 0
    r.check(bool(t) and tabs >= 5, "C30-1 Index.ets 仍保留 5 个 TabContent()",
            ("文件不存在" if not t else f"TabContent() 出现 {tabs} 次"))
    imported = {Path(m).name for m in re.findall(r"\bfrom\s*['\"](\./[^'\"]+)['\"]", t)}
    expected = ["TranslatePage", "HistoryPage", "VocabPage", "SettingsPage", "OcrPage"]
    missing = [p for p in expected if p not in imported]
    r.check(bool(t) and not missing, "C30-2 Index.ets 五个页面 import 齐全",
            ("文件不存在" if not t else
             ("缺 " + ", ".join(missing) if missing else "5 个页面 import 齐全")))

    # --- C31：KeyboardPanel 能力保底 + 三连空格收敛口径 ---
    # T04 会把三连空格计数收敛到 services/TripleSpaceDetector.ets，
    # 手写 spaceTaps >= 3 字面量消失属预期改进，不是能力倒退。
    k = page("KeyboardPanel.ets")
    has = lambda s: bool(k) and s in k
    r.check(has("ImeBridge"), "C31-1 KeyboardPanel 保留 ImeBridge",
            "存在" if has("ImeBridge") else "文件不存在 / 缺失")
    r.check(has("KeyboardTranslator"), "C31-2 KeyboardPanel 保留 KeyboardTranslator",
            "存在" if has("KeyboardTranslator") else "文件不存在 / 缺失")

    legacy_tri = bool(k) and re.search(r"spaceTaps\s*>=\s*3", k) is not None
    uses_detector = has("TripleSpaceDetector")
    detector_call = has("detector.onSpace()")
    tri_ok = legacy_tri or uses_detector or detector_call
    how = ("TripleSpaceDetector / detector.onSpace() 已收敛" if (uses_detector or detector_call)
           else ("手写 spaceTaps >= 3" if legacy_tri else "两者皆无"))
    r.check(tri_ok, "C31-3 KeyboardPanel 三连空格能力（spaceTaps >= 3 或 TripleSpaceDetector / detector.onSpace() 任一）",
            how if tri_ok else "文件不存在 / 能力缺失")

    r.check(has("getForward"), "C31-4 KeyboardPanel 保留 getForward 调用",
            "存在" if has("getForward") else "文件不存在 / 缺失")
    r.check(has("deleteForward"), "C31-5 KeyboardPanel 保留 deleteForward 调用",
            "存在" if has("deleteForward") else "文件不存在 / 缺失")
    r.check(has("已翻译 ✓"), "C31-6 KeyboardPanel 保留『已翻译 ✓』译文回填状态",
            "存在" if has("已翻译 ✓") else "文件不存在 / 缺失")

    intact = bool(k) and k.count("onClick") >= 2 and all(
        x in k for x in ("onLetter", "onDelete", "onEnter", "onSpace"))
    r.check(intact, "C31-7 KeyboardPanel 公开交互未削弱（onClick + 四类按键方法齐全）",
            ("文件不存在" if not k else
             (f"onClick={k.count('onClick')}，按键方法齐全" if intact else
              f"onClick={k.count('onClick')}，按键方法或点击回调缺失")))

    # 使用共享检测器时，三个手写计数字段必须收敛干净
    if uses_detector:
        leftover = [f for f in ("spaceTaps", "spaceWindow", "resetTimer") if f in k]
        r.check(not leftover,
                "C31-8 KeyboardPanel 使用 TripleSpaceDetector 时不再残留手写字段",
                ("仍残留 " + ", ".join(leftover)) if leftover
                else "spaceTaps / spaceWindow / resetTimer 均已收敛")
    else:
        r.info("C31-8 KeyboardPanel 使用 TripleSpaceDetector 时不再残留手写字段",
               "未出现 TripleSpaceDetector，收敛检查不适用（当前为手写 spaceTaps 实现）")


# ===========================================================================
# D. CI 与本地 DevEco 双轨策略（静态验收 harmony.yml 正向契约）
# ===========================================================================
D35_PATTERNS = [
    # HarmonyOS / 鸿蒙 「走 / 用 / 统一 / 移植」 Flutter
    r"(harmonyos|openharmony|harmony|鸿蒙|ohos)[^\n]{0,8}(走|用|改用|采用|统一|迁移|移植|基于|跑|切)[^\n]{0,6}flutter",
    # Flutter 版 / 端口 / for HarmonyOS
    r"flutter[^\n]{0,10}(版|端口|port|for|移植|迁移|统一)[^\n]{0,14}(harmonyos|openharmony|harmony|鸿蒙|ohos)",
    # OpenHarmony 版 Flutter 端口
    r"openharmony[^\n]{0,20}(版|端口|port)[^\n]{0,10}flutter",
    r"flutter[^\n]{0,6}(版|端口|port)[^\n]{0,10}(harmonyos|openharmony|harmony|鸿蒙|ohos)",
    # 三端 / 全平台 统一 Flutter
    r"(三端|全平台|三平台)[^\n]{0,8}统一[^\n]{0,8}flutter",
]


def _kw_hits(files: list[tuple[Path, str]], keywords: list[str],
             regex: bool = False) -> list[str]:
    """逐行匹配关键字；regex=True 时 keywords 为正则表达式（大小写不敏感）。"""
    hits: list[str] = []
    for p, rel in files:
        low = read_text(p).lower()
        for ln, line in enumerate(low.splitlines(), 1):
            for kw in keywords:
                matched = (re.search(kw, line, re.I) is not None) if regex else (kw in line)
                if matched:
                    hits.append(f"{rel}:{ln} [{kw}] {line.strip()[:80]}")
    return hits


def group_d(r: Report) -> None:
    wf = REPO_ROOT / ".github" / "workflows"
    ymls = sorted(wf.glob("*.yml")) + sorted(wf.glob("*.yaml")) if wf.is_dir() else []
    harmony_wf = wf / "harmony.yml"
    wtext = read_text(harmony_wf)
    wlow = wtext.lower()

    # --- D32-1：harmony.yml 正向契约（push 触发 / assembleHap / artifact 上传等）---
    # 签名注入脚本路径：tools/ci/harmony_signing.py（纯标准库，仅改 CI workspace）
    required = [
        ("push 触发", r"^[ \t]*push[ \t]*:", True),
        ("workflow_dispatch 触发", r"^[ \t]*workflow_dispatch[ \t]*:", True),
        ("assembleHap", r"assemblehap", False),
        ("--no-daemon", r"--no-daemon", False),
        ("artifact 上传", r"actions/upload-artifact@", False),
        ("签名注入脚本", r"tools/ci/harmony_signing\.py", False),
    ]
    missing = [name for name, pat, multiline in required
               if re.search(pat, wtext if multiline else wlow,
                            re.M if multiline else re.I) is None]
    r.check(harmony_wf.is_file() and not missing,
            "D32-1 .github/workflows/harmony.yml 正向契约：push / assembleHap / --no-daemon / artifact 上传 / 签名注入齐全",
            ("文件不存在" if not harmony_wf.is_file() else
             ("缺 " + ", ".join(missing) if missing else "6 项要素齐全")))

    # --- D32-2：6 个签名 Secrets 与解码目录（被 .gitignore 忽略）---
    secret_names = [
        "HARMONY_P12_BASE64", "HARMONY_P12_PASSWORD", "HARMONY_KEY_PASSWORD",
        "HARMONY_KEY_ALIAS", "HARMONY_CER_BASE64", "HARMONY_P7B_BASE64",
    ]
    missing_secrets = [s for s in secret_names if s not in wtext]
    has_decode = "base64 -d" in wtext and "signing/" in wtext
    r.check(harmony_wf.is_file() and not missing_secrets and has_decode,
            "D32-2 harmony.yml 引用 6 个签名 Secrets 且 base64 解码到被忽略的 signing/ 目录",
            ("文件不存在" if not harmony_wf.is_file() else
             ("缺 Secret " + ", ".join(missing_secrets) if missing_secrets else
              ("缺 base64 解码 / signing/ 路径" if not has_decode
               else "6 个 Secret 与解码路径齐全"))))

    # --- D32-3：只用 GitHub 托管 runner，禁止 self-hosted / 非托管标签 ---
    bad_runs: list[str] = []
    for f in ymls:
        for val in re.findall(r"^[ \t]*runs-on[ \t]*:[ \t]*(.+?)[ \t]*$",
                              read_text(f), re.M):
            label = val.strip().strip("'\"")
            if "self-hosted" in label.lower():
                bad_runs.append(f"{f.name}: self-hosted")
            elif not (label.startswith("${{")
                      or label.startswith(("ubuntu-", "macos-", "windows-"))):
                bad_runs.append(f"{f.name}: {label}")
    r.check(not bad_runs,
            "D32-3 所有 workflow 仅使用 GitHub 托管 runner（无 self-hosted / 非托管标签）",
            ("命中 " + ", ".join(bad_runs) if bad_runs
             else f"扫描 {len(ymls)} 个 workflow，runs-on 均为托管标签"))

    # --- D32-4：workflow 内无硬编码私钥 / 密码字面量 ---
    # storeFile 是证书路径（如 signing/manggo.p12）而不是凭据，不纳入关键字组；
    # 保留 storePassword / keyPassword / password / private key 与 PEM 检测，强度不变。
    hard_secret = re.compile(
        r"(storePassword|keyPassword|password|private key)\s*[:=]\s*"
        r"['\"][^'\"$\n]{4,}['\"]", re.I)
    hits_hard = [f"{harmony_wf.name}:L{ln}"
                 for ln, line in enumerate(wtext.splitlines(), 1)
                 if hard_secret.search(line)]
    if "-----begin" in wlow and "private key-----" in wlow:
        hits_hard.append(f"{harmony_wf.name}: 内嵌 PEM 私钥")
    r.check(harmony_wf.is_file() and not hits_hard,
            "D32-4 harmony.yml 无硬编码私钥 / 密码字面量（密码只经 Secrets 与环境变量传递）",
            ("命中 " + ", ".join(hits_hard) if hits_hard
             else "无字面密码 / 内嵌 PEM；密码只走 secrets.* 与环境变量"))

    # --- D33：*.md 与 docs/*.html 不得残留过期「不提供 CI / 不纳入 CI」口径 ---
    # BUILD.md 是唯一例外：它要完整展开 CI 与 DevEco 双轨说明（含命令行示例）。
    # 旧的「禁止文档出现任何 CI 命令行」断言已废弃，文档现在需要写 Secrets 与命令示例。
    excl_d33 = (".workbuddy/memory", "mobile-ui-mockups", "node_modules",
                ".git/", "__pycache__", ".dart_tool", ".idea",
                "mobile/harmony/BUILD.md")
    d33_patterns = [
        r"不提供\s*ci", r"不纳入\s*ci", r"不走\s*ci", r"不在\s*ci\s*出包",
        r"no\s+ci\s+(hap|pipeline|build|workflow)",
        r"runs-on:\s*\[self-hosted",
        r"name:\s*harmonyos\s+build",
    ]
    targets = md_files(excl_d33)
    if DOCS.is_dir():
        for f in sorted(DOCS.rglob("*.html")):
            rel = rp(f)
            if not any(x in rel for x in excl_d33):
                targets.append((f, rel))
    doc_targets = sorted(set(targets), key=lambda x: x[1])
    hits = _kw_hits(doc_targets, d33_patterns, regex=True)
    r.check(not hits,
            "D33 *.md / docs/*.html 无过期『不提供 CI / 不纳入 CI』表述与 self-hosted / 旧模板残留（排除 BUILD.md）",
            ("命中 " + ", ".join(hits) if hits
             else f"扫描 {len(doc_targets)} 个文档，7 个模式 0 命中"))

    # --- D33-2 正向断言：BUILD.md 含三关键字 ---
    build_md_d = HARMONY / "BUILD.md"
    btext_d = read_text(build_md_d)
    blow_d = btext_d.lower()
    bmiss = [x for x in ("deveco", "signing configs", "build hap") if x not in blow_d]
    r.check(build_md_d.is_file() and not bmiss,
            "D33-2 BUILD.md 正向契约：含 DevEco / Signing Configs / Build Hap 三关键字",
            ("文件不存在" if not build_md_d.is_file() else
             ("缺 " + ", ".join(bmiss) if bmiss else "三关键字齐全")))

    # --- D34：*.md 与 docs/*.html 无 HarmonyOS 相关过期占位描述 ---
    # 排除 .workbuddy/memory/** 与 mobile-ui-mockups/**；按「只判定 HarmonyOS
    # 相关行」实现，README_EN.md 的 iOS 键盘扩展 "is not implemented yet" 是
    # 合法现状描述，不计 FAIL。mobile/README.md:43 的『骨架已建』允许暂时 FAIL，
    # 标注「待 T05 收尾」，不要为变绿去改该文件。
    excl_d34 = (".workbuddy/memory", "mobile-ui-mockups", "node_modules",
                ".git/", "__pycache__", ".dart_tool", ".idea")
    d34_kws = ["骨架已建", "输入法扩展待实现", "三端统一 flutter",
               "project skeleton in place", "input-method extension pending",
               "is not implemented yet"]
    harmony_row_kws = ("harmonyos", "harmony", "鸿蒙", "arkts", "arkui",
                       "ohos", "openharmony", "deveco")
    targets = md_files(excl_d34)
    if DOCS.is_dir():
        for f in sorted(DOCS.rglob("*.html")):
            rel = rp(f)
            if not any(x in rel for x in excl_d34):
                targets.append((f, rel))
    d34_hits: list[str] = []
    d34_skipped: list[str] = []
    for p, rel in sorted(set(targets), key=lambda x: x[1]):
        low = read_text(p).lower()
        for ln, line in enumerate(low.splitlines(), 1):
            for kw in d34_kws:
                if kw not in line:
                    continue
                if not any(h in line for h in harmony_row_kws):
                    d34_skipped.append(f"{rel}:{ln} [{kw}] 非 HarmonyOS 行，按口径不计 FAIL")
                    continue
                entry = f"{rel}:{ln} [{kw}] {line.strip()[:80]}"
                if kw == "骨架已建" and rel == "mobile/README.md":
                    entry += "【待 T05 收尾：允许暂时 FAIL，不要为变绿改该文件】"
                d34_hits.append(entry)
    r.check(not d34_hits,
            "D34 *.md / docs/*.html 无 HarmonyOS 相关过期占位描述（骨架已建 / 待实现 / is not implemented yet 等）",
            ("命中 " + ", ".join(d34_hits)) if d34_hits
            else "扫描范围内无 HarmonyOS 相关命中")
    if d34_skipped:
        r.info("D34 按口径跳过的非 HarmonyOS 行",
               f"{len(d34_skipped)} 行：" + ", ".join(d34_skipped[:4])
               + ("…" if len(d34_skipped) > 4 else ""))

    # --- D35：全仓不得出现 HarmonyOS 走 Flutter 这类矛盾路线描述 ---
    excl_d35 = (".workbuddy/memory", "mobile-ui-mockups", "node_modules",
                ".git/", "__pycache__", ".dart_tool", ".idea")
    files = walk_text_files(excl_d35)
    contradictions: list[str] = []
    coexisting = 0
    for p, rel in files:
        for ln, line in enumerate(read_text(p).splitlines(), 1):
            low = line.lower()
            has_h = any(k in low for k in ("harmonyos", "openharmony", "harmony", "鸿蒙", "ohos"))
            has_f = "flutter" in low
            if has_h and has_f:
                coexisting += 1
            if any(re.search(pat, low) for pat in D35_PATTERNS):
                contradictions.append(f"{rel}:{ln}: {line.strip()[:100]}")
    r.check(not contradictions,
            "D35 全仓无「HarmonyOS 走 Flutter / OpenHarmony 版 Flutter 端口」矛盾路线描述",
            ("命中 " + ", ".join(contradictions)) if contradictions
            else f"扫描 {len(files)} 个文本文件，无矛盾命中")
    r.info("D35 扫描覆盖",
           f"{len(files)} 个文本文件；{coexisting} 行同时提到 harmony 与 flutter（多为『Android/iOS 用 Flutter、HarmonyOS 用 ArkTS』并列描述，未命中矛盾组合）")

    # --- D36：setup_windows.ps1 里 DevEco 那句仍在 ---
    t = read_text(REPO_ROOT / "mobile" / "tool" / "setup_windows.ps1")
    low = t.lower()
    ok = "deveco" in low and "build hap" in low
    r.check(ok, "D36 mobile/tool/setup_windows.ps1 仍含 DevEco + Build HAP 说明",
            ("文件不存在" if not t else ("DevEco / Build HAP 均存在" if ok else "缺少关键字")))


# ===========================================================================
# E. 服务层契约
# ===========================================================================
E37_FILES = [
    "common/Constants.ets", "common/Result.ets", "common/Models.ets",
    "services/TranslationService.ets", "services/OfflineDictionary.ets",
    "services/TripleSpaceDetector.ets", "services/HistoryStore.ets",
    "services/VocabStore.ets", "services/AppSettings.ets",
    "services/StoreBootstrap.ets", "platform/PlatformService.ets",
    "platform/OcrService.ets",
]


def group_e(r: Report) -> None:
    # --- E37：12 个服务/公共文件存在且非空 ---
    for rel in E37_FILES:
        p = ETS / rel
        text = read_text(p)
        ok = p.is_file() and text.strip() != ""
        r.check(ok, f"E37 存在且非空 · {rel}",
                "存在且非空" if ok else ("文件不存在" if not p.is_file() else "文件为空"))

    # --- E38：TranslationService 两个公开静态签名 ---
    t = read_text(ETS / "services" / "TranslationService.ets")
    a = re.search(r"\bstatic\s+(?:async\s+)?translateAuto\s*\(", t) is not None
    b = re.search(r"\bstatic\s+(?:async\s+)?translate\s*\(", t) is not None
    r.check(bool(t) and a, "E38-1 TranslationService 含 static translateAuto(",
            ("文件不存在" if not t else ("存在" if a else "缺失")))
    r.check(bool(t) and b, "E38-2 TranslationService 含 static translate(",
            ("文件不存在" if not t else ("存在" if b else "缺失")))

    # --- E39：KeyboardTranslator 签名保持 + 收敛网络实现 ---
    k = read_text(ETS / "inputmethod" / "KeyboardTranslator.ets")
    sig = re.search(
        r"static\s+async\s+translate\s*\(\s*text\s*:\s*string\s*\)\s*:\s*"
        r"Promise\s*<\s*KeyboardTranslation\s*\|\s*null\s*>", k) is not None
    r.check(bool(k) and sig,
            "E39-1 KeyboardTranslator 公开签名 static async translate(text): Promise<KeyboardTranslation|null> 保持",
            ("文件不存在" if not k else ("签名匹配" if sig else "签名不匹配")))
    r.check(bool(k) and "http.createHttp" not in k,
            "E39-2 KeyboardTranslator 不再自己实现 http.createHttp（收敛到 TranslationService）",
            ("文件不存在" if not k else
             ("仍存在 http.createHttp" if "http.createHttp" in k else "已无 http.createHttp")))
    r.check(bool(k) and "ENDPOINT" not in k,
            "E39-3 KeyboardTranslator 不再出现 ENDPOINT 硬编码",
            ("文件不存在" if not k else
             ("仍存在 ENDPOINT 硬编码" if "ENDPOINT" in k else "已无 ENDPOINT")))

    # --- E40：Result.ets 含 TranslationResult 且约定失败时 text 为空串 ---
    res = read_text(ETS / "common" / "Result.ets")
    has_type = bool(res) and "TranslationResult" in res
    has_empty = bool(res) and any(x in res for x in ("''", "空", "empty"))
    r.check(has_type, "E40-1 common/Result.ets 含 TranslationResult",
            ("文件不存在" if not res else ("存在" if has_type else "缺失")))
    r.check(has_empty, "E40-2 Result.ets 约定失败时 text 为空串（'' / 空 / empty）",
            ("文件不存在" if not res else ("已约定" if has_empty else "未找到空串约定")))


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> int:
    r = Report()
    groups = [
        ("A. 工程配置可解析 / 无悬空引用", group_a),
        ("B. 分层架构 / import 纪律", group_b),
        ("C. 页面不再是静态占位", group_c),
        ("D. CI 与本地 DevEco 双轨策略", group_d),
        ("E. 服务层契约", group_e),
    ]
    print("== HarmonyOS ArkTS 工程静态验收（tools/check_harmony.py）==")
    print(f"  仓库根: {REPO_ROOT}")
    for title, fn in groups:
        print(f"\n== {title} ==")
        try:
            fn(r)
        except Exception as exc:            # 任何意外都转成 FAIL，绝不崩溃
            r.check(False, f"{title} · 分组执行异常", f"{type(exc).__name__}: {exc}")

    print("\n== 汇总 ==")
    print(f"  PASS={r.passed}  FAIL={r.failed}  WARN={r.warned}  INFO={r.infos}  TOTAL={r.total}")
    print(f"FAIL={r.failed}  WARN={r.warned}")
    return 1 if r.failed else 0


if __name__ == "__main__":
    sys.exit(main())
