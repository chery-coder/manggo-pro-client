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
  final TextEditingController _searchController = TextEditingController();
  String _query = '';
  bool _onlyStarred = false;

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

  List<VocabEntry> _applyFilters(List<VocabEntry> words) {
    final q = _query.trim().toLowerCase();
    return words.where((w) {
      if (_onlyStarred && !w.starred) return false;
      if (q.isNotEmpty) {
        return w.word.toLowerCase().contains(q) ||
            w.meaning.toLowerCase().contains(q);
      }
      return true;
    }).toList(growable: false);
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final topInset = MediaQuery.of(context).padding.top;
    final muted = Manggo.textMutedOf(isDark);

    return ValueListenableBuilder<List<VocabEntry>>(
      valueListenable: VocabStore.entries,
      builder: (context, words, _) {
        final starredCount = words.where((w) => w.starred).length;
        final filtered = _applyFilters(words);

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
                      '生词本',
                      style: TextStyle(
                        fontSize: 20,
                        fontWeight: FontWeight.w600,
                        color: Manggo.textPrimaryOf(isDark),
                      ),
                    ),
                    if (words.isNotEmpty) ...[
                      const SizedBox(width: 8),
                      Text(
                        '${words.length} 词 · $starredCount 重点',
                        style: TextStyle(
                          fontSize: 12,
                          color: muted,
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                    ],
                    const Spacer(),
                    if (words.isNotEmpty)
                      TextButton(
                        onPressed: _confirmClear,
                        style: TextButton.styleFrom(
                          foregroundColor: muted,
                          padding: const EdgeInsets.symmetric(
                              horizontal: 8, vertical: 6),
                          minimumSize: Size.zero,
                          tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                        ),
                        child: const Text('清空', style: TextStyle(fontSize: 13)),
                      ),
                  ],
                ),
              ),

              if (words.isNotEmpty) ...[
                const SizedBox(height: 10),
                Container(
                  height: 40,
                  padding: const EdgeInsets.symmetric(horizontal: 12),
                  decoration: BoxDecoration(
                    color: Manggo.raisedBgOf(isDark),
                    border: Border.all(color: Manggo.lineOf(isDark)),
                    borderRadius: BorderRadius.circular(Manggo.radiusControl),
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
                            hintText: '搜索生词或中文释义',
                            hintStyle: TextStyle(fontSize: 13.5, color: muted),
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
                Row(
                  children: [
                    _filterChip('全部 ${words.length}', !_onlyStarred, isDark,
                        () => setState(() => _onlyStarred = false)),
                    const SizedBox(width: 6),
                    _filterChip('重点星标 $starredCount', _onlyStarred, isDark,
                        () => setState(() => _onlyStarred = true)),
                  ],
                ),
              ],

              const SizedBox(height: 12),

              if (words.isEmpty)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 64),
                  child: Center(
                    child: Column(
                      children: [
                        Icon(Icons.menu_book_outlined, size: 36, color: muted),
                        const SizedBox(height: 12),
                        Text(
                          '生词本是空的\n在翻译页、历史页或拍照页点星标即可加入',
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
                      '没有匹配的生词',
                      style: TextStyle(color: muted, fontSize: 13.5),
                    ),
                  ),
                )
              else
                ...filtered.map((w) => _item(context, w, isDark)),
            ],
          ),
        );
      },
    );
  }

  Widget _filterChip(
      String label, bool active, bool isDark, VoidCallback onTap) {
    return GestureDetector(
      onTap: onTap,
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
            fontFeatures: const [FontFeature.tabularFigures()],
          ),
        ),
      ),
    );
  }

  Widget _item(BuildContext context, VocabEntry w, bool isDark) {
    final muted = Manggo.textMutedOf(isDark);
    final langTag = w.lang.split('-').first.toUpperCase();

    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Dismissible(
        key: ValueKey('vocab-${w.word}'),
        direction: DismissDirection.endToStart,
        onDismissed: (_) => _remove(w.word),
        background: Container(
          alignment: Alignment.centerRight,
          padding: const EdgeInsets.only(right: 20),
          decoration: BoxDecoration(
            color: Manggo.dangerOf(isDark),
            borderRadius: BorderRadius.circular(Manggo.radiusCard),
          ),
          child: const Icon(Icons.delete_outline_rounded, color: Colors.white),
        ),
        child: Container(
          padding: const EdgeInsets.fromLTRB(14, 12, 10, 12),
          decoration: BoxDecoration(
            color: Manggo.cardBgOf(isDark),
            border: Border.all(color: Manggo.lineOf(isDark)),
            borderRadius: BorderRadius.circular(Manggo.radiusCard),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  Expanded(
                    child: Text(
                      w.word,
                      style: TextStyle(
                        fontSize: 16,
                        fontWeight: FontWeight.w600,
                        color: Manggo.textPrimaryOf(isDark),
                        height: 1.35,
                      ),
                    ),
                  ),
                  _miniAction(
                    icon: Icons.volume_up_outlined,
                    tooltip: '播报',
                    color: muted,
                    onTap: () => _speak(w),
                  ),
                  _miniAction(
                    icon: w.starred
                        ? Icons.star_rounded
                        : Icons.star_border_rounded,
                    tooltip: w.starred ? '取消重点标记' : '标记重点复习',
                    color: w.starred ? Manggo.accentOf(isDark) : muted,
                    onTap: () => _toggleStar(w.word),
                  ),
                  _miniAction(
                    icon: Icons.delete_outline_rounded,
                    tooltip: '删除',
                    color: muted,
                    onTap: () => _remove(w.word),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              RichText(
                text: TextSpan(
                  children: [
                    if (langTag.isNotEmpty)
                      TextSpan(
                        text: '$langTag  ',
                        style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w600,
                          color: Manggo.accentInkOf(isDark),
                        ),
                      ),
                    TextSpan(
                      text: w.meaning,
                      style: TextStyle(
                        fontSize: 14,
                        height: 1.55,
                        color: Manggo.textSecondaryOf(isDark),
                      ),
                    ),
                  ],
                ),
              ),
            ],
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
