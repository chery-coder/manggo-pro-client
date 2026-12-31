import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';

class _DockItem {
  final IconData icon;
  final String label;
  const _DockItem(this.icon, this.label);
}

/// 底部导航逻辑重排：翻译 · 拍照 · 历史 · 生词本 · 设置
const List<_DockItem> _items = [
  _DockItem(Icons.translate_rounded, '翻译'),
  _DockItem(Icons.photo_camera_outlined, '拍照'),
  _DockItem(Icons.schedule_rounded, '历史'),
  _DockItem(Icons.menu_book_outlined, '生词本'),
  _DockItem(Icons.settings_outlined, '设置'),
];

/// 底部 Dock：1px 极细顶边线 + 顶部 2px 熟芒橙选中指示条，克制无胶囊。
class AppDock extends StatelessWidget {
  final int currentIndex;
  final ValueChanged<int> onTap;

  /// 拍照 OCR 页自带深黑取景底，底栏同步切为深石墨无缝衔接
  final bool darkOverride;

  const AppDock({
    super.key,
    required this.currentIndex,
    required this.onTap,
    this.darkOverride = false,
  });

  @override
  Widget build(BuildContext context) {
    final isDark =
        darkOverride || Theme.of(context).brightness == Brightness.dark;
    final bg = darkOverride
        ? const Color(0xFF101012)
        : Manggo.pageBgOf(isDark);
    final border = darkOverride
        ? const Color(0x1AEDEDEC)
        : Manggo.lineOf(isDark);
    final activeColor = Manggo.accentOf(isDark);
    final unselected = Manggo.textMutedOf(isDark);

    return Container(
      decoration: BoxDecoration(
        color: bg,
        border: Border(top: BorderSide(color: border)),
      ),
      child: SafeArea(
        top: false,
        child: SizedBox(
          height: 56,
          child: Row(
            children: List.generate(_items.length, (i) {
              final selected = i == currentIndex;
              final color = selected ? activeColor : unselected;
              return Expanded(
                child: InkWell(
                  onTap: () => onTap(i),
                  splashColor: Colors.transparent,
                  highlightColor: Colors.transparent,
                  child: Stack(
                    alignment: Alignment.center,
                    children: [
                      if (selected)
                        Positioned(
                          top: 0,
                          child: Container(
                            width: 20,
                            height: 2,
                            decoration: BoxDecoration(
                              color: activeColor,
                              borderRadius: BorderRadius.circular(1),
                            ),
                          ),
                        ),
                      Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Icon(_items[i].icon, color: color, size: 20),
                          const SizedBox(height: 3),
                          Text(
                            _items[i].label,
                            style: TextStyle(
                              fontSize: 10.5,
                              height: 1.2,
                              color: color,
                              fontWeight: selected
                                  ? FontWeight.w600
                                  : FontWeight.w400,
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              );
            }),
          ),
        ),
      ),
    );
  }
}
