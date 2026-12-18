import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:manggo_pro/app_theme.dart';
import 'package:manggo_pro/screens/history_screen.dart';
import 'package:manggo_pro/screens/ocr_screen.dart';
import 'package:manggo_pro/screens/settings_screen.dart';
import 'package:manggo_pro/screens/translate_screen.dart';
import 'package:manggo_pro/screens/vocab_screen.dart';
import 'package:manggo_pro/services/app_settings.dart';
import 'package:manggo_pro/services/history_store.dart';
import 'package:manggo_pro/services/vocab_store.dart';
import 'package:manggo_pro/widgets/app_dock.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await Future.wait([
    AppSettings.init(),
    HistoryStore.init(),
    VocabStore.init(),
  ]);
  runApp(const ManggoApp());
}

class ManggoApp extends StatefulWidget {
  const ManggoApp({super.key});

  @override
  State<ManggoApp> createState() => _ManggoAppState();
}

class _ManggoAppState extends State<ManggoApp> with WidgetsBindingObserver {
  int _tab = 0;

  /// 历史页 / 拍照页 → 翻译页的文本回填通道
  final ValueNotifier<TranslateSeed?> _seed = ValueNotifier(null);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    AppSettings.themeMode.addListener(_onThemeSettingChanged);
  }

  @override
  void dispose() {
    AppSettings.themeMode.removeListener(_onThemeSettingChanged);
    WidgetsBinding.instance.removeObserver(this);
    _seed.dispose();
    super.dispose();
  }

  @override
  void didChangePlatformBrightness() {
    if (AppSettings.themeMode.value == ThemeMode.system && mounted) {
      setState(() {});
    }
  }

  void _onThemeSettingChanged() {
    if (mounted) setState(() {});
  }

  bool get _isDark {
    final mode = AppSettings.themeMode.value;
    final platformDark =
        WidgetsBinding.instance.platformDispatcher.platformBrightness ==
            Brightness.dark;
    return mode == ThemeMode.dark || (mode == ThemeMode.system && platformDark);
  }

  void _openInTranslate(
    String src,
    String dst, {
    String? fromCode,
    String? toCode,
  }) {
    _seed.value = TranslateSeed(
      src,
      dst,
      fromCode: fromCode,
      toCode: toCode,
    );
    setState(() => _tab = 0);
  }

  @override
  Widget build(BuildContext context) {
    final themeMode = AppSettings.themeMode.value;
    return MaterialApp(
      title: 'Manggo Pro',
      debugShowCheckedModeBanner: false,
      theme: Manggo.lightTheme,
      darkTheme: Manggo.darkTheme,
      themeMode: themeMode,
      // 全局点击空白处自动收起键盘（TextField 与按钮自身会赢下点击竞技场，不会误收）
      builder: (context, child) => GestureDetector(
        behavior: HitTestBehavior.translucent,
        onTap: () => FocusManager.instance.primaryFocus?.unfocus(),
        child: child,
      ),
      // 接入 Flutter 官方多语言代理（含 Cupertino 文本长按菜单：拷贝/粘贴/全选等），
      // 不写死 locale，运行时自动跟随系统语言动态切换。
      localizationsDelegates: const [
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [
        Locale.fromSubtags(languageCode: 'zh', scriptCode: 'Hans'),
        Locale.fromSubtags(languageCode: 'zh', scriptCode: 'Hant'),
        Locale('zh', 'CN'),
        Locale('zh', 'TW'),
        Locale('zh'),
        Locale('en'),
        Locale('ja'),
        Locale('ko'),
        Locale('fr'),
        Locale('de'),
        Locale('es'),
        Locale('ru'),
      ],
      home: AnnotatedRegion<SystemUiOverlayStyle>(
        // 状态栏图标明暗跟随主题，避免浅色底上白字看不清
        value: _isDark ? SystemUiOverlayStyle.light : SystemUiOverlayStyle.dark,
        child: Builder(
          builder: (innerContext) {
            final bg = Theme.of(innerContext).scaffoldBackgroundColor;
            return Scaffold(
              // 安全区由各屏幕自己处理：浅色页用 SafeArea 避让状态栏，
              // OCR 页需要深色背景全屏铺到状态栏之后，故不在此统一加。
              body: Stack(
                children: [
                  IndexedStack(
                    index: _tab,
                    children: [
                      TranslateScreen(
                        seed: _seed,
                        onOpenCamera: () => setState(() => _tab = 4),
                      ),
                      HistoryScreen(
                        onOpen: (src, dst, fromCode, toCode) => _openInTranslate(
                          src,
                          dst,
                          fromCode: fromCode,
                          toCode: toCode,
                        ),
                      ),
                      const VocabScreen(),
                      SettingsScreen(
                        themeMode: themeMode,
                        onThemeModeChanged: AppSettings.setThemeMode,
                      ),
                      OcrScreen(
                        active: _tab == 4,
                        onOpenTranslate: (src, dst, fromCode, toCode) =>
                            _openInTranslate(
                          src,
                          dst,
                          fromCode: fromCode,
                          toCode: toCode,
                        ),
                      ),
                    ],
                  ),
                  // 顶部渐隐遮罩：列表从状态栏下方滚过时柔和淡出，
                  // 避免出现被硬裁掉的半行文字。OCR 页自带深色底，无需遮罩。
                  if (_tab != 4)
                    Positioned(
                      top: 0,
                      left: 0,
                      right: 0,
                      height: MediaQuery.of(innerContext).padding.top + 14,
                      child: IgnorePointer(
                        child: DecoratedBox(
                          decoration: BoxDecoration(
                            gradient: LinearGradient(
                              begin: Alignment.topCenter,
                              end: Alignment.bottomCenter,
                              colors: [
                                bg,
                                bg.withValues(alpha: 0.86),
                                bg.withValues(alpha: 0),
                              ],
                              stops: const [0.0, 0.62, 1.0],
                            ),
                          ),
                        ),
                      ),
                    ),
                ],
              ),
              bottomNavigationBar: AppDock(
                currentIndex: _tab,
                onTap: (i) {
                  FocusManager.instance.primaryFocus?.unfocus();
                  setState(() => _tab = i);
                },
              ),
            );
          },
        ),
      ),
    );
  }
}
