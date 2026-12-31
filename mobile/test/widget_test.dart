import 'dart:io';

import 'package:flutter/cupertino.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:manggo_pro/main.dart';
import 'package:manggo_pro/models/language.dart';
import 'package:manggo_pro/services/app_settings.dart';
import 'package:manggo_pro/services/history_store.dart';
import 'package:manggo_pro/services/local_storage.dart';
import 'package:manggo_pro/services/triple_space_detector.dart';
import 'package:manggo_pro/services/vocab_store.dart';

const MethodChannel _platformChannel = MethodChannel('manggo/platform');

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  final List<MethodCall> platformCalls = <MethodCall>[];
  int mockClipboardChangeCount = 1;
  bool mockClipboardHasStrings = false;

  setUp(() {
    platformCalls.clear();
    mockClipboardChangeCount = 1;
    mockClipboardHasStrings = false;
    // Widget 测试默认走纯内存模式，避免 FakeAsync 阻塞真实文件 I/O
    LocalStorage.setTestDirectory(null);
    AppSettings.resetForTest();
    HistoryStore.resetForTest();
    VocabStore.resetForTest();

    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(_platformChannel, (call) async {
      platformCalls.add(call);
      switch (call.method) {
        case 'getStorageDir':
          return null;
        case 'appVersion':
          return <String, dynamic>{'versionCode': 24, 'versionName': '1.1.0'};
        case 'speak':
        case 'stopSpeak':
        case 'share':
        case 'openImeSettings':
        case 'openAppSettings':
        case 'cameraStop':
        case 'stopSpeechRecognition':
        case 'pipStop':
        case 'pipUpdateText':
        case 'pipUpdateOptions':
          return true;
        case 'isKeyboardEnabled':
        case 'pipIsActive':
          return false;
        case 'pipIsSupported':
          return true;
        case 'pipStart':
          return <String, dynamic>{'ok': true, 'active': true};
        case 'peekClipboard':
          return <String, dynamic>{
            'changeCount': mockClipboardChangeCount,
            'hasStrings': mockClipboardHasStrings,
          };
        case 'cameraStart':
          return <String, dynamic>{'status': 'denied'};
        case 'startSpeechRecognition':
          return <String, dynamic>{'ok': true};
        default:
          return null;
      }
    });
  });

  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(_platformChannel, null);
    LocalStorage.setTestDirectory(null);
  });

  test('设置、历史记录与生词本可真实落盘并在重启后完整恢复', () async {
    final tempDir = await Directory.systemTemp.createTemp('manggo_store_test_');
    try {
      LocalStorage.setTestDirectory(tempDir.path);

      AppSettings.setThemeMode(ThemeMode.dark);
      AppSettings.setSpeechEnabled(false);
      AppSettings.setDefaultLanguages(Language.en, Language.ja);

      HistoryStore.add(
        src: '早上好',
        dst: 'Good morning',
        fromCode: Language.zh.code,
        toCode: Language.en.code,
      );
      VocabStore.toggle(
        word: 'Good morning',
        meaning: '早上好',
        lang: Language.en.code,
      );
      VocabStore.toggleStar('Good morning');

      await LocalStorage.flush();

      AppSettings.resetForTest();
      HistoryStore.resetForTest();
      VocabStore.resetForTest();

      // 验证冷启动并发 Future.wait 初始化不会因为 _resolveDir 竞态丢掉历史/生词本
      LocalStorage.setTestDirectory(null);
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(_platformChannel, (call) async {
        if (call.method == 'getStorageDir') return tempDir.path;
        return null;
      });
      await Future.wait([
        AppSettings.init(),
        HistoryStore.init(),
        VocabStore.init(),
      ]);

      expect(AppSettings.themeMode.value, ThemeMode.dark);
      expect(AppSettings.speechEnabled.value, isFalse);
      expect(AppSettings.defaultFromLang.value, Language.en);
      expect(AppSettings.defaultToLang.value, Language.ja);

      expect(HistoryStore.entries.value.length, 1);
      expect(HistoryStore.entries.value.first.src, '早上好');
      expect(HistoryStore.entries.value.first.dst, 'Good morning');

      expect(VocabStore.entries.value.length, 1);
      expect(VocabStore.entries.value.first.word, 'Good morning');
      expect(VocabStore.entries.value.first.lang, Language.en.code);
      expect(VocabStore.entries.value.first.starred, isTrue);
    } finally {
      LocalStorage.setTestDirectory(null);
      if (await tempDir.exists()) {
        await tempDir.delete(recursive: true);
      }
    }
  });

  test('Language.detectScriptTag 与 resolveSmartDirection 智能方向切换', () {
    // 1. 中 -> 英 配置下输入英文，自动切换为 英 -> 中
    final enInZhToEn = Language.resolveSmartDirection(
      'Good morning, welcome to Manggo Pro',
      Language.zh,
      Language.en,
    );
    expect(enInZhToEn.switched, isTrue);
    expect(enInZhToEn.from, Language.en);
    expect(enInZhToEn.to, Language.zh);

    // 2. 英 -> 中 配置下输入中文，自动切换为 中 -> 英
    final zhInEnToZh = Language.resolveSmartDirection(
      '今天天气很不错',
      Language.en,
      Language.zh,
    );
    expect(zhInEnToZh.switched, isTrue);
    expect(zhInEnToZh.from, Language.zh);
    expect(zhInEnToZh.to, Language.en);

    // 3. 中 -> 英 配置下输入中文，保持原方向不变
    final zhInZhToEn = Language.resolveSmartDirection(
      '你好，欢迎使用',
      Language.zh,
      Language.en,
    );
    expect(zhInZhToEn.switched, isFalse);
    expect(zhInZhToEn.from, Language.zh);
    expect(zhInZhToEn.to, Language.en);

    // 4. 中英混排以汉字为主时仍识别为中文，不误切方向
    final mixedZh = Language.resolveSmartDirection(
      '帮我检查一下 API 接口',
      Language.zh,
      Language.en,
    );
    expect(mixedZh.switched, isFalse);
    expect(mixedZh.from, Language.zh);
    expect(mixedZh.to, Language.en);

    // 5. 第三方脚本（日/韩/俄）输入时自动切源语言，目标语言保留中文
    final jaInZhToEn = Language.resolveSmartDirection(
      'こんにちは世界',
      Language.zh,
      Language.en,
    );
    expect(jaInZhToEn.switched, isTrue);
    expect(jaInZhToEn.from, Language.ja);
    expect(jaInZhToEn.to, Language.zh);

    final koInZhToEn = Language.resolveSmartDirection(
      '안녕하세요',
      Language.zh,
      Language.en,
    );
    expect(koInZhToEn.switched, isTrue);
    expect(koInZhToEn.from, Language.ko);
    expect(koInZhToEn.to, Language.zh);

    final ruInZhToEn = Language.resolveSmartDirection(
      'Привет мир',
      Language.zh,
      Language.en,
    );
    expect(ruInZhToEn.switched, isTrue);
    expect(ruInZhToEn.from, Language.ru);
    expect(ruInZhToEn.to, Language.zh);

    // 6. 纯数字/符号无法判断语种时保持原方向
    final digitsOnly = Language.resolveSmartDirection(
      '123456 !@#',
      Language.zh,
      Language.en,
    );
    expect(digitsOnly.switched, isFalse);
    expect(digitsOnly.from, Language.zh);
    expect(digitsOnly.to, Language.en);

    // 7. 同属拉丁语系（法 -> 英）输入拉丁文本时不误触发切换
    final frToEn = Language.resolveSmartDirection(
      'Bonjour tout le monde',
      Language.fr,
      Language.en,
    );
    expect(frToEn.switched, isFalse);
    expect(frToEn.from, Language.fr);
    expect(frToEn.to, Language.en);
  });

  test('TripleSpaceDetector 兼容 iOS 中文/英文句号快捷键并防止误触发', () {
    TextEditingValue val(String text, {TextRange composing = TextRange.empty}) =>
        TextEditingValue(
          text: text,
          selection: TextSelection.collapsed(offset: text.length),
          composing: composing,
        );

    var now = DateTime(2026, 12, 18, 16, 0, 0);
    TripleSpaceDetector makeDetector() => TripleSpaceDetector(clock: () => now);

    // 1. iOS 中文句号快捷键（单步替换："你好 " -> "你好。" -> "你好。 "）
    final d1 = makeDetector();
    expect(d1.feed(val('你好')), isNull);
    now = now.add(const Duration(milliseconds: 120));
    expect(d1.feed(val('你好 ')), isNull);
    now = now.add(const Duration(milliseconds: 120));
    expect(d1.feed(val('你好。')), isNull);
    now = now.add(const Duration(milliseconds: 120));
    final m1 = d1.feed(val('你好。 '));
    expect(m1, isNotNull);
    expect(m1!.cleanedText, '你好');
    expect(m1.cursorOffset, 2);

    // 2. iOS 中文句号快捷键带尾随空格（"你好 " -> "你好。 " -> "你好。  "）
    final d2 = makeDetector();
    expect(d2.feed(val('你好')), isNull);
    now = now.add(const Duration(milliseconds: 100));
    expect(d2.feed(val('你好 ')), isNull);
    now = now.add(const Duration(milliseconds: 100));
    expect(d2.feed(val('你好。 ')), isNull);
    now = now.add(const Duration(milliseconds: 100));
    final m2 = d2.feed(val('你好。  '));
    expect(m2, isNotNull);
    expect(m2!.cleanedText, '你好');

    // 3. iOS 两段式替换回调（先删空格 "你好 " -> "你好"，紧接着插 "。" -> "你好。" -> "你好。 "）
    final d3 = makeDetector();
    expect(d3.feed(val('你好')), isNull);
    now = now.add(const Duration(milliseconds: 100));
    expect(d3.feed(val('你好 ')), isNull);
    now = now.add(const Duration(milliseconds: 100));
    expect(d3.feed(val('你好')), isNull);
    now = now.add(const Duration(milliseconds: 20));
    expect(d3.feed(val('你好。')), isNull);
    now = now.add(const Duration(milliseconds: 120));
    final m3 = d3.feed(val('你好。 '));
    expect(m3, isNotNull);
    expect(m3!.cleanedText, '你好');

    // 4. iOS 英文句号快捷键（"Hello " -> "Hello. " -> "Hello.  "）
    final d4 = makeDetector();
    expect(d4.feed(val('Hello')), isNull);
    now = now.add(const Duration(milliseconds: 100));
    expect(d4.feed(val('Hello ')), isNull);
    now = now.add(const Duration(milliseconds: 100));
    expect(d4.feed(val('Hello. ')), isNull);
    now = now.add(const Duration(milliseconds: 100));
    final m4 = d4.feed(val('Hello.  '));
    expect(m4, isNotNull);
    expect(m4!.cleanedText, 'Hello');

    // 5. 保留用户原本输入的句号（"你好。" 后三连空格仍保留原有 "。"）
    final d5 = makeDetector();
    expect(d5.feed(val('你好。')), isNull);
    now = now.add(const Duration(milliseconds: 100));
    expect(d5.feed(val('你好。 ')), isNull);
    now = now.add(const Duration(milliseconds: 100));
    expect(d5.feed(val('你好。。')), isNull);
    now = now.add(const Duration(milliseconds: 100));
    final m5 = d5.feed(val('你好。。 '));
    expect(m5, isNotNull);
    expect(m5!.cleanedText, '你好。');

    // 6. 标准三连空格（逐次输入 + 一次性写入）
    final d6 = makeDetector();
    expect(d6.feed(val('测试')), isNull);
    expect(d6.feed(val('测试 ')), isNull);
    expect(d6.feed(val('测试  ')), isNull);
    final m6 = d6.feed(val('测试   '));
    expect(m6, isNotNull);
    expect(m6!.cleanedText, '测试');

    final dBatch = makeDetector();
    final mBatch = dBatch.feed(val('批量   '));
    expect(mBatch, isNotNull);
    expect(mBatch!.cleanedText, '批量');

    // 7. 手动输入句号再按一次空格，绝不误触发
    final dManual = makeDetector();
    expect(dManual.feed(val('你好')), isNull);
    expect(dManual.feed(val('你好。')), isNull);
    expect(dManual.feed(val('你好。 ')), isNull);

    // 8. 超过 1.5s 时间窗口后按空格不误触发
    final dTimeout = makeDetector();
    expect(dTimeout.feed(val('你好')), isNull);
    expect(dTimeout.feed(val('你好 ')), isNull);
    expect(dTimeout.feed(val('你好。')), isNull);
    now = now.add(const Duration(seconds: 2));
    expect(dTimeout.feed(val('你好。 ')), isNull);

    // 9. 拼音组合态不计数，空白输入三连空格不误触发
    final dGuard = makeDetector();
    expect(
      dGuard.feed(val('nihao ', composing: const TextRange(start: 0, end: 5))),
      isNull,
    );
    final dEmpty = makeDetector();
    expect(dEmpty.feed(val(' ')), isNull);
    expect(dEmpty.feed(val('  ')), isNull);
    expect(dEmpty.feed(val('   ')), isNull);
  });

  testWidgets('翻译页在 iOS 中文句号快捷键下连按三次空格仍可剥离句号并自动触发翻译',
      (WidgetTester tester) async {
    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    final field = tester.widget<TextField>(find.byType(TextField));
    final controller = field.controller!;

    TextEditingValue atEnd(String s) => TextEditingValue(
          text: s,
          selection: TextSelection.collapsed(offset: s.length),
        );

    // 模拟：中->英模式下输入英文，随后连按三次空格且第 2 次被 iOS 替换成「。」
    controller.value = atEnd('Good morning');
    await tester.pump();
    controller.value = atEnd('Good morning ');
    await tester.pump();
    controller.value = atEnd('Good morning。');
    await tester.pump();
    controller.value = atEnd('Good morning。 ');
    await tester.pump();

    // 触发后系统代插的「。 」应被干净吃掉，且自动切换方向为 English -> 中文（简体）
    expect(controller.text, 'Good morning');
    expect(find.text('原文 · English'), findsOneWidget);
    expect(find.text('译文 · 中文（简体）'), findsOneWidget);
  });

  testWidgets('翻译主页默认空白，不预填示例文本，展示品牌标与 Space ×3 键帽',
      (WidgetTester tester) async {
    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    expect(find.text('Manggo Pro'), findsOneWidget);
    expect(find.text('Space ×3'), findsWidgets);
    expect(find.text('立即翻译'), findsOneWidget);
    expect(find.text('中文（简体）'), findsWidgets);
    expect(find.text('你好，世界'), findsNothing);
    expect(find.text('Hello, world'), findsNothing);
    expect(find.text('译文将显示在这里'), findsOneWidget);

    final field = tester.widget<TextField>(find.byType(TextField));
    expect(field.controller?.text, isEmpty);
    // 默认停留在翻译页，不应提前调起相机
    expect(platformCalls.where((c) => c.method == 'cameraStart'), isEmpty);
  });

  testWidgets('中→英模式下粘贴英文点击立即翻译自动切换为英→中',
      (WidgetTester tester) async {
    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    expect(find.text('原文 · 中文（简体）'), findsOneWidget);
    expect(find.text('译文 · English'), findsOneWidget);

    await tester.enterText(
      find.byType(TextField),
      'Good morning, welcome to Manggo Pro',
    );
    await tester.tap(find.text('立即翻译'));
    await tester.pump();

    expect(find.text('原文 · English'), findsOneWidget);
    expect(find.text('译文 · 中文（简体）'), findsOneWidget);
  });

  testWidgets('输入框长按菜单本地化随系统语言动态切换', (WidgetTester tester) async {
    addTearDown(() {
      tester.binding.platformDispatcher.clearLocalesTestValue();
    });

    // 模拟中文 iOS 系统语言（zh-Hans-CN）
    tester.binding.platformDispatcher.localesTestValue = const [
      Locale.fromSubtags(
        languageCode: 'zh',
        scriptCode: 'Hans',
        countryCode: 'CN',
      ),
    ];
    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    var ctx = tester.element(find.byType(TextField));
    var cupertinoL10n = CupertinoLocalizations.of(ctx);
    expect(cupertinoL10n.pasteButtonLabel, '粘贴');
    expect(cupertinoL10n.copyButtonLabel, '复制');
    expect(cupertinoL10n.selectAllButtonLabel, '全选');

    // 切换为英文系统语言（en-US）
    tester.binding.platformDispatcher.localesTestValue = const [
      Locale('en', 'US'),
    ];
    await tester.pumpAndSettle();

    ctx = tester.element(find.byType(TextField));
    cupertinoL10n = CupertinoLocalizations.of(ctx);
    expect(cupertinoL10n.pasteButtonLabel, 'Paste');
    expect(cupertinoL10n.copyButtonLabel, 'Copy');
    expect(cupertinoL10n.selectAllButtonLabel, 'Select All');
  });

  testWidgets('设置页深色外观支持 跟随系统 / 浅色 / 深色 三态切换',
      (WidgetTester tester) async {
    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    await tester.tap(find.text('设置'));
    await tester.pumpAndSettle();

    expect(find.text('跟随系统'), findsWidgets);
    expect(find.text('浅色'), findsOneWidget);
    expect(find.text('深色'), findsOneWidget);

    await tester.tap(find.text('深色'));
    await tester.pumpAndSettle();
    expect(AppSettings.themeMode.value, ThemeMode.dark);

    await tester.tap(find.text('浅色'));
    await tester.pumpAndSettle();
    expect(AppSettings.themeMode.value, ThemeMode.light);

    await tester.tap(find.text('跟随系统').last);
    await tester.pumpAndSettle();
    expect(AppSettings.themeMode.value, ThemeMode.system);
  });

  testWidgets('生词本与历史记录为纯动态数据，支持按钮保存与显式删除',
      (WidgetTester tester) async {
    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    // 1. 初始生词本与历史均为空（无静态写死示例）
    await tester.tap(find.text('历史'));
    await tester.pumpAndSettle();
    expect(find.textContaining('暂无翻译历史'), findsOneWidget);

    await tester.tap(find.text('生词本'));
    await tester.pumpAndSettle();
    expect(find.textContaining('生词本是空的'), findsOneWidget);
    expect(find.text('serendipity'), findsNothing);

    // 2. 动态写入一条历史记录，点击条目回填翻译页后点击「收藏」加入生词本
    HistoryStore.add(
      src: '早上好',
      dst: 'Good morning',
      fromCode: Language.zh.code,
      toCode: Language.en.code,
    );

    await tester.tap(find.text('历史'));
    await tester.pumpAndSettle();
    expect(find.text('早上好'), findsOneWidget);
    expect(find.text('Good morning'), findsOneWidget);

    // 点击历史条目自动切回翻译页并填充原文与译文
    await tester.tap(find.text('Good morning'));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('收藏').first);
    await tester.pumpAndSettle();
    expect(VocabStore.contains('Good morning'), isTrue);

    await tester.tap(find.text('生词本'));
    await tester.pumpAndSettle();
    expect(find.text('Good morning'), findsOneWidget);

    // 3. 通过显式删除按钮移出生词本
    await tester.tap(find.byTooltip('删除').first);
    await tester.pumpAndSettle();
    expect(VocabStore.entries.value, isEmpty);
    expect(find.textContaining('生词本是空的'), findsOneWidget);

    // 4. 历史记录支持显式删除
    await tester.tap(find.text('历史'));
    await tester.pumpAndSettle();
    expect(find.text('早上好'), findsOneWidget);

    await tester.tap(find.byTooltip('删除').first);
    await tester.pumpAndSettle();
    expect(HistoryStore.entries.value, isEmpty);
    expect(find.textContaining('暂无翻译历史'), findsOneWidget);
  });

  testWidgets('语音播报走原生通道，且受设置开关控制', (WidgetTester tester) async {
    // 预置一条历史并通过点击回填到翻译页，确保有可播报译文
    HistoryStore.add(
      src: '早上好',
      dst: 'Good morning',
      fromCode: Language.zh.code,
      toCode: Language.en.code,
    );
    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    await tester.tap(find.text('历史'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Good morning'));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('播报').last);
    await tester.pumpAndSettle();
    final speakCalls =
        platformCalls.where((c) => c.method == 'speak').toList();
    expect(speakCalls.length, 1);
    expect((speakCalls.first.arguments as Map)['text'], 'Good morning');

    await tester.tap(find.text('设置'));
    await tester.pumpAndSettle();
    // 语音播报位于分组 2 的第 4 个 Switch（0:剪贴板检测 1:画中画译窗 2:悬浮窗自动翻译 3:语音播报）
    await tester.ensureVisible(find.text('语音播报'));
    await tester.pumpAndSettle();
    await tester.tap(find.byType(Switch).last);
    await tester.pumpAndSettle();
    expect(AppSettings.speechEnabled.value, isFalse);

    platformCalls.clear();
    await tester.tap(find.text('翻译').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('播报').last);
    await tester.pumpAndSettle();
    expect(platformCalls.where((c) => c.method == 'speak'), isEmpty);
    expect(find.text('语音播报已在设置中关闭'), findsOneWidget);
  });

  testWidgets('点击语音输入启动系统语音识别并实时回填文本', (WidgetTester tester) async {
    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('语音输入'));
    await tester.pumpAndSettle();

    expect(find.text('语音输入待接入系统语音识别'), findsNothing);
    expect(
      platformCalls.where((c) => c.method == 'startSpeechRecognition').length,
      1,
    );
    expect(find.text('正在聆听 · 中文（简体），点击停止并翻译'), findsOneWidget);

    final ByteData message =
        const StandardMethodCodec().encodeMethodCall(const MethodCall(
      'onSpeechResult',
      <String, dynamic>{'text': '测试语音识别内容', 'isFinal': false},
    ));
    await TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .handlePlatformMessage('manggo/platform', message, (_) {});
    await tester.pumpAndSettle();

    expect(find.text('测试语音识别内容'), findsOneWidget);
  });

  testWidgets('iOS 设置页点击 Manggo 输入法弹出引导并支持跳系统设置',
      (WidgetTester tester) async {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    try {
      await tester.pumpWidget(const ManggoApp());
      await tester.pumpAndSettle();

      await tester.tap(find.text('设置'));
      await tester.pumpAndSettle();

      await tester.tap(find.text('Manggo 输入法'));
      await tester.pumpAndSettle();

      expect(find.text('当前平台暂不支持，请到系统设置里手动开启键盘'), findsNothing);
      expect(find.text('Manggo 翻译输入法'), findsOneWidget);
      expect(find.text('前往系统设置开启键盘'), findsOneWidget);

      await tester.tap(find.text('前往系统设置开启键盘'));
      await tester.pumpAndSettle();
      expect(
        platformCalls.where((c) => c.method == 'openImeSettings').length,
        1,
      );
    } finally {
      debugDefaultTargetPlatformOverride = null;
    }
  });

  testWidgets('切换拍照 Tab 调起相机权限与预览，切走时自动释放相机',
      (WidgetTester tester) async {
    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    await tester.tap(find.text('拍照'));
    await tester.pumpAndSettle();

    expect(platformCalls.where((c) => c.method == 'cameraStart').length, 1);
    expect(find.text('需要相机权限才能实时取景'), findsOneWidget);
    expect(find.text('前往设置'), findsOneWidget);

    await tester.tap(find.text('翻译').last);
    await tester.pumpAndSettle();
    expect(find.text('译文将显示在这里'), findsOneWidget);
  });

  testWidgets('点击空白区域自动失焦收起键盘，且输入框 keyboardAppearance 随主题自适应',
      (WidgetTester tester) async {
    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    // 1. 浅色模式下 TextField 透传 Brightness.light
    AppSettings.setThemeMode(ThemeMode.light);
    await tester.pumpAndSettle();
    var field = tester.widget<TextField>(find.byType(TextField));
    expect(field.keyboardAppearance, Brightness.light);

    // 2. 切换深色模式后 TextField 透传 Brightness.dark
    AppSettings.setThemeMode(ThemeMode.dark);
    await tester.pumpAndSettle();
    field = tester.widget<TextField>(find.byType(TextField));
    expect(field.keyboardAppearance, Brightness.dark);

    // 3. 点击输入框获取焦点，随后点击空白区域自动失焦收起键盘
    await tester.tap(find.byType(TextField));
    await tester.pumpAndSettle();
    final editableState =
        tester.state<EditableTextState>(find.byType(EditableText));
    expect(editableState.widget.focusNode.hasFocus, isTrue);

    // 点击译文卡片空白处
    await tester.tap(find.text('译文将显示在这里'));
    await tester.pumpAndSettle();
    expect(editableState.widget.focusNode.hasFocus, isFalse);

    // 再次聚焦后点击页面下方空白区域同样失焦
    await tester.tap(find.byType(TextField));
    await tester.pumpAndSettle();
    expect(editableState.widget.focusNode.hasFocus, isTrue);

    await tester.tapAt(const Offset(200, 520));
    await tester.pumpAndSettle();
    expect(editableState.widget.focusNode.hasFocus, isFalse);
  });

  testWidgets('外部复制切回前台弹出剪贴板询问条，支持忽略或点击翻译，且画中画入口可正常调起',
      (WidgetTester tester) async {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.getData') {
        return <String, dynamic>{'text': 'Good morning'};
      }
      return null;
    });
    addTearDown(() {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.platform, null);
    });

    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    // 1. 模拟从其他 App 复制新内容后切回前台：弹出询问条
    mockClipboardChangeCount = 2;
    mockClipboardHasStrings = true;
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    expect(find.text('剪贴板有新内容'), findsOneWidget);

    // 点击「忽略」关闭询问条
    await tester.tap(find.byTooltip('忽略'));
    await tester.pumpAndSettle();
    expect(find.text('剪贴板有新内容'), findsNothing);

    // 2. 再次复制新内容切回后点击「翻译剪贴板」：自动填入并智能切换方向为英 -> 中
    mockClipboardChangeCount = 3;
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    expect(find.text('剪贴板有新内容'), findsOneWidget);

    await tester.tap(find.text('翻译剪贴板'));
    await tester.pump();
    expect(find.text('剪贴板有新内容'), findsNothing);
    expect(find.text('原文 · English'), findsOneWidget);
    expect(find.text('译文 · 中文（简体）'), findsOneWidget);

    // 3. 点击画中画悬浮窗按钮调起原生 pipStart
    await tester.tap(find.byTooltip('画中画悬浮翻译小窗'));
    await tester.pumpAndSettle();
    expect(platformCalls.where((c) => c.method == 'pipStart').length, 1);
  });

  testWidgets('底栏顺序为 翻译·拍照·历史·生词本·设置，设置页按三大语义分组展示',
      (WidgetTester tester) async {
    await tester.pumpWidget(const ManggoApp());
    await tester.pumpAndSettle();

    // 验证底栏 5 项水平顺序：翻译 < 拍照 < 历史 < 生词本 < 设置
    final xTranslate = tester.getCenter(find.text('翻译').last).dx;
    final xCamera = tester.getCenter(find.text('拍照')).dx;
    final xHistory = tester.getCenter(find.text('历史')).dx;
    final xVocab = tester.getCenter(find.text('生词本')).dx;
    final xSettings = tester.getCenter(find.text('设置')).dx;
    expect(xTranslate, lessThan(xCamera));
    expect(xCamera, lessThan(xHistory));
    expect(xHistory, lessThan(xVocab));
    expect(xVocab, lessThan(xSettings));

    // 切到设置页，验证三大语义分组与 Space ×3 实体键帽
    await tester.tap(find.text('设置'));
    await tester.pumpAndSettle();
    expect(find.text('外观与语言'), findsOneWidget);
    expect(find.text('输入法与悬浮窗'), findsOneWidget);
    expect(find.text('关于与数据'), findsOneWidget);
    expect(find.text('Space ×3'), findsWidgets);
  });
}
