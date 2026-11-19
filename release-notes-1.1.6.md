# Manggo Pro Client v1.1.6 — 视觉层次重构、偏好设置理顺与在线更新稳定化

Manggo Pro Client 1.1.6 带来界面视觉细节与设置中心逻辑层级的全面重构，并彻底解决 Windows 静默更新后台进程启动与自动重启的兼容性问题。

## 亮点与更新

- **系统偏好设置中心逻辑重构与功能理顺**：
  - 优化左上角侧边栏版本号徽章样式，改为 20px 居中精致中性胶囊，与现代化侧边栏自然融合；
  - 常规偏好（Page 0）剔除冗余更新按钮与重复关于说明，专注于“外观主题”与“开机启动”纯净配置；
  - 检查更新与更新状态反馈完整归入“关于与在线更新”（Page 5），消除配置重复与功能错位；
  - 完善设置搜索关键词索引，常规偏好与关于更新分工明确，键入即可秒级定位。
- **桌面窗口微质感与边界感升级**：
  - 为无边框浮窗、工作台与设置中心增设柔和外轮廓边框及 DWM 原生阴影，彻底解决白色背景下窗口与系统界面融为一体的边界模糊问题。
- **Windows 在线更新与自动重启稳定性闭环**：
  - 修复静默更新调用 PowerShell 脚本时的底层进程标志冲突，使用独立进程组确保主进程退出后更新器可靠执行；
  - 完善安装器日志与退出码记录，安装完成后由脚本自动将新版客户端重新拉起。

## 附件说明

- `ManggoProClient-Setup.exe` — Windows 独立安装版（推荐，支持全自动在线升级）
- `ManggoProClient-Windows-x64.zip` — Windows 便携免安装版
- `ManggoProClient-macOS-AppleSilicon.dmg` — macOS Apple Silicon (M系列芯片) 安装镜像
- `ManggoProClient-macOS-Intel.dmg` — macOS Intel 架构芯片安装镜像
- `manggo-pro-client_1.1.6_amd64.deb` — Linux (Ubuntu / Debian 系) 安装包（支持启动命令与桌面菜单）
- `ManggoProClient-Linux-x64.tar.gz` — Linux x64 便携免安装解压包
- `SHA256SUMS` — 全平台构建产物安全校验清单（自动分卷包由客户端自动组装校验）
