# iOS 拼音引擎：连拼整句 + 克制容错

对应代码：`mobile/ios/ManggoKeyboard/PinyinEngine.swift`、`PinyinLexicon.swift`、`KeyboardViewController.swift`。

## 之前为什么难用

旧版 `PinyinEngine.swift` 只有约 360 条词组，整句靠「最长音节贪心切分 + 取每个音节第一个字」：

- 词典外常用词（房子、一杯、去吧…）会被拆成高频首字，连拼整句经常读不通；
- 单字表按 GB2312 顺序，不是词频顺序（`fang` 第一个是「放」而不是「房」）；
- 云端 Google 候选异步回来后会**直接插到第一位**，且 `matched_length` 不完整时选中候选会残留/吞掉已输入的字母；
- 没有纠错 / 模糊音 / 简拼 / 词频记忆，非法输入只能落到「首音节单字」兜底。

## 现在的行为

| 场景 | 行为 |
| --- | --- |
| 整句连拼 `jintiantianqihenhao` | 基于词频的一元语言模型 + 词格 beam Viterbi，输出 `今天天气很好`，同时给出词边界前缀 `今天天气` / `今天` |
| 歧义切分 `fangan` / `xian` | 按词概率选 `方案` / `先`，同时保留 `西安` 等合理备选 |
| 未输完 `nih` / `jintiantianq` | 只做**补全**：`你好` / `今天天气`，不会把已经输对的字母删掉 |
| 首字母简拼 `nh` / `jttq` / `zg` | `你好` / `今天天气` / `中国`（由词库自动生成索引，支持多词组合） |
| 单声母 `z` / `zh` / `ch` | 给出该声母下按字频排序的常用字（在 / 这 / 出） |
| 容错 `nihoa` / `nihap` / `niihao` | 相邻键误触、字母换位、多按/漏按 → `你好`（仅在无法完整解析时置顶） |
| 合法全拼 `jintan` / `jitian` | **精确候选永远在前**（`进谈` / `几天`），`今天` 只作为低置信度纠错追加在后面，不会「把正确的容掉」 |
| 模糊音 `si` 想打 `是` | 精确 `si` 的候选排前，`是 / 十` 等只追加在最后 |
| 云端整句 | 只有 `matchedLength == 输入长度` 的云端候选才合并，且本地精确候选始终排第一，按文本去重 |
| 选词记忆 | 用户选过的候选写入 `UserDefaults`，下次同样拼音优先展示 |
| 兜底 | 任何输入都保证最后一个候选是原始拼音字母，空格/回车不会丢字 |

## 关键实现

- `decodeExact`：每个字符位置展开「单字边（合法音节）」+「词组边（14k 词库）」，`beam = 18` 做去重 beam 搜索；词组边带 `+2.2` 的词奖励，避免 `会了` 压过 `快乐`。
- 词库 `PinyinLexicon.swift`（自动生成，约 380 KB）：
  - 字表：GB2312 一级 3,755 字按音节归类，按语料字频排序；
  - 词表：约 1.4 万条高频词 + 345 条旧版实用短语（打车/奶茶/输入法等），拼音带分节信息用于顶部 `fang'an` 预览；
  - 词频来源 jieba 通用词频 + pypinyin 多音字词读音，并叠加口语/聊天词频提升表（新闻语料里「快乐 2516 / 你好 725」明显偏低，提升后 `kuaile -> 快乐`、`nih -> 你好` 稳定命中）。
- 纠错只改「不能完整解析为合法音节」的输入，手段：删除、相邻换位、QWERTY 邻键替换、模糊音替换、插入元音/n；纠错结果必须本身能完整解析，并比原精确结果高出门槛才展示。
- `mergeCloudCandidates`：本地精确候选第一 → 云端完整覆盖候选 → 本地其余候选 → 原始拼音兜底。
- `warmUp()`：键盘 `viewDidLoad` 时后台预热词库（首次构建约 30~60 ms，不影响按键）；测试进程峰值内存约 15 MB。

## 回归测试

```bash
./tools/ios-pinyin/run.sh
```

只依赖 macOS 自带 `swiftc`，不需要 Xcode 工程/模拟器；覆盖 50+ 连拼句子、补全、纠错、简拼、保守性、兜底、预览、选词记忆、云端合并与性能（预热后约 0.26 ms/次）。`tests/test_ios_pinyin_engine.py` 在装好 Swift 的 macOS 上会调用同一套测试，其他环境自动跳过。

## 词库再生成

```bash
python3 tools/ios-pinyin/gen_lexicon.py \
  --jieba-dict /path/to/jieba/dict.txt \
  --pypinyin-src /path/to/python-pinyin \
  --existing mobile/ios/ManggoKeyboard/PinyinLexicon.swift \
  --out mobile/ios/ManggoKeyboard/PinyinLexicon.swift
```

需要 `pip install pypinyin`（或让 `--pypinyin-src` 指向其源码目录）以及 jieba 仓库的 `dict.txt`。脚本会保留 `--existing` 里已有的字表成员与旧版短语（保底词频 1500），并应用文件顶部的 `BOOST` / `SINGLE_BOOST` / `EXTRA` 口语词频提升表；重新生成后跑一遍 `./tools/ios-pinyin/run.sh` 确认全绿。
