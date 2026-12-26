import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

/// 拍照 / 相册 OCR 的返回结果。
class OcrCaptureResult {
  final bool ok;
  final bool cancelled;
  final String? text;
  final String? code;
  final String? error;

  const OcrCaptureResult({
    required this.ok,
    this.cancelled = false,
    this.text,
    this.code,
    this.error,
  });
}

/// 启动系统语音识别的结果。
class SpeechStartResult {
  final bool ok;
  final String? code;
  final String? error;

  const SpeechStartResult({
    required this.ok,
    this.code,
    this.error,
  });
}

/// 剪贴板轻探测结果（仅读 changeCount 与 hasStrings，不触发 iOS 16+ 粘贴弹窗）。
class ClipboardPeek {
  final int changeCount;
  final bool hasStrings;

  const ClipboardPeek({
    required this.changeCount,
    required this.hasStrings,
  });
}

/// 启动画中画悬浮翻译小窗的结果。
class PipStartResult {
  final bool ok;
  final String? error;

  const PipStartResult({required this.ok, this.error});
}

/// 跨平台能力封装：语音播报、语音识别、拍照/相册 OCR、系统分享、输入法设置、本地存储路径。
///
/// Android 侧在 MainActivity.kt、iOS 侧在 AppDelegate.swift 的 `manggo/platform`
/// MethodChannel 中实现；未实现的平台或单测环境会优雅降级，不抛出未捕获异常。
class PlatformService {
  static const MethodChannel _channel = MethodChannel('manggo/platform');

  /// 全局同步的画中画悬浮窗激活状态，供翻译页与设置页共享单一数据源。
  static final ValueNotifier<bool> pipActive = ValueNotifier<bool>(false);

  static bool _handlerInstalled = false;
  static void Function(String text, bool isFinal)? _onSpeechResult;
  static void Function(bool listening, String? error)? _onSpeechState;
  static void Function(bool active)? _onPipState;
  static void Function(String src, String dst, String fromCode, String toCode)?
      _onPipTranslated;
  static void Function(ClipboardPeek peek)? _onClipboardChanged;

  static void _ensureCallHandler() {
    if (_handlerInstalled) return;
    _handlerInstalled = true;
    _channel.setMethodCallHandler((call) async {
      final args = call.arguments is Map
          ? Map<String, dynamic>.from(call.arguments as Map)
          : const <String, dynamic>{};
      switch (call.method) {
        case 'onSpeechResult':
          final text = args['text'] as String? ?? '';
          final isFinal = args['isFinal'] as bool? ?? false;
          _onSpeechResult?.call(text, isFinal);
          break;
        case 'onSpeechState':
          final listening = args['listening'] as bool? ?? false;
          final error = args['error'] as String?;
          _onSpeechState?.call(listening, error);
          break;
        case 'onPipState':
          final active = args['active'] as bool? ?? false;
          pipActive.value = active;
          _onPipState?.call(active);
          break;
        case 'onPipTranslated':
          final src = args['src'] as String? ?? '';
          final dst = args['dst'] as String? ?? '';
          final fromCode = args['from'] as String? ?? 'zh';
          final toCode = args['to'] as String? ?? 'en';
          if (src.isNotEmpty && dst.isNotEmpty) {
            _onPipTranslated?.call(src, dst, fromCode, toCode);
          }
          break;
        case 'onClipboardChanged':
          final count = (args['changeCount'] as num?)?.toInt() ?? 0;
          final hasStrings = args['hasStrings'] as bool? ?? false;
          _onClipboardChanged?.call(
            ClipboardPeek(changeCount: count, hasStrings: hasStrings),
          );
          break;
      }
      return null;
    });
  }

  /// 注册画中画悬浮小窗状态与译文回调。
  static void setPipCallbacks({
    void Function(bool active)? onState,
    void Function(String src, String dst, String fromCode, String toCode)?
        onTranslated,
  }) {
    _ensureCallHandler();
    _onPipState = onState;
    _onPipTranslated = onTranslated;
  }

  static void clearPipCallbacks() {
    _onPipState = null;
    _onPipTranslated = null;
  }

  /// 注册剪贴板变化主动推送回调（原生侧监听 didBecomeActive / pasteboardChanged）。
  static void setClipboardCallback(
    void Function(ClipboardPeek peek)? onChanged,
  ) {
    _ensureCallHandler();
    _onClipboardChanged = onChanged;
  }

  static void clearClipboardCallback() {
    _onClipboardChanged = null;
  }

  /// 注册语音识别实时回调。
  static void setSpeechCallbacks({
    void Function(String text, bool isFinal)? onResult,
    void Function(bool listening, String? error)? onState,
  }) {
    _ensureCallHandler();
    _onSpeechResult = onResult;
    _onSpeechState = onState;
  }

  /// 清理语音识别回调（页面销毁时调用）。
  static void clearSpeechCallbacks() {
    _onSpeechResult = null;
    _onSpeechState = null;
  }

  /// 语音播报（TTS）。[lang] 用 BCP-47，如 en / zh / ja。
  static Future<bool> speak(String text, {String lang = 'en'}) async {
    if (text.trim().isEmpty) return false;
    return _invoke('speak', {'text': text, 'lang': lang});
  }

  /// 停止播报
  static Future<bool> stopSpeak() => _invoke('stopSpeak', const {});

  /// 调起系统分享面板
  static Future<bool> share(String text, {String subject = 'Manggo Pro'}) {
    if (text.trim().isEmpty) return Future.value(false);
    return _invoke('share', {'text': text, 'subject': subject});
  }

  /// 打开系统「输入法 / 应用设置」页，用于启用 Manggo 翻译输入法
  static Future<bool> openImeSettings() => _invoke('openImeSettings', const {});

  /// 打开当前 App 的系统设置页（用于引导开启相机/麦克风/语音识别/键盘权限）
  static Future<bool> openAppSettings() => _invoke('openAppSettings', const {});

  /// 直接弹出输入法切换面板（Android 支持；iOS 由系统键盘地球键切换）
  static Future<bool> showImePicker() => _invoke('showImePicker', const {});

  /// 检测 Manggo 键盘扩展是否已添加到系统键盘列表（未实现平台返回 null）
  static Future<bool?> isKeyboardEnabled() async {
    try {
      return await _channel.invokeMethod<bool>('isKeyboardEnabled', const {});
    } on MissingPluginException {
      return null;
    } on PlatformException {
      return null;
    }
  }

  /// 获取原生持久化存储目录（iOS Application Support / Android filesDir）
  static Future<String?> getStorageDir() async {
    try {
      final path =
          await _channel.invokeMethod<String>('getStorageDir', const {});
      if (path == null || path.trim().isEmpty) return null;
      return path;
    } on MissingPluginException {
      return null;
    } on PlatformException {
      return null;
    }
  }

  // ---------------- 语音输入（系统语音识别） ----------------

  /// 启动系统语音识别，结果通过 [setSpeechCallbacks] 持续推送。
  static Future<SpeechStartResult> startSpeechRecognition({
    required String lang,
  }) async {
    _ensureCallHandler();
    try {
      final map = await _channel.invokeMapMethod<String, dynamic>(
        'startSpeechRecognition',
        {'lang': lang},
      );
      if (map == null) {
        return const SpeechStartResult(
          ok: false,
          code: 'unsupported',
          error: '当前设备暂不支持系统语音识别',
        );
      }
      final ok = map['ok'] as bool? ?? false;
      return SpeechStartResult(
        ok: ok,
        code: map['code'] as String?,
        error: map['error'] as String?,
      );
    } on MissingPluginException {
      return const SpeechStartResult(
        ok: false,
        code: 'unsupported',
        error: '当前平台暂不支持系统语音识别',
      );
    } on PlatformException catch (e) {
      return SpeechStartResult(
        ok: false,
        code: e.code,
        error: e.message ?? '启动语音识别失败',
      );
    }
  }

  /// 停止系统语音识别。
  static Future<bool> stopSpeechRecognition() =>
      _invoke('stopSpeechRecognition', const {});

  // ---------------- 拍照与相册 OCR ----------------

  /// 启动原生相机预览会话。返回 'ready' / 'denied' / 'unavailable' / 'unsupported'。
  static Future<String> cameraStart() async {
    try {
      final map = await _channel.invokeMapMethod<String, dynamic>(
        'cameraStart',
        const {},
      );
      return map?['status'] as String? ?? 'unsupported';
    } on MissingPluginException {
      return 'unsupported';
    } on PlatformException {
      return 'unavailable';
    }
  }

  /// 停止原生相机预览会话。
  static Future<bool> cameraStop() => _invoke('cameraStop', const {});

  /// 切换闪光灯/手电筒，返回切换后的开关状态。
  static Future<bool> cameraToggleTorch() =>
      _invoke('cameraToggleTorch', const {});

  /// 从当前相机拍照并执行原生 OCR 识别。
  /// [roi] 可选，提供相对预览区的归一化裁剪框（x/y/w/h 与 previewW/previewH），
  /// 仅识别绿色取景框内部的文字。
  static Future<OcrCaptureResult> cameraCaptureAndOcr({
    required String lang,
    Map<String, double>? roi,
  }) =>
      _invokeOcr('cameraCaptureAndOcr', {
        'lang': lang,
        if (roi != null) 'roi': roi,
      });

  /// 从系统相册选图并执行原生 OCR 识别。
  static Future<OcrCaptureResult> pickImageAndOcr({
    required String lang,
  }) =>
      _invokeOcr('pickImageAndOcr', {'lang': lang});

  static Future<OcrCaptureResult> _invokeOcr(
    String method,
    Map<String, dynamic> args,
  ) async {
    try {
      final map = await _channel.invokeMapMethod<String, dynamic>(method, args);
      if (map == null) {
        return const OcrCaptureResult(
          ok: false,
          code: 'unsupported',
          error: '当前平台暂不支持原生拍照识别',
        );
      }
      if (map['cancelled'] == true) {
        return const OcrCaptureResult(ok: false, cancelled: true);
      }
      final ok = map['ok'] as bool? ?? false;
      return OcrCaptureResult(
        ok: ok,
        text: map['text'] as String?,
        code: map['code'] as String?,
        error: map['error'] as String?,
      );
    } on MissingPluginException {
      return const OcrCaptureResult(
        ok: false,
        code: 'unsupported',
        error: '当前平台暂不支持原生拍照识别',
      );
    } on PlatformException catch (e) {
      return OcrCaptureResult(
        ok: false,
        code: e.code,
        error: e.message ?? '识别失败',
      );
    }
  }

  // ---------------- 剪贴板轻探测与画中画悬浮翻译小窗 ----------------

  static Future<ClipboardPeek?> peekClipboard() async {
    try {
      final map = await _channel
          .invokeMapMethod<String, dynamic>('peekClipboard', const {});
      if (map == null) return null;
      return ClipboardPeek(
        changeCount: (map['changeCount'] as num?)?.toInt() ?? 0,
        hasStrings: map['hasStrings'] as bool? ?? false,
      );
    } on MissingPluginException {
      return null;
    } on PlatformException {
      return null;
    }
  }

  static Future<bool> pipIsSupported() => _invoke('pipIsSupported', const {});

  static Future<bool> pipIsActive() async {
    final active = await _invoke('pipIsActive', const {});
    pipActive.value = active;
    return active;
  }

  static Future<PipStartResult> pipStart({
    required bool isDark,
    required bool autoTranslate,
  }) async {
    _ensureCallHandler();
    try {
      final map = await _channel.invokeMapMethod<String, dynamic>(
        'pipStart',
        {'isDark': isDark, 'autoTranslate': autoTranslate},
      );
      if (map == null) {
        pipActive.value = false;
        return const PipStartResult(ok: false, error: '当前平台暂不支持画中画悬浮窗');
      }
      final ok = map['ok'] as bool? ?? false;
      final active = (map['active'] as bool?) ?? ok;
      pipActive.value = ok && active;
      return PipStartResult(
        ok: ok,
        error: map['error'] as String?,
      );
    } on MissingPluginException {
      pipActive.value = false;
      return const PipStartResult(ok: false, error: '当前平台暂不支持画中画悬浮窗');
    } on PlatformException catch (e) {
      pipActive.value = false;
      return PipStartResult(
        ok: false,
        error: e.message ?? '无法启动画中画悬浮窗',
      );
    }
  }

  static Future<bool> pipStop() async {
    final ok = await _invoke('pipStop', const {});
    pipActive.value = false;
    return ok;
  }

  static Future<bool> pipUpdateText({
    required String src,
    required String dst,
    bool? isDark,
  }) =>
      _invoke('pipUpdateText', {
        'src': src,
        'dst': dst,
        if (isDark != null) 'isDark': isDark,
      });

  static Future<bool> pipUpdateOptions({
    required bool isDark,
    required bool autoTranslate,
  }) =>
      _invoke('pipUpdateOptions', {
        'isDark': isDark,
        'autoTranslate': autoTranslate,
      });

  // ---------------- 在线更新 ----------------

  /// 当前安装包版本。返回 (versionCode, versionName)，取不到时返回 null。
  static Future<({int code, String name})?> appVersion() async {
    try {
      final map = await _channel
          .invokeMapMethod<String, dynamic>('appVersion', const {});
      if (map == null) return null;
      return (
        code: (map['versionCode'] as num?)?.toInt() ?? 0,
        name: map['versionName'] as String? ?? '',
      );
    } on MissingPluginException {
      return null;
    } on PlatformException {
      return null;
    }
  }

  /// 计算文件 SHA-256（原生流式计算，避免把几十 MB 读进内存）
  static Future<String?> sha256(String path) async {
    try {
      return await _channel.invokeMethod<String>('sha256', {'path': path});
    } on MissingPluginException {
      return null;
    } on PlatformException {
      return null;
    }
  }

  /// 是否已允许「安装未知应用」
  static Future<bool> canInstallPackages() =>
      _invoke('canInstallPackages', const {});

  /// 跳系统设置让用户授权安装未知应用
  static Future<bool> openInstallPermission() =>
      _invoke('openInstallPermission', const {});

  /// 拉起系统安装器。返回 'ok' / 'need_permission' / null(失败)
  static Future<String?> installApk(String path) async {
    try {
      return await _channel.invokeMethod<String>('installApk', {'path': path});
    } on MissingPluginException {
      return null;
    } on PlatformException {
      return null;
    }
  }

  static Future<bool> _invoke(String method, Map<String, dynamic> args) async {
    try {
      final ok = await _channel.invokeMethod<bool>(method, args);
      return ok ?? false;
    } on MissingPluginException {
      return false;
    } on PlatformException {
      return false;
    }
  }
}
