# 三端安装包构建与 CI 可行性

| 平台 | 产物 | 构建方式 | 状态 |
| --- | --- | --- | --- |
| Android | APK / AAB | ✅ GitHub Actions `ubuntu-latest` 直接可跑 | 已配置（`android.yml`）；GitHub 账号停用期间由 Gitee `android-latest` 承载 |
| iOS | IPA | ✅ **Codemagic `mac_mini_m2`（当前主用，手动触发）**；GitHub Actions `macos-15` 为备份 | 未签名 IPA，构建链已跑通；签名包需付费账号（`codemagic.yaml` 的 `manggo-ios` + `tools/ci/build-ios.sh`） |
| HarmonyOS NEXT | HAP | ✅ **自备 Linux 主机跑 `tools/ci/build-hap-linux.sh`（推荐）**；Gitee Go 云端为备选；本地 DevEco 做首编译核对 | 脚本 / 流水线均已就绪，**脚本还没在任何真实 Linux 主机上执行过** |

Android / iOS 两章已实跑验证过（见下文）。三端技术路线不变：Android / iOS 用 Flutter，
HarmonyOS NEXT 用原生 ArkTS / ArkUI。

> GitHub 账号 2026-11-05 被停用（push 403），`.github/workflows/*` 里的境外轨道全部触发不了。
> 现在真正在跑的迁移路径：macOS 桌面端与 iOS 走 Codemagic（`codemagic.yaml`），
> Android 发版走本机/云端 `tools/release_gitee.py` 推到 Gitee `android-latest`。


HarmonyOS NEXT 的构建命令三条路径完全一样（都是 `hvigorw assembleHap`），区别只在**谁当宿主**。
按推荐度排列：

| # | 路径 | 入口 | 宿主 | 为什么排这个位置 |
| --- | --- | --- | --- | --- |
| 1 | **自备 Linux 主机**（推荐，当前主用） | `tools/ci/build-hap-linux.sh` | 自己的 Linux x86_64 主机 / 虚拟机 / WSL2 | 磁盘、内存、网络全部自己可控；HarmonyOS CLI 解压后体积很大，云端宿主最容易在这里挂 |
| 2 | Gitee Go 云端（备选） | 仓库根 `.workflow/harmony-hap.yml` | Gitee Go 云端编译插件 `build@maven`（CentOS 8.3） | 不用自己准备机器，但个人版无自定义镜像、磁盘规格未公开，**风险高于自备主机** |
| 3 | 本地 DevEco Studio（核对） | `mobile/harmony` → Build Hap(s) | 本机 DevEco Studio / HarmonyOS SDK | 开发调试、首次编译核对（U1–U13），不适合当「出包的唯一来源」 |

另有 `.github/workflows/harmony.yml`（GitHub Actions 托管 `ubuntu-latest`）保留着，是**境外轨道**：
GitHub 账号被停用期间（`remote: Your account is suspended`，403）触发不了，恢复后仍可用。
它不参与上面三条路径的排序，但文件不能删、口径要与另外三条保持一致（命令 / 签名变量 / 产物命名）。

---

## Android

`.github/workflows/android.yml`

- runner：`ubuntu-latest`，预装 Android SDK（`ANDROID_SDK_ROOT=/usr/local/lib/android/sdk`）
- JDK：`actions/setup-java@v4` + temurin 17（Flutter 3.47 要求 17）
- 产物：`build/app/outputs/flutter-apk/*.apk`，手动触发可选 `appbundle` / `both`
- 签名：
  - 没配密钥 → 用 debug key 签名，**可以直接装机**，但不能上架 Google Play
  - 配了密钥 → 走正式签名，可上架

### 配正式签名（可选）

1. 生成 keystore：

```bash
keytool -genkey -v -keystore upload-keystore.jks \
  -keyalg RSA -keysize 2048 -validity 10000 -alias upload
```

2. 转 base64 填入 Secrets：

| Secret | 内容 |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | `upload-keystore.jks` 的 base64 |
| `ANDROID_STORE_PASSWORD` | keystore 密码 |
| `ANDROID_KEY_PASSWORD` | key 密码 |
| `ANDROID_KEY_ALIAS` | 别名（如 `upload`） |

转换命令：

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("upload-keystore.jks")) | Set-Clipboard
```

> `android/key.properties` 和 `*.jks` 已在 `mobile/android/.gitignore` 中忽略，不会误提交。

---

## iOS

**主用**：`codemagic.yaml` 的 `manggo-ios` → `tools/ci/build-ios.sh`

- 实例：`mac_mini_m2`，Flutter 用镜像的 `stable`（不钉 Xcode 版本，真实版本由脚本第一步打印）
- 触发：**手动**（工作流里故意不写 `triggering`）。两个 macOS 桌面端工作流已经占满每次 push，iOS 再自动跑会吃穿 500 分钟/月额度
- 产物：`ManggoPro-<版本>-<构建号>-ios-unsigned.ipa`，发到 Gitee 滚动发行版 `ios-latest`（`--replace` 覆盖，不堆积附件）
- 签名：**未签名**。没有 Apple 付费账号就拿不到证书，用户侧用 Sideloadly / AltStore 以自己的 Apple ID 重签（免费账号 7 天到期）
- 四类硬断言：含 arm64 / `CFBundleVersion`==外部构建号 / 键盘扩展已嵌入且 point 正确 / Bundle ID 与版本号一致，任何一条不过就直接失败不产出包

**备份**：`.github/workflows/ios.yml`（GitHub Actions `macos-15`）

- 写得很完整：未签名、ad-hoc/app-store 签名（`IOS_CERT_P12` / `IOS_CERT_PASSWORD` / `IOS_PROVISION_PROFILE` / `IOS_TEAM_ID`）、可选直传 TestFlight（`ASC_KEY_ID` / `ASC_ISSUER_ID` / `ASC_PRIVATE_KEY`）
- GitHub 账号停用期间触发不了，账号恢复后可直接用

详细步骤见 [`ios-ci.md`](./ios-ci.md)。

---

## HarmonyOS NEXT（路径一 自备 Linux 主机（推荐）／路径二 Gitee Go 云端（备选）／路径三 本地 DevEco）

工程侧契约见 [`../harmony/BUILD.md`](../harmony/BUILD.md)。
最终执行者始终是 `hvigorw` + HarmonyOS SDK，三条路径都只是把 DevEco 里的 `assembleHap`
命令行化；**没有引入 Flutter OHOS**，也没有改成混合工程。

---

### 路径一：自备 Linux 主机（推荐，当前主用）

一句话：**在自己的 Linux x86_64 机器上跑一条命令**
`./tools/ci/build-hap-linux.sh`，脚本自己下载 CLI、装依赖、编译、收集 HAP。

#### 为什么选这条路（而不是 Gitee Go 云端）

- **磁盘可控**：HarmonyOS Command Line Tools 的 Linux 包本身约 **1.94 GiB**，解压后体积更大；
  而 Gitee Go 个人版的磁盘规格**官方未公开**，云端跑挂的概率高。自备主机可以挂大盘、
  可以 `WORK_DIR` 指到大分区。
- **网络可控**：CLI 默认从 GitHub Release 取，国内网络经常超时；自备主机可以走代理，
  也可以把包预先转存到内网文件服务器再 `HARMONYOS_CLI_URL` 指过去。
- **可复用缓存**：CLI 解压一次就长期复用（脚本幂等，见下），不必每次重新下 2 GiB；
  Gitee Go 免费额度只有 200 分钟/仓库，每次重下 2 GiB 很吃额度。
- **排障快**：日志就在本机，`bash -x` 随便开，不用等云端排队。

#### 环境要求

| 项 | 要求 | 说明 |
| --- | --- | --- |
| 架构 | **x86_64 / amd64** | HarmonyOS Command Line Tools 只有 Linux x64 版；脚本检测到其他架构会直接报错退出 |
| glibc | **≥ 2.28** | CLI 的硬要求。CentOS 7（2.17）、Ubuntu 18.04（2.27）不满足，脚本会报错退出。CentOS 8+/Rocky 8+/Ubuntu 20.04+/Debian 11+ 都行 |
| JDK | **≥ 17** | 脚本会解析 `java -version` 并比对，低于 17 直接报错并给出安装命令 |
| 磁盘 | **建议 ≥ 60GB 可用** | 脚本按 `MIN_DISK_GB`（默认 60）给警告，但**不退出**——你的机器可能刚好够；真卡在解压/编译时要先怀疑磁盘 |
| 内存 | 建议 16GB | 官方建议值；太小会编译极慢甚至 OOM |
| 网络 | 能访问 CLI 下载源 | 默认是 `github.com` Release；访问不了就用 `HARMONYOS_CLI_URL` 换国内镜像 / 内网地址 |
| 其他工具 | `curl`、`tar`；`.zip` 包另需 `unzip` | 脚本会检查，缺了给安装命令（`apt` / `dnf` / `yum` / `zypper` / `pacman`） |

#### 快速开始

```bash
# 1. 拉代码（Gitee 仓库，GitHub 账号当前被停用）
git clone https://gitee.com/JingRuirui/manggo-pro-client.git
cd manggo-pro-client
git checkout main

# 2. 一条命令出包（默认走社区镜像 5.0.13.200，自带 sha256 校验）
./tools/ci/build-hap-linux.sh

# 3. 产物在 mobile/harmony/dist/ 下，脚本最后会打印可直接粘贴的摘要和产物绝对路径
ls -lh mobile/harmony/dist/*.hap
```

用华为官方 Linux CLI 包（官方是 `.zip`，需登录华为账号拿直链）：

```bash
HARMONYOS_CLI_URL='https://<官方直链>/commandline-tools-linux-x64-<版本>.zip' \
HARMONYOS_CLI_SHA256='' \
./tools/ci/build-hap-linux.sh
```

`HARMONYOS_CLI_SHA256` 留空表示跳过校验（会有 `!!` 警告）；官方直链有时效，403/404 时重新取链接。

#### 参数表（全部可选，走环境变量；常用的也有同名命令行参数）

| 变量 | 默认值 | 作用 |
| --- | --- | --- |
| `HARMONYOS_CLI_URL` | 社区镜像 `5.0.13.200` 的第一个分片 `ohos-sdk-linux-amd64.tar.gz.aa` | CLI 包地址。支持 `.zip` / `.tar.gz` / `.tgz` / `.aa` 分片（`.aa` 会自动接着下 `.ab`/`.ac`… 直到 404，然后按序拼成完整包）。命令行参数 `--cli-url` |
| `HARMONYOS_CLI_SHA256` | `0440e2a1…e10b4f`（社区镜像拼接后的整体哈希） | 非空才校验。**换了 CLI 地址必须同步换它，或显式置空跳过** |
| `WORK_DIR` | `$HOME/ohos-sdk` | CLI 下载与解压目录（想放大盘就改这里）。命令行参数 `--work-dir` |
| `HARMONY_BUILD_MODE` | `release` | 透传 `-p buildMode=`，可设 `debug`。命令行参数 `--build-mode` |
| `PRODUCT` | `default` | 透传 `-p product=`。命令行参数 `--product` |
| `DIST_DIR` | `<仓库根>/mobile/harmony/dist` | HAP 输出目录（已被 `.gitignore` 忽略；与 Gitee Go 的 `artifacts.path` 同一目录）。命令行参数 `--dist-dir` |
| `HARMONY_DIR` | `<仓库根>/mobile/harmony` | 鸿蒙工程目录 |
| `SKIP_OHPM_INSTALL` | `0` | 设 `1` 跳过 `ohpm install --all`，复用已有 `oh_modules` 加速重编。命令行参数 `--skip-ohpm-install` |
| `FORCE_DOWNLOAD` | `0` | 设 `1` 强制重新下载 CLI（默认幂等，已解压就跳过）。命令行参数 `--force-download` |
| `MIN_DISK_GB` | `60` | 磁盘警告阈值（只警告不退出） |
| `JAVA_VERSION_MIN` | `17` | JDK 版本下限 |
| `HARMONY_P12_BASE64` 等 6 个 | 空 | 签名变量，见下节；**6 个齐全才签名** |
| `HARMONY_SIGN_ALG` | 空（脚本内默认 `SHA256withECDSA`） | RSA 证书可设 `SHA256withRSA` |
| `KEEP_SIGNING_MATERIALS` | `0` | 构建结束后是否保留 `mobile/harmony/signing/` 里的签名材料（默认清理） |

脚本内部阶段标号（排障时按标号定位，与 Gitee Go 侧标号完全一致——两处跑的是同一份脚本）：

```
[1/9] 构建节点自证（架构 / 磁盘 / 内存 / CPU / glibc）
[2/9] 基础工具检查（curl / tar / unzip / JDK 版本）
[3/9] 获取 Command Line Tools（下载 / 校验 / 解压）
[4/9] 配置工具链环境（PATH / NODE / SDK / NDK）
[5/9] 配置 npm·ohpm 镜像源
[6/9] 安装 ohpm 依赖
[7/9] 注入签名（可选，未配齐则出未签名包）
[8/9] 编译 HAP（hvigorw assembleHap）
[9/9] 收集产物并打印摘要
```

常用参数示例：

```bash
./tools/ci/build-hap-linux.sh --build-mode debug          # 出 debug 包
./tools/ci/build-hap-linux.sh --skip-ohpm-install         # 复用 oh_modules，二次编译提速
./tools/ci/build-hap-linux.sh --force-download            # 换了 CLI 地址必须强制重下
./tools/ci/build-hap-linux.sh --cli-url 'https://<国内镜像>/ohos-sdk-linux-amd64.tar.gz.aa'
./tools/ci/build-hap-linux.sh --dist-dir /data/out        # 产物换个地方放
./tools/ci/build-hap-linux.sh -h                          # 全部参数与说明
```

#### 幂等与产物

- **幂等**：`$WORK_DIR/command-line-tools/bin/hvigorw` 已存在且可执行时，跳过下载与解压
  （`FORCE_DOWNLOAD=1` 可强制重下）。解压成功后会删掉 2 GiB 的归档包释放空间，解压失败则保留，
  不必重下。`SKIP_OHPM_INSTALL=1` 可复用 `oh_modules`。
- **产物**：`mobile/harmony/entry/build/default/outputs/default/*.hap` → 复制到 `DIST_DIR`，
  命名 `ManggoPro-<buildMode>-<signed|unsigned>-<UTC 时间戳>-<sha256 前 12 位>.hap`
  （签名时优先挑带 `signed` 的；注意 `unsigned` 里也含 `signed` 字样，脚本先判 unsigned 再判 signed）。
  脚本会打印文件大小、`sha256sum`，并在结尾输出一段**可直接粘贴的摘要**（主机/JDK/CLI 版本/签名状态/产物路径/哈希/耗时）。
- **退出码**：`assembleHap` 非 0 → 以该退出码结束；`assembleHap` 返回 0 但**没产出任何 HAP**
  → 也判失败（退出码 1），并打印产物目录内容、`entry/build` 前两级、以及「怎么留日志」的建议。
- **不污染工作树**（自备主机特有，云端工作区是一次性的所以不需要）：注入签名前脚本会把
  `mobile/harmony/build-profile.json5` 备份到 `$WORK_DIR`，**退出时（成功或失败都）自动还原**，
  保证仓库提交值永远是 `"signingConfigs": []`；签名材料默认也在退出时从
  `mobile/harmony/signing/` 清掉（`KEEP_SIGNING_MATERIALS=1` 可保留）。脚本不做 commit / push。

#### 签名变量（可选，6 个齐全才注入）

| 变量 | 内容 |
| --- | --- |
| `HARMONY_P12_BASE64` | `.p12` 密钥库的 base64 |
| `HARMONY_P12_PASSWORD` | 密钥库密码 |
| `HARMONY_KEY_PASSWORD` | key 密码 |
| `HARMONY_KEY_ALIAS` | 密钥别名 |
| `HARMONY_CER_BASE64` | `.cer` 证书的 base64 |
| `HARMONY_P7B_BASE64` | `.p7b` profile 的 base64 |

生成 base64：

```bash
base64 -w 0 manggo.p12 > p12.b64 && echo "已生成 p12.b64（内容即 HARMONY_P12_BASE64 的值）"
```

- 6 个齐全 → 解码到 `mobile/harmony/signing/`（被 `.gitignore` 的 `**/signing*/` 忽略），
  调 `tools/ci/harmony_signing.py` 在**工作区内**给 `build-profile.json5` 注入 `signingConfigs`；
  仓库提交值永远保持 `"signingConfigs": []`，脚本不做 commit / push。
- 缺任意一个 → 打印缺失清单，**照常构建**，产出**未签名 HAP**，并在摘要里标「不可安装到真机」。
- 密码 / 别名只通过环境变量传给签名脚本，**脚本全程不 echo 任何密钥值**。

#### 常见失败排查

| 现象（按脚本阶段标号定位） | 原因 | 处置 |
| --- | --- | --- |
| `[1/9]` 报磁盘偏小 / 卡在 `[3/9]` 解压 | 磁盘不足（CLI 包 1.94 GiB + 解压后更大） | 清理旧 `$WORK_DIR`；把 `WORK_DIR` 指到大盘；至少留 60GB 以上 |
| `[1/9]` 报 `glibc x < 2.28` 并退出 | 系统太老（CentOS 7 / Ubuntu 18.04） | 换 CentOS 8+/Ubuntu 20.04+/Debian 11+；或容器里跑（`--network host`，镜像用较新的 glibc 基础镜像） |
| `[1/9]` 报架构不是 x86_64 | ARM 主机 / Apple Silicon | 换 x86_64 机器，或用 x86_64 虚拟机（QEMU / 云主机） |
| `[2/9]` 报 Java 版本低于 17 | JDK 太老或多 JDK 抢 PATH | 按提示装 JDK 17，并用 `JAVA_HOME` + `PATH` 指到 17 |
| `[3/9]` 报一个分片都没下载成功 / `403` / 超时 | 访问不了 `github.com`，或官方 CDN 直链过期 | 走代理；或把 CLI 包转存到国内可直连位置（对象存储 / 内网文件服务器），改 `HARMONYOS_CLI_URL` + `HARMONYOS_CLI_SHA256` |
| `[3/9]` `sha256 不匹配` | 换了 CLI 地址没换哈希 | 更新 `HARMONYOS_CLI_SHA256`；确认无需校验时显式 `HARMONYOS_CLI_SHA256=` 置空 |
| `[3/9]` 报「解压后没有可执行的 hvigorw」并打印目录树 | 压缩包顶层目录不叫 `command-line-tools/` | 按打印出的实际目录名手工改名，或换正确的包；脚本已尝试 `chmod +x` |
| `[3/9]` 报缺 `unzip` | 用的是 `.zip` 包但系统没装 `unzip` | `sudo apt install -y unzip` / `sudo dnf install -y unzip`；或改用 `.tar.gz` 包 |
| `[6/9]` `ohpm install` 拉包失败 | 镜像源不通 / SSL 问题 | 确认 `ohpm config get registry` 指向 `https://repo.harmonyos.com/ohpm/`；国内网络可用 `ohpm config set strict_ssl false` 临时绕过证书问题（事后记得改回） |
| `[6/9]` `ohpm ERROR: NOTFOUND package '@ohos/hvigor-ohos-plugin@…'` | 把 hvigor 插件写进了 oh 包依赖。它是 **npm** 包（只在 `repo.harmonyos.com/npm`），`ohpm install` 会把它当 ohpm 包去 `repo.harmonyos.com/ohpm` 解析，必然 404 | 删掉 `oh-package.json5` 的 `devDependencies` 与 `hvigor/hvigor-config.json5` 的 `dependencies` 里的该声明，改用 `modelVersion`（一体化工程插件由 hvigor 自带）。脚本 `[6/9]` 已加前置拦截，会直接给这条修法 |
| `[8/9]` `assembleHap` 报 SDK 版本不匹配 | CLI 自带 SDK 与工程 `compileSdkVersion` 不同代 | 换与工程同代的 5.0.x CLI（不要用 26.x）；自备主机脚本 `[4/9]` 会读 CLI 的 `sdk-pkg.json` 比对并给出 `sed` 修法；详见本文「版本对齐风险」 |
| `[9/9]` 说没找到 `.hap` | 编译其实失败了，或输出路径不对 | 先看 `[8/9]` 的 hvigor 报错；再按提示 `bash -x tools/ci/build-hap-linux.sh 2>&1 \| tee build-hap.log` 留全量日志 |

---

### 路径二：Gitee Go 云端（备选）

> **风险提示（先读这段）**：这条路径是备选。个人版 Gitee Go 没有自定义 Docker 镜像、
> 磁盘规格官方未公开，而 HarmonyOS CLI 解压后体积很大，**云端失败的概率明显高于自备主机**。
> 只有在「手头没有 Linux 机器、又急着要一次构建」时才优先用它；一旦云端因磁盘或网络失败，
> 回到路径一。

#### 为什么保留这条轨道

GitHub 账号 `programmerguohuajing` 被停用（`remote: Your account is suspended`，403），
GitHub Actions 在账号恢复前**无法触发**。代码已迁到 Gitee（`JingRuirui/manggo-pro-client`），
于是把同一套 `hvigorw assembleHap` 也搬到了 Gitee Go 上跑，产物走 Gitee Go 的 artifacts
暂存下载。它的价值是**完全不用自己备机器**；代价是磁盘与网络都不可控，所以排在路径一之后。

#### 插件与镜像事实（来自 Gitee 帮助中心，逐条可查）

| 项 | 值 |
| --- | --- |
| 插件 | `step: build@maven`（云端编译插件） |
| 基础镜像 | **CentOS Linux release 8.3.2011**（glibc **2.28**） |
| JDK | `jdkVersion` 支持 `6、7、8、9、10、11、13、17`，本流水线取 **17** |
| Maven | `mavenVersion` 支持 `2.2.1、3.2.5、3.3.9、3.5.2、3.5.3、3.5.4、3.6.1、3.6.3`，本流水线填 `3.6.3`（**只作为插件必填项，实际不跑 mvn**） |
| `commands` | 任意 shell 命令（本流水线只有一行：`export …; bash tools/ci/build-hap-linux.sh`，构建逻辑全在脚本里，yml 不重复） |

**为什么偏偏选它**：HarmonyOS Command Line Tools 要求 **glibc ≥ 2.28 + JDK 17**。
个人版可用的云端编译插件里，只有 `build@maven` / `build@gradle` / `build@php` / `build@python`
是 CentOS 8.3（glibc 2.28）且 `jdkVersion` 能到 17；`build@nodejs` 是 **CentOS 7.6（glibc 2.17）**，
直接被 glibc 门槛否掉。所以拿 `build@maven` 当「CentOS 8.3 + JDK 17 的命令行宿主」。

#### 能力边界（如实写，别当成 GitHub Actions 的等价替代）

- **个人 / 社区版没有「自定义 Docker 镜像跑脚本」插件**——那是企业版的
  `/enterprise/pipeline/plugin/image-script-run`，本项目用不了。
- **没有通用 shell 构建插件**。插件只有 `build@maven` / `build@gradle` / `build@nodejs` /
  `build@python` / `build@go` / `build@php` / `build@docker` 与 `test@*`、`deploy@*`。
  `shell@agent` 是**部署到主机组**（需要先有主机组），不是构建节点，不能拿来做编译。
- **磁盘规格官方未公开**，这是本轨道最大的未确知项。HarmonyOS CLI 包本身约 **1.94 GiB**
  （两个分片 1 GiB + 0.94 GiB），解压后更大；流水线第一步就 `df -h` 把磁盘打印出来自证。
- **免费额度**：单仓库 **200 分钟**、个人每月 **1000 核分**（≈ 2C4G 跑 500 分钟）。
  一次 HAP 构建约 10~25 分钟，额度紧，因此**不加定时触发**（`triggers.schedule`），只在 push 时跑。
- 触发方式、并行度、缓存能力都比 GitHub Actions 弱；没有 `concurrency` 取消在跑任务这种能力。

#### 触发与产物

- 触发：`push` 到 `main`（`triggers.push.branches.precise` 精确匹配）。
  本地推送、分支合并、PR 合并都会命中。
- **与本脚本共用同一份构建逻辑**：Gitee Go 侧的 step 只做「变量透传 + 调用
  `tools/ci/build-hap-linux.sh`」，差异只在执行环境（云端 CentOS 8.3 节点 vs 你的主机），
  不存在第二套命令。改 bug 只改脚本这一处，两条路同时生效。
- 构建命令（`.workflow/harmony-hap.yml` 里就这一行，不是内联脚本）：

```yaml
commands:
  - export HARMONYOS_CLI_URL="${HARMONYOS_CLI_URL:-}" ... DIST_DIR="${DIST_DIR:-mobile/harmony/dist}" ...; bash tools/ci/build-hap-linux.sh
```

- 产物：`entry/build/default/outputs/default/*.hap` → 收集到 `mobile/harmony/dist/`，
  命名为 `ManggoPro-<buildMode>-<signed|unsigned>-<构建号>-<sha256 前 12 位>.hap`
  （`构建号` 取 `${GITEE_PIPELINE_BUILD_NUMBER}`，本机跑则取时间戳），然后通过 step 的
  `artifacts: [{ name: HARMONY_HAP, path: [./mobile/harmony/dist] }]` 暂存。
  **`DIST_DIR` 由 yml 显式传成 `mobile/harmony/dist`，与 `artifacts.path` 严格指向同一目录**，
  避免脚本默认值哪天变动导致「产物落在别处、artifacts 收空」。
- **artifacts 保留 7 天**（Gitee Go 文档原文：开启后暂存构建产物，但不上传制品库，**7 天后自动清除**）。
  下载位置：流水线构建详情页 → 产物 / 暂存物。不建 Release、不传制品库，与 GitHub 侧「只出 artifact」一致。
- 脚本里还会打印每个 HAP 的 `sha256sum`，便于和下载到本地的包比对。

#### 需要在 Gitee 网页配置的变量

**非敏感变量**（CLI 地址 / sha256 / SDK 代次 / 构建模式 / ohpm 源）的默认值直接写在 yml 的
`variables` 里，改配置就改那一处；**密钥类变量（6 个签名项）yml 只引用 `${...}` 绝不写值**，
在「仓库 → 设置 → 环境变量 / 凭据」里配，不要提交进仓库。

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `HARMONYOS_CLI_URL` | ✅ | CLI 包地址。默认值已写在 yml `variables` 里（社区镜像 5.0.13.200 的第一个分片 `.tar.gz.aa`）。**注意：Gitee 节点在国内，直连 github.com 很可能超时**，失败时把包转存到 Gitee Release / 华为云 OBS 等国内可直连位置，改成单文件 `.zip` 或 `.tar.gz` 直链 |
| `HARMONYOS_CLI_SHA256` | 强烈建议 | 完整包 sha256。yml 默认值取自同 Release 的 `ohos-sdk-linux-amd64.tar.gz.sha256`（分片按序拼接后的整体哈希）。留空则跳过校验并打 `WARN` |
| `HARMONY_SDK_VERSION` | 建议 | 期望的 CLI 代次，仅用于日志自证，默认 `5.0.13.200`（HarmonyOS 5.0.x，与工程 API 12 同代）。**不要换成 26.x** |
| `HARMONY_BUILD_MODE` | 建议 | `release`（默认）/ `debug`，透传 `-p buildMode=` |
| `HARMONY_OHPM_REGISTRY` | 可选 | ohpm 源，默认官方源 `https://repo.harmonyos.com/ohpm/` |
| `HARMONY_P12_BASE64` | 可选 | `.p12` 密钥库的 base64 |
| `HARMONY_P12_PASSWORD` | 可选 | 密钥库密码 |
| `HARMONY_KEY_PASSWORD` | 可选 | key 密码 |
| `HARMONY_KEY_ALIAS` | 可选 | 密钥别名 |
| `HARMONY_CER_BASE64` | 可选 | `.cer` 证书的 base64 |
| `HARMONY_P7B_BASE64` | 可选 | `.p7b` profile 的 base64 |

6 个签名变量**必须同时齐全**才注入签名；缺任意一个就打印缺失清单、照常构建、
产出**未签名 HAP**，并在日志里写明「不可安装到真机」。脚本**绝不 echo 任何密钥值**。

变量命名约束（Gitee 文档）：Key 支持数字 / 字母 / 中划线 / 下划线，最大 32 字符，
`GITEE_` 与 `GO_` 是系统保留字；Value 最大 256 字符。上表的 Key 都满足。

> 顺带说明一个实现细节：流水线里的 `${VAR}` 到底是「Gitee 文本替换」还是「注入环境变量」，
> 官方文档没有明说（文档只写「使用 `${GITEE_xxx}` 或 `$GITEE_xxx` 可以引用参数」）。
> 因此 yml 的 `commands` 用 **`export VAR="${VAR:-}"`** 兜空（不是 `${VAR:-默认值}`，yml 里不放
> 任何默认值）：文本替换模型下它被替换成实际值；环境变量模型下 bash 直接继承；两种模型都
> 拿不到值时展开为空串，脚本里的 `${VAR:-默认值}` 再兜一次——而脚本默认值与 yml `variables`
> **逐字一致**，所以不会跑出第二套口径。用 `:-` 而不是裸 `${VAR}` 的好处是：即使宿主 shell
> 开了 `set -u`，空值也不会报「未绑定变量」。

#### Gitee Go 首跑必查清单

> 下面 `[n/9]` 与路径一完全同一套标号——两处跑的是同一个 `tools/ci/build-hap-linux.sh`。

1. **磁盘**：看流水线第 `[1/9]` 段的 `df -h` 输出。CLI 包 ~1.94 GiB，解压后更大。若磁盘不够，
   流水线会在解压或构建阶段失败（脚本会在解压后立即删包释放空间，但空间本身要够）。
2. **GitHub 网络可达性**：看第 `[3/9]` 段的分片下载日志。若 `.aa` 就 404 / 超时，
   说明节点连不上 GitHub releases，按上表把 CLI 包转存到国内位置再改 `HARMONYOS_CLI_URL`。
3. **`hvigorw -v` / `ohpm -v`**：看第 `[4/9]` 段工具链自证。非 0 退出只是 `WARN`，
   真正的结论看第 `[8/9]` 段的 `assembleHap`。
4. **SDK 代数对齐**：CLI 必须是 5.0.x 一代，与 `build-profile.json5` 的
   `5.0.0(12)` 同代。打印的 SDK / API 版本对不上时按「版本对齐风险」一节处理。
5. **签名**：看第 `[7/9]` 段。没配齐签名变量属正常路径（出未签名 HAP），
   但下载后装真机会失败，别把它当成签名链路已通。

---

### 路径三：本地 DevEco Studio（首编译核对）

出包的**唯一靠谱来源**是路径一（自备 Linux 主机）；DevEco Studio 保留给开发调试与
**首次编译核对**，不做自动出包：

1. **DevEco Studio**（建议 5.0 及以上、API 12）打开 `mobile/harmony` → 等 Sync 完成；
2. **File → Project Structure → Signing Configs** → 勾选 **Automatically generate signature**
   （自动签名需登录华为账号），IDE 会在本地生成证书与 profile 并写回 `build-profile.json5`；
3. **Build → Build Hap(s)**，产物在 `entry/build/default/outputs/default/`；
4. 按 [`../harmony/BUILD.md`](../harmony/BUILD.md) 的 **U1–U13 清单**逐条核对 Kit API / 资源 /
   syscap 字符串（13 条，一条都不能跳）。

> ⚠️ DevEco 自动签名会**改写本地的 `build-profile.json5`**（这是 IDE 正常行为）。
> 提交前务必把它恢复成 `"signingConfigs": []`，不要把证书路径或密码带进仓库。

---

### 附：GitHub Actions 轨道（境外，账号恢复后可用）

`.github/workflows/harmony.yml`。GitHub 账号被停用期间触发不了，文件保留不动，
恢复后与路径一、路径二口径一致（同一套命令、同一组签名变量名、同样的产物命名思路）。

#### 触发与产物

- 触发：`push` / `pull_request`（`main`；命中 `mobile/harmony/**`、
  `.github/workflows/harmony.yml`、`tools/ci/**`、`mobile/docs/ci-matrix.md`）与
  `workflow_dispatch`（`build_mode` = release/debug、`sdk_source` = community/official、
  可选 `harmony_sdk_version` / `compatible_sdk_version`）。
- 构建命令（在 `mobile/harmony` 下）：

```bash
hvigorw assembleHap --mode module -p product=default -p buildMode=release --no-daemon
```

- 产物：`entry/build/default/outputs/default/*.hap` → 复制到 `mobile/harmony/dist/`，
  由 `actions/upload-artifact@v4` 上传为 `harmony-hap`（保留 14 天，
  `if-no-files-found: error`）。产物名带 `signed` / `unsigned` 与 sha256 短摘要，
  配齐签名 Secrets 时优先挑带 `signed` 的 HAP。
- **只出 artifact**：不建滚动 Release、不生成 `version.json`。构建摘要（是否签名、
  CLI SDK / API 版本、产物名与 sha256）写入 `$GITHUB_STEP_SUMMARY`。

#### GitHub Actions runner 与依赖门槛

| 项 | 值 |
| --- | --- |
| runner | `ubuntu-latest`（GitHub 托管，64 位 Linux X64，glibc ≥ 2.28），`timeout-minutes: 60`，**不用 self-hosted** |
| JDK | `vars.HARMONY_JDK_VERSION`，默认 17（CLI 5.0.x）；CLI 26+ 需改成 21 |
| 原生依赖 | `libgl1-mesa-dev`（官方命令行构建文档要求 libGL1，用于纹理压缩工具链） |
| 磁盘 | 官方建议 16GB 内存 / 100GB 磁盘；`ubuntu-latest` 预装 Android SDK、.NET、CodeQL、Swift 后只剩约 14GB，workflow 先清预装大件再 `df -h` 自证 |
| 工具链自证 | `java -version`、`node -v`、`hvigorw -v`、`ohpm -v`、`df -h` |
| npm 镜像 | `npm config set registry https://repo.huaweicloud.com/repository/npm/` + `npm config set "@ohos:registry" https://repo.harmonyos.com/npm/`；一体化工程**不再**声明 `@ohos/hvigor-ohos-plugin`（插件随 hvigor 提供），这两条只在工程另加 npm 三方库时才必需，保留作兜底 |
| ohpm 镜像 | `ohpm config set registry`（`vars.HARMONY_OHPM_REGISTRY` 默认 `https://ohpm.openharmony.cn/ohpm/`）+ `ohpm config get registry` 自证，`ohpm install --all`（工程根 + 各 module） |

#### GitHub Actions：Command Line Tools 获取与供应链风险

华为官方提供 Linux 版 Command Line Tools（内含 HarmonyOS SDK、`hdc`、`hvigorw`、
`ohpm`）与《Setting Up a Pipeline》文档，但**官方下载需登录华为账号、没有固定长期
直链、CDN 直链有时效**，过期会 403 / 404。因此：

- **默认（community）**：`ErBWs/setup-ohos@v1`，从 `ErBWs/ohos-sdk` 的 Release 下载
  Linux CLI 资产，其 `setup.sh` 会用同名 `.sha256` 文件做校验，并把
  `command-line-tools/bin`、`command-line-tools/tool/node/bin` 加进 `PATH`，导出
  `HOS_SDK_HOME` / `OHOS_NDK_HOME`；workflow 额外补 `NODE_HOME` / `HDC_HOME`。
  `v1` 是 **Linux X64 专用**旧 tag（其 `setup.sh` 首行即拒绝非 Linux / X64）；README 里
  「v2 + CLI ≥ 6.1.1.280」的限制**只针对 macOS / Windows**，本项目跑 `ubuntu-latest`
  正好匹配 v1。若将来 v1 tag 失效，需**手工**把 `uses:` 改成 `@v2`，并重新核对安装
  路径、`version` 取值与 outputs —— `uses:` 键不接受表达式，**不能靠变量切换**，
  本项目也不为此新增 var。
- **覆盖（official）**：配置 `vars.HARMONYOS_CLI_URL` 为官方 Linux CLI 直链（或手动
  `workflow_dispatch` 选 `sdk_source=official`），同时强烈建议配
  `vars.HARMONYOS_CLI_SHA256` 做校验；不配 sha256 会打 `::warning`。
  **官方 Linux 包为 `.zip`**（官方原文用 `unzip`），社区镜像才是重打包的 `.tar.gz`；
  workflow 会按 URL 后缀自动分流到 `unzip` 或 `tar -xzf`，sha256 校验与解压共用
  同一个归档变量。无论哪种包，解压后都要通过 `command-line-tools/bin/hvigorw`
  可执行性自证。
- **风险与维护**：社区镜像是第三方产物，存在供应链信任与可用性风险；官方直链失效时
  由仓库管理员重新登录华为开发者账号取新直链并更新 `vars.HARMONYOS_CLI_URL`
  （必要时同步更新 sha256）。两者都拿不到时，CI 会在下载步骤明确失败，
  不会静默降级。
- 无论走哪条通道，CLI 都解压到 `$HOME/ohos-sdk/command-line-tools`，
  `hvigorw` 从 `bin/` 取，**仓库里不提交任何 wrapper 或 SDK 二进制**。

#### GitHub Actions 首跑排障提示

- **证书 / SSL 问题**：华为 FAQ 给国内网络的可选项是手动启用
  `ohpm config set strict_ssl false`。托管 runner 在境外，默认关闭 SSL 校验会无谓
  扩大攻击面，因此**没有**写进 workflow；若首跑确实遇到证书错误，由维护者按需在
  本地或手动触发时临时启用并事后移除。
- **npm 三方库拉不到**：确认 `Configure npm / ohpm registry` 步骤的两条
  `npm config set` 已生效（见上表），`@ohos:registry` 指向
  `https://repo.harmonyos.com/npm/`。

---

### 跨路径通用：签名变量（三条路径同名同义）

DevEco 的自动签名要登录华为账号，命令行构建只能用手动签名。6 个变量必须**同时**配齐，
否则走未签名分支。**名字在三条路径上完全一致**，只是存放位置不同：
GitHub Actions 叫 Secrets、Gitee Go 叫「环境变量 / 凭据」、自备主机就是 shell 环境变量。

| 变量名 | 内容 |
| --- | --- |
| `HARMONY_P12_BASE64` | `.p12` 密钥库的 base64 |
| `HARMONY_P12_PASSWORD` | 密钥库密码 |
| `HARMONY_KEY_PASSWORD` | key 密码 |
| `HARMONY_KEY_ALIAS` | 密钥别名 |
| `HARMONY_CER_BASE64` | `.cer` 证书的 base64 |
| `HARMONY_P7B_BASE64` | `.p7b` profile 的 base64 |

三条路径都是把三个 base64 解码到 `mobile/harmony/signing/`（被 `mobile/harmony/.gitignore`
的 `**/signing*/` 忽略），再调用同一个 `tools/ci/harmony_signing.py` 在**本次构建的工作区**
给 `build-profile.json5` 注入 `signingConfigs` 与 `products[0].signingConfig`。
脚本用正则插入、保留原注释；**仓库里提交的 build-profile.json5 永远保持
`"signingConfigs": []`**，任何路径都不做 commit / push。字段名以 DevEco 生成的
signingConfigs 为准，首次真实构建请核对。

自备主机的用法（不要写进 `.bashrc` 明文，建议用 `env` 前缀或 `read` 读取）：

```bash
export HARMONY_P12_BASE64="$(cat p12.b64)"
export HARMONY_CER_BASE64="$(cat cer.b64)"
export HARMONY_P7B_BASE64="$(cat p7b.b64)"
read -rsp 'p12 密码: ' HARMONY_P12_PASSWORD; echo
read -rsp 'key 密码: ' HARMONY_KEY_PASSWORD; echo
export HARMONY_P12_PASSWORD HARMONY_KEY_PASSWORD
export HARMONY_KEY_ALIAS='<你的别名>'
./tools/ci/build-hap-linux.sh
```

GitHub Actions 侧的对应变量（Gitee 侧见路径二的变量表）：

| var / 输入 | 作用 |
| --- | --- |
| `vars.HARMONY_SDK_VERSION` / `workflow_dispatch.harmony_sdk_version` | CLI 版本号，默认 `5.0.13.200`，属 HarmonyOS 5.0.x 一代、与工程 API 12 同代；**精确 apiVersion 首跑读 `steps.ohos.outputs.api-version` 对照**，不要写死 |
| `vars.HARMONY_JDK_VERSION` | JDK 版本，默认 17 |
| `vars.HARMONYOS_CLI_URL` | 官方 Linux CLI 直链；非空即切换到 official 通道 |
| `vars.HARMONYOS_CLI_SHA256` | 官方直链的 sha256（强烈建议配置） |
| `vars.HARMONY_COMPATIBLE_SDK_VERSION` / `workflow_dispatch.compatible_sdk_version` | **仅用于同一代 CLI 内的小版本差异对齐**：在 CI workspace 内覆写 `compileSdkVersion` / `compatibleSdkVersion`（仓库提交值不变），不能替代跨大版本升级 |
| `vars.HARMONY_OHPM_REGISTRY` | ohpm 源，默认官方源 |
| `vars.HARMONY_SIGN_ALG` | 签名算法，默认 `SHA256withECDSA`（RSA 证书可改 `SHA256withRSA`） |

### 跨路径通用：版本对齐风险（首次真实构建必查）

仓库里这组值是**整代绑定**，对应 CLI / DevEco `5.0.13.200`（HarmonyOS 5.0.5 SDK、
hvigor 5.17.1、ohpm 5.0.16、API 17）：

| 配置项 | 文件 | 值 |
| --- | --- | --- |
| `compileSdkVersion` | `build-profile.json5` | `5.0.5(17)`（与 CLI 自带 SDK 一致） |
| `compatibleSdkVersion` | `build-profile.json5` | `5.0.0(12)`（最低兼容版本，升级时不跟着改） |
| `modelVersion` | `oh-package.json5` + `hvigor/hvigor-config.json5` | `5.0.5`（两处必须一致） |
| hvigor 插件 | — | **不声明**：`@ohos/hvigor-ohos-plugin` 是 npm 包，写进 oh 包依赖会让 `ohpm install` 在 ohpm 源上 NOTFOUND（见下方失败记录） |

`ErBWs/ohos-sdk` README 的 `latest` 已到 **`26.0.0.821` / API 26**，远高于工程编译所用的
API 17，**版本不匹配会直接编译失败**。三条路径都把 CLI 固定在同一代 `5.0.13.200`：

- **自备主机**：`HARMONYOS_CLI_URL` 指向与工程同代的 5.0.x CLI 包。**注意脚本幂等的反向陷阱**——
  `$WORK_DIR` 里已有上一代解压好的 CLI 时，脚本会跳过下载直接拿它编译；换了 `HARMONYOS_CLI_URL`
  之后必须 `FORCE_DOWNLOAD=1`（或先 `rm -rf "$WORK_DIR/command-line-tools"`）才真的换版本。
- GitHub Actions 侧打印社区 action 输出的 `sdk-version` / `api-version` 与工程字段对照；
- Gitee Go 侧没有 action outputs 可读，只打印 `HARMONY_SDK_VERSION`（期望代次）+
  `hvigorw -v` / `ohpm -v` 自证，真实 API 版本以首次 `assembleHap` 的报错为准。

对不上时按以下三条口径处理，不要只改 SDK 版本字段：

1. **推荐**：换与工程 `5.0.0(12)` **同代**的 CLI，保持 SDK、hvigor 插件、`modelVersion`
   整代工具链一致（自备主机改 `HARMONYOS_CLI_URL` + `FORCE_DOWNLOAD=1`；Gitee 改
   `variables.HARMONY_SDK_VERSION` 与 `HARMONYOS_CLI_URL`；GitHub 用
   `vars.HARMONY_SDK_VERSION` 或 `workflow_dispatch.harmony_sdk_version`）；
2. `vars.HARMONY_COMPATIBLE_SDK_VERSION` **仅适用于同一代 CLI 内的小版本差异对齐**，
   只在 CI workspace 内覆写 `compileSdkVersion` / `compatibleSdkVersion`
   （**不可改仓库提交值**），**不能替代跨大版本升级**——这个能力只有 GitHub 侧有，
   自备主机与 Gitee 侧都**不做** workspace 覆写；
3. 若确需跨大版本（6.x / 26.x），必须**同时**改三处：`compileSdkVersion` 换成新 SDK 的
   `x.y.z(n)`、`oh-package.json5` 与 `hvigor/hvigor-config.json5` 的 `modelVersion` 一起提到
   新代次，并按 BUILD.md 的 U1–U3 重新核对 hvigor 配套文件（仍然**不要**声明 hvigor 插件依赖）。

#### 失败记录：`[6/9] ohpm ERROR: NOTFOUND package '@ohos/hvigor-ohos-plugin@5.0.0'`

首次在自备 Linux 主机上真跑就撞到这条：`[1/9]`–`[5/9]` 全部通过（CLI 下载/分片拼接/
sha256/解压/JDK/SDK 自证都对），`[6/9] ohpm install --all` 直接退出 1。

根因不是网络也不是镜像，而是**依赖写错了位置**：`@ohos/hvigor-ohos-plugin` 只发布在 npm 源
（`repo.harmonyos.com/npm`，实测 HTTP 200、元数据 460KB），ohpm 源上**不存在**（实测
`repo.harmonyos.com/ohpm/@ohos/hvigor-ohos-plugin` → 404）。而 `ohpm install` 会把工程级
`oh-package.json5` 的 `devDependencies` 一并当 ohpm 包解析，于是必然 NOTFOUND。

修法（已落地）：两处都改成一体化工程写法 —— `oh-package.json5` 去掉插件声明、补
`modelVersion: "5.0.5"`；`hvigor/hvigor-config.json5` 的 `dependencies` 留空、`modelVersion`
同为 `5.0.5`；`compileSdkVersion` 提到与 CLI 自带 SDK 同代的 `5.0.5(17)`。插件由 hvigor 自带，
`hvigorfile.ts` 的 `appTasks` / `hapTasks` 照常解析。回归护栏：`tools/check_harmony.py` 的 A3
组（6 条正向断言）+ 脚本 `[4/9]` 的 SDK 代次自证 + `[6/9]` 的 oh 包依赖前置拦截。

本机是 Windows，没有 HarmonyOS SDK / DevEco，也拿不到 Gitee Go 的执行权限。
真实执行进度：`tools/ci/build-hap-linux.sh` **已在自备 Linux 主机上跑过**，
`[1/9]`–`[5/9]` 真实通过（CLI 分片下载 → 拼接 → sha256 → 解压 → JDK/SDK 自证），
`[6/9]` 因上面那条依赖写法失败（已修）；**`[7/9]` 签名注入、`[8/9] assembleHap`、
`[9/9]` 产物收集仍未真实跑通**，签名 schema 也仍需 DevEco 核对。
**GitHub Actions 与 Gitee Go 两条流水线一次都没跑过**。
其余结论是静态推导（YAML 真实解析 + 脚本 `bash -n` + 版本比较/解析逻辑的断言测试），
不要把「静态自洽」当成「已验证可出包」。

### 跨路径通用：未配置签名时的行为

6 个签名变量任一缺失（GitHub 侧 fork 的 PR 拿不到 Secrets、Gitee 侧变量没配、自备主机没
`export`）：照常执行 `assembleHap`、产出**未签名 HAP**，并明确打印「未签名 HAP 不可安装，
需配置签名变量」——GitHub 打 `::notice`，Gitee 打 `NOTICE` 行 + 缺失清单，
自备主机的脚本打 `!!` 警告 + 缺失变量名，并在结尾摘要里标「未签名（不可安装到真机）」。
**不会静默失败，也不会伪造已签名包**。未签名 HAP 只适合做静态检查 / 产物归档，
装真机需要配齐签名变量重跑。

---

## 一句话总结

- **Android / iOS**：push 即出包，全自动，免费（仓库是 public）；只有 GitHub Actions 一条轨道。
- **HarmonyOS NEXT**：三条路径，推荐度从高到低——
  1. **自备 Linux 主机**（推荐，当前主用）：`./tools/ci/build-hap-linux.sh` 一条命令，
     磁盘网络自己可控，CLI 解压一次长期复用；
  2. **Gitee Go 云端**（备选，`.workflow/harmony-hap.yml`）：不用自己备机器，
     但个人版无自定义镜像、磁盘规格未公开，风险高；
  3. **本地 DevEco Studio**：开发调试与 U1–U13 首编译核对，不做出包来源。

  另有 `.github/workflows/harmony.yml`（境外轨道）保留，账号恢复后可用。
- 三条路径的命令、签名变量名、产物命名口径完全一致，改一处请同步其余。
- 配齐 6 个签名变量才是可安装的已签名包，否则产出未签名 HAP（不可装真机）。
- 三端口径一致：Android / iOS 走 Flutter，HarmonyOS NEXT 走原生 ArkTS / ArkUI，
  构建脚本只是把 hvigor 命令行化，没有改变技术路线。
