# Manggo Pro 浏览器插件

把桌面端「划词翻译 / 输入框三连空格就地转译」带到浏览器里。**一套源码**，输出 Chromium、Firefox、Safari 三类包。

- 插件**可以独立工作**：自带免费通道与自定义大模型通道，不需要安装桌面端。
- 桌面客户端在运行时，插件会**自动连上本地桥接**，复用它的翻译通道、目标语言、风格模板、翻译缓存、历史与生词本。
- 桌面端没开 / 桥接失败时自动走直连，**不会把正文偷偷发给公共接口**（与桌面端 `allow_public_fallback=False` 口径一致）。

---

## 一、功能

| 功能 | 触发 | 说明 |
| :--- | :--- | :--- |
| 划词翻译 | 选中文字 → 点绿色小圆标（默认）／选中即译／仅手动 | 页面内 Shadow DOM 卡片，样式与页面完全隔离，支持浅深主题 |
| 快捷键翻译 | `Alt + Q` | 翻译当前选区，含输入框内的选中文本 |
| 右键翻译 | 选中文字 → 右键「用 Manggo 翻译」 | 与 `chrome://` 受限页面无关，那里无法注入 |
| 三连空格就地转译 | 输入框内连按 3 次空格 | 与桌面端同款；译前二次校验文本未变化，失败不改动原文 |
| 快速翻译 | 工具栏弹窗 | 可临时切换目标语言、复制译文 |
| 朗读 / 复制 / 收藏 | 卡片按钮 | 朗读走浏览器 TTS（可选本机 TTS）；收藏写入桌面端生词本，离线时留插件本地记录 |
| 站点黑名单 | 设置页 | 支持子域，命中后划词 / 快捷键 / 三连空格全停 |
| 连接状态 | 弹窗 / 设置页 | 一键重新检测桌面端，显示版本、端口、当前通道 |

---

## 二、浏览器支持

| 目标产物 | 浏览器 | Manifest | 后台形态 |
| :--- | :--- | :--- | :--- |
| `chromium` | Chrome / Edge / Brave / Opera / Vivaldi / 360 / QQ 等 Chromium 内核 | V3 | module service worker（`background/sw.js`） |
| `firefox` | Firefox 78+（推荐，兼容性最稳） | V2 | `background.scripts` event page |
| `firefox-mv3` | Firefox 121+（实验） | V3 | `background.scripts` event page（Firefox 的 MV3 不用 service worker） |
| `safari` | macOS Safari 16.4+ | V3 | 由 `tools/build-safari.sh` 交给 Xcode 转换，产出原生 App |

共享源码是经典脚本（IIFE 挂 `globalThis`、无 `import/export`）：MV3 的 module worker 用静态 `import` 按顺序求值，MV2 / 内容脚本 / 扩展页面用 `<script>` 顺序加载，因此**没有 polyfill、没有打包器、没有 npm 依赖**。

---

## 三、构建与安装

```bash
node extension/build.mjs                    # 全部目标
node extension/build.mjs --target=firefox  # 只出一个
node extension/build.mjs --version=1.0.1   # 改版本号
node extension/build.mjs --check-only      # 只做语法 + manifest 引用校验
```

产物在 `extension/dist/`：`<target>/` 是可直接加载的目录，`manggo-pro-<target>-v<版本>.zip` 是可分发包。

### Chrome / Edge / Brave / Opera / Vivaldi / 国产 Chromium

1. 打开 `chrome://extensions`（Edge 是 `edge://extensions`），右上角开启**开发者模式**。
2. 点「加载已解压的扩展程序」，选 `extension/dist/chromium/`。
3. 上架商店则上传 `manggo-pro-chromium-v1.0.0.zip`。

### Firefox

1. 打开 `about:debugging#/runtime/this-firefox` → 「临时载入附加组件」→ 选 `extension/dist/firefox/manifest.json`。
2. 正式签名走 [AMO](https://addons.mozilla.org/)，上传 `manggo-pro-firefox-v1.0.0.zip`。
3. `firefox-mv3` 是实验包：Firefox 的 MV3 后台是 event page 而非 service worker，行为差异见源码注释。

### Safari（仅 macOS）

```bash
bash extension/tools/build-safari.sh
```

脚本会生成 `dist/safari/` 并用 `xcrun safari-web-extension-converter` 建 Xcode 工程，之后需选签名团队、Build & Run，并在 Safari → 设置 → 扩展 中启用。Safari 不能像 Chromium 那样直接加载解压目录。

> 本地文件（`file://`）翻译需要浏览器额外开启「允许访问文件网址」；浏览器商店页、`chrome://` 等受限页面本来就不允许注入内容脚本。

---

## 四、双通道与本地桥接

```
content script（划词 / 三连空格 / 卡片）
        │ runtime.sendMessage
        ▼
background（唯一发起网络请求的地方）
        ├─→ 桌面端桥接  http://127.0.0.1:17839/…  （在线时优先）
        ├─→ 自定义大模型  OpenAI 兼容 /chat/completions
        └─→ 免费通道  有道 → Google → MyMemory
```

所有跨域请求都由扩展后台发起，内容脚本不直接 fetch：避开页面 CSP 与 Chrome Private Network Access 的多数坑。桥接服务端会返回 `Access-Control-Allow-Private-Network: true`。

### 桌面端自动发现

`main.py` 启动时调用 `core/bridge_server.start_bridge()`，只监听 `127.0.0.1`，从 `17839` 起最多顺延 12 个端口；插件依次探测 `/health` 并缓存命中的端口。改动设置页会热更新桥接持有的配置；托盘退出时同步关闭服务。

| 环境变量 | 作用 |
| :--- | :--- |
| `MANGGO_BRIDGE_DISABLE=1` | 完全不起桥接服务 |
| `MANGGO_BRIDGE_PORT=17839` | 改起始端口 |
| `MANGGO_BRIDGE_TOKEN=<随机串>` | 开启强制鉴权（插件设置页需填同样的令牌） |

不额外往 `DEFAULT_CONFIG` 加键，避免触发项目里「29 键四处同步」的守卫测试。

### 桥接端点

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| GET | `/health` | 无需令牌，只回版本 / 协议 / 引擎 / 是否要求令牌 |
| GET | `/config` | 脱敏配置：目标语言、风格、引擎、缓存开关；**不返回 API Key / URL** |
| POST | `/translate` | 复用 `TranslationManager`；`action=auto/inplace` 走桌面端 `decide_action` |
| POST | `/history` | 写入 SQLite `history` 表（`source_type=browser_*`） |
| POST | `/word` | 写生词本并自动加星标 |
| POST | `/speak` | 可选，调用桌面端本机 TTS |

### 安全模型

- 只绑定 `127.0.0.1`，拒绝 `0.0.0.0`。
- **Origin 白名单**：只接受 `chrome-extension://` / `moz-extension://` / `safari-web-extension://`，普通网页的 `https://…` Origin 一律 403（网页无法伪造 Origin 头）。
- **Host 白名单**：只接受 `127.0.0.1` / `localhost` / `::1`，挡 DNS rebinding。
- 可选 `MANGGO_BRIDGE_TOKEN` 强制鉴权，用 `hmac.compare_digest` 比较；预检请求不校验令牌（浏览器不会在 OPTIONS 里带自定义头）。
- 请求体 ≤ 256 KB、文本 ≤ 8000 字符；日志只记长度与状态码，不记正文、不记 Key。
- 状态文件 `manggo-bridge.json` 仅为诊断用途，已加入 `.gitignore`。

### 隐私

- 内置免费通道会把选中的文本发给有道 / Google / MyMemory；OCR 文本同理（桌面端行为不变）。
- 自定义大模型只发给你填写的 API 地址；浏览器会要求显式授权该来源（设置页「允许访问此 API 地址」）。
- 插件本地存储里的 API Key **不加密**，公共电脑请勿填写；桌面端的 Key 由 DPAPI 加密且不会经桥接返回。
- 桥接在线但翻译失败时**不回退**公共接口，避免把正文发给第三方。

---

## 五、快捷键

| 快捷键 | 动作 |
| :--- | :--- |
| `Alt + Q`（macOS `Ctrl + Q`） | 翻译选中文字 |
| `Alt + Shift + M`（macOS `Ctrl + Shift + M`） | 启用 / 暂停插件 |
| 连按空格 ×3 | 输入框就地转译 |
| `Esc` | 关掉翻译卡片 |

在浏览器扩展管理页的「键盘快捷方式」里可以改。

---

## 六、目录结构

```
extension/
├── build.mjs                  零依赖构建 + ZIP 生成 + 语法/清单校验
├── package.json               npm 脚本（无 dependencies）
├── src/
│   ├── shared/                constants / api / settings / translate / ui.css
│   ├── background/            core.js（消息路由、菜单、命令） + sw.js（MV3 入口）
│   ├── content/               card.js（Shadow DOM 卡片） / triple-space.js / main.js
│   ├── popup/                 工具栏弹窗
│   ├── options/               设置页
│   └── icons/                 16/32/48/128 PNG
├── tools/
│   ├── make_icons.py          纯标准库 PNG 生成
│   └── build-safari.sh        macOS Xcode 转换
├── tests/logic.test.mjs       node:test 纯逻辑单测
└── dist/                      构建产物（gitignore）
```

桌面端相关：`core/bridge_server.py`、`main.py`（启动 / 热更新 / 退出三处接线）、`tests/test_bridge_server.py`。

---

## 七、开发与测试

```bash
# 插件侧
node --test extension/tests/logic.test.mjs
node extension/build.mjs --check-only
node extension/build.mjs

# 桌面端桥接
python -m unittest discover -s tests -p "test_bridge_server.py" -v
python -m core.bridge_server            # 不起 Qt，自检桥接连通性
```

重新生成图标：`python extension/tools/make_icons.py`。

---

## 八、故障排查

| 现象 | 检查 |
| :--- | :--- |
| 划词没反应 | 插件是否启用、当前站点是否在黑名单、页面是否 `chrome://`；设置页把触发方式改「选中即译」试一次 |
| 一直显示「桌面端未运行」 | 桌面客户端是否启动；设置页「检测桌面端」；`MANGGO_BRIDGE_PORT` 是否与插件里的一致；本机 17839 是否被占用 |
| 大模型 401 / 跨域错误 | 设置页填完整 `/v1` 地址并点「允许访问此 API 地址」；再点「测试连接」 |
| 翻译失败但不报具体原因 | 桌面端诊断控制台看 `[BRIDGE]` 日志；插件卡片会显示桥接返回的错误文本 |
| Firefox 右键菜单缺失 | `firefox` 包用 `browser_action` context，`firefox-mv3` 用 `action`；确认装的是对应版本 |
| 商店页 / PDF 阅读器里不生效 | 浏览器不允许向这些页面注入内容脚本，属正常限制 |
