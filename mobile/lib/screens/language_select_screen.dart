import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';
import 'package:manggo_pro/models/language.dart';
import 'package:manggo_pro/widgets/flag.dart';

/// 语言选择页（同步 Unslop 纯白/纯石墨 + 熟芒橙单强调色令牌）。
class LanguageSelectScreen extends StatefulWidget {
  final String? current;

  const LanguageSelectScreen({super.key, this.current});

  @override
  State<LanguageSelectScreen> createState() => _LanguageSelectScreenState();
}

class _LanguageSelectScreenState extends State<LanguageSelectScreen> {
  final _controller = TextEditingController();
  String _query = '';

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  List<Language> _filter(List<Language> source) {
    final q = _query.trim().toLowerCase();
    if (q.isEmpty) return source;
    return source
        .where((l) =>
            l.name.toLowerCase().contains(q) ||
            l.code.toLowerCase().contains(q))
        .toList();
  }

  Widget _row(BuildContext context, Language lang, bool isDark, bool isLast) {
    final selected = lang.code == widget.current;
    return InkWell(
      onTap: () => Navigator.of(context).pop(lang),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 13),
        decoration: BoxDecoration(
          border: isLast
              ? null
              : Border(bottom: BorderSide(color: Manggo.lineOf(isDark))),
        ),
        child: Row(
          children: [
            Flag(lang.flag, size: 22),
            const SizedBox(width: 12),
            Expanded(
              child: Text(
                lang.name,
                style: TextStyle(
                  fontSize: 14.5,
                  fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
                  color: Manggo.textPrimaryOf(isDark),
                ),
              ),
            ),
            if (selected)
              Icon(
                Icons.check_rounded,
                color: Manggo.accentOf(isDark),
                size: 18,
              ),
          ],
        ),
      ),
    );
  }

  Widget _section(String title, bool isDark) => Padding(
        padding: const EdgeInsets.fromLTRB(20, 14, 20, 6),
        child: Text(
          title,
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w500,
            color: Manggo.textMutedOf(isDark),
          ),
        ),
      );

  Widget _group(BuildContext context, List<Language> items, bool isDark) =>
      Container(
        margin: const EdgeInsets.symmetric(horizontal: 16),
        decoration: BoxDecoration(
          color: Manggo.cardBgOf(isDark),
          border: Border.all(color: Manggo.lineOf(isDark)),
          borderRadius: BorderRadius.circular(Manggo.radiusCard),
        ),
        child: Column(
          children: List.generate(
            items.length,
            (i) => _row(context, items[i], isDark, i == items.length - 1),
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final muted = Manggo.textMutedOf(isDark);
    final common = _filter(Language.common);
    final others = _filter(Language.others);
    final none = common.isEmpty && others.isEmpty;

    return Scaffold(
      appBar: AppBar(
        leading: IconButton(
          icon: const Icon(Icons.arrow_back_ios_new_rounded, size: 18),
          onPressed: () => Navigator.of(context).pop(),
        ),
        title: const Text(
          '选择语言',
          style: TextStyle(fontSize: 17, fontWeight: FontWeight.w600),
        ),
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
            child: Container(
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
                      controller: _controller,
                      textInputAction: TextInputAction.search,
                      keyboardAppearance:
                          isDark ? Brightness.dark : Brightness.light,
                      onChanged: (v) => setState(() => _query = v),
                      style: TextStyle(
                        fontSize: 13.5,
                        color: Manggo.textPrimaryOf(isDark),
                      ),
                      decoration: InputDecoration(
                        hintText: '搜索语言',
                        hintStyle: TextStyle(color: muted, fontSize: 13.5),
                        isCollapsed: true,
                        border: InputBorder.none,
                      ),
                    ),
                  ),
                  if (_query.isNotEmpty)
                    GestureDetector(
                      onTap: () {
                        _controller.clear();
                        setState(() => _query = '');
                      },
                      child: Icon(Icons.close_rounded, size: 16, color: muted),
                    ),
                ],
              ),
            ),
          ),
          Expanded(
            child: none
                ? Center(
                    child: Text(
                      '没有匹配的语言',
                      style: TextStyle(color: muted, fontSize: 13.5),
                    ),
                  )
                : ListView(
                    keyboardDismissBehavior:
                        ScrollViewKeyboardDismissBehavior.onDrag,
                    children: [
                      if (common.isNotEmpty) ...[
                        _section('常用', isDark),
                        _group(context, common, isDark),
                      ],
                      if (others.isNotEmpty) ...[
                        _section('其他', isDark),
                        _group(context, others, isDark),
                      ],
                      const SizedBox(height: 20),
                    ],
                  ),
          ),
        ],
      ),
    );
  }
}
