import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';

/// 翻译主页语言切换条内的单个语言槽（嵌套在 44px 抬起轨道内，8px 圆角）。
class LanguageChip extends StatelessWidget {
  final String label;
  final VoidCallback onTap;

  const LanguageChip({super.key, required this.label, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Expanded(
      child: Material(
        color: Manggo.cardBgOf(isDark),
        borderRadius: BorderRadius.circular(Manggo.radiusChip),
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(Manggo.radiusChip),
          child: Container(
            height: 36,
            padding: const EdgeInsets.symmetric(horizontal: 10),
            decoration: BoxDecoration(
              border: Border.all(color: Manggo.lineOf(isDark)),
              borderRadius: BorderRadius.circular(Manggo.radiusChip),
            ),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Flexible(
                  child: Text(
                    label,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 13.5,
                      fontWeight: FontWeight.w500,
                      color: Manggo.textPrimaryOf(isDark),
                    ),
                  ),
                ),
                const SizedBox(width: 4),
                Icon(
                  Icons.keyboard_arrow_down_rounded,
                  size: 16,
                  color: Manggo.textMutedOf(isDark),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
