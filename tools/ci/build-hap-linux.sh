#!/usr/bin/env bash
# =============================================================================
# Manggo Pro · HarmonyOS NEXT（原生 ArkTS / ArkUI）HAP 构建脚本
# 一份脚本、两处复用：
#   - 自备 Linux 主机：直接执行 ./tools/ci/build-hap-linux.sh（推荐路径）
#   - Gitee Go 云端：.workflow/harmony-hap.yml 的 commands 只做 env 透传 + 调用本脚本
# 两边跑的是同一份构建逻辑，差异只在执行环境。
# =============================================================================
#
# Usage:
#   ./tools/ci/build-hap-linux.sh [选项]
#
#   --build-mode <release|debug>   构建模式（默认 release）
#   --cli-url <url>                Command Line Tools 包地址
#                                  （支持 .zip / .tar.gz / .tgz / .aa 分片）
#   --dist-dir <dir>               产物输出目录（默认 <仓库根>/mobile/harmony/dist）
#   --skip-ohpm-install            跳过 ohpm install --all（复用已有 oh_modules，加速重编）
#   --force-download               即使 CLI 已解压也重新下载
#   --product <name>               hvigor 的 product 名（默认 default）
#   --work-dir <dir>               CLI 下载/解压目录（默认 $HOME/ohos-sdk）
#   -h, --help                     显示本帮助
#
# 示例：
#   # 最小用法（默认社区镜像 5.0.13.200，自带 sha256 校验）
#   ./tools/ci/build-hap-linux.sh
#
#   # 出 debug 包 + 复用上次的 CLI 与 ohpm 缓存
#   ./tools/ci/build-hap-linux.sh --build-mode debug --skip-ohpm-install
#
#   # 换国内镜像的 CLI 包（官方 Linux 包是 .zip）
#   HARMONYOS_CLI_SHA256='' ./tools/ci/build-hap-linux.sh \
#       --cli-url 'https://<国内可直连地址>/commandline-tools-linux-x64-5.0.13.200.zip'
#
#   # 排障：留全量日志
#   bash -x tools/ci/build-hap-linux.sh 2>&1 | tee build-hap.log
#
# 环境变量（都有默认值，默认值与 .workflow/harmony-hap.yml 的 variables: 段逐字一致）：
#   HARMONYOS_CLI_URL        CLI 包地址。默认 = 社区镜像 5.0.13.200 的第一个分片 .tar.gz.aa；
#                            脚本会自动接着下 .ab / .ac … 直到 404，再按序拼成完整包
#   HARMONYOS_CLI_SHA256     完整包的 sha256（分片拼接后的整体哈希）。非空才校验。
#                            换了 CLI_URL 必须同步换它，或显式置空跳过校验
#   HARMONY_SDK_VERSION      期望的 CLI 代次，仅用于日志自证（默认 5.0.13.200，5.0.x 一代）
#   HARMONY_BUILD_MODE       release / debug（默认 release）
#   HARMONY_OHPM_REGISTRY    ohpm 源（默认 https://repo.harmonyos.com/ohpm/）
#   HARMONY_P12_BASE64       以下 6 个齐全才注入签名，缺一个就出未签名 HAP（不可安装）
#   HARMONY_P12_PASSWORD
#   HARMONY_KEY_PASSWORD
#   HARMONY_KEY_ALIAS
#   HARMONY_CER_BASE64
#   HARMONY_P7B_BASE64
#   HARMONY_SIGN_ALG         签名算法（默认由 harmony_signing.py 决定：SHA256withECDSA）
#
# 其他非 variables 键的环境变量：HARMONY_DIR（工程目录）、DIST_DIR、WORK_DIR、PRODUCT、
#   MIN_DISK_GB（磁盘警告阈值，默认 60，只警告不退出）、JAVA_VERSION_MIN（默认 17）、
#   KEEP_SIGNING_MATERIALS（默认 0，构建结束即清理签名材料）
#
# 安全约定：
#   仓库里不放 .p12 / .cer / .p7b / 密码 / SDK 二进制 / .hap；
#   mobile/harmony/build-profile.json5 必须保持 "signingConfigs": []。
#   签名材料只在本次执行内 base64 解码到 mobile/harmony/signing/（已被 .gitignore 忽略），
#   由 tools/ci/harmony_signing.py 改写该副本后编译。本脚本不做 commit / push。
#
# 与云端 CI 的关键差异（务必知道）：
#   云端工作区是一次性的，改坏了无所谓；自备主机的改动会留在你的工作树里。
#   因此本脚本在注入签名前把 build-profile.json5 备份到 WORK_DIR，退出时还原，
#   保证仓库提交值永远是 "signingConfigs": []。
#   已显式处理 INT / TERM / HUP 三个信号：收到 Ctrl-C、`kill`、终端关闭时，会先把
#   build-profile.json5 还原、清掉签名材料，然后再退出（不会把注入态和私钥留在工作区）。
#   唯一拦不住的是 `kill -9`（SIGKILL）与断电——这两种情况请手工执行
#   `git checkout -- mobile/harmony/build-profile.json5 && rm -rf mobile/harmony/signing`。
#   签名材料默认也在退出时清掉（KEEP_SIGNING_MATERIALS=1 可保留）。
#
# 幂等：
#   CLI 已存在且 hvigorw 可执行时跳过下载与解压（--force-download / FORCE_DOWNLOAD=1 强制重下）；
#   ohpm 依赖可用 --skip-ohpm-install 复用缓存。重复执行不会重复下载 ~2GB 的 CLI。
#
# 如实说明：
#   编写本脚本的机器是 Windows（无 Linux 主机、无 HarmonyOS SDK），
#   脚本只做过 bash -n 语法检查、逐行走查，以及「信号收尾 / xtrace 不泄露密钥」
#   两组 shell 语义实验，**没有在任何真实 Linux 主机上跑过完整构建**。
# =============================================================================

# 刻意不加 -u：未配置的签名变量需要展开成空串，而不是直接报 unbound variable。
set -eo pipefail
set -E                      # 让 ERR trap 在函数/子 shell 内也生效

# -----------------------------------------------------------------------------
# 0. 通用工具函数
# -----------------------------------------------------------------------------
STAGE_NO=0
STAGE_TOTAL=9
STAGE_NAME='(未开始)'

info() { echo "  -  $*"; }
ok()   { echo "  OK $*"; }
warn() { echo "  !! $*"; }
err()  { echo "  XX $*" >&2; }

# 帮助文本 = 文件头里 "# Usage:" 到下一个 "# =====" 之间的注释。
# 刻意不用写死行号的 sed -n '10,79p'：文件头一改动行号就漂，帮助会截断或带上无关内容。
usage() {
  awk '
    /^# Usage:/ { on = 1 }
    on && /^# =====/ { exit }
    on { sub(/^# ?/, ""); print }
  ' "$0"
}

# 阶段标号：[n/9] 说明
stage() {
  STAGE_NO=$((STAGE_NO + 1))
  STAGE_NAME="$1"
  echo ''
  echo "########## [${STAGE_NO}/${STAGE_TOTAL}] ${STAGE_NAME} ##########"
}

# 失败时打印可定位的信息（不吞掉原始错误）
ERROR_BANNER_PRINTED=0
on_error() {
  local exit_code=$?
  local line_no=$1
  # 幂等：cleanup_on_exit 的 return 非 0 也会触发 ERR trap，不能再打第二条横幅
  if [ "${ERROR_BANNER_PRINTED:-0}" = '1' ]; then
    return 0
  fi
  ERROR_BANNER_PRINTED=1
  echo '' >&2
  echo '==================== 构建中断 ====================' >&2
  echo "阶段: [${STAGE_NO}/${STAGE_TOTAL}] ${STAGE_NAME}" >&2
  echo "位置: 第 ${line_no} 行   退出码: ${exit_code}" >&2
  echo '排查建议:' >&2
  echo "  1) 重跑并留日志: bash -x $0 2>&1 | tee build-hap.log" >&2
  echo "     注意：脚本已在签名相关赋值与处理段临时关闭 xtrace，正常路径的日志不含密码 / 私钥；" >&2
  echo "     但 bash -x 仍可能在下游命令（hvigorw / python 调用）的实参里暴露路径，贴日志前请先自查。" >&2
  echo "  2) CLI 目录: ${CLI_ROOT:-未设置}（解压结构不对就删掉重跑）" >&2
  echo "  3) 产物目录: ${DIST_DIR:-未设置}" >&2
  echo '===================================================' >&2
}
trap 'on_error $LINENO' ERR

# 退出收尾：还原 build-profile.json5、清理签名材料（自备主机的必要保护，见文件头说明）
cleanup_on_exit() {
  local rc=$?
  # 收尾阶段必须退出 ERR trap 的影响范围：本函数最后 return 非 0 会再触发一次 ERR，
  # 结果是同一次失败打两条「构建中断」横幅（第二条行号恒为 1，纯噪音）。
  trap - ERR
  set +e
  # 只在「本次真的注入过」时还原。否则 WORK_DIR 里若躺着一份上次异常退出遗留的旧备份，
  # 会把用户当前对 build-profile.json5 的改动覆盖掉——那是比不还原更糟的事。
  if [ -n "${BP_BACKUP:-}" ] && [ -f "${BP_BACKUP:-}" ]; then
    if [ "${INJECTED:-0}" = '1' ]; then
      if mv -f "$BP_BACKUP" "${HARMONY_DIR:-mobile/harmony}/build-profile.json5" 2>/dev/null; then
        echo "  OK 已还原 build-profile.json5（提交值保持 \"signingConfigs\": []）"
      else
        echo "  !! 还原 build-profile.json5 失败，请手工执行: git checkout -- mobile/harmony/build-profile.json5" >&2
      fi
    else
      warn "发现上一次异常退出遗留的备份 ${BP_BACKUP}（本次未注入签名）"
      warn '  已删除该旧备份，不动你当前的 build-profile.json5；如无把握请 diff 一下再提交'
      rm -f "$BP_BACKUP" 2>/dev/null || true
    fi
  fi
  if [ "${SIGNED:-0}" = '1' ] && [ "${KEEP_SIGNING_MATERIALS:-0}" != '1' ] && [ -n "${SIGN_DIR:-}" ]; then
    rm -rf "$SIGN_DIR" 2>/dev/null || true
    echo "  OK 已清理 $SIGN_DIR（签名材料只在构建期间存在；设 KEEP_SIGNING_MATERIALS=1 可保留）"
  fi
  # 失败横幅只打一次：正常失败走 on_error；被信号打断（未经过 ERR trap）在这里补一条
  if [ "$rc" -ne 0 ] && [ "${ERROR_BANNER_PRINTED:-0}" != '1' ]; then
    echo '' >&2
    echo '==================== 构建中断 ====================' >&2
    echo "阶段: [${STAGE_NO}/${STAGE_TOTAL}] ${STAGE_NAME}   退出码: ${rc}（非 ERR 路径：显式 exit / 信号）" >&2
    echo '===================================================' >&2
  fi
  return "$rc"
}
trap cleanup_on_exit EXIT

# 显式把信号翻译成 exit，确保 EXIT trap 一定执行。
# 默认行为下 SIGTERM / SIGHUP 直接终止进程、**不触发 EXIT trap**——CI 取消、容器超时、
# 关终端都会走到这条路上，结果就是签名注入后的 build-profile.json5 留在注入态、
# 私钥材料残留工作区。翻译成 exit 之后就一定会经过 cleanup_on_exit。
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

# $1 >= $2 ？（版本号比较；刻意不用 `| head -1`，pipefail 下上游 SIGPIPE 会污染判定）
version_ge() {
  local a=$1 b=$2 lowest=''
  lowest="$(printf '%s\n' "$b" "$a" | sort -V | sed -n '1p' || true)"
  if [ "$lowest" = "$b" ]; then
    return 0
  fi
  return 1
}

# 从 json / json5 里取一个字符串字段的值（不依赖 python；文件单行多行都能取）。
# 只用第一条匹配：这些配置里同一个键不会重复出现。
json_field() {
  local file=$1 key=$2 out=''
  [ -f "$file" ] || return 1
  out="$(tr -d '\r' < "$file" | tr '\n' ' ' \
    | grep -o "\"${key}\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" \
    | sed -n '1p' | sed -e 's/.*:[[:space:]]*"//' -e 's/"$//' || true)"
  [ -n "$out" ] || return 1
  printf '%s' "$out"
}

# 去掉行注释后再判断，避免「注释里提到包名」被误判成真声明。
json5_grep() {
  local file=$1 pattern=$2
  [ -f "$file" ] || return 1
  sed -E 's@(^|[^:])//.*$@\1@' "$file" | grep -q -- "$pattern"
}

# -----------------------------------------------------------------------------
# 1. 参数与环境变量（默认值与 yml variables: 段逐字一致）
# -----------------------------------------------------------------------------
# 仓库根自动定位：脚本可能被从任意 cwd 调用（本地直接跑 / Gitee Go 在仓库根跑）
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

# —— 以下 5 个键与 .workflow/harmony-hap.yml 的 variables: 段一一对应、值完全相同 ——
HARMONYOS_CLI_URL="${HARMONYOS_CLI_URL:-https://github.com/ErBWs/ohos-sdk/releases/download/5.0.13.200/ohos-sdk-linux-amd64.tar.gz.aa}"
# 默认值 = ohos-sdk-linux-amd64.tar.gz.aa + .ab 按序拼接后的整体 sha256
# （取自同 Release 的 ohos-sdk-linux-amd64.tar.gz.sha256）
HARMONYOS_CLI_SHA256="${HARMONYOS_CLI_SHA256:-0440e2a137542dd4066761efe0b9cf4e06cc1bc73ff85872774026f813e10b4f}"
HARMONY_SDK_VERSION="${HARMONY_SDK_VERSION:-5.0.13.200}"
HARMONY_BUILD_MODE="${HARMONY_BUILD_MODE:-release}"
HARMONY_OHPM_REGISTRY="${HARMONY_OHPM_REGISTRY:-https://repo.harmonyos.com/ohpm/}"

# —— 非 variables 键（工程/路径/阈值），也都有默认值 ——
PRODUCT="${PRODUCT:-default}"
WORK_DIR="${WORK_DIR:-$HOME/ohos-sdk}"
HARMONY_DIR="${HARMONY_DIR:-$REPO_ROOT/mobile/harmony}"
DIST_DIR="${DIST_DIR:-}"
SKIP_OHPM_INSTALL="${SKIP_OHPM_INSTALL:-0}"
FORCE_DOWNLOAD="${FORCE_DOWNLOAD:-0}"
MIN_DISK_GB="${MIN_DISK_GB:-60}"
JAVA_VERSION_MIN="${JAVA_VERSION_MIN:-17}"
KEEP_SIGNING_MATERIALS="${KEEP_SIGNING_MATERIALS:-0}"

# 签名相关：这里**刻意不做 `VAR="${VAR:-}"` 归一化赋值**。
# 脚本没有开 `set -u`，未定义的变量展开就是空串，语义上不需要归一化；而归一化赋值语句
# 在 `bash -x` 下会被 trace 成 `+ HARMONY_P12_PASSWORD=<明文>`，把密码直接写进日志——
# 这是比"少一层兜底"严重得多的风险。因此全文对这些变量一律用 `${VAR:-}` 形式引用。
HARMONY_SIGN_ALG="${HARMONY_SIGN_ALG:-}"

# -----------------------------------------------------------------------------
# 2. 命令行参数覆盖（优先于环境变量）
# -----------------------------------------------------------------------------
# 需要取值的选项：确保后面还有参数
need_value() {
  if [ $# -lt 2 ]; then
    err "选项 $1 缺少取值"
    exit 2
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    --build-mode)
      need_value "$@"; HARMONY_BUILD_MODE="$2"; shift 2 ;;
    --build-mode=*)
      HARMONY_BUILD_MODE="${1#*=}"; shift ;;
    --cli-url)
      need_value "$@"; HARMONYOS_CLI_URL="$2"; shift 2 ;;
    --cli-url=*)
      HARMONYOS_CLI_URL="${1#*=}"; shift ;;
    --dist-dir)
      need_value "$@"; DIST_DIR="$2"; shift 2 ;;
    --dist-dir=*)
      DIST_DIR="${1#*=}"; shift ;;
    --skip-ohpm-install)
      SKIP_OHPM_INSTALL=1; shift ;;
    --force-download)
      FORCE_DOWNLOAD=1; shift ;;
    --product)
      need_value "$@"; PRODUCT="$2"; shift 2 ;;
    --product=*)
      PRODUCT="${1#*=}"; shift ;;
    --work-dir)
      need_value "$@"; WORK_DIR="$2"; shift 2 ;;
    --work-dir=*)
      WORK_DIR="${1#*=}"; shift ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      err "未知参数: $1"
      usage
      exit 2 ;;
  esac
done

case "$HARMONY_BUILD_MODE" in
  release|debug) : ;;
  *)
    err "--build-mode / HARMONY_BUILD_MODE 只接受 release 或 debug，收到: $HARMONY_BUILD_MODE"
    exit 2 ;;
esac

# 路径归一成绝对路径（打印产物绝对路径、以及 cp/sha256sum 都需要稳定路径）
abs_path() {
  case "$1" in
    /*) printf '%s' "$1" ;;
    *)  printf '%s' "$REPO_ROOT/$1" ;;
  esac
}
WORK_DIR="$(abs_path "$WORK_DIR")"
HARMONY_DIR="$(abs_path "$HARMONY_DIR")"
if [ -z "$DIST_DIR" ]; then
  DIST_DIR="$HARMONY_DIR/dist"
else
  DIST_DIR="$(abs_path "$DIST_DIR")"
fi

CLI_ROOT="$WORK_DIR/command-line-tools"
DOWNLOAD_DIR="$WORK_DIR/downloads"
# hvigor 的产物目录随 product 变化：entry/build/<product>/outputs/<product>/。
# 早期版本这里写死 default，导致 --product foo 时"编译成功却收集不到产物"直接判失败。
OUT_DIR="$HARMONY_DIR/entry/build/${PRODUCT}/outputs/${PRODUCT}"
SIGN_DIR="$HARMONY_DIR/signing"
BP_FILE="$HARMONY_DIR/build-profile.json5"
# build-profile.json5 的备份放 WORK_DIR（不进仓库工作树），退出时由 EXIT trap 还原
BP_BACKUP="$WORK_DIR/.build-profile.json5.pre-sign.bak"

SIGNED=0
INJECTED=0          # 只有本次真的把备份刷成"当前内容"并注入过，才允许还原（见 cleanup_on_exit）
SUFFIX=''           # 产物文件名后缀 signed / unsigned，收集阶段按实际文件名判定
SHARD_NO_SHA=0      # 分片模式且未配 sha256 → 无法确认分片齐全，解压失败时要重复提醒
BUILD_RC=0
HVIGOR_VER='未知'
GLIBC_VER='未知'
JAVA_VER='未知'
NODE_VER='未知'
HAP_COUNT=0
DEST_HAP=''
HAP_SIZE_BYTES=0
HAP_SIZE_HUMAN=''
HAP_SHA256=''
START_SECONDS=$SECONDS
START_TS="$(date -u '+%Y-%m-%dT%H:%M:%SZ' 2>/dev/null || echo 未知)"
# 构建号：Gitee Go 下用流水线系统变量，自备主机下用时间戳
BUILD_NO="${GITEE_PIPELINE_BUILD_NUMBER:-$(date '+%Y%m%d%H%M%S')}"

cd "$REPO_ROOT"
echo '============================================================================='
echo ' Manggo Pro · HarmonyOS NEXT HAP 构建（tools/ci/build-hap-linux.sh）'
echo '============================================================================='
info "仓库根（自动定位）: $REPO_ROOT"
info "工程目录          : $HARMONY_DIR"
info "工作目录          : $WORK_DIR"
info "产物目录          : $DIST_DIR"
info "构建参数          : mode=$HARMONY_BUILD_MODE product=$PRODUCT 构建号=$BUILD_NO"
info "CLI 来源          : $HARMONYOS_CLI_URL"
info "期望 CLI 代次     : $HARMONY_SDK_VERSION"
info "开始时间          : $START_TS"

# =============================================================================
# [1/9] 构建节点自证
# =============================================================================
stage '构建节点自证（架构 / 磁盘 / 内存 / CPU / glibc）'

mkdir -p "$WORK_DIR"
uname -a || true
echo "CPU 核数: $(nproc 2>/dev/null || echo unknown)"
free -h || true
echo '---- 磁盘（CLI 包约 1.94 GiB，解压后体积更大；云端磁盘规格未公开，本地主机自己看）----'
df -h "$WORK_DIR" || true

# 裸机适配：云端镜像是固定 CentOS 8.3 x86_64，本机什么架构都可能，必须先卡死
ARCH="$(uname -m)"
case "$ARCH" in
  x86_64|amd64) ok "架构 $ARCH 匹配（HarmonyOS Command Line Tools 只有 Linux x64 版）" ;;
  *)
    err "架构是 $ARCH，但 HarmonyOS Command Line Tools 只提供 Linux x86_64 版本"
    err '请换一台 x86_64 的 Linux 主机（ARM 主机无法用官方 CLI 出包）'
    exit 1 ;;
esac

AVAIL_KB="$(df -Pk "$WORK_DIR" 2>/dev/null | awk 'NR==2 {print $4}' || true)"
AVAIL_GB=0
if [ -n "${AVAIL_KB:-}" ]; then
  AVAIL_GB=$((AVAIL_KB / 1024 / 1024))
fi
info "工作目录可用空间: ${AVAIL_GB} GB（建议 >= ${MIN_DISK_GB} GB）"
if [ "$AVAIL_GB" -lt "$MIN_DISK_GB" ]; then
  # 只警告不退出：用户的机器可能刚好够用，直接退出会挡住本来能成功的构建
  warn "磁盘偏小（${AVAIL_GB} GB < ${MIN_DISK_GB} GB）。这里只警告不退出。"
  warn '若后续卡在解压或编译阶段，先怀疑磁盘：清理 WORK_DIR、或用 --work-dir 指到大分区'
else
  ok '磁盘看起来够用'
fi

# 裸机适配：CLI 要求 glibc >= 2.28（CentOS 7 / Ubuntu 18.04 不满足）
GLIBC_RAW="$(ldd --version 2>&1 | sed -n '1p' || true)"
info "ldd 输出: ${GLIBC_RAW}"
GLIBC_VER="$(printf '%s' "$GLIBC_RAW" | grep -oE '[0-9]+\.[0-9]+' | sed -n '1p' || true)"
if [ -z "${GLIBC_VER:-}" ]; then
  warn 'glibc 版本解析失败（上面的 ldd 输出请人工判断；脚本不因此退出）'
  GLIBC_VER='未知'
elif version_ge "$GLIBC_VER" '2.28'; then
  ok "glibc ${GLIBC_VER} >= 2.28"
else
  err "glibc ${GLIBC_VER} < 2.28，不满足 HarmonyOS Command Line Tools 的运行要求"
  err 'CentOS 7（2.17）/ Ubuntu 18.04（2.27）属于这种情况，请换 CentOS 8+ / Ubuntu 20.04+ / Debian 11+'
  exit 1
fi

# =============================================================================
# [2/9] 基础工具检查
# =============================================================================
stage '基础工具检查（含 JDK 版本）'

for t in curl tar sha256sum gzip; do
  if command -v "$t" >/dev/null 2>&1; then
    ok "$t -> $(command -v "$t")"
  else
    err "缺少 $t：下载 / 解压 / 校验都需要它"
    err '安装示例：sudo apt install -y curl tar coreutils gzip  |  sudo dnf install -y curl tar coreutils gzip'
    exit 1
  fi
done

if command -v unzip >/dev/null 2>&1; then
  ok "unzip -> $(command -v unzip)"
else
  warn '未找到 unzip：仅当 CLI 包是 .zip（华为官方包）时才必需'
  # 裸机适配：云端镜像是 CentOS（yum），本机可能是 apt/dnf/zypper/pacman
  PKG_MGR=''
  for m in dnf yum apt-get zypper pacman; do
    if command -v "$m" >/dev/null 2>&1; then PKG_MGR="$m"; break; fi
  done
  if [ -n "$PKG_MGR" ]; then
    warn "尝试用 $PKG_MGR 安装 unzip（可能失败，失败不致命）"
    case "$PKG_MGR" in
      dnf|yum) "$PKG_MGR" install -y unzip >/tmp/manggo-pkg.log 2>&1 || true ;;
      apt-get) ( sudo apt-get update && sudo apt-get install -y unzip ) >/tmp/manggo-pkg.log 2>&1 || true ;;
      zypper)  sudo zypper install -y unzip >/tmp/manggo-pkg.log 2>&1 || true ;;
      pacman)  sudo pacman -S --noconfirm --needed unzip >/tmp/manggo-pkg.log 2>&1 || true ;;
    esac
    tail -n 5 /tmp/manggo-pkg.log 2>/dev/null || true
    if command -v unzip >/dev/null 2>&1; then
      ok "unzip 已安装 -> $(command -v unzip)"
    else
      warn 'unzip 仍不可用：本次只能用 .tar.gz / .tgz 形式的 CLI 包'
    fi
  else
    warn '未识别包管理器：如需 .zip 包请手工安装 unzip'
  fi
fi

# 签名注入脚本是纯标准库 Python
if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  PY=""
fi
info "签名注入解释器: ${PY:-未找到（若有签名变量，将跳过签名）}"

# 裸机适配：JDK 必须 >= 17（云端镜像由插件钉死，本机必须自己检查）
if ! command -v java >/dev/null 2>&1; then
  err "没有找到 java：hvigor 构建 HAP 需要 JDK >= ${JAVA_VERSION_MIN}"
  err '安装示例：'
  err '  Debian/Ubuntu : sudo apt update && sudo apt install -y openjdk-17-jdk-headless'
  err '  RHEL/CentOS   : sudo dnf install -y java-17-openjdk-devel   # 老系统用 yum'
  err '  openSUSE      : sudo zypper install -y java-17-openjdk-devel'
  err '  Arch          : sudo pacman -S --needed jdk17-openjdk'
  exit 1
fi
JAVA_RAW="$(java -version 2>&1 | sed -n '1p' || true)"
info "java -version: ${JAVA_RAW}"
JAVA_PARSED="$(printf '%s' "$JAVA_RAW" | sed -n 's/.*version "\([^"]*\)".*/\1/p' || true)"
if [ -z "${JAVA_PARSED:-}" ]; then
  JAVA_PARSED="$(printf '%s' "$JAVA_RAW" | grep -oE '[0-9]+(\.[0-9]+)*' | sed -n '1p' || true)"
fi
if [ -z "${JAVA_PARSED:-}" ]; then
  err "无法从 '${JAVA_RAW}' 解析 Java 版本号，请人工确认是 JDK ${JAVA_VERSION_MIN} 及以上"
  exit 1
fi
JAVA_MAJOR="${JAVA_PARSED%%.*}"
if [ "$JAVA_MAJOR" = '1' ]; then          # 1.8.0_392 -> 8
  JAVA_MAJOR="$(printf '%s' "$JAVA_PARSED" | cut -d. -f2)"
fi
JAVA_VER="$JAVA_PARSED"
if [ "${JAVA_MAJOR:-0}" -lt "$JAVA_VERSION_MIN" ] 2>/dev/null; then
  err "Java 版本 ${JAVA_PARSED} 低于要求的 ${JAVA_VERSION_MIN}"
  err '装了多个 JDK 时，用 JAVA_HOME 并把 $JAVA_HOME/bin 放到 PATH 前面，再重跑'
  exit 1
fi
ok "Java ${JAVA_PARSED} >= ${JAVA_VERSION_MIN}"

if [ -n "${JAVA_HOME:-}" ] && [ -d "${JAVA_HOME:-}" ]; then
  ok "JAVA_HOME=$JAVA_HOME"
else
  JAVA_BIN_PATH="$(command -v java 2>/dev/null || true)"
  if [ -n "${JAVA_BIN_PATH:-}" ]; then
    JAVA_REAL="$(readlink -f "$JAVA_BIN_PATH" 2>/dev/null || printf '%s' "$JAVA_BIN_PATH")"
    JAVA_HOME="$(dirname "$(dirname "$JAVA_REAL")")"
    export JAVA_HOME
    ok "推导出 JAVA_HOME=$JAVA_HOME"
  fi
fi

# =============================================================================
# [3/9] 获取 HarmonyOS Command Line Tools
# =============================================================================
stage '获取 HarmonyOS Command Line Tools（下载 / 校验 / 解压）'

if [ -x "$CLI_ROOT/bin/hvigorw" ] && [ "$FORCE_DOWNLOAD" != '1' ]; then
  ok "已存在可用的 CLI：$CLI_ROOT"
  info '跳过下载与解压（--force-download 或 FORCE_DOWNLOAD=1 可强制重下）'
else
  if [ -z "${HARMONYOS_CLI_URL:-}" ]; then
    err 'HARMONYOS_CLI_URL 为空：请用 --cli-url 或环境变量指定 CLI 包地址'
    exit 1
  fi
  # 官方 CDN 直链可能带 ?Expires=... 查询串，裁掉后再判后缀
  CLI_URL_NOPARAM="$(printf '%s' "$HARMONYOS_CLI_URL" | sed 's/[?#].*$//')"
  echo "CLI 包地址: $HARMONYOS_CLI_URL"
  if [ -n "${HARMONYOS_CLI_SHA256:-}" ]; then
    echo "SHA256: $HARMONYOS_CLI_SHA256"
  else
    echo 'SHA256: 未配置（跳过校验）'
  fi

  SHARD_MODE=0
  TARGET_URL=''
  case "$CLI_URL_NOPARAM" in
    *.zip|*.tgz|*.tar.gz)
      TARGET_URL="$CLI_URL_NOPARAM" ;;
    *.aa)
      # 分片包：去掉 .aa 得到基名，后面拼 .aa / .ab / .ac …
      TARGET_URL="${CLI_URL_NOPARAM%.[a-z][a-z]}"
      SHARD_MODE=1 ;;
    *)
      err "无法识别的 CLI 包后缀（支持 .zip / .tar.gz / .tgz / .aa 分片）: $CLI_URL_NOPARAM"
      exit 1 ;;
  esac

  case "$TARGET_URL" in
    *.zip) ARCHIVE="$DOWNLOAD_DIR/cli.zip"; LAYOUT=zip ;;
    *)     ARCHIVE="$DOWNLOAD_DIR/${TARGET_URL##*/}"; LAYOUT=tar ;;
  esac
  mkdir -p "$DOWNLOAD_DIR"

  if [ "$SHARD_MODE" = '1' ]; then
    info "分片模式：${TARGET_URL}.aa / .ab / … 逐个下载后按序拼接"
    if [ -z "${HARMONYOS_CLI_SHA256:-}" ]; then
      SHARD_NO_SHA=1
      warn '分片模式 + 未配置 sha256：无法确认分片是否下全'
      warn '  分片少一片时，解压 / 编译会以很难定位的方式失败（tar 报错或 hvigor 报缺文件）'
      warn '  强烈建议配 HARMONYOS_CLI_SHA256（社区镜像的整体哈希见文件头），或改用单文件 .zip / .tar.gz'
    fi
    : > "$ARCHIVE"
    GOT=0
    for s in aa ab ac ad ae af ag ah; do
      if curl -fL --progress-bar --retry 3 --retry-delay 5 --connect-timeout 20 \
              -o "$DOWNLOAD_DIR/part.$s" "${TARGET_URL}.${s}"; then
        cat "$DOWNLOAD_DIR/part.$s" >> "$ARCHIVE"
        rm -f "$DOWNLOAD_DIR/part.$s"
        GOT=$((GOT + 1))
        ok "分片 .$s 下载成功（累计 $GOT 片）"
      else
        rm -f "$DOWNLOAD_DIR/part.$s"
        info "分片 .$s 不存在（404 / 失败），视为分片结束"
        break
      fi
    done
    if [ "$GOT" -eq 0 ]; then
      err "一个分片都没下下来：${TARGET_URL}.aa"
      err '常见原因：主机访问不了 github.com、URL 失效、或需要代理'
      err '对策：把 CLI 包转存到国内可直连位置（Gitee Release / 华为云 OBS / 内网文件服务器），'
      err '      再用 --cli-url 指过去，并同步 HARMONYOS_CLI_SHA256（或置空跳过校验）'
      exit 1
    fi
  else
    info "单包模式：直接下载 ${TARGET_URL}"
    if ! curl -fL --progress-bar --retry 3 --retry-delay 5 --connect-timeout 20 \
                -o "$ARCHIVE" "$TARGET_URL"; then
      err "下载失败：$TARGET_URL"
      err '常见原因：403/404（官方 CDN 直链有时效）、网络不通、代理未配置'
      err '对策：换可访问的地址（--cli-url），或先把包放到本机再用 file:// / 本地路径'
      exit 1
    fi
  fi
  ls -lh "$ARCHIVE" 2>/dev/null || true

  if [ -n "${HARMONYOS_CLI_SHA256:-}" ]; then
    info '校验 sha256 …'
    ACTUAL_SHA="$(sha256sum "$ARCHIVE" | awk '{print $1}')"
    if [ "$ACTUAL_SHA" != "$HARMONYOS_CLI_SHA256" ]; then
      err 'sha256 不匹配'
      err "  期望: $HARMONYOS_CLI_SHA256"
      err "  实际: $ACTUAL_SHA"
      err '分片包必须按 .aa → .ab 顺序拼成整体后再校验；换了 CLI_URL 请同步更新 HARMONYOS_CLI_SHA256'
      exit 1
    fi
    ok "sha256 校验通过（$ACTUAL_SHA）"
  else
    warn '未配置 HARMONYOS_CLI_SHA256，跳过完整性校验（存在供应链风险，建议配置）'
  fi

  info "解压到 $WORK_DIR …"
  mkdir -p "$WORK_DIR"
  if [ "$LAYOUT" = 'zip' ]; then
    if ! command -v unzip >/dev/null 2>&1; then
      err 'CLI 包是 .zip 但 unzip 不可用；请安装 unzip 或改用 .tar.gz 包'
      exit 1
    fi
    if ! unzip -q -o "$ARCHIVE" -d "$WORK_DIR"; then
      err '解压失败：unzip 返回非 0'
      if [ "$SHARD_NO_SHA" = '1' ]; then
        warn '本次是分片模式且未校验 sha256：很可能是分片没下全（.ab / .ac 的 404 被当成「分片结束」）'
      fi
      exit 1
    fi
  else
    if ! tar -xzf "$ARCHIVE" -C "$WORK_DIR"; then
      err '解压失败：tar 返回非 0（包不完整或不是 gzip 压缩）'
      if [ "$SHARD_NO_SHA" = '1' ]; then
        warn '本次是分片模式且未校验 sha256：很可能是分片没下全（.ab / .ac 的 404 被当成「分片结束」）'
        warn '  对策：配上 HARMONYOS_CLI_SHA256 重跑（哈希不匹配会提前暴露缺片），或改用单文件包'
      fi
      exit 1
    fi
  fi

  # hvigorw 有可能解压出来没有执行位，先补上再断言
  if [ -f "$CLI_ROOT/bin/hvigorw" ] && [ ! -x "$CLI_ROOT/bin/hvigorw" ]; then
    warn "$CLI_ROOT/bin/hvigorw 没有执行位，尝试 chmod +x"
    chmod +x "$CLI_ROOT/bin/hvigorw" || true
  fi
  if [ ! -x "$CLI_ROOT/bin/hvigorw" ]; then
    err "解压后没有可执行的 $CLI_ROOT/bin/hvigorw"
    err '说明压缩包顶层目录结构不符合预期（应为 command-line-tools/），下面是前两级目录：'
    find "$WORK_DIR" -maxdepth 2 2>/dev/null | sed -n '1,60p' || true
    if [ "$SHARD_NO_SHA" = '1' ]; then
      warn '本次是分片模式且未校验 sha256：也可能是分片没下全，解压只出来一半内容'
    fi
    err '对策：确认 CLI 包来源正确；也可手工把顶层目录改名成 command-line-tools'
    exit 1
  fi
  # 解压完就删包，把 ~2 GiB 磁盘还回去（解压失败时不会走到这里，不必重下）
  rm -rf "$DOWNLOAD_DIR"
  ok "CLI 就绪：$CLI_ROOT（已删除归档释放空间）"
fi

# =============================================================================
# [4/9] 配置工具链环境
# =============================================================================
stage '配置工具链环境（PATH / NODE / SDK / NDK）'

export PATH="$CLI_ROOT/bin:$CLI_ROOT/tool/node/bin:$PATH"
export NODE_HOME="$CLI_ROOT/tool/node"
export HOS_SDK_HOME="$CLI_ROOT/sdk"
export OHOS_NDK_HOME="$CLI_ROOT/sdk/default/openharmony"
if [ -d "$CLI_ROOT/sdk/default/openharmony/toolchains" ]; then
  export HDC_HOME="$CLI_ROOT/sdk/default/openharmony/toolchains"
else
  export HDC_HOME="$CLI_ROOT/bin"
fi
info "NODE_HOME=$NODE_HOME"
info "HOS_SDK_HOME=$HOS_SDK_HOME"
info "OHOS_NDK_HOME=$OHOS_NDK_HOME"
info "HDC_HOME=$HDC_HOME"
info "JAVA_HOME=${JAVA_HOME:-未设置}"

# —— SDK 代次自证 ——
# 工程的 compileSdkVersion 必须与 CLI 自带的 SDK 同代，否则 hvigor 只会报
# 「找不到 SDK x.y.z(n)」，在自备主机上白跑一轮下载 + 解压。这里先比一次，
# 不同代就直接给可粘贴的修法。
SDK_PKG_JSON="$HOS_SDK_HOME/default/sdk-pkg.json"
ETS_PKG_JSON="$HOS_SDK_HOME/default/openharmony/ets/oh-uni-package.json"
SDK_PLATFORM="$(json_field "$SDK_PKG_JSON" platformVersion || true)"
SDK_API="$(json_field "$SDK_PKG_JSON" apiVersion || true)"
if [ -z "$SDK_API" ] && [ -f "$ETS_PKG_JSON" ]; then
  # 退化路径：HarmonyOS SDK 的 sdk-pkg.json 缺失时，用 ets 包的 oh-uni-package.json
  SDK_API="$(json_field "$ETS_PKG_JSON" apiVersion || true)"
  if [ -z "$SDK_PLATFORM" ]; then
    _ets_ver="$(json_field "$ETS_PKG_JSON" version || true)"
    # 5.0.5.115 → 5.0.5
    SDK_PLATFORM="$(printf '%s' "$_ets_ver" | awk -F. 'NF>=3 {print $1"."$2"."$3}')"
  fi
fi
PROJ_COMPILE="$(json_field "$BP_FILE" compileSdkVersion || true)"
PROJ_MODEL="$(json_field "$HARMONY_DIR/oh-package.json5" modelVersion || true)"
if [ -n "$SDK_PLATFORM" ] && [ -n "$SDK_API" ]; then
  ok "SDK     -> HarmonyOS $SDK_PLATFORM (API $SDK_API)"
  WANT_COMPILE="${SDK_PLATFORM}(${SDK_API})"
  if [ -z "$PROJ_COMPILE" ]; then
    info "工程未显式声明 compileSdkVersion（hvigor 默认用配套 SDK，华为口径允许）"
  elif [ "$PROJ_COMPILE" != "$WANT_COMPILE" ]; then
    err "compileSdkVersion 与 CLI 自带 SDK 不同代：工程 '$PROJ_COMPILE'，本机 '$WANT_COMPILE'"
    err 'hvigor 只会用本机已装的 SDK 编译，不同代必然失败。改这一行即可：'
    err "  sed -i 's/\"compileSdkVersion\"[[:space:]]*:[[:space:]]*\"[^\"]*\"/\"compileSdkVersion\": \"${WANT_COMPILE}\"/' $BP_FILE"
    err '（compatibleSdkVersion 不要跟着改：它是最低兼容版本，保持原值即可）'
    exit 1
  else
    ok "compileSdkVersion 与 SDK 同代（$PROJ_COMPILE）"
  fi
  if [ -n "$PROJ_MODEL" ] && [ "$PROJ_MODEL" != "$SDK_PLATFORM" ]; then
    warn "modelVersion ($PROJ_MODEL) 与 SDK 平台版本 ($SDK_PLATFORM) 不同代，hvigor 可能拒编"
    warn "  建议把 hvigor/hvigor-config.json5 与 oh-package.json5 的 modelVersion 都改成 $SDK_PLATFORM"
  elif [ -n "$PROJ_MODEL" ]; then
    ok "modelVersion 与 SDK 同代（$PROJ_MODEL）"
  else
    warn '工程未声明 modelVersion（一体化工程必需，ohpm/hvigor 会按旧模型处理）'
  fi
else
  warn "读不出 CLI 自带 SDK 的版本（$HOS_SDK_HOME/default/sdk-pkg.json 与 ets/oh-uni-package.json 都没取到）"
  info "工程值：compileSdkVersion=${PROJ_COMPILE:-未声明} / modelVersion=${PROJ_MODEL:-未声明}"
fi

echo '  ---- 工具链自证 ----'
if ! java -version >/dev/null 2>&1; then
  err 'java 不可用，请检查 JDK 安装'
  exit 1
fi
ok "java    -> $JAVA_VER"
if ! command -v node >/dev/null 2>&1; then
  err 'node 不可用：CLI 自带的 tool/node 可能缺失，请检查 CLI 包完整性'
  exit 1
fi
NODE_VER="$(node -v 2>/dev/null || echo 未知)"
ok "node    -> $NODE_VER  ($(command -v node))"
if command -v npm >/dev/null 2>&1; then
  ok "npm     -> $(npm -v 2>/dev/null || echo 未知)"
else
  warn 'npm 不可用：hvigor 自身仍能构建（插件随 hvigor 提供）；仅当工程另加 npm 依赖时才会失败'
fi
# hvigorw / ohpm 的 -v 只作自证，不是成败判据（真正判据是 [8/9] 的 assembleHap）
if HVIGOR_OUT="$(hvigorw -v 2>&1)"; then
  HVIGOR_VER="$(printf '%s' "$HVIGOR_OUT" | tr '\n' ' ' | cut -c1-160)"
  ok "hvigorw -> $HVIGOR_VER"
else
  warn 'hvigorw -v 返回非 0（不中断，后续 assembleHap 会给真实结论）'
  HVIGOR_VER='hvigorw -v 失败'
fi
if OHPM_OUT="$(ohpm -v 2>&1)"; then
  ok "ohpm    -> $(printf '%s' "$OHPM_OUT" | tr '\n' ' ' | cut -c1-80)"
else
  warn 'ohpm -v 返回非 0（不中断）'
fi

# =============================================================================
# [5/9] 配置 npm / ohpm 镜像源
# =============================================================================
stage '配置 npm / ohpm 镜像源'

# 一体化工程不声明 @ohos/hvigor-ohos-plugin（插件随 hvigor 提供），正常路径不需要 npm 拉包；
# 下面这两条只在工程另加 npm 三方库时才必需，保留作兜底。@ohos/* 的 ohpm 依赖走 ohpm 源。
if command -v npm >/dev/null 2>&1; then
  npm config set registry https://repo.huaweicloud.com/repository/npm/ \
    || warn 'npm registry 设置失败（继续，可能拖慢依赖拉取）'
  npm config set '@ohos:registry' https://repo.harmonyos.com/npm/ \
    || warn '@ohos:registry 设置失败（继续）'
  info "npm registry -> $(npm config get registry 2>/dev/null || echo 未知)"
else
  warn '没有 npm，跳过 npm 源配置（hvigor 可能拉不到插件）'
fi
if ! command -v ohpm >/dev/null 2>&1; then
  err 'ohpm 不可用：它应由 CLI 的 bin/ 提供，请检查 CLI 包完整性'
  exit 1
fi
ohpm config set registry "$HARMONY_OHPM_REGISTRY" || warn 'ohpm registry 设置失败（继续）'
info "ohpm registry -> $(ohpm config get registry 2>/dev/null || echo 未知)"

# =============================================================================
# [6/9] 安装 ohpm 依赖
# =============================================================================
stage '安装 ohpm 依赖'

if [ ! -d "$HARMONY_DIR" ]; then
  err "工程目录不存在：$HARMONY_DIR"
  err '请确认 CLI_URL 无关的目录结构完整，或用 --work-dir / HARMONY_DIR 指到正确位置'
  exit 1
fi

if [ "$SKIP_OHPM_INSTALL" = '1' ]; then
  warn '跳过 ohpm install（--skip-ohpm-install）：复用已有 oh_modules，依赖变了会编译失败'
else
  # —— oh 包依赖契约 ——
  # ohpm 只认 ohpm 源；@ohos/hvigor-ohos-plugin 是 npm 包（只在 repo.harmonyos.com/npm），
  # 一旦被写进 oh-package.json5 的 dependencies/devDependencies，ohpm install 就会
  #   ohpm ERROR: NOTFOUND package '@ohos/hvigor-ohos-plugin@...' not found ...
  # 并在 [6/9] 中断。这条在自备主机上很费时间，先拦下来给准话。
  HVIGOR_DEP_HITS=''
  for _pkgfile in "$HARMONY_DIR/oh-package.json5" "$HARMONY_DIR/entry/oh-package.json5"; do
    if json5_grep "$_pkgfile" 'hvigor-ohos-plugin'; then
      HVIGOR_DEP_HITS="$HVIGOR_DEP_HITS $(basename "$(dirname "$_pkgfile")")/$(basename "$_pkgfile")"
    fi
  done
  if [ -n "$HVIGOR_DEP_HITS" ]; then
    err "oh 包依赖里声明了 @ohos/hvigor-ohos-plugin：$HVIGOR_DEP_HITS"
    err '它是 npm 包，ohpm 源（repo.harmonyos.com/ohpm）上没有，ohpm install 必然 NOTFOUND。'
    err '一体化工程的正确写法：删掉这些声明，插件由 CLI/DevEco 自带的 hvigor 提供；'
    err "  hvigor/hvigor-config.json5 → dependencies 留空 + modelVersion（本机应为 ${SDK_PLATFORM:-5.0.5}）"
    err '  oh-package.json5          → devDependencies 里不留 hvigor 插件'
    err '参考：华为《一体化工程迁移》（ide-integrated-project-migration）'
    exit 1
  fi

  info "ohpm install --all（$HARMONY_DIR）"
  ( cd "$HARMONY_DIR" && ohpm install --all )
  if [ -f "$HARMONY_DIR/entry/oh-package.json5" ]; then
    info 'ohpm install --all（entry 模块）'
    ( cd "$HARMONY_DIR/entry" && ohpm install --all )
  fi
  ok 'ohpm 依赖安装完成'
fi

# =============================================================================
# [7/9] 可选签名（仅本次执行内注入）
# =============================================================================
stage '可选签名（6 个变量齐全才注入）'

# —— 签名段 xtrace 守卫 ——
# `bash -x` 会把命令实参展开打印：`[ -z "$HARMONY_P12_BASE64" ]`、`printf '%s' "$BASE64"`、
# `base64 -d` 的输入都会把私钥 base64 和明文密码原样写进 trace/日志。本脚本自己的
# Usage 与失败提示都在推荐 `bash -x ... | tee build-hap.log` 排障，所以这里必须临时
# 关掉 xtrace，段末再按进入前的状态恢复。守卫覆盖所有接触密钥的语句。
XTRACE_WAS_ON=0
case $- in
  *x*) XTRACE_WAS_ON=1; set +x ;;
esac

SIGN_MISSING=''
if [ -z "${HARMONY_P12_BASE64:-}" ]; then SIGN_MISSING="$SIGN_MISSING HARMONY_P12_BASE64"; fi
if [ -z "${HARMONY_P12_PASSWORD:-}" ]; then SIGN_MISSING="$SIGN_MISSING HARMONY_P12_PASSWORD"; fi
if [ -z "${HARMONY_KEY_PASSWORD:-}" ]; then SIGN_MISSING="$SIGN_MISSING HARMONY_KEY_PASSWORD"; fi
if [ -z "${HARMONY_KEY_ALIAS:-}" ]; then SIGN_MISSING="$SIGN_MISSING HARMONY_KEY_ALIAS"; fi
if [ -z "${HARMONY_CER_BASE64:-}" ]; then SIGN_MISSING="$SIGN_MISSING HARMONY_CER_BASE64"; fi
if [ -z "${HARMONY_P7B_BASE64:-}" ]; then SIGN_MISSING="$SIGN_MISSING HARMONY_P7B_BASE64"; fi

if [ -n "$SIGN_MISSING" ]; then
  echo "NOTICE 签名变量未配齐，缺:${SIGN_MISSING}"
  echo 'NOTICE 本次输出未签名 HAP，不可安装到真机；需要可安装包请配齐 6 个变量后重跑'
  SIGNED=0
elif [ -z "$PY" ]; then
  warn '有签名变量但找不到 python3/python，跳过签名注入 → 输出未签名 HAP'
  SIGNED=0
else
  # 注入前备份：自备主机不是一次性工作区，退出时必须把 build-profile.json5 还原。
  # cp 成功后立刻置 INJECTED=1——从这一刻起文件可能被改写，还原就是本次的责任。
  if [ -f "$BP_FILE" ]; then
    if [ -f "$BP_BACKUP" ]; then
      warn "覆盖上一次异常退出遗留的旧备份 $BP_BACKUP（本次重新备份当前内容）"
    fi
    cp -f "$BP_FILE" "$BP_BACKUP"
    INJECTED=1
    ok '已备份 build-profile.json5 到 WORK_DIR（退出时自动还原）'
  else
    warn "$BP_FILE 不存在，跳过备份（后续注入可能失败）"
  fi
  info "解码签名材料到 $SIGN_DIR（该目录已被 .gitignore 忽略）"
  mkdir -p "$SIGN_DIR"
  # 绝不 echo 任何密钥值（xtrace 也已在本段关闭）
  printf '%s' "${HARMONY_P12_BASE64:-}" | base64 -d > "$SIGN_DIR/manggo.p12"
  printf '%s' "${HARMONY_CER_BASE64:-}" | base64 -d > "$SIGN_DIR/manggo.cer"
  printf '%s' "${HARMONY_P7B_BASE64:-}" | base64 -d > "$SIGN_DIR/manggo.p7b"
  # 密码 / 别名通过环境变量传给脚本，不落在 argv（避免 ps / 日志泄露）
  export HARMONY_P12_PASSWORD HARMONY_KEY_PASSWORD HARMONY_KEY_ALIAS
  if [ -n "$HARMONY_SIGN_ALG" ]; then
    export HARMONY_SIGN_ALG
  fi
  "$PY" "$REPO_ROOT/tools/ci/harmony_signing.py" --project "$HARMONY_DIR"
  SIGNED=1
  ok '已注入 signingConfigs（仅本次执行内的副本；仓库提交值保持 signingConfigs: []）'
fi

# —— 签名段结束：恢复 xtrace 原状态 ——
if [ "$XTRACE_WAS_ON" = '1' ]; then
  set -x
fi

# =============================================================================
# [8/9] 编译 HAP
# =============================================================================
stage '编译 HAP（hvigorw assembleHap）'

info "执行: hvigorw assembleHap --mode module -p product=$PRODUCT -p buildMode=$HARMONY_BUILD_MODE --no-daemon"
# 单独捕获退出码：即使编译失败，也先把已产出的 HAP 收集起来，最后再判成败
set +e
( cd "$HARMONY_DIR" && hvigorw assembleHap \
    --mode module \
    -p "product=$PRODUCT" \
    -p "buildMode=$HARMONY_BUILD_MODE" \
    --no-daemon )
BUILD_RC=$?
set -e
if [ "$BUILD_RC" -eq 0 ]; then
  ok 'assembleHap 执行成功（退出码 0）'
else
  err "assembleHap 失败，退出码 $BUILD_RC（上面 hvigor 的报错就是根因，先去读它）"
fi

# =============================================================================
# [9/9] 收集产物
# =============================================================================
stage '收集产物'

mkdir -p "$DIST_DIR"
FIRST_HAP=''
PICKED_HAP=''

# 从一个目录里收集 .hap（结果写进全局 HAP_COUNT / FIRST_HAP / PICKED_HAP）
collect_hap_from_dir() {
  local dir="$1" f base
  while IFS= read -r f; do
    if [ -z "$f" ]; then
      continue
    fi
    HAP_COUNT=$((HAP_COUNT + 1))
    if [ -z "$FIRST_HAP" ]; then
      FIRST_HAP="$f"
    fi
    base="$(basename "$f")"
    # 注意 "unsigned" 里也含 "signed"，必须先判 unsigned
    case "$base" in
      *unsigned*)
        if [ "$SIGNED" != '1' ]; then PICKED_HAP="$f"; fi
        ;;
      *signed*)
        if [ "$SIGNED" = '1' ]; then PICKED_HAP="$f"; fi
        ;;
    esac
  done < <(find "$dir" -maxdepth 1 -type f -name '*.hap' 2>/dev/null | sort || true)
}

HAP_SRC=''
if [ -d "$OUT_DIR" ]; then
  HAP_SRC="$OUT_DIR"
  collect_hap_from_dir "$OUT_DIR"
fi
info "在 $OUT_DIR 找到 ${HAP_COUNT} 个 .hap"

# 兜底：hvigor 的输出目录名不一定等于 product 名（版本差异 / 自定义产物路径都会变），
# 别让「编译成功但收集不到」直接变成一个看不懂的失败。扫一遍 entry/build 再决定。
if [ "$HAP_COUNT" -eq 0 ] && [ -d "$HARMONY_DIR/entry/build" ]; then
  FALLBACK_HAP="$(find "$HARMONY_DIR/entry/build" -type f -name '*.hap' 2>/dev/null | sort | sed -n '1p' || true)"
  if [ -n "$FALLBACK_HAP" ]; then
    HAP_SRC="$(dirname "$FALLBACK_HAP")"
    warn "产物不在预期路径 $OUT_DIR，已改从 $HAP_SRC 收集（--product=${PRODUCT} 时输出目录可能不同）"
    collect_hap_from_dir "$HAP_SRC"
    info "在 $HAP_SRC 找到 ${HAP_COUNT} 个 .hap"
  fi
fi

if [ -z "$PICKED_HAP" ]; then
  PICKED_HAP="$FIRST_HAP"
fi
if [ -n "$PICKED_HAP" ]; then
  # 后缀以**实际文件名**为准：SIGNED=1 只说明"注入过签名材料"，不代表 hvigor 真的签了。
  # 早先按 SIGNED 命名，会把未签名包标成 -signed-，用户装不上才发现——那是谎报，比报错更糟。
  case "$(basename "$PICKED_HAP")" in
    *unsigned*) SUFFIX='unsigned' ;;
    *signed*)   SUFFIX='signed' ;;
    *)
      if [ "$SIGNED" = '1' ]; then SUFFIX='signed'; else SUFFIX='unsigned'; fi
      ;;
  esac
  if [ "$SIGNED" = '1' ] && [ "$SUFFIX" = 'unsigned' ]; then
    warn '签名材料已注入，但产物文件名显示未签名——请核对 build-profile.json5 的 signingConfigs 是否真正生效'
    warn '  常见原因：证书 / profile 与工程 bundleName 不匹配、profile 过期、或 signAlg 不对'
  fi
  SHORT="$(sha256sum "$PICKED_HAP" | cut -c1-12)"
  DEST_NAME="ManggoPro-${HARMONY_BUILD_MODE}-${SUFFIX}-${BUILD_NO}-${SHORT}.hap"
  DEST_HAP="$DIST_DIR/$DEST_NAME"
  cp -f "$PICKED_HAP" "$DEST_HAP"
  HAP_SIZE_BYTES="$(stat -c%s "$DEST_HAP" 2>/dev/null || wc -c < "$DEST_HAP")"
  HAP_SIZE_HUMAN="$(du -h "$DEST_HAP" 2>/dev/null | awk '{print $1}' || echo 未知)"
  HAP_SHA256="$(sha256sum "$DEST_HAP" | awk '{print $1}')"
  ok "产物: $DEST_HAP"
  echo '  ---- 产物目录 ----'
  ls -lh "$DIST_DIR" || true
  echo '  ---- sha256sum ----'
  ( cd "$DIST_DIR" && sha256sum ./*.hap ) || true
else
  err "未在 $OUT_DIR 找到任何 .hap（已尝试回退扫描 $HARMONY_DIR/entry/build）"
  ls -la "$OUT_DIR" 2>/dev/null || true
  find "$HARMONY_DIR/entry/build" -maxdepth 2 2>/dev/null | sed -n '1,40p' || true
fi

ELAPSED=$((SECONDS - START_SECONDS))

# 签名结论以产物文件名为准（见收集阶段的注释：SIGNED 只代表"注入过"）
if [ "$SUFFIX" = 'signed' ]; then
  SIGN_DESC='已签名（可安装）'
elif [ "$SUFFIX" = 'unsigned' ]; then
  SIGN_DESC='未签名（不可安装到真机）'
else
  SIGN_DESC='未产出产物，无法判定'
fi

echo ''
echo '============================================================'
echo ' Manggo Pro · HarmonyOS HAP 构建摘要（可直接粘贴）'
echo '============================================================'
echo " 时间        : ${START_TS}（耗时 ${ELAPSED}s）"
echo " 主机        : ${ARCH} / glibc ${GLIBC_VER} / $(nproc 2>/dev/null || echo ?) 核 / $(free -h 2>/dev/null | awk '/^Mem:/{print $2}' || echo 未知)"
echo " JDK / Node  : ${JAVA_VER} / ${NODE_VER}"
echo " CLI 来源    : ${HARMONYOS_CLI_URL}"
echo " CLI 版本    : ${HVIGOR_VER}"
echo " SDK 目录    : ${HOS_SDK_HOME}"
echo " 构建参数    : mode=module product=${PRODUCT} buildMode=${HARMONY_BUILD_MODE} --no-daemon"
echo " 签名        : ${SIGN_DESC}（文件名后缀 -${SUFFIX:-无}-）"
if [ "$SIGNED" = '1' ] && [ "$SUFFIX" = 'unsigned' ]; then
  echo " 签名告警    : 签名材料已注入但产物未签名——见上文 WARN，signingConfigs 可能未生效"
fi
echo " 产物数量    : ${HAP_COUNT}"
echo " 产物        : ${DEST_HAP:-无}"
echo " 产物大小    : ${HAP_SIZE_HUMAN:-无}（${HAP_SIZE_BYTES:-0} 字节）"
echo " SHA256      : ${HAP_SHA256:-无}"
echo " hvigor 退出 : ${BUILD_RC}"
echo '============================================================'

# 最终判定：先看编译是否成功，再看是否真的产出了 HAP
if [ "$BUILD_RC" -ne 0 ]; then
  err "构建失败：hvigorw 退出码 ${BUILD_RC}"
  exit "$BUILD_RC"
fi
if [ "$HAP_COUNT" -eq 0 ]; then
  err '构建返回 0 但没有产出任何 HAP，判定为失败'
  err "重跑并留日志：bash -x $0 2>&1 | tee build-hap.log"
  exit 1
fi

# 最后单独一行输出绝对路径，方便直接 scp 拉走
echo ''
echo "产物绝对路径: ${DEST_HAP}"
ok '构建完成'
if [ "$SUFFIX" != 'signed' ]; then
  warn '提醒：这是未签名 HAP，hdc install 会失败；要装真机请配齐 6 个签名变量后重跑'
fi
exit 0
