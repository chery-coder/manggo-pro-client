# Manggo Pro 特色功能 · 系统设计索引

> **本批唯一权威设计文档**：[`docs/feature-impl/02-架构与任务分解.md`](feature-impl/02-架构与任务分解.md)
> 本文件为架构角色规范要求的索引入口；完整设计（分层、文件清单、接口契约、迁移方案、3 波 5 任务、共享约定、风险决策）全部收录在 02 文档，避免双份维护。

| 项 | 内容 |
| :--- | :--- |
| 编写人 | 高见远（架构师） |
| 需求依据 | `docs/feature-impl/01-增量PRD.md`（冻结稿，13 项交付 / EX-1 排除） |
| 代码基线 | v1.0.50（已逐文件走读核对） |
| 交付性质 | 只做设计，不含实现代码 |
| 配套图 | [`docs/class-diagram.mermaid`](class-diagram.mermaid)、[`docs/sequence-diagram.mermaid`](sequence-diagram.mermaid) |

---

## Part A · 系统设计（对应 02 文档章节）

| 规范章节 | 02 文档落点 | 摘要 |
| :--- | :--- | :--- |
| 1. Implementation Approach | §1.1 / §1.2 / §1.4 | 技术难点与选型；**零新增第三方依赖**，标准库承担全部新能力；三层架构（core 纯函数 / 数据通道 / UI）+ `AppCoordinator` Mediator；Functional Core, Imperative Shell |
| 2. File List | §2.1 / §2.2 / §2.3 / §2.4 | 新建 17 个文件、修改 20 个文件、复用不改 10 个文件；逐文件写职责 / 接口签名 / 被谁调用；与 PRD 第 10 节逐条核对无遗漏 |
| 3. Data Structures and Interfaces | §3.1–§3.8 + §3.9 类图 | 语言表条目、缓存键算法、`Decision` 枚举、`OcrRow` 行结构、复习字段与阶段表、下载状态机、流式回调、CSV 冻结列名 |
| 4. Program Call Flow | §3.10 三段时序图 | 三次空格就地转译（含缓存 / 风格 / 进程名隐私）、截图 OCR 原位覆盖、收藏→复习→统计→导出；覆盖初始化与 CRUD |
| 5. Anything UNCLEAR | §8（D-1 … D-20） | 20 个设计缺口全部以「决策 + 理由 + 默认假设」闭环，**无待用户确认项** |

### 附加设计章节（02 文档）

- §4 迁移方案：`config.json` 四处同步的 **19 个新键**清单（名字 / 类型 / 默认值 / 归属 / 四个落点）+ SQLite `PRAGMA user_version: 0 → 1` 一次迁移的 9 条 ALTER、2 张新表、3 个索引与旧数据保全策略。
- §6 共享知识：语言码口径、唯一错误类型 `TranslationError`、固定文案、日志禁写项（前台进程名）、开关默认值、日期与 SQL 约定、平台对等口径。
- §7 测试策略：基线 `206 passed / 4 failed`（4 个为既有环境限制）、13+ 个零 Qt 新增测试、实机验收清单。

---

## Part B · 任务分解（对应 02 文档 §5）

### 6. Required Packages

**本批新增第三方包 0 个。** 既有：`PySide6-Essentials>=6.6`、`pyperclip>=1.8`、`Pillow>=10.0`、`numpy>=1.26`、`rapidocr-onnxruntime>=1.3`、`pywin32>=306; win32`、`python-xlib>=0.33; linux`；新能力全部由 `difflib` / `sqlite3` / `hashlib` / `csv` / `urllib.request` / `json` / `ast` / `dataclasses` / `enum` / `datetime` / `threading` / `copy` 承担。

### 7. Task List（3 波 / 5 任务，按依赖排序）

| 波 | 任务 | 名称 | 优先级 | 依赖 | 主要源文件 |
| :--- | :--- | :--- | :---: | :--- | :--- |
| 1 | **T01** | 项目基础设施：配置四处同步 + 依赖声明 + 入口骨架 | P0 | 无 | `core/config_schema.py`（新）、`ui/settings_window.py`、`core/settings_search.py`、`main.py`、`requirements.txt`、`config.json`（基线不改）、`tests/test_config_roundtrip.py` |
| 1 | **T02** | core 纯函数层 + 一次 DB 迁移 | P0 | T01 | 新建 12 个 `core/*.py`、`core/database.py`、9 个 `tests/test_*.py` |
| 2 | **T03** | 翻译链与三端 replacer 接线 | P1 | T02 | `core/translator.py`、`core/replacer.py` / `_macos` / `_linux`、`core/tts.py`、`main.py`、`tests/test_float_feedback.py` |
| 2 | **T04** | UI 主线接线与覆盖层 | P1 | T02, T03 | `ui/settings_window.py` / `main_window.py` / `float_window.py` / `snipping.py`、`ui/overlay_window.py`（新）、`main.py`、`tests/test_ui_guards.py` |
| 3 | **T05** | 框架衍生、统计与全量回归 | P2 | T02, T04 | `core/offline_backend.py` / `review.py` / `ocr.py` / `database.py`、`ui/history_window.py`、`ui/learning_dialog.py`（新）、`main.py`、6 个新增测试 |

> 每个任务的「改哪个文件 / 新增改哪些函数 / 完成判据」见 02 文档 §5 T01–T05；跨批共享文件的「先写骨架、后填细节」约定见 §5.1。

### 8. Shared Knowledge

- 内部语言码唯一口径：`zh-CN` / `en` / `ja` / `ko` / `fr` / `de` / `es` / `ru`；哨兵 `auto` / `und`。
- 对外唯一异常 `core.translator.TranslationError`；失败必须显式，绝不返回原文冒充译文。
- 缓存命中固定标记「来自缓存」，不算静默回退；术语未命中只提示不改写译文。
- 日志禁写：前台进程名、剪贴板 / 缓存 / 术语表正文、API Key、LLM payload。
- 开关默认值：剪贴板监听 `False`、`allow_public_fallback` `False`、`ocr_display="card"`、`cache_enabled=True`、`llm_stream_enabled=True`。
- 复习日期 `YYYY-MM-DD`（本地），`created_at` 沿用 `YYYY-MM-DD HH:MM:SS`；全部 SQL 参数化。
- 全部新测试用标准库 `unittest` + `sys.path` 注入仓库根，纯函数优先、不依赖 Qt。

### 9. Task Dependency Graph

```mermaid
graph TD
    subgraph W1["波 1 · 地基（P0）"]
        T01["T01 项目基础设施"]
        T02["T02 core 纯函数层 + 一次 DB 迁移"]
    end
    subgraph W2["波 2 · 主线（P1）"]
        T03["T03 翻译链 + 三端接线"]
        T04["T04 UI 主线 + 覆盖层"]
    end
    subgraph W3["波 3 · 框架衍生（P2）"]
        T05["T05 E/F/P7/G + 全量回归"]
    end
    T01 --> T02
    T02 --> T03
    T02 --> T04
    T03 --> T04
    T02 --> T05
    T04 --> T05
    T01 -.->|"共享骨架"| T04
    T01 -.->|"共享骨架"| T05
    T02 -.->|"共享骨架"| T05
```
