# 打包说明

## 现状：先说清楚边界

本项目起家于 Windows，之前是 Windows 专属。现在的跨平台是分层做的，
不是“全功能平移”：

| 功能 | Windows | macOS | Linux |
| --- | --- | --- | --- |
| 界面（主窗口 / 悬浮窗 / 托盘 / 设置 / 诊断控制台） | ✅ | ✅ | ✅ |
| 翻译通道（免费 / 大模型） | ✅ | ✅ | ✅ |
| 历史记录与生词本 | ✅ | ✅ | ✅ |
| 截图 OCR（RapidOCR） | ✅ | ✅（需屏幕录制权限） | ✅（X11；Wayland 下截图受限） |
| 语音朗读 | ✅ SAPI | ✅ 系统 say | ⚠️ 需装 espeak-ng |
| 全局热键 Alt+Q/W/M/Space | ✅ | ❌ | ❌ |
| 三次空格就地转译 | ✅ | ❌ | ❌ |
| 划选翻译（剪贴板抓取） | ✅ | ❌ | ❌ |
| Win+H 语音听写 | ✅ | ❌ | ❌ |
| 管理员提权 / 单实例互斥体 | ✅ | 单实例改用 PID 检查 | 单实例改用 PID 检查 |

macOS / Linux 上 Win 专属功能入口不会崩溃：托盘三次空格显示“已暂停”，
点划选翻译 / 语音听写会给一句“仅支持 Windows”提示，设置“关于”页也如实标注。

macOS 是两个独立包，不是 universal2 合并包：
- `ManggoProClient-macOS-Intel.zip`：Intel 处理器（x86_64，macos-15-intel 构建）
- `ManggoProClient-macOS-AppleSilicon.zip`：Apple Silicon（arm64，macos-latest 构建）

## 产物形态：便携包 + 系统安装器

每次构建每平台出两份产物，便携包和安装器装的是同一份程序：

| 平台 | 便携包 | 安装器 |
| --- | --- | --- |
| Windows x64 | `ManggoProClient-Windows-x64.zip` | `ManggoProClient-Setup.exe`（Inno Setup） |
| macOS Intel | `ManggoProClient-macOS-Intel.zip` | `ManggoProClient-macOS-Intel.dmg` |
| macOS Apple Silicon | `ManggoProClient-macOS-AppleSilicon.zip` | `ManggoProClient-macOS-AppleSilicon.dmg` |
| Linux x64 | `ManggoProClient-Linux-x64.tar.gz` | `manggo-pro-client_<版本>_amd64.deb` |

安装方式与卸载：

- Windows：双击 Setup，下一步装到 Program Files，开始菜单 + 桌面
  快捷方式，控制面板 -> 程序和功能可卸载。需要管理员权限。
  安装向导是英文（runner 自带 Inno Setup 不含简体中文语言文件）。
- macOS：打开 DMG，把 `ManggoProClient.app` 拖到 Applications 即装好，
  删掉 .app 即卸载。未签名（仓库里没有 Apple Developer 证书），
  首次打开请右键 .app -> 打开，点“打开”放行一次；之后正常双击即可。
- Linux：`sudo dpkg -i manggo-pro-client_<版本>_amd64.deb`（依赖
  libgl1、libegl1、libxkbcommon0、libdbus-1-3、libfontconfig1），
  装到 `/usr/share/manggo-pro-client`，应用程序菜单有图标，
  `sudo apt remove manggo-pro-client` 可卸载。

版本号唯一来源是 `packaging/VERSION`（当前 1.0.0），安装器文件名和
元数据都读它；程序内关于页和更新检查也读它（spec 把它打进程序）。

## 发版与在线更新

程序内“检查更新”查的是发行版（Release）附件，不是 Actions 产物
（产物 30 天过期，不能当更新源）。

2026-11-05 起主源是 **Gitee**（`JingRuirui/manggo-pro-client`）：GitHub
仓库账号被停用后，GitHub Releases 直连与镜像降级为回退源，逻辑保留。
发版流程改为本地执行 `tools/release_gitee.py`：

1. 改 `packaging/VERSION`，提交到 main；
2. 打本地标签并推送：`git tag vX.Y.Z && git push gitee vX.Y.Z`
   （标签必须与 VERSION 一致）；
3. 构建产物后发布：

   ```
   export GITEE_TOKEN=xxxx          # 私人令牌，需要 projects 写权限
   python tools/release_gitee.py --version X.Y.Z \
       release-assets/ManggoProClient-Setup.exe \
       release-assets/ManggoProClient-Windows-x64.zip
   ```

   脚本自动建发行版、上传附件、生成并上传 `SHA256SUMS`（客户端靠它
   校验，缺了会拒绝安装）。

Gitee 免费版单附件上限 100MB。便携版 zip 约 130MB，脚本会按 90MiB
自动切成分卷 `<附件名>.part.aa/.ab`：客户端（1.0.50 起）在整包附件
缺席时自动按序下载并拼回整包，再用整包的 SHA256 校验，用户侧无感。
1.0.50 之前的老客户端不认识分卷，便携版用户需要手动下载一次。

更新行为（v1，不做增量更新）：

- Windows 安装版：下载 Setup → 退出程序 → 静默覆盖安装；
- Windows 便携版：下载新版 zip（分卷则先拼接）→ 退出后解压覆盖
  （运行中的 exe 锁文件，程序无法自己覆盖自己）；
- macOS：下载 DMG 并打开，拖到 Applications 覆盖；
- Linux：下载 deb 并用系统默认方式打开。

### 移动端（Android）

App 内「检查更新」读的是滚动 tag `android-latest` 里的 `version.json`
（字段与 `.github/workflows/android.yml` 一致）。发布同样走 Gitee：

```
python tools/release_gitee.py --version 1.0.4 --tag android-latest \
    --assets release-assets/ManggoPro-1.0.4-24-app-release.apk \
    --android-json release-assets/ManggoPro-1.0.4-24-app-release.apk
```

`--android-json` 会按 APK 文件名里的 `<版本>-<versionCode>` 生成
`version.json`，`apkUrl` 指向本发行版里的 APK，一起上传。版本号改了
`pubspec.yaml` 的 `version:` 才会跟着变，忘了提就会一直是同一个
`versionCode`，客户端判定「无更新」。

## 数据文件放在哪（系统安装后）

历史记录、配置、日志、单实例 pid 默认写程序目录旁（便携包行为不变）。
装到系统目录（Program Files、/Applications、/usr/share）后普通用户
写不进安装目录时，`core/paths.py` 会自动把它们落到用户目录：
Windows 是 `%APPDATA%\ManggoProClient`，mac/Linux 是
`~/.config/manggo-pro-client`；如果程序旁已有同名文件而用户目录
还没有，首次会顺手拷一份过去，便携包换系统安装时历史和配置不丢。

## 本地构建

```bash
pip install -r requirements-build.txt
pyinstaller manggo-pro-client.spec
# Windows: dist/ManggoProClient/ManggoProClient.exe
# macOS:   dist/ManggoProClient.app
# Linux:   dist/ManggoProClient/ManggoProClient
```

## 构建：三条路，产物同源

GitHub Actions 已在 2026-11-05 停用（账号 suspended，仓库 API 404 / push 403），
原来的四路并行流水线不再可用。现在按平台分三条路，构建逻辑全部收敛到
`tools/ci/` 下的脚本，工作流文件只做「变量透传 + 调用同一个脚本」，避免两套口径漂移。

| 平台 | 怎么打 | 宿主要求 | 产物 |
| --- | --- | --- | --- |
| Windows | `pyinstaller manggo-pro-client.spec` + ISCC | Windows | Setup.exe / 便携 zip |
| Linux | `bash tools/ci/build-deb-linux.sh` | 任意有 Docker 的机器（或任意 Linux） | deb + tar.gz |
| macOS | `bash tools/ci/build-macos.sh` | **必须是 macOS** | dmg + zip |

Linux 那条直接用 Docker（会自动准备 Ubuntu 22.04 + 自编译 Python 3.12 的构建镜像）：

```bash
bash tools/ci/docker-linux.sh          # 首次约 15 分钟（建镜像），之后每次 5 分钟左右
```

- 为什么是 Ubuntu 22.04（glibc 2.35）：PyInstaller 不打包 glibc，程序动态依赖构建机的
  glibc 符号版本。旧 CI 在 ubuntu-latest（24.04 / glibc 2.39）上打的包，到 Ubuntu 22.04
  上直接 `GLIBC_2.39 not found`——等于只支持最新发行版。22.04 是能同时满足
  「Python 3.12 + 共享库 + 最低 glibc」的那一档，产物覆盖 Ubuntu 22.04+ / Debian 12+ / RHEL 9+。
- 试过但不行的两条路（别再重走）：manylinux_2_28 镜像里 `/opt/python` 的 CPython 是静态
  编译的，PyInstaller 直接报 "Python was built without a shared library"；Debian 12 只有
  Python 3.11，而 numpy 2.5.4 没有 cp311 轮子、onnxruntime 1.31.1 没有 cp310。
- `manggo-pro-client.spec` 里加了 Qt 平台插件兜底：实测 PySide6 6.12 + PyInstaller 6.22
  在 Linux 上一个插件都没收（产物启动即 `Could not find the Qt platform plugin`），
  现在显式按运行时钩子的路径规则补收集，构建脚本里还会断言 `platforms/` 非空。
- **`strip` / `upx` 三平台一律关掉**（spec 里写死 `False`）。Linux 上开了 `strip` 的后果：
  GNU strip 重写 `.so` 段表，把 numpy 自带 `numpy.libs/libscipy_openblas64_*.so` 的
  `p_vaddr % 4096 == p_offset % 4096` 关系弄坏，dlopen 报
  `ELF load command address/offset not page-aligned` → numpy 导不进来 → OCR 全废，
  **但主窗口照常启动**。已用「同一份上游 .so，strip 前 dlopen OK、strip 后必炸」复现确认。
  代价只是 `libpython3.12.so` 从 6.5 MB 变回 28.5 MB；193 MB 的包本来就要切分卷，
  体积增长不改变分卷数量。
- **`requirements-lock.txt` 是 Windows 上 compile 的**，带 `sys_platform == "linux"`
  标记的 `python-xlib` 被求值为假、整行没进 lock。Linux 构建脚本因此不看 lock，
  直接补装 `python-xlib` 并当场 `from Xlib.ext import record, xtest` 验证——
  缺了它产物会是 `[HOOK] linux hook NOT started`，划词/取词全废而界面正常。
- 冒烟判据不能只看「进程活满 15 秒」：上面两个故障都能让进程正常常驻。现在要求
  ① 退出码 124 ② 日志出现 `entering event loop` ③ 零 `[ERROR]` ④ 不命中
  numpy/xlib/OCR 预热这几个致命特征，任一不满足直接 `die`，不出包。
- **云 mac 上那条「零 `[ERROR]`」必须留环境豁免**（2026-11-05 首次真跑踩到）：CI 里
  冒烟必然报两条 `[HOOK] mac CGEventTapCreate failed / hook NOT started` +
  `accessibility_trusted=False`。这是 macOS 的 TCC 辅助功能授权，只能由用户点
  「系统设置 → 隐私与安全性」，命令行写 TCC.db 得先关 SIP，云机做不到——**不是包坏**。
  反过来拿到 `accessibility_trusted=False` 就是正向证据：pyobjc / Quartz / AX API 都
  加载成功、代码真的走到了 `CGEventTapCreate`；真缺模块时日志会是 `No module named`，
  那条**不豁免**。所以脚本只在检测到 `accessibility_trusted=False` 时放行这两条，
  其余任何 `[ERROR]` 照旧致命。代价：macOS 的划词热键只能靠真机首次授权后人工确认。
- macOS 只能真机打：走 Codemagic 免费实例（根目录 `codemagic.yaml`），或任何一台
  macOS 12+ 本机跑脚本。脚本里那些"降级依赖"的钉子（numpy 老平台轮子、onnxruntime
  1.19.0、opencv 4.10.0.84）是为了兼容 macOS 12，**不要跟着 Windows/Linux 升级**。
- Gitee Go 备选：`.workflow/linux-deb.yml`（宿主镜像 glibc 未公开，见该文件头风险说明）。
- 发布仍由发版机执行 `tools/release_gitee.py`：云端构建机只有自己那一份产物，
  不能去重建发行版（会把别的平台的附件删掉），所以云端只追加附件。

### macOS 云构建（Codemagic）怎么开

Codemagic 只认 GitHub/GitLab/Bitbucket 账号登录，但**应用可以指向任意 Git 地址**，
所以不需要把那几个仓库同步过去。

**第一步：解决仓库拉取（关键：凭据填独立字段，不要塞进 URL）**

本机匿名 `git ls-remote https://gitee.com/JingRuirui/manggo-pro-client.git` 是通的
（仓库就是公开的），但 Codemagic 的海外出口 IP 会被 Gitee 要求认证，表现为
`Repository is not accessible` + 报错里带 `Username for 'https://gitee.com'`。
**报错里出现 git 索要用户名，就说明它手上是匿名 URL** —— 凭据没传进去。

踩过的坑：把 `https://JingRuirui:<令牌>@gitee.com/...` 整串贴进 Repository URL，
同时勾着 `Public repository`。Codemagic 会按“公开仓库”处理、剥掉 userinfo 再取，
于是必然 401。官方流程是 **URL 填干净的、凭据填独立输入框**：

| 字段 | 值 |
| --- | --- |
| Repository URL | `https://gitee.com/JingRuirui/manggo-pro-client.git` |
| Public repository | **取消勾选**（取消后才会出现下面两个输入框） |
| Username | `JingRuirui` |
| Password | Gitee 私人令牌（勾 `projects` 权限，非登录密码） |

若这样仍被拒（说明 Gitee 连认证过的海外访问也拦），退 SSH：
`ssh-keygen -t ed25519 -C "codemagic" -f ./codemagic_key -N ""` →
公钥加到 Gitee 仓库 → 管理 → **部署公钥**（只读）→ 私钥上传到 Codemagic 应用
（Add application 时的 `Upload the SSH private key file`，或 App settings →
Repository settings → Repository access settings）→ URL 改
`git@gitee.com:JingRuirui/manggo-pro-client.git`。
注意别勾 `Public repository`，否则 Codemagic 会跳过密钥。

**第二步：建应用并配变量**

1. 用 GitLab 或 Bitbucket 的免费账号登录 https://codemagic.io（只为登录，不用建仓库）；
2. Add application → 选 **Other** → 按上表填 URL + 用户名 + 令牌 → 项目类型选 `Other`
   → 勾 macOS 工作流；
3. Settings → Environment variables 加 `GITEE_TOKEN`（Gitee 私人令牌，projects 写权限），
   分组选 secure；
4. Start new build → 选工作流。约 20 分钟出 zip + dmg，并自动追加到 Gitee 发行版
   （`--no-sums`，校验清单留给发版机统一重建）；
5. 产物同时作为构建 artifact 保留，可在构建页直接下载。

**Python 3.12 不能写进 `environment:`**：Codemagic 的 `environment` 段只认
`flutter / xcode / ubuntu / cocoapods / node / npm / ndk / java / ruby`，写
`python: 3.12` 会被 schema 校验直接打回（`Line 72: contains invalid property 'python'`）。
所以两个工作流都自己拉 `python-build-standalone` 的 `install_only` 包，钉死 tag
（当前 `20261026` / Python `3.12.16`，两个 arch 必须同 tag 同补丁号），理由三条：

- 3.12 是硬要求：`requirements-lock.txt` 按 3.12 锁，macOS 钉的 onnxruntime 1.19.0
  只有 cp310–cp312 轮子，镜像若预装 3.13 直接装不上；
- 包里带 `python/lib/libpython3.12.dylib`（**已实测解包确认**），PyInstaller
  硬性要求共享库版 Python，否则报 `Python was built without a shared library`；
- 不取 GitHub API 的 latest：unauthenticated 的 api.github.com 限额 60 次/小时，
  共享 CI 出口 IP 很容易被用光；而且 API 返回的下载地址里 `+` 编码成 `%2B`，
  用 `grep 'cpython-3\.12\.[0-9]+\+'` 匹配不上。钉 tag + 拼文件名最稳。

升级方式：同时改 `PBS_TAG` 和 `PBS_PYTHON`（两个工作流各一份），并重跑一次验证
`lib/python/` 下仍有 `libpython*.dylib`——工作流自身也有这两道断言。

两个工作流：

| 工作流 | 产物 | 说明 |
| --- | --- | --- |
| `manggo-macos` | `ManggoProClient-macOS-AppleSilicon.zip` / `.dmg` | arm64 原生 |
| `manggo-macos-intel` | `ManggoProClient-macOS-Intel.zip` / `.dmg` | x86_64，见下 |

**Intel 包怎么来的**：Codemagic 只有 Apple Silicon 实例（`mac_mini_m2`/`m4`），
Intel 实例已随全行业退场。所以 Intel 工作流在 M2 机器上装 Rosetta 2，再拉一份
`python-build-standalone` 的 **x86_64 macOS** Python 3.12（解压即用、不需要 sudo），
用 `arch -x86_64` 跑整套 `build-macos.sh`。脚本靠 `uname -m` 判架构，在
`arch -x86_64` 下自然是 x86_64，于是自动切到 `macOS-Intel` 标签和 x86_64 的 numpy
老轮子。脚本第 1 步有**架构一致性硬断言**（Python 的 `platform.machine()` 必须
等于目标架构），防止"文件名写 Intel、实际打的是 arm64"这种最难发现的错包。
PySide6 6.9.3 的 macOS 轮子是 universal2，x86_64 进程读它的 x86_64 切片，
所以产物里的 Qt 库仍是 universal2——在 Intel 上正常，不要 `lipo -thin`
（thin 会破坏后面 codesign 的封印）。

macOS 正式安装包统一由 GitHub Actions「Build packages」构建：仓库 Secrets 里的
`MACOS_SIGN_P12_BASE64` + `MACOS_SIGN_P12_PASSWORD`（固定自签 p12）签名，签名身份
固定，用户的辅助功能/输入监控/屏幕录制授权能跨版本保留；缺 Secrets 或身份与
`packaging/SIGNING.md` 指纹不一致时构建直接失败。本地 `build-macos.sh` 仅作调试，
不再默认出 ad-hoc 包（需显式 `ALLOW_ADHOC_SIGN=1`）。

## 体积：为什么 100+ MB，以及瘦了多少

先说结论：100+ MB 不是代码多，是依赖重。Linux 包实测（prune 后 748 MB、
tar.gz 202 MiB、deb 160 MiB）的构成：

| 块 | 解压后 | 说明 |
| --- | --- | --- |
| opencv（cv2 + opencv_python.libs） | 约 192 MB | RapidOCR 的依赖，含 ffmpeg 编解码和 Qt5 库 |
| PySide6（Qt 库 + 插件 + 翻译） | 约 121 MB | 界面框架本身 |
| onnxruntime | 约 63 MB | RapidOCR 推理引擎 |
| numpy | 约 41 MB | cv2 / onnxruntime 都要它 |
| libpython + 标准库 | 约 66 MB | Python 解释器本体（**不 strip**，见下） |
| RapidOCR 模型 + 代码 | 约 16 MB | 中文检测 + 识别两个 .onnx 模型 |
| Pillow / shapely / pyclipper / yaml 等 | 约 30 MB | 其余依赖 |

已做的瘦身（构建脚本第 5 步自动跑 `packaging/prune.py`）：

- 删 Qt 死重：Quick / Qml / Pdf / Svg / VirtualKeyboard 库和对应插件、
  全部 99 个 Qt 翻译文件（应用从未装 QTranslator，一个都不会被加载）、
  qpdf/qsvg/qtga/qtiff/qwbmp/qwebp/qicns 图片插件、eglfs/linuxfb/vnc
  等嵌入式平台后端。应用只 import QtCore/QtGui/QtWidgets，
  ldd 确认 QtGui/QtWidgets 不链接这些库，删了不影响启动。
- 依赖改 `PySide6-Essentials`：元包还会拉 WebEngine/Pdf/Addons，
  Essentials 只含界面要用的模块。
- **不做 strip、不用 UPX**：这一条是拿故障换来的，别再"顺手优化"——
  - Windows（2026-10-27）：UPX 后的 python312.dll（UPX0/UPX1 段，6.9 MB → 1.8 MB）
    在用户真机上启动报 Failed to load Python DLL、LoadLibrary 内存位置访问无效。
  - Linux（2026-11-05）：GNU strip 会重写 `.so` 段表，破坏 numpy 附带
    `libscipy_openblas64_*.so` 的页内偏移关系，dlopen 报
    `ELF load command address/offset not page-aligned`，numpy 直接导不进来。
  - 代价是 `libpython3.12.so` 从 6.5 MB 变回 28.5 MB（整包多约 22 MB），
    而 200 MB 的包本来就要切分卷，体积增长不改变分卷数量。宁可多 22 MB。
- 压缩级别拉满：mac 用 `zip -9`，Linux 用 `gzip -9`。

刻意没动、也别再动的部分：opencv 的 ffmpeg/Qt5 库。ldd 证明
cv2.abi3.so 启动时就直接链接它们，删了截图 OCR 会起不来；
RapidOCR 声明的依赖就是完整版 opencv-python，换 headless 要
--no-deps 手动钉依赖，省得不多、断得容易。

所以这轮瘦身的目标是“去掉纯死重”，不是“压到几十 MB”：
Qt + Python + numpy + onnxruntime + cv2 的底子就在那儿，
不砍功能的话 100 MB 量级是下限。真想进 50 MB 以内，
只能动结构：把截图 OCR 一整条线（cv2 + onnxruntime + RapidOCR + numpy，
解压后约 310 MB）拆成首次使用时按需下载的插件，主包只剩界面 + 翻译——
那是另一个决定，用户拍板了再做。

## 绝不打包的东西

`history.sqlite3`（用户翻译历史）、`config.json`（可能含 API Key）、
`debug_app.log`、`.app.pid` 都不在 PyInstaller 的 datas 里。
首次启动会在程序目录旁新建空历史库。
