import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';

/// Manggo Pro 品牌标志（方案 A · 几何 M 徽章 + 芒果叶角），与桌面端 100% 同源。
class AppBrandMark extends StatelessWidget {
  final double size;

  const AppBrandMark({super.key, this.size = 24});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return SizedBox(
      width: size,
      height: size,
      child: CustomPaint(
        painter: _BrandMarkPainter(accent: Manggo.accentOf(isDark)),
      ),
    );
  }
}

class _BrandMarkPainter extends CustomPainter {
  final Color accent;

  const _BrandMarkPainter({required this.accent});

  @override
  void paint(Canvas canvas, Size size) {
    final s = size.width / 24.0;

    // 熟芒琥珀橙圆角方徽底板
    final bgPaint = Paint()
      ..color = accent
      ..style = PaintingStyle.fill;
    canvas.drawRRect(
      RRect.fromRectAndRadius(
        Rect.fromLTWH(1.5 * s, 1.5 * s, 21.0 * s, 21.0 * s),
        Radius.circular(6.5 * s),
      ),
      bgPaint,
    );

    // 白色几何 M
    final mPath = Path()
      ..moveTo(6.8 * s, 16.6 * s)
      ..lineTo(6.8 * s, 8.3 * s)
      ..lineTo(12.0 * s, 13.5 * s)
      ..lineTo(17.2 * s, 8.3 * s)
      ..lineTo(17.2 * s, 16.6 * s);
    final mPaint = Paint()
      ..color = Colors.white
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.0 * s
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;
    canvas.drawPath(mPath, mPaint);

    // 右上角白色芒果叶角切形
    final leafPath = Path()
      ..moveTo(15.8 * s, 4.4 * s)
      ..cubicTo(17.4 * s, 4.2 * s, 18.8 * s, 5.1 * s, 19.3 * s, 6.5 * s)
      ..cubicTo(17.8 * s, 6.8 * s, 16.4 * s, 5.9 * s, 15.8 * s, 4.4 * s)
      ..close();
    final leafPaint = Paint()
      ..color = Colors.white.withValues(alpha: 0.90)
      ..style = PaintingStyle.fill;
    canvas.drawPath(leafPath, leafPaint);
  }

  @override
  bool shouldRepaint(covariant _BrandMarkPainter oldDelegate) =>
      oldDelegate.accent != accent;
}

/// 实体键帽徽标（`Space ×3` 全端统一签名元素）
class KeycapBadge extends StatelessWidget {
  final String label;

  const KeycapBadge({super.key, required this.label});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Container(
      height: 22,
      padding: const EdgeInsets.symmetric(horizontal: 7),
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: Manggo.keycapBgOf(isDark),
        border: Border.all(color: Manggo.keycapBorderOf(isDark)),
        borderRadius: BorderRadius.circular(Manggo.radiusKeycap),
      ),
      child: Text(
        label,
        style: TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.w500,
          color: Manggo.textSecondaryOf(isDark),
          fontFeatures: const [FontFeature.tabularFigures()],
          height: 1.1,
        ),
      ),
    );
  }
}
