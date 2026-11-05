#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把鸿蒙工程配置修正成「一体化工程（modelVersion 模式）」写法。

背景
----
`@ohos/hvigor-ohos-plugin` 是 **npm** 包，只发布在 repo.harmonyos.com/npm；
而 `ohpm install` 会把工程级 `oh-package.json5` 的 devDependencies 一并当 ohpm 包
去 repo.harmonyos.com/ohpm 解析，结果必然是：

    ohpm ERROR: NOTFOUND package '@ohos/hvigor-ohos-plugin@5.0.0'
    ohpm ERROR: Install failed

构建于是在 `[6/9] 安装 ohpm 依赖` 中断。一体化工程改用 `modelVersion`，插件由
CLI/DevEco 自带的 hvigor 提供（`hvigorfile.ts` 的 appTasks / hapTasks 照常解析），
两处都不再声明它。出处：华为《一体化工程迁移》。

本脚本做三件事（幂等，可重复跑）
------------------------------
1. `oh-package.json5`：devDependencies 里的 hvigor 插件声明清空，补/改 modelVersion；
2. `hvigor/hvigor-config.json5`：dependencies 清空，改 modelVersion；
3. `build-profile.json5`：compileSdkVersion 改成与 CLI 自带 SDK 同代
   （compatibleSdkVersion 不动 —— 它是最低兼容版本）。

用于「主机上拉不到 git 更新、只能就地改配置」的场景。改完请用
`python3 tools/check_harmony.py` 复核（A3 组 6 条断言覆盖以上契约）。
"""

from __future__ import annotations

import argparse
import os
import re
import sys

# 与 CLI / DevEco 5.0.13.200 配套：HarmonyOS 5.0.5 SDK（API 17）、hvigor 5.17.1
DEFAULT_MODEL = "5.0.5"
DEFAULT_COMPILE_SDK = "5.0.5(17)"


def read(path: str) -> str:
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def write(path: str, text: str) -> None:
    # 保留原文件的换行风格，避免整文件 diff 噪音
    newline = "\r\n" if "\r\n" in text else "\n"
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace("\r\n", "\n").replace("\n", newline))


def clear_block(text: str, key: str, only_if_contains: str = "") -> tuple[str, bool]:
    """把 `"key": { ... }` 整块替换成 `"key": {}`。

    only_if_contains 非空时，只有块里含该子串才替换（避免误伤正常依赖）。
    返回 (新文本, 是否改动)。支持一层嵌套（{...{...}...}）。
    """
    pat = re.compile(
        r'("%s"\s*:\s*)\{(?:[^{}]|\{[^{}]*\})*\}' % re.escape(key)
    )
    m = pat.search(text)
    if not m:
        return text, False
    block = m.group(0)
    if only_if_contains and only_if_contains not in block:
        return text, False
    if re.fullmatch(r'"%s"\s*:\s*\{\s*\}' % re.escape(key), block.strip()):
        return text, False
    return text[: m.start()] + m.group(1) + "{}" + text[m.end():], True


def set_str(text: str, key: str, value: str) -> tuple[str, bool]:
    """把 `"key": "..."` 的值改成 value；不存在则返回未改动。"""
    pat = re.compile(r'("%s"\s*:\s*)"[^"]*"' % re.escape(key))
    m = pat.search(text)
    if not m:
        return text, False
    if m.group(0) == f'{m.group(1)}"{value}"':
        return text, False
    return text[: m.start()] + f'{m.group(1)}"{value}"' + text[m.end():], True


def ensure_str(text: str, key: str, value: str) -> tuple[str, bool]:
    """确保存在 `"key": "value"`：有就改值，没有就插到第一个 `{` 之后。"""
    pat = re.compile(r'"%s"\s*:' % re.escape(key))
    if pat.search(text):
        return set_str(text, key, value)
    brace = text.find("{")
    if brace < 0:
        return text, False
    insert = f'\n  "{key}": "{value}",'
    return text[: brace + 1] + insert + text[brace + 1:], True


def fix_oh_package(path: str, model: str, dry: bool) -> list[str]:
    text = read(path)
    changed = []
    text, done = clear_block(text, "devDependencies", only_if_contains="hvigor")
    if done:
        changed.append('devDependencies 清空（移除 hvigor 插件声明）')
    text, done = ensure_str(text, "modelVersion", model)
    if done:
        changed.append(f'modelVersion = {model}')
    if changed and not dry:
        write(path, text)
    return changed


def fix_hvigor_config(path: str, model: str, dry: bool) -> list[str]:
    text = read(path)
    changed = []
    text, done = clear_block(text, "dependencies", only_if_contains="hvigor")
    if done:
        changed.append('dependencies 清空（移除 hvigor 插件声明）')
    text, done = ensure_str(text, "modelVersion", model)
    if done:
        changed.append(f'modelVersion = {model}')
    if changed and not dry:
        write(path, text)
    return changed


def fix_build_profile(path: str, compile_sdk: str, dry: bool) -> list[str]:
    text = read(path)
    changed = []
    text, done = set_str(text, "compileSdkVersion", compile_sdk)
    if done:
        changed.append(f'compileSdkVersion = {compile_sdk}')
    if changed and not dry:
        write(path, text)
    return changed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="把鸿蒙工程配置修正成一体化工程写法")
    ap.add_argument("--project", default="mobile/harmony", help="鸿蒙工程目录")
    ap.add_argument("--model-version", default=DEFAULT_MODEL,
                    help=f"modelVersion（默认 {DEFAULT_MODEL}，须与 CLI 自带 SDK 平台版本一致）")
    ap.add_argument("--compile-sdk", default=DEFAULT_COMPILE_SDK,
                    help=f"compileSdkVersion（默认 {DEFAULT_COMPILE_SDK}）")
    ap.add_argument("--dry-run", action="store_true", help="只报告将要改什么，不落盘")
    args = ap.parse_args(argv)

    proj = os.path.abspath(args.project)
    oh_pkg = os.path.join(proj, "oh-package.json5")
    hvigor_cfg = os.path.join(proj, "hvigor", "hvigor-config.json5")
    bp = os.path.join(proj, "build-profile.json5")

    missing = [p for p in (oh_pkg, hvigor_cfg, bp) if not os.path.isfile(p)]
    if missing:
        for p in missing:
            print(f"ERROR 找不到 {p}", file=sys.stderr)
        return 2

    todo = [
        (oh_pkg, fix_oh_package(oh_pkg, args.model_version, args.dry_run)),
        (hvigor_cfg, fix_hvigor_config(hvigor_cfg, args.model_version, args.dry_run)),
        (bp, fix_build_profile(bp, args.compile_sdk, args.dry_run)),
    ]

    print(f"工程：{proj}")
    print(f"目标：modelVersion={args.model_version}  compileSdkVersion={args.compile_sdk}")
    total = 0
    for path, changes in todo:
        rel = os.path.relpath(path, os.path.dirname(proj))
        if not changes:
            print(f"  = {rel}：已是目标状态")
            continue
        total += len(changes)
        for c in changes:
            print(f"  {'.' if args.dry_run else '+ '}{rel}：{c}")
    if total == 0:
        print("无需改动。")
        return 0
    print(f"{'将改动' if args.dry_run else '已改动'} {total} 处。"
          + ("（dry-run，未落盘）" if args.dry_run else ""))
    if not args.dry_run:
        print("复核：python3 tools/check_harmony.py（A3 组应全 PASS）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
