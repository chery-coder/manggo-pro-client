# macOS 自签签名说明

## 为什么签名

macOS 的 TCC 授权（辅助功能、输入监控、屏幕录制）按应用的签名身份
记账。未签名 / 临时（ad-hoc）签名时，每次打包的身份（CDHash）都
不同，系统把新版本当成新应用，旧授权失效——用户每次更新都要在
三个隐私列表里把应用删掉再重新添加。2026-10-29 用户选定自签方案：
所有版本用同一张自签证书签名，身份固定，授权跨版本保留。

## 证书（现行，2026-12-25 起）

- 主题：CN=ManggoProClient Signing, O=jingguohua（自签，非 Apple 颁发）
- SHA-1 指纹：FAC0986E8F34C599E626996D6A443255DC3A14E6
- 有效期：2026-12-25 – 2036-12-22
- 密钥用法：Digital Signature；扩展用途：Code Signing
- 私钥与口令只存在 GitHub 仓库 Secrets 里：
  MACOS_SIGN_P12_BASE64（.p12 的 base64）、MACOS_SIGN_P12_PASSWORD。
  绝不写入仓库、日志或聊天。

> 历史：2026-10-29 生成的第一张证书（SHA-1 `4B194491…`）随仓库
> Secrets 一同丢失（2026-12-25 核查仓库 Secrets 为 0 个），私钥
> 不可恢复，故当日重新生成现行证书。换证书这一版用户需把三项授权
> 删+重加一次，之后恢复跨版本保留。

## CI 怎么用（正式构建只走 GitHub Actions）

macOS 安装包**不再本地打包**，统一触发 GitHub Actions
`Build packages`（`workflow_dispatch`，或推 `build/packages` 分支）：

- `macos-arm`（macos-latest，arm64）与 `macos-intel`（macos-15-intel，
  x86_64）两个 job 在 PyInstaller 构建 + Prune + 冒烟之后、打包之前
  执行签名步骤：校验 Secrets 存在 → 把 .p12 导入临时钥匙串 →
  **断言签名身份 SHA-1 必须等于上面的固定指纹** → 对
  ManggoProClient.app 做 `codesign --force --deep --timestamp=none` →
  `codesign --verify` → 删除钥匙串。
- 缺少 Secrets 或身份不匹配会直接让 job 失败，不再静默退化 ad-hoc。
- 签名必须在 Prune / 冒烟之后、打包之前：签名后再删改 .app 内的
  文件会破坏代码封印。

本地 `tools/ci/build-macos.sh` 仅作调试用：未提供 `MACOS_SIGN_P12_*`
时默认拒绝出包（要跑 ad-hoc 调试必须显式 `ALLOW_ADHOC_SIGN=1`）。

## 局限（自签 ≠ 开发者证书）

- Gatekeeper 仍会把下载的构建提示为“已损坏”（未公证），装好后
  仍需 xattr -cr /Applications/ManggoProClient.app 才能打开；
  自签只解决授权跨版本保留，解决不了这个。
- 身份可信度只到仓库 Secrets 的保管水平：拿到私钥的人能以此
  身份签名。仓库或 Secrets 泄露时按下面轮换。

## 轮换（换证书）

1. 本地重新生成自签证书（openssl req -x509，扩展同上，有效期 10 年）；
2. 导出 .p12 时必须用旧算法：`openssl pkcs12 -export -legacy`
   （macOS 的 security import 读不了 OpenSSL 3 默认的新算法
   PKCS#12，会报一个误导性的“MAC verification failed (wrong
   password?)”——2026-10-29 首版证书就栽在这里，v1.0.32 的两个
   macOS 构建因此失败、整版未发布）；
3. 更新仓库的两个 Secrets，并同步更新 `build-packages.yml` 里两处
   `EXPECTED_SHA1` 与本文件的指纹；
4. 发新版本。换证书的那一版，用户仍需把三项授权删+重加一次
   （身份变了）；之后恢复跨版本保留。
