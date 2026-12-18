import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';
import 'package:manggo_pro/models/language.dart';
import 'package:manggo_pro/services/app_settings.dart';
import 'package:manggo_pro/services/history_store.dart';
import 'package:manggo_pro/services/platform_service.dart';
import 'package:manggo_pro/services/vocab_store.dart';

class HistoryScreen extends StatelessWidget {
  /// 点某条记录时把原文/译文与语言对送回翻译页（由 main.dart 注入）
  final void Function(
    String src,
    String dst,
    String fromCode,
    String toCode,
  )? onOpen;

  const HistoryScreen({super.key, this.onOpen});

  void _toast(BuildContext context, String message, {SnackBarAction? action}) {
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

  void _deleteEntry(BuildContext context, HistoryEntry entry) {
    final removed = HistoryStore.removeById(entry.id);
    if (removed == null) return;
    _toast(
      context,
      '已删除该条历史记录',
      action: SnackBarAction(
        label: '撤销',
        onPressed: () => HistoryStore.insertAt(removed.index, removed.entry),
      ),
    );
  }

  Future<void> _confirmClear(BuildContext context) async {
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
      if (context.mounted) _toast(context, '已清空全部历史记录');
    }
  }

  Future<void> _speak(BuildContext context, String text, String lang) async {
    if (!AppSettings.speechEnabled.value) {
      _toast(context, '语音播报已在设置中关闭');
      return;
    }
    final ok = await PlatformService.speak(text, lang: lang);
    if (!ok && context.mounted) {
      _toast(context, '当前设备不支持语音播报');
    }
  }

  void _toggleVocab(BuildContext context, HistoryEntry entry) {
    final added = VocabStore.toggle(
      word: entry.dst,
      meaning: entry.src,
      lang: entry.toCode,
    );
    _toast(context, added ? '已加入生词本' : '已从生词本移除');
  }

  String _formatTime(DateTime dt) {
    final now = DateTime.now();
    final diff = now.difference(dt);
    if (diff.inSeconds < 60) return '刚刚';
    if (diff.inMinutes < 60) return '${diff.inMinutes} 分钟前';
    final hh = dt.hour.toString().padLeft(2, '0');
    final mm = dt.minute.toString().padLeft(2, '0');
    final isToday =
        now.year == dt.year && now.month == dt.month && now.day == dt.day;
    if (isToday) return '今天 $hh:$mm';
    final yesterday = now.subtract(const Duration(days: 1));
    final isYesterday = yesterday.year == dt.year &&
        yesterday.month == dt.month &&
        yesterday.day == dt.day;
    if (isYesterday) return '昨天 $hh:$mm';
    return '${dt.month.toString().padLeft(2, '0')}-${dt.day.toString().padLeft(2, '0')} $hh:$mm';
  }

  @override
  Widget build(BuildContext context) {
    final topInset = MediaQuery.of(context).padding.top;
    return ValueListenableBuilder<List<HistoryEntry>>(
      valueListenable: HistoryStore.entries,
      builder: (context, items, _) {
        return ValueListenableBuilder<List<VocabEntry>>(
          valueListenable: VocabStore.entries,
          builder: (context, _, __) {
            return SingleChildScrollView(
              padding: EdgeInsets.fromLTRB(16, 16 + topInset, 16, 16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      const Text('历史记录',
                          style: TextStyle(
                              fontSize: 24, fontWeight: FontWeight.w700)),
                      const SizedBox(width: 8),
                      if (items.isNotEmpty)
                        Text(
                          '${items.length} 条',
                          style: const TextStyle(
                              fontSize: 12, color: Color(0xFF8A9099)),
                        ),
                      const Spacer(),
                      if (items.isNotEmpty)
                        TextButton(
                          onPressed: () => _confirmClear(context),
                          style: TextButton.styleFrom(
                            foregroundColor: const Color(0xFF8A9099),
                            padding: const EdgeInsets.symmetric(
                                horizontal: 10, vertical: 6),
                            minimumSize: Size.zero,
                            tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                          ),
                          child: const Text('清空',
                              style: TextStyle(fontSize: 13)),
                        ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  const Text('本地存储 · 失败不写入 · 点击可复用',
                      style: TextStyle(color: Color(0xFF8A9099), fontSize: 12)),
                  const SizedBox(height: 14),
                  if (items.isEmpty)
                    const Padding(
                      padding: EdgeInsets.symmetric(vertical: 56),
                      child: Center(
                        child: Column(
                          children: [
                            Icon(Icons.history_rounded,
                                size: 42, color: Color(0xFF8A9099)),
                            SizedBox(height: 10),
                            Text(
                              '暂无翻译历史\n翻译成功后会自动保存在这里',
                              textAlign: TextAlign.center,
                              style: TextStyle(
                                color: Color(0xFF8A9099),
                                fontSize: 13.5,
                                height: 1.6,
                              ),
                            ),
                          ],
                        ),
                      ),
                    )
                  else
                    ...items.map((entry) => _item(context, entry)),
                ],
              ),
            );
          },
        );
      },
    );
  }

  Widget _item(BuildContext context, HistoryEntry entry) {
    final fromName = Language.byCode(entry.fromCode, fallback: Language.zh).name;
    final toName = Language.byCode(entry.toCode, fallback: Language.en).name;
    final favorited = VocabStore.contains(entry.dst);

    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Dismissible(
        key: ValueKey('history-${entry.id}'),
        direction: DismissDirection.endToStart,
        onDismissed: (_) => _deleteEntry(context, entry),
        background: Container(
          alignment: Alignment.centerRight,
          padding: const EdgeInsets.only(right: 20),
          decoration: BoxDecoration(
            color: Theme.of(context).colorScheme.error,
            borderRadius: BorderRadius.circular(Manggo.radiusMd),
          ),
          child: const Icon(Icons.delete_outline_rounded, color: Colors.white),
        ),
        child: Material(
          color: Theme.of(context).cardColor,
          borderRadius: BorderRadius.circular(Manggo.radiusMd),
          child: InkWell(
            borderRadius: BorderRadius.circular(Manggo.radiusMd),
            onTap: onOpen == null
                ? null
                : () => onOpen!(
                      entry.src,
                      entry.dst,
                      entry.fromCode,
                      entry.toCode,
                    ),
            child: Container(
              padding: const EdgeInsets.fromLTRB(15, 13, 8, 10),
              decoration: BoxDecoration(
                border: Border.all(color: Theme.of(context).dividerColor),
                borderRadius: BorderRadius.circular(Manggo.radiusMd),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          '$fromName → $toName',
                          style: const TextStyle(
                            fontSize: 11.5,
                            fontWeight: FontWeight.w600,
                            color: Color(0xFF8A9099),
                          ),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      Text(
                        _formatTime(entry.createdAt),
                        style: const TextStyle(
                            fontSize: 11, color: Color(0xFF8A9099)),
                      ),
                      const SizedBox(width: 4),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: Text(
                      entry.src,
                      style: const TextStyle(
                          fontSize: 15.5, fontWeight: FontWeight.w600),
                    ),
                  ),
                  const SizedBox(height: 5),
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: Text(
                      entry.dst,
                      style: const TextStyle(
                          fontSize: 14, color: Color(0xFF8A9099)),
                    ),
                  ),
                  const SizedBox(height: 4),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.end,
                    children: [
                      IconButton(
                        tooltip: '播报译文',
                        visualDensity: VisualDensity.compact,
                        icon: const Icon(Icons.volume_up_outlined,
                            size: 18, color: Color(0xFF8A9099)),
                        onPressed: () => _speak(context, entry.dst, entry.toCode),
                      ),
                      IconButton(
                        tooltip: favorited ? '取消收藏' : '加入生词本',
                        visualDensity: VisualDensity.compact,
                        icon: Icon(
                          favorited
                              ? Icons.star_rounded
                              : Icons.star_border_rounded,
                          size: 19,
                          color: favorited
                              ? Manggo.accent
                              : const Color(0xFF8A9099),
                        ),
                        onPressed: () => _toggleVocab(context, entry),
                      ),
                      IconButton(
                        tooltip: '删除',
                        visualDensity: VisualDensity.compact,
                        icon: const Icon(Icons.delete_outline_rounded,
                            size: 19, color: Color(0xFF8A9099)),
                        onPressed: () => _deleteEntry(context, entry),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
