#!/usr/bin/env bash
# =============================================================================
# macOS 安装包构建（.app → zip + dmg）—— 必须跑在 macOS 上
# =============================================================================
# PyInstaller **不能跨平台编译**：Linux 容器里打不出 .app，Apple Silicon 上默认
# 也打不出 x86_64 的包。所以本脚本只做"在已经跑起来的 macOS 上把包产出来"，
# 谁提供这台机器由调用方决定：
#   1. Codemagic 免费云 macOS（当前主用，见 codemagic.yaml）
#   2. 任何一台 macOS 12+ 真机：bash tools/ci/build-macos.sh
# 本机架构决定产物架构：arm64 → Apple Silicon 包，x86_64 → Intel 包。
#
# -----------------------------------------------------------------------------
# 为什么这里要"降级"依赖（Windows/Linux 不要跟着改）
# -----------------------------------------------------------------------------
# macOS 12 是最低支持版本，而构建机是 macOS 15，pip 会挑新系统轮子：
#  - PySide6：6.12 缺 __libcpp_verbose_abort 符号；6.11.3+ 的 Qt 运行时要求
#    macOS 13+（12.7.6 实测被拒）。6.9.3 是支持 12 的最新版（轮子 tag
#    macosx_12_0）。所以 macOS 单独钉 6.9.3。
#  - numpy 2.5.4 换成"老平台轮子"（同版本，只是 wheel tag 不同），因为新轮子
#    引用了 macOS 13+ 才有的 Accelerate NEWLAPACK 符号。
#  - onnxruntime 1.19.0（最后带 11_0 轮子的版本）、opencv 4.10.0.84（最后带
#    12_0 轮子的版本）。
# 坑：同版本换轮子时 pip 认为"已满足"会直接跳过，1.0.22 就是这么漏出去的。
# 所以下面用 --force-reinstall --no-deps 指定 wheel URL，并**读 .so 字节**验证
# 里面没有 NEWLAPACK —— 装错了要让构建炸，而不是静默流向用户。
#
# 环境变量：
#   OUT_DIR=release-assets/macos
#   SKIP_PINS=1                    跳过 macOS 12 兼容钉版（只在明确要放弃 12 时用）
#   SMOKE_SECONDS=20               offscreen 冒烟时长，0 表示跳过（不建议）
#   MACOS_SIGN_P12_BASE64          自签证书 p12（base64）；正式包一律走 GitHub Actions
#   MACOS_SIGN_P12_PASSWORD        上面那份 p12 的密码
#   ALLOW_ADHOC_SIGN=1             仅本机调试：允许无固定证书时退化为 ad-hoc 签名
# =============================================================================

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

OUT_DIR="${OUT_DIR:-release-assets/macos}"
SKIP_PINS="${SKIP_PINS:-0}"
# offscreen 冒烟时长。启动后要等 OCR 预热，太短会把"还在加载模型"误判成通过。
SMOKE_SECONDS="${SMOKE_SECONDS:-20}"

step() { printf '\n[%s] %s\n' "$1" "$2"; }
note() { printf '      %s\n' "$*"; }
die()  { printf '\n[ERROR] %s\n' "$*" >&2; exit 1; }

[ "$(uname -s)" = "Darwin" ] || die "本脚本只能在 macOS 上跑（当前：$(uname -s)）"

ARCH="$(uname -m)"
case "$ARCH" in
    arm64)   LABEL="macOS-AppleSilicon" ; APP_ARCH="arm64"  ;;
    x86_64)  LABEL="macOS-Intel"        ; APP_ARCH="x86_64" ;;
    *)       die "不认识的架构：$ARCH" ;;
esac

VERSION="$(tr -d ' \n\r' < packaging/VERSION)"
[ -n "$VERSION" ] || die "packaging/VERSION 为空"
PYTHON="${PYTHON:-python3}"

printf '仓库根：%s\n' "$ROOT"
printf '版本：%s｜架构：%s（%s）\n' "$VERSION" "$ARCH" "$LABEL"
printf '输出目录：%s\n' "$OUT_DIR"

# 自证跑的是哪一份脚本。2026-11-05 排查 Intel 构建失败时，手上只有从「仓库根」
# 开始的一段日志，缺 commit 也缺脚本指纹，只能靠输出措辞反推是旧版还是新版——
# 这种反推不该再发生一次。以后日志第一屏就能直接看出代码版本。
SELF_REV="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || true)"
SELF_SHA="$(shasum -a 256 "$ROOT/tools/ci/build-macos.sh" 2>/dev/null | cut -c1-12 || true)"
printf '脚本：build-macos.sh @ %s（sha %s）\n' "${SELF_REV:-unknown}" "${SELF_SHA:-unknown}"

# ---------------------------------------------------------------------------
step 1/9 "环境自证（macOS 版本 / 架构 / Python）"
# macOS 版本决定产物能不能跑在 12 上：构建机是 15 也必须如实记下来。
note "macOS: $(sw_vers -productVersion)（build $(sw_vers -buildVersion)）"
note "arch: $(uname -m) | $(sysctl -n machdep.cpu.brand_string 2>/dev/null || true)"
"$PYTHON" -c 'import sys,platform;print("python:", sys.version.split()[0], "|", platform.machine())'
"$PYTHON" - <<'EOF'
import sys
if sys.version_info < (3, 10):
    sys.exit("需要 Python 3.10+（推荐 3.12，与 Windows/Linux 同口径）")
EOF

# 架构一致性硬断言：目标架构由 uname -m 决定，但如果调用方给了一个不同架构的
# Python（比如在 M2 上忘了用 arch -x86_64），PyInstaller 打出来的就是宿主架构的
# 包，而文件名却叫 macOS-Intel —— 这种"看起来对了"的错包最难发现。
"$PYTHON" - "$APP_ARCH" <<'EOF'
import platform, sys
want = sys.argv[1]
got = platform.machine()
print(f"python 架构：{got}（目标 {want}）")
if got != want:
    sys.exit(
        f"Python 架构 {got} 与目标 {want} 不一致。"
        f"要打 Intel 包请用：arch -x86_64 env PYTHON=<x86_64 的 python> bash tools/ci/build-macos.sh"
    )
EOF

# ---------------------------------------------------------------------------
step 2/9 "安装 Python 依赖（requirements-build.txt → requirements-lock.txt）"
"$PYTHON" -m pip install -q --disable-pip-version-check -r requirements-build.txt

# ---------------------------------------------------------------------------
step 3/9 "钉 macOS 12 兼容依赖"
if [ "$SKIP_PINS" = "1" ]; then
    note "SKIP_PINS=1，跳过（产物将要求 macOS 13+）"
else
    "$PYTHON" -m pip install -q --disable-pip-version-check "PySide6-Essentials==6.9.3"
    case "$APP_ARCH" in
        x86_64) NUMPY_URL="https://files.pythonhosted.org/packages/d0/97/ba2074e92b7befea137e77ea8471e768bbd87c339b7e8c9f5a931949f977/numpy-2.5.4-cp312-cp312-macosx_10_13_x86_64.whl" ;;
        arm64)  NUMPY_URL="https://files.pythonhosted.org/packages/ff/a9/bac826765e971d8e16e2064e9ac7525fd69b40ac17c905033a7f5442023f/numpy-2.5.4-cp312-cp312-macosx_11_0_arm64.whl" ;;
    esac
    # --no-deps：numpy 的依赖已经被 requirements 装好了，重装只换轮子本身。
    "$PYTHON" -m pip install -q --disable-pip-version-check \
        --force-reinstall --no-deps "$NUMPY_URL"
    "$PYTHON" -m pip install -q --disable-pip-version-check \
        "onnxruntime==1.19.0" "opencv-python==4.10.0.84"
    note "PySide6 6.9.3 / onnxruntime 1.19.0 / opencv 4.10.0.84 / numpy 老平台轮子"
    # 版本自证：pip 的 resolver 正常会把 shiboken6 一并降到 6.9.3，但一旦它没降而
    # PySide6-Essentials 降了，就是一个 ABI 不匹配的包——症状是运行时
    # "incompatible shiboken" 或直接 SIGSEGV，构建日志完全正常。宁可这里炸。
    "$PYTHON" - <<'EOF'
import sys
from importlib.metadata import version
pairs = {"PySide6-Essentials": "6.9.3", "shiboken6": "6.9.3"}
bad = []
for pkg, want in pairs.items():
    got = version(pkg)
    if got != want:
        bad.append(f"{pkg}={got}（应为 {want}）")
if bad:
    sys.exit("PySide6 配套版本不一致：" + "；".join(bad))
print("PySide6 配套版本自证通过：Essentials / shiboken6 均为 6.9.3")
EOF
fi

# ---------------------------------------------------------------------------
step 4/9 "校验 numpy 轮子没有 NEWLAPACK 符号"
# 直接读二进制，不信任 pip 的"已满足"判断。同版本换轮子是最容易静默失败的一步。
if [ "$SKIP_PINS" = "1" ]; then
    note "已跳过钉版，不做该校验"
else
    "$PYTHON" - <<'EOF'
import glob, os, sys
import numpy
sos = glob.glob(os.path.join(os.path.dirname(numpy.__file__), "_core", "_multiarray_umath*.so"))
if not sos:
    sys.exit("找不到 multiarray_umath，numpy 安装不完整")
data = open(sos[0], "rb").read()
if b"NEWLAPACK" in data:
    sys.exit(f"{sos[0]} 引用了 NEWLAPACK（装到了 macOS 13+ 的轮子），macOS 12 上会崩")
print("numpy OK:", sos[0])
EOF
fi
"$PYTHON" -m pip list 2>/dev/null \
    | grep -iE '^(PySide6|PyInstaller|onnxruntime|numpy|opencv)' | sed 's/^/      /' || true

# ---------------------------------------------------------------------------
step 5/9 "生成 .icns（从 assets/app.png，失败不阻塞）"
# spec 里"有 icns 就用"，没有就退化成默认图标；这里失败只是图标难看，不该挡出包。
set +e
rm -rf app.iconset && mkdir -p app.iconset
sips -z 16 16     assets/app.png --out app.iconset/icon_16x16.png     >/dev/null 2>&1
sips -z 32 32     assets/app.png --out app.iconset/icon_16x16@2x.png  >/dev/null 2>&1
sips -z 32 32     assets/app.png --out app.iconset/icon_32x32.png     >/dev/null 2>&1
sips -z 64 64     assets/app.png --out app.iconset/icon_32x32@2x.png  >/dev/null 2>&1
sips -z 128 128   assets/app.png --out app.iconset/icon_128x128.png   >/dev/null 2>&1
sips -z 256 256   assets/app.png --out app.iconset/icon_128x128@2x.png >/dev/null 2>&1
sips -z 256 256   assets/app.png --out app.iconset/icon_256x256.png   >/dev/null 2>&1
sips -z 512 512   assets/app.png --out app.iconset/icon_256x256@2x.png >/dev/null 2>&1
sips -z 512 512   assets/app.png --out app.iconset/icon_512x512.png   >/dev/null 2>&1
sips -z 1024 1024 assets/app.png --out app.iconset/icon_512x512@2x.png >/dev/null 2>&1
iconutil -c icns app.iconset -o assets/app.icns 2>/dev/null
set -e
if [ -f assets/app.icns ]; then note "icns 就绪：$(du -h assets/app.icns | cut -f1)"; else note "icns 生成失败，用默认图标"; fi

# ---------------------------------------------------------------------------
step 6/9 "PyInstaller 打包（.app）"
rm -rf build dist
"$PYTHON" -m PyInstaller --noconfirm --clean manggo-pro-client.spec
[ -d dist/ManggoProClient.app ] || die "没有产出 dist/ManggoProClient.app"
note "架构自证：$(lipo -archs dist/ManggoProClient.app/Contents/MacOS/ManggoProClient 2>/dev/null || echo unknown)"

# ---------------------------------------------------------------------------
step 7/9 "裁剪体积"
"$PYTHON" packaging/prune.py dist/ManggoProClient.app

# ---------------------------------------------------------------------------
# universal2 → 单架构减薄（2026-11-12）。PySide6 的 macOS 轮子是 universal2，
# Qt 每个框架里都同时塞着 arm64 + x86_64 两个切片；本应用单架构发布
# （arm64 工作流 native / Intel 工作流 Rosetta），另一份切片是纯死重。
# lipo -thin 之后的二进制由后面的 codesign 重新封印，封印在减薄之后算
# （顺序硬约束：prune → thin → 冒烟 → 签名 → 打包，签名后再动文件才会
# 报 "a sealed resource is missing or invalid"）。冒烟跑的就是减薄后的
# .app，减薄出问题在这步就会炸出来，不会带病上路。
# PyInstaller 产物（主程序/libpython/纯轮子如 numpy/onnxruntime）本来就是
# 单架构，lipo -info 显示 Non-fat，循环里自动跳过。
TARGET_ARCH="$(uname -m)"
THIN_COUNT=0
THIN_SAVED=0
# 减薄是纯优化，绝不能因为它炸掉整个构建：单文件操作全部容错，
# 出错只跳过该文件（保留 fat 原样），构建继续。
set +e
while IFS= read -r -d '' f; do
    INFO="$(/usr/bin/lipo -info "$f" 2>/dev/null || true)"
    case "$INFO" in
        *"are: "*)  # "Architectures in the fat file: ... are: ..." 才是 fat
            OLD_SIZE=$(stat -f%z "$f") || continue
            MODE="$(stat -f%Lp "$f")" || continue
            rm -f "$f.thin"
            if /usr/bin/lipo "$f" -thin "$TARGET_ARCH" -output "$f.thin" \
               && [ -s "$f.thin" ] \
               && chmod "$MODE" "$f.thin" \
               && NEW_SIZE=$(stat -f%z "$f.thin") \
               && [ "$NEW_SIZE" -lt "$OLD_SIZE" ]; then
                mv -f "$f.thin" "$f"
                THIN_COUNT=$((THIN_COUNT + 1))
                THIN_SAVED=$((THIN_SAVED + OLD_SIZE - NEW_SIZE))
            else
                rm -f "$f.thin"
                echo "thin: 跳过 ${f}（lipo/chmod 失败或无收益）"
            fi
            ;;
    esac
done < <(find dist/ManggoProClient.app -type f -print0)
set -e
# 自证：所有 Mach-O 主二进制仍在且可读（防 mv/chmod 把权限搞坏）
MAIN_BIN="dist/ManggoProClient.app/Contents/MacOS/ManggoProClient"
[ -x "$MAIN_BIN" ] || die "减薄后主程序不可执行：$MAIN_BIN"
note "lipo 减薄：$THIN_COUNT 个 fat 二进制 → ${TARGET_ARCH}，省 $((THIN_SAVED / 1048576)) MB"

note "app 体积：$(du -sh dist/ManggoProClient.app | cut -f1)"

# ---------------------------------------------------------------------------
step 8/9 "运行时冒烟（offscreen，强断言）"
# 为什么非做不可：Linux 分支（2026-11-05）踩过一次——spec 里的 strip 把 numpy 自带
# openblas 的段对齐弄坏，numpy 导不进来、OCR 全废，但主窗口照常起、进程照常常驻，
# 只看"没崩"就是假通过，残废包一路绿灯发出去。macOS 用的是同一份 spec，同样风险；
# 而 dmg/zip 一旦发出去没法召回。
APP_BIN="dist/ManggoProClient.app/Contents/MacOS/ManggoProClient"
[ -x "$APP_BIN" ] || die "找不到可执行文件：$APP_BIN"

# macOS 自带没有 GNU timeout，用后台进程 + sleep + kill 判"活满 N 秒"。
set +e
QT_QPA_PLATFORM=offscreen "$APP_BIN" >/tmp/mac-smoke.log 2>&1 &
SMOKE_PID=$!
sleep "$SMOKE_SECONDS"
if kill -0 "$SMOKE_PID" 2>/dev/null; then
    SMOKE_ALIVE=1
    kill "$SMOKE_PID" 2>/dev/null
    wait "$SMOKE_PID" 2>/dev/null
else
    SMOKE_ALIVE=0
fi
set -e

FAILED=0
if [ "$SMOKE_ALIVE" = "1" ]; then
    note "进程存活：${SMOKE_SECONDS}s 未退出"
else
    note "!! 进程提前退出（启动即崩）"
    FAILED=1
fi

if grep -qF 'entering event loop' /tmp/mac-smoke.log 2>/dev/null; then
    note "事件循环已进入"
else
    note "!! 日志里没有 'entering event loop'，启动没走完"
    FAILED=1
fi

for pat in \
    'Importing the numpy C-extensions failed' \
    'ELF load command address/offset not page-aligned' \
    'incompatible shiboken' \
    'No module named' \
    'warm-up failed'
do
    if grep -qF "$pat" /tmp/mac-smoke.log 2>/dev/null; then
        note "!! 命中致命特征：$pat"
        FAILED=1
    fi
done

# --- 环境豁免：辅助功能 / 输入监控授权（TCC）在 CI 上不可能拿到 ----------------
# 2026-11-05 首次真跑 Codemagic：冒烟报 2 条 [ERROR]，全是
#   [HOOK] mac CGEventTapCreate failed ... (accessibility_trusted=False)
#   [HOOK] mac hook NOT started ...
# 这不是包的问题——TCC 只能由用户在「系统设置 → 隐私与安全性」里手工点，
# 命令行写 TCC.db 要先关 SIP，CI 上做不到。
# 反过来，"权限被拒"本身是**正向证据**：能拿到 accessibility_trusted=False，
# 说明 pyobjc / Quartz / AX API 全部加载成功、代码真的走到了 CGEventTapCreate；
# 真缺模块的话日志里会是 No module named，已被上面的致命特征抓住且**不豁免**。
# 所以只豁免这两条 HOOK 权限类 ERROR，其余任何 [ERROR] 照旧算致命。
TCC_BLOCKED=0
if grep -qF 'accessibility_trusted=False' /tmp/mac-smoke.log 2>/dev/null; then
    TCC_BLOCKED=1
    note "环境限制：CI 无辅助功能授权（TCC 只能用户手动授予）"
    note "           已验证 AX API 可达；划词热键需真机首次运行授权后再验"
fi

ERRS=$(grep -cF '[ERROR]' /tmp/mac-smoke.log 2>/dev/null || true)
ERRS="${ERRS:-0}"
if [ "$TCC_BLOCKED" = "1" ] && [ "$ERRS" -gt 0 ] 2>/dev/null; then
    EXEMPT=$( (grep -F '[ERROR]' /tmp/mac-smoke.log \
        | grep -cE '\[HOOK\] mac (CGEventTapCreate failed|hook NOT started)') || true )
    ERRS=$( (grep -F '[ERROR]' /tmp/mac-smoke.log \
        | grep -vcE '\[HOOK\] mac (CGEventTapCreate failed|hook NOT started)') || true )
    note "豁免 $EXEMPT 条 HOOK 权限类 ERROR，剩余 $ERRS 条"
fi
if [ "${ERRS:-0}" -gt 0 ] 2>/dev/null; then
    note "!! 日志里有 $ERRS 条不可豁免的 [ERROR]："
    grep -F '[ERROR]' /tmp/mac-smoke.log \
        | grep -vE '\[HOOK\] mac (CGEventTapCreate failed|hook NOT started)' \
        | head -8 | sed 's/^/      /' || true
    FAILED=1
fi

if [ "$FAILED" -ne 0 ]; then
    printf '\n      ---- mac-smoke.log 尾部 ----\n'
    tail -25 /tmp/mac-smoke.log 2>/dev/null | sed 's/^/      /' || true
    die "冒烟未通过——这个 .app 装上去核心功能是坏的，不出包"
fi
if [ "$TCC_BLOCKED" = "1" ]; then
    note "冒烟通过：无不可豁免 ERROR，OCR / numpy 就绪（HOOK 仅缺系统授权）"
else
    note "冒烟通过：无 ERROR，OCR / 划词 / numpy 均就绪"
fi

# ---------------------------------------------------------------------------
step 9/9 "签名 + 生成安装包"
# 顺序硬约束：prune → 冒烟 → 签名 → 打包。签名后再删/改文件会破坏代码封印
# （codesign --verify 报 "a sealed resource is missing or invalid"），
# 而 mac 上"下载的 app 打不开"多半就是它。

# 只报告、不判定：构建机是 macOS 26，依赖又按 12 钉，"支持 12" 必须有实测值兜着。
INFO_PLIST="dist/ManggoProClient.app/Contents/Info.plist"
note "LSMinimumSystemVersion：$(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$INFO_PLIST" 2>/dev/null || echo '(未设置)')"
note "主程序 minos：$(otool -l "$APP_BIN" 2>/dev/null | awk '/minos /{print $2; exit}' || true)"

# 冒烟运行会在包内生成运行态文件（.app.pid / debug_app.log / manggo-bridge.json / history.sqlite3*），
# 必须在签名前清掉：否则被封印进 .app，把构建机的 PID/日志/库带给用户，运行时再写
# 还会让签名完整性失真。
find dist/ManggoProClient.app \( -name ".app.pid" -o -name "debug_app.log" -o -name "manggo-bridge.json" -o -name "history.sqlite3*" \) -delete 2>/dev/null || true

SIGN_B64="${MACOS_SIGN_P12_BASE64_B64:-${MACOS_SIGN_P12_BASE64:-}}"
if [ -n "$SIGN_B64" ] && [ -n "${MACOS_SIGN_P12_PASSWORD:-}" ]; then
    KEYCHAIN="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/manggo-sign.keychain-db"
    KC_PW="$(uuidgen)"
    security create-keychain -p "$KC_PW" "$KEYCHAIN"
    security set-keychain-settings -lut 3600 "$KEYCHAIN"
    security unlock-keychain -p "$KC_PW" "$KEYCHAIN"
    printf '%s' "$SIGN_B64" | base64 --decode > "${TMPDIR:-/tmp}/manggo-sign.p12"
    security import "${TMPDIR:-/tmp}/manggo-sign.p12" -k "$KEYCHAIN" -P "$MACOS_SIGN_P12_PASSWORD" -T /usr/bin/codesign
    rm -f "${TMPDIR:-/tmp}/manggo-sign.p12"
    security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$KC_PW" "$KEYCHAIN" >/dev/null
    security list-keychains -d user -s "$KEYCHAIN" login.keychain-db
    IDENTITY="$(security find-identity -p codesigning "$KEYCHAIN" | grep -oE '[0-9A-F]{40}' | head -1)"
    [ -n "$IDENTITY" ] || die "keychain 里没有可用签名身份"
    note "签名身份：${IDENTITY}（自签，固定身份可让 TCC 授权跨版本保留）"
    codesign --force --deep --timestamp=none --sign "$IDENTITY" dist/ManggoProClient.app
    security delete-keychain "$KEYCHAIN" || true
else
    # 正式包统一由 GitHub Actions「Build packages」用仓库 Secrets 的固定自签
    # 证书构建（见 packaging/SIGNING.md）。本地不再默认出 ad-hoc 包：它虽能
    # 过本机校验，但**每次构建身份都变**，用户三项 TCC 授权每次更新都失效。
    [ "${ALLOW_ADHOC_SIGN:-0}" = "1" ] || die "未提供 MACOS_SIGN_P12_BASE64 / MACOS_SIGN_P12_PASSWORD：正式安装包请触发 GitHub Actions Build packages（固定自签身份）；仅本机调试确需 ad-hoc 请设 ALLOW_ADHOC_SIGN=1"
    note "ALLOW_ADHOC_SIGN=1：退化为 ad-hoc 签名（仅供调试，TCC 授权每次更新会失效）"
    codesign --force --deep --timestamp=none --sign - dist/ManggoProClient.app
fi
codesign --verify --deep --strict --verbose=2 dist/ManggoProClient.app

# ---------------------------------------------------------------------------
# 打包（zip + dmg）：已在上面 step 9/9 里，签名之后立刻出包。
mkdir -p "$OUT_DIR"
ZIP="$OUT_DIR/ManggoProClient-${LABEL}.zip"
DMG="$OUT_DIR/ManggoProClient-${LABEL}.dmg"

# -y 保留符号链接（Qt 框架里有大量 symlink，不加会打出坏包）。
( cd dist && zip -9 -r -y "$OLDPWD/$ZIP" ManggoProClient.app >/dev/null )

rm -rf dmg-staging && mkdir dmg-staging
ditto dist/ManggoProClient.app dmg-staging/ManggoProClient.app
ln -s /Applications dmg-staging/Applications
# ULMO = LZMA 压缩的 dmg（macOS 10.15+ 可挂载），比默认 UDZO(zlib) 小
# 15-25%；只读分发场景没有兼容性代价（LSMinimumSystemVersion >= 12）。
# 失败自动回退 UDZO——压缩格式是优化，不值得为它炸构建。
if ! hdiutil create -volname "Manggo Pro Client" -srcfolder dmg-staging -ov -format ULMO "$DMG" >/dev/null 2>&1; then
    note "ULMO 失败，回退 UDZO"
    hdiutil create -volname "Manggo Pro Client" -srcfolder dmg-staging -ov -format UDZO "$DMG" >/dev/null
fi

printf '\n产物：\n'
for f in "$ZIP" "$DMG"; do
    printf '  %-52s %7s MiB  %s\n' \
        "$(basename "$f")" \
        "$(awk -v s="$(stat -f %z "$f")" 'BEGIN{printf "%.1f", s/1048576}')" \
        "$(shasum -a 256 "$f" | cut -c1-16)…"
done
printf '\n完成。上传：GITEE_TOKEN=xxx %s tools/release_gitee.py --version %s --assets %s\n' \
    "$PYTHON" "$VERSION" "$OUT_DIR"
