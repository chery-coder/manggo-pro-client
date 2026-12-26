import Foundation

/// 候选词来源。用于排序策略与云端合并时的保守判断（不改变上屏文本）。
enum PinyinCandidateKind: String {
    /// 完整解析出的整句 / 词组
    case sentence
    /// 整句的前缀（按词边界截断，方便部分选词）
    case prefix
    /// 输入非法或置信度低时的纠错建议（永远排在正确全拼候选之后，除非原输入无法成句）
    case correction
    /// 首字母简拼 / 混拼（nh -> 你好，jttq -> 今天天气）
    case abbreviation
    /// 未输完的词组补全（tianq -> 天气）
    case tailWord
    /// 未输完的音节单字兜底
    case tailChar
    /// 仅输入了声母（z / zh / sh）
    case initial
    /// 单字候选
    case singleChar
    /// 模糊音候选（只在精确候选之后追加）
    case fuzzy
    /// 云端整句候选
    case cloud
    /// 原始拼音字母兜底（保证任何输入都不会被吞字）
    case raw
}

/// 一条中文拼音候选词。
struct PinyinCandidate: Equatable {
    /// 上屏文本（汉字或词组）
    let text: String
    /// 该候选消耗掉的拼音字母数（用于部分选词后保留剩余未确认拼音）
    let matchedLength: Int
    /// 候选来源
    let kind: PinyinCandidateKind

    init(text: String, matchedLength: Int, kind: PinyinCandidateKind = .sentence) {
        self.text = text
        self.matchedLength = matchedLength
        self.kind = kind
    }
}

/// ManggoKeyboard 内置的中英文拼音引擎（本地零延迟 + 联网整句增强）。
///
/// 设计要点（参考原生 iOS 拼音与搜狗输入法的交互习惯）：
/// 1. 整句连拼：基于词频的一元语言模型 + 词格动态规划（beam Viterbi），
///    自动在「多字词组 / 单字」之间取最优切分（如 fangan -> 方案、xian -> 先 / 西安）。
/// 2. 不吞字：任何输入都以「原始拼音」作为最后兜底；精确解析出的完整候选永远排在纠错候选之前。
/// 3. 容错克制：
///    - 只有输入无法完整解析成合法音节（或整句置信度很低）时才给出纠错建议；
///    - 未输完的音节 / 词组只做「补全」（nih -> 你好、tianq -> 天气），不会把正确输入删掉；
///    - 模糊音（zh/z、ch/c、sh/s、ang/an、eng/en、ing/in 等）只追加在精确候选之后。
/// 4. 简拼：nh -> 你好、jttq -> 今天天气、zg -> 中国。
/// 5. 词频自适应：记住用户选过的候选（UserDefaults 持久化），下次同样输入时优先展示。
final class PinyinEngine {

    static let shared = PinyinEngine()

    // MARK: - 权重常量

    private enum Tune {
        /// 多字词组相对单字路径的奖励，避免「家着」「正见」等单字乱拼压过真实词语
        static let wordBonus = 2.9
        /// 未输完的词组补全奖励
        static let tailWordBonus = 3.4
        static let tailWordPenalty = 0.3
        /// 未输完音节的单字兜底惩罚
        static let tailCharPenalty = 3.0
        /// 整句 beam 宽度
        static let beam = 18
        /// 整句备选与最优解的分数窗口
        static let sentenceWindow = 3.5
        /// 低置信度整句触发纠错的平均音节分阈值
        static let lowConfidenceAverage = -5.5
        /// 精确解析成立时，纠错候选相对最优解的分数门槛
        static let correctionMargin = 2.8
        /// 未输完词组补全相对前缀候选的分数门槛
        static let tailWordMargin = 1.0
        /// 每个拼音键保留的最大同音词数（避免 shishi / zhengjian 等多同音词被截断）
        static let maxWordsPerKey = 16
        /// 简拼索引的最低词频门槛（控制扩展内存占用，同时避免生僻词污染二字简拼）
        static let abbrevMinLogFreq: Float = log(80.0)
    }

    private struct CharEntry {
        let char: String
        let score: Double
    }

    private struct WordEntry {
        let text: String
        let logFreq: Float
    }

    private struct WordBucket {
        let display: String
        let entries: [WordEntry]
    }

    private struct Edge {
        let end: Int
        let text: String
        let score: Double
        let syllables: [String]
    }

    private struct Hyp {
        var score: Double
        var text: String
        var syllables: [String]
        var ends: [Int]
    }

    private struct TailCand {
        let score: Double
        let from: Int
        let text: String
        let kind: PinyinCandidateKind
        let syllables: [String]
    }

    // MARK: - 词库（首次中文输入时懒加载；可在键盘弹出时后台预热）

    private let logTotalChar: Double = log(PinyinLexiconData.totalCharFreq)
    private let logTotalWord: Double = log(PinyinLexiconData.totalWordFreq)

    private lazy var charTable: [String: [CharEntry]] = {
        var table: [String: [CharEntry]] = [:]
        table.reserveCapacity(420)
        for line in PinyinLexiconData.charLexicon.split(separator: "\n") {
            guard let colon = line.firstIndex(of: ":") else { continue }
            let syllable = String(line[..<colon])
            var entries: [CharEntry] = []
            for token in line[line.index(after: colon)...].split(separator: ",") {
                guard !token.isEmpty else { continue }
                let ch = String(token.prefix(1))
                let freq = Double(token.dropFirst()) ?? 0
                let score = log(freq + 1) - logTotalChar
                entries.append(CharEntry(char: ch, score: score))
            }
            if !entries.isEmpty { table[syllable] = entries }
        }
        return table
    }()

    private lazy var syllablePrefixes: [String: [String]] = {
        var map: [String: [String]] = [:]
        let table = charTable
        for syllable in table.keys {
            let chars = Array(syllable)
            let limit = min(6, chars.count)
            for len in 1...limit {
                let prefix = String(chars[0..<len])
                map[prefix, default: []].append(syllable)
            }
        }
        let scores = table
        for key in map.keys {
            map[key]?.sort { lhs, rhs in
                let ls = scores[lhs]?.first?.score ?? -Double.greatestFiniteMagnitude
                let rs = scores[rhs]?.first?.score ?? -Double.greatestFiniteMagnitude
                return ls > rs
            }
        }
        return map
    }()

    private lazy var wordTable: [String: WordBucket] = {
        var rawDisplay: [String: String] = [:]
        var rawEntries: [String: [WordEntry]] = [:]
        rawDisplay.reserveCapacity(36000)
        rawEntries.reserveCapacity(36000)
        for line in PinyinLexiconData.wordLexicon.split(separator: "\n") {
            let parts = line.split(separator: " ")
            guard parts.count >= 3 else { continue }
            let display = String(parts[0])
            let word = String(parts[1])
            let freq = Float(parts[2]) ?? 0
            let key = display.replacingOccurrences(of: "'", with: "")
            guard !key.isEmpty else { continue }
            if rawDisplay[key] == nil { rawDisplay[key] = display }
            rawEntries[key, default: []].append(WordEntry(text: word, logFreq: log(max(freq, 1))))
        }
        var table: [String: WordBucket] = [:]
        table.reserveCapacity(rawEntries.count)
        for (key, list) in rawEntries {
            let sorted = list.sorted { $0.logFreq > $1.logFreq }
            var seen = Set<String>()
            var unique: [WordEntry] = []
            for entry in sorted where seen.insert(entry.text).inserted {
                unique.append(entry)
                if unique.count >= Tune.maxWordsPerKey { break }
            }
            table[key] = WordBucket(display: rawDisplay[key] ?? key, entries: unique)
        }
        return table
    }()

    private lazy var sortedWordKeys: [String] = {
        wordTable.keys.sorted()
    }()

    private lazy var maxWordKeyLength: Int = {
        var maxLen = 2
        for key in wordTable.keys where key.count > maxLen { maxLen = key.count }
        return maxLen
    }()

    /// 首字母简拼索引：nihao -> nh，zhongguo -> zg
    private lazy var abbrevTable: [String: [WordEntry]] = {
        var raw: [String: [WordEntry]] = [:]
        for (key, bucket) in wordTable {
            let syllables = bucket.display.split(separator: "'")
            guard syllables.count >= 2 else { continue }
            var initials = ""
            for syllable in syllables {
                if let first = syllable.first { initials.append(first) }
            }
            guard initials.count >= 2, initials != key else { continue }
            for entry in bucket.entries where entry.logFreq >= Tune.abbrevMinLogFreq {
                raw[initials, default: []].append(entry)
            }
        }
        var table: [String: [WordEntry]] = [:]
        for (ini, list) in raw {
            let sorted = list.sorted { $0.logFreq > $1.logFreq }
            var seen = Set<String>()
            var unique: [WordEntry] = []
            for entry in sorted where seen.insert(entry.text).inserted {
                unique.append(entry)
                if unique.count >= 6 { break }
            }
            table[ini] = unique
        }
        return table
    }()

    // MARK: - 模糊音与键盘邻近键

    private static let fuzzyPairs: [(String, String)] = [
        ("zh", "z"), ("z", "zh"), ("ch", "c"), ("c", "ch"), ("sh", "s"), ("s", "sh"),
        ("iang", "ian"), ("ian", "iang"), ("ang", "an"), ("an", "ang"),
        ("eng", "en"), ("en", "eng"), ("ing", "in"), ("in", "ing"),
        ("uang", "uan"), ("uan", "uang"),
    ]

    /// 标准 QWERTY 邻键表（用于把按偏的键纠回正确拼音）
    private static let qwertyNeighbors: [Character: [Character]] = {
        let map: [Character: String] = [
            "a": "qswz", "b": "ghnv", "c": "dfvx", "d": "cefrsx", "e": "drsw",
            "f": "cdgrtv", "g": "bfhtvy", "h": "bgjnuy", "i": "jkou", "j": "hikmnu",
            "k": "ijlmo", "l": "kop", "m": "jkn", "n": "bhjm", "o": "iklp",
            "p": "lo", "q": "aw", "r": "deft", "s": "adewxz", "t": "fgry",
            "u": "hijy", "v": "bcfg", "w": "aeqs", "x": "cdsz", "y": "ghtu", "z": "asx",
        ]
        var result: [Character: [Character]] = [:]
        for (key, value) in map { result[key] = Array(value) }
        return result
    }()

    /// 用户词频记忆（拼音 -> {候选文本: 次数}）
    private var userChoiceLock = NSLock()
    private var userChoicesCache: [String: [String: Int]]?
    private let userChoiceDefaultsKey = "manggo_keyboard_pinyin_user_choices_v1"
    /// 测试时可注入独立的 UserDefaults
    var userChoiceDefaults: UserDefaults = .standard

    // MARK: - 预览缓存

    private var cachedPreviewInput = ""
    private var cachedPreviewText = ""

    private init() {}

    /// 在键盘弹出后后台预热词库，避免首次输入中文时卡顿。
    func warmUp() {
        DispatchQueue.global(qos: .utility).async { [weak self] in
            guard let self = self else { return }
            _ = self.charTable
            _ = self.wordTable
            _ = self.sortedWordKeys
            _ = self.syllablePrefixes
            _ = self.abbrevTable
            _ = self.maxWordKeyLength
        }
    }

    // MARK: - 分节展示（如 "nihao" -> "ni'hao"）

    func segmentedPreview(_ rawInput: String) -> String {
        let input = normalize(rawInput)
        guard !input.isEmpty else { return "" }
        if input == cachedPreviewInput { return cachedPreviewText }
        let hyps = decodeExact(input)
        let preview = previewText(input: input, exactHyps: hyps)
        cachedPreviewInput = input
        cachedPreviewText = preview
        return preview
    }

    private func previewText(input: String, exactHyps: [[Hyp]]) -> String {
        let n = input.count
        if let best = exactHyps[n].first, !best.syllables.isEmpty {
            return best.syllables.joined(separator: "'")
        }
        return fallbackSegmentation(input)
    }

    /// 无法完整解析时，用合法音节最大权切分展示（未识别字母原样保留）。
    private func fallbackSegmentation(_ input: String) -> String {
        let chars = Array(input)
        let n = chars.count
        guard n > 0 else { return "" }
        var best = [Double](repeating: -Double.greatestFiniteMagnitude, count: n + 1)
        var prev = [Int](repeating: -1, count: n + 1)
        var isSyllable = [Bool](repeating: false, count: n + 1)
        best[0] = 0
        let table = charTable
        for i in 0..<n where best[i] > -Double.greatestFiniteMagnitude / 2 {
            let maxLen = min(6, n - i)
            var len = 1
            while len <= maxLen {
                let sub = String(chars[i..<(i + len)])
                if let top = table[sub]?.first {
                    let score = best[i] + top.score
                    if score > best[i + len] {
                        best[i + len] = score
                        prev[i + len] = i
                        isSyllable[i + len] = true
                    }
                }
                len += 1
            }
            let rawScore = best[i] - 12.0
            if rawScore > best[i + 1] {
                best[i + 1] = rawScore
                prev[i + 1] = i
                isSyllable[i + 1] = false
            }
        }
        var tokens: [(String, Bool)] = []
        var p = n
        while p > 0 {
            let q = prev[p]
            if q < 0 { break }
            tokens.append((String(chars[q..<p]), isSyllable[p]))
            p = q
        }
        tokens.reverse()
        var out = ""
        for (text, syl) in tokens {
            if syl {
                if !out.isEmpty { out += "'" }
                out += text
            } else {
                out += text
            }
        }
        return out.isEmpty ? input : out
    }

    // MARK: - 离线即时候选

    func offlineCandidates(for rawInput: String, limit: Int = 120) -> [PinyinCandidate] {
        let s = normalize(rawInput)
        guard !s.isEmpty else {
            cachedPreviewInput = ""
            cachedPreviewText = ""
            return []
        }
        let n = s.count
        let cap = max(limit, 4)

        var result: [PinyinCandidate] = []
        result.reserveCapacity(cap)
        var seen = Set<String>()

        func append(_ text: String, _ matchedLength: Int, _ kind: PinyinCandidateKind) {
            guard !text.isEmpty, matchedLength > 0, matchedLength <= n else { return }
            if seen.contains("\(text)#\(matchedLength)") { return }
            if result.count >= cap { return }
            seen.insert("\(text)#\(matchedLength)")
            result.append(PinyinCandidate(text: text, matchedLength: matchedLength, kind: kind))
        }

        func appendRawFallback() {
            if seen.contains("\(s)#\(n)") { return }
            if result.count >= cap { result.removeLast() }
            seen.insert("\(s)#\(n)")
            result.append(PinyinCandidate(text: s, matchedLength: n, kind: .raw))
        }

        let exactHyps = decodeExact(s)
        let exactFinals = exactHyps[n]
        cachedPreviewInput = s
        cachedPreviewText = previewText(input: s, exactHyps: exactHyps)

        let hasVowel = s.contains { $0 == "a" || $0 == "e" || $0 == "i" || $0 == "o" || $0 == "u" || $0 == "v" }

        // ---------- 情况一：存在完整、精确的解析 ----------
        if let best = exactFinals.first {
            // 1. 整句最优候选 + 精确匹配该整串拼音的全部同音词（不再截成 2 个）
            append(best.text, n, .sentence)
            if let exactBucket = wordTable[s] {
                for entry in exactBucket.entries {
                    append(entry.text, n, .sentence)
                }
            }
            let extraSentenceLimit = 4
            var extra = 0
            for hyp in exactFinals.dropFirst() where extra < extraSentenceLimit {
                if best.score - hyp.score <= Tune.sentenceWindow {
                    let before = result.count
                    append(hyp.text, n, .sentence)
                    if result.count > before { extra += 1 }
                }
            }

            // 2. 按词边界截断的前缀候选（今天天气很好 -> 今天天气 / 今天，并补充该前缀同音词）
            var addedPrefix = 0
            if best.ends.count >= 2 {
                for p in best.ends.dropLast().reversed() where addedPrefix < 3 {
                    if let prefixBest = exactHyps[p].first {
                        let before = result.count
                        append(prefixBest.text, p, .prefix)
                        if result.count > before { addedPrefix += 1 }
                    }
                    let prefixKey = String(s.prefix(p))
                    if let prefixBucket = wordTable[prefixKey] {
                        for entry in prefixBucket.entries.prefix(3) {
                            append(entry.text, p, .prefix)
                        }
                    }
                }
            }

            // 3. 低置信度时追加纠错建议（绝不顶掉精确候选）
            let avgScore = best.score / Double(max(1, best.syllables.count))
            if n >= 3, n <= 16, avgScore < Tune.lowConfidenceAverage {
                for cand in corrections(s, exactScore: best.score, limit: 2,
                                       minMargin: Tune.correctionMargin, allowDelete: true) {
                    append(cand.text, cand.matchedLength, .correction)
                }
            }

            // 4. 首音节单字候选：单音节输入完整展示全部同音字（不截断在 23 个），多音节展示前 36 个高频首字
            let firstSyllable = best.syllables.first ?? String(s.prefix(1))
            if let chars = charTable[firstSyllable] {
                if firstSyllable.count == n {
                    for entry in chars {
                        append(entry.char, firstSyllable.count, .singleChar)
                    }
                } else {
                    for entry in chars.prefix(36) {
                        append(entry.char, firstSyllable.count, .singleChar)
                    }
                }
            }

            // 5. 模糊音候选：只追加在精确候选之后
            if charTable[s] != nil {
                for variant in fuzzyVariants(s) {
                    if let chars = charTable[variant] {
                        for entry in chars.prefix(2) {
                            append(entry.char, n, .fuzzy)
                        }
                    }
                }
            }

            applyUserChoice(s: s, to: &result)
            appendRawFallback()
            return Array(result.prefix(cap))
        }

        // ---------- 情况二：输入无法完整解析 ----------
        // 1. 首字母简拼（纯声母串，如 nh / wm / jttq / zg）
        if !hasVowel, n >= 2, s != "zh", s != "ch", s != "sh" {
            for item in abbreviationDecode(s) {
                append(item.text, n, .abbreviation)
            }
        }

        // 2. 未输完音节 / 词组补全
        let tails = tailCandidates(s, hyps: exactHyps)
        let hasTailWord = tails.contains { $0.kind == .tailWord }
        let longestPrefixPos = (1..<n).reversed().first { !exactHyps[$0].isEmpty }
        let tailAfterPrefix = longestPrefixPos.map { String(s.dropFirst($0)) } ?? s
        let inProgressTail: Bool = {
            guard longestPrefixPos != nil else { return false }
            return charTable[tailAfterPrefix] == nil && syllablePrefixes[tailAfterPrefix] != nil
        }()

        // 3. 纠错建议：仅在无法补全成词时启用；尾音仍是合法音节前缀时不做「删字」纠错
        if hasVowel, !hasTailWord, n >= 2, n <= 26 {
            for cand in corrections(s, exactScore: nil, limit: 3,
                                   minMargin: 0, allowDelete: !inProgressTail) {
                append(cand.text, cand.matchedLength, .correction)
            }
        }

        // 4. 前缀候选的边界信息（用于决定未输完词组补全是否值得展示）
        let bestPrefixScore = longestPrefixPos.flatMap { exactHyps[$0].first?.score }

        // 5. 未输完的词组补全（nih -> 你好、tianq -> 天气）
        for cand in tails where cand.kind == .tailWord {
            if let prefixScore = bestPrefixScore, cand.score < prefixScore - Tune.tailWordMargin { continue }
            append(cand.text, n, .tailWord)
        }

        // 6. 最长完整前缀（再补一个更短的词边界前缀）
        if let p = longestPrefixPos, let bp = exactHyps[p].first {
            append(bp.text, p, .prefix)
            if bp.ends.count >= 2 {
                let p2 = bp.ends[bp.ends.count - 2]
                if p2 < p, let b2 = exactHyps[p2].first, result.count < 6 {
                    append(b2.text, p2, .prefix)
                }
            }
        }

        // 7. 未输完音节的单字兜底
        var tailCharAdded = 0
        for cand in tails where cand.kind == .tailChar {
            let before = result.count
            append(cand.text, n, .tailChar)
            if result.count > before {
                tailCharAdded += 1
                if tailCharAdded >= 12 { break }
            }
        }

        // 8. 仅输入了单个声母 / 声母组合（z / zh / ch / sh）
        if !hasTailWord, n <= 2 {
            for entry in initialLetterChars(s).prefix(24) {
                append(entry.char, n, .initial)
            }
        }

        // 9. 首音节单字
        if let p = longestPrefixPos, let firstSyllable = exactHyps[p].first?.syllables.first,
           let chars = charTable[firstSyllable] {
            for entry in chars.prefix(30) {
                append(entry.char, firstSyllable.count, .singleChar)
            }
        }

        applyUserChoice(s: s, to: &result)
        appendRawFallback()
        return Array(result.prefix(cap))
    }

    // MARK: - 精确词格解码（beam Viterbi）

    private func exactEdges(_ chars: [Character], _ i: Int, topChars: Int = 2, topWords: Int = 6) -> [Edge] {
        let n = chars.count
        var edges: [Edge] = []
        // 单字边（完整合法音节）
        let maxSyllableLen = min(6, n - i)
        var len = 1
        while len <= maxSyllableLen {
            let sub = String(chars[i..<(i + len)])
            if let list = charTable[sub] {
                for entry in list.prefix(topChars) {
                    edges.append(Edge(end: i + len, text: entry.char, score: entry.score, syllables: [sub]))
                }
            }
            len += 1
        }
        // 词组边
        let maxLen = min(maxWordKeyLength, n - i)
        if maxLen >= 2 {
            len = 2
            while len <= maxLen {
                let sub = String(chars[i..<(i + len)])
                if let bucket = wordTable[sub] {
                    let syls = bucket.display.split(separator: "'").map(String.init)
                    for entry in bucket.entries.prefix(topWords) {
                        let score = Double(entry.logFreq) - logTotalWord + Tune.wordBonus
                        edges.append(Edge(end: i + len, text: entry.text, score: score, syllables: syls))
                    }
                }
                len += 1
            }
        }
        return edges
    }

    private func decodeExact(_ s: String, beam: Int = Tune.beam) -> [[Hyp]] {
        let chars = Array(s)
        let n = chars.count
        var hyps = [[Hyp]](repeating: [], count: n + 1)
        guard n > 0 else { return hyps }
        hyps[0] = [Hyp(score: 0, text: "", syllables: [], ends: [])]
        let edgeCache: [[Edge]] = (0..<n).map { exactEdges(chars, $0) }

        for i in 0..<n {
            if hyps[i].isEmpty { continue }
            hyps[i].sort { $0.score > $1.score }
            if hyps[i].count > beam { hyps[i] = Array(hyps[i].prefix(beam)) }
            let edges = edgeCache[i]
            if edges.isEmpty { continue }
            for hyp in hyps[i] {
                for edge in edges {
                    let text = hyp.text + edge.text
                    let score = hyp.score + edge.score
                    if let idx = hyps[edge.end].firstIndex(where: { $0.text == text }) {
                        if score > hyps[edge.end][idx].score {
                            hyps[edge.end][idx] = Hyp(score: score,
                                                      text: text,
                                                      syllables: hyp.syllables + edge.syllables,
                                                      ends: hyp.ends + [edge.end])
                        }
                    } else {
                        hyps[edge.end].append(Hyp(score: score,
                                                  text: text,
                                                  syllables: hyp.syllables + edge.syllables,
                                                  ends: hyp.ends + [edge.end]))
                    }
                }
            }
        }
        for p in 0...n {
            hyps[p].sort { $0.score > $1.score }
        }
        return hyps
    }

    /// 快速判断字符串能否全部由合法音节拼出；能则返回精确解码的最优分数。
    private func parseOKAndScore(_ s: String) -> Double? {
        let chars = Array(s)
        let n = chars.count
        guard n > 0 else { return nil }
        var ok = [Bool](repeating: false, count: n + 1)
        ok[0] = true
        let table = charTable
        for i in 0..<n where ok[i] {
            let maxLen = min(6, n - i)
            var len = 1
            while len <= maxLen {
                if table[String(chars[i..<(i + len)])] != nil {
                    ok[i + len] = true
                }
                len += 1
            }
        }
        guard ok[n] else { return nil }
        return decodeExact(s)[n].first?.score
    }

    // MARK: - 未输完补全

    private func tailCandidates(_ s: String, hyps: [[Hyp]]) -> [TailCand] {
        let n = s.count
        let chars = Array(s)
        var entries: [TailCand] = []
        for i in 0..<n {
            guard let prefixBest = hyps[i].first else { continue }
            let tail = String(chars[i..<n])

            // 词组前缀补全：尾串必须是「不完整音节、不完整词」且长度 >= 2
            if tail.count >= 2, charTable[tail] == nil, wordTable[tail] == nil, syllablePrefixes[tail] == nil {
                let keys = wordKeys(withPrefix: tail)
                var comps: [(logFreq: Float, display: String, entry: WordEntry)] = []
                for key in keys {
                    if let bucket = wordTable[key], let first = bucket.entries.first {
                        comps.append((first.logFreq, bucket.display, first))
                    }
                }
                comps.sort { $0.logFreq > $1.logFreq }
                for item in comps.prefix(4) {
                    let score = prefixBest.score + (Double(item.logFreq) - logTotalWord + Tune.tailWordBonus) - Tune.tailWordPenalty
                    let text = prefixBest.text + item.entry.text
                    let syls = item.display.split(separator: "'").map(String.init)
                    entries.append(TailCand(score: score, from: i, text: text,
                                            kind: .tailWord,
                                            syllables: prefixBest.syllables + syls))
                }
            }

            // 未输完音节的单字兜底
            if tail.count <= 6, charTable[tail] == nil, let syllables = syllablePrefixes[tail] {
                var pool: [(score: Double, char: String, syllable: String)] = []
                for syllable in syllables {
                    if let list = charTable[syllable] {
                        for entry in list.prefix(2) {
                            pool.append((entry.score, entry.char, syllable))
                        }
                    }
                }
                pool.sort { $0.score > $1.score }
                for item in pool.prefix(2) {
                    let score = prefixBest.score + item.score - Tune.tailCharPenalty
                    let text = prefixBest.text + item.char
                    entries.append(TailCand(score: score, from: i, text: text,
                                            kind: .tailChar,
                                            syllables: prefixBest.syllables + [item.syllable]))
                }
            }
        }
        entries.sort { $0.score > $1.score }
        var seen = Set<String>()
        var out: [TailCand] = []
        for cand in entries where seen.insert(cand.text).inserted {
            out.append(cand)
        }
        return out
    }

    private func wordKeys(withPrefix prefix: String) -> [String] {
        let keys = sortedWordKeys
        var lo = 0
        var hi = keys.count
        while lo < hi {
            let mid = (lo + hi) / 2
            if keys[mid] < prefix { lo = mid + 1 } else { hi = mid }
        }
        var out: [String] = []
        var idx = lo
        while idx < keys.count, keys[idx].hasPrefix(prefix) {
            out.append(keys[idx])
            idx += 1
            if out.count >= 600 { break }
        }
        return out
    }

    private func initialLetterChars(_ s: String) -> [(char: String, score: Double)] {
        guard charTable[s] == nil, let syllables = syllablePrefixes[s] else { return [] }
        var pool: [(score: Double, char: String)] = []
        for syllable in syllables {
            if let list = charTable[syllable] {
                for entry in list.prefix(3) {
                    pool.append((entry.score, entry.char))
                }
            }
        }
        pool.sort { $0.score > $1.score }
        var seen = Set<String>()
        var out: [(char: String, score: Double)] = []
        for item in pool where seen.insert(item.char).inserted {
            out.append((item.char, item.score))
        }
        return out
    }

    // MARK: - 首字母简拼

    private func abbreviationDecode(_ s: String) -> [(text: String, score: Double)] {
        let chars = Array(s)
        let n = chars.count
        var hyps = [[Hyp]](repeating: [], count: n + 1)
        hyps[0] = [Hyp(score: 0, text: "", syllables: [], ends: [])]
        for i in 0..<n {
            if hyps[i].isEmpty { continue }
            hyps[i].sort { $0.score > $1.score }
            if hyps[i].count > 12 { hyps[i] = Array(hyps[i].prefix(12)) }
            var edges: [(end: Int, entry: WordEntry, score: Double)] = []
            let maxLen = min(4, n - i)
            var len = 1
            while len <= maxLen {
                let sub = String(chars[i..<(i + len)])
                if let list = abbrevTable[sub] {
                    for entry in list.prefix(4) {
                        edges.append((i + len, entry, Double(entry.logFreq) - logTotalWord - 1.5))
                    }
                }
                len += 1
            }
            if edges.isEmpty { continue }
            for hyp in hyps[i] {
                for edge in edges {
                    let text = hyp.text + edge.entry.text
                    let score = hyp.score + edge.score
                    if let idx = hyps[edge.end].firstIndex(where: { $0.text == text }) {
                        if score > hyps[edge.end][idx].score {
                            hyps[edge.end][idx] = Hyp(score: score, text: text,
                                                      syllables: hyp.syllables,
                                                      ends: hyp.ends + [edge.end])
                        }
                    } else {
                        hyps[edge.end].append(Hyp(score: score, text: text,
                                                  syllables: hyp.syllables,
                                                  ends: hyp.ends + [edge.end]))
                    }
                }
            }
        }
        hyps[n].sort { $0.score > $1.score }
        var seen = Set<String>()
        var out: [(text: String, score: Double)] = []
        for hyp in hyps[n] where seen.insert(hyp.text).inserted {
            out.append((hyp.text, hyp.score))
            if out.count >= 8 { break }
        }
        return out
    }

    // MARK: - 模糊音与纠错

    private func fuzzyVariants(_ s: String) -> [String] {
        var out: [String] = []
        var seen = Set<String>([s])
        let chars = Array(s)
        let n = chars.count
        for i in 0..<n {
            for (from, to) in Self.fuzzyPairs {
                let fromChars = Array(from)
                guard i + fromChars.count <= n else { continue }
                if Array(chars[i..<(i + fromChars.count)]) == fromChars {
                    let variant = String(chars[0..<i]) + to + String(chars[(i + fromChars.count)...])
                    if seen.insert(variant).inserted {
                        out.append(variant)
                    }
                }
            }
        }
        return out
    }

    private func editVariants(_ s: String, allowDelete: Bool) -> [String] {
        let chars = Array(s)
        let n = chars.count
        var seen = Set<String>([s])
        var out: [String] = []
        func add(_ text: String) {
            guard !text.isEmpty, seen.insert(text).inserted else { return }
            out.append(text)
        }
        if allowDelete {
            for i in 0..<n {
                var arr = chars
                arr.remove(at: i)
                add(String(arr))
            }
        }
        if n >= 2 {
            for i in 0..<(n - 1) where chars[i] != chars[i + 1] {
                var arr = chars
                arr.swapAt(i, i + 1)
                add(String(arr))
            }
        }
        // 邻近键误触替换
        for i in 0..<n {
            if let neighbors = Self.qwertyNeighbors[chars[i]] {
                for c in neighbors {
                    var arr = chars
                    arr[i] = c
                    add(String(arr))
                }
            }
        }
        // 模糊音替换
        for variant in fuzzyVariants(s) { add(variant) }
        // 漏字母（元音 / n 插入）
        let insertChars: [Character] = ["a", "e", "i", "o", "u", "v", "n"]
        for i in 0...n {
            for c in insertChars {
                var arr = chars
                arr.insert(c, at: i)
                add(String(arr))
            }
        }
        return out
    }

    private func corrections(_ s: String,
                             exactScore: Double?,
                             limit: Int,
                             minMargin: Double,
                             allowDelete: Bool) -> [PinyinCandidate] {
        let n = s.count
        guard n >= 2, n <= 26 else { return [] }
        var found: [(score: Double, text: String)] = []
        for variant in editVariants(s, allowDelete: allowDelete) {
            if variant == s { continue }
            guard let score = parseOKAndScore(variant) else { continue }
            if let base = exactScore, score < base + minMargin { continue }
            found.append((score, variant))
        }
        found.sort { $0.score > $1.score }
        var out: [PinyinCandidate] = []
        var seenTexts = Set<String>()
        for item in found {
            let correctedCount = item.text.count
            guard let best = decodeExact(item.text)[correctedCount].first else { continue }
            guard seenTexts.insert(best.text).inserted else { continue }
            out.append(PinyinCandidate(text: best.text, matchedLength: n, kind: .correction))
            if out.count >= limit { break }
        }
        return out
    }

    // MARK: - 云端整句增强（Google Input Tools，自动缓存与失败冷却）

    private static let cloudSession: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 1.8
        config.timeoutIntervalForResource = 2.2
        config.waitsForConnectivity = false
        return URLSession(configuration: config)
    }()

    private let cloudCache: NSCache<NSString, NSArray> = {
        let cache = NSCache<NSString, NSArray>()
        cache.countLimit = 300
        return cache
    }()

    private var cloudCooldownUntil: Date?
    private let cloudStateLock = NSLock()

    /// 联网整句拼音增强（仅在开启「允许完全访问」时由键盘控制器调用）。
    func fetchCloudCandidates(for rawInput: String,
                              completion: @escaping ([PinyinCandidate]?) -> Void) {
        let input = normalize(rawInput)
        guard !input.isEmpty else {
            DispatchQueue.main.async { completion(nil) }
            return
        }

        if let cached = cloudCache.object(forKey: input as NSString) as? [PinyinCandidate] {
            DispatchQueue.main.async { completion(cached) }
            return
        }

        cloudStateLock.lock()
        let inCooldown = (cloudCooldownUntil.map { Date() < $0 }) ?? false
        cloudStateLock.unlock()
        if inCooldown {
            DispatchQueue.main.async { completion(nil) }
            return
        }

        var comps = URLComponents(string: "https://inputtools.google.com/request")
        comps?.queryItems = [
            URLQueryItem(name: "text", value: input),
            URLQueryItem(name: "itc", value: "zh-t-i0-pinyin"),
            URLQueryItem(name: "num", value: "10"),
            URLQueryItem(name: "cp", value: "0"),
            URLQueryItem(name: "cs", value: "1"),
            URLQueryItem(name: "ie", value: "utf-8"),
            URLQueryItem(name: "oe", value: "utf-8"),
        ]
        guard let url = comps?.url else {
            DispatchQueue.main.async { completion(nil) }
            return
        }

        var request = URLRequest(url: url)
        request.setValue("Mozilla/5.0", forHTTPHeaderField: "User-Agent")

        Self.cloudSession.dataTask(with: request) { [weak self] data, response, error in
            guard let self = self else { return }
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  (200..<300).contains(http.statusCode),
                  let data = data,
                  let parsed = Self.parseGoogleCandidates(data, inputLength: input.count),
                  !parsed.isEmpty else {
                self.cloudStateLock.lock()
                self.cloudCooldownUntil = Date().addingTimeInterval(60)
                self.cloudStateLock.unlock()
                DispatchQueue.main.async { completion(nil) }
                return
            }

            self.cloudStateLock.lock()
            self.cloudCooldownUntil = nil
            self.cloudStateLock.unlock()
            self.cloudCache.setObject(parsed as NSArray, forKey: input as NSString)
            DispatchQueue.main.async { completion(parsed) }
        }.resume()
    }

    private static func parseGoogleCandidates(_ data: Data, inputLength: Int) -> [PinyinCandidate]? {
        guard let root = try? JSONSerialization.jsonObject(with: data) as? [Any],
              root.count >= 2,
              (root[0] as? String) == "SUCCESS",
              let outer = root[1] as? [Any],
              let firstGroup = outer.first as? [Any],
              firstGroup.count >= 2,
              let words = firstGroup[1] as? [String] else {
            return nil
        }

        var matchedLengths: [Int] = []
        if firstGroup.count >= 4,
           let meta = firstGroup[3] as? [String: Any],
           let lens = meta["matched_length"] as? [Int] {
            matchedLengths = lens
        }

        var out: [PinyinCandidate] = []
        out.reserveCapacity(words.count)
        for (idx, word) in words.enumerated() where !word.isEmpty {
            let len = idx < matchedLengths.count ? min(max(1, matchedLengths[idx]), inputLength) : inputLength
            out.append(PinyinCandidate(text: word, matchedLength: len, kind: .cloud))
        }
        return out
    }

    // MARK: - 云端候选保守合并

    /// 把 Google Input Tools 的整句候选并入本地候选。
    /// 原则：
    /// - 本地精确候选（含补全 / 纠错）始终排在第一位，云端只做补充，不顶掉已正确解析的结果；
    /// - 云端候选必须完整覆盖全部拼音字母（matchedLength == 输入长度），
    ///   否则选择后会残留 / 吞掉用户正确输入的字母；
    /// - 按文本去重（而不是按「文本 + 长度」），避免同词重复占位。
    func mergeCloudCandidates(_ cloud: [PinyinCandidate],
                              with local: [PinyinCandidate],
                              input rawInput: String,
                              limit: Int = 120) -> [PinyinCandidate] {
        let n = normalize(rawInput).count
        guard n > 0 else { return local }
        var out: [PinyinCandidate] = []
        out.reserveCapacity(limit)
        var seen = Set<String>()
        func push(_ cand: PinyinCandidate, requireFullLength: Bool) {
            guard !cand.text.isEmpty, out.count < limit else { return }
            if requireFullLength, cand.matchedLength != n { return }
            guard seen.insert(cand.text).inserted else { return }
            out.append(cand)
        }
        let localFirst = local.first
        let localHasRealCandidate = localFirst.map { $0.kind != .raw } ?? false

        let cloudFull = cloud.filter { $0.matchedLength == n }.map {
            PinyinCandidate(text: $0.text, matchedLength: n, kind: .cloud)
        }

        if !localHasRealCandidate {
            // 本地只有原始拼音兜底时，优先展示云端整句
            for cand in cloudFull { push(cand, requireFullLength: true) }
            if let raw = local.last, raw.kind == .raw {
                if out.count >= limit { out.removeLast() }
                if seen.insert(raw.text).inserted { out.append(raw) }
            }
            for cand in local where cand.kind != .raw { push(cand, requireFullLength: false) }
        } else {
            if let first = localFirst { push(first, requireFullLength: false) }
            for cand in cloudFull { push(cand, requireFullLength: true) }
            for cand in local.dropFirst() { push(cand, requireFullLength: false) }
        }
        return out
    }

    // MARK: - 用户词频记忆

    /// 记录用户上屏的候选（input 为该候选实际消耗的拼音前缀）。
    func noteUserSelection(input: String, text: String) {
        let key = normalize(input)
        guard !key.isEmpty, !text.isEmpty, text != key else { return }
        userChoiceLock.lock()
        defer { userChoiceLock.unlock() }
        var store = loadUserChoicesLocked()
        var bucket = store[key] ?? [:]
        bucket[text, default: 0] += 1
        if bucket.count > 6 {
            let top = bucket.sorted { $0.value > $1.value }.prefix(6)
            bucket = Dictionary(uniqueKeysWithValues: top.map { ($0.key, $0.value) })
        }
        store[key] = bucket
        if store.count > 600 {
            if let weakest = store.min(by: { $0.value.values.reduce(0, +) < $1.value.values.reduce(0, +) })?.key {
                store.removeValue(forKey: weakest)
            }
        }
        userChoicesCache = store
        userChoiceDefaults.set(store, forKey: userChoiceDefaultsKey)
    }

    private func loadUserChoicesLocked() -> [String: [String: Int]] {
        if let cache = userChoicesCache { return cache }
        let loaded = (userChoiceDefaults.dictionary(forKey: userChoiceDefaultsKey) as? [String: [String: Int]]) ?? [:]
        userChoicesCache = loaded
        return loaded
    }

    private func userChoice(for key: String) -> String? {
        userChoiceLock.lock()
        defer { userChoiceLock.unlock() }
        let store = loadUserChoicesLocked()
        guard let bucket = store[key] else { return nil }
        return bucket.max { lhs, rhs in
            lhs.value != rhs.value ? lhs.value < rhs.value : lhs.key > rhs.key
        }?.key
    }

    private func applyUserChoice(s: String, to result: inout [PinyinCandidate]) {
        guard let preferred = userChoice(for: s) else { return }
        if let idx = result.firstIndex(where: { $0.text == preferred && $0.matchedLength == s.count }) {
            if result[idx].kind != .raw {
                let cand = result.remove(at: idx)
                result.insert(cand, at: 0)
            }
        } else if preferred != s {
            result.insert(PinyinCandidate(text: preferred, matchedLength: s.count, kind: .sentence), at: 0)
        }
    }

    /// 测试 / 重置用：清空用户词频记忆
    func resetUserChoices() {
        userChoiceLock.lock()
        userChoicesCache = [:]
        userChoiceDefaults.removeObject(forKey: userChoiceDefaultsKey)
        userChoiceLock.unlock()
    }

    // MARK: - 上下文语义联想推荐（提交词语后自动推荐高频下一词）

    func nextWordPredictions(after recentText: String, limit: Int = 8) -> [String] {
        let trimmed = recentText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return [] }

        var out: [String] = []
        var seen = Set<String>()
        func add(_ list: [String]?) {
            guard let list = list else { return }
            for w in list where seen.insert(w).inserted {
                out.append(w)
                if out.count >= limit { return }
            }
        }

        // 按后缀从长到短匹配（4字 -> 3字 -> 2字 -> 1字）
        for len in stride(from: min(4, trimmed.count), through: 1, by: -1) {
            let suffix = String(trimmed.suffix(len))
            add(Self.semanticNextMap[suffix])
            if out.count >= limit { break }
        }
        return out
    }

    private static let semanticNextMap: [String: [String]] = [
        "你好": ["吗", "请问", "在吗", "很高兴", "谢谢", "打扰一下"],
        "您好": ["请问", "麻烦", "谢谢", "可以", "帮我", "稍等"],
        "谢谢": ["你", "您的", "帮忙", "理解", "配合", "啦"],
        "感谢": ["您的", "支持", "理解", "回复", "帮忙"],
        "请问": ["一下", "这个", "怎么", "可以", "什么", "什么时候"],
        "麻烦": ["您", "帮我", "一下", "看下", "确认", "处理"],
        "不好意思": ["打扰了", "麻烦您", "刚才", "稍等", "请问"],
        "对不起": ["我", "刚才", "麻烦", "稍等"],
        "今天": ["天气", "晚上", "下午", "有空", "怎么", "可以"],
        "明天": ["见", "上午", "下午", "有空", "可以", "再说"],
        "现在": ["可以", "方便", "在", "已经", "需要", "马上"],
        "已经": ["收到", "完成", "修改", "处理", "发送", "提交"],
        "正在": ["处理", "查看", "路上", "忙", "确认"],
        "可以": ["帮我", "吗", "的", "直接", "修改", "发给我"],
        "需要": ["什么", "提供", "修改", "帮忙", "确认", "时间"],
        "希望": ["尽快", "可以", "能", "您", "一切顺利"],
        "尽快": ["处理", "回复", "修改", "解决", "安排", "完成"],
        "没有": ["问题", "收到", "关系", "时间", "办法"],
        "没问题": ["好的", "谢谢", "收到", "随时联系"],
        "好的": ["谢谢", "收到", "明白", "没问题", "马上"],
        "收到": ["谢谢", "好的", "马上处理", "明白"],
        "同意": ["关闭", "修改", "这个方案", "可以"],
        "关闭": ["账户", "一下", "功能", "窗口"],
        "修改": ["地址", "一下", "信息", "密码", "完成"],
        "更改": ["地址", "信息", "账户", "设置"],
        "账户": ["信息", "已经", "关闭", "安全", "状态"],
        "地址": ["信息", "已经", "怎么", "更新", "确认"],
        "回复": ["一下", "消息", "给您", "收到", "谢谢"],
        "联系": ["我", "我们", "客服", "方式", "您"],
        "帮我": ["看一下", "处理", "修改", "查一下", "翻译"],
        "怎么": ["办", "样", "操作", "修改", "回事", "说"],
        "什么": ["时候", "意思", "情况", "问题", "原因"],
        "为什么": ["会", "不能", "没有", "这样"],
        "我们": ["可以", "已经", "需要", "一起", "明天"],
        "你们": ["好", "可以", "什么时候", "有"],
        "他们": ["会", "已经", "说", "正在"],
        "这个": ["问题", "功能", "方案", "时候", "可以"],
        "那个": ["地方", "时候", "东西", "问题"],
        "如果": ["可以", "有", "需要", "方便", "没问题"],
        "因为": ["我", "这个", "现在", "时间"],
        "但是": ["我", "现在", "还是", "觉得"],
        "所以": ["我", "现在", "需要", "可以"],
        "我": ["想", "已经", "可以", "需要", "觉得", "希望", "在"],
        "你": ["好", "现在", "可以", "觉得", "有空吗", "看下"],
        "您": ["好", "的", "可以", "请", "看下"],
        "请": ["问", "稍等", "帮我", "确认", "提供", "查收"],
        "想": ["问一下", "了解一下", "确认", "知道", "去"],
        "在": ["吗", "哪里", "这里", "忙吗", "路上了"],
        "不": ["好意思", "用谢", "客气", "知道", "需要", "太清楚"],
        "很": ["好", "高兴", "抱歉", "感谢", "快", "方便"],
        "太": ["好了", "感谢了", "棒了", "麻烦您了"],
    ]

    // MARK: - 内部工具

    private func normalize(_ raw: String) -> String {
        String(raw.lowercased().filter { $0 >= "a" && $0 <= "z" })
    }
}
