#!/usr/bin/env bash
# =============================================================================
# Linux 安装包构建（deb + 免安装 tar.gz）—— 一份脚本，三处复用
# =============================================================================
#   1. 本机 Docker（Windows/macOS 开发机没有 Linux 时最省事）：
#        bash tools/ci/docker-linux.sh            # 会自动准备 Ubuntu 22.04 环境
#   2. 任意 Linux 主机（glibc ≥ 2.35、Python 3.12、有 objdump）：
#        bash tools/ci/build-deb-linux.sh
#   3. Gitee Go 云端：.workflow/linux-deb.yml 只做变量透传 + 调用本脚本
#
# 为什么不用 GitHub Actions：2026-11-05 起 GitHub 账号被停用（仓库 API 404，
# git push 403 suspended），.github/workflows/build-packages.yml 的 linux job
# 跑不起来。构建逻辑收敛到本脚本，避免"工作流里一份、脚本里一份"两套口径漂移。
#
# -----------------------------------------------------------------------------
# 为什么在 Ubuntu 22.04（glibc 2.35）+ 自编译 Python 3.12 里构建
# -----------------------------------------------------------------------------
# PyInstaller 打的包**不打包 glibc**，程序动态依赖构建机的 glibc 符号版本：在
# ubuntu-latest（24.04 / glibc 2.39）上构建的程序，到 Ubuntu 22.04 上直接
# `version 'GLIBC_2.39' not found`。旧 CI 就是这么打的，等于只支持最新发行版。
# 22.04 是能同时满足下面三条的最低档（试过、都不行的记在下面，别再重走）：
#   - Python 必须是 3.12：numpy 2.5.4 只有 cp312 轮子、onnxruntime 1.31.1 没有 cp310；
#     22.04 官方源只有 3.10，所以用源码编译（--enable-shared，PyInstaller 硬要求）。
#   - Python 必须是共享库版：manylinux_2_28 镜像里 /opt/python 的 CPython 是静态编译的，
#     PyInstaller 直接报 "Python was built without a shared library"。
#   - glibc 越低越好：PySide6-Essentials 6.12 的轮子是 manylinux_2_34，所以下限就是 2.34；
#     22.04 的 2.35 正好够，产物覆盖 Ubuntu 22.04+ / Debian 12+ / RHEL 9+。
#     （Debian 12 是 2.36、Ubuntu 24.04 是 2.39，都更差；Debian 12 还只有 3.11。）
#
# 换构建镜像 == 换用户的最低系统要求，改之前先想清楚。
#
# 环境变量（都有默认值，CI 只需覆盖 OUT_DIR）：
#   OUT_DIR=release-assets/linux     产物输出目录（相对仓库根）
#   PYTHON=<path>                    解释器，默认自动挑 /opt/python/cp312-* 或 python3
#   SKIP_SYSDEPS=1                   跳过系统运行库安装（宿主机已备齐时用）
#   SKIP_PINS=1                      不钉 PySide6 6.9.3，直接用 requirements-lock 的 6.12.0
#   SMOKE_SECONDS=15                 offscreen 冒烟时长，0 表示跳过
#   SYS_MIRROR=aliyun|none           包管理器走阿里云镜像（默认 aliyun）
#   PIP_INDEX_URL=...                透传给 pip；国内建议 https://mirrors.aliyun.com/pypi/simple
# =============================================================================

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

OUT_DIR="${OUT_DIR:-release-assets/linux}"
SKIP_SYSDEPS="${SKIP_SYSDEPS:-0}"
SMOKE_SECONDS="${SMOKE_SECONDS:-15}"
SYS_MIRROR="${SYS_MIRROR:-aliyun}"

step() { printf '\n[%s] %s\n' "$1" "$2"; }
note() { printf '      %s\n' "$*"; }
die()  { printf '\n[ERROR] %s\n' "$*" >&2; exit 1; }

VERSION="$(tr -d ' \n\r' < packaging/VERSION)"
[ -n "$VERSION" ] || die "packaging/VERSION 为空"

# 解释器优先级：显式 PYTHON > manylinux 自带的 cp312 > 系统 python3。
# 固定 3.12 是为了和 Windows/macOS 侧同一口径（requirements-lock 按 3.12 锁的）。
if [ -z "${PYTHON:-}" ]; then
    PYTHON=""
    for cand in /opt/python/cp312-cp312/bin/python /opt/python/cp313-cp313/bin/python; do
        if [ -x "$cand" ]; then PYTHON="$cand"; break; fi
    done
    [ -n "$PYTHON" ] || PYTHON="python3"
fi

printf '仓库根：%s\n' "$ROOT"
printf '版本：%s\n' "$VERSION"
printf '解释器：%s\n' "$PYTHON"
printf '输出目录：%s\n' "$OUT_DIR"

# ---------------------------------------------------------------------------
step 1/7 "环境自证（发行版 / glibc / Python）"
# glibc 版本 == 产物的最低系统要求，必须留在日志里，否则"用户那边 GLIBC not found"说不清。
if [ -r /etc/os-release ]; then
    note "os: $(. /etc/os-release && echo "$PRETTY_NAME")"
fi
if command -v ldd >/dev/null 2>&1; then
    GLIBC="$(ldd --version 2>/dev/null | awk 'NR==1{print $NF}')"
    note "glibc: ${GLIBC:-unknown}"
fi
note "kernel: $(uname -sr)"
"$PYTHON" -c 'import sys;print("python:", sys.version.split()[0], "|", sys.platform)'

# ---------------------------------------------------------------------------
step 2/7 "安装 Qt 运行库（PySide6 的 .so 依赖）"
# libGL/libEGL：Qt 的 OpenGL 后端；libxkbcommon：键盘布局；dbus：托盘/通知；
# fontconfig：字体枚举。少一个都会在启动时崩在 qt.qpa.plugin。
if [ "$SKIP_SYSDEPS" = "1" ]; then
    note "SKIP_SYSDEPS=1，跳过"
elif [ "$(id -u)" != "0" ]; then
    note "非 root，假定运行库已就位（缺失时冒烟测试会报 GL 相关错误）"
elif command -v apt-get >/dev/null 2>&1; then
    if [ "$SYS_MIRROR" = "aliyun" ] && [ -r /etc/apt/sources.list ]; then
        sed -i -e 's|https\?://[a-z.]*archive\.ubuntu\.com|https://mirrors.aliyun.com|g' \
               -e 's|https\?://security\.ubuntu\.com|https://mirrors.aliyun.com|g' \
               -e 's|https\?://deb\.debian\.org|https://mirrors.aliyun.com|g' \
               /etc/apt/sources.list || true
    fi
    apt-get update -qq
    # binutils 提供 objdump：PyInstaller 在 Linux 上**必须有**它，否则第 4 步直接报
    # "On Linux, objdump is required"（镜像精简掉 binutils 时很常见）。
    # file 用于产物 ELF 自检。
    apt-get install -y -qq --no-install-recommends \
        binutils file libgl1 libegl1 libxkbcommon0 libdbus-1-3 libfontconfig1 >/dev/null
    note "apt: 已装 binutils file libgl1 libegl1 libxkbcommon0 libdbus-1-3 libfontconfig1"
    # xvfb 只用于冒烟，不进包：容器里没有真实 X，缺了它全局划词 hook 会以
    # 「无 X 显示」主动放弃，于是"python-xlib 到底有没有打进包"根本验证不了。
    # 装不上不阻塞 —— 冒烟会自动退化为 offscreen 并如实标注。
    apt-get install -y -qq --no-install-recommends xvfb >/dev/null 2>&1 \
        && note "apt: 已装 xvfb（冒烟走虚拟 X，可验证划词 hook）" \
        || note "xvfb 装不上，冒烟将退化为 offscreen（划词 hook 无法验证）"
elif command -v dnf >/dev/null 2>&1 || command -v microdnf >/dev/null 2>&1; then
    # AlmaLinux/Rocky（manylinux 镜像就是这一支）。默认 repo 指向 repo.almalinux.org，
    # 国内直连经常在 repodata 上超时；这里**另写一份阿里云 repo**并只启用它，
    # 而不是 sed 改原文件——原文件用 $releasever，改成镜像域名后路径未必对得上
    # （实测 aliyun 上 8.10 的 repodata 在 /almalinux/8.10/ 下，不是 /almalinux/8/）。
    PKGS="mesa-libGL mesa-libEGL libxkbcommon libxkbcommon-x11 xcb-util-cursor
          xcb-util-image xcb-util-keysyms xcb-util-renderutil xcb-util-wm
          fontconfig dbus-libs binutils"
    DNF_OPTS=""
    if [ "$SYS_MIRROR" = "aliyun" ]; then
        VID="$(. /etc/os-release && echo "${VERSION_ID:-8}")"
        cat > /etc/yum.repos.d/90-aliyun.repo <<REPO
[aliyun-baseos]
name=Aliyun AlmaLinux BaseOS
baseurl=https://mirrors.aliyun.com/almalinux/${VID}/BaseOS/x86_64/os/
enabled=1
gpgcheck=0
[aliyun-appstream]
name=Aliyun AlmaLinux AppStream
baseurl=https://mirrors.aliyun.com/almalinux/${VID}/AppStream/x86_64/os/
enabled=1
gpgcheck=0
REPO
        DNF_OPTS="--disablerepo=* --enablerepo=aliyun-baseos,aliyun-appstream"
    fi
    set +e
    if command -v dnf >/dev/null 2>&1; then
        # 先一次装完（一次元数据拉取）。AlmaLinux 8 的 BaseOS/AppStream 里没有
        # xcb-util-cursor（在 EPEL），一条命令带它会让整批原子失败，所以失败后
        # 再逐个重试：能装的装上，装不上的如实记一行。
        # shellcheck disable=SC2086
        if ! timeout 300 dnf install -y -q --setopt=install_weak_deps=False $DNF_OPTS $PKGS \
                >/tmp/sysdeps.log 2>&1; then
            for pkg in $PKGS; do
                # shellcheck disable=SC2086
                timeout 120 dnf install -y -q --setopt=install_weak_deps=False $DNF_OPTS "$pkg" \
                    >>/tmp/sysdeps.log 2>&1 || note "跳过 $pkg（当前源里没有）"
            done
        fi
    else
        # shellcheck disable=SC2086
        microdnf install -y $PKGS >/tmp/sysdeps.log 2>&1
    fi
    set -e
    note "dnf: 运行库安装结束"
else
    note "没有 apt-get / dnf，假定运行库已就位"
fi

# 运行库自证：缺哪些 .so 如实列出来。构建机缺库不影响出包（deb 的 Depends 会在
# 用户机上补齐），但会让下面的冒烟测试失真，所以必须写进日志。
MISSING=""
for lib in libGL.so.1 libEGL.so.1 libxkbcommon.so.0 libfontconfig.so.1 libdbus-1.so.3 libxcb-cursor.so.0; do
    ldconfig -p 2>/dev/null | grep -q "$lib" || MISSING="$MISSING $lib"
done
if [ -n "$MISSING" ]; then
    note "构建机仍缺：$MISSING（不影响出包，运行期由 deb Depends 补）"
else
    note "运行库齐全"
fi

# ---------------------------------------------------------------------------
step 3/7 "安装 Python 依赖（requirements-build.txt → requirements-lock.txt）"
# Linux 钉版：requirements-lock.txt 里的 PySide6-Essentials 6.12.0，其 Linux 轮子是
# **manylinux_2_34**（要求 glibc ≥ 2.34），装到 manylinux_2_28 镜像里会直接
# "No matching distribution"；就算装上了，产物也只能跑在 Ubuntu 22.04+ / Debian 12+。
# 6.9.3 的轮子是 manylinux_2_28，产物下限降到 glibc 2.28（Debian 10+ / Ubuntu 18.10+ /
# RHEL 8+），并与 macOS 侧钉的版本一致。requirements.txt 只要求 >=6.6，6.9.3 满足。
# Windows 不受影响，仍用 lock 里的 6.12.0；要放弃老系统兼容时 SKIP_PINS=1 回退。
#
# 注意顺序：不能"先装 requirements 再改钉"，因为 lock 里的 6.12.0 是硬钉版，第一步就会
# 报错退出。所以这里先按 lock 生成一份**剔掉 PySide6 的临时清单**，把我们自己的钉版
# 追加在后面，一次性装完。
if [ "${SKIP_PINS:-0}" = "1" ]; then
    note "SKIP_PINS=1：保留 requirements-lock 的 PySide6 6.12.0（产物要求 glibc ≥ 2.34）"
    "$PYTHON" -m pip install -q --disable-pip-version-check --root-user-action=ignore \
        -r requirements-build.txt
else
    LOCK_LINUX="/tmp/requirements-lock-linux.txt"
    REQ_LINUX="/tmp/requirements-build-linux.txt"
    # 注意 PySide6 的伴生包 shiboken6 在 lock 里也是 6.12.0，必须一起剔掉，
    # 否则 pip 会单独去找 shiboken6==6.12.0 的 manylinux_2_34 轮子并失败。
    grep -viE '^(PySide6|shiboken6)' requirements-lock.txt > "$LOCK_LINUX"
    {
        printf -- '-r %s\n' "$LOCK_LINUX"
        printf 'PySide6-Essentials==6.9.3\n'
    } > "$REQ_LINUX"
    "$PYTHON" -m pip install -q --disable-pip-version-check --root-user-action=ignore \
        -r "$REQ_LINUX"
    note "PySide6 已钉 6.9.3（manylinux_2_28 → 产物 glibc 下限 2.28）"
fi

# requirements-lock.txt 是在 Windows 上 compile 的，带 `sys_platform == "linux"`
# 标记的 python-xlib 被求值为假，整行压根没进 lock。而 Linux 全局划词
# （core/hook_linux.py）硬依赖它，缺了产物照样能启动，但日志里是
#   [ERROR] [HOOK] linux hook NOT started: python-xlib 未安装
# 划词/取词全废。所以这里不看 lock，直接补装并当场验证能导入。
"$PYTHON" -m pip install -q --disable-pip-version-check --root-user-action=ignore \
    "python-xlib>=0.33" || die "python-xlib 安装失败（划词功能会不可用）"
"$PYTHON" -c 'from Xlib import X, display; from Xlib.ext import record, xtest' \
    || die "python-xlib 装上了但导入失败（划词功能会不可用）"
note "python-xlib 就绪（Linux 全局划词）"

"$PYTHON" -m pip list 2>/dev/null \
    | grep -iE '^(PySide6|shiboken6|PyInstaller|onnxruntime|numpy|opencv|python-xlib)' | sed 's/^/      /' || true

# PyInstaller 在 Linux 上必须有 objdump（binutils），缺了到第 4 步才报错，太晚。
if ! command -v objdump >/dev/null 2>&1; then
    die "缺少 objdump（binutils）。装一下：apt-get install -y binutils  或  dnf install -y binutils"
fi

# ---------------------------------------------------------------------------
step 4/7 "PyInstaller 打包（onedir）"
# 清干净：残留 build/ 会让 PyInstaller 复用旧缓存，产出"改了代码没生效"的包。
rm -rf build dist
"$PYTHON" -m PyInstaller --noconfirm --clean manggo-pro-client.spec

# 平台插件必须真的进包：缺了的表现是"装得上、双击没反应/直接 abort"，而构建日志
# 一切正常（2026-11-05 就是这么踩的）。这里当场拦住。
PLUGIN_DIR="dist/ManggoProClient/_internal/PySide6/Qt/plugins/platforms"
if [ ! -d "$PLUGIN_DIR" ] || [ -z "$(ls -A "$PLUGIN_DIR" 2>/dev/null)" ]; then
    die "dist 里没有 Qt 平台插件（$PLUGIN_DIR 空）——产物启动会失败，先修 spec 的插件收集"
fi
note "Qt 平台插件：$(ls "$PLUGIN_DIR" | tr '\n' ' ')"

# ---------------------------------------------------------------------------
step 5/7 "裁剪体积（packaging/prune.py）"
"$PYTHON" packaging/prune.py dist/ManggoProClient
note "dist 体积：$(du -sh dist/ManggoProClient | cut -f1)"

# ---------------------------------------------------------------------------
step 6/7 "冒烟测试（虚拟 X 优先，强断言）"
# 踩过的坑：只看"进程没退出"是假通过。2026-11-05 的包 numpy 根本没加载成功、
# python-xlib 也没进包，OCR 和划词双双不可用，但主窗口照常起来、退出码照样 124，
# 于是流水线一路绿灯发出去一个残废包。
#
# 判据（两种运行模式都要满足）：
#   1) 进程活满 N 秒
#   2) 日志里出现 entering event loop（防止启动即静默挂死）
#   3) 零 [ERROR]（容器缺 X 导致的那类环境错误按模式豁免）
#   4) 不命中 numpy C 扩展 / ELF 段对齐 / No module named / OCR 预热 这几个致命特征
#
# 关于划词 hook：容器里没有真实 X 时它会主动报「无 X 显示」并放弃，这不等于包里
# 缺 xlib。所以有 xvfb 就先跑虚拟 X（hook 真能起来，等于多验一条路径），
# 没有才退 offscreen；两种模式下都只把「因为缺 xlib 起不来」当致命。
if [ "$SMOKE_SECONDS" -gt 0 ] 2>/dev/null; then
    if command -v xvfb-run >/dev/null 2>&1; then
        SMOKE_MODE="xvfb"
    else
        SMOKE_MODE="offscreen"
    fi
    note "冒烟模式：$SMOKE_MODE"

    set +e
    (
        cd dist/ManggoProClient || exit 1
        if [ "$SMOKE_MODE" = "xvfb" ]; then
            timeout "$SMOKE_SECONDS" xvfb-run -a ./ManggoProClient
        else
            QT_QPA_PLATFORM=offscreen timeout "$SMOKE_SECONDS" ./ManggoProClient
        fi
    ) >/tmp/smoke.log 2>&1
    CODE=$?
    set -e

    FAILED=0

    if [ "$CODE" -eq 124 ]; then
        note "进程存活：${SMOKE_SECONDS}s 未退出"
    else
        note "!! 进程提前退出（退出码 $CODE）"
        FAILED=1
    fi

    if grep -qF 'entering event loop' /tmp/smoke.log 2>/dev/null; then
        note "事件循环已进入"
    else
        note "!! 日志里没有 'entering event loop'，启动没走完"
        FAILED=1
    fi

    # 逐条点名：这些都是"启动看着正常、功能实际是死的"。
    for pat in \
        'Importing the numpy C-extensions failed' \
        'ELF load command address/offset not page-aligned' \
        'No module named' \
        'warm-up failed'
    do
        if grep -qF "$pat" /tmp/smoke.log 2>/dev/null; then
            note "!! 命中致命特征：$pat"
            FAILED=1
        fi
    done

    # 划词 hook 分开判：起不来有很多环境原因（无 X、无 RECORD 扩展、权限），
    # 但「因为缺 xlib 起不来」一定是打包缺陷。
    if grep -qF 'hook NOT started' /tmp/smoke.log 2>/dev/null; then
        WHY="$(grep -F 'hook NOT started' /tmp/smoke.log | head -1)"
        case "$WHY" in
            *python-xlib*|*'No module named'*)
                note "!! 划词 hook 起不来是因为缺 xlib（打包缺陷）：$WHY"
                FAILED=1
                ;;
            *)
                note "划词 hook 未启动（环境原因，不算缺陷）：${WHY##*hook NOT started: }"
                ;;
        esac
    else
        note "划词 hook 已启动"
    fi

    # 环境型 ERROR 豁免：offscreen 模式下没有任何 X，hook 报「无 X 显示」是必然的。
    ERRSRC=/tmp/smoke.log
    if [ "$SMOKE_MODE" = "offscreen" ]; then
        grep -vF '无 X 显示' /tmp/smoke.log >/tmp/smoke.noenv.log 2>/dev/null || true
        ERRSRC=/tmp/smoke.noenv.log
    fi
    ERRS=$(grep -cE '\[ERROR\]' "$ERRSRC" 2>/dev/null || true)
    if [ "${ERRS:-0}" -gt 0 ] 2>/dev/null; then
        note "!! 日志里有 $ERRS 条 [ERROR]："
        grep -E '\[ERROR\]' "$ERRSRC" | head -8 | sed 's/^/      /'
        FAILED=1
    fi

    if [ "$FAILED" -ne 0 ]; then
        printf '\n      ---- smoke.log 尾部 ----\n'
        tail -25 /tmp/smoke.log 2>/dev/null | sed 's/^/      /' || true
        die "冒烟未通过——这个包装上去核心功能是坏的，不出包"
    fi
    note "冒烟通过：无 ERROR，OCR / numpy 就绪"
else
    note "SMOKE_SECONDS=0，跳过（不建议：等于放弃了唯一的运行时验证）"
fi

# ---------------------------------------------------------------------------
step 7/7 "生成安装包（deb + tar.gz）"
mkdir -p "$OUT_DIR"
TARBALL="$OUT_DIR/ManggoProClient-Linux-x64.tar.gz"
DEB="$OUT_DIR/manggo-pro-client_${VERSION}_amd64.deb"

# tar.gz 给"不想装系统包"的用户；-C dist 保证解压出来是单个 ManggoProClient 目录。
tar -I 'gzip -9' -cf "$TARBALL" -C dist ManggoProClient
# deb 装到 /usr/share + /usr/bin 启动命令 + 桌面菜单图标，见 packaging/make-deb.py。
"$PYTHON" packaging/make-deb.py --version "$VERSION" --dist dist/ManggoProClient --out "$DEB"

# deb 结构自证：control 缺字段或没有 /usr/bin 启动命令，用户会"装成功了但找不到程序"。
dpkg-deb --info "$DEB" | sed 's/^/      /'
# 注意不能写成 `dpkg-deb --contents "$DEB" | grep -q ...`：本脚本开了 pipefail，
# grep -q 命中后立刻退出会让 dpkg-deb 收到 SIGPIPE（141），管道整体判为失败——
# 结论正好反过来。先落变量再判。
DEB_CONTENTS="$(dpkg-deb --contents "$DEB")"
printf '%s\n' "$DEB_CONTENTS" | grep -q 'usr/bin/manggo-pro-client' \
    || die "deb 里没有 usr/bin/manggo-pro-client，启动命令缺失"
printf '%s\n' "$DEB_CONTENTS" | grep -q 'share/applications/manggo-pro-client.desktop' \
    || note "警告：deb 里没有桌面菜单项，只能从命令行启动"

# glibc 需求自证：扫 dist 里所有 ELF 引用到的最高 GLIBC_x.y。
# 这个数字就是"用户至少要哪个发行版"，发布说明里的最低系统要求必须照它写，
# 不能凭构建镜像的 ldd 版本猜（PyInstaller 会带上自己编译的 .so）。
if command -v readelf >/dev/null 2>&1; then
    MAX_GLIBC="$(find dist/ManggoProClient -type f 2>/dev/null \
        -exec sh -c 'head -c4 "$1" 2>/dev/null | grep -q ELF && readelf --version-info "$1" 2>/dev/null' _ {} \; \
        | grep -oE 'GLIBC_[0-9]+\.[0-9]+' | sed 's/GLIBC_//' | sort -V | tail -1)"
    note "产物 glibc 需求上限：${MAX_GLIBC:-未知}（低于此版本的发行版无法运行）"
fi

printf '\n产物：\n'
for f in "$TARBALL" "$DEB"; do
    printf '  %-46s %7s MiB  %s\n' \
        "$(basename "$f")" \
        "$(awk -v s="$(stat -c %s "$f")" 'BEGIN{printf "%.1f", s/1048576}')" \
        "$(sha256sum "$f" | cut -c1-16)…"
done
printf '\n完成。上传：GITEE_TOKEN=xxx python tools/release_gitee.py --version %s --assets %s\n' \
    "$VERSION" "$OUT_DIR"
