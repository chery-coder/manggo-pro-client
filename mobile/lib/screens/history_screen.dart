import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:manggo_pro/app_theme.dart';
import 'package:manggo_pro/models/language.dart';
import 'package:manggo_pro/services/app_settings.dart';
import 'package:manggo_pro/services/history_store.dart';
import 'package:manggo_pro/services/platform_service.dart';
import 'package:manggo_pro/services/vocab_store.dart';

enum _HistoryFilter { all, zhToEn, enToZh }

class HistoryScreen extends StatefulWidget {
  /// 点某条记录时把原文/译文与语言对送回翻译页（由 main.dart 注入）
  final void Function(
    String src,
    String dst,
    String fromCode,
    String toCode,
  )? onOpen;

  const HistoryScreen({super.key, this.onOpen});

  @override
  State<HistoryScreen> createState() => _HistoryScreenState();
}

class _HistoryScreenState extends State<HistoryScreen> {
  final TextEditingController _searchController = TextEditingController();
  String _query = '';
  _HistoryFilter _filter = _HistoryFilter.all;

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  void _toast(String message, {SnackBarAction? action}) {
    final messenger = ScaffoldMessenger.maybeOf(context);
    if (messenger == null) return;
    messenger.hideCurrentSnackBar();
    messenger.showSnackBar(SnackBar(
      content: Text(message),
      action: action,
      duration: Duration(milliseconds: action != null ? 2600 : 1400),
      behavior: SnackBarBehavior.floating,
    ));
  }

  void _deleteEntry(HistoryEntry entry) {
    final removed = HistoryStore.removeById(entry.id);
    if (removed == null) return;
    _toast(
      '已删除该条历史记录',
      action: SnackBarAction(
        label: '撤销',
        onPressed: () => HistoryStore.insertAt(removed.index, removed.entry),
      ),
    );
  }

  Future<void> _confirmClear() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('清空历史记录'),
        content: const Text('确定删除全部本地翻译历史吗？此操作无法恢复。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('取消'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            style: TextButton.styleFrom(
              foregroundColor: Theme.of(dialogContext).colorScheme.error,
            ),
            child: const Text('清空'),
          ),
        ],
      ),
    );
    if (confirmed == true) {
      HistoryStore.clear();
      if (mounted) _toast('已清空全部历史记录');
    }
  }

  Future<void> _speak(String text, String lang) async {
    if (!AppSettings.speechEnabled.value) {
      _toast('语音播报已在设置中关闭');
      return;
    }
    final ok = await PlatformService.speak(text, lang: lang);
    if (!ok && mounted) {
      _toast('当前设备不支持语音播报');
    }
  }

  Future<void> _copy(String text) async {
    await Clipboard.setData(ClipboardData(text: text));
    final peek = await PlatformService.peekClipboard();
    if (peek != null) {
      AppSettings.setLastHandledClipboardCount(peek.changeCount);
    }
    if (mounted) _toast('已复制');
  }

  void _toggleVocab(HistoryEntry entry) {
    final added = VocabStore.toggle(
      word: entry.dst,
      meaning: entry.src,
      lang: entry.toCode,
    );
    _toast(added ? '已加入生词本' : '已从生词本移除');
  }

  String _dateGroupLabel(DateTime dt) {
    final now = DateTime.now();
    if (now.year == dt.year && now.month == dt.month && now.day == dt.day) {
      return '今天';
    }
    final yesterday = now.subtract(const Duration(days: 1));
    if (yesterday.year == dt.year &&
        yesterday.month == dt.month &&
        yesterday.day == dt.day) {
      return '昨天';
    }
    return '${dt.month.toString().padLeft(2, '0')}月${dt.day.toString().padLeft(2, '0')}日';
  }

  String _formatClock(DateTime dt) {
    final hh = dt.hour.toString().padLeft(2, '0');
    final mm = dt.minute.toString().padLeft(2, '0');
    return '$hh:$mm';
  }

  List<HistoryEntry> _applyFilters(List<HistoryEntry> items) {
    final q = _query.trim().toLowerCase();
    return items.where((e) {
      if (_filter == _HistoryFilter.zhToEn &&
          !(e.fromCode.startsWith('zh') && e.toCode.startsWith('en'))) {
        return false;
      }
      if (_filter == _HistoryFilter.enToZh &&
          !(e.fromCode.startsWith('en') && e.toCode.startsWith('zh'))) {
        return false;
      }
      if (q.isNotEmpty) {
        return e.src.toLowerCase().contains(q) ||
            e.dst.toLowerCase().contains(q);
      }
      return true;
    }).toList(growable: false);
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final topInset = MediaQuery.of(context).padding.top;
    final muted = Manggo.textMutedOf(isDark);

    return ValueListenableBuilder<List<HistoryEntry>>(
      valueListenable: HistoryStore.entries,
      builder: (context, allItems, _) {
        return ValueListenableBuilder<List<VocabEntry>>(
          valueListenable: VocabStore.entries,
          builder: (context, _, __) {
            final filtered = _applyFilters(allItems);
            final grouped = <Widget>[];
            String? currentGroup;
            for (final entry in filtered) {
              final g = _dateGroupLabel(entry.createdAt);
              if (g != currentGroup) {
                currentGroup = g;
                grouped.add(
                  Padding(
                    padding: EdgeInsets.only(
                        top: grouped.isEmpty ? 4 : 12, bottom: 8),
                    child: Text(
                      g,
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w500,
                        color: muted,
                      ),
                    ),
                  ),
                );
              }
              grouped.add(_item(context, entry, isDark));
            }

            return SingleChildScrollView(
              keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
              padding: EdgeInsets.fromLTRB(16, 12 + topInset, 16, 20),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // 顶部标题栏
                  SizedBox(
                    height: 40,
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.center,
                      children: [
                        Text(
                          '历史记录',
                          style: TextStyle(
                            fontSize: 20,
                            fontWeight: FontWeight.w600,
                            color: Manggo.textPrimaryOf(isDark),
                          ),
                        ),
                        if (allItems.isNotEmpty) ...[
                          const SizedBox(width: 8),
                          Text(
                            '${allItems.length} 条',
                            style: TextStyle(
                              fontSize: 12,
                              color: muted,
                              fontFeatures: const [
                                FontFeature.tabularFigures()
                              ],
                            ),
                          ),
                        ],
                        const Spacer(),
                        if (allItems.isNotEmpty)
                          TextButton(
                            onPressed: _confirmClear,
                            style: TextButton.styleFrom(
                              foregroundColor: muted,
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 8, vertical: 6),
                              minimumSize: Size.zero,
                              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                            ),
                            child: const Text('清空',
                                style: TextStyle(fontSize: 13)),
                          ),
                      ],
                    ),
                  ),

                  if (allItems.isNotEmpty) ...[
                    const SizedBox(height: 10),
                    // 40px 搜索框
                    Container(
                      height: 40,
                      padding: const EdgeInsets.symmetric(horizontal: 12),
                      decoration: BoxDecoration(
                        color: Manggo.raisedBgOf(isDark),
                        border: Border.all(color: Manggo.lineOf(isDark)),
                        borderRadius:
                            BorderRadius.circular(Manggo.radiusControl),
                      ),
                      child: Row(
                        children: [
                          Icon(Icons.search_rounded, size: 17, color: muted),
                          const SizedBox(width: 8),
                          Expanded(
                            child: TextField(
                              controller: _searchController,
                              onChanged: (v) => setState(() => _query = v),
                              keyboardAppearance:
                                  isDark ? Brightness.dark : Brightness.light,
                              style: TextStyle(
                                fontSize: 13.5,
                                color: Manggo.textPrimaryOf(isDark),
                              ),
                              decoration: InputDecoration(
                                hintText: '搜索原文或译文',
                                hintStyle:
                                    TextStyle(fontSize: 13.5, color: muted),
                                border: InputBorder.none,
                                isCollapsed: true,
                              ),
                            ),
                          ),
                          if (_query.isNotEmpty)
                            GestureDetector(
                              onTap: () {
                                _searchController.clear();
                                setState(() => _query = '');
                              },
                              child: Icon(Icons.close_rounded,
                                  size: 16, color: muted),
                            ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 10),
                    // 筛选条
                    Row(
                      children: [
                        _filterChip('全部', _HistoryFilter.all, isDark),
                        const SizedBox(width: 6),
                        _filterChip('中 → 英', _HistoryFilter.zhToEn, isDark),
                        const SizedBox(width: 6),
                        _filterChip('英 → 中', _HistoryFilter.enToZh, isDark),
                      ],
                    ),
                  ],

                  const SizedBox(height: 12),

                  if (allItems.isEmpty)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 64),
                      child: Center(
                        child: Column(
                          children: [
                            Icon(Icons.schedule_rounded,
                                size: 36, color: muted),
                            const SizedBox(height: 12),
                            Text(
                              '暂无翻译历史\n翻译成功后会自动保存在这里',
                              textAlign: TextAlign.center,
                              style: TextStyle(
                                color: muted,
                                fontSize: 13.5,
                                height: 1.6,
                              ),
                            ),
                          ],
                        ),
                      ),
                    )
                  else if (filtered.isEmpty)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 48),
                      child: Center(
                        child: Text(
                          '没有匹配的历史记录',
                          style: TextStyle(color: muted, fontSize: 13.5),
                        ),
                      ),
                    )
                  else
                    ...grouped,
                ],
              ),
            );
          },
        );
      },
    );
  }

  Widget _filterChip(String label, _HistoryFilter value, bool isDark) {
    final active = _filter == value;
    return GestureDetector(
      onTap: () => setState(() => _filter = value),
      child: Container(
        height: 28,
        padding: const EdgeInsets.symmetric(horizontal: 10),
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: active
              ? Manggo.accentSoftOf(isDark)
              : Manggo.raisedBgOf(isDark),
          border: Border.all(
            color: active
                ? Manggo.accentBorderOf(isDark)
                : Manggo.lineOf(isDark),
          ),
          borderRadius: BorderRadius.circular(7),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w500,
            color: active
                ? Manggo.accentInkOf(isDark)
                : Manggo.textSecondaryOf(isDark),
          ),
        ),
      ),
    );
  }

  Widget _item(BuildContext context, HistoryEntry entry, bool isDark) {
    final fromName = Language.byCode(entry.fromCode, fallback: Language.zh).name;
    final toName = Language.byCode(entry.toCode, fallback: Language.en).name;
    final favorited = VocabStore.contains(entry.dst);
    final muted = Manggo.textMutedOf(isDark);

    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Dismissible(
        key: ValueKey('history-${entry.id}'),
        direction: DismissDirection.endToStart,
        onDismissed: (_) => _deleteEntry(entry),
        background: Container(
          alignment: Alignment.centerRight,
          padding: const EdgeInsets.only(right: 20),
          decoration: BoxDecoration(
            color: Manggo.dangerOf(isDark),
            borderRadius: BorderRadius.circular(Manggo.radiusCard),
          ),
          child: const Icon(Icons.delete_outline_rounded, color: Colors.white),
        ),
        child: Material(
          color: Manggo.cardBgOf(isDark),
          borderRadius: BorderRadius.circular(Manggo.radiusCard),
          child: InkWell(
            borderRadius: BorderRadius.circular(Manggo.radiusCard),
            onTap: widget.onOpen == null
                ? null
                : () => widget.onOpen!(
                      entry.src,
                      entry.dst,
                      entry.fromCode,
                      entry.toCode,
                    ),
            child: Container(
              padding: const EdgeInsets.fromLTRB(14, 10, 10, 12),
              decoration: BoxDecoration(
                border: Border.all(color: Manggo.lineOf(isDark)),
                borderRadius: BorderRadius.circular(Manggo.radiusCard),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // 顶部元信息 + 紧凑行内操作图标（移除底部冗余 40px 按钮行）
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          '$fromName → $toName  ${_formatClock(entry.createdAt)}',
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: 11.5,
                            color: muted,
                            fontFeatures: const [FontFeature.tabularFigures()],
                          ),
                        ),
                      ),
                      _miniAction(
                        icon: Icons.volume_up_outlined,
                        tooltip: '播报译文',
                        color: muted,
                        onTap: () => _speak(entry.dst, entry.toCode),
                      ),
                      _miniAction(
                        icon: Icons.content_copy_outlined,
                        tooltip: '复制',
                        color: muted,
                        onTap: () => _copy(entry.dst),
                      ),
                      _miniAction(
                        icon: favorited
                            ? Icons.star_rounded
                            : Icons.star_border_rounded,
                        tooltip: favorited ? '取消收藏' : '加入生词本',
                        color: favorited ? Manggo.accentOf(isDark) : muted,
                        onTap: () => _toggleVocab(entry),
                      ),
                      _miniAction(
                        icon: Icons.delete_outline_rounded,
                        tooltip: '删除',
                        color: muted,
                        onTap: () => _deleteEntry(entry),
                      ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Padding(
                    padding: const EdgeInsets.only(right: 4),
                    child: Text(
                      entry.src,
                      style: TextStyle(
                        fontSize: 13.5,
                        height: 1.5,
                        color: Manggo.textSecondaryOf(isDark),
                      ),
                    ),
                  ),
                  const SizedBox(height: 4),
                  Padding(
                    padding: const EdgeInsets.only(right: 4),
                    child: Text(
                      entry.dst,
                      style: TextStyle(
                        fontSize: 14.5,
                        fontWeight: FontWeight.w500,
                        height: 1.55,
                        color: Manggo.textPrimaryOf(isDark),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _miniAction({
    required IconData icon,
    required String tooltip,
    required Color color,
    required VoidCallback onTap,
  }) {
    return Tooltip(
      message: tooltip,
      child: InkResponse(
        onTap: onTap,
        radius: 16,
        child: SizedBox(
          width: 28,
          height: 28,
          child: Icon(icon, size: 16, color: color),
        ),
      ),
    );
  }
}
