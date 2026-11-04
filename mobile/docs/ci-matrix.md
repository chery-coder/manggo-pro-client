# 三端安装包构建与 CI 可行性

| 平台 | 产物 | GitHub 托管 runner | 状态 |
| --- | --- | --- | --- |
| Android | APK / AAB | ✅ `ubuntu-latest` 直接可跑 | 已配置（`android.yml`） |
| iOS | IPA | ✅ `macos-15` 直接可跑 | 已跑通（`ios.yml`） |
| HarmonyOS NEXT | HAP | ✅ `ubuntu-latest` + Linux Command Line Tools | 已配置（`harmony.yml`，尚未在真实 runner 实跑） |

Android / iOS 两章已实跑验证过（见下文）。HarmonyOS NEXT 现在同样有 CI：push 到
`main` / `master` 由 `.github/workflows/harmony.yml` 自动出 HAP artifact；本地
DevEco Studio 保留为开发 / 首编译核对路径。三端技术路线不变：Android / iOS 用 Flutter，
HarmonyOS NEXT 用原生 ArkTS / ArkUI。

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

`.github/workflows/ios.yml`

- runner：`macos-15`（Apple Silicon，Xcode 16.4）
- 未签名 IPA：零配置，push 自动出
- 已签名 IPA：需 `IOS_CERT_P12` / `IOS_CERT_PASSWORD` / `IOS_PROVISION_PROFILE` / `IOS_TEAM_ID`
- 可选直传 TestFlight：`ASC_KEY_ID` / `ASC_ISSUER_ID` / `ASC_PRIVATE_KEY`

详细步骤见 [`ios-ci.md`](./ios-ci.md)。

---

## HarmonyOS NEXT（GitHub Actions 出 HAP ＋ 本地 DevEco 核对）

`.github/workflows/harmony.yml`；工程侧契约见 [`../harmony/BUILD.md`](../harmony/BUILD.md)。
最终执行者始终是 `hvigorw` + HarmonyOS SDK，CI 只是把 DevEco 里的 `assembleHap`
命令行化；**没有引入 Flutter OHOS**，也没有改成混合工程。

### 触发与产物

- 触发：`push` / `pull_request`（`main`、`master`；命中 `mobile/harmony/**`、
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

### runner 与依赖门槛

| 项 | 值 |
| --- | --- |
| runner | `ubuntu-latest`（GitHub 托管，64 位 Linux X64，glibc ≥ 2.28），`timeout-minutes: 60`，**不用 self-hosted** |
| JDK | `vars.HARMONY_JDK_VERSION`，默认 17（CLI 5.0.x）；CLI 26+ 需改成 21 |
| 原生依赖 | `libgl1-mesa-dev`（官方命令行构建文档要求 libGL1，用于纹理压缩工具链） |
| 磁盘 | 官方建议 16GB 内存 / 100GB 磁盘；`ubuntu-latest` 预装 Android SDK、.NET、CodeQL、Swift 后只剩约 14GB，workflow 先清预装大件再 `df -h` 自证 |
| 工具链自证 | `java -version`、`node -v`、`hvigorw -v`、`ohpm -v`、`df -h` |
| npm 镜像 | `npm config set registry https://repo.huaweicloud.com/repository/npm/` + `npm config set "@ohos:registry" https://repo.harmonyos.com/npm/`；`hvigor/hvigor-config.json5` 的 `@ohos/hvigor-ohos-plugin` 属 npm 三方库，按华为《Setting Up a Pipeline》必须配置 |
| ohpm 镜像 | `ohpm config set registry`（`vars.HARMONY_OHPM_REGISTRY` 默认 `https://ohpm.openharmony.cn/ohpm/`）+ `ohpm config get registry` 自证，`ohpm install --all`（工程根 + 各 module） |

### Command Line Tools 获取与供应链风险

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

### 首跑排障提示

- **证书 / SSL 问题**：华为 FAQ 给国内网络的可选项是手动启用
  `ohpm config set strict_ssl false`。托管 runner 在境外，默认关闭 SSL 校验会无谓
  扩大攻击面，因此**没有**写进 workflow；若首跑确实遇到证书错误，由维护者按需在
  本地或手动触发时临时启用并事后移除。
- **npm 三方库拉不到**：确认 `Configure npm / ohpm registry` 步骤的两条
  `npm config set` 已生效（见上表），`@ohos:registry` 指向
  `https://repo.harmonyos.com/npm/`。

### 手动签名：Secrets 与变量

DevEco 的自动签名要登录华为账号，CI 只能用手动签名。6 个 Secrets 必须**同时**配齐，
否则走未签名分支：

| Secret | 内容 |
| --- | --- |
| `HARMONY_P12_BASE64` | `.p12` 密钥库的 base64 |
| `HARMONY_P12_PASSWORD` | 密钥库密码 |
| `HARMONY_KEY_PASSWORD` | key 密码 |
| `HARMONY_KEY_ALIAS` | 密钥别名 |
| `HARMONY_CER_BASE64` | `.cer` 证书的 base64 |
| `HARMONY_P7B_BASE64` | `.p7b` profile 的 base64 |

CI 把三个 base64 解码到 `mobile/harmony/signing/`（被 `mobile/harmony/.gitignore`
的 `**/signing*/` 忽略），再调用 `tools/ci/harmony_signing.py` 在 **workspace 内**
给 `build-profile.json5` 注入 `signingConfigs` 与 `products[0].signingConfig`。
脚本用正则插入、保留原注释；**仓库里提交的 build-profile.json5 永远保持
`"signingConfigs": []`**，CI 不做 commit / push。字段名以 DevEco 生成的
signingConfigs 为准，首次真实跑 CI 请核对。

| var / 输入 | 作用 |
| --- | --- |
| `vars.HARMONY_SDK_VERSION` / `workflow_dispatch.harmony_sdk_version` | CLI 版本号，默认 `5.0.13.200`，属 HarmonyOS 5.0.x 一代、与工程 API 12 同代；**精确 apiVersion 首跑读 `steps.ohos.outputs.api-version` 对照**，不要写死 |
| `vars.HARMONY_JDK_VERSION` | JDK 版本，默认 17 |
| `vars.HARMONYOS_CLI_URL` | 官方 Linux CLI 直链；非空即切换到 official 通道 |
| `vars.HARMONYOS_CLI_SHA256` | 官方直链的 sha256（强烈建议配置） |
| `vars.HARMONY_COMPATIBLE_SDK_VERSION` / `workflow_dispatch.compatible_sdk_version` | **仅用于同一代 CLI 内的小版本差异对齐**：在 CI workspace 内覆写 `compileSdkVersion` / `compatibleSdkVersion`（仓库提交值不变），不能替代跨大版本升级 |
| `vars.HARMONY_OHPM_REGISTRY` | ohpm 源，默认官方源 |
| `vars.HARMONY_SIGN_ALG` | 签名算法，默认 `SHA256withECDSA`（RSA 证书可改 `SHA256withRSA`） |

### 版本对齐风险（首次真实跑 CI 必查）

仓库 `build-profile.json5` 是 `compileSdkVersion` / `compatibleSdkVersion` =
`5.0.0(12)`；`oh-package.json5` 的 `@ohos/hvigor-ohos-plugin` 是 `5.0.0`，
`hvigor/hvigor-config.json5` 的 `modelVersion` / `dependencies` 也是 `5.0.0`。
`ErBWs/ohos-sdk` README 的 `latest` 已到 **`26.0.0.821` / API 26**，远高于工程
API 12，**版本不匹配会直接编译失败**。workflow 默认固定 `5.0.13.200`（HarmonyOS
5.0.x 一代，与工程同代），并打印社区 action 输出的 `sdk-version` / `api-version`
与工程字段做对照。对不上时按以下三条口径处理，不要只改 SDK 版本字段：

1. **推荐**：用 `vars.HARMONY_SDK_VERSION`（或 `workflow_dispatch.harmony_sdk_version`）
   选与工程 `5.0.0(12)` **同代**的 CLI，保持 SDK、hvigor 插件、`modelVersion` 整代
   工具链一致；
2. `vars.HARMONY_COMPATIBLE_SDK_VERSION` **仅适用于同一代 CLI 内的小版本差异对齐**，
   只在 CI workspace 内覆写 `compileSdkVersion` / `compatibleSdkVersion`
   （**不可改仓库提交值**），**不能替代跨大版本升级**；
3. 若确需跨大版本（6.x / 26.x），必须**同时**升级工程侧 `oh-package.json5` 的
   `@ohos/hvigor-ohos-plugin`、`hvigor/hvigor-config.json5` 的 `modelVersion` 与
   `dependencies` 版本，并按 BUILD.md 的 U1–U3 重新生成 / 核对 hvigor 配套文件。

本机没有 HarmonyOS SDK / DevEco Studio，**这条流水线没有真实跑过**，
上面的结论都是静态推导，不要把「静态自洽」当成「已验证可出包」。

### 未配置签名时的行为

6 个 Secrets 任一缺失（含 fork 的 PR 拿不到 Secrets）：照常执行 `assembleHap`、
上传**未签名 HAP**，并打 `::notice` 明确说明「未签名 HAP 不可安装，需配置签名
Secrets」；构建摘要里「签名」一栏为 `false`。**不会静默失败，也不会伪造已签名包**。
未签名 HAP 只适合做静态检查 / 产物归档，装真机需要配齐 Secrets 重跑。

---

## 一句话总结

- **Android / iOS**：push 即出包，全自动，免费（仓库是 public）。
- **HarmonyOS**：push 即出 HAP artifact（`harmony.yml`），配齐 6 个签名 Secrets 才是
  可安装的已签名包；本地 DevEco Studio 保留给开发调试与 U1–U13 首编译核对。
- 三端口径一致：Android / iOS 走 Flutter，HarmonyOS NEXT 走原生 ArkTS / ArkUI，
  CI 只是把 hvigor 命令行化，没有改变技术路线。
