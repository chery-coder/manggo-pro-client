import 'package:flutter/foundation.dart';
import 'package:manggo_pro/services/local_storage.dart';

/// 生词本条目
class VocabEntry {
  VocabEntry({
    required this.word,
    required this.meaning,
    this.lang = 'en',
    this.starred = false,
    int? createdAtMs,
  }) : createdAtMs = createdAtMs ?? DateTime.now().millisecondsSinceEpoch;

  final String word;
  final String meaning;

  /// 词条本身的 BCP-47 语言码（播报时按真实语言朗读）
  final String lang;

  /// 是否标记为「重点复习」
  bool starred;

  final int createdAtMs;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'word': word,
        'meaning': meaning,
        'lang': lang,
        'starred': starred,
        'createdAtMs': createdAtMs,
      };

  static VocabEntry? fromJson(Object? raw) {
    if (raw is! Map) return null;
    final map = Map<String, dynamic>.from(raw);
    final word = (map['word'] as String? ?? '').trim();
    if (word.isEmpty) return null;
    final meaning = (map['meaning'] as String? ?? '').trim();
    final lang = (map['lang'] as String? ?? '').trim();
    return VocabEntry(
      word: word,
      meaning: meaning.isEmpty ? '（暂无释义）' : meaning,
      lang: lang.isEmpty ? _guessLang(word) : lang,
      starred: map['starred'] as bool? ?? false,
      createdAtMs: (map['createdAtMs'] as num?)?.toInt() ??
          DateTime.now().millisecondsSinceEpoch,
    );
  }

  static String _guessLang(String text) {
    for (final rune in text.runes) {
      if ((rune >= 0x4E00 && rune <= 0x9FFF) ||
          (rune >= 0x3400 && rune <= 0x4DBF)) {
        return 'zh';
      }
      if ((rune >= 0x3040 && rune <= 0x30FF)) {
        return 'ja';
      }
      if (rune >= 0xAC00 && rune <= 0xD7AF) {
        return 'ko';
      }
    }
    return 'en';
  }
}

/// 全局生词本（单一数据源 + 本地 JSON 持久化）。
///
/// 不再预置写死的静态示例词条，完全随用户在翻译/拍照/历史页的收藏与删除动态变化。
class VocabStore {
  VocabStore._();

  static const String _fileName = 'vocab.json';

  /// 词表变更会通知所有监听方（翻译页的星标、生词本页的列表）
  static final ValueNotifier<List<VocabEntry>> entries =
      ValueNotifier<List<VocabEntry>>(<VocabEntry>[]);

  static Future<void> init() async {
    final data = await LocalStorage.readJson(_fileName);
    if (data is! List) return;
    final loaded = <VocabEntry>[];
    for (final item in data) {
      final parsed = VocabEntry.fromJson(item);
      if (parsed != null) loaded.add(parsed);
    }
    entries.value = loaded;
  }

  static bool contains(String word) {
    final key = word.trim();
    if (key.isEmpty) return false;
    return entries.value.any((e) => e.word == key);
  }

  /// 已存在则移出，否则插入到顶部。返回操作后是否在生词本里。
  static bool toggle({
    required String word,
    required String meaning,
    String? lang,
  }) {
    final key = word.trim();
    if (key.isEmpty) return false;
    final list = List<VocabEntry>.of(entries.value);
    final index = list.indexWhere((e) => e.word == key);
    if (index >= 0) {
      list.removeAt(index);
      entries.value = list;
      _persist();
      return false;
    }
    list.insert(
      0,
      VocabEntry(
        word: key,
        meaning: meaning.trim().isEmpty ? '（暂无释义）' : meaning.trim(),
        lang: (lang == null || lang.trim().isEmpty)
            ? VocabEntry._guessLang(key)
            : lang.trim(),
      ),
    );
    entries.value = list;
    _persist();
    return true;
  }

  /// 删除指定词条，返回 (原索引, 词条) 以便支持撤销。
  static ({int index, VocabEntry entry})? remove(String word) {
    final key = word.trim();
    final list = List<VocabEntry>.of(entries.value);
    final idx = list.indexWhere((e) => e.word == key);
    if (idx < 0) return null;
    final removed = list.removeAt(idx);
    entries.value = list;
    _persist();
    return (index: idx, entry: removed);
  }

  /// 撤销删除时按原位置插回。
  static void insertAt(int index, VocabEntry entry) {
    final list = List<VocabEntry>.of(entries.value)
      ..removeWhere((e) => e.word == entry.word);
    final safeIndex = index.clamp(0, list.length);
    list.insert(safeIndex, entry);
    entries.value = list;
    _persist();
  }

  /// 切换重点复习标记，返回切换后的状态；词条不存在返回 false。
  static bool toggleStar(String word) {
    final key = word.trim();
    final list = List<VocabEntry>.of(entries.value);
    final index = list.indexWhere((e) => e.word == key);
    if (index < 0) return false;
    list[index].starred = !list[index].starred;
    entries.value = list;
    _persist();
    return list[index].starred;
  }

  /// 清空生词本。
  static void clear() {
    if (entries.value.isEmpty) return;
    entries.value = <VocabEntry>[];
    _persist();
  }

  static void resetForTest() {
    entries.value = <VocabEntry>[];
  }

  static void _persist() {
    LocalStorage.writeJson(
      _fileName,
      entries.value.map((e) => e.toJson()).toList(growable: false),
    );
  }
}
