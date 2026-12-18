import 'package:flutter/foundation.dart';
import 'package:manggo_pro/services/local_storage.dart';

/// 单条翻译历史记录
class HistoryEntry {
  HistoryEntry({
    required this.id,
    required this.src,
    required this.dst,
    required this.fromCode,
    required this.toCode,
    required this.createdAtMs,
  });

  final String id;
  final String src;
  final String dst;
  final String fromCode;
  final String toCode;
  final int createdAtMs;

  DateTime get createdAt => DateTime.fromMillisecondsSinceEpoch(createdAtMs);

  Map<String, dynamic> toJson() => <String, dynamic>{
        'id': id,
        'src': src,
        'dst': dst,
        'fromCode': fromCode,
        'toCode': toCode,
        'createdAtMs': createdAtMs,
      };

  static HistoryEntry? fromJson(Object? raw) {
    if (raw is! Map) return null;
    final map = Map<String, dynamic>.from(raw);
    final src = (map['src'] as String? ?? '').trim();
    final dst = (map['dst'] as String? ?? '').trim();
    if (src.isEmpty || dst.isEmpty) return null;
    final createdAtMs = (map['createdAtMs'] as num?)?.toInt() ??
        DateTime.now().millisecondsSinceEpoch;
    final id = (map['id'] as String? ?? '').trim();
    return HistoryEntry(
      id: id.isEmpty ? '$createdAtMs-${src.hashCode}' : id,
      src: src,
      dst: dst,
      fromCode: (map['fromCode'] as String? ?? 'zh').trim(),
      toCode: (map['toCode'] as String? ?? 'en').trim(),
      createdAtMs: createdAtMs,
    );
  }
}

/// 全局翻译历史（单一数据源 + 本地 JSON 持久化）。
///
/// 只记录成功翻译的结果（失败不写入），支持单条删除、撤销与清空。
class HistoryStore {
  HistoryStore._();

  static const String _fileName = 'history.json';
  static const int _maxEntries = 200;
  static int _seq = 0;

  static final ValueNotifier<List<HistoryEntry>> entries =
      ValueNotifier<List<HistoryEntry>>(<HistoryEntry>[]);

  static Future<void> init() async {
    final data = await LocalStorage.readJson(_fileName);
    if (data is! List) return;
    final loaded = <HistoryEntry>[];
    for (final item in data) {
      final parsed = HistoryEntry.fromJson(item);
      if (parsed != null) loaded.add(parsed);
    }
    entries.value = loaded;
  }

  /// 写入一条成功翻译记录；同源文+语言对已存在时移到顶部并更新译文与时间。
  static HistoryEntry? add({
    required String src,
    required String dst,
    required String fromCode,
    required String toCode,
  }) {
    final cleanSrc = src.trim();
    final cleanDst = dst.trim();
    if (cleanSrc.isEmpty || cleanDst.isEmpty) return null;

    final now = DateTime.now().millisecondsSinceEpoch;
    _seq += 1;
    final entry = HistoryEntry(
      id: '$now-$_seq',
      src: cleanSrc,
      dst: cleanDst,
      fromCode: fromCode,
      toCode: toCode,
      createdAtMs: now,
    );

    final list = List<HistoryEntry>.of(entries.value)
      ..removeWhere(
        (e) =>
            e.src == cleanSrc &&
            e.fromCode == fromCode &&
            e.toCode == toCode,
      );
    list.insert(0, entry);
    if (list.length > _maxEntries) {
      list.removeRange(_maxEntries, list.length);
    }
    entries.value = list;
    _persist();
    return entry;
  }

  /// 删除指定 ID 的记录，返回 (原索引, 记录) 以便支持撤销。
  static ({int index, HistoryEntry entry})? removeById(String id) {
    final list = List<HistoryEntry>.of(entries.value);
    final idx = list.indexWhere((e) => e.id == id);
    if (idx < 0) return null;
    final removed = list.removeAt(idx);
    entries.value = list;
    _persist();
    return (index: idx, entry: removed);
  }

  /// 撤销删除时按原位置插回。
  static void insertAt(int index, HistoryEntry entry) {
    final list = List<HistoryEntry>.of(entries.value)
      ..removeWhere((e) => e.id == entry.id);
    final safeIndex = index.clamp(0, list.length);
    list.insert(safeIndex, entry);
    entries.value = list;
    _persist();
  }

  /// 清空全部历史记录。
  static void clear() {
    if (entries.value.isEmpty) return;
    entries.value = <HistoryEntry>[];
    _persist();
  }

  static void resetForTest() {
    entries.value = <HistoryEntry>[];
  }

  static void _persist() {
    LocalStorage.writeJson(
      _fileName,
      entries.value.map((e) => e.toJson()).toList(growable: false),
    );
  }
}
