# iOS 出包（未签名 IPA）

## 结论先说

能出包，但要接受两个事实：

1. **只能在 macOS 上编译**。Windows 上装不了 Xcode，Flutter 会直接拒绝 `flutter build ios`。
2. **没有 Apple 开发者账号，只能出未签名 IPA**。签了名才算"能装"，而证书只来自 $99/年的付费账号。未签名 IPA 需要用户用自己的 Apple ID 重签一次——这不是偷懒，是 iOS 的系统机制。

所以现在的主路径是：**Codemagic 免费云 macOS 出未签名 IPA → 发到 Gitee 的 `ios-latest` 滚动发行版 → 用户 Sideloadly 重签安装**。

> 为什么不用 GitHub Actions：`.github/workflows/ios.yml` 写得很完整（未签名 / ad-hoc / TestFlight 三条都覆盖），但 GitHub 账号 2026-11-05 被停用（`remote: Your account is suspended`，push 403），那条流水线**触发不了**。文件保留不删，账号恢复了仍是可用备份。

---

## 三种产出，选哪种

| 方式 | 需要付费账号 | 能否直接装机 | 谁适合 |
| --- | --- | --- | --- |
| **未签名 IPA**（当前唯一路径） | ❌ | ❌ 要重签 | 内测、验证编译链路、自签安装 |
| ad-hoc 签名 IPA | ✅ | ✅（仅限已登记 UDID，上限 100 台） | 小范围固定设备内测 |
| App Store / TestFlight | ✅ | ✅（TestFlight 分发） | 公开发布、外部测试 |

---

## 一、出包：Codemagic 手动触发

**为什么必须手动**：Codemagic 免费额度 500 分钟/月，而 `manggo-macos` 与 `manggo-macos-intel` 两个桌面端工作流已经是"每次 push main 都跑"（各 30–60 分钟）。iOS 再挂一个自动触发，一次 push 就能吃掉小半配额。所以 `codemagic.yaml` 里的 `manggo-ios` **故意不写 `triggering`** —— 不写就是"只有手动才跑"。

触发方式（任选）：

- 网页：Codemagic → 应用 `manggo-pro-client` → `Start new build` → 选 `Manggo Pro iOS 安装包（未签名 IPA）` → 分支 `main`
- API：

  ```bash
  curl -X POST https://api.codemagic.io/builds \
    -H "x-auth-token: $CODEMAGIC_TOKEN" \
    -H "Content-Type: application/json" \
    -d '{"appId":"6aec981ffdea58a1de389c10","workflowId":"manggo-ios","branch":"main"}'
  ```

一次构建约 6–10 分钟（Flutter 依赖缓存命中后更快）。产物有两个出口：

1. 构建页底部的 artifacts（`*.ipa` + `*.sha256`）
2. Gitee 发行版 `ios-latest`（配了 `GITEE_TOKEN` 时自动发；没配就只留在构建页）

---

## 二、用户侧：把未签名 IPA 装进 iPhone

整个流程不需要 Mac。

### Windows（Sideloadly）

1. 装 [Sideloadly](https://sideloadly.io/) 和 iTunes（或只装 Apple 移动设备驱动），数据线连 iPhone，设备上点「信任」
2. Sideloadly 里：设备选好 → `IPA` 选刚下载的文件 → `Apple ID` 填自己的（**免费账号即可**）→ Start
3. 首次会要 Apple ID 密码和一次双重认证验证码（输在 Sideloadly 弹窗里，不是网页）
4. 装完去 iPhone「设置 → 通用 → VPN 与设备管理」信任该开发者证书
5. iOS 16+ 还要打开「设置 → 隐私与安全性 → 开发者模式」，重启后确认

限制：免费账号签名 **7 天过期**，到期 App 打不开，重跑一次 Sideloadly 覆盖安装即可（不用先卸载）。

### macOS（Xcode）

Xcode → Window → Devices and Simulators → 把 `Runner.app` 拖到设备上（会自动用你的开发者证书重签）。

### 键盘扩展要单独开

装完 App 不等于键盘能用。到「设置 → 通用 → 键盘 → 键盘 → 添加新键盘 → Manggo Pro」，并允许「完全访问权限」——`RequestsOpenAccess` 已设为 true，不给这个权限键盘读不到剪贴板与网络。

---

## 三、构建脚本做了什么（`tools/ci/build-ios.sh`）

七步，日志第一屏会打印脚本自身的 commit 与 sha256，避免"这份日志跑的是哪版代码"再靠措辞反推：

```
1/7 环境自证          macOS 版本 / Xcode 版本 / Flutter 版本
2/7 flutter pub get   顺序硬约束：工程引用了 flutter 生成的 SPM 包，
                      没跑 pub get 之前连 xcodebuild -list 都会失败（exit 74）
3/7 工程结构自检      xcodebuild -list —— 把"工程文件坏了"和"编译不过"区分开
4/7 flutter build ios --release --no-codesign --build-number=$BUILD_NUMBER
5/7 产物硬断言        见下
6/7 打包 Payload/Runner.app → zip 成 IPA，并回验 zip 结构
7/7 sha256 + 产物清单
```

第 5 步的四条断言，每一条都对应一个真实踩过（或必然会踩）的坑：

| 断言 | 不检查会怎样 |
| --- | --- |
| 可执行文件含 `arm64` | 只在模拟器架构上编译，真机装不上，但构建"成功" |
| `CFBundleVersion` == 外部构建号 | pubspec 里写死 `+24`，每构建一次都是 24，签名包 / TestFlight 以「构建号未递增」拒收 |
| `PlugIns/ManggoKeyboard.appex` 存在且 point 是 `com.apple.keyboard-service` | 键盘扩展没被嵌入，安装毫无报错，但「三连空格翻译」在设备上根本不存在 |
| `MinimumOSVersion` 如实打印 | 构建机的 Xcode 会悄悄抬高最低系统版本，用户装到旧机型上直接报"需要更高版本" |

另有 `Bundle ID` 与版本号比对：任何一项对不上直接 `die`，不产出包。

---

## 四、以后有了付费账号，怎么升级成签名包

脚本主干不用改，按四步补：

1. Apple 开发者后台创建 **Apple Distribution**（上架）或 **Apple Development**（真机调试）证书，导出 `.p12`；注册 App ID `com.manggo.manggoPro`（键盘扩展 `com.manggo.manggoPro.ManggoKeyboard`）；创建 Provisioning Profile 并下载 `.mobileprovision`
2. 转 base64：`base64 -i cert.p12 | pbcopy` / `base64 -i profile.mobileprovision | pbcopy`（Windows 用 `[Convert]::ToBase64String([IO.File]::ReadAllBytes("..."))`）
3. 填进 Codemagic → Environment variables（secure）：`IOS_CERT_P12_BASE64`、`IOS_CERT_PASSWORD`、`IOS_PROVISION_PROFILE_BASE64`、`IOS_TEAM_ID`
4. `build-ios.sh` 第 4 步把 `--no-codesign` 换成 `xcodebuild archive` + `-exportArchive`（`ExportOptions.plist` 的 `method` 选 `ad-hoc` / `app-store-connect`）

`.github/workflows/ios.yml` 的 `build-signed` job 已经把这套写全了（导入临时 keychain、按 UUID 命名 profile、Xcode 16 起 `app-store` 改名 `app-store-connect`），可以直接搬。

几个已验证的坑：

- profile 文件名必须是它自己的 UUID，用 `uuidgen` 命名 Xcode 找不到
- Flutter 模板的 `DEVELOPMENT_TEAM` 是空的，靠命令行 `DEVELOPMENT_TEAM=...` 覆盖，不改工程文件
- `app-store-connect` 需要 Xcode 16+

---

## 五、版本号口径

| 字段 | 来源 | 说明 |
| --- | --- | --- |
| `CFBundleShortVersionString` | `mobile/pubspec.yaml` 的 `version: 1.0.4+24` 前半段 | 与 Android `versionName` 同源 |
| `CFBundleVersion` | Codemagic 的项目构建计数器 `BUILD_NUMBER` | 单调递增；不能沿用 pubspec 的 `+24`，那是死的 |

移动端（1.0.4）和桌面端（1.0.50）不是一个版本序列，所以 IPA 发在 `ios-latest` 滚动发行版里，不混进桌面端的 `v1.0.50`。

---

## 六、成本与限制

- **Codemagic 免费额度 500 分钟/月**，macOS 实例按实际时长扣（不是 GitHub 那种 10 倍系数）。三个工作流里只有 iOS 是手动触发。
- **Gitee 整仓附件配额 1 GB**，已被桌面端三平台占掉 881 MiB。`ios-latest` 用 `--replace` 覆盖重建，所以 IPA 不会越积越多；但 IPA 本身要控制在 60 MiB 以内，否则得迁到独立仓库。
- **未签名包的一切体验问题都来自签名**：7 天到期、每次重签、设备上要信任证书、开发者模式。拿到付费账号后全部消失。
