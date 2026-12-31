import Foundation

/// 一次翻译的结果。`online == false` 表示走的是本地词表兜底。
struct KeyboardTranslation {
    let text: String
    let online: Bool
}

/// 键盘扩展用的高速多通道翻译客户端：
/// 1. 键盘弹出时预热国内直连通道连接并缓存 Bing token，消除首次 DNS/TLS 与 437KB 页面冷启动；
/// 2. 采用 EWMA 延迟自适应排序 + 0.55s 宽限窗口并发竞速（有道移动版 / Bing / Google GTX / Google clients5 / MyMemory），
///    快通道毫秒级单发直出，首通道卡顿时立即并发竞速，最快有效结果胜出并取消慢请求；
/// 3. 单通道失败进入 60s 冷却，所有网络通道均不可用时回退本地离线词表，绝不把原文冒充译文返回。
enum KeyboardTranslator {

    // MARK: - 常量

    private static let youdaoMobileEndpoint = URL(string: "https://m.youdao.com/translate")!
    private static let bingPageEndpoint = URL(string: "https://cn.bing.com/translator")!
    private static let googleEndpoint = "https://translate.googleapis.com/translate_a/single"
    private static let googleClients5Endpoint = "https://clients5.google.com/translate_a/t"
    private static let myMemoryEndpoint = "https://api.mymemory.translated.net/get"
    private static let mobileUserAgent =
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"

    private static let youdaoTimeout: TimeInterval = 2.8
    private static let bingTimeout: TimeInterval = 3.5
    private static let googleTimeout: TimeInterval = 3.5
    private static let myMemoryTimeout: TimeInterval = 3.0
    /// 主通道独占宽限窗口：正常热连接 120~400ms 返回，只发 1 个请求；超时未回立刻拉起备选并发竞速。
    private static let primaryGraceWindow: TimeInterval = 0.55
    private static let cooldownDuration: TimeInterval = 60
    private static let warmUpMinInterval: TimeInterval = 20
    private static let youdaoMaxChars = 300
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
        config.timeoutIntervalForRequest = 4.0
        config.timeoutIntervalForResource = 6.5
        config.httpMaximumConnectionsPerHost = 6
        config.waitsForConnectivity = false
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.httpAdditionalHeaders = [
            "Connection": "keep-alive",
            "Accept-Encoding": "gzip, deflate",
        ]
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
    private static var channelLatency: [String: TimeInterval] = [:]
    private static var cachedBingCreds: BingCredentials?
    private static var lastWarmUpAt: Date = .distantPast
    private static var bingCredFetchInFlight = false
    private static var bingCredWaiters: [(BingCredentials?) -> Void] = []

    // MARK: - 预热与保活

    /// 键盘显示时在后台预热有道连接与 Bing 凭据，大幅降低三连空格 / 剪贴板首句翻译延迟。
    static func warmUp(force: Bool = false) {
        let now = Date()
        stateLock.lock()
        let shouldRun = force || now.timeIntervalSince(lastWarmUpAt) >= warmUpMinInterval
        if shouldRun {
            lastWarmUpAt = now
        }
        stateLock.unlock()
        guard shouldRun else { return }

        // 1. 预热有道移动版 Keep-Alive TCP/TLS 连接（极小 HEAD/GET，不计入延迟统计）
        var ydReq = URLRequest(url: youdaoMobileEndpoint)
        ydReq.httpMethod = "HEAD"
        ydReq.timeoutInterval = 2.5
        ydReq.setValue(mobileUserAgent, forHTTPHeaderField: "User-Agent")
        session.dataTask(with: ydReq) { _, _, _ in }.resume()

        // 2. 预取 Bing token（避免长句或含特殊字符时临时下载 437KB 页面）
        loadBingCredentials(forceRefresh: false) { _ in }
    }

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

    // MARK: - 通道调度、延迟学习与并发竞速

    private static func isCooled(_ channel: String) -> Bool {
        stateLock.lock()
        defer { stateLock.unlock() }
        guard let until = channelCooldown[channel] else { return false }
        return Date() < until
    }

    private static func markChannel(_ channel: String, ok: Bool, elapsed: TimeInterval? = nil) {
        stateLock.lock()
        defer { stateLock.unlock() }
        if ok {
            channelCooldown.removeValue(forKey: channel)
            if let elapsed = elapsed {
                if let prev = channelLatency[channel] {
                    channelLatency[channel] = prev * 0.65 + elapsed * 0.35
                } else {
                    channelLatency[channel] = elapsed
                }
            }
        } else {
            channelCooldown[channel] = Date().addingTimeInterval(cooldownDuration)
        }
    }

    private static func orderedChannels(for text: String) -> [String] {
        var base: [String] = []
        if canUseYoudao(for: text) {
            base.append("youdao")
        }
        base.append("bing")
        base.append("google")
        if text.count <= 600 {
            base.append("clients5")
        }
        if text.count <= myMemoryMaxChars {
            base.append("mymemory")
        }

        let now = Date()
        stateLock.lock()
        var healthy: [(hasSample: Bool, latency: TimeInterval, priority: Int, name: String)] = []
        var cooled: [(until: Date, priority: Int, name: String)] = []
        for (idx, name) in base.enumerated() {
            if let until = channelCooldown[name], until > now {
                cooled.append((until, idx, name))
            } else {
                let lat = channelLatency[name]
                healthy.append((lat != nil, lat ?? 0, idx, name))
            }
        }
        stateLock.unlock()

        healthy.sort { lhs, rhs in
            if lhs.hasSample != rhs.hasSample {
                return lhs.hasSample && !rhs.hasSample
            }
            if lhs.hasSample && abs(lhs.latency - rhs.latency) > 0.08 {
                return lhs.latency < rhs.latency
            }
            return lhs.priority < rhs.priority
        }
        cooled.sort { lhs, rhs in
            lhs.until != rhs.until ? lhs.until < rhs.until : lhs.priority < rhs.priority
        }
        return healthy.map(\.name) + cooled.map(\.name)
    }

    private static func canUseYoudao(for text: String) -> Bool {
        guard text.count <= youdaoMaxChars else { return false }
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
            requestChunkRaced(chunks[0], source: source, target: target) { part in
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
                requestChunkRaced(chunk, source: source, target: target) { part in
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

    /// 智能并发竞速：先发首选最快通道；若在 0.55s 内未返回或提前失败，立即拉起后续通道并发竞速，最快有效结果胜出。
    private static func requestChunkRaced(_ text: String,
                                          source: String,
                                          target: String,
                                          completion: @escaping (String?) -> Void) {
        let channels = orderedChannels(for: text)
        guard !channels.isEmpty else {
            completion(nil)
            return
        }

        let lock = NSLock()
        var finished = false
        var launchedCount = 0
        var completedCount = 0
        var activeTasks: [URLSessionTask] = []
        var backupsLaunched = false
        var graceWorkItem: DispatchWorkItem?

        func finish(with value: String?) {
            lock.lock()
            if finished {
                lock.unlock()
                return
            }
            finished = true
            let tasksToCancel = activeTasks
            activeTasks.removeAll()
            let pendingGrace = graceWorkItem
            graceWorkItem = nil
            lock.unlock()

            pendingGrace?.cancel()
            for task in tasksToCancel {
                task.cancel()
            }
            completion(value)
        }

        func launchChannel(_ ch: String) {
            lock.lock()
            if finished {
                lock.unlock()
                return
            }
            launchedCount += 1
            lock.unlock()

            let startTime = Date()
            let task = invokeChannel(ch, text: text, source: source, target: target) { part in
                let trimmed = part?.trimmingCharacters(in: .whitespacesAndNewlines)
                let isValid = trimmed.map { !$0.isEmpty && !isSourceEcho(source: text, result: $0, target: target) } ?? false
                if isValid, let valid = trimmed {
                    markChannel(ch, ok: true, elapsed: Date().timeIntervalSince(startTime))
                    finish(with: valid)
                    return
                }

                markChannel(ch, ok: false)

                lock.lock()
                completedCount += 1
                let alreadyFinished = finished
                let shouldLaunchBackupsNow = !alreadyFinished && !backupsLaunched && channels.count > 1
                let allDone = !alreadyFinished && backupsLaunched && completedCount >= launchedCount
                lock.unlock()

                if shouldLaunchBackupsNow {
                    launchBackups()
                } else if allDone {
                    finish(with: nil)
                }
            }

            if let task = task {
                lock.lock()
                if finished {
                    lock.unlock()
                    task.cancel()
                } else {
                    activeTasks.append(task)
                    lock.unlock()
                }
            }
        }

        func launchBackups() {
            lock.lock()
            if finished || backupsLaunched {
                lock.unlock()
                return
            }
            backupsLaunched = true
            let pendingGrace = graceWorkItem
            graceWorkItem = nil
            lock.unlock()

            pendingGrace?.cancel()
            let backups = Array(channels.dropFirst().prefix(3))
            if backups.isEmpty {
                lock.lock()
                let done = completedCount >= launchedCount
                lock.unlock()
                if done {
                    finish(with: nil)
                }
                return
            }
            for ch in backups {
                launchChannel(ch)
            }
        }

        // 先发最优主通道
        launchChannel(channels[0])

        // 0.55s 内主通道未回包，立即拉起备选通道并发竞速
        if channels.count > 1 {
            let work = DispatchWorkItem {
                launchBackups()
            }
            lock.lock()
            if !finished {
                graceWorkItem = work
                lock.unlock()
                DispatchQueue.global(qos: .userInitiated).asyncAfter(
                    deadline: .now() + primaryGraceWindow,
                    execute: work
                )
            } else {
                lock.unlock()
            }
        }
    }

    @discardableResult
    private static func invokeChannel(_ channel: String,
                                      text: String,
                                      source: String,
                                      target: String,
                                      completion: @escaping (String?) -> Void) -> URLSessionTask? {
        switch channel {
        case "youdao":
            return requestYoudaoMobile(text, source: source, target: target, completion: completion)
        case "bing":
            requestBing(text, source: source, target: target, allowRefresh: true, completion: completion)
            return nil
        case "google":
            return requestGoogle(text, source: source, target: target, completion: completion)
        case "clients5":
            return requestGoogleClients5(text, source: source, target: target, completion: completion)
        default:
            return requestMyMemory(text, source: source, target: target, completion: completion)
        }
    }

    // MARK: - 通道 1：有道移动版（国内直连 ~130ms，免 token）

    private static func requestYoudaoMobile(_ text: String,
                                            source: String,
                                            target: String,
                                            completion: @escaping (String?) -> Void) -> URLSessionTask {
        var request = URLRequest(url: youdaoMobileEndpoint)
        request.httpMethod = "POST"
        request.timeoutInterval = youdaoTimeout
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

        let task = session.dataTask(with: request) { data, response, error in
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  http.statusCode == 200,
                  let data = data,
                  let html = String(data: data, encoding: .utf8) else {
                completion(nil)
                return
            }
            completion(parseYoudaoMobile(html))
        }
        task.resume()
        return task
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

    // MARK: - 通道 2：Bing Translator（国内 cn.bing.com 与海外自动适配，凭据去重并发拉取并缓存 50 分钟）

    private static func loadBingCredentials(forceRefresh: Bool,
                                            completion: @escaping (BingCredentials?) -> Void) {
        stateLock.lock()
        if !forceRefresh, let creds = cachedBingCreds, Date() < creds.expiresAt {
            stateLock.unlock()
            completion(creds)
            return
        }
        bingCredWaiters.append(completion)
        if bingCredFetchInFlight {
            stateLock.unlock()
            return
        }
        bingCredFetchInFlight = true
        stateLock.unlock()

        func resolveWaiters(_ creds: BingCredentials?) {
            stateLock.lock()
            if let creds = creds {
                cachedBingCreds = creds
            }
            let waiters = bingCredWaiters
            bingCredWaiters.removeAll()
            bingCredFetchInFlight = false
            stateLock.unlock()
            for cb in waiters {
                cb(creds)
            }
        }

        var request = URLRequest(url: bingPageEndpoint)
        request.httpMethod = "GET"
        request.timeoutInterval = bingTimeout
        request.setValue(mobileUserAgent, forHTTPHeaderField: "User-Agent")

        session.dataTask(with: request) { data, response, error in
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  http.statusCode == 200,
                  let data = data,
                  let html = String(data: data, encoding: .utf8) else {
                resolveWaiters(nil)
                return
            }

            guard let ig = firstCapture(pattern: "IG:\"([A-Za-z0-9]+)\"", in: html),
                  let abuse = captures(
                    pattern: "params_AbusePreventionHelper\\s*=\\s*\\[(\\d+),\"([^\"]+)\",(\\d+)\\]",
                    in: html
                  ),
                  abuse.count >= 3 else {
                resolveWaiters(nil)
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
            resolveWaiters(creds)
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
            request.timeoutInterval = bingTimeout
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

    // MARK: - 通道 3：Google Translate GTX（短句 GET 走热连接，长句 POST）

    private static func requestGoogle(_ text: String,
                                      source: String,
                                      target: String,
                                      completion: @escaping (String?) -> Void) -> URLSessionTask? {
        let fields: [(String, String)] = [
            ("client", "gtx"),
            ("sl", source),
            ("tl", target),
            ("dt", "t"),
            ("q", text),
        ]
        let queryString = fields.map { "\($0.0)=\(percentEncode($0.1))" }.joined(separator: "&")

        var request: URLRequest
        if text.count <= 500, let getURL = URL(string: "\(googleEndpoint)?\(queryString)") {
            request = URLRequest(url: getURL)
            request.httpMethod = "GET"
        } else if let postURL = URL(string: googleEndpoint) {
            request = URLRequest(url: postURL)
            request.httpMethod = "POST"
            request.setValue("application/x-www-form-urlencoded; charset=utf-8",
                             forHTTPHeaderField: "Content-Type")
            request.httpBody = queryString.data(using: .utf8)
        } else {
            completion(nil)
            return nil
        }
        request.timeoutInterval = googleTimeout
        request.setValue(mobileUserAgent, forHTTPHeaderField: "User-Agent")

        let task = session.dataTask(with: request) { data, response, error in
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  http.statusCode == 200,
                  let data = data else {
                completion(nil)
                return
            }
            completion(parseGoogle(data))
        }
        task.resume()
        return task
    }

    // MARK: - 通道 4：Google clients5 轻量接口（独立入口与更小响应包）

    private static func requestGoogleClients5(_ text: String,
                                              source: String,
                                              target: String,
                                              completion: @escaping (String?) -> Void) -> URLSessionTask? {
        let q = percentEncode(text)
        guard let url = URL(string: "\(googleClients5Endpoint)?client=dict-chrome-ex&sl=\(source)&tl=\(target)&q=\(q)") else {
            completion(nil)
            return nil
        }
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = googleTimeout
        request.setValue(mobileUserAgent, forHTTPHeaderField: "User-Agent")

        let task = session.dataTask(with: request) { data, response, error in
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  http.statusCode == 200,
                  let data = data else {
                completion(nil)
                return
            }
            completion(parseGoogleClients5(data))
        }
        task.resume()
        return task
    }

    private static func parseGoogleClients5(_ data: Data) -> String? {
        guard let root = try? JSONSerialization.jsonObject(with: data) as? [Any],
              !root.isEmpty else {
            return nil
        }
        if let strings = root as? [String] {
            let joined = strings.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            return joined.isEmpty ? nil : joined
        }
        var pieces: [String] = []
        for item in root {
            if let pair = item as? [Any], let first = pair.first as? String, !first.isEmpty {
                pieces.append(first)
            }
        }
        let joined = pieces.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
        return joined.isEmpty ? nil : joined
    }

    // MARK: - 通道 5：MyMemory 兜底

    private static func requestMyMemory(_ text: String,
                                        source: String,
                                        target: String,
                                        completion: @escaping (String?) -> Void) -> URLSessionTask? {
        let q = percentEncode(text)
        let pair = percentEncode("\(source)|\(target)")
        guard let url = URL(string: "\(myMemoryEndpoint)?q=\(q)&langpair=\(pair)") else {
            completion(nil)
            return nil
        }
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = myMemoryTimeout
        request.setValue(mobileUserAgent, forHTTPHeaderField: "User-Agent")

        let task = session.dataTask(with: request) { data, response, error in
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
        }
        task.resume()
        return task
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
