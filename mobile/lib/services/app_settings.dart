import 'package:flutter/material.dart';
import 'package:manggo_pro/models/language.dart';
import 'package:manggo_pro/services/local_storage.dart';

/// 全局应用设置（内存响应 + 本地 JSON 持久化）。
class AppSettings {
  AppSettings._();

  static const String _fileName = 'settings.json';

  /// 外观模式：跟随系统 / 浅色 / 深色
  static final ValueNotifier<ThemeMode> themeMode =
      ValueNotifier<ThemeMode>(ThemeMode.system);

  /// 语音播报总开关，设置页与各处的喇叭按钮共享同一份状态
  static final ValueNotifier<bool> speechEnabled = ValueNotifier<bool>(true);

  /// 从其他 App 复制文本后，切回主 App 时是否弹出「是否翻译剪贴板」提示条
  static final ValueNotifier<bool> clipboardTranslateEnabled =
      ValueNotifier<bool>(true);

  /// 画中画悬浮翻译小窗检测到新复制时是否自动翻译（关=先提示，点小窗 ▶ 再翻译；开=直接自动翻译）
  static final ValueNotifier<bool> pipAutoTranslate =
      ValueNotifier<bool>(false);

  /// 已处理/忽略过的剪贴板 changeCount（跨冷启动持久化，避免外部复制后再打开 App 被吞掉）
  static int lastHandledClipboardCount = -1;

  /// 默认翻译语言对
  static final ValueNotifier<Language> defaultFromLang =
      ValueNotifier<Language>(Language.zh);
  static final ValueNotifier<Language> defaultToLang =
      ValueNotifier<Language>(Language.en);

  static Future<void> init() async {
    final data = await LocalStorage.readJson(_fileName);
    if (data is! Map) return;
    final map = Map<String, dynamic>.from(data);

    final themeRaw = map['themeMode'] as String?;
    themeMode.value = _parseThemeMode(themeRaw);

    final speechRaw = map['speechEnabled'];
    if (speechRaw is bool) {
      speechEnabled.value = speechRaw;
    }

    final clipRaw = map['clipboardTranslateEnabled'];
    if (clipRaw is bool) {
      clipboardTranslateEnabled.value = clipRaw;
    }

    final pipAutoRaw = map['pipAutoTranslate'];
    if (pipAutoRaw is bool) {
      pipAutoTranslate.value = pipAutoRaw;
    }

    final clipCountRaw = map['lastHandledClipboardCount'];
    if (clipCountRaw is int) {
      lastHandledClipboardCount = clipCountRaw;
    }

    final fromCode = map['defaultFromLang'] as String?;
    if (fromCode != null && fromCode.isNotEmpty) {
      defaultFromLang.value = Language.byCode(fromCode, fallback: Language.zh);
    }

    final toCode = map['defaultToLang'] as String?;
    if (toCode != null && toCode.isNotEmpty) {
      defaultToLang.value = Language.byCode(toCode, fallback: Language.en);
    }
  }

  static void setThemeMode(ThemeMode mode) {
    if (themeMode.value == mode) return;
    themeMode.value = mode;
    _persist();
  }

  static void setSpeechEnabled(bool enabled) {
    if (speechEnabled.value == enabled) return;
    speechEnabled.value = enabled;
    _persist();
  }

  static void setClipboardTranslateEnabled(bool enabled) {
    if (clipboardTranslateEnabled.value == enabled) return;
    clipboardTranslateEnabled.value = enabled;
    _persist();
  }

  static void setPipAutoTranslate(bool enabled) {
    if (pipAutoTranslate.value == enabled) return;
    pipAutoTranslate.value = enabled;
    _persist();
  }

  static void setLastHandledClipboardCount(int count) {
    if (lastHandledClipboardCount == count) return;
    lastHandledClipboardCount = count;
    _persist();
  }

  static void setDefaultLanguages(Language from, Language to) {
    defaultFromLang.value = from;
    defaultToLang.value = to;
    _persist();
  }

  static void resetForTest() {
    themeMode.value = ThemeMode.system;
    speechEnabled.value = true;
    clipboardTranslateEnabled.value = true;
    pipAutoTranslate.value = false;
    lastHandledClipboardCount = -1;
    defaultFromLang.value = Language.zh;
    defaultToLang.value = Language.en;
  }

  static void _persist() {
    LocalStorage.writeJson(_fileName, <String, dynamic>{
      'themeMode': _serializeThemeMode(themeMode.value),
      'speechEnabled': speechEnabled.value,
      'clipboardTranslateEnabled': clipboardTranslateEnabled.value,
      'pipAutoTranslate': pipAutoTranslate.value,
      'lastHandledClipboardCount': lastHandledClipboardCount,
      'defaultFromLang': defaultFromLang.value.code,
      'defaultToLang': defaultToLang.value.code,
    });
  }

  static ThemeMode _parseThemeMode(String? raw) {
    switch (raw) {
      case 'light':
        return ThemeMode.light;
      case 'dark':
        return ThemeMode.dark;
      case 'system':
      default:
        return ThemeMode.system;
    }
  }

  static String _serializeThemeMode(ThemeMode mode) {
    switch (mode) {
      case ThemeMode.light:
        return 'light';
      case ThemeMode.dark:
        return 'dark';
      case ThemeMode.system:
        return 'system';
    }
  }
}
