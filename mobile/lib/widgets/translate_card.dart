import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';

/// 翻译主页双语对开纸面卡片（源文 / 译文）。
///
/// 严格 4px 栅格与嵌套圆角：顶栏 38px 含语种标题与紧凑操作图标，
/// 正文区 15px / 1.6 行高，可选底栏承载字数统计与 `Space ×3` 实体键帽或通道状态。
class TranslateCard extends StatelessWidget {
  final String header;
  final String text;

  /// 非空时表示翻译失败，用语义红提示错误
  final String? error;
  final bool editable;
  final bool focused;
  final bool subtleSurface;
  final TextEditingController? controller;
  final FocusNode? focusNode;
  final VoidCallback? onSpeak;
  final VoidCallback? onCopy;
  final VoidCallback? onClear;
  final VoidCallback? onFavorite;
  final bool favorited;
  final Widget? footer;

  const TranslateCard({
    super.key,
    required this.header,
    required this.text,
    this.error,
    this.editable = false,
    this.focused = false,
    this.subtleSurface = false,
    this.controller,
    this.focusNode,
    this.onSpeak,
    this.onCopy,
    this.onClear,
    this.onFavorite,
    this.favorited = false,
    this.footer,
  });

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final bg = subtleSurface
        ? Manggo.subtleBgOf(isDark)
        : Manggo.cardBgOf(isDark);
    final borderColor = focused
        ? Manggo.accentBorderOf(isDark)
        : Manggo.lineOf(isDark);
    final muted = Manggo.textMutedOf(isDark);
    final secondary = Manggo.textSecondaryOf(isDark);

    return AnimatedContainer(
      duration: const Duration(milliseconds: 160),
      curve: const Cubic(0.22, 1, 0.36, 1),
      decoration: BoxDecoration(
        color: bg,
        border: Border.all(color: borderColor),
        borderRadius: BorderRadius.circular(Manggo.radiusCard),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // 顶栏（38px）
          Container(
            height: 38,
            padding: const EdgeInsets.only(left: 14, right: 6),
            decoration: BoxDecoration(
              border: Border(bottom: BorderSide(color: Manggo.lineOf(isDark))),
            ),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Flexible(
                  child: Text(
                    header,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.w500,
                      color: secondary,
                    ),
                  ),
                ),
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    if (onSpeak != null)
                      _CardAction(
                        icon: Icons.volume_up_outlined,
                        onTap: onSpeak,
                        tooltip: '播报',
                        color: secondary,
                      ),
                    if (onCopy != null)
                      _CardAction(
                        icon: Icons.content_copy_outlined,
                        onTap: onCopy,
                        tooltip: '复制',
                        color: secondary,
                      ),
                    if (onFavorite != null)
                      _CardAction(
                        icon: favorited
                            ? Icons.star_rounded
                            : Icons.star_border_rounded,
                        onTap: onFavorite,
                        tooltip: favorited ? '取消收藏' : '收藏',
                        color: favorited ? Manggo.accentOf(isDark) : secondary,
                      ),
                    if (onClear != null)
                      _CardAction(
                        icon: Icons.close_rounded,
                        onTap: onClear,
                        tooltip: '清空',
                        color: muted,
                      ),
                  ],
                ),
              ],
            ),
          ),

          // 正文区
          Padding(
            padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 88),
              child: editable
                  ? TextField(
                      controller: controller,
                      focusNode: focusNode,
                      maxLines: null,
                      keyboardAppearance:
                          isDark ? Brightness.dark : Brightness.light,
                      decoration: InputDecoration(
                        border: InputBorder.none,
                        hintText: '输入要翻译的内容',
                        hintStyle: TextStyle(
                          fontSize: 15,
                          height: 1.6,
                          color: muted,
                        ),
                        isCollapsed: true,
                      ),
                      style: TextStyle(
                        fontSize: 15,
                        height: 1.6,
                        color: Manggo.textPrimaryOf(isDark),
                      ),
                    )
                  : (error != null
                      ? Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Padding(
                              padding: const EdgeInsets.only(top: 2, right: 6),
                              child: Icon(
                                Icons.error_outline_rounded,
                                size: 16,
                                color: Manggo.dangerOf(isDark),
                              ),
                            ),
                            Expanded(
                              child: Text(
                                error!,
                                style: TextStyle(
                                  fontSize: 14,
                                  height: 1.6,
                                  color: Manggo.dangerOf(isDark),
                                ),
                              ),
                            ),
                          ],
                        )
                      : (text.isEmpty
                          ? Text(
                              '译文将显示在这里',
                              style: TextStyle(
                                fontSize: 15,
                                height: 1.6,
                                color: muted,
                              ),
                            )
                          : SelectableText(
                              text,
                              style: TextStyle(
                                fontSize: 15,
                                height: 1.6,
                                color: Manggo.textPrimaryOf(isDark),
                              ),
                            ))),
            ),
          ),

          // 可选底栏（字数 + Space ×3 键帽 / 通道信息）
          if (footer != null)
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
              decoration: BoxDecoration(
                border: Border(top: BorderSide(color: Manggo.lineOf(isDark))),
              ),
              child: footer,
            ),
        ],
      ),
    );
  }
}

class _CardAction extends StatelessWidget {
  final IconData icon;
  final VoidCallback? onTap;
  final String tooltip;
  final Color color;

  const _CardAction({
    required this.icon,
    required this.onTap,
    required this.tooltip,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: tooltip,
      child: InkResponse(
        onTap: onTap,
        radius: 18,
        child: SizedBox(
          width: 32,
          height: 32,
          child: Icon(icon, size: 17, color: color),
        ),
      ),
    );
  }
}
