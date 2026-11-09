#!/usr/bin/env bash
# 生成 Safari Web Extension 的 Xcode 工程（仅 macOS + Xcode 可用）。
# Safari 不直接加载 .zip / 解压目录，必须由 Xcode 把 WebExtension 包进原生 App。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
EXT_DIR="$ROOT/extension"
OUT_DIR="$EXT_DIR/dist/safari-xcode"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "错误：Safari 扩展转换只能在 macOS 上运行（当前 $(uname -s)）。"
  echo "在 Windows / Linux 上请改用 chromium 或 firefox 产物。"
  exit 1
fi
if ! command -v xcrun >/dev/null 2>&1; then
  echo "错误：未找到 xcrun，请先安装 Xcode 命令行工具（xcode-select --install）。"
  exit 1
fi

echo "[1/2] 生成 Safari 版 WebExtension 源码目录…"
node "$EXT_DIR/build.mjs" --target=safari

echo "[2/2] 转换为 Xcode 工程…"
rm -rf "$OUT_DIR"
xcrun safari-web-extension-converter "$EXT_DIR/dist/safari" \
  --project-location "$OUT_DIR" \
  --app-name "Manggo Pro" \
  --bundle-identifier "cc.jingguohua.manggo-pro.extension" \
  --swift \
  --force

echo "完成：用 Xcode 打开 $OUT_DIR，选择签名团队后 Build & Run。"
echo "首次使用需在 Safari → 设置 → 扩展 中启用 Manggo Pro，并允许访问所有网站。"
