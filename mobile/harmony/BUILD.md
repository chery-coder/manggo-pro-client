# Manggo Pro · HarmonyOS NEXT 构建说明

## 双轨构建：CI 自动出 HAP（生产）＋ DevEco Studio 本地 Build HAP（开发 / 首编译核对）

本项目 HarmonyOS NEXT 客户端是**原生 ArkTS / ArkUI 工程**，采用双轨：

- **生产出包**：push 到 `main` / `master` 由 **GitHub Actions** 自动触发
  `.github/workflows/harmony.yml`，在 GitHub 托管的 `ubuntu-latest` 上用 Linux 版
  **HarmonyOS Command Line Tools**
  的 `hvigorw assembleHap` 产出 HAP 并上传 artifact；`workflow_dispatch` 可手动指定
  `build_mode` / `sdk_source` / CLI 版本。**最终执行者始终是 hvigorw + HarmonyOS SDK**，
  CI 只是把 DevEco 里那一套命令行化，没有引入任何额外框架。
- **本地开发**：用 **DevEco Studio** 打开工程 → Sync → 自动签名 → **Build Hap(s)**，
  主要用于下面的 U1–U13 首编译核对（Kit API 清单，与 CI 无关，必须完整保留）。
- iOS / Android 走 Flutter；HarmonyOS NEXT **不引入 Flutter OHOS**。
- 仓库**不放** `.p12` / `.cer` / `.p7b`、签名密码、SDK 二进制、`.hap` 产物；
  提交的 `build-profile.json5` 永远保持 `"signingConfigs": []`，签名只在 CI
  workspace 内由 `tools/ci/harmony_signing.py` 临时注入（见下节）。

### CI 出包（生产路径）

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

> **版本对齐（首次真实跑 CI 必查）**：仓库 `build-profile.json5` 的
> `compileSdkVersion` / `compatibleSdkVersion` 是 `5.0.0(12)`；
> `oh-package.json5` 的 `@ohos/hvigor-ohos-plugin` 是 `5.0.0`，
> `hvigor/hvigor-config.json5` 的 `modelVersion` / `dependencies` 也是 `5.0.0`。
> 社区镜像的 `latest` CLI 已到 `26.0.0.821` / API 26，直接拿来编译会版本不匹配而失败。
> 对策按优先级：① **推荐**用 `vars.HARMONY_SDK_VERSION`（或 `workflow_dispatch` 的
> `harmony_sdk_version` 输入）选与工程同代的 HarmonyOS 5.0.x CLI，保持整代工具链一致；
> ② `vars.HARMONY_COMPATIBLE_SDK_VERSION` **只适用于同一代 CLI 内的小版本差异对齐**，
> 它仅在 CI workspace 内覆写 `compileSdkVersion` / `compatibleSdkVersion`
> （**仓库提交值不变**），不能替代跨大版本升级；③ 若确需跨大版本（6.x / 26.x），
> 必须**同时**升级工程侧 `oh-package.json5` 的 `@ohos/hvigor-ohos-plugin`、
> `hvigor/hvigor-config.json5` 的 `modelVersion` 与 `dependencies` 版本，并按下面
> U1–U3 重新生成 / 核对 hvigor 配套文件。CI 会打印 CLI 的 `sdk-version` /
> `api-version` 自证，精确 apiVersion 以首跑读取值对照为准。

### 首次本地构建步骤（按顺序执行）

1. 用 **DevEco Studio**（建议 5.0 及以上、API 12）打开 `mobile/harmony` 目录。
2. 等待 IDE 完成 **Sync / ohpm install**。IDE 会生成本工程的 hvigor 配套文件并重写
   `oh-package-lock.json5`。
3. 打开 **File → Project Structure → Signing Configs**，勾选 **Automatically generate signature**
   （自动签名，需要登录华为账号）。IDE 会在本地生成证书与 profile，并写回
   `build-profile.json5` 的 `signingConfigs`。**不要手工把证书或密码提交到仓库。**
4. 菜单栏 **Build → Build Hap(s) / Build App(s)**，或用工具栏运行按钮选择真机 / 模拟器。
5. 产物在 `entry/build/default/outputs/default/` 下，已被 `.gitignore` 忽略。

### 关于 hvigorw / hvigor-wrapper

本仓库**故意不提供** `hvigorw`、`hvigorw.bat`、`hvigor-wrapper.js`。这些文件属于
DevEco Studio / hvigor 的官方发行模板，本机没有 DevEco、取不到可信模板，
**宁可缺失并写明来源，也不编造模板**。

- 首次用 DevEco 打开工程时，由 IDE 生成 `hvigorw` / `hvigorw.bat` / `hvigor/*` 配套文件；
- 若 IDE 未生成：用 DevEco 向导**新建一个空工程**，把空工程根目录的
  `hvigorw`、`hvigorw.bat`、`hvigor/` 整个目录复制覆盖到 `mobile/harmony`；
- 同时把空工程 `hvigor/hvigor-config.json5` 与 `oh-package.json5` 里的
  `@ohos/hvigor-ohos-plugin` 版本同步覆盖本工程的同名文件（版本值「以本机 DevEco 生成物为准」）；
- `.gitignore` 已忽略 `hvigorw*`，避免误提交 IDE 生成的可执行脚本。
- **CI 侧来源**：`.github/workflows/harmony.yml` 从 HarmonyOS Command Line Tools 的
  `command-line-tools/bin/` 取 `hvigorw`（同时配好 `tool/node/bin`、`NODE_HOME`、
  `HOS_SDK_HOME`、`OHOS_NDK_HOME`、`HDC_HOME`），**不依赖仓库 wrapper**；
  「仓库不得手写 wrapper」这条契约由 `tools/check_harmony.py` 的 A4 静态验收。

仓库内 `hvigor/hvigor-config.json5` 只是**可解析的标准文本配置**，不是 wrapper。

### 本机验收状态（务必如实理解）

编写本批代码的机器**没有安装 HarmonyOS SDK / DevEco Studio**，因此：

- 所有 ArkTS 代码**只做静态验收与人工一致性审查**；
- **没有编译、没有链接、没有 Build HAP、没有真机运行**；
- `.github/workflows/harmony.yml` 与 `tools/ci/harmony_signing.py` 也**没有在真实
  GitHub runner 上实跑过**，签名 schema、CLI 目录结构与 SDK 版本都要在首次真实 CI
  运行时核对，不能把「静态自洽」当成「已验证可出包」；
- 任何 `@kit.*` 的模块名、API 签名、syscap 字符串都**必须以下面 U1–U13 清单在 DevEco
  首编译时核对**为准。

## DevEco 首编译核对清单（U1–U13 摘要）

| 编号 | 核对点 | 位置 |
| --- | --- | --- |
| U1 | IDE 是否生成 `hvigorw` / `hvigorw.bat` / `hvigor/`；`hvigor-config.json5` 的 `modelVersion` 与插件版本是否被 IDE 重写；CI 从 Command Line Tools 的 `bin/` 取 `hvigorw`，不依赖仓库 wrapper | `hvigor/hvigor-config.json5`、`oh-package.json5` |
| U2 | `@ohos/hvigor-ohos-plugin` 精确版本是否与 IDE 模板一致；`appTasks` / `hapTasks` 能否解析 | `oh-package.json5`、`hvigorfile.ts`、`entry/hvigorfile.ts` |
| U3 | `build-profile.json5` 的 `signingConfigs: []` 与 `products` 无悬空引用；`compileSdkVersion` 是否被本机 schema 接受（不接受就删该行，只留 `compatibleSdkVersion`） | `build-profile.json5` |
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
