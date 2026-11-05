#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CI 专用：向 HarmonyOS 工程的 build-profile.json5 临时注入手动签名配置。

只在 CI 的 workspace 里运行，两条流水线共用同一个脚本、同一套变量名：
  - GitHub Actions：.github/workflows/harmony.yml
  - Gitee Go      ：.workflow/harmony-hap.yml
仓库里提交的 build-profile.json5 必须保持 ``"signingConfigs": []``，且 products
不引用任何 signingConfig；本脚本不会把结果提交回仓库，CI 也不做 commit / push。

实现要点：
- 纯 Python 标准库，无第三方依赖（json5 未安装、不能用 jq 处理带注释的 JSON5）。
- 用正则做「插入」而不是反序列化后重写，完整保留原文件的 // 与 /* */ 注释。
- 密码 / 别名全部从环境变量读取，避免出现在 argv 与 CI 日志里。
- 注入后做一次轻量 JSON5 校验，确保 signingConfigs 与 products 引用闭合。

字段命名以 DevEco Studio 自动生成的 signingConfigs 为准（首跑核对）：
``name / type / material.{storePassword, certpath, keyAlias, keyPassword,
profile, signAlg, storeFile}``。若本机 DevEco 生成的 schema 不同，请以 DevEco
生成物为准调整 ``MATERIAL_KEYS``，不要编造不可验证的字段。

用法：
    python3 tools/ci/harmony_signing.py --project mobile/harmony
    python3 tools/ci/harmony_signing.py --project mobile/harmony --dry-run
    python3 tools/ci/harmony_signing.py --project mobile/harmony --output /tmp/bp.json5
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

DEFAULT_PROJECT = "mobile/harmony"
DEFAULT_SIGN_DIR = "signing"
DEFAULT_SIGN_ALG = "SHA256withECDSA"

# 与 build-profile.json5 的标准 signingConfigs.material schema 一致；顺序即写入顺序。
MATERIAL_KEYS: tuple[str, ...] = (
    "storePassword",
    "certpath",
    "keyAlias",
    "keyPassword",
    "profile",
    "signAlg",
    "storeFile",
)

# 敏感值只走环境变量，绝不放到命令行参数里。
ENV_SECRET_KEYS: dict[str, str] = {
    "storePassword": "HARMONY_P12_PASSWORD",
    "keyPassword": "HARMONY_KEY_PASSWORD",
    "keyAlias": "HARMONY_KEY_ALIAS",
}

# 三个签名材料的默认相对路径（相对工程根），可由同名环境变量覆盖。
DEFAULT_FILE_NAMES: dict[str, str] = {
    "storeFile": "manggo.p12",
    "certpath": "manggo.cer",
    "profile": "manggo.p7b",
}
ENV_FILE_KEYS: dict[str, str] = {
    "storeFile": "HARMONY_P12_FILE",
    "certpath": "HARMONY_CER_FILE",
    "profile": "HARMONY_P7B_FILE",
}

SIGNING_ARRAY_RE = re.compile(r'("signingConfigs"\s*:\s*)\[\s*\]')
PRODUCTS_OPEN_RE = re.compile(r'("products"\s*:\s*\[\s*)(\{)')
SIGNING_REF_RE = re.compile(r'"signingConfig"\s*:\s*"default"')


def fail(message: str, code: int) -> int:
    """打印可读错误并返回非零退出码。"""
    print(f"[harmony_signing] 错误：{message}", file=sys.stderr)
    return code


def collect_material() -> tuple[dict[str, str], list[str]]:
    """从环境变量收集签名 material 字段，返回 (字段字典, 错误列表)。

    密码、别名必须显式提供；signAlg 有默认值；三个材料路径有默认值，
    全部使用相对工程根的 POSIX 路径，便于 hvigor 在工程根下解析。
    """
    material: dict[str, str] = {}
    errors: list[str] = []

    for key, env_name in ENV_SECRET_KEYS.items():
        value = os.environ.get(env_name, "")
        if not value.strip():
            errors.append(f"缺少环境变量 {env_name}（对应 material.{key}）")
        else:
            material[key] = value

    material["signAlg"] = os.environ.get("HARMONY_SIGN_ALG", "").strip() or DEFAULT_SIGN_ALG

    for key, env_name in ENV_FILE_KEYS.items():
        value = os.environ.get(env_name, "").strip()
        if not value:
            value = f"{DEFAULT_SIGN_DIR}/{DEFAULT_FILE_NAMES[key]}"
        material[key] = value.replace("\\", "/")

    return material, errors


def build_block(material: dict[str, str]) -> str:
    """生成一条 name=default 的 signingConfigs 配置（合法 JSON 片段）。"""
    lines: list[str] = [
        "      {",
        '        "name": "default",',
        '        "type": "HarmonyOS",',
        '        "material": {',
    ]
    last = len(MATERIAL_KEYS) - 1
    for idx, key in enumerate(MATERIAL_KEYS):
        comma = "," if idx < last else ""
        value = json.dumps(material[key], ensure_ascii=False)
        lines.append(f'          "{key}": {value}{comma}')
    lines.append("        }")
    lines.append("      }")
    return "\n".join(lines)


def inject(text: str, block: str) -> tuple[str, str]:
    """在原文本中插入 signingConfigs 与 products[0].signingConfig，保留全部注释。

    返回 (新文本, 状态)。状态为 ``injected`` 或 ``already-injected``（幂等）。
    """
    if SIGNING_REF_RE.search(text):
        return text, "already-injected"

    array_match = SIGNING_ARRAY_RE.search(text)
    if array_match is None:
        raise ValueError(
            '未找到空的 "signingConfigs": [] 锚点；仓库提交值应始终保持为空数组，'
            "请确认没有把 CI 注入结果提交回仓库"
        )
    text = (
        text[: array_match.start()]
        + array_match.group(1)
        + "[\n"
        + block
        + "\n    ]"
        + text[array_match.end() :]
    )

    product_match = PRODUCTS_OPEN_RE.search(text)
    if product_match is None:
        raise ValueError('未找到 "products": [ { 锚点，无法给 product 加 signingConfig')
    text = (
        text[: product_match.start()]
        + product_match.group(1)
        + product_match.group(2)
        + '\n        "signingConfig": "default",'
        + text[product_match.end() :]
    )
    return text, "injected"


def strip_json5_comments(text: str) -> str:
    """字符串感知地删除 // 与 /* */ 注释，并删掉尾逗号（用于 json.loads 校验）。"""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        char = text[i]
        if char in ('"', "'"):
            quote = char
            out.append(char)
            i += 1
            while i < n:
                cur = text[i]
                out.append(cur)
                if cur == "\\" and i + 1 < n:
                    out.append(text[i + 1])
                    i += 2
                    continue
                i += 1
                if cur == quote:
                    break
            continue
        if char == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if char == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i = min(i + 2, n)
            continue
        out.append(char)
        i += 1
    stripped = "".join(out)
    return re.sub(r",(\s*[}\]])", r"\1", stripped)


def validate(text: str) -> dict:
    """校验注入后的 JSON5 结构闭合，返回解析出的 dict。"""
    try:
        data = json.loads(strip_json5_comments(text))
    except ValueError as exc:
        raise ValueError(f"注入后 JSON5 校验失败：{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("注入后根节点不是对象")

    app = data.get("app")
    if not isinstance(app, dict):
        raise ValueError("缺少 app 对象")
    configs = app.get("signingConfigs")
    if not isinstance(configs, list) or len(configs) != 1:
        raise ValueError("app.signingConfigs 应恰好包含 1 条配置")
    config = configs[0]
    if not isinstance(config, dict) or config.get("name") != "default":
        raise ValueError("signingConfigs[0].name 应为 default")
    material = config.get("material")
    if not isinstance(material, dict):
        raise ValueError("signingConfigs[0].material 缺失")
    missing = [key for key in MATERIAL_KEYS if key not in material]
    if missing:
        raise ValueError("signingConfigs[0].material 缺字段：" + ", ".join(missing))

    products = app.get("products")
    if not isinstance(products, list) or not products:
        raise ValueError("app.products 为空或不是数组")
    if not isinstance(products[0], dict) or products[0].get("signingConfig") != "default":
        raise ValueError('products[0].signingConfig 应为 "default"')
    return data


def resolve_project(raw: str) -> Path:
    """把 --project 解析为绝对路径；相对路径优先按 CWD，再按仓库根回退。"""
    candidate = Path(raw)
    if candidate.is_absolute():
        return candidate
    if candidate.is_dir():
        return candidate.resolve()
    repo_root = Path(__file__).resolve().parents[2]
    fallback = repo_root / candidate
    if fallback.is_dir():
        return fallback.resolve()
    return candidate.resolve()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="CI workspace 内临时注入 HarmonyOS 手动签名配置（不回写仓库）"
    )
    parser.add_argument(
        "--project",
        default=DEFAULT_PROJECT,
        help="HarmonyOS 工程根目录（默认 mobile/harmony）",
    )
    parser.add_argument(
        "--output",
        default="",
        help="输出路径；默认原地写回 <project>/build-profile.json5（仅 CI workspace）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只做注入与校验，不写任何文件、不检查签名材料文件是否存在",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    project = resolve_project(args.project)
    build_profile = project / "build-profile.json5"
    if not build_profile.is_file():
        return fail(f"找不到 {build_profile}", 2)

    try:
        original = build_profile.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return fail(f"读取 {build_profile} 失败：{exc}", 2)

    material, errors = collect_material()
    if errors:
        return fail("签名参数不完整：\n  - " + "\n  - ".join(errors), 3)

    if not args.dry_run:
        absent = [
            material[key]
            for key in ("storeFile", "certpath", "profile")
            if not (project / material[key]).is_file()
        ]
        if absent:
            return fail(
                "以下签名材料文件不存在（应由 workflow 先 base64 解码到 signing/）："
                + ", ".join(absent),
                4,
            )

    try:
        injected, state = inject(original, build_block(material))
        validate(injected)
    except ValueError as exc:
        return fail(str(exc), 5)

    if args.dry_run:
        print("[harmony_signing] dry-run 通过：注入与 JSON5 校验均成功（未写任何文件）")
        print(f"  状态={state}；signingConfigs[0].name=default；products[0].signingConfig=default")
        print(
            "  相对工程根路径：storeFile="
            + material["storeFile"]
            + " certpath="
            + material["certpath"]
            + " profile="
            + material["profile"]
        )
        return 0

    target = Path(args.output) if args.output else build_profile
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(injected, encoding="utf-8")
    except OSError as exc:
        return fail(f"写入 {target} 失败：{exc}", 6)

    print(
        f"[harmony_signing] 已写入 {target}（状态={state}；保留原注释；"
        "仅 CI workspace，仓库提交值保持 signingConfigs: []）"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
