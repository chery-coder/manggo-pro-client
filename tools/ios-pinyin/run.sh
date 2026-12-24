#!/usr/bin/env bash
# 本地跑 iOS 拼音引擎（离线整句 / 容错 / 简拼 / 云合并）回归测试。
# 仅依赖 macOS 自带的 swiftc，不需要 Xcode 工程或模拟器。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ENGINE_DIR="$ROOT/mobile/ios/ManggoKeyboard"
OUT_DIR="${TMPDIR:-/tmp}/manggo-ios-pinyin-tests"
mkdir -p "$OUT_DIR"

swiftc -O \
  "$ENGINE_DIR/PinyinEngine.swift" \
  "$ENGINE_DIR/PinyinLexicon.swift" \
  "$ROOT/tools/ios-pinyin/main.swift" \
  -o "$OUT_DIR/pinyin_engine_tests"

"$OUT_DIR/pinyin_engine_tests"
