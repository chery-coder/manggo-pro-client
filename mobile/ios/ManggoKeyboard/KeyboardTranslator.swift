import Foundation

/// 一次翻译的结果。`online == false` 表示走的是本地词表兜底。
struct KeyboardTranslation {
    let text: String
    let online: Bool
}

/// 键盘扩展用的翻译客户端，与 Android 的 `RemoteTranslator` 完全对齐：
/// 同一个翻译接口、同样的源/目标语言判定、同样的分块拼接、同样的离线兜底顺序。
///
/// 关键顺序：**先请求网络，失败才查词表**。反过来会把「没网」误报成「这个词没收录」。
enum KeyboardTranslator {

    // MARK: - 常量

    private static let googleEndpoint = URL(string: "https://translate.googleapis.com/translate_a/single")!
    private static let myMemoryEndpoint = "https://api.mymemory.translated.net/get"
    private static let timeout: TimeInterval = 5
    private static let fallbackTimeout: TimeInterval = 4
    private static let cooldownDuration: TimeInterval = 60
    private static let myMemoryMaxChars = 450
    /// 单次请求上限，超长按句切分
    private static let chunkLimit = 1800

    private static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = timeout
        config.timeoutIntervalForResource = timeout + 2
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

    // MARK: - 网络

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
        var channels = ["google"]
        if text.count <= myMemoryMaxChars {
            channels.append("mymemory")
        }
        channels.sort { (isCooled($0) ? 1 : 0) < (isCooled($1) ? 1 : 0) }

        func tryAt(_ idx: Int) {
            guard idx < channels.count else {
                completion(nil)
                return
            }
            let ch = channels[idx]
            let done: (String?) -> Void = { part in
                if let part = part, !part.isEmpty {
                    markChannel(ch, ok: true)
                    completion(part)
                } else {
                    markChannel(ch, ok: false)
                    tryAt(idx + 1)
                }
            }
            if ch == "google" {
                requestGoogle(text, source: source, target: target, completion: done)
            } else {
                requestMyMemory(text, source: source, target: target, completion: done)
            }
        }
        tryAt(0)
    }

    private static func requestGoogle(_ text: String,
                                      source: String,
                                      target: String,
                                      completion: @escaping (String?) -> Void) {
        var request = URLRequest(url: googleEndpoint)
        request.httpMethod = "POST"
        request.timeoutInterval = timeout
        request.setValue("application/x-www-form-urlencoded; charset=utf-8",
                         forHTTPHeaderField: "Content-Type")
        request.setValue("ManggoPro/1.0 (iOS Keyboard)", forHTTPHeaderField: "User-Agent")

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
        request.setValue("ManggoPro/1.0 (iOS Keyboard)", forHTTPHeaderField: "User-Agent")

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
