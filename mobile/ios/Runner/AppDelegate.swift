import AVFoundation
import CryptoKit
import Flutter
import ImageIO
import PhotosUI
import Speech
import UIKit
import UniformTypeIdentifiers
import Vision

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  private var platformBridge: ManggoPlatformBridge?
  private var pendingIncomingURL: URL?

  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    if let url = launchOptions?[.url] as? URL {
      pendingIncomingURL = url
    }
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  override func application(
    _ app: UIApplication,
    open url: URL,
    options: [UIApplication.OpenURLOptionsKey: Any] = [:]
  ) -> Bool {
    if handleIncomingURL(url) {
      return true
    }
    return super.application(app, open: url, options: options)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
    platformBridge = ManggoPlatformBridge(registrar: engineBridge.applicationRegistrar)
    if let url = pendingIncomingURL {
      pendingIncomingURL = nil
      DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in
        _ = self?.handleIncomingURL(url)
      }
    }
  }

  @discardableResult
  func handleIncomingURL(_ url: URL) -> Bool {
    guard url.scheme?.lowercased() == "manggopro" else { return false }
    guard let bridge = platformBridge else {
      pendingIncomingURL = url
      return true
    }
    return bridge.handleIncomingURL(url)
  }
}

// MARK: - 相机实时预览管理（AVCaptureSession + PlatformView）

final class ManggoCameraManager: NSObject {
  let session = AVCaptureSession()
  private let sessionQueue = DispatchQueue(label: "com.manggo.camera.session")
  private let photoOutput = AVCapturePhotoOutput()
  private var videoDevice: AVCaptureDevice?
  private var isConfigured = false
  private var activePhotoDelegate: PhotoCaptureDelegate?

  var isRunning: Bool {
    session.isRunning
  }

  func start(completion: @escaping (String) -> Void) {
    let status = AVCaptureDevice.authorizationStatus(for: .video)
    switch status {
    case .authorized:
      configureAndStart(completion: completion)
    case .notDetermined:
      AVCaptureDevice.requestAccess(for: .video) { [weak self] granted in
        guard let self = self else { return }
        if granted {
          self.configureAndStart(completion: completion)
        } else {
          DispatchQueue.main.async { completion("denied") }
        }
      }
    case .denied, .restricted:
      DispatchQueue.main.async { completion("denied") }
    @unknown default:
      DispatchQueue.main.async { completion("denied") }
    }
  }

  private func configureAndStart(completion: @escaping (String) -> Void) {
    sessionQueue.async { [weak self] in
      guard let self = self else { return }
      if !self.isConfigured {
        guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back)
          ?? AVCaptureDevice.default(for: .video) else {
          DispatchQueue.main.async { completion("unavailable") }
          return
        }
        do {
          let input = try AVCaptureDeviceInput(device: device)
          self.session.beginConfiguration()
          self.session.sessionPreset = .photo
          if self.session.canAddInput(input) {
            self.session.addInput(input)
          }
          if self.session.canAddOutput(self.photoOutput) {
            self.session.addOutput(self.photoOutput)
          }
          self.session.commitConfiguration()
          self.videoDevice = device
          self.isConfigured = true
        } catch {
          self.session.commitConfiguration()
          DispatchQueue.main.async { completion("unavailable") }
          return
        }
      }

      if !self.session.isRunning {
        self.session.startRunning()
      }
      DispatchQueue.main.async { completion("ready") }
    }
  }

  func stop(completion: (() -> Void)? = nil) {
    sessionQueue.async { [weak self] in
      guard let self = self else {
        DispatchQueue.main.async { completion?() }
        return
      }
      self.setTorchLocked(on: false)
      if self.session.isRunning {
        self.session.stopRunning()
      }
      DispatchQueue.main.async { completion?() }
    }
  }

  func toggleTorch(completion: @escaping (Bool) -> Void) {
    sessionQueue.async { [weak self] in
      guard let self = self, let device = self.videoDevice, device.hasTorch else {
        DispatchQueue.main.async { completion(false) }
        return
      }
      let target = device.torchMode != .on
      let enabled = self.setTorchLocked(on: target)
      DispatchQueue.main.async { completion(enabled) }
    }
  }

  @discardableResult
  private func setTorchLocked(on: Bool) -> Bool {
    guard let device = videoDevice, device.hasTorch else { return false }
    do {
      try device.lockForConfiguration()
      defer { device.unlockForConfiguration() }
      if on {
        try device.setTorchModeOn(level: AVCaptureDevice.maxAvailableTorchLevel)
        return true
      } else {
        device.torchMode = .off
        return false
      }
    } catch {
      return false
    }
  }

  func capturePhoto(completion: @escaping (Result<UIImage, Error>) -> Void) {
    sessionQueue.async { [weak self] in
      guard let self = self else { return }
      guard self.session.isRunning, self.photoOutput.connection(with: .video) != nil else {
        DispatchQueue.main.async {
          completion(.failure(NSError(domain: "ManggoCamera", code: -1, userInfo: [
            NSLocalizedDescriptionKey: "相机预览未就绪",
          ])))
        }
        return
      }
      let settings = AVCapturePhotoSettings()
      let delegate = PhotoCaptureDelegate { [weak self] result in
        self?.activePhotoDelegate = nil
        DispatchQueue.main.async { completion(result) }
      }
      self.activePhotoDelegate = delegate
      self.photoOutput.capturePhoto(with: settings, delegate: delegate)
    }
  }
}

private final class PhotoCaptureDelegate: NSObject, AVCapturePhotoCaptureDelegate {
  private let onFinish: (Result<UIImage, Error>) -> Void

  init(onFinish: @escaping (Result<UIImage, Error>) -> Void) {
    self.onFinish = onFinish
    super.init()
  }

  func photoOutput(
    _ output: AVCapturePhotoOutput,
    didFinishProcessingPhoto photo: AVCapturePhoto,
    error: Error?
  ) {
    if let error = error {
      onFinish(.failure(error))
      return
    }
    guard let data = photo.fileDataRepresentation(),
          let image = UIImage(data: data) else {
      onFinish(.failure(NSError(domain: "ManggoCamera", code: -2, userInfo: [
        NSLocalizedDescriptionKey: "拍照数据解析失败",
      ])))
      return
    }
    onFinish(.success(image))
  }
}

final class ManggoCameraPreviewView: UIView {
  override class var layerClass: AnyClass {
    AVCaptureVideoPreviewLayer.self
  }

  var previewLayer: AVCaptureVideoPreviewLayer {
    // swiftlint:disable:next force_cast
    layer as! AVCaptureVideoPreviewLayer
  }

  init(frame: CGRect, session: AVCaptureSession) {
    super.init(frame: frame)
    backgroundColor = .black
    previewLayer.session = session
    previewLayer.videoGravity = .resizeAspectFill
  }

  required init?(coder: NSCoder) {
    fatalError("init(coder:) has not been implemented")
  }

  override func layoutSubviews() {
    super.layoutSubviews()
    previewLayer.frame = bounds
  }
}

final class ManggoCameraPlatformView: NSObject, FlutterPlatformView {
  private let container: ManggoCameraPreviewView

  init(frame: CGRect, cameraManager: ManggoCameraManager) {
    self.container = ManggoCameraPreviewView(frame: frame, session: cameraManager.session)
    super.init()
  }

  func view() -> UIView {
    container
  }
}

final class ManggoCameraPreviewFactory: NSObject, FlutterPlatformViewFactory {
  private let cameraManager: ManggoCameraManager

  init(cameraManager: ManggoCameraManager) {
    self.cameraManager = cameraManager
    super.init()
  }

  func create(
    withFrame frame: CGRect,
    viewIdentifier viewId: Int64,
    arguments args: Any?
  ) -> FlutterPlatformView {
    ManggoCameraPlatformView(frame: frame, cameraManager: cameraManager)
  }
}

// MARK: - 跨平台 MethodChannel 桥接（TTS / 语音识别 / 相机 OCR / 分享 / 输入法 / 本地存储）

final class ManggoPlatformBridge: NSObject {
  private let channel: FlutterMethodChannel
  private let legacyChannel: FlutterMethodChannel
  private var synthesizer: AVSpeechSynthesizer?
  private let cameraManager = ManggoCameraManager()
  private let pipTranslator = FloatingPipTranslator()
  private let ioQueue = DispatchQueue(label: "com.manggo.io", qos: .userInitiated)
  private var appActiveObserver: NSObjectProtocol?
  private var pasteboardObserver: NSObjectProtocol?

  // 语音识别状态
  private let audioEngine = AVAudioEngine()
  private var speechRecognizer: SFSpeechRecognizer?
  private var recognitionRequest: SFSpeechAudioBufferRecognitionRequest?
  private var recognitionTask: SFSpeechRecognitionTask?
  private var isListening = false
  private var hasAudioTap = false
  private var speechSessionId = 0

  // 选图 / 系统相机 OCR 回调
  private var pendingOcrResult: FlutterResult?
  private var pendingOcrLang = "zh"

  init(registrar: FlutterApplicationRegistrar) {
    let messenger = registrar.messenger()
    self.channel = FlutterMethodChannel(name: "manggo/platform", binaryMessenger: messenger)
    self.legacyChannel = FlutterMethodChannel(name: "manggo/ime", binaryMessenger: messenger)
    super.init()

    let factory = ManggoCameraPreviewFactory(cameraManager: cameraManager)
    registrar.register(factory, withId: "manggo/camera_preview")

    channel.setMethodCallHandler { [weak self] call, result in
      self?.handle(call, result: result)
    }
    legacyChannel.setMethodCallHandler { [weak self] call, result in
      self?.handle(call, result: result)
    }

    pipTranslator.onStateChanged = { [weak self] active in
      self?.channel.invokeMethod("onPipState", arguments: ["active": active])
    }
    pipTranslator.onTranslated = { [weak self] src, dst, fromCode, toCode in
      self?.channel.invokeMethod("onPipTranslated", arguments: [
        "src": src,
        "dst": dst,
        "from": fromCode,
        "to": toCode,
      ])
    }

    // 原生侧监听回到前台与剪贴板变化（只查 changeCount / hasStrings，绝不触发 iOS 16+ 粘贴弹窗）
    let notifyClipboard: () -> Void = { [weak self] in
      guard let self = self else { return }
      let pb = UIPasteboard.general
      self.channel.invokeMethod("onClipboardChanged", arguments: [
        "changeCount": pb.changeCount,
        "hasStrings": pb.hasStrings,
      ])
    }
    appActiveObserver = NotificationCenter.default.addObserver(
      forName: UIApplication.didBecomeActiveNotification,
      object: nil,
      queue: .main
    ) { _ in
      notifyClipboard()
      DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
        notifyClipboard()
      }
    }
    pasteboardObserver = NotificationCenter.default.addObserver(
      forName: UIPasteboard.changedNotification,
      object: nil,
      queue: .main
    ) { _ in
      notifyClipboard()
    }
  }

  deinit {
    if let obs = appActiveObserver {
      NotificationCenter.default.removeObserver(obs)
    }
    if let obs = pasteboardObserver {
      NotificationCenter.default.removeObserver(obs)
    }
  }

  private func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
    let args = call.arguments as? [String: Any] ?? [:]

    switch call.method {
    case "speak":
      let text = (args["text"] as? String) ?? ""
      let lang = (args["lang"] as? String) ?? "en"
      result(speak(text: text, lang: lang))

    case "stopSpeak":
      synthesizer?.stopSpeaking(at: .immediate)
      result(true)

    case "share":
      let text = (args["text"] as? String) ?? ""
      let subject = (args["subject"] as? String) ?? "Manggo Pro"
      share(text: text, subject: subject, result: result)

    case "openImeSettings", "openAppSettings":
      openAppSettings(result: result)

    case "showImePicker":
      // iOS 不允许 App 直接弹出系统输入法切换面板，交由 Flutter 层展示引导并跳转设置
      result(false)

    case "isKeyboardEnabled":
      result(isManggoKeyboardEnabled())

    case "getStorageDir":
      result(storageDirectoryPath())

    case "appVersion":
      let info = Bundle.main.infoDictionary
      let name = (info?["CFBundleShortVersionString"] as? String) ?? ""
      let buildStr = (info?["CFBundleVersion"] as? String) ?? "0"
      result([
        "versionCode": Int(buildStr) ?? 0,
        "versionName": name,
      ])

    case "sha256":
      let path = (args["path"] as? String) ?? ""
      computeSha256(path: path, result: result)

    case "canInstallPackages", "openInstallPermission":
      result(false)

    case "installApk":
      result(nil)

    // ---- 语音输入（Speech 框架） ----

    case "startSpeechRecognition":
      let lang = (args["lang"] as? String) ?? "zh"
      startSpeechRecognition(lang: lang, result: result)

    case "stopSpeechRecognition":
      stopSpeechRecognition(notifyFlutter: true)
      result(true)

    // ---- 拍照与相册 OCR（AVFoundation + Vision + PhotosUI） ----

    case "cameraStart":
      cameraManager.start { status in
        result(["status": status])
      }

    case "cameraStop":
      cameraManager.stop {
        result(true)
      }

    case "cameraToggleTorch":
      cameraManager.toggleTorch { enabled in
        result(enabled)
      }

    case "cameraCaptureAndOcr":
      let lang = (args["lang"] as? String) ?? "zh"
      var parsedRoi: [String: Double]? = nil
      if let rawRoi = args["roi"] as? [String: Any] {
        var dict: [String: Double] = [:]
        for (k, v) in rawRoi {
          if let num = v as? NSNumber {
            dict[k] = num.doubleValue
          }
        }
        if !dict.isEmpty {
          parsedRoi = dict
        }
      }
      captureAndOcr(lang: lang, roi: parsedRoi, result: result)

    case "pickImageAndOcr":
      let lang = (args["lang"] as? String) ?? "zh"
      pickImageAndOcr(lang: lang, result: result)

    // ---- 剪贴板轻探测（不触发 iOS 16+ 粘贴弹窗） ----

    case "peekClipboard":
      let pb = UIPasteboard.general
      result([
        "changeCount": pb.changeCount,
        "hasStrings": pb.hasStrings,
      ])

    // ---- 画中画全局悬浮翻译小窗（AVPictureInPictureController） ----

    case "pipIsSupported":
      result(pipTranslator.isSupported)

    case "pipIsActive":
      result(pipTranslator.isActive)

    case "pipStart":
      let isDark = (args["isDark"] as? Bool) ?? true
      let autoTranslate = (args["autoTranslate"] as? Bool) ?? false
      UserDefaults.standard.set(isDark, forKey: "manggo_pip_is_dark")
      UserDefaults.standard.set(autoTranslate, forKey: "manggo_pip_auto_translate")
      pipTranslator.start(isDark: isDark, autoTranslate: autoTranslate, completion: result)

    case "pipStop":
      pipTranslator.stop()
      result(true)

    case "pipUpdateText":
      let src = (args["src"] as? String) ?? ""
      let dst = (args["dst"] as? String) ?? ""
      let isDark = args["isDark"] as? Bool
      pipTranslator.updateContent(source: src, translated: dst, isDark: isDark)
      result(true)

    case "pipUpdateOptions":
      let isDark = (args["isDark"] as? Bool) ?? true
      let autoTranslate = (args["autoTranslate"] as? Bool) ?? false
      UserDefaults.standard.set(isDark, forKey: "manggo_pip_is_dark")
      UserDefaults.standard.set(autoTranslate, forKey: "manggo_pip_auto_translate")
      pipTranslator.updateOptions(isDark: isDark, autoTranslate: autoTranslate)
      result(true)

    default:
      result(FlutterMethodNotImplemented)
    }
  }

  /// 处理来自键盘扩展的 `manggopro://pip/start` 或 `manggopro://pip/toggle` 快捷拉起请求。
  @discardableResult
  func handleIncomingURL(_ url: URL) -> Bool {
    guard url.scheme?.lowercased() == "manggopro",
          url.host?.lowercased() == "pip" else {
      return false
    }
    let action = url.path.trimmingCharacters(in: CharacterSet(charactersIn: "/")).lowercased()
    let defaults = UserDefaults.standard
    let isDark: Bool
    if let saved = defaults.object(forKey: "manggo_pip_is_dark") as? Bool {
      isDark = saved
    } else {
      isDark = UITraitCollection.current.userInterfaceStyle == .dark
    }
    let autoTranslate = (defaults.object(forKey: "manggo_pip_auto_translate") as? Bool) ?? false

    DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { [weak self] in
      guard let self = self else { return }
      if action == "stop" {
        self.pipTranslator.stop()
      } else if action == "toggle", self.pipTranslator.isActive {
        self.pipTranslator.stop()
      } else {
        self.pipTranslator.start(isDark: isDark, autoTranslate: autoTranslate) { _ in }
      }
    }
    return true
  }

  // MARK: - 语音播报（AVSpeechSynthesizer）

  private func speak(text: String, lang: String) -> Bool {
    let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !trimmed.isEmpty else { return false }

    if isListening {
      stopSpeechRecognition(notifyFlutter: true)
    }

    // 使用 .playback + [.mixWithOthers, .duckOthers]：
    // 1. 绕过 iPhone 侧边静音键，确保播报有声；
    // 2. 保留 .mixWithOthers，与画中画悬浮窗音频会话和平共存，不互相打断。
    let session = AVAudioSession.sharedInstance()
    do {
      try session.setCategory(.playback, mode: .default, options: [.mixWithOthers, .duckOthers])
      try session.setActive(true)
    } catch {
      // 某些音频路由下 setActive 可能失败，仍尝试继续播报
    }

    // iOS 16–18 上复用同一 AVSpeechSynthesizer 在 stopSpeaking 后立即 speak 易静默丢播，
    // 每次播报释放旧实例并创建新实例，确保稳定发声。
    synthesizer?.stopSpeaking(at: .immediate)
    let freshSynth = AVSpeechSynthesizer()
    synthesizer = freshSynth

    let effectiveLang = lang.isEmpty ? (containsCJK(trimmed) ? "zh" : "en") : lang
    let locale = mappedLocaleIdentifier(for: effectiveLang)
    let utterance = AVSpeechUtterance(string: trimmed)
    utterance.voice = resolveVoice(for: locale, fallbackCode: effectiveLang)
    utterance.volume = 1.0
    utterance.pitchMultiplier = 1.0
    utterance.rate = AVSpeechUtteranceDefaultSpeechRate
    freshSynth.speak(utterance)
    return true
  }

  private func containsCJK(_ text: String) -> Bool {
    for scalar in text.unicodeScalars {
      let v = scalar.value
      if (0x4E00...0x9FFF).contains(v) || (0x3400...0x4DBF).contains(v) {
        return true
      }
    }
    return false
  }

  private func resolveVoice(for locale: String, fallbackCode: String) -> AVSpeechSynthesisVoice? {
    if let exact = AVSpeechSynthesisVoice(language: locale) {
      return exact
    }
    let prefix = fallbackCode.lowercased().split(separator: "-").first.map(String.init) ?? ""
    if !prefix.isEmpty {
      if let match = AVSpeechSynthesisVoice.speechVoices().first(where: {
        $0.language.lowercased().hasPrefix(prefix)
      }) {
        return match
      }
    }
    return AVSpeechSynthesisVoice(language: "en-US")
  }

  // MARK: - 语音输入（SFSpeechRecognizer + AVAudioEngine）

  private func startSpeechRecognition(lang: String, result: @escaping FlutterResult) {
    if isListening {
      stopSpeechRecognition(notifyFlutter: false)
    }
    if synthesizer?.isSpeaking == true {
      synthesizer?.stopSpeaking(at: .immediate)
    }

    SFSpeechRecognizer.requestAuthorization { [weak self] authStatus in
      guard let self = self else { return }
      guard authStatus == .authorized else {
        DispatchQueue.main.async {
          result([
            "ok": false,
            "code": "permission_denied",
            "error": "未获得系统语音识别权限，请在设置中开启",
          ])
        }
        return
      }

      AVAudioSession.sharedInstance().requestRecordPermission { [weak self] micGranted in
        guard let self = self else { return }
        DispatchQueue.main.async {
          guard micGranted else {
            result([
              "ok": false,
              "code": "permission_denied",
              "error": "未获得麦克风权限，请在设置中开启",
            ])
            return
          }
          self.beginSpeechCapture(lang: lang, result: result)
        }
      }
    }
  }

  private func beginSpeechCapture(lang: String, result: @escaping FlutterResult) {
    let localeId = mappedLocaleIdentifier(for: lang)
    let recognizer = SFSpeechRecognizer(locale: Locale(identifier: localeId))
      ?? SFSpeechRecognizer()
    guard let recognizer = recognizer else {
      result([
        "ok": false,
        "code": "unsupported",
        "error": "当前语言暂不支持系统语音识别",
      ])
      return
    }
    guard recognizer.isAvailable else {
      result([
        "ok": false,
        "code": "unavailable",
        "error": "系统语音识别服务当前不可用，请检查网络或稍后重试",
      ])
      return
    }

    do {
      let audioSession = AVAudioSession.sharedInstance()
      try audioSession.setCategory(
        .playAndRecord,
        mode: .measurement,
        options: [.duckOthers, .defaultToSpeaker, .allowBluetooth]
      )
      try audioSession.setActive(true, options: .notifyOthersOnDeactivation)

      let request = SFSpeechAudioBufferRecognitionRequest()
      request.shouldReportPartialResults = true

      let inputNode = audioEngine.inputNode
      let recordingFormat = inputNode.outputFormat(forBus: 0)
      guard recordingFormat.sampleRate > 0, recordingFormat.channelCount > 0 else {
        result([
          "ok": false,
          "code": "audio_error",
          "error": "麦克风音频格式初始化失败",
        ])
        return
      }

      if hasAudioTap {
        inputNode.removeTap(onBus: 0)
        hasAudioTap = false
      }
      inputNode.installTap(onBus: 0, bufferSize: 1024, format: recordingFormat) { buffer, _ in
        request.append(buffer)
      }
      hasAudioTap = true

      audioEngine.prepare()
      try audioEngine.start()

      speechSessionId += 1
      let currentSessionId = speechSessionId
      self.speechRecognizer = recognizer
      self.recognitionRequest = request
      self.isListening = true

      self.recognitionTask = recognizer.recognitionTask(with: request) { [weak self] speechResult, error in
        DispatchQueue.main.async {
          guard let self = self, self.speechSessionId == currentSessionId else { return }

          if let speechResult = speechResult {
            let text = speechResult.bestTranscription.formattedString
            self.channel.invokeMethod("onSpeechResult", arguments: [
              "text": text,
              "isFinal": speechResult.isFinal,
            ])
            if speechResult.isFinal {
              self.cleanupSpeechResources()
              self.channel.invokeMethod("onSpeechState", arguments: [
                "listening": false,
              ])
              return
            }
          }

          if let error = error {
            let wasListening = self.isListening
            self.cleanupSpeechResources()
            if wasListening {
              self.channel.invokeMethod("onSpeechState", arguments: [
                "listening": false,
                "error": error.localizedDescription,
              ])
            }
          }
        }
      }

      result(["ok": true])
    } catch {
      cleanupSpeechResources()
      result([
        "ok": false,
        "code": "start_failed",
        "error": "无法启动语音识别：\(error.localizedDescription)",
      ])
    }
  }

  private func stopSpeechRecognition(notifyFlutter: Bool) {
    let wasListening = isListening
    isListening = false

    if audioEngine.isRunning {
      audioEngine.stop()
    }
    if hasAudioTap {
      audioEngine.inputNode.removeTap(onBus: 0)
      hasAudioTap = false
    }
    recognitionRequest?.endAudio()

    let taskToCancel = recognitionTask
    let sessionId = speechSessionId
    DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
      guard let self = self, self.speechSessionId == sessionId else { return }
      taskToCancel?.cancel()
      self.cleanupSpeechResources()
    }

    if notifyFlutter && wasListening {
      channel.invokeMethod("onSpeechState", arguments: ["listening": false])
    }
  }

  private func cleanupSpeechResources() {
    isListening = false
    if audioEngine.isRunning {
      audioEngine.stop()
    }
    if hasAudioTap {
      audioEngine.inputNode.removeTap(onBus: 0)
      hasAudioTap = false
    }
    recognitionRequest = nil
    recognitionTask = nil
    speechRecognizer = nil
    try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
  }

  // MARK: - 拍照与相册 OCR（Vision VNRecognizeTextRequest）

  private func captureAndOcr(lang: String, roi: [String: Double]?, result: @escaping FlutterResult) {
    if cameraManager.isRunning {
      cameraManager.capturePhoto { [weak self] captureResult in
        guard let self = self else { return }
        switch captureResult {
        case .success(let image):
          self.recognizeText(in: image, preferredLang: lang, roi: roi, result: result)
        case .failure(let error):
          result([
            "ok": false,
            "error": "拍照失败：\(error.localizedDescription)",
          ])
        }
      }
      return
    }

    // 预览未运行时退回系统相机（如相机切换中）
    guard UIImagePickerController.isSourceTypeAvailable(.camera),
          let presenter = topViewController() else {
      result([
        "ok": false,
        "code": "unavailable",
        "error": "当前设备未检测到可用相机，请尝试从相册选图",
      ])
      return
    }

    if let existing = pendingOcrResult {
      existing(["cancelled": true])
      pendingOcrResult = nil
    }
    pendingOcrResult = result
    pendingOcrLang = lang

    let picker = UIImagePickerController()
    picker.sourceType = .camera
    picker.delegate = self
    presenter.present(picker, animated: true)
  }

  private func pickImageAndOcr(lang: String, result: @escaping FlutterResult) {
    guard let presenter = topViewController() else {
      result(["ok": false, "error": "无法打开系统相册"])
      return
    }

    if let existing = pendingOcrResult {
      existing(["cancelled": true])
      pendingOcrResult = nil
    }
    pendingOcrResult = result
    pendingOcrLang = lang

    var config = PHPickerConfiguration(photoLibrary: .shared())
    config.filter = .images
    config.selectionLimit = 1
    let picker = PHPickerViewController(configuration: config)
    picker.delegate = self
    presenter.present(picker, animated: true)
  }

  /// 将相机拍摄的 UIImage 规范化为 `.up` 方向（且限制最长边 <= 2400px 控制内存），
  /// 保证后续按绿色取景框 ROI 裁剪时像素坐标与屏幕方向完全一致。
  private static func normalizedUpCGImage(from image: UIImage, maxDimension: CGFloat = 2400) -> CGImage? {
    guard let srcCg = image.cgImage else { return nil }
    let orientedSize = image.size
    guard orientedSize.width > 0, orientedSize.height > 0 else { return srcCg }

    let longest = max(orientedSize.width, orientedSize.height)
    let downscale = longest > maxDimension ? (maxDimension / longest) : 1.0
    if image.imageOrientation == .up && downscale >= 0.999 {
      return srcCg
    }

    let targetSize = CGSize(
      width: max(1, floor(orientedSize.width * downscale)),
      height: max(1, floor(orientedSize.height * downscale))
    )
    let format = UIGraphicsImageRendererFormat()
    format.scale = 1.0
    format.opaque = true
    let renderer = UIGraphicsImageRenderer(size: targetSize, format: format)
    let rendered = renderer.image { _ in
      image.draw(in: CGRect(origin: .zero, size: targetSize))
    }
    return rendered.cgImage ?? srcCg
  }

  /// 按 `AVCaptureVideoPreviewLayer.videoGravity = .resizeAspectFill` 的真实缩放裁切关系，
  /// 把 Flutter 预览区内绿色取景框的归一化坐标精准映射到已转正图片的像素矩形。
  static func computeAspectFillCropRect(
    imageWidth: CGFloat,
    imageHeight: CGFloat,
    roi: [String: Double]
  ) -> CGRect? {
    guard imageWidth >= 16, imageHeight >= 16 else { return nil }
    guard let rx = roi["x"], let ry = roi["y"],
          let rw = roi["w"], let rh = roi["h"],
          rx.isFinite, ry.isFinite, rw.isFinite, rh.isFinite,
          rw > 0.02, rh > 0.02 else { return nil }

    let previewW = CGFloat(roi["previewW"] ?? 0)
    let previewH = CGFloat(roi["previewH"] ?? 0)

    let visX: CGFloat
    let visY: CGFloat
    let visW: CGFloat
    let visH: CGFloat
    if previewW > 1, previewH > 1 {
      let scale = max(previewW / imageWidth, previewH / imageHeight)
      visW = previewW / scale
      visH = previewH / scale
      visX = (imageWidth - visW) * 0.5
      visY = (imageHeight - visH) * 0.5
    } else {
      visX = 0
      visY = 0
      visW = imageWidth
      visH = imageHeight
    }

    let rawX = visX + CGFloat(rx) * visW
    let rawY = visY + CGFloat(ry) * visH
    let rawW = CGFloat(rw) * visW
    let rawH = CGFloat(rh) * visH

    let clampedX = max(0, min(imageWidth - 1, floor(rawX)))
    let clampedY = max(0, min(imageHeight - 1, floor(rawY)))
    let maxW = imageWidth - clampedX
    let maxH = imageHeight - clampedY
    let clampedW = max(0, min(maxW, ceil(rawW)))
    let clampedH = max(0, min(maxH, ceil(rawH)))
    guard clampedW >= 16, clampedH >= 16 else { return nil }
    return CGRect(x: clampedX, y: clampedY, width: clampedW, height: clampedH)
  }

  private static func runVisionOcr(
    cgImage: CGImage,
    languages: [String]
  ) throws -> String {
    var extractedLines: [String] = []
    var ocrError: Error?

    let request = VNRecognizeTextRequest { req, err in
      if let err = err {
        ocrError = err
        return
      }
      let observations = (req.results as? [VNRecognizedTextObservation]) ?? []
      // 按视觉从上到下、同行从左到右排序，过滤低置信度噪点
      let sorted = observations.sorted { a, b in
        let dy = a.boundingBox.midY - b.boundingBox.midY
        if abs(dy) > 0.02 {
          return a.boundingBox.midY > b.boundingBox.midY
        }
        return a.boundingBox.minX < b.boundingBox.minX
      }
      for obs in sorted {
        guard let candidate = obs.topCandidates(1).first else { continue }
        let line = candidate.string.trimmingCharacters(in: .whitespacesAndNewlines)
        if !line.isEmpty && candidate.confidence >= 0.35 {
          extractedLines.append(line)
        }
      }
    }

    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    request.minimumTextHeight = 0.015

    if let supported = try? request.supportedRecognitionLanguages() {
      var filtered: [String] = []
      for lang in languages where supported.contains(lang) && !filtered.contains(lang) {
        filtered.append(lang)
      }
      if !filtered.isEmpty {
        request.recognitionLanguages = filtered
      }
    }

    let handler = VNImageRequestHandler(cgImage: cgImage, orientation: .up, options: [:])
    try handler.perform([request])
    if let err = ocrError {
      throw err
    }
    return extractedLines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
  }

  private func recognizeText(
    in image: UIImage,
    preferredLang: String,
    roi: [String: Double]? = nil,
    result: @escaping FlutterResult
  ) {
    let preferredLocale = mappedVisionLanguage(for: preferredLang)

    ioQueue.async {
      guard let uprightCg = Self.normalizedUpCGImage(from: image) else {
        DispatchQueue.main.async {
          result(["ok": false, "error": "无法读取图片像素"])
        }
        return
      }

      var targetCg = uprightCg
      if let roi = roi,
         let cropRect = Self.computeAspectFillCropRect(
           imageWidth: CGFloat(uprightCg.width),
           imageHeight: CGFloat(uprightCg.height),
           roi: roi
         ),
         let cropped = uprightCg.cropping(to: cropRect) {
        targetCg = cropped
      }

      do {
        // 先严格按当前源语言识别，避免框内混入无关双语误识别；
        // 若为空（例如当前设了中文→英文但用户拍的是纯英文标牌），再自动回退多语兜底。
        var text = try Self.runVisionOcr(cgImage: targetCg, languages: [preferredLocale])
        if text.isEmpty {
          text = try Self.runVisionOcr(
            cgImage: targetCg,
            languages: [preferredLocale, "zh-Hans", "en-US"]
          )
        }
        DispatchQueue.main.async {
          if text.isEmpty {
            result(["ok": false, "error": "未在取景框内识别到文字，请将文字对准绿框后重试"])
          } else {
            result(["ok": true, "text": text])
          }
        }
      } catch {
        DispatchQueue.main.async {
          result(["ok": false, "error": "文字识别异常：\(error.localizedDescription)"])
        }
      }
    }
  }

  // MARK: - 分享 / 设置 / 键盘检测 / 存储 / SHA-256

  private func share(text: String, subject: String, result: @escaping FlutterResult) {
    let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !trimmed.isEmpty, let presenter = topViewController() else {
      result(false)
      return
    }
    let activity = UIActivityViewController(activityItems: [trimmed], applicationActivities: nil)
    activity.setValue(subject, forKey: "subject")
    if let popover = activity.popoverPresentationController {
      popover.sourceView = presenter.view
      popover.sourceRect = CGRect(
        x: presenter.view.bounds.midX,
        y: presenter.view.bounds.midY,
        width: 1,
        height: 1
      )
      popover.permittedArrowDirections = []
    }
    presenter.present(activity, animated: true) {
      result(true)
    }
  }

  private func openAppSettings(result: @escaping FlutterResult) {
    guard let url = URL(string: UIApplication.openSettingsURLString) else {
      result(false)
      return
    }
    UIApplication.shared.open(url, options: [:]) { ok in
      result(ok)
    }
  }

  private func isManggoKeyboardEnabled() -> Bool {
    if let keyboards = UserDefaults.standard.object(forKey: "AppleKeyboards") as? [String] {
      if keyboards.contains(where: { $0.localizedCaseInsensitiveContains("ManggoKeyboard") }) {
        return true
      }
    }
    return false
  }

  private func storageDirectoryPath() -> String? {
    let fm = FileManager.default
    guard let base = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else {
      return nil
    }
    let dir = base.appendingPathComponent("ManggoPro", isDirectory: true)
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    return dir.path
  }

  private func computeSha256(path: String, result: @escaping FlutterResult) {
    ioQueue.async {
      guard !path.isEmpty, let handle = FileHandle(forReadingAtPath: path) else {
        DispatchQueue.main.async { result(nil) }
        return
      }
      defer { try? handle.close() }
      var hasher = SHA256()
      while true {
        let chunk = handle.readData(ofLength: 64 * 1024)
        if chunk.isEmpty { break }
        hasher.update(data: chunk)
      }
      let digest = hasher.finalize().map { String(format: "%02x", $0) }.joined()
      DispatchQueue.main.async { result(digest) }
    }
  }

  private func topViewController() -> UIViewController? {
    let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
    let activeScene = scenes.first { $0.activationState == .foregroundActive } ?? scenes.first
    let root = activeScene?.windows.first(where: { $0.isKeyWindow })?.rootViewController
      ?? activeScene?.windows.first?.rootViewController
    var current = root
    while let presented = current?.presentedViewController {
      current = presented
    }
    return current
  }

  private func mappedLocaleIdentifier(for code: String) -> String {
    switch code.lowercased() {
    case "zh", "zh-cn", "zh-hans": return "zh-CN"
    case "zh-tw", "zh-hant": return "zh-TW"
    case "en": return "en-US"
    case "ja": return "ja-JP"
    case "ko": return "ko-KR"
    case "fr": return "fr-FR"
    case "de": return "de-DE"
    case "es": return "es-ES"
    case "ru": return "ru-RU"
    default: return code.isEmpty ? "en-US" : code
    }
  }

  private func mappedVisionLanguage(for code: String) -> String {
    switch code.lowercased() {
    case "zh", "zh-cn", "zh-hans": return "zh-Hans"
    case "zh-tw", "zh-hant": return "zh-Hant"
    case "en": return "en-US"
    case "ja": return "ja-JP"
    case "ko": return "ko-KR"
    case "fr": return "fr-FR"
    case "de": return "de-DE"
    case "es": return "es-ES"
    case "ru": return "ru-RU"
    default: return "en-US"
    }
  }
}

// MARK: - 相册 / 系统相机代理

extension ManggoPlatformBridge: PHPickerViewControllerDelegate {
  func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
    picker.dismiss(animated: true)
    guard let flutterResult = pendingOcrResult else { return }
    let lang = pendingOcrLang
    pendingOcrResult = nil

    guard let provider = results.first?.itemProvider else {
      flutterResult(["cancelled": true])
      return
    }

    if provider.canLoadObject(ofClass: UIImage.self) {
      provider.loadObject(ofClass: UIImage.self) { [weak self] object, error in
        guard let self = self else { return }
        if let image = object as? UIImage {
          self.recognizeText(in: image, preferredLang: lang, result: flutterResult)
        } else {
          DispatchQueue.main.async {
            flutterResult([
              "ok": false,
              "error": "读取图片失败：\(error?.localizedDescription ?? "格式不支持")",
            ])
          }
        }
      }
    } else if provider.hasItemConformingToTypeIdentifier(UTType.image.identifier) {
      provider.loadDataRepresentation(forTypeIdentifier: UTType.image.identifier) { [weak self] data, error in
        guard let self = self else { return }
        if let data = data, let image = UIImage(data: data) {
          self.recognizeText(in: image, preferredLang: lang, result: flutterResult)
        } else {
          DispatchQueue.main.async {
            flutterResult([
              "ok": false,
              "error": "读取图片失败：\(error?.localizedDescription ?? "格式不支持")",
            ])
          }
        }
      }
    } else {
      flutterResult(["ok": false, "error": "所选内容不是有效图片"])
    }
  }
}

extension ManggoPlatformBridge: UIImagePickerControllerDelegate, UINavigationControllerDelegate {
  func imagePickerControllerDidCancel(_ picker: UIImagePickerController) {
    picker.dismiss(animated: true)
    if let flutterResult = pendingOcrResult {
      pendingOcrResult = nil
      flutterResult(["cancelled": true])
    }
  }

  func imagePickerController(
    _ picker: UIImagePickerController,
    didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]
  ) {
    picker.dismiss(animated: true)
    guard let flutterResult = pendingOcrResult else { return }
    let lang = pendingOcrLang
    pendingOcrResult = nil

    if let image = (info[.editedImage] ?? info[.originalImage]) as? UIImage {
      recognizeText(in: image, preferredLang: lang, result: flutterResult)
    } else {
      flutterResult(["ok": false, "error": "未能获取拍照图片"])
    }
  }
}

private extension CGImagePropertyOrientation {
  init(_ uiOrientation: UIImage.Orientation) {
    switch uiOrientation {
    case .up: self = .up
    case .upMirrored: self = .upMirrored
    case .down: self = .down
    case .downMirrored: self = .downMirrored
    case .left: self = .left
    case .leftMirrored: self = .leftMirrored
    case .right: self = .right
    case .rightMirrored: self = .rightMirrored
    @unknown default: self = .up
    }
  }
}
