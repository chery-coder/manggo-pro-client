# Manggo Pro · HarmonyOS NEXT 构建说明

## 三条构建路径：自备 Linux 主机（推荐 / 主用）· Gitee Go 云端（备选）· DevEco Studio 本地 Build HAP（开发 / 首编译核对）

本项目 HarmonyOS NEXT 客户端是**原生 ArkTS / ArkUI 工程**。三条路径的构建命令完全一致
（都是 `hvigorw assembleHap`），区别只在**谁当宿主**：

- **路径一 · 自备 Linux 主机（推荐，当前主用）**：在任意 Linux x86_64 机器上跑一条命令
  `./tools/ci/build-hap-linux.sh`。脚本自己完成：环境自证 → 依赖与 JDK 检查 →
  下载/校验/解压 **HarmonyOS Command Line Tools** → 装配 `hvigorw`/`ohpm`/`node` 环境 →
  配镜像源装 ohpm 依赖 → 可选注入手动签名 → `hvigorw assembleHap` → 收集 `*.hap` 到 `dist/`
  并打印可直接粘贴的摘要。**磁盘、网络、缓存全部自己可控**，所以排第一。
- **路径二 · Gitee Go 云端（备选）**：push 到 `master` / `feat/harmony-hap-build` 由仓库根
  `.workflow/harmony-hap.yml` 触发，在 Gitee Go 云端编译插件 `build@maven`（CentOS 8.3 /
  glibc 2.28 / JDK 17）上用同一套 CLI 出 HAP，产物暂存到 Gitee Go artifacts（保留 7 天）。
  不用自己备机器，但个人版无自定义镜像、**磁盘规格未公开**，云端失败概率高于路径一。
- **路径三 · 本地开发**：用 **DevEco Studio** 打开工程 → Sync → 自动签名 → **Build Hap(s)**，
  主要用于下面的 U1–U13 首编译核对（Kit API 清单，与构建脚本无关，必须完整保留）。
- 另保留 `.github/workflows/harmony.yml`（**GitHub Actions，境外轨道**）：GitHub 账号被停用
  （403 `account is suspended`）期间触发不了，恢复后仍可用，**不要删改**。
- 三条路径的**最终执行者始终是 hvigorw + HarmonyOS SDK**，脚本 / CI 只是把 DevEco 里那一套
  命令行化，没有引入任何额外框架。
- iOS / Android 走 Flutter；HarmonyOS NEXT **不引入 Flutter OHOS**。
- 仓库**不放** `.p12` / `.cer` / `.p7b`、签名密码、SDK 二进制、`.hap` 产物；
  提交的 `build-profile.json5` 永远保持 `"signingConfigs": []`，签名只在本次构建的工作区
  内由 `tools/ci/harmony_signing.py` 临时注入（见下节）。

### 路径一 · 自备 Linux 主机出包（推荐，主用路径）

环境要求：**x86_64 / glibc ≥ 2.28 / JDK ≥ 17 / 磁盘建议 ≥ 60GB / 能访问 CLI 下载源**。

```bash
git clone https://gitee.com/JingRuirui/manggo-pro-client.git
cd manggo-pro-client && git checkout feat/harmony-hap-build
./tools/ci/build-hap-linux.sh          # 产物在 mobile/harmony/dist/ 下
```

常用环境变量（全部可选，详见 [`../docs/ci-matrix.md`](../docs/ci-matrix.md) 的参数表）：
`HARMONYOS_CLI_URL`（默认社区镜像 5.0.13.200 分片）、`HARMONYOS_CLI_SHA256`、
`WORK_DIR`（默认 `$HOME/ohos-sdk`）、`HARMONY_BUILD_MODE`（默认 `release`）、`PRODUCT`（默认 `default`）、
`DIST_DIR`（默认 `<仓库根>/mobile/harmony/dist`）、`SKIP_OHPM_INSTALL`、`FORCE_DOWNLOAD`。
等价的命令行参数：`--build-mode`、`--cli-url`、`--dist-dir`、`--skip-ohpm-install`、`--force-download`、
`--work-dir`、`--product`，`-h` 看全部。

脚本要点（工程契约相关）：

1. **幂等**：`$WORK_DIR/command-line-tools/bin/hvigorw` 已可执行就跳过下载解压
   （`FORCE_DOWNLOAD=1` 强制重下）。**换了 `HARMONYOS_CLI_URL` 一定要带 `FORCE_DOWNLOAD=1`**，
   否则会拿旧的 CLI 继续编译。
2. **不伪造 wrapper**：`hvigorw` 从 CLI 的 `command-line-tools/bin/` 取，仓库里仍然没有
   `hvigorw` / `hvigorw.bat` / `hvigor-wrapper.js`（由 `tools/check_harmony.py` 的 A4 静态验收）。
3. **签名**：6 个环境变量（与另外两条路径同名：`HARMONY_P12_BASE64` / `HARMONY_P12_PASSWORD` /
   `HARMONY_KEY_PASSWORD` / `HARMONY_KEY_ALIAS` / `HARMONY_CER_BASE64` / `HARMONY_P7B_BASE64`）
   齐全才解码到 `mobile/harmony/signing/` 并注入；不齐则打 `!!` 警告 + 缺失清单，
   照常出**未签名 HAP（不可安装到真机）**。
4. **产物**：`<仓库根>/mobile/harmony/dist/ManggoPro-<mode>-<signed|unsigned>-<时间戳>-<sha256前12>.hap`，
   脚本会打印大小、`sha256sum` 与产物绝对路径。

### 路径二 · Gitee Go 出包（备选路径）

完整事实、变量表、能力边界与首跑清单见
[`../docs/ci-matrix.md`](../docs/ci-matrix.md) 的「路径二：Gitee Go 云端（备选）」一节，
这里只列与工程契约直接相关的几点：

1. **配置文件**：仓库根 `.workflow/harmony-hap.yml`（Gitee 的 CI 放 `.workflow/`，
   与 `.github/workflows/` 是两套系统，互不冲突）。一个 stage、一个 step，
   **`commands` 只有一行**：`export …; bash tools/ci/build-hap-linux.sh`——与路径一跑的是
   同一个脚本，yml 里没有第二套构建逻辑，改 bug 只改脚本一处。
2. **宿主**：`build@maven`（CentOS Linux release 8.3.2011，glibc 2.28，`jdkVersion: 17`）。
   它不是用来跑 Maven 的——只是借它同时满足 CLI 的 `glibc>=2.28` 与 JDK 17 双要求。
3. **CLI 来源**：`variables.HARMONYOS_CLI_URL` + `HARMONYOS_CLI_SHA256`（默认指向社区镜像
   5.0.13.200 的分片包，脚本按序拼 `.aa`/`.ab`… 后校验整体 sha256）。官方 Linux 包是 `.zip`，
   社区镜像是 `.tar.gz` 分片，脚本按 URL 后缀分流两种都支持。
4. **签名**：与 GitHub 侧同名同义的 6 个变量（`HARMONY_P12_BASE64` / `HARMONY_P12_PASSWORD` /
   `HARMONY_KEY_PASSWORD` / `HARMONY_KEY_ALIAS` / `HARMONY_CER_BASE64` / `HARMONY_P7B_BASE64`），
   在 Gitee 仓库 → 设置 → 环境变量 / 凭据里配，yml 只引用不写值；解码到
   `mobile/harmony/signing/`（被 `.gitignore` 忽略）后调用同一个
   `tools/ci/harmony_signing.py`。不齐时打 `NOTICE` + 缺失清单，照常出**未签名 HAP**（不可装真机）。
5. **产物**：`entry/build/default/outputs/default/*.hap` → `mobile/harmony/dist/`
   → `artifacts: HARMONY_HAP` 暂存 7 天。

### 路径三 · 本地 DevEco 首编译步骤（按顺序执行）

1. 用 **DevEco Studio**（建议 5.0 及以上、API 12）打开 `mobile/harmony` 目录。
2. 等待 IDE 完成 **Sync / ohpm install**。IDE 会生成本工程的 hvigor 配套文件并重写
   `oh-package-lock.json5`。
3. 打开 **File → Project Structure → Signing Configs**，勾选 **Automatically generate signature**
   （自动签名，需要登录华为账号）。IDE 会在本地生成证书与 profile，并写回
   `build-profile.json5` 的 `signingConfigs`。**不要手工把证书或密码提交到仓库。**
4. 菜单栏 **Build → Build Hap(s) / Build App(s)**，或用工具栏运行按钮选择真机 / 模拟器。
5. 产物在 `entry/build/default/outputs/default/` 下，已被 `.gitignore` 忽略。

### 附 · GitHub Actions 出包路径（境外，账号恢复后可用）

完整的 runner、Secrets（6 个）与 vars（共 7 个）清单与风险说明见
[`../docs/ci-matrix.md`](../docs/ci-matrix.md)，这里只列与工程契约直接相关的几点
（不重复贴整张表）：

1. **触发**：`push` / `pull_request`（路径含 `mobile/harmony/**`、`tools/ci/**`、
   `.github/workflows/harmony.yml`、`mobile/docs/ci-matrix.md`）与 `workflow_dispatch`。
2. **runner**：`ubuntu-latest`（GitHub 托管，不用 self-hosted），JDK 17（CLI 5.0.x）
   或 21（CLI 26+），`libgl1-mesa-dev`；先清理预装 Android SDK / .NET / CodeQL 腾磁盘，
   再 `df -h` 自证。
3. **Command Line Tools**：默认走社区镜像 `ErBWs/setup-ohos@v1`（从
   `ErBWs/ohos-sdk` 的 Release 下载 Linux CLI 资产 + sha256 校验）；可用
   `vars.HARMONYOS_CLI_URL` 覆盖为华为官方 Linux CLI 直链。官方直链需登录华为账号
   获取、CDN 直链有时效，403 / 404 时更新该 vars，详见 ci-matrix.md 的供应链风险说明。
4. **签名**：DevEco 的自动签名要登录华为账号，CI 只能用**手动签名**。6 个 GitHub
   Secrets（`HARMONY_P12_BASE64` / `HARMONY_P12_PASSWORD` / `HARMONY_KEY_PASSWORD` /
   `HARMONY_KEY_ALIAS` / `HARMONY_CER_BASE64` / `HARMONY_P7B_BASE64`）在 job 内
   base64 解码到 `mobile/harmony/signing/`（已被 `.gitignore` 忽略），再调用
   `tools/ci/harmony_signing.py` 在 **workspace 内**注入 `signingConfigs` 与
   `products[0].signingConfig = "default"`；脚本用正则插入、保留原注释，
   **绝不改仓库里提交的 build-profile.json5**（它必须保持 `signingConfigs: []`）。
   字段以 DevEco 生成的 signingConfigs 为准，首次真实跑 CI 请核对。
5. **未配齐签名 Secrets 时**：照常构建、上传**未签名 HAP**，并打 `::notice` 明确说明
   「未签名 HAP 不可安装，需配置签名 Secrets」。未签名包只可用于静态检查，不能装真机；
   不会静默失败。fork 的 PR 拿不到 Secrets，同样走这条分支。
6. **产物**：`entry/build/default/outputs/default/*.hap`，收集到
   `mobile/harmony/dist/` 后由 `actions/upload-artifact@v4` 上传（`harmony-hap`，
   保留 14 天）；构建摘要写入 `$GITHUB_STEP_SUMMARY`（是否签名、SDK 版本、产物名与
   sha256）。**只出 artifact，不建滚动 Release / version.json。**

> **版本对齐（首次真实构建必查，三条路径通用）**：仓库里这组值是一条**整代**绑定，
> 对应 CLI / DevEco **5.0.13.200**（HarmonyOS 5.0.5 SDK、hvigor 5.17.1、ohpm 5.0.16）：
>
> | 配置项 | 文件 | 值 |
> | --- | --- | --- |
> | `compileSdkVersion` | `build-profile.json5` | `5.0.5(17)`（= CLI 自带 SDK，华为口径要求与配套 SDK 一致） |
> | `compatibleSdkVersion` | `build-profile.json5` | `5.0.0(12)`（最低兼容版本，升级时**不跟着改**） |
> | `modelVersion` | `oh-package.json5` + `hvigor/hvigor-config.json5` | `5.0.5`（两处必须一致） |
> | hvigor 插件 | — | **不声明**（见下条） |
>
> **`@ohos/hvigor-ohos-plugin` 不能写进任何 oh 包依赖。** 它是 npm 包（只发布在
> `repo.harmonyos.com/npm`），而 `ohpm install` 会把 `oh-package.json5` 的
> `devDependencies` 一并当 ohpm 包去 `repo.harmonyos.com/ohpm` 解析，结果必然是：
>
> ```
> ohpm ERROR: NOTFOUND package '@ohos/hvigor-ohos-plugin@5.0.0' not found from all the registries https://repo.harmonyos.com/ohpm/
> ohpm ERROR: Install failed
> ```
>
> 一体化工程（有 `modelVersion`）里，插件由 CLI / DevEco 自带的 hvigor 提供，
> `hvigorfile.ts` 的 `appTasks` / `hapTasks` 照样能解析。出处：华为《一体化工程迁移》
> 明确要求「删除 `hvigor-config.json5` 的 `dependencies` 里的 `@ohos/hvigor-ohos-plugin`，
> 改用 `modelVersion`」。
>
> 社区镜像的 `latest` CLI 已到 `26.0.0.821` / API 26，直接拿来编译会版本不匹配而失败。
> 对策按优先级：① **推荐**用 `vars.HARMONY_SDK_VERSION`（GitHub 侧还可直接用
> `workflow_dispatch` 的 `harmony_sdk_version` 输入；Gitee 侧改 `variables.HARMONY_SDK_VERSION`）
> 选与工程同代的 HarmonyOS 5.0.x CLI，保持整代工具链一致；
> ② `vars.HARMONY_COMPATIBLE_SDK_VERSION` **只适用于同一代 CLI 内的小版本差异对齐**，
> 它仅在 CI workspace 内覆写 `compileSdkVersion` / `compatibleSdkVersion`
> （**仓库提交值不变**），不能替代跨大版本升级（这条只有 GitHub 侧有，Gitee 侧未接）；
> ③ 若确需跨大版本（6.x / 26.x），必须**同时**改三处：`compileSdkVersion` 换成新 SDK 的
> `x.y.z(n)`、`oh-package.json5` 与 `hvigor/hvigor-config.json5` 的 `modelVersion` 一起提到
> 新代次，并按下面 U1–U3 重新核对 hvigor 配套文件（仍然**不要**声明插件依赖）。
> 自备主机脚本 `[4/9]` 会读出 CLI 自带 SDK 的平台版本与 API 号，与工程值逐项比对：
> 不同代直接报错并给出 `sed` 修法，`modelVersion` 不同代给告警；**换 CLI 版本时记得带
> `FORCE_DOWNLOAD=1`**，否则脚本会跳过下载、继续用 `$WORK_DIR` 里的旧 CLI。

### 关于 hvigorw / hvigor-wrapper

本仓库**故意不提供** `hvigorw`、`hvigorw.bat`、`hvigor-wrapper.js`。这些文件属于
DevEco Studio / hvigor 的官方发行模板，本机没有 DevEco、取不到可信模板，
**宁可缺失并写明来源，也不编造模板**。

- 首次用 DevEco 打开工程时，由 IDE 生成 `hvigorw` / `hvigorw.bat` / `hvigor/*` 配套文件；
- 若 IDE 未生成：用 DevEco 向导**新建一个空工程**，把空工程根目录的
  `hvigorw`、`hvigorw.bat`、`hvigor/` 整个目录复制覆盖到 `mobile/harmony`；
- 同时对齐 `hvigor/hvigor-config.json5` 与 `oh-package.json5` 的 `modelVersion`
  （以本机 DevEco 生成值为准，两处必须一致）；**不要**把空工程里可能出现的
  `@ohos/hvigor-ohos-plugin` 依赖带过来——一体化工程靠 `modelVersion` 定位插件，
  声明了反而会让 `ohpm install` 去 ohpm 源找它而 NOTFOUND；
- `.gitignore` 已忽略 `hvigorw*`，避免误提交 IDE 生成的可执行脚本。
- **CLI 侧来源**：三条路径都不依赖仓库 wrapper，`hvigorw` 一律从 HarmonyOS Command Line Tools
  的 `command-line-tools/bin/` 取，并同时配好 `tool/node/bin`、`NODE_HOME`、`HOS_SDK_HOME`、
  `OHOS_NDK_HOME`、`HDC_HOME`：
  - 自备主机：`tools/ci/build-hap-linux.sh`（解压到 `$WORK_DIR`，默认 `$HOME/ohos-sdk`）；
  - Gitee Go：`.workflow/harmony-hap.yml`（同一个脚本，同一个默认 `$HOME/ohos-sdk`）；
  - GitHub Actions：`.github/workflows/harmony.yml`（社区 action / 官方直链，解压到 `$HOME/ohos-sdk`）。
  「仓库不得手写 wrapper」这条契约由 `tools/check_harmony.py` 的 A4 静态验收。

仓库内 `hvigor/hvigor-config.json5` 只是**可解析的标准文本配置**，不是 wrapper。

### 本机验收状态（务必如实理解）

编写本批代码的机器是 Windows，**没有 Linux 主机、没有安装 HarmonyOS SDK / DevEco Studio**，因此：

- 所有 ArkTS 代码**只做静态验收与人工一致性审查**；
- **没有编译、没有链接、没有 Build HAP、没有真机运行**；
- **`tools/ci/build-hap-linux.sh` 没有在任何真实 Linux 主机上执行过**：只做了 `bash -n`
  语法检查、逐行走查，以及把可脱离环境的纯逻辑（glibc/版本比较、`java -version` 解析）
  抽出来跑了断言测试；另外补做了「信号收尾（INT/TERM/HUP 会走到还原）」与
  「`bash -x` 下签名段不打印密码/私钥」两组 shell 语义实验。首次使用请按脚本自己的
  阶段标号 `[1/9]`…`[9/9]` 逐段核对；
- `.github/workflows/harmony.yml`、`.workflow/harmony-hap.yml` 与
  `tools/ci/harmony_signing.py` 也**没有在真实构建节点上实跑过**。Gitee 侧只做了
  「YAML 真实解析 + 脚本 `bash -n`」的静态验收。签名 schema、CLI 目录结构、云端磁盘规格
  与 SDK 版本都要在首次真实运行时核对，不能把「静态自洽」当成「已验证可出包」；
- 任何 `@kit.*` 的模块名、API 签名、syscap 字符串都**必须以下面 U1–U13 清单在 DevEco
  首编译时核对**为准。

## DevEco 首编译核对清单（U1–U13 摘要）

| 编号 | 核对点 | 位置 |
| --- | --- | --- |
| U1 | IDE 是否生成 `hvigorw` / `hvigorw.bat` / `hvigor/`；`hvigor-config.json5` 的 `modelVersion` 是否被 IDE 改写（改写后与 `oh-package.json5` 两处必须一致）；CI 从 Command Line Tools 的 `bin/` 取 `hvigorw`，不依赖仓库 wrapper | `hvigor/hvigor-config.json5`、`oh-package.json5` |
| U2 | `hvigorfile.ts` 的 `appTasks` / `entry/hvigorfile.ts` 的 `hapTasks` 能否解析到 `@ohos/hvigor-ohos-plugin`（由 hvigor 自带，**不应**出现在 oh 包依赖里）；`ohpm install --all` 是否零解析错误 | `oh-package.json5`、`hvigorfile.ts`、`entry/hvigorfile.ts` |
| U3 | `build-profile.json5` 的 `signingConfigs: []` 与 `products` 无悬空引用；`compileSdkVersion: 5.0.5(17)` 与本机 SDK 同代（不同代时自备主机脚本 `[4/9]` 会直接报错给 `sed` 修法） | `build-profile.json5` |
| U4 | `module.json5` 的 `requestPermissions[].usedScene.abilities` 只含 `EntryAbility`；extensionAbility 配置保持不变 | `entry/src/main/module.json5` |
| U5 | `AppScope/resources/base/media/icon.png`（72×72 真图）与 `$media:icon` / `$profile:*` / `$string:*` 资源引用全部闭合 | `AppScope/`、`entry/src/main/resources/` |
| U6 | `@kit.ArkData` 的 `preferences.getPreferences(context, name)` 重载是否仍可用；若已废弃改为 `{ name: 'manggo_store' }` 的 `Options` 形式 | `platform/PreferencesService.ets` |
| U7 | `@kit.BasicServicesKit` 的 `pasteboard.createData` / `getSystemPasteboard` / `setData` 签名 | `platform/PlatformService.ets` |
| U8 | `@kit.CoreSpeechKit` 的 `textToSpeech.createEngine(CreateEngineParams)` 与 `engine.speak(text, SpeakParams)` 签名、释放方式 | `platform/PlatformService.ets` |
| U9 | `@kit.ShareKit` 的 `systemShare.SharedData` / `ShareController.show(context, options)` 与 `@kit.ArkData` 的 `uniformTypeDescriptor.UniformDataType.PLAIN_TEXT` | `platform/PlatformService.ets` |
| U10 | `@kit.ArkUI` 的 `promptAction.showToast({ message, duration })` 是否需改用 `uiContext.getPromptAction()` | `platform/PlatformService.ets` |
| U11 | `@kit.CoreVisionKit` 的 `textRecognition.init / recognizeText / release`；`@kit.MediaLibraryKit` 的 `photoAccessHelper.PhotoViewPicker`；`@kit.CoreFileKit` 的 `fileIo.open/close`；`@kit.ImageKit` 的 `image.createImageSource / createPixelMap` | `platform/OcrService.ets` |
| U12 | 所有 `canIUse` 的 syscap 字符串是否与目标 SDK 一致（字符串不匹配会误判成「不支持」） | `platform/OcrService.ets`、`platform/PlatformService.ets` |
| U13 | `@kit.IMEKit` 输入法四件套仍可编译；`pages/KeyboardPanel.ets` 的三连空格阈值已收敛到 `services/TripleSpaceDetector.ets`（读 `Constants.SPACE_WINDOW_MS = 1500` / `TAP_TRIGGER = 3`），页面不再手写 `spaceWindow`；`ImeBridge.ets` 导出的 `ImeClient` 类型别名可被 ArkTS 正确解析 | `inputmethod/`、`pages/KeyboardPanel.ets`、`services/TripleSpaceDetector.ets` |

补充核对（不额外编号，随 U1–U13 一起看）：`common/Result.ets` 的 `TranslateStatus` 使用字符串枚举、`TranslationErrorCode` 使用数值枚举；若本机 ArkTS 版本不接受字符串枚举，把 `TranslateStatus` 改成「静态 readonly 字符串常量类」即可，取值仍是 idle/loading/success/offline/error。

## 代码分层约定（首编译报错时按此定位）

- `common/`：纯数据契约，**零 `@kit.*` import**。
- `services/`：**只有 `TranslationService.ets` 允许 import `@kit.NetworkKit` 的 `http`**；
  持久化统一走 `platform/PreferencesService.ets`，服务层不直接 import `@kit.ArkData`。
- `platform/`：唯一允许集中放置 `@kit.*` 的业务目录，所有不确定 API 都做了
  「能力探测 → try/catch → 返回 false / 失败结果」，异常不会抛到 UI。
- `pages/`：不 import `@kit.*`（`@ohos.router` 例外），失败一律展示可读文案，不得回填假数据。
- 所有 Kit 名集中在少数文件的顶部 import 块中，首编译只需改这几处。
