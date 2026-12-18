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

  static void setDefaultLanguages(Language from, Language to) {
    defaultFromLang.value = from;
    defaultToLang.value = to;
    _persist();
  }

  static void resetForTest() {
    themeMode.value = ThemeMode.system;
    speechEnabled.value = true;
    defaultFromLang.value = Language.zh;
    defaultToLang.value = Language.en;
  }

  static void _persist() {
    LocalStorage.writeJson(_fileName, <String, dynamic>{
      'themeMode': _serializeThemeMode(themeMode.value),
      'speechEnabled': speechEnabled.value,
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
