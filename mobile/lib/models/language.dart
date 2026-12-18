class Language {
  final String code; // BCP-47，如 'zh' / 'en'
  final String name; // 显示名
  final String flag; // 对应 Flag 组件的内置旗帜 key（见 widgets/flag.dart）

  const Language(this.code, this.name, this.flag);

  static const zh = Language('zh', '中文（简体）', 'cn');
  static const en = Language('en', 'English', 'gb');
  static const ja = Language('ja', '日本語', 'jp');
  static const ko = Language('ko', '한국어', 'kr');
  static const fr = Language('fr', 'Français', 'fr');
  static const de = Language('de', 'Deutsch', 'de');
  static const es = Language('es', 'Español', 'es');
  static const ru = Language('ru', 'Русский', 'ru');

  static const List<Language> common = [zh, en, ja, ko];
  static const List<Language> others = [fr, de, es, ru];

  /// 全量列表，供搜索与过滤使用
  static const List<Language> all = [...common, ...others];

  static const Set<String> _latinCodes = {'en', 'fr', 'de', 'es'};

  /// 按语言码查找，找不到时回退到 [fallback]。
  static Language byCode(String code, {Language fallback = zh}) {
    final lower = code.trim().toLowerCase();
    for (final lang in all) {
      if (lang.code == lower) return lang;
    }
    return fallback;
  }

  /// 基于文字脚本识别输入文本的主语种标签：
  /// 返回 `'ja'` / `'ko'` / `'ru'` / `'zh'` / `'latin'`，无法判断（纯数字/符号）返回 null。
  static String? detectScriptTag(String text) {
    var kana = 0;
    var hangul = 0;
    var cyrillic = 0;
    var cjk = 0;
    var latin = 0;

    for (final rune in text.runes) {
      if ((rune >= 0x3040 && rune <= 0x30FF) ||
          (rune >= 0x31F0 && rune <= 0x31FF)) {
        kana++;
      } else if ((rune >= 0xAC00 && rune <= 0xD7AF) ||
          (rune >= 0x1100 && rune <= 0x11FF) ||
          (rune >= 0x3130 && rune <= 0x318F)) {
        hangul++;
      } else if (rune >= 0x0400 && rune <= 0x04FF) {
        cyrillic++;
      } else if ((rune >= 0x4E00 && rune <= 0x9FFF) ||
          (rune >= 0x3400 && rune <= 0x4DBF)) {
        cjk++;
      } else if ((rune >= 0x0041 && rune <= 0x005A) ||
          (rune >= 0x0061 && rune <= 0x007A) ||
          (rune >= 0x00C0 && rune <= 0x024F)) {
        latin++;
      }
    }

    if (kana > 0) return 'ja';
    if (hangul > 0) return 'ko';
    if (cyrillic > 0 && cyrillic >= latin) return 'ru';
    // 单个汉字信息量约为 3 个拉丁字母，中英混排时据此判断主语种
    if (cjk > 0 && cjk * 3 >= latin) return 'zh';
    if (latin > 0) return 'latin';
    return null;
  }

  static bool _matchesScriptTag(String tag, String langCode) {
    if (tag == 'latin') return _latinCodes.contains(langCode);
    return tag == langCode;
  }

  /// 智能解析翻译方向：
  /// - 若输入文本明显属于目标语言（而非源语言），自动互换源/目标语言；
  /// - 若输入文本属于第三方语种（既非源也非目标，如中→英模式下输入日/韩/俄文），
  ///   自动切换源语言为该语种，目标语言优先保留中文或原目标语言。
  static ({Language from, Language to, bool switched}) resolveSmartDirection(
    String text,
    Language currentFrom,
    Language currentTo,
  ) {
    final tag = detectScriptTag(text);
    if (tag == null) {
      return (from: currentFrom, to: currentTo, switched: false);
    }
    if (_matchesScriptTag(tag, currentFrom.code)) {
      return (from: currentFrom, to: currentTo, switched: false);
    }
    if (_matchesScriptTag(tag, currentTo.code)) {
      return (from: currentTo, to: currentFrom, switched: true);
    }
    final detectedLang = tag == 'latin' ? en : byCode(tag, fallback: currentFrom);
    if (detectedLang.code == currentFrom.code) {
      return (from: currentFrom, to: currentTo, switched: false);
    }
    final target = (currentFrom.code == zh.code || currentTo.code == zh.code)
        ? zh
        : currentTo;
    final resolvedTo = target.code == detectedLang.code ? en : target;
    return (from: detectedLang, to: resolvedTo, switched: true);
  }
}
