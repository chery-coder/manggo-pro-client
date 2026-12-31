import AVFoundation
import AVKit
import CoreMedia
import CoreVideo
import UIKit

/// 基于 Apple 画中画（AVPictureInPictureController + AVSampleBufferDisplayLayer）
/// 实现的 iOS 全局悬浮翻译小窗（类似直播小窗口）。
///
/// 工作方式：
/// - 将最新翻译状态实时绘制为 720×360 直播流帧送入 `AVSampleBufferDisplayLayer`，
///   iOS 将其以系统级画中画窗口悬浮在任意 App（微信/Safari/PDF 等）上方；
/// - 监听 `UIPasteboard.general.changeCount` + `hasStrings`（不触发 iOS 16+ 粘贴弹窗），
///   检测到剪贴板有新内容时在小窗内提示「检测到新复制 · 点 ▶ 翻译」（或自动模式直接翻译）；
/// - 点画中画播放键 `▶` 即原地读取剪贴板并翻译、刷新小窗内容；若被 iOS 16+ 后台粘贴限制拦截，
///   小窗内会给出明确提示（可在系统设置 → Manggo Pro → 从其他 App 粘贴 选「允许」，或点展开回 App 翻译）。
final class FloatingPipTranslator: NSObject {

    private final class SampleBufferHostView: UIView {
        override class var layerClass: AnyClass {
            AVSampleBufferDisplayLayer.self
        }

        var displayLayer: AVSampleBufferDisplayLayer {
            // swiftlint:disable:next force_cast
            layer as! AVSampleBufferDisplayLayer
        }
    }

    var onStateChanged: ((Bool) -> Void)?
    var onTranslated: ((String, String, String, String) -> Void)?

    private var hostView: SampleBufferHostView?
    private var pipController: AVPictureInPictureController?
    private var possibleObservation: NSKeyValueObservation?
    private var pollTimer: Timer?
    private var pasteboardObserver: NSObjectProtocol?
    private var silentKeepAlivePlayer: AVAudioPlayer?

    private var isDark = true
    private var autoTranslate = false
    private var lastSeenChangeCount = UIPasteboard.general.changeCount
    private var currentTitle = "Manggo 悬浮翻译"
    private var currentSubtitle = "复制任意文本后，点小窗 ▶ 翻译"
    private var currentBody = "已开启全局悬浮小窗，可切到其他 App 使用"
    private var currentPages: [String] = []
    private var currentPageIndex = 0
    private var currentFontSize: CGFloat = 24
    private var translateSeq = 0
    private var startAttemptId = 0
    private var isHostWarm = false
    private var pendingStartCompletion: (([String: Any]) -> Void)?
    private var startTimeoutWorkItem: DispatchWorkItem?
    private var startRetryWorkItem: DispatchWorkItem?

    private static let netSession: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 6
        config.timeoutIntervalForResource = 8
        return URLSession(configuration: config)
    }()

    var isSupported: Bool {
        AVPictureInPictureController.isPictureInPictureSupported()
    }

    var isActive: Bool {
        pipController?.isPictureInPictureActive ?? false
    }

    // MARK: - 启停控制

    func start(isDark: Bool,
               autoTranslate: Bool,
               completion: @escaping ([String: Any]) -> Void) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.isDark = isDark
            self.autoTranslate = autoTranslate

            guard self.isSupported else {
                completion([
                    "ok": false,
                    "error": "当前设备不支持画中画悬浮窗",
                ])
                return
            }

            if self.isActive {
                self.renderCurrentFrame()
                completion(["ok": true, "active": true])
                return
            }

            // 取消上一次未完成的启动尝试
            self.cancelPendingStart(notifyError: nil)

            do {
                let session = AVAudioSession.sharedInstance()
                try session.setCategory(.playback, mode: .moviePlayback, options: [.mixWithOthers])
                try session.setActive(true)
            } catch {
                completion([
                    "ok": false,
                    "error": "无法激活画中画音频会话：\(error.localizedDescription)",
                ])
                return
            }

            // 先启动静音保活播放，让 iOS Pegasus 明确识别当前存在活跃播放会话
            self.startSilentKeepAlive()

            let wasWarm = self.setupControllerIfNeeded()
            self.lastSeenChangeCount = UIPasteboard.general.changeCount
            self.currentTitle = "Manggo 悬浮翻译"
            self.currentSubtitle = autoTranslate ? "自动模式：复制后自动翻译" : "询问模式：复制后点小窗 ▶ 翻译"
            self.setBodyText("切到微信、Safari 等任意 App 复制文本即可使用")
            self.renderCurrentFrame()

            guard let pip = self.pipController else {
                self.stopSilentKeepAlive()
                completion([
                    "ok": false,
                    "error": "画中画控制器初始化失败",
                ])
                return
            }

            self.startAttemptId += 1
            let attemptId = self.startAttemptId
            self.pendingStartCompletion = completion

            // 2.8 秒真实启动超时兜底：只有收到 DidStartPictureInPicture 才算成功
            let timeoutItem = DispatchWorkItem { [weak self] in
                guard let self = self, self.startAttemptId == attemptId else { return }
                guard let cb = self.pendingStartCompletion else { return }
                if self.isActive {
                    self.pendingStartCompletion = nil
                    cb(["ok": true, "active": true])
                    return
                }
                self.pendingStartCompletion = nil
                self.possibleObservation?.invalidate()
                self.possibleObservation = nil
                self.startRetryWorkItem?.cancel()
                self.startRetryWorkItem = nil
                self.stopMonitoringClipboard()
                self.cleanupHost()
                self.onStateChanged?(false)
                cb([
                    "ok": false,
                    "error": "系统未弹出画中画，请检查「设置 → 通用 → 画中画」已开启后重试",
                ])
            }
            self.startTimeoutWorkItem = timeoutItem
            DispatchQueue.main.asyncAfter(deadline: .now() + 2.8, execute: timeoutItem)

            let triggerPipStart: () -> Void = { [weak self] in
                guard let self = self,
                      self.startAttemptId == attemptId,
                      self.pendingStartCompletion != nil,
                      let ctrl = self.pipController else { return }
                if ctrl.isPictureInPictureActive {
                    self.resolvePendingStartSuccess()
                    return
                }
                // 再送一帧新鲜画面，确保 AVSampleBufferDisplayLayer 已提交到渲染管线
                self.renderCurrentFrame()
                ctrl.startPictureInPicture()

                // 0.55 秒后若系统尚未真正进入画中画，自动补发一次重试
                self.startRetryWorkItem?.cancel()
                let retryItem = DispatchWorkItem { [weak self] in
                    guard let self = self,
                          self.startAttemptId == attemptId,
                          self.pendingStartCompletion != nil,
                          let retryCtrl = self.pipController,
                          !retryCtrl.isPictureInPictureActive else { return }
                    self.renderCurrentFrame()
                    retryCtrl.startPictureInPicture()
                }
                self.startRetryWorkItem = retryItem
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.55, execute: retryItem)
            }

            // 冷启动宿主层时先给渲染管线 0.16s 预热提交首帧，避免首次点击被 Pegasus 静默丢弃
            let settleDelay: TimeInterval = wasWarm ? 0.04 : 0.16
            if pip.isPictureInPicturePossible {
                DispatchQueue.main.asyncAfter(deadline: .now() + settleDelay, execute: triggerPipStart)
                return
            }

            self.possibleObservation?.invalidate()
            self.possibleObservation = pip.observe(\.isPictureInPicturePossible, options: [.new]) { [weak self] ctrl, _ in
                DispatchQueue.main.async {
                    guard let self = self,
                          self.startAttemptId == attemptId,
                          ctrl.isPictureInPicturePossible else { return }
                    self.possibleObservation?.invalidate()
                    self.possibleObservation = nil
                    DispatchQueue.main.asyncAfter(deadline: .now() + settleDelay, execute: triggerPipStart)
                }
            }
        }
    }

    private func resolvePendingStartSuccess() {
        startTimeoutWorkItem?.cancel()
        startTimeoutWorkItem = nil
        startRetryWorkItem?.cancel()
        startRetryWorkItem = nil
        possibleObservation?.invalidate()
        possibleObservation = nil
        if let cb = pendingStartCompletion {
            pendingStartCompletion = nil
            cb(["ok": true, "active": true])
        }
    }

    private func cancelPendingStart(notifyError: String?) {
        startTimeoutWorkItem?.cancel()
        startTimeoutWorkItem = nil
        startRetryWorkItem?.cancel()
        startRetryWorkItem = nil
        possibleObservation?.invalidate()
        possibleObservation = nil
        if let cb = pendingStartCompletion {
            pendingStartCompletion = nil
            if let err = notifyError {
                cb(["ok": false, "error": err])
            } else {
                cb(["ok": false, "error": "已取消启动画中画"])
            }
        }
    }

    func stop() {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.startAttemptId += 1
            self.cancelPendingStart(notifyError: nil)
            self.stopMonitoringClipboard()
            if self.pipController?.isPictureInPictureActive == true {
                self.pipController?.stopPictureInPicture()
            }
            self.cleanupHost()
            self.onStateChanged?(false)
        }
    }

    func updateContent(source: String, translated: String, isDark: Bool? = nil) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            if let dark = isDark {
                self.isDark = dark
            }
            guard self.pipController != nil else { return }
            let srcTrim = source.trimmingCharacters(in: .whitespacesAndNewlines)
            let dstTrim = translated.trimmingCharacters(in: .whitespacesAndNewlines)
            if !dstTrim.isEmpty {
                self.currentTitle = "Manggo 悬浮翻译"
                self.currentSubtitle = srcTrim.isEmpty ? "点 ▶ 翻译最新剪贴板" : srcTrim
                self.setBodyText(dstTrim)
                self.lastSeenChangeCount = UIPasteboard.general.changeCount
                self.renderCurrentFrame()
            }
        }
    }

    func updateOptions(isDark: Bool, autoTranslate: Bool) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.isDark = isDark
            self.autoTranslate = autoTranslate
            if self.pipController != nil {
                self.renderCurrentFrame()
            }
        }
    }

    // MARK: - 控制器装配

    @discardableResult
    private func setupControllerIfNeeded() -> Bool {
        guard let window = activeKeyWindow() else { return false }
        if pipController != nil, let existingHost = hostView, existingHost.window === window {
            return isHostWarm
        }
        cleanupHost()

        // 放到不透明 Flutter 根视图下方（at: 0）且保持 alpha = 1.0：
        // 对用户完全不可见，但对 iOS 16–18 Pegasus 属于完全合法的可见视频宿主，不再被静默拒绝。
        let host = SampleBufferHostView(frame: CGRect(x: 16, y: 80, width: 320, height: 160))
        host.alpha = 1.0
        host.isHidden = false
        host.backgroundColor = .clear
        host.isUserInteractionEnabled = false
        host.displayLayer.videoGravity = .resizeAspect
        window.insertSubview(host, at: 0)
        window.layoutIfNeeded()
        self.hostView = host
        self.isHostWarm = false

        let source = AVPictureInPictureController.ContentSource(
            sampleBufferDisplayLayer: host.displayLayer,
            playbackDelegate: self
        )
        let controller = AVPictureInPictureController(contentSource: source)
        controller.delegate = self
        controller.canStartPictureInPictureAutomaticallyFromInline = true
        self.pipController = controller
        return false
    }

    private func cleanupHost() {
        possibleObservation?.invalidate()
        possibleObservation = nil
        pipController = nil
        hostView?.removeFromSuperview()
        hostView = nil
        isHostWarm = false
    }

    private func activeKeyWindow() -> UIWindow? {
        UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }
            .flatMap { $0.windows }
            .first { $0.isKeyWindow }
            ?? UIApplication.shared.connectedScenes
                .compactMap { $0 as? UIWindowScene }
                .flatMap { $0.windows }
                .first
    }

    // MARK: - 剪贴板监听（只查 changeCount / hasStrings，绝不骚扰弹窗）

    private func startMonitoringClipboard() {
        stopMonitoringClipboard()
        startSilentKeepAlive()
        pasteboardObserver = NotificationCenter.default.addObserver(
            forName: UIPasteboard.changedNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            self?.checkClipboardChange()
        }
        let timer = Timer(timeInterval: 1.0, repeats: true) { [weak self] _ in
            self?.checkClipboardChange()
        }
        RunLoop.main.add(timer, forMode: .common)
        pollTimer = timer
    }

    private func stopMonitoringClipboard() {
        pollTimer?.invalidate()
        pollTimer = nil
        stopSilentKeepAlive()
        if let obs = pasteboardObserver {
            NotificationCenter.default.removeObserver(obs)
            pasteboardObserver = nil
        }
    }

    /// 仅在画中画悬浮窗激活期间播放内存 0 音量静音 WAV 循环，
    /// 让 iOS 在后台保持画中画 RunLoop 活跃，从而实时感知其他 App 的剪贴板复制。
    private func startSilentKeepAlive() {
        if silentKeepAlivePlayer?.isPlaying == true { return }
        guard let wav = Self.makeSilentWavData(),
              let player = try? AVAudioPlayer(data: wav) else { return }
        player.volume = 0.0
        player.numberOfLoops = -1
        player.prepareToPlay()
        player.play()
        silentKeepAlivePlayer = player
    }

    private func stopSilentKeepAlive() {
        silentKeepAlivePlayer?.stop()
        silentKeepAlivePlayer = nil
    }

    private static func makeSilentWavData() -> Data? {
        let sampleRate: UInt32 = 8000
        let numChannels: UInt16 = 1
        let bitsPerSample: UInt16 = 16
        let dataSize: UInt32 = sampleRate * UInt32(numChannels) * UInt32(bitsPerSample / 8)
        let chunkSize: UInt32 = 36 + dataSize
        let byteRate: UInt32 = sampleRate * UInt32(numChannels) * UInt32(bitsPerSample / 8)
        let blockAlign: UInt16 = numChannels * (bitsPerSample / 8)

        var data = Data(capacity: Int(44 + dataSize))
        data.append(contentsOf: [0x52, 0x49, 0x46, 0x46]) // "RIFF"
        withUnsafeBytes(of: chunkSize.littleEndian) { data.append(contentsOf: $0) }
        data.append(contentsOf: [0x57, 0x41, 0x56, 0x45]) // "WAVE"
        data.append(contentsOf: [0x66, 0x6D, 0x74, 0x20]) // "fmt "
        withUnsafeBytes(of: UInt32(16).littleEndian) { data.append(contentsOf: $0) }
        withUnsafeBytes(of: UInt16(1).littleEndian) { data.append(contentsOf: $0) } // PCM
        withUnsafeBytes(of: numChannels.littleEndian) { data.append(contentsOf: $0) }
        withUnsafeBytes(of: sampleRate.littleEndian) { data.append(contentsOf: $0) }
        withUnsafeBytes(of: byteRate.littleEndian) { data.append(contentsOf: $0) }
        withUnsafeBytes(of: blockAlign.littleEndian) { data.append(contentsOf: $0) }
        withUnsafeBytes(of: bitsPerSample.littleEndian) { data.append(contentsOf: $0) }
        data.append(contentsOf: [0x64, 0x61, 0x74, 0x61]) // "data"
        withUnsafeBytes(of: dataSize.littleEndian) { data.append(contentsOf: $0) }
        data.append(Data(count: Int(dataSize)))
        return data
    }

    private func checkClipboardChange() {
        let pb = UIPasteboard.general
        let currentCount = pb.changeCount
        guard currentCount != lastSeenChangeCount else { return }
        lastSeenChangeCount = currentCount
        guard pb.hasStrings else { return }

        if autoTranslate {
            translateClipboardNow()
        } else {
            currentTitle = "检测到新复制内容"
            currentSubtitle = "点击小窗播放键 ▶ 立即翻译"
            setBodyText("不想翻译可直接忽略，继续使用当前 App")
            renderCurrentFrame()
        }
    }

    private func translateClipboardNow() {
        let pb = UIPasteboard.general
        guard pb.hasStrings else {
            currentTitle = "剪贴板为空"
            currentSubtitle = "请先复制一段文字再点 ▶"
            setBodyText("支持中英文自动互译")
            renderCurrentFrame()
            return
        }

        let raw = (pb.string ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty else {
            currentTitle = "需要粘贴权限"
            currentSubtitle = "系统限制后台读取剪贴板"
            setBodyText("请到「设置 → Manggo Pro → 从其他 App 粘贴」选允许，或点展开键回 App 翻译")
            renderCurrentFrame()
            return
        }

        let clipped = raw.count > 1200 ? String(raw.prefix(1200)) : raw
        let isChinese = Self.hasCJK(clipped)
        let fromCode = isChinese ? "zh" : "en"
        let toCode = isChinese ? "en" : "zh"

        currentTitle = "翻译中…"
        currentSubtitle = clipped
        setBodyText("正在请求译文…")
        renderCurrentFrame()

        translateSeq += 1
        let seq = translateSeq
        Self.translateText(clipped, from: isChinese ? "zh-CN" : "en", to: isChinese ? "en" : "zh-CN") { [weak self] translated in
            DispatchQueue.main.async {
                guard let self = self, seq == self.translateSeq else { return }
                guard let dst = translated, !dst.isEmpty else {
                    self.currentTitle = "翻译失败"
                    self.currentSubtitle = clipped
                    self.setBodyText("请检查网络后点 ▶ 重试")
                    self.renderCurrentFrame()
                    return
                }
                self.currentTitle = isChinese ? "中 → 英 · 点 ▶ 刷新" : "英 → 中 · 点 ▶ 刷新"
                self.currentSubtitle = clipped
                self.setBodyText(dst)
                self.renderCurrentFrame()
                self.onTranslated?(clipped, dst, fromCode, toCode)
            }
        }
    }

    // MARK: - 渲染画面到 AVSampleBufferDisplayLayer

    private static let frameWidth: Int = 720
    private static let frameHeight: Int = 360
    private static let padX: CGFloat = 28
    private static let bodyTopY: CGFloat = 88
    private static let bodyBottomPad: CGFloat = 20

    private static var bodyRect: CGRect {
        CGRect(
            x: padX,
            y: bodyTopY,
            width: CGFloat(frameWidth) - padX * 2,
            height: CGFloat(frameHeight) - bodyTopY - bodyBottomPad
        )
    }

    private func setBodyText(_ text: String) {
        currentBody = text
        let layout = Self.layoutBodyPages(text, in: Self.bodyRect.size)
        currentFontSize = layout.fontSize
        currentPages = layout.pages
        currentPageIndex = 0
    }

    private func flipPage(delta: Int) -> Bool {
        guard currentPages.count > 1 else { return false }
        let total = currentPages.count
        currentPageIndex = (currentPageIndex + delta + total) % total
        renderCurrentFrame()
        return true
    }

    private static func makeBodyParagraphStyle(lineSpacing: CGFloat) -> NSMutableParagraphStyle {
        let style = NSMutableParagraphStyle()
        style.lineBreakMode = .byWordWrapping
        style.lineSpacing = lineSpacing
        return style
    }

    private static func bodyAttributes(fontSize: CGFloat, color: UIColor) -> [NSAttributedString.Key: Any] {
        let lineSpacing: CGFloat = fontSize >= 24 ? 5 : (fontSize >= 18 ? 4 : 2.5)
        let weight: UIFont.Weight = fontSize >= 20 ? .semibold : .medium
        return [
            .font: UIFont.systemFont(ofSize: fontSize, weight: weight),
            .foregroundColor: color,
            .paragraphStyle: makeBodyParagraphStyle(lineSpacing: lineSpacing),
        ]
    }

    /// 自动选择可完整容纳全文的最大字号；若最低字号（15pt）仍超出一屏，按实际排版逐页切分。
    private static func layoutBodyPages(_ text: String, in boxSize: CGSize) -> (fontSize: CGFloat, pages: [String]) {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return (26, [""]) }

        let candidates: [CGFloat] = [30, 27, 24, 22, 20, 18, 16, 15]
        for size in candidates {
            let attrs = bodyAttributes(fontSize: size, color: .white)
            let rect = (trimmed as NSString).boundingRect(
                with: CGSize(width: boxSize.width, height: .greatestFiniteMagnitude),
                options: [.usesLineFragmentOrigin, .usesFontLeading],
                attributes: attrs,
                context: nil
            )
            if ceil(rect.height) <= boxSize.height {
                return (size, [trimmed])
            }
        }

        // 超长译文（> 1 屏）：使用 NSLayoutManager 按真实行宽与行高精准分页，绝不丢字
        let minSize: CGFloat = 15
        let attrs = bodyAttributes(fontSize: minSize, color: .white)
        let nsText = trimmed as NSString
        let storage = NSTextStorage(string: trimmed, attributes: attrs)
        let layoutManager = NSLayoutManager()
        storage.addLayoutManager(layoutManager)

        var pages: [String] = []
        var glyphIndex = 0
        let totalGlyphs = layoutManager.numberOfGlyphs
        while glyphIndex < totalGlyphs && pages.count < 20 {
            let container = NSTextContainer(size: boxSize)
            container.lineFragmentPadding = 0
            container.lineBreakMode = .byWordWrapping
            layoutManager.addTextContainer(container)

            let glyphRange = layoutManager.glyphRange(for: container)
            if glyphRange.length == 0 {
                break
            }
            let charRange = layoutManager.characterRange(forGlyphRange: glyphRange, actualGlyphRange: nil)
            let chunk = nsText.substring(with: charRange).trimmingCharacters(in: .whitespacesAndNewlines)
            if !chunk.isEmpty {
                pages.append(chunk)
            }
            glyphIndex = NSMaxRange(glyphRange)
        }
        return (minSize, pages.isEmpty ? [trimmed] : pages)
    }

    private func renderCurrentFrame() {
        guard let layer = hostView?.displayLayer else { return }
        if currentPages.isEmpty {
            setBodyText(currentBody)
        }
        let totalPages = max(1, currentPages.count)
        let safeIndex = min(max(0, currentPageIndex), totalPages - 1)
        let pageText = currentPages[safeIndex]
        let displayTitle: String
        if totalPages > 1 {
            displayTitle = "\(currentTitle) · 第 \(safeIndex + 1)/\(totalPages) 页（点 ⏩ 翻页）"
        } else {
            displayTitle = currentTitle
        }
        guard let sampleBuffer = makeSampleBuffer(
            title: displayTitle,
            subtitle: currentSubtitle,
            body: pageText,
            fontSize: currentFontSize,
            isDark: isDark
        ) else { return }

        if #available(iOS 17.0, *) {
            let renderer = layer.sampleBufferRenderer
            if renderer.status == .failed {
                renderer.flush()
            }
            renderer.flush()
            renderer.enqueue(sampleBuffer)
        } else {
            if layer.status == .failed {
                layer.flush()
            }
            layer.flush()
            layer.enqueue(sampleBuffer)
        }
        pipController?.invalidatePlaybackState()
    }

    private func makeSampleBuffer(title: String,
                                  subtitle: String,
                                  body: String,
                                  fontSize: CGFloat,
                                  isDark: Bool) -> CMSampleBuffer? {
        let width = Self.frameWidth
        let height = Self.frameHeight
        let attrs: [CFString: Any] = [
            kCVPixelBufferCGImageCompatibilityKey: true,
            kCVPixelBufferCGBitmapContextCompatibilityKey: true,
            kCVPixelBufferIOSurfacePropertiesKey: [:] as [CFString: Any],
        ]
        var pixelBufferOut: CVPixelBuffer?
        guard CVPixelBufferCreate(
            kCFAllocatorDefault,
            width,
            height,
            kCVPixelFormatType_32BGRA,
            attrs as CFDictionary,
            &pixelBufferOut
        ) == kCVReturnSuccess, let pixelBuffer = pixelBufferOut else {
            return nil
        }

        CVPixelBufferLockBaseAddress(pixelBuffer, [])
        defer { CVPixelBufferUnlockBaseAddress(pixelBuffer, []) }

        guard let baseAddr = CVPixelBufferGetBaseAddress(pixelBuffer) else { return nil }
        let bytesPerRow = CVPixelBufferGetBytesPerRow(pixelBuffer)
        let colorSpace = CGColorSpaceCreateDeviceRGB()
        let bitmapInfo = CGBitmapInfo.byteOrder32Little.rawValue | CGImageAlphaInfo.premultipliedFirst.rawValue
        guard let ctx = CGContext(
            data: baseAddr,
            width: width,
            height: height,
            bitsPerComponent: 8,
            bytesPerRow: bytesPerRow,
            space: colorSpace,
            bitmapInfo: bitmapInfo
        ) else { return nil }

        // 翻转坐标系以使用 UIKit 文字绘制
        ctx.translateBy(x: 0, y: CGFloat(height))
        ctx.scaleBy(x: 1, y: -1)

        UIGraphicsPushContext(ctx)
        defer { UIGraphicsPopContext() }

        let bgColor = isDark
            ? UIColor(red: 0.078, green: 0.078, blue: 0.086, alpha: 1) // #141416
            : UIColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 1) // #FFFFFF
        let titleColor = isDark
            ? UIColor(red: 0.910, green: 0.420, blue: 0.145, alpha: 1) // #E86B25
            : UIColor(red: 0.784, green: 0.294, blue: 0.035, alpha: 1) // #C84B09
        let subColor = isDark
            ? UIColor(red: 0.639, green: 0.639, blue: 0.659, alpha: 1) // #A3A3A8
            : UIColor(red: 0.451, green: 0.451, blue: 0.451, alpha: 1) // #737373
        let bodyColor = isDark
            ? UIColor(red: 0.929, green: 0.929, blue: 0.925, alpha: 1) // #EDEDEC
            : UIColor(red: 0.090, green: 0.090, blue: 0.090, alpha: 1) // #171717

        bgColor.setFill()
        ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))

        let padX = Self.padX
        let contentW = CGFloat(width) - padX * 2

        let singleLine = NSMutableParagraphStyle()
        singleLine.lineBreakMode = .byTruncatingTail

        (title as NSString).draw(
            with: CGRect(x: padX, y: 18, width: contentW, height: 28),
            options: [.usesLineFragmentOrigin, .usesFontLeading, .truncatesLastVisibleLine],
            attributes: [
                .font: UIFont.systemFont(ofSize: 20, weight: .semibold),
                .foregroundColor: titleColor,
                .paragraphStyle: singleLine,
            ],
            context: nil
        )

        let compactSubtitle = subtitle
            .replacingOccurrences(of: "\r\n", with: " ")
            .replacingOccurrences(of: "\n", with: " ")
            .replacingOccurrences(of: "\r", with: " ")
        (compactSubtitle as NSString).draw(
            with: CGRect(x: padX, y: 50, width: contentW, height: 28),
            options: [.usesLineFragmentOrigin, .usesFontLeading, .truncatesLastVisibleLine],
            attributes: [
                .font: UIFont.systemFont(ofSize: 18, weight: .regular),
                .foregroundColor: subColor,
                .paragraphStyle: singleLine,
            ],
            context: nil
        )

        let bodyRect = Self.bodyRect
        let bodyAttrs = Self.bodyAttributes(fontSize: fontSize, color: bodyColor)
        (body as NSString).draw(
            with: bodyRect,
            options: [.usesLineFragmentOrigin, .usesFontLeading, .truncatesLastVisibleLine],
            attributes: bodyAttrs,
            context: nil
        )

        var formatDescOut: CMVideoFormatDescription?
        guard CMVideoFormatDescriptionCreateForImageBuffer(
            allocator: kCFAllocatorDefault,
            imageBuffer: pixelBuffer,
            formatDescriptionOut: &formatDescOut
        ) == noErr, let formatDesc = formatDescOut else {
            return nil
        }

        var timing = CMSampleTimingInfo(
            duration: CMTime(value: 1, timescale: 30),
            presentationTimeStamp: CMClockGetTime(CMClockGetHostTimeClock()),
            decodeTimeStamp: .invalid
        )
        var sampleOut: CMSampleBuffer?
        guard CMSampleBufferCreateForImageBuffer(
            allocator: kCFAllocatorDefault,
            imageBuffer: pixelBuffer,
            dataReady: true,
            makeDataReadyCallback: nil,
            refcon: nil,
            formatDescription: formatDesc,
            sampleTiming: &timing,
            sampleBufferOut: &sampleOut
        ) == noErr, let sample = sampleOut else {
            return nil
        }

        if let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: true) {
            let dict = unsafeBitCast(CFArrayGetValueAtIndex(attachments, 0), to: CFMutableDictionary.self)
            CFDictionarySetValue(
                dict,
                Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(),
                Unmanaged.passUnretained(kCFBooleanTrue).toOpaque()
            )
        }
        return sample
    }

    // MARK: - 轻量在线翻译（Google + MyMemory 回退）

    private static func hasCJK(_ text: String) -> Bool {
        for scalar in text.unicodeScalars {
            let v = scalar.value
            if (0x4E00...0x9FFF).contains(v) || (0x3400...0x4DBF).contains(v) {
                return true
            }
        }
        return false
    }

    private static func translateText(_ text: String,
                                      from: String,
                                      to: String,
                                      completion: @escaping (String?) -> Void) {
        var comps = URLComponents(string: "https://translate.googleapis.com/translate_a/single")
        comps?.queryItems = [
            URLQueryItem(name: "client", value: "gtx"),
            URLQueryItem(name: "sl", value: from),
            URLQueryItem(name: "tl", value: to),
            URLQueryItem(name: "dt", value: "t"),
            URLQueryItem(name: "q", value: text),
        ]
        guard let url = comps?.url else {
            completion(nil)
            return
        }
        netSession.dataTask(with: url) { data, response, error in
            if error == nil,
               let http = response as? HTTPURLResponse,
               (200..<300).contains(http.statusCode),
               let data = data,
               let parsed = parseGoogle(data) {
                completion(parsed)
                return
            }
            translateMyMemory(text, from: from, to: to, completion: completion)
        }.resume()
    }

    private static func translateMyMemory(_ text: String,
                                          from: String,
                                          to: String,
                                          completion: @escaping (String?) -> Void) {
        var comps = URLComponents(string: "https://api.mymemory.translated.net/get")
        comps?.queryItems = [
            URLQueryItem(name: "q", value: String(text.prefix(450))),
            URLQueryItem(name: "langpair", value: "\(from)|\(to)"),
        ]
        guard let url = comps?.url else {
            completion(nil)
            return
        }
        netSession.dataTask(with: url) { data, response, error in
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  (200..<300).contains(http.statusCode),
                  let data = data,
                  let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let resp = json["responseData"] as? [String: Any],
                  let out = resp["translatedText"] as? String,
                  !out.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
                completion(nil)
                return
            }
            completion(out.trimmingCharacters(in: .whitespacesAndNewlines))
        }.resume()
    }

    private static func parseGoogle(_ data: Data) -> String? {
        guard let root = try? JSONSerialization.jsonObject(with: data) as? [Any],
              let sentences = root.first as? [Any] else {
            return nil
        }
        var parts: [String] = []
        for item in sentences {
            if let pair = item as? [Any], let seg = pair.first as? String {
                parts.append(seg)
            }
        }
        let joined = parts.joined().trimmingCharacters(in: .whitespacesAndNewlines)
        return joined.isEmpty ? nil : joined
    }
}

// MARK: - AVPictureInPictureControllerDelegate & PlaybackDelegate

extension FloatingPipTranslator: AVPictureInPictureControllerDelegate,
                                 AVPictureInPictureSampleBufferPlaybackDelegate {
    func pictureInPictureControllerDidStartPictureInPicture(
        _ pictureInPictureController: AVPictureInPictureController
    ) {
        isHostWarm = true
        startMonitoringClipboard()
        renderCurrentFrame()
        resolvePendingStartSuccess()
        onStateChanged?(true)
    }

    func pictureInPictureControllerDidStopPictureInPicture(
        _ pictureInPictureController: AVPictureInPictureController
    ) {
        stopMonitoringClipboard()
        cleanupHost()
        onStateChanged?(false)
    }

    func pictureInPictureController(
        _ pictureInPictureController: AVPictureInPictureController,
        failedToStartPictureInPictureWithError error: Error
    ) {
        stopMonitoringClipboard()
        cleanupHost()
        cancelPendingStart(notifyError: "启动画中画失败：\(error.localizedDescription)")
        onStateChanged?(false)
    }

    func pictureInPictureController(
        _ pictureInPictureController: AVPictureInPictureController,
        restoreUserInterfaceForPictureInPictureStopWithCompletionHandler completionHandler: @escaping (Bool) -> Void
    ) {
        completionHandler(true)
    }

    func pictureInPictureController(
        _ pictureInPictureController: AVPictureInPictureController,
        setPlaying playing: Bool
    ) {
        // 把画中画中央「播放键 ▶」作为手动触发剪贴板翻译按钮
        translateClipboardNow()
    }

    func pictureInPictureControllerTimeRangeForPlayback(
        _ pictureInPictureController: AVPictureInPictureController
    ) -> CMTimeRange {
        CMTimeRange(start: .zero, duration: .positiveInfinity)
    }

    func pictureInPictureControllerIsPlaybackPaused(
        _ pictureInPictureController: AVPictureInPictureController
    ) -> Bool {
        true
    }

    func pictureInPictureController(
        _ pictureInPictureController: AVPictureInPictureController,
        didTransitionToRenderSize newRenderSize: CMVideoDimensions
    ) {
        renderCurrentFrame()
    }

    func pictureInPictureController(
        _ pictureInPictureController: AVPictureInPictureController,
        skipByInterval skipInterval: CMTime,
        completion completionHandler: @escaping () -> Void
    ) {
        let delta = skipInterval.seconds < 0 ? -1 : 1
        if !flipPage(delta: delta) {
            translateClipboardNow()
        }
        completionHandler()
    }
}
