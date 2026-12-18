import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';
import 'package:manggo_pro/services/app_settings.dart';
import 'package:manggo_pro/services/platform_service.dart';
import 'package:manggo_pro/services/vocab_store.dart';

class VocabScreen extends StatefulWidget {
  const VocabScreen({super.key});

  @override
  State<VocabScreen> createState() => _VocabScreenState();
}

class _VocabScreenState extends State<VocabScreen> {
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

  Future<void> _speak(VocabEntry entry) async {
    if (!AppSettings.speechEnabled.value) {
      _toast('语音播报已在设置中关闭');
      return;
    }
    final ok = await PlatformService.speak(entry.word, lang: entry.lang);
    if (!ok && mounted) _toast('当前设备不支持语音播报');
  }

  void _toggleStar(String word) {
    final starred = VocabStore.toggleStar(word);
    _toast(starred ? '已标记为重点复习' : '已取消重点标记');
  }

  void _remove(String word) {
    final removed = VocabStore.remove(word);
    if (removed == null) return;
    _toast(
      '已删除 ${removed.entry.word}',
      action: SnackBarAction(
        label: '撤销',
        onPressed: () => VocabStore.insertAt(removed.index, removed.entry),
      ),
    );
  }

  Future<void> _confirmClear() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('清空生词本'),
        content: const Text('确定删除生词本中的全部词条吗？此操作无法恢复。'),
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
      VocabStore.clear();
      if (mounted) _toast('已清空生词本');
    }
  }

  @override
  Widget build(BuildContext context) {
    final topInset = MediaQuery.of(context).padding.top;
    return ValueListenableBuilder<List<VocabEntry>>(
      valueListenable: VocabStore.entries,
      builder: (context, words, _) {
        final starredCount = words.where((w) => w.starred).length;
        return SingleChildScrollView(
          padding: EdgeInsets.fromLTRB(16, 16 + topInset, 16, 16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Text('生词本',
                      style:
                          TextStyle(fontSize: 24, fontWeight: FontWeight.w700)),
                  const SizedBox(width: 8),
                  if (words.isNotEmpty)
                    Text(
                      '${words.length} 条 · $starredCount 条重点',
                      style: const TextStyle(
                          fontSize: 12, color: Color(0xFF8A9099)),
                    ),
                  const Spacer(),
                  if (words.isNotEmpty)
                    TextButton(
                      onPressed: _confirmClear,
                      style: TextButton.styleFrom(
                        foregroundColor: const Color(0xFF8A9099),
                        padding: const EdgeInsets.symmetric(
                            horizontal: 10, vertical: 6),
                        minimumSize: Size.zero,
                        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      ),
                      child: const Text('清空', style: TextStyle(fontSize: 13)),
                    ),
                ],
              ),
              const SizedBox(height: 6),
              const Text('本地持久化 · 点删除或左滑可移出 · 星标加入重点复习',
                  style: TextStyle(color: Color(0xFF8A9099), fontSize: 12)),
              const SizedBox(height: 14),
              if (words.isEmpty)
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 56),
                  child: Center(
                    child: Column(
                      children: [
                        Icon(Icons.bookmark_border_rounded,
                            size: 42, color: Color(0xFF8A9099)),
                        SizedBox(height: 10),
                        Text(
                          '生词本是空的\n在翻译页、历史页或拍照页点星标即可加入',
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
                ...words.map((w) => _item(context, w)),
            ],
          ),
        );
      },
    );
  }

  Widget _item(BuildContext context, VocabEntry w) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Dismissible(
        key: ValueKey('vocab-${w.word}'),
        direction: DismissDirection.endToStart,
        onDismissed: (_) => _remove(w.word),
        background: Container(
          alignment: Alignment.centerRight,
          padding: const EdgeInsets.only(right: 20),
          decoration: BoxDecoration(
            color: Theme.of(context).colorScheme.error,
            borderRadius: BorderRadius.circular(Manggo.radiusMd),
          ),
          child: const Icon(Icons.delete_outline_rounded, color: Colors.white),
        ),
        child: Container(
          padding: const EdgeInsets.fromLTRB(15, 10, 6, 10),
          decoration: BoxDecoration(
            color: Theme.of(context).cardColor,
            border: Border.all(color: Theme.of(context).dividerColor),
            borderRadius: BorderRadius.circular(Manggo.radiusMd),
          ),
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(w.word,
                        style: const TextStyle(
                            fontSize: 15.5, fontWeight: FontWeight.w600)),
                    const SizedBox(height: 4),
                    Text(w.meaning,
                        style: const TextStyle(
                            fontSize: 13, color: Color(0xFF8A9099))),
                  ],
                ),
              ),
              IconButton(
                tooltip: '播报',
                visualDensity: VisualDensity.compact,
                icon: const Icon(Icons.volume_up_outlined,
                    size: 20, color: Color(0xFF8A9099)),
                onPressed: () => _speak(w),
              ),
              IconButton(
                tooltip: w.starred ? '取消重点标记' : '标记重点复习',
                visualDensity: VisualDensity.compact,
                icon: Icon(
                  w.starred ? Icons.star_rounded : Icons.star_border_rounded,
                  size: 21,
                  color: w.starred ? Manggo.accent : const Color(0xFF8A9099),
                ),
                onPressed: () => _toggleStar(w.word),
              ),
              IconButton(
                tooltip: '删除',
                visualDensity: VisualDensity.compact,
                icon: const Icon(Icons.delete_outline_rounded,
                    size: 20, color: Color(0xFF8A9099)),
                onPressed: () => _remove(w.word),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
