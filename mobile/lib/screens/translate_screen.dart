import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:manggo_pro/app_theme.dart';
import 'package:manggo_pro/models/language.dart';
import 'package:manggo_pro/screens/language_select_screen.dart';
import 'package:manggo_pro/services/app_settings.dart';
import 'package:manggo_pro/services/history_store.dart';
import 'package:manggo_pro/services/platform_service.dart';
import 'package:manggo_pro/services/translation_service.dart';
import 'package:manggo_pro/services/triple_space_detector.dart';
import 'package:manggo_pro/services/vocab_store.dart';
import 'package:manggo_pro/widgets/app_brand_mark.dart';
import 'package:manggo_pro/widgets/ios_keyboard_guide_sheet.dart';
import 'package:manggo_pro/widgets/language_chip.dart';
import 'package:manggo_pro/widgets/translate_card.dart';

class TranslateScreen extends StatefulWidget {
  /// 切到「拍照」Tab（由 main.dart 注入）
  final VoidCallback? onOpenCamera;

  /// 从历史页 / 拍照页点条目复用：把原文/译文送回翻译页（由 main.dart 注入）
  final ValueListenable<TranslateSeed?>? seed;

  const TranslateScreen({super.key, this.onOpenCamera, this.seed});

  @override
  State<TranslateScreen> createState() => _TranslateScreenState();
}

/// 历史页 / 拍照页回填用的一对文本（可选带语言对）
class TranslateSeed {
  final String src;
  final String dst;
  final String? fromCode;
  final String? toCode;

  const TranslateSeed(
    this.src,
    this.dst, {
    this.fromCode,
    this.toCode,
  });
}

class _TranslateScreenState extends State<TranslateScreen>
    with WidgetsBindingObserver {
  late Language _src = AppSettings.defaultFromLang.value;
  late Language _dst = AppSettings.defaultToLang.value;
  final _srcController = TextEditingController();
  final _srcFocus = FocusNode();
  String _dstText = '';
  int? _lastLatencyMs;
  bool _translating = false;
  bool _listening = false;
  bool _pipBusy = false;
  bool _spaceGuard = false;

  bool get _pipActive => PlatformService.pipActive.value;

  /// 剪贴板轻探测：记录最近一次已处理的 changeCount，避免重复提示
  int? _pendingClipboardChangeCount;
  bool _showClipboardPrompt = false;

  /// 上次翻译的错误信息；非空时译文卡显示错误而不是空白
  String? _dstErr;

  bool get _favDst => VocabStore.contains(_dstText);

  /// 兼容 iOS 句号快捷键（双击空格插「。」/「. 」）的三连空格检测器
  final TripleSpaceDetector _tripleSpaceDetector = TripleSpaceDetector();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _srcController.addListener(_onInputChanged);
    _srcFocus.addListener(_onFocusChanged);
    VocabStore.entries.addListener(_onStoreChanged);
    AppSettings.defaultFromLang.addListener(_onDefaultLangChanged);
    AppSettings.defaultToLang.addListener(_onDefaultLangChanged);
    AppSettings.pipAutoTranslate.addListener(_syncPipOptions);
    PlatformService.pipActive.addListener(_onStoreChanged);
    widget.seed?.addListener(_applySeed);

    PlatformService.setPipCallbacks(
      onState: (_) {
        if (!mounted) return;
        setState(() {});
      },
      onTranslated: (src, dst, fromCode, toCode) {
        HistoryStore.add(
          src: src,
          dst: dst,
          fromCode: fromCode,
          toCode: toCode,
        );
      },
    );
    PlatformService.pipIsActive();
    PlatformService.setClipboardCallback(_handleClipboardPeek);
    _checkExternalClipboard();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    if (_listening) {
      PlatformService.stopSpeechRecognition();
    }
    PlatformService.clearSpeechCallbacks();
    PlatformService.clearPipCallbacks();
    PlatformService.clearClipboardCallback();
    widget.seed?.removeListener(_applySeed);
    PlatformService.pipActive.removeListener(_onStoreChanged);
    AppSettings.pipAutoTranslate.removeListener(_syncPipOptions);
    AppSettings.defaultFromLang.removeListener(_onDefaultLangChanged);
    AppSettings.defaultToLang.removeListener(_onDefaultLangChanged);
    VocabStore.entries.removeListener(_onStoreChanged);
    _srcFocus.removeListener(_onFocusChanged);
    _srcFocus.dispose();
    _srcController.removeListener(_onInputChanged);
    _srcController.dispose();
    super.dispose();
  }

  void _onFocusChanged() {
    if (mounted) setState(() {});
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _checkExternalClipboard();
      Future<void>.delayed(const Duration(milliseconds: 280), () {
        if (mounted) _checkExternalClipboard();
      });
    }
  }

  void _handleClipboardPeek(ClipboardPeek peek) {
    if (!mounted) return;
    if (!AppSettings.clipboardTranslateEnabled.value) return;
    if (!peek.hasStrings || peek.changeCount <= 0) return;
    if (peek.changeCount == AppSettings.lastHandledClipboardCount) {
      return;
    }
    _pendingClipboardChangeCount = peek.changeCount;
    if (!_showClipboardPrompt) {
      setState(() => _showClipboardPrompt = true);
    }
  }

  Future<void> _checkExternalClipboard() async {
    if (!AppSettings.clipboardTranslateEnabled.value) return;
    final peek = await PlatformService.peekClipboard();
    if (!mounted || peek == null) return;
    _handleClipboardPeek(peek);
  }

  Future<void> _translateFromClipboard() async {
    final handled = _pendingClipboardChangeCount;
    if (handled != null) {
      AppSettings.setLastHandledClipboardCount(handled);
    }
    setState(() => _showClipboardPrompt = false);
    final data = await Clipboard.getData(Clipboard.kTextPlain);
    if (!mounted) return;
    final text = data?.text?.trim() ?? '';
    if (text.isEmpty) {
      _toast('剪贴板里没有可翻译的文本');
      return;
    }
    _spaceGuard = true;
    _srcController.value = TextEditingValue(
      text: text,
      selection: TextSelection.collapsed(offset: text.length),
    );
    _tripleSpaceDetector.reset(_srcController.value);
    _spaceGuard = false;
    await _translate();
  }

  void _dismissClipboardPrompt() {
    final handled = _pendingClipboardChangeCount;
    if (handled != null) {
      AppSettings.setLastHandledClipboardCount(handled);
    }
    setState(() => _showClipboardPrompt = false);
  }

  void _syncPipOptions() {
    if (!_pipActive || !mounted) return;
    final isDark = Theme.of(context).brightness == Brightness.dark;
    PlatformService.pipUpdateOptions(
      isDark: isDark,
      autoTranslate: AppSettings.pipAutoTranslate.value,
    );
  }

  Future<void> _togglePipWindow() async {
    if (_pipBusy) return;
    setState(() => _pipBusy = true);
    try {
      if (_pipActive) {
        await PlatformService.pipStop();
        if (mounted) {
          _toast('已关闭悬浮翻译小窗');
        }
        return;
      }
      final isDark = Theme.of(context).brightness == Brightness.dark;
      final res = await PlatformService.pipStart(
        isDark: isDark,
        autoTranslate: AppSettings.pipAutoTranslate.value,
      );
      if (!mounted) return;
      if (!res.ok) {
        _toast(res.error ?? '当前设备暂不支持画中画悬浮窗');
        return;
      }
      _toast('悬浮翻译小窗已开启，可切到任意 App 复制后点 ▶ 翻译');
    } finally {
      if (mounted) setState(() => _pipBusy = false);
    }
  }

  TranslateSeed? _lastSeed;

  void _onDefaultLangChanged() {
    if (!mounted) return;
    setState(() {
      _src = AppSettings.defaultFromLang.value;
      _dst = AppSettings.defaultToLang.value;
    });
  }

  /// 历史页 / 拍照页点了某条记录：把原文/译文与语言对塞回输入框与译文卡
  void _applySeed() {
    final seed = widget.seed?.value;
    if (seed == null || identical(seed, _lastSeed)) return;
    _lastSeed = seed;
    _spaceGuard = true;
    _srcController.value = TextEditingValue(
      text: seed.src,
      selection: TextSelection.collapsed(offset: seed.src.length),
    );
    _tripleSpaceDetector.reset(_srcController.value);
    _spaceGuard = false;
    setState(() {
      if (seed.fromCode != null) {
        _src = Language.byCode(seed.fromCode!, fallback: _src);
      }
      if (seed.toCode != null) {
        _dst = Language.byCode(seed.toCode!, fallback: _dst);
      }
      _dstText = seed.dst;
      _dstErr = null;
      _lastLatencyMs = null;
    });
    _toast('已载入翻译内容');
  }

  void _onStoreChanged() {
    if (mounted) setState(() {});
  }

  void _onInputChanged() {
    if (_spaceGuard) return;
    final match = _tripleSpaceDetector.feed(_srcController.value);
    if (match == null) {
      if (mounted) setState(() {});
      return;
    }
    _spaceGuard = true;
    _srcController.value = TextEditingValue(
      text: match.cleanedText,
      selection: TextSelection.collapsed(offset: match.cursorOffset),
    );
    _tripleSpaceDetector.reset(_srcController.value);
    _spaceGuard = false;
    _translate();
  }

  void _clearInput() {
    _spaceGuard = true;
    _srcController.clear();
    _tripleSpaceDetector.reset(_srcController.value);
    _spaceGuard = false;
    setState(() {
      _dstText = '';
      _dstErr = null;
      _lastLatencyMs = null;
    });
  }

  Future<void> _translate() async {
    FocusManager.instance.primaryFocus?.unfocus();
    final src = _srcController.text.trim();
    if (src.isEmpty) {
      _toast('先输入要翻译的内容');
      return;
    }
    if (_translating) return;
    final dir = Language.resolveSmartDirection(src, _src, _dst);
    setState(() {
      if (dir.switched) {
        _src = dir.from;
        _dst = dir.to;
      }
      _translating = true;
      _dstErr = null;
    });

    final sw = Stopwatch()..start();
    final fromCode = dir.from.code;
    final toCode = dir.to.code;
    final r = await TranslationService.translate(
      text: src,
      from: fromCode,
      to: toCode,
    );
    sw.stop();
    if (!mounted) return;
    setState(() {
      _translating = false;
      if (r.isOk) {
        _dstText = r.text!;
        _dstErr = null;
        _lastLatencyMs = sw.elapsedMilliseconds;
      } else {
        _dstErr = r.error;
        _lastLatencyMs = null;
      }
    });
    if (r.isOk) {
      HistoryStore.add(
        src: src,
        dst: r.text!,
        fromCode: fromCode,
        toCode: toCode,
      );
      if (_pipActive) {
        PlatformService.pipUpdateText(
          src: src,
          dst: r.text!,
          isDark: Theme.of(context).brightness == Brightness.dark,
        );
      }
    } else {
      _toast(r.error ?? '翻译失败');
    }
  }

  void _pick(bool isSource) async {
    final chosen = await Navigator.of(context).push<Language>(
      MaterialPageRoute(
        builder: (_) =>
            LanguageSelectScreen(current: isSource ? _src.code : _dst.code),
      ),
    );
    if (chosen != null) {
      setState(() => isSource ? _src = chosen : _dst = chosen);
    }
  }

  void _swap() => setState(() {
        final t = _src;
        _src = _dst;
        _dst = t;
      });

  // ---------------- 语音输入（系统语音识别） ----------------

  Future<void> _toggleSpeechInput() async {
    if (_listening) {
      setState(() => _listening = false);
      await PlatformService.stopSpeechRecognition();
      if (mounted && _srcController.text.trim().isNotEmpty) {
        await _translate();
      }
      return;
    }

    PlatformService.setSpeechCallbacks(
      onResult: (text, isFinal) {
        if (!mounted) return;
        final trimmed = text.trim();
        if (trimmed.isNotEmpty) {
          _spaceGuard = true;
          _srcController.value = TextEditingValue(
            text: trimmed,
            selection: TextSelection.collapsed(offset: trimmed.length),
          );
          _tripleSpaceDetector.reset(_srcController.value);
          _spaceGuard = false;
          setState(() {});
        }
        if (isFinal) {
          setState(() => _listening = false);
          if (trimmed.isNotEmpty) {
            _translate();
          }
        }
      },
      onState: (listening, error) {
        if (!mounted) return;
        setState(() => _listening = listening);
        if (error != null && error.trim().isNotEmpty) {
          _toast('语音识别中断：$error');
        }
      },
    );

    final start =
        await PlatformService.startSpeechRecognition(lang: _src.code);
    if (!mounted) return;
    if (!start.ok) {
      if (start.code == 'permission_denied') {
        await _showPermissionDialog(
          title: '需要语音识别与麦克风权限',
          content: start.error ?? '请在系统设置中允许麦克风与语音识别权限后重试。',
        );
      } else {
        _toast(start.error ?? '当前设备暂不支持系统语音识别');
      }
      return;
    }

    setState(() => _listening = true);
    _toast('正在聆听（${_src.name}），说完后再次点击停止');
  }

  Future<void> _showPermissionDialog({
    required String title,
    required String content,
  }) async {
    await showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(title),
        content: Text(content),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('取消'),
          ),
          TextButton(
            onPressed: () {
              Navigator.pop(dialogContext);
              PlatformService.openAppSettings();
            },
            child: const Text('前往设置'),
          ),
        ],
      ),
    );
  }

  void _toast(String message) {
    final messenger = ScaffoldMessenger.maybeOf(context);
    if (messenger == null) return;
    messenger.hideCurrentSnackBar();
    messenger.showSnackBar(SnackBar(
      content: Text(message),
      duration: const Duration(milliseconds: 1600),
      behavior: SnackBarBehavior.floating,
    ));
  }

  Future<void> _copy(String text) async {
    if (text.trim().isEmpty) {
      _toast('没有可复制的内容');
      return;
    }
    await Clipboard.setData(ClipboardData(text: text));
    final peek = await PlatformService.peekClipboard();
    if (peek != null) {
      AppSettings.setLastHandledClipboardCount(peek.changeCount);
    }
    _toast('已复制');
  }

  Future<void> _speak(String text, Language lang) async {
    if (!AppSettings.speechEnabled.value) {
      _toast('语音播报已在设置中关闭');
      return;
    }
    if (text.trim().isEmpty) {
      _toast('没有可播报的内容');
      return;
    }
    final ok = await PlatformService.speak(text, lang: lang.code);
    if (!ok && mounted) _toast('当前设备不支持语音播报');
  }

  void _toggleFav(bool isSource) {
    final word = isSource ? _srcController.text : _dstText;
    final meaning = isSource ? _dstText : _srcController.text;
    final lang = (isSource ? _src : _dst).code;
    if (word.trim().isEmpty) {
      _toast(isSource ? '没有可收藏的内容' : '没有可收藏的译文');
      return;
    }
    final added = VocabStore.toggle(word: word, meaning: meaning, lang: lang);
    setState(() {});
    _toast(added ? '已加入生词本' : '已从生词本移除');
  }

  Future<void> _share() async {
    final src = _srcController.text.trim();
    if (src.isEmpty && _dstText.isEmpty) {
      _toast('没有可分享的内容');
      return;
    }
    final ok = await PlatformService.share('$src\n$_dstText'.trim());
    if (!ok && mounted) _toast('当前设备不支持分享');
  }

  Future<void> _openImeAction() async {
    if (defaultTargetPlatform == TargetPlatform.iOS) {
      await showIosKeyboardGuideSheet(context);
      return;
    }
    final ok = await PlatformService.showImePicker();
    if (!ok && mounted) {
      await PlatformService.openImeSettings();
    }
  }

  void _showMore() {
    showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      builder: (sheetContext) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              leading: const Icon(Icons.share_outlined, size: 20),
              title: const Text('分享原文与译文'),
              onTap: () {
                Navigator.pop(sheetContext);
                _share();
              },
            ),
            ListTile(
              leading: const Icon(Icons.swap_horiz_rounded, size: 20),
              title: const Text('交换源语言与目标语言'),
              onTap: () {
                Navigator.pop(sheetContext);
                _swap();
              },
            ),
            ListTile(
              leading: const Icon(Icons.clear_all_rounded, size: 20),
              title: const Text('清空当前输入'),
              onTap: () {
                Navigator.pop(sheetContext);
                _clearInput();
              },
            ),
            ListTile(
              leading: const Icon(Icons.keyboard_alt_outlined, size: 20),
              title: const Text('Manggo 翻译输入法'),
              subtitle: const Text('任意 App 输入框连按三次空格原地转译'),
              onTap: () {
                Navigator.pop(sheetContext);
                _openImeAction();
              },
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final topInset = MediaQuery.of(context).padding.top;
    final accent = Manggo.accentOf(isDark);
    final accentInk = Manggo.accentInkOf(isDark);
    final muted = Manggo.textMutedOf(isDark);
    final secondary = Manggo.textSecondaryOf(isDark);
    final isAndroid = defaultTargetPlatform == TargetPlatform.android;
    final pipLabel = isAndroid
        ? (_pipActive ? '悬浮窗已开' : '悬浮窗')
        : (_pipActive ? '画中画已开' : '画中画');
    final charCount = _srcController.text.length;

    return SingleChildScrollView(
      keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
      padding: EdgeInsets.fromLTRB(16, 8 + topInset, 16, 20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // 顶部品牌栏：方案 A 品牌标 + Manggo Pro | 画中画状态按钮 + 更多
          SizedBox(
            height: 44,
            child: Row(
              children: [
                const AppBrandMark(size: 24),
                const SizedBox(width: 8),
                Text(
                  'Manggo Pro',
                  style: TextStyle(
                    fontSize: 17,
                    fontWeight: FontWeight.w600,
                    color: Manggo.textPrimaryOf(isDark),
                  ),
                ),
                const Spacer(),
                Tooltip(
                  message: _pipActive ? '关闭悬浮翻译小窗' : '画中画悬浮翻译小窗',
                  child: Material(
                    color: _pipActive
                        ? Manggo.accentSoftOf(isDark)
                        : Manggo.raisedBgOf(isDark),
                    borderRadius: BorderRadius.circular(Manggo.radiusChip),
                    child: InkWell(
                      onTap: _togglePipWindow,
                      borderRadius: BorderRadius.circular(Manggo.radiusChip),
                      child: Container(
                        height: 32,
                        padding: const EdgeInsets.symmetric(horizontal: 10),
                        decoration: BoxDecoration(
                          border: Border.all(
                            color: _pipActive
                                ? Manggo.accentBorderOf(isDark)
                                : Manggo.lineOf(isDark),
                          ),
                          borderRadius:
                              BorderRadius.circular(Manggo.radiusChip),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            if (_pipActive) ...[
                              Container(
                                width: 6,
                                height: 6,
                                decoration: BoxDecoration(
                                  color: accent,
                                  shape: BoxShape.circle,
                                ),
                              ),
                              const SizedBox(width: 6),
                            ],
                            Text(
                              pipLabel,
                              style: TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w500,
                                color: _pipActive ? accentInk : secondary,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 6),
                Tooltip(
                  message: '更多',
                  child: InkWell(
                    onTap: _showMore,
                    borderRadius: BorderRadius.circular(Manggo.radiusChip),
                    child: SizedBox(
                      width: 32,
                      height: 32,
                      child: Icon(
                        Icons.more_horiz_rounded,
                        size: 20,
                        color: secondary,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),

          const SizedBox(height: 12),

          // 44px 分段轨道式语言栏（与设计稿一致）
          Container(
            height: 44,
            padding: const EdgeInsets.all(4),
            decoration: BoxDecoration(
              color: Manggo.raisedBgOf(isDark),
              border: Border.all(color: Manggo.lineOf(isDark)),
              borderRadius: BorderRadius.circular(12),
            ),
            child: Row(
              children: [
                LanguageChip(label: _src.name, onTap: () => _pick(true)),
                const SizedBox(width: 4),
                Tooltip(
                  message: '交换语言',
                  child: InkWell(
                    onTap: _swap,
                    borderRadius: BorderRadius.circular(Manggo.radiusChip),
                    child: SizedBox(
                      width: 36,
                      height: 36,
                      child: Icon(
                        Icons.swap_horiz_rounded,
                        size: 18,
                        color: secondary,
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 4),
                LanguageChip(label: _dst.name, onTap: () => _pick(false)),
              ],
            ),
          ),

          // 语音实时聆听条（克制单点琥珀橙，无呼吸光晕）
          if (_listening) ...[
            const SizedBox(height: 12),
            GestureDetector(
              onTap: _toggleSpeechInput,
              child: Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                decoration: BoxDecoration(
                  color: Manggo.accentSoftOf(isDark),
                  border: Border.all(color: Manggo.accentBorderOf(isDark)),
                  borderRadius: BorderRadius.circular(Manggo.radiusControl),
                ),
                child: Row(
                  children: [
                    Container(
                      width: 6,
                      height: 6,
                      decoration: BoxDecoration(
                        color: accent,
                        shape: BoxShape.circle,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        '正在聆听 · ${_src.name}，点击停止并翻译',
                        style: TextStyle(
                          fontSize: 12.5,
                          fontWeight: FontWeight.w500,
                          color: accentInk,
                        ),
                      ),
                    ),
                    Icon(
                      Icons.graphic_eq_rounded,
                      size: 18,
                      color: accent,
                    ),
                  ],
                ),
              ),
            ),
          ],

          // 剪贴板单行轻询问条
          if (_showClipboardPrompt) ...[
            const SizedBox(height: 12),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              decoration: BoxDecoration(
                color: Manggo.subtleBgOf(isDark),
                border: Border.all(color: Manggo.lineStrongOf(isDark)),
                borderRadius: BorderRadius.circular(Manggo.radiusControl),
              ),
              child: Row(
                children: [
                  Icon(
                    Icons.content_paste_outlined,
                    size: 15,
                    color: muted,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      '剪贴板有新内容',
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 12.5,
                        color: secondary,
                      ),
                    ),
                  ),
                  Material(
                    color: Manggo.accentSoftOf(isDark),
                    borderRadius: BorderRadius.circular(6),
                    child: InkWell(
                      onTap: _translateFromClipboard,
                      borderRadius: BorderRadius.circular(6),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 10, vertical: 4),
                        child: Text(
                          '翻译剪贴板',
                          style: TextStyle(
                            fontSize: 12,
                            fontWeight: FontWeight.w500,
                            color: accentInk,
                          ),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 4),
                  Tooltip(
                    message: '忽略',
                    child: InkWell(
                      onTap: _dismissClipboardPrompt,
                      borderRadius: BorderRadius.circular(6),
                      child: SizedBox(
                        width: 26,
                        height: 26,
                        child: Icon(Icons.close_rounded, size: 15, color: muted),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],

          const SizedBox(height: 12),

          // 源文纸面卡
          TranslateCard(
            header: '原文 · ${_src.name}',
            text: '',
            editable: true,
            focused: _srcFocus.hasFocus || _listening,
            controller: _srcController,
            focusNode: _srcFocus,
            onSpeak: () => _speak(_srcController.text, _src),
            onClear: charCount > 0 ? _clearInput : null,
            footer: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  '$charCount 字',
                  style: TextStyle(
                    fontSize: 11.5,
                    color: muted,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const KeycapBadge(label: 'Space ×3'),
                    const SizedBox(width: 6),
                    Text(
                      '就地转译',
                      style: TextStyle(fontSize: 11.5, color: muted),
                    ),
                  ],
                ),
              ],
            ),
          ),

          const SizedBox(height: 12),

          // 译文纸面卡（移除旧版跨卡渐变球与卡片下方重复 4 按钮）
          TranslateCard(
            header: '译文 · ${_dst.name}',
            text: _translating ? '翻译中…' : _dstText,
            error: _translating ? null : _dstErr,
            subtleSurface: true,
            onSpeak: () => _speak(_dstText, _dst),
            onCopy: () => _copy(_dstText),
            onFavorite: () => _toggleFav(false),
            favorited: _favDst,
            footer: (_dstText.isNotEmpty && _dstErr == null && !_translating)
                ? Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        '内置通道 · 已存入历史',
                        style: TextStyle(fontSize: 11.5, color: muted),
                      ),
                      if (_lastLatencyMs != null)
                        Text(
                          '$_lastLatencyMs ms',
                          style: TextStyle(
                            fontSize: 11.5,
                            color: muted,
                            fontFeatures: const [FontFeature.tabularFigures()],
                          ),
                        ),
                    ],
                  )
                : null,
          ),

          const SizedBox(height: 16),

          // 拇指热区主操作行：44×44 语音键 + 主按钮「立即翻译」
          Row(
            children: [
              Tooltip(
                message: _listening ? '停止语音输入' : '语音输入',
                child: Material(
                  color: _listening
                      ? Manggo.accentSoftOf(isDark)
                      : Manggo.raisedBgOf(isDark),
                  borderRadius: BorderRadius.circular(Manggo.radiusControl),
                  child: InkWell(
                    onTap: _toggleSpeechInput,
                    borderRadius: BorderRadius.circular(Manggo.radiusControl),
                    child: Container(
                      width: 44,
                      height: 44,
                      alignment: Alignment.center,
                      decoration: BoxDecoration(
                        border: Border.all(
                          color: _listening
                              ? Manggo.accentBorderOf(isDark)
                              : Manggo.lineStrongOf(isDark),
                        ),
                        borderRadius:
                            BorderRadius.circular(Manggo.radiusControl),
                      ),
                      child: Icon(
                        _listening ? Icons.stop_rounded : Icons.mic_none_rounded,
                        size: 20,
                        color: _listening
                            ? accent
                            : Manggo.textPrimaryOf(isDark),
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: SizedBox(
                  height: 44,
                  child: FilledButton(
                    onPressed: _translating ? null : _translate,
                    style: FilledButton.styleFrom(
                      backgroundColor: Manggo.primaryBtnBgOf(isDark),
                      foregroundColor: Manggo.primaryBtnFgOf(isDark),
                      disabledBackgroundColor:
                          Manggo.primaryBtnBgOf(isDark).withValues(alpha: 0.6),
                      elevation: 0,
                      shape: RoundedRectangleBorder(
                        borderRadius:
                            BorderRadius.circular(Manggo.radiusControl),
                      ),
                    ),
                    child: _translating
                        ? SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: Manggo.primaryBtnFgOf(isDark),
                            ),
                          )
                        : const Text(
                            '立即翻译',
                            style: TextStyle(
                              fontSize: 14.5,
                              fontWeight: FontWeight.w500,
                            ),
                          ),
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}
