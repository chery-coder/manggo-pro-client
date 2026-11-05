#!/usr/bin/env bash
# =============================================================================
# 用 Docker 出 Linux 安装包（deb + tar.gz）—— 开发机上最省事的一条路
# =============================================================================
# 做三件事，每步都可重复执行（幂等）：
#   1. 取 Ubuntu 22.04 官方 rootfs（ubuntu-base，阿里云镜像站）并 docker import；
#      —— 不用 docker hub 上的 ubuntu:22.04，是因为国内 Docker Hub 经常 TLS 超时；
#   2. 建构建镜像 manggo/linux-builder:22.04（Dockerfile.linux：apt 依赖 + 自编译 Python 3.12）；
#   3. 跑 tools/ci/build-deb-linux.sh，产物落在 release-assets/linux/。
#
# 用法：
#   bash tools/ci/docker-linux.sh              # 增量构建环境 + 出包
#   REBUILD_IMAGE=1 bash tools/ci/docker-linux.sh   # 强制重建构建镜像（改了 Dockerfile 时）
#   OUT_DIR=xxx bash tools/ci/docker-linux.sh # 换输出目录
#
# 产物架构/最低系统要求由镜像决定：glibc 2.35 → Ubuntu 22.04+ / Debian 12+ / RHEL 9+。
# =============================================================================

set -euo pipefail

# Windows 的 Git Bash 会把 `-w /src`、`-v /a:/b` 这类参数当路径自动转换，
# 传给 docker 后变成 "D:/Program Files/.../src"，报 working directory invalid。
# 关掉转换；Linux/macOS 上这个变量无副作用。
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

BASE_IMAGE="${BASE_IMAGE:-manggo/u2204:base}"
BUILDER_IMAGE="${BUILDER_IMAGE:-manggo/linux-builder:22.04}"
ROOTFS_URL="${ROOTFS_URL:-https://mirrors.aliyun.com/ubuntu-cdimage/ubuntu-base/releases/22.04/release/ubuntu-base-22.04.5-base-amd64.tar.gz}"
CACHE_DIR="${CACHE_DIR:-${TMPDIR:-/tmp}/manggo-linux-rootfs}"
REBUILD_IMAGE="${REBUILD_IMAGE:-0}"
OUT_DIR="${OUT_DIR:-release-assets/linux}"

note() { printf '  %s\n' "$*"; }

command -v docker >/dev/null 2>&1 || {
    echo "[ERROR] 需要 docker" >&2
    exit 1
}

# ---------------------------------------------------------------------------
printf '\n[1/3] 准备 Ubuntu 22.04 rootfs\n'
if docker image inspect "$BASE_IMAGE" >/dev/null 2>&1; then
    note "已有基础镜像 $BASE_IMAGE，跳过下载"
else
    mkdir -p "$CACHE_DIR"
    ROOTFS="$CACHE_DIR/ubuntu-base-22.04-amd64.tar.gz"
    if [ ! -s "$ROOTFS" ]; then
        note "下载 $ROOTFS_URL"
        curl -fSL --retry 3 -o "$ROOTFS.part" "$ROOTFS_URL"
        mv "$ROOTFS.part" "$ROOTFS"
    fi
    note "docker import $BASE_IMAGE"
    docker import "$ROOTFS" "$BASE_IMAGE" >/dev/null
fi

# ---------------------------------------------------------------------------
printf '\n[2/3] 构建打包镜像 %s\n' "$BUILDER_IMAGE"
if [ "$REBUILD_IMAGE" = "1" ] || ! docker image inspect "$BUILDER_IMAGE" >/dev/null 2>&1; then
    # 编译 CPython 要几分钟，只做一次；之后改代码不用重建。
    docker build -f tools/ci/Dockerfile.linux \
        --build-arg "BASE=$BASE_IMAGE" \
        -t "$BUILDER_IMAGE" tools/ci
else
    note "已存在（改 Dockerfile 后用 REBUILD_IMAGE=1 重建）"
fi

# ---------------------------------------------------------------------------
printf '\n[3/3] 构建安装包\n'
# --user root：默认用户对挂载目录可能没写权限；容器内是短命的，用 root 无副作用。
docker run --rm --user root \
    -v "$ROOT:/src" -w /src \
    -e "OUT_DIR=$OUT_DIR" \
    -e "PIP_INDEX_URL=${PIP_INDEX_URL:-https://mirrors.aliyun.com/pypi/simple}" \
    "$BUILDER_IMAGE" \
    bash tools/ci/build-deb-linux.sh
