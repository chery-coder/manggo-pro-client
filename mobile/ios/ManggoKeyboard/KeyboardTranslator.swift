import Foundation

/// 一次翻译的结果。`online == false` 表示走的是本地词表兜底。
struct KeyboardTranslation {
    let text: String
    let online: Bool
}

/// 键盘扩展用的多通道翻译客户端：
/// 1. 优先国内直连可用的有道移动版（短句 ~120ms）与 Bing Translator（中长句与特殊符号无损，自动缓存 token 并适配国内/海外域名）；
/// 2. 依次回退 Google Translate 与 MyMemory；单通道失败进入 60s 冷却，避免每次翻译白等坏通道超时；
/// 3. 所有网络通道都失败时才查本地词表兜底，绝不把原文冒充译文返回。
enum KeyboardTranslator {

    // MARK: - 常量

    private static let youdaoMobileEndpoint = URL(string: "https://m.youdao.com/translate")!
    private static let bingPageEndpoint = URL(string: "https://cn.bing.com/translator")!
    private static let googleEndpoint = URL(string: "https://translate.googleapis.com/translate_a/single")!
    private static let myMemoryEndpoint = "https://api.mymemory.translated.net/get"
    private static let mobileUserAgent =
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"

    private static let timeout: TimeInterval = 6
    private static let fallbackTimeout: TimeInterval = 5
    private static let cooldownDuration: TimeInterval = 60
    private static let youdaoMaxChars = 120
    private static let myMemoryMaxChars = 450
    /// 单次请求上限：兼容 Bing 1000 字限制与 Google 2000 字限制
    private static let chunkLimit = 900

    private struct BingCredentials {
        let host: String
        let ig: String
        let key: String
        let token: String
        let cookieHeader: String
        let expiresAt: Date
    }

    private static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = timeout
        config.timeoutIntervalForResource = 10
        config.httpMaximumConnectionsPerHost = 6
        config.waitsForConnectivity = false
        return URLSession(configuration: config)
    }()

    /// NSCache 在内存紧张时自动释放，适配 iOS 键盘扩展的严格内存上限。
    private static let cache: NSCache<NSString, NSString> = {
        let c = NSCache<NSString, NSString>()
        c.countLimit = 200
        return c
    }()
    private static let stateLock = NSLock()
    private static var channelCooldown: [String: Date] = [:]
    private static var cachedBingCreds: BingCredentials?

    // MARK: - 对外入口

    /// 异步翻译。`completion` 一定在主线程回调；全部失败时传 `nil`。
    static func translate(_ text: String, completion: @escaping (KeyboardTranslation?) -> Void) {
        let input = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !input.isEmpty else {
            DispatchQueue.main.async { completion(nil) }
            return
        }

        let source = hasCJK(input) ? "zh-CN" : "en"
        let target = hasCJK(input) ? "en" : "zh-CN"
        let cacheKey = "\(source)\u{0001}\(target)\u{0001}\(input)" as NSString
        if let hit = cache.object(forKey: cacheKey) {
            DispatchQueue.main.async {
                completion(KeyboardTranslation(text: hit as String, online: true))
            }
            return
        }

        requestAll(chunks: split(input), source: source, target: target) { online in
            DispatchQueue.main.async {
                if let onlineText = online {
                    if input.count <= 2048 {
                        cache.setObject(onlineText as NSString, forKey: cacheKey)
                    }
                    completion(KeyboardTranslation(text: onlineText, online: true))
                } else if let offline = offlineLookup(input) {
                    completion(KeyboardTranslation(text: offline, online: false))
                } else {
                    completion(nil)
                }
            }
        }
    }

    // MARK: - 通道调度与冷却

    private static func isCooled(_ channel: String) -> Bool {
        stateLock.lock()
        defer { stateLock.unlock() }
        guard let until = channelCooldown[channel] else { return false }
        return Date() < until
    }

    private static func markChannel(_ channel: String, ok: Bool) {
        stateLock.lock()
        defer { stateLock.unlock() }
        if ok {
            channelCooldown.removeValue(forKey: channel)
        } else {
            channelCooldown[channel] = Date().addingTimeInterval(cooldownDuration)
        }
    }

    private static func canUseYoudao(for text: String) -> Bool {
        guard text.count <= youdaoMaxChars else { return false }
        // 有道移动版服务端会先把 < > & " 转义成实体再参与翻译，含这些符号时交给 Bing/Google 处理
        for ch in text {
            if ch == "<" || ch == ">" || ch == "&" || ch == "\"" {
                return false
            }
        }
        return true
    }

    /// 并发请求各分块（最多 4 并发）并按原文顺序拼接；任何一块失败整体返回 nil。
    private static func requestAll(chunks: [String],
                                   source: String,
                                   target: String,
                                   completion: @escaping (String?) -> Void) {
        if chunks.count == 1 {
            requestChunkWithFallback(chunks[0], source: source, target: target) { part in
                let trimmed = part?.trimmingCharacters(in: .whitespacesAndNewlines)
                completion((trimmed?.isEmpty == false) ? trimmed : nil)
            }
            return
        }

        let group = DispatchGroup()
        let semaphore = DispatchSemaphore(value: 4)
        let lock = NSLock()
        var results = Array<String?>(repeating: nil, count: chunks.count)
        var anyFailed = false

        DispatchQueue.global(qos: .userInitiated).async {
            for (idx, chunk) in chunks.enumerated() {
                semaphore.wait()
                lock.lock()
                let aborted = anyFailed
                lock.unlock()
                if aborted {
                    semaphore.signal()
                    break
                }
                group.enter()
                requestChunkWithFallback(chunk, source: source, target: target) { part in
                    lock.lock()
                    if let part = part, !part.isEmpty {
                        results[idx] = part
                    } else {
                        anyFailed = true
                    }
                    lock.unlock()
                    semaphore.signal()
                    group.leave()
                }
            }
            group.notify(queue: .global(qos: .userInitiated)) {
                lock.lock()
                let failed = anyFailed || results.contains(where: { $0 == nil })
                let ordered = results.compactMap { $0 }
                lock.unlock()
                if failed {
                    completion(nil)
                    return
                }
                let joined = ordered.joined(separator: " ")
                    .trimmingCharacters(in: .whitespacesAndNewlines)
                completion(joined.isEmpty ? nil : joined)
            }
        }
    }

    private static func requestChunkWithFallback(_ text: String,
                                                 source: String,
                                                 target: String,
                                                 completion: @escaping (String?) -> Void) {
        var ordered: [String] = []
        if canUseYoudao(for: text) {
            ordered.append("youdao")
        }
        ordered.append("bing")
        ordered.append("google")
        if text.count <= myMemoryMaxChars {
            ordered.append("mymemory")
        }

        // 未冷却通道按默认优先级排前面，冷却中通道放到末尾兜底
        let healthy = ordered.filter { !isCooled($0) }
        let cooled = ordered.filter { isCooled($0) }
        let channels = healthy + cooled

        func tryAt(_ idx: Int) {
            guard idx < channels.count else {
                completion(nil)
                return
            }
            let ch = channels[idx]
            let done: (String?) -> Void = { part in
                let trimmed = part?.trimmingCharacters(in: .whitespacesAndNewlines)
                if let valid = trimmed, !valid.isEmpty, !isSourceEcho(source: text, result: valid, target: target) {
                    markChannel(ch, ok: true)
                    completion(valid)
                } else {
                    markChannel(ch, ok: false)
                    tryAt(idx + 1)
                }
            }
            switch ch {
            case "youdao":
                requestYoudaoMobile(text, source: source, target: target, completion: done)
            case "bing":
                requestBing(text, source: source, target: target, allowRefresh: true, completion: done)
            case "google":
                requestGoogle(text, source: source, target: target, completion: done)
            default:
                requestMyMemory(text, source: source, target: target, completion: done)
            }
        }
        tryAt(0)
    }

    // MARK: - 通道 1：有道移动版（国内直连 ~120ms，免 token）

    private static func requestYoudaoMobile(_ text: String,
                                            source: String,
                                            target: String,
                                            completion: @escaping (String?) -> Void) {
        var request = URLRequest(url: youdaoMobileEndpoint)
        request.httpMethod = "POST"
        request.timeoutInterval = fallbackTimeout
        request.setValue("application/x-www-form-urlencoded; charset=utf-8",
                         forHTTPHeaderField: "Content-Type")
        request.setValue(mobileUserAgent, forHTTPHeaderField: "User-Agent")
        request.setValue("https://m.youdao.com/translate", forHTTPHeaderField: "Referer")

        let direction: String
        if source == "zh-CN" && target == "en" {
            direction = "ZH_CN2EN"
        } else if source == "en" && target == "zh-CN" {
            direction = "EN2ZH_CN"
        } else {
            direction = "AUTO"
        }
        request.httpBody = "inputtext=\(percentEncode(text))&type=\(direction)".data(using: .utf8)

        session.dataTask(with: request) { data, response, error in
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  http.statusCode == 200,
                  let data = data,
                  let html = String(data: data, encoding: .utf8) else {
                completion(nil)
                return
            }
            completion(parseYoudaoMobile(html))
        }.resume()
    }

    private static func parseYoudaoMobile(_ html: String) -> String? {
        guard let ulRegex = try? NSRegularExpression(
            pattern: "<ul\\s+id=\"translateResult\"[^>]*>(.*?)</ul>",
            options: [.dotMatchesLineSeparators, .caseInsensitive]
        ) else { return nil }
        let fullRange = NSRange(html.startIndex..<html.endIndex, in: html)
        guard let ulMatch = ulRegex.firstMatch(in: html, range: fullRange),
              let innerRange = Range(ulMatch.range(at: 1), in: html) else {
            return nil
        }
        let inner = String(html[innerRange])

        guard let liRegex = try? NSRegularExpression(
            pattern: "<li[^>]*>(.*?)</li>",
            options: [.dotMatchesLineSeparators, .caseInsensitive]
        ) else { return nil }
        let innerNSRange = NSRange(inner.startIndex..<inner.endIndex, in: inner)
        let matches = liRegex.matches(in: inner, range: innerNSRange)
        guard !matches.isEmpty else { return nil }

        let tagRegex = try? NSRegularExpression(pattern: "<[^>]+>", options: [])
        var lines: [String] = []
        for match in matches {
            guard let itemRange = Range(match.range(at: 1), in: inner) else { continue }
            var piece = String(inner[itemRange])
            if let tagRegex = tagRegex {
                let pRange = NSRange(piece.startIndex..<piece.endIndex, in: piece)
                piece = tagRegex.stringByReplacingMatches(in: piece, range: pRange, withTemplate: "")
            }
            let decoded = decodeHTMLEntities(piece).trimmingCharacters(in: .whitespacesAndNewlines)
            if !decoded.isEmpty {
                lines.append(decoded)
            }
        }
        let joined = lines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
        return joined.isEmpty ? nil : joined
    }

    // MARK: - 通道 2：Bing Translator（国内 cn.bing.com 与海外自动适配，token 缓存 50 分钟）

    private static func loadBingCredentials(forceRefresh: Bool,
                                            completion: @escaping (BingCredentials?) -> Void) {
        if !forceRefresh {
            stateLock.lock()
            let existing = cachedBingCreds
            stateLock.unlock()
            if let creds = existing, Date() < creds.expiresAt {
                completion(creds)
                return
            }
        }

        var request = URLRequest(url: bingPageEndpoint)
        request.httpMethod = "GET"
        request.timeoutInterval = fallbackTimeout
        request.setValue(mobileUserAgent, forHTTPHeaderField: "User-Agent")

        session.dataTask(with: request) { data, response, error in
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  http.statusCode == 200,
                  let data = data,
                  let html = String(data: data, encoding: .utf8) else {
                completion(nil)
                return
            }

            guard let ig = firstCapture(pattern: "IG:\"([A-Za-z0-9]+)\"", in: html),
                  let abuse = captures(
                    pattern: "params_AbusePreventionHelper\\s*=\\s*\\[(\\d+),\"([^\"]+)\",(\\d+)\\]",
                    in: html
                  ),
                  abuse.count >= 3 else {
                completion(nil)
                return
            }

            let finalURL = http.url ?? bingPageEndpoint
            let host = finalURL.host ?? "cn.bing.com"
            let ttlMs = Double(abuse[2]) ?? 3_600_000
            let safeTtl = min(max(300, ttlMs / 1000.0 - 120), 3000)

            var headerFields: [String: String] = [:]
            for (k, v) in http.allHeaderFields {
                if let ks = k as? String, let vs = v as? String {
                    headerFields[ks] = vs
                }
            }
            let cookies = HTTPCookie.cookies(withResponseHeaderFields: headerFields, for: finalURL)
            let cookieHeader = cookies.map { "\($0.name)=\($0.value)" }.joined(separator: "; ")

            let creds = BingCredentials(
                host: host,
                ig: ig,
                key: abuse[0],
                token: abuse[1],
                cookieHeader: cookieHeader,
                expiresAt: Date().addingTimeInterval(safeTtl)
            )
            stateLock.lock()
            cachedBingCreds = creds
            stateLock.unlock()
            completion(creds)
        }.resume()
    }

    private static func requestBing(_ text: String,
                                    source: String,
                                    target: String,
                                    allowRefresh: Bool,
                                    completion: @escaping (String?) -> Void) {
        loadBingCredentials(forceRefresh: !allowRefresh) { creds in
            guard let creds = creds,
                  let url = URL(string: "https://\(creds.host)/ttranslatev3?isVertical=1&IG=\(creds.ig)&IID=translator.5028") else {
                completion(nil)
                return
            }

            let fromLang = source == "zh-CN" ? "zh-Hans" : source
            let toLang = target == "zh-CN" ? "zh-Hans" : target

            var request = URLRequest(url: url)
            request.httpMethod = "POST"
            request.timeoutInterval = timeout
            request.setValue("application/x-www-form-urlencoded; charset=utf-8",
                             forHTTPHeaderField: "Content-Type")
            request.setValue(mobileUserAgent, forHTTPHeaderField: "User-Agent")
            request.setValue("https://\(creds.host)/translator", forHTTPHeaderField: "Referer")
            request.setValue("https://\(creds.host)", forHTTPHeaderField: "Origin")
            if !creds.cookieHeader.isEmpty {
                request.setValue(creds.cookieHeader, forHTTPHeaderField: "Cookie")
            }

            let fields: [(String, String)] = [
                ("fromLang", fromLang),
                ("text", text),
                ("to", toLang),
                ("token", creds.token),
                ("key", creds.key),
                ("tryFetchingGenderDebiasedTranslations", "true"),
            ]
            request.httpBody = fields
                .map { "\($0.0)=\(percentEncode($0.1))" }
                .joined(separator: "&")
                .data(using: .utf8)

            session.dataTask(with: request) { data, response, error in
                if error == nil,
                   let http = response as? HTTPURLResponse,
                   http.statusCode == 200,
                   let data = data,
                   let parsed = parseBing(data) {
                    completion(parsed)
                    return
                }
                // 缓存的 token 过期或风控失效时刷新一次重试
                if allowRefresh {
                    stateLock.lock()
                    cachedBingCreds = nil
                    stateLock.unlock()
                    requestBing(text, source: source, target: target, allowRefresh: false, completion: completion)
                    return
                }
                completion(nil)
            }.resume()
        }
    }

    private static func parseBing(_ data: Data) -> String? {
        guard let root = try? JSONSerialization.jsonObject(with: data) as? [Any],
              let first = root.first as? [String: Any],
              let translations = first["translations"] as? [[String: Any]],
              let text = translations.first?["text"] as? String else {
            return nil
        }
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    // MARK: - 通道 3：Google Translate

    private static func requestGoogle(_ text: String,
                                      source: String,
                                      target: String,
                                      completion: @escaping (String?) -> Void) {
        var request = URLRequest(url: googleEndpoint)
        request.httpMethod = "POST"
        request.timeoutInterval = timeout
        request.setValue("application/x-www-form-urlencoded; charset=utf-8",
                         forHTTPHeaderField: "Content-Type")
        request.setValue(mobileUserAgent, forHTTPHeaderField: "User-Agent")

        let fields: [(String, String)] = [
            ("client", "gtx"),
            ("sl", source),
            ("tl", target),
            ("dt", "t"),
            ("q", text),
        ]
        request.httpBody = fields
            .map { "\($0.0)=\(percentEncode($0.1))" }
            .joined(separator: "&")
            .data(using: .utf8)

        session.dataTask(with: request) { data, response, error in
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  http.statusCode == 200,
                  let data = data else {
                completion(nil)
                return
            }
            completion(parseGoogle(data))
        }.resume()
    }

    // MARK: - 通道 4：MyMemory 兜底

    private static func requestMyMemory(_ text: String,
                                        source: String,
                                        target: String,
                                        completion: @escaping (String?) -> Void) {
        let q = percentEncode(text)
        let pair = percentEncode("\(source)|\(target)")
        guard let url = URL(string: "\(myMemoryEndpoint)?q=\(q)&langpair=\(pair)") else {
            completion(nil)
            return
        }
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = fallbackTimeout
        request.setValue(mobileUserAgent, forHTTPHeaderField: "User-Agent")

        session.dataTask(with: request) { data, response, error in
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  http.statusCode == 200,
                  let data = data,
                  let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let respData = root["responseData"] as? [String: Any],
                  let raw = respData["translatedText"] as? String else {
                completion(nil)
                return
            }
            let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            let upper = trimmed.uppercased()
            guard !trimmed.isEmpty,
                  !upper.hasPrefix("MYMEMORY"),
                  !upper.contains("QUERY LENGTH LIMIT") else {
                completion(nil)
                return
            }
            completion(trimmed)
        }.resume()
    }

    // MARK: - 解析与工具函数

    private static func percentEncode(_ value: String) -> String {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        return value.addingPercentEncoding(withAllowedCharacters: allowed) ?? value
    }

    /// 响应形如 `[[["译文","原文",null,...]],null,"en",...]`，长句分多段需拼接
    private static func parseGoogle(_ data: Data) -> String? {
        guard let root = try? JSONSerialization.jsonObject(with: data),
              let top = root as? [Any],
              let segments = top.first as? [Any] else {
            return nil
        }

        var output = ""
        for segment in segments {
            guard let parts = segment as? [Any],
                  let piece = parts.first as? String else { continue }
            output += piece
        }
        let trimmed = output.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    private static func firstCapture(pattern: String, in text: String) -> String? {
        captures(pattern: pattern, in: text)?.first
    }

    private static func captures(pattern: String, in text: String) -> [String]? {
        guard let regex = try? NSRegularExpression(pattern: pattern, options: []) else {
            return nil
        }
        let range = NSRange(text.startIndex..<text.endIndex, in: text)
        guard let match = regex.firstMatch(in: text, range: range),
              match.numberOfRanges > 1 else {
            return nil
        }
        var out: [String] = []
        for idx in 1..<match.numberOfRanges {
            guard let r = Range(match.range(at: idx), in: text) else { return nil }
            out.append(String(text[r]))
        }
        return out
    }

    private static func decodeHTMLEntities(_ text: String) -> String {
        var s = text
            .replacingOccurrences(of: "&amp;", with: "&")
            .replacingOccurrences(of: "&lt;", with: "<")
            .replacingOccurrences(of: "&gt;", with: ">")
            .replacingOccurrences(of: "&quot;", with: "\"")
            .replacingOccurrences(of: "&#39;", with: "'")
            .replacingOccurrences(of: "&apos;", with: "'")
            .replacingOccurrences(of: "&nbsp;", with: " ")

        guard let numRegex = try? NSRegularExpression(pattern: "&#(x?[0-9A-Fa-f]+);", options: []) else {
            return s
        }
        let nsRange = NSRange(s.startIndex..<s.endIndex, in: s)
        let matches = numRegex.matches(in: s, range: nsRange)
        for match in matches.reversed() {
            guard let fullRange = Range(match.range, in: s),
                  let codeRange = Range(match.range(at: 1), in: s) else { continue }
            let token = String(s[codeRange])
            let value: UInt32?
            if token.hasPrefix("x") || token.hasPrefix("X") {
                value = UInt32(token.dropFirst(), radix: 16)
            } else {
                value = UInt32(token, radix: 10)
            }
            if let v = value, let scalar = UnicodeScalar(v) {
                s.replaceSubrange(fullRange, with: String(Character(scalar)))
            }
        }
        return s
    }

    /// 拦截原文回显（例如通道直接把未翻译的原文原样返回）
    private static func isSourceEcho(source: String, result: String, target: String) -> Bool {
        let sCompact = source.components(separatedBy: .whitespacesAndNewlines).joined()
        let rCompact = result.components(separatedBy: .whitespacesAndNewlines).joined()
        guard !sCompact.isEmpty, !rCompact.isEmpty else { return false }
        if sCompact.caseInsensitiveCompare(rCompact) == .orderedSame {
            // 中文译英文却原样吐回中文，或英文译中文却原样吐回纯拉丁长词，均视为未翻译
            if target == "en" && hasCJK(rCompact) { return true }
            if target == "zh-CN" && !hasCJK(rCompact) && sCompact.count >= 2 { return true }
        }
        return false
    }

    // MARK: - 分块

    /// 只在超长时才按句末标点切分，再超长就硬切
    private static func split(_ text: String) -> [String] {
        guard text.count > chunkLimit else { return [text] }

        var pieces: [String] = []
        var buffer = ""
        for ch in text {
            buffer.append(ch)
            if "。！？.!?\n".contains(ch) && buffer.count >= chunkLimit / 3 {
                pieces.append(buffer)
                buffer = ""
            }
        }
        if !buffer.isEmpty { pieces.append(buffer) }

        var result: [String] = []
        for piece in pieces {
            if piece.count <= chunkLimit {
                result.append(piece)
            } else {
                var start = piece.startIndex
                while start < piece.endIndex {
                    let end = piece.index(start, offsetBy: chunkLimit, limitedBy: piece.endIndex)
                        ?? piece.endIndex
                    result.append(String(piece[start..<end]))
                    start = end
                }
            }
        }
        return result.isEmpty ? [text] : result
    }

    // MARK: - 离线词表（与 DemoTranslator.kt 一致）

    private static let zhToEn: [String: String] = [
        "你好": "Hello",
        "你好，世界": "Hello, world",
        "你好世界": "Hello world",
        "早上好": "Good morning",
        "晚安": "Good night",
        "谢谢": "Thank you",
        "谢谢你的帮助": "Thank you for your help",
        "今天天气真好": "The weather is nice today",
        "请帮我翻译这段": "Please translate this for me",
        "我们几点见面": "What time shall we meet",
        "多少钱": "How much is it?",
        "我不明白": "I don't understand",
        "再见": "Goodbye",
        "好久不见": "Long time no see",
    ]

    private static let enToZh: [String: String] = {
        var map: [String: String] = [:]
        for (zh, en) in zhToEn {
            map[normalize(en)] = zh
        }
        return map
    }()

    private static func normalize(_ input: String) -> String {
        var text = input.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        while let last = text.last, ".,!?".contains(last) {
            text.removeLast()
        }
        return text
    }

    private static func offlineLookup(_ text: String) -> String? {
        if hasCJK(text) {
            if let hit = zhToEn[text] { return hit }
            return zhToEn[text.replacingOccurrences(of: "，", with: ",")]
        }
        return enToZh[normalize(text)]
    }

    private static func hasCJK(_ text: String) -> Bool {
        for scalar in text.unicodeScalars {
            let value = scalar.value
            if (0x4E00...0x9FFF).contains(value) || (0x3400...0x4DBF).contains(value) {
                return true
            }
        }
        return false
    }
}
