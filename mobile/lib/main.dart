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
  /// Tab 顺序：0 翻译 · 1 拍照 · 2 历史 · 3 生词本 · 4 设置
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
    final isOcrTab = _tab == 1;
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
        value: (_isDark || isOcrTab)
            ? SystemUiOverlayStyle.light
            : SystemUiOverlayStyle.dark,
        child: Builder(
          builder: (innerContext) {
            final bg = Theme.of(innerContext).scaffoldBackgroundColor;
            return Scaffold(
              body: Stack(
                children: [
                  IndexedStack(
                    index: _tab,
                    children: [
                      TranslateScreen(
                        seed: _seed,
                        onOpenCamera: () => setState(() => _tab = 1),
                      ),
                      OcrScreen(
                        active: isOcrTab,
                        onOpenTranslate: (src, dst, fromCode, toCode) =>
                            _openInTranslate(
                          src,
                          dst,
                          fromCode: fromCode,
                          toCode: toCode,
                        ),
                      ),
                      HistoryScreen(
                        onOpen: (src, dst, fromCode, toCode) =>
                            _openInTranslate(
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
                    ],
                  ),
                  // 顶部渐隐遮罩：浅/深列表从状态栏下方滚过时柔和淡出（OCR 全屏黑底无需遮罩）
                  if (!isOcrTab)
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
                darkOverride: isOcrTab,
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
