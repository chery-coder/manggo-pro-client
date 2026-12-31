import 'package:flutter/material.dart';

/// Manggo Pro 设计令牌（与桌面端 PySide6 v1.1.7+ 100% 同源）
///
/// 浅色：纯白画布 `#FFFFFF` + 中性石墨阶梯
/// 深色：纯石墨画布 `#141416` + 卡片 `#1A1A1D`
/// 唯一品牌强调色：熟芒琥珀橙（浅色 `#C84B09` / 深色 `#E86B25`）
class Manggo {
  // 品牌单强调色（熟芒琥珀橙）
  static const accent = Color(0xFFC84B09);
  static const accentDark = Color(0xFFE86B25);
  static const accentInkLight = Color(0xFFB34207);
  static const accentInkDark = Color(0xFFF28546);

  // 兼容别名：彻底清除历史荧光绿，统一指向熟芒琥珀橙
  static const primary = accent;
  static const primaryDeep = accentInkLight;
  static const onPrimary = Color(0xFFFFFFFF);

  // 语义色（克制降饱和）
  static const positiveLight = Color(0xFF15803D);
  static const positiveDark = Color(0xFF4CC38A);
  static const dangerLight = Color(0xFFDC2626);
  static const dangerDark = Color(0xFFE5484D);

  // 4px 栅格嵌套圆角
  static const radiusCard = 14.0;
  static const radiusControl = 10.0;
  static const radiusChip = 8.0;
  static const radiusKeycap = 6.0;

  // 兼容旧常量名
  static const radiusLg = 18.0;
  static const radiusMd = radiusCard;
  static const radiusSm = radiusControl;

  // 动态色彩令牌（按浅/深模式取值）
  static Color accentOf(bool isDark) => isDark ? accentDark : accent;
  static Color accentInkOf(bool isDark) =>
      isDark ? accentInkDark : accentInkLight;
  static Color accentSoftOf(bool isDark) => isDark
      ? const Color(0x24E86B25) // rgba(232,107,37,0.14)
      : const Color(0x14C84B09); // rgba(200,75,9,0.08)
  static Color accentBorderOf(bool isDark) => isDark
      ? const Color(0x52E86B25) // rgba(232,107,37,0.32)
      : const Color(0x3DC84B09); // rgba(200,75,9,0.24)

  static Color pageBgOf(bool isDark) =>
      isDark ? const Color(0xFF141416) : const Color(0xFFFFFFFF);
  static Color cardBgOf(bool isDark) =>
      isDark ? const Color(0xFF1A1A1D) : const Color(0xFFFFFFFF);
  static Color subtleBgOf(bool isDark) =>
      isDark ? const Color(0xFF101012) : const Color(0xFFFAFAFA);
  static Color raisedBgOf(bool isDark) =>
      isDark ? const Color(0xFF232327) : const Color(0xFFF4F4F5);

  static Color lineOf(bool isDark) =>
      isDark ? const Color(0x14EDEDEC) : const Color(0x14171717);
  static Color lineStrongOf(bool isDark) =>
      isDark ? const Color(0x26EDEDEC) : const Color(0x24171717);

  static Color textPrimaryOf(bool isDark) =>
      isDark ? const Color(0xFFEDEDEC) : const Color(0xFF171717);
  static Color textSecondaryOf(bool isDark) =>
      isDark ? const Color(0xFFA3A3A8) : const Color(0xFF525252);
  static Color textMutedOf(bool isDark) =>
      isDark ? const Color(0xFF85858B) : const Color(0xFF737373);

  /// 主操作按钮：浅色用中性石墨黑底白字，深色用柔白底石墨字
  static Color primaryBtnBgOf(bool isDark) =>
      isDark ? const Color(0xFFEDEDEC) : const Color(0xFF171717);
  static Color primaryBtnFgOf(bool isDark) =>
      isDark ? const Color(0xFF141416) : const Color(0xFFFFFFFF);

  static Color keycapBgOf(bool isDark) =>
      isDark ? const Color(0xFF222226) : const Color(0xFFF7F7F8);
  static Color keycapBorderOf(bool isDark) => lineStrongOf(isDark);

  static Color positiveOf(bool isDark) =>
      isDark ? positiveDark : positiveLight;
  static Color dangerOf(bool isDark) => isDark ? dangerDark : dangerLight;

  static ThemeData lightTheme = ThemeData(
    useMaterial3: true,
    brightness: Brightness.light,
    fontFamily: 'PingFang SC',
    colorScheme: const ColorScheme.light(
      primary: accent,
      onPrimary: onPrimary,
      surface: Color(0xFFFFFFFF),
      surfaceContainerHighest: Color(0xFFF4F4F5),
      secondary: accent,
      onSecondary: onPrimary,
      error: dangerLight,
    ),
    scaffoldBackgroundColor: const Color(0xFFFFFFFF),
    dividerColor: const Color(0x14171717),
    cardColor: const Color(0xFFFFFFFF),
    textTheme: const TextTheme(
      bodyLarge: TextStyle(
        color: Color(0xFF171717),
        fontSize: 15,
        height: 1.6,
        fontWeight: FontWeight.w400,
      ),
      bodyMedium: TextStyle(
        color: Color(0xFF525252),
        fontSize: 14,
        height: 1.55,
      ),
      titleLarge: TextStyle(
        color: Color(0xFF171717),
        fontSize: 20,
        fontWeight: FontWeight.w600,
        height: 1.3,
      ),
      labelSmall: TextStyle(
        color: Color(0xFF737373),
        fontSize: 12,
        height: 1.4,
      ),
    ),
    iconTheme: const IconThemeData(color: Color(0xFF525252)),
    appBarTheme: const AppBarTheme(
      backgroundColor: Color(0xFFFFFFFF),
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      foregroundColor: Color(0xFF171717),
    ),
    bottomSheetTheme: const BottomSheetThemeData(
      backgroundColor: Color(0xFFFFFFFF),
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(18)),
      ),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: const Color(0xFFFFFFFF),
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(14),
        side: const BorderSide(color: Color(0x14171717)),
      ),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.all(Colors.white),
      trackColor: WidgetStateProperty.resolveWith((states) {
        if (states.contains(WidgetState.selected)) return accent;
        return const Color(0x24171717);
      }),
      trackOutlineColor: WidgetStateProperty.all(Colors.transparent),
    ),
    bottomNavigationBarTheme: const BottomNavigationBarThemeData(
      backgroundColor: Color(0xFFFFFFFF),
      elevation: 0,
    ),
  );

  static ThemeData darkTheme = ThemeData(
    useMaterial3: true,
    brightness: Brightness.dark,
    fontFamily: 'PingFang SC',
    colorScheme: const ColorScheme.dark(
      primary: accentDark,
      onPrimary: onPrimary,
      surface: Color(0xFF1A1A1D),
      surfaceContainerHighest: Color(0xFF232327),
      secondary: accentDark,
      onSecondary: onPrimary,
      error: dangerDark,
    ),
    scaffoldBackgroundColor: const Color(0xFF141416),
    dividerColor: const Color(0x14EDEDEC),
    cardColor: const Color(0xFF1A1A1D),
    textTheme: const TextTheme(
      bodyLarge: TextStyle(
        color: Color(0xFFEDEDEC),
        fontSize: 15,
        height: 1.6,
        fontWeight: FontWeight.w400,
      ),
      bodyMedium: TextStyle(
        color: Color(0xFFA3A3A8),
        fontSize: 14,
        height: 1.55,
      ),
      titleLarge: TextStyle(
        color: Color(0xFFEDEDEC),
        fontSize: 20,
        fontWeight: FontWeight.w600,
        height: 1.3,
      ),
      labelSmall: TextStyle(
        color: Color(0xFF85858B),
        fontSize: 12,
        height: 1.4,
      ),
    ),
    iconTheme: const IconThemeData(color: Color(0xFFA3A3A8)),
    appBarTheme: const AppBarTheme(
      backgroundColor: Color(0xFF141416),
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      foregroundColor: Color(0xFFEDEDEC),
    ),
    bottomSheetTheme: const BottomSheetThemeData(
      backgroundColor: Color(0xFF1A1A1D),
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(18)),
      ),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: const Color(0xFF1A1A1D),
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(14),
        side: const BorderSide(color: Color(0x26EDEDEC)),
      ),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.all(Colors.white),
      trackColor: WidgetStateProperty.resolveWith((states) {
        if (states.contains(WidgetState.selected)) return accentDark;
        return const Color(0x26EDEDEC);
      }),
      trackOutlineColor: WidgetStateProperty.all(Colors.transparent),
    ),
    bottomNavigationBarTheme: const BottomNavigationBarThemeData(
      backgroundColor: Color(0xFF141416),
      elevation: 0,
    ),
  );
}
