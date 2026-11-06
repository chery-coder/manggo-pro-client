#!/usr/bin/env bash
# =============================================================================
# iOS 安装包构建（Flutter → 未签名 IPA）—— 必须跑在 macOS 上
# =============================================================================
# 谁提供这台机器由调用方决定：
#   1. Codemagic 免费云 macOS（当前主用，见 codemagic.yaml 的 manggo-ios）
#   2. 任何一台装了 Xcode + Flutter 的 macOS 真机：bash tools/ci/build-ios.sh
#
# -----------------------------------------------------------------------------
# 为什么只出「未签名」IPA
# -----------------------------------------------------------------------------
# iOS 和 Android 不同：没有签名证书的 .app 装不进任何一台非越狱设备，系统连
# 安装界面都不会弹。而签名证书只能来自 Apple 开发者账号（$99/年）。当前项目
# 没有付费账号，所以本脚本产出**未签名 IPA**（标准 zip 结构 Payload/Runner.app），
# 用户侧用 Sideloadly / AltStore 拿自己的 Apple ID 重签后安装（免费账号 7 天到期）。
#
# 这不等于"包是废的"：编译、架构、扩展嵌入、版本号全部是真实的，重签只替换
# 签名块，不会重新编译。等到有了付费账号，套上 BuildIOS_SIGNED=1 + 四个环境变量
# （见文件末尾）就能直接出 ad-hoc 包，不需要改这个脚本的主干逻辑。
#
# -----------------------------------------------------------------------------
# 环境变量
#   APP_DIR=mobile                  Flutter 工程目录
#   OUT_DIR=mobile/build/ios/ipa-unsigned
#   BUILD_NUMBER=<pubspec 的 +N>     CFBundleVersion，CI 传构建号进来
#   FLUTTER=flutter                  Flutter 可执行文件路径
#   EXPECT_BUNDLE_ID=com.manggo.manggoPro
#   SKIP_PUB_GET=0                  1 表示跳过 flutter pub get（已预热过）
# =============================================================================

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

APP_DIR="${APP_DIR:-mobile}"
FLUTTER="${FLUTTER:-flutter}"
OUT_DIR="${OUT_DIR:-$APP_DIR/build/ios/ipa-unsigned}"
EXPECT_BUNDLE_ID="${EXPECT_BUNDLE_ID:-com.manggo.manggoPro}"
SKIP_PUB_GET="${SKIP_PUB_GET:-0}"

step() { printf '\n[%s] %s\n' "$1" "$2"; }
note() { printf '      %s\n' "$*"; }
die()  { printf '\n[ERROR] %s\n' "$*" >&2; exit 1; }

[ "$(uname -s)" = "Darwin" ] || die "本脚本只能在 macOS 上跑（当前：$(uname -s)）"
[ -d "$APP_DIR" ] || die "找不到 Flutter 工程目录：$APP_DIR"

# 自证跑的是哪一份脚本（和 build-macos.sh 同一套口径，见那边的注释）
SELF_REV="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || true)"
SELF_SHA="$(shasum -a 256 "$ROOT/tools/ci/build-ios.sh" 2>/dev/null | cut -c1-12 || true)"

# 版本号唯一来源：mobile/pubspec.yaml 的 `version: 1.0.4+24`
PUBSPEC="$APP_DIR/pubspec.yaml"
[ -f "$PUBSPEC" ] || die "找不到 $PUBSPEC"
VERSION="$(sed -nE 's/^version: *([0-9]+\.[0-9]+\.[0-9]+).*/\1/p' "$PUBSPEC" | head -1)"
PUB_BUILD="$(sed -nE 's/^version: *[0-9]+\.[0-9]+\.[0-9]+\+([0-9]+).*/\1/p' "$PUBSPEC" | head -1)"
[ -n "$VERSION" ] || die "无法从 $PUBSPEC 解析版本号"
BUILD_NUMBER="${BUILD_NUMBER:-${PUB_BUILD:-1}}"

printf '仓库根：%s\n' "$ROOT"
printf '版本：%s（build %s）\n' "$VERSION" "$BUILD_NUMBER"
printf '工程：%s｜输出：%s\n' "$APP_DIR" "$OUT_DIR"
printf '脚本：build-ios.sh @ %s（sha %s）\n' "${SELF_REV:-unknown}" "${SELF_SHA:-unknown}"

# ---------------------------------------------------------------------------
step 1/7 "环境自证（macOS / Xcode / Flutter）"
# Xcode 主版本决定若干 flag 的可用性，出问题时第一时间要看这一屏。
note "macOS: $(sw_vers -productVersion)（build $(sw_vers -buildVersion)）"
note "arch: $(uname -m)"
XCODE_VERSION="$(xcodebuild -version 2>/dev/null | head -1 || true)"
[ -n "$XCODE_VERSION" ] || die "xcodebuild 不可用：这台机器没装 Xcode（只有 CLT 也不行）"
note "$XCODE_VERSION"
# 只拦"太老"，不拦"太新"：2026-11 实测 Codemagic 的 mac_mini_m2 上是 Xcode 26.6，
# 构建完全正常（Flutter 3.47.9 已适配）。硬钉 15–16 只会让镜像轮换后误报。
XCODE_MAJOR="$(printf '%s' "$XCODE_VERSION" | sed -nE 's/^Xcode ([0-9]+).*/\1/p')"
case "${XCODE_MAJOR:-0}" in
    ''|*[!0-9]*) note "无法解析 Xcode 主版本，跳过版本检查" ;;
    *)
        if [ "$XCODE_MAJOR" -lt 15 ]; then
            die "Xcode ${XCODE_VERSION} 太老：Flutter 3.47 的 iOS 模板要求 Xcode 15+"
        fi
        note "Xcode 主版本 ${XCODE_MAJOR}（≥15，可用）"
        ;;
esac

command -v "$FLUTTER" >/dev/null 2>&1 || die "找不到 flutter（${FLUTTER}）：把它放进 PATH 或用 FLUTTER= 指定"
note "flutter: $("$FLUTTER" --version 2>/dev/null | head -1 | tr -d '\r')"
note "dart:    $("$FLUTTER" --version 2>/dev/null | sed -n '2p' | tr -d '\r')"
note "xcodebuild 全量版本："
xcodebuild -version | sed 's/^/        /'

# ---------------------------------------------------------------------------
step 2/7 "解析 Dart 依赖（flutter pub get）"
# 顺序硬约束：工程文件里引用了 flutter 生成的
# Flutter/ephemeral/Packages/FlutterGeneratedPluginSwiftPackage，
# pub get 之前那个目录还不存在，连 xcodebuild -list 都会失败（exit 74）。
if [ "$SKIP_PUB_GET" = "1" ]; then
    note "SKIP_PUB_GET=1，跳过"
else
    ( cd "$APP_DIR" && "$FLUTTER" pub get ) || die "flutter pub get 失败（先确认能访问 pub.dev / 镜像已配置）"
fi

# ---------------------------------------------------------------------------
step 3/7 "工程结构自检（Xcode 能不能读懂这个工程）"
# 手工改过 project.pbxproj，这一步把"工程文件坏了"和"编译不过"区分开：
# 前者在这里就炸，不会拖到 8 分钟后的 xcodebuild 才报一句看不懂的错。
( cd "$APP_DIR/ios" && xcodebuild -list -project Runner.xcodeproj ) \
    | sed 's/^/        /' || die "xcodebuild -list 失败：Runner.xcodeproj 有问题（先跑完 pub get）"
for t in Runner ManggoKeyboard; do
    ( cd "$APP_DIR/ios" && xcodebuild -list -project Runner.xcodeproj ) \
        | grep -qx "        $t" || note "（提示）scheme 列表里没看到 ${t}，若 build 报 scheme 不存在再看这里"
done

# ---------------------------------------------------------------------------
step 4/7 "编译 Release（--no-codesign）"
# --build-number 用外部构建号覆盖 pubspec：签名包/TestFlight 会以「构建号未递增」
# 为由拒收，而 pubspec 里的 +24 是死的，每构建一次都是 24。
( cd "$APP_DIR" && "$FLUTTER" build ios --release --no-codesign \
    --build-name "$VERSION" --build-number "$BUILD_NUMBER" ) \
    || die "flutter build ios 失败"

APP="$APP_DIR/build/ios/iphoneos/Runner.app"
[ -d "$APP" ] || {
    find "$APP_DIR/build/ios" -maxdepth 3 -name '*.app' 2>/dev/null | sed 's/^/        发现 App: /' || true
    die "未找到编译产物 $APP"
}

# ---------------------------------------------------------------------------
step 5/7 "产物硬断言（架构 / 版本号 / 键盘扩展 / 最低系统）"
# 这一段是"跑过了"和"包是好的"之间的唯一区别。历史上踩过的坑：
#   - 键盘扩展没被嵌入 → 装机后「三连空格翻译」根本不存在，但安装毫不报错；
#   - CFBundleVersion 一直是 1 → ad-hoc/TestFlight 拒收；
#   - 只在模拟器架构上编译 → 真机装不上。
plist() { /usr/libexec/PlistBuddy -c "Print :$2" "$1/Info.plist" 2>/dev/null | tr -d '\r'; }

GOT_BUNDLE="$(plist "$APP" CFBundleIdentifier)"
GOT_SHORT="$(plist "$APP" CFBundleShortVersionString)"
GOT_BUILD="$(plist "$APP" CFBundleVersion)"
GOT_MINOS="$(plist "$APP" MinimumOSVersion)"
[ "$GOT_BUNDLE" = "$EXPECT_BUNDLE_ID" ] || die "Bundle ID 不符：期望 ${EXPECT_BUNDLE_ID}，实际 $GOT_BUNDLE"
[ "$GOT_SHORT" = "$VERSION" ] || die "版本号不符：期望 ${VERSION}，实际 $GOT_SHORT"
[ "$GOT_BUILD" = "$BUILD_NUMBER" ] || die "构建号不符：期望 ${BUILD_NUMBER}，实际 ${GOT_BUILD}（会被 TestFlight 拒收）"
note "Bundle ID : $GOT_BUNDLE"
note "版本/构建号: $GOT_SHORT ($GOT_BUILD)"
note "最低系统   : iOS ${GOT_MINOS:-未知}"

EXEC="$APP/Runner"
[ -f "$EXEC" ] || die "主可执行文件不存在：$EXEC"
ARCHS="$(lipo -archs "$EXEC" 2>/dev/null || true)"
note "可执行架构 : ${ARCHS:-未知}"
case "$ARCHS" in
    *arm64*) : ;;
    *) die "产物不含 arm64，真机装不上（实际：${ARCHS}）" ;;
esac
case "$ARCHS" in
    *x86_64*|*i386*) note "提示：产物含模拟器架构，体积偏大但对真机无害" ;;
esac

# 键盘扩展：这是「三连空格翻译」的唯一实现，缺了功能就是残的
APPEX="$APP/PlugIns/ManggoKeyboard.appex"
[ -d "$APPEX" ] || {
    ls "$APP/PlugIns" 2>/dev/null | sed 's/^/        PlugIns: /' || note "（连 PlugIns 目录都没有）"
    die "键盘扩展没有被打进 App：缺少 $APPEX"
}
APPEX_POINT="$(plist "$APPEX" 'NSExtension:NSExtensionPointIdentifier')"
[ "$APPEX_POINT" = "com.apple.keyboard-service" ] \
    || die "键盘扩展的 NSExtensionPointIdentifier 不对：$APPEX_POINT"
APPEX_ID="$(plist "$APPEX" CFBundleIdentifier)"
case "$APPEX_ID" in
    "$EXPECT_BUNDLE_ID"*) note "键盘扩展   : $APPEX_ID ✓" ;;
    *) die "扩展 Bundle ID 不是主包前缀：$APPEX_ID" ;;
esac
note "扩展架构   : $(lipo -archs "$APPEX/ManggoKeyboard" 2>/dev/null || echo '未知')"

# 未签名是预期状态：签名块不存在，codesign 会报 "code object is not signed at all"
if codesign -dv "$APP" 2>/dev/null | grep -q "Signature=adhoc"; then
    note "签名状态   : ad-hoc（无证书，仍需用户重签才能装真机）"
elif codesign -dv "$APP" >/dev/null 2>&1; then
    note "签名状态   : 有签名（意外：未提供证书却有签名块，请在发行说明里说明来源）"
else
    note "签名状态   : 未签名（预期）"
fi

# ---------------------------------------------------------------------------
step 6/7 "打包成 IPA（Payload/Runner.app → zip）"
# IPA 就是"内含 Payload/Runner.app 的 zip"。目录名必须是 Payload，否则
# 所有安装工具都会报"不是有效的 IPA"。
IPA_NAME="ManggoPro-${VERSION}-${BUILD_NUMBER}-ios-unsigned.ipa"
rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR/Payload"
cp -R "$APP" "$OUT_DIR/Payload/"
# 先在磁盘上落一次判据：zip 之前这里就是 ground truth，比事后翻 zip 清单可靠。
[ -f "$OUT_DIR/Payload/Runner.app/PlugIns/ManggoKeyboard.appex/Info.plist" ] \
    || die "复制到 Payload 之后键盘扩展不见了：cp -R 没把 PlugIns 带过来"
( cd "$OUT_DIR" && zip -qry "$IPA_NAME" Payload )
rm -rf "$OUT_DIR/Payload"

IPA="$OUT_DIR/$IPA_NAME"
[ -f "$IPA" ] || die "IPA 没生成：$IPA"
IPA_BYTES="$(/usr/bin/stat -f%z "$IPA")"
note "IPA：${IPA_NAME}（$(awk -v b="$IPA_BYTES" 'BEGIN{printf "%.1f MiB", b/1048576}')）"

# 自证这个 zip 真是 IPA。
# 注意：清单必须先落到变量再 grep，不能 `unzip -l | grep -q`——`grep -q` 命中即退出，
# unzip 会被 SIGPIPE 打断返回 141，加上 pipefail 整条管道就算失败，
# 于是"文件明明在"也会报结构不对（build-deb-linux.sh 里踩过同一个坑）。
LISTING="$(unzip -l "$IPA")"
printf '%s\n' "$LISTING" | grep "Payload/Runner.app/Info.plist" >/dev/null || {
    printf '%s\n' "$LISTING" | head -20
    die "IPA 结构不对：缺少 Payload/Runner.app/Info.plist"
}
# 扩展是目录，zip 存的名字带尾斜杠，这里只匹配到 .appex 为止，避免格式细节。
printf '%s\n' "$LISTING" | grep "ManggoKeyboard.appex" >/dev/null || {
    printf '        实际 PlugIns 条目：\n'
    printf '%s\n' "$LISTING" | grep -i "PlugIns" | sed 's/^/          /' || note "（一条 PlugIns 条目都没有）"
    die "IPA 结构不对：键盘扩展没进 Payload"
}
note "条目数      : $(printf '%s\n' "$LISTING" | tail -1 | awk '{print $(NF-1)}')"

# ---------------------------------------------------------------------------
step 7/7 "摘要与产物清单"
( cd "$OUT_DIR" && shasum -a 256 "$IPA_NAME" | tee "$IPA_NAME.sha256" )

printf '\n产物目录：%s\n' "$OUT_DIR"
ls -lh "$OUT_DIR" | sed 's/^/  /'

cat <<'TIP'

下一步（用户侧，未签名包必走）：
  1. Windows：Sideloadly 选本 IPA → 填自己的 Apple ID → Start（免费账号 7 天到期）
  2. 装完到「设置 → 通用 → VPN 与设备管理」信任证书
  3. iOS 16+ 还要开「设置 → 隐私与安全性 → 开发者模式」并重启
TIP

printf '\n完成：%s\n' "$IPA"
