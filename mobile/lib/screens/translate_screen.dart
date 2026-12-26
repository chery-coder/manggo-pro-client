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
import 'package:manggo_pro/widgets/ios_keyboard_guide_sheet.dart';
import 'package:manggo_pro/widgets/language_chip.dart';
import 'package:manggo_pro/widgets/translate_card.dart';

class TranslateScreen extends StatefulWidget {
  /// 点右上角相机时切到「拍照」Tab（由 main.dart 注入）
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
  String _dstText = '';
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

  /// 星标状态直接从生词本推导，与生词本页面保持单一数据源
  bool get _favSrc => VocabStore.contains(_srcController.text);

  bool get _favDst => VocabStore.contains(_dstText);

  /// 兼容 iOS 句号快捷键（双击空格插「。」/「. 」）的三连空格检测器
  final TripleSpaceDetector _tripleSpaceDetector = TripleSpaceDetector();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _srcController.addListener(_onInputChanged);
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
    _srcController.removeListener(_onInputChanged);
    _srcController.dispose();
    super.dispose();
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
    });
    _toast('已载入翻译内容');
  }

  void _onStoreChanged() {
    if (mounted) setState(() {});
  }

  void _onInputChanged() {
    if (_spaceGuard) return;
    final match = _tripleSpaceDetector.feed(_srcController.value);
    if (match == null) return;
    _spaceGuard = true;
    // 吃掉触发用的空格以及 iOS 句号快捷键自动插入的句号，避免混进译文内容
    _srcController.value = TextEditingValue(
      text: match.cleanedText,
      selection: TextSelection.collapsed(offset: match.cursorOffset),
    );
    _tripleSpaceDetector.reset(_srcController.value);
    _spaceGuard = false;
    _translate();
  }

  Future<void> _translate() async {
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

    final fromCode = dir.from.code;
    final toCode = dir.to.code;
    final r = await TranslationService.translate(
      text: src,
      from: fromCode,
      to: toCode,
    );
    if (!mounted) return;
    setState(() {
      _translating = false;
      if (r.isOk) {
        _dstText = r.text!;
        _dstErr = null;
      } else {
        // 失败就明确报错，绝不用「[EN] 原文」冒充译文
        _dstErr = r.error;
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
    _toast('正在聆听（${_src.name}），说完后再次点击麦克风停止');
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

  // ---------------- 按钮实际行为 ----------------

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
    // 同步自身复制后的 changeCount，避免回到页面时把自己刚复制的内容当成外部剪贴板提醒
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
    final ok = await PlatformService.share(
      '${_srcController.text.trim()}\n$_dstText',
    );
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
              leading: const Icon(Icons.clear_all_rounded),
              title: const Text('清空输入'),
              onTap: () {
                Navigator.pop(sheetContext);
                _spaceGuard = true;
                _srcController.clear();
                _tripleSpaceDetector.reset(_srcController.value);
                _spaceGuard = false;
                setState(() {
                  _dstText = '';
                  _dstErr = null;
                });
              },
            ),
            ListTile(
              leading: const Icon(Icons.swap_horiz_rounded),
              title: const Text('交换语言'),
              onTap: () {
                Navigator.pop(sheetContext);
                _swap();
              },
            ),
            ListTile(
              leading: const Icon(Icons.keyboard_alt_outlined),
              title: const Text('Manggo 翻译输入法'),
              subtitle: const Text('启用后，任意 App 里连按三次空格即可翻译'),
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
    // 顶部留出状态栏高度，内容可从状态栏下方滚过，由全局渐隐遮罩收边
    final topInset = MediaQuery.of(context).padding.top;
    return SingleChildScrollView(
      keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
      padding: EdgeInsets.fromLTRB(16, 8 + topInset, 16, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // 顶部标题栏
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text('翻译',
                  style: TextStyle(
                      fontSize: 20,
                      fontWeight: FontWeight.w700,
                      letterSpacing: -0.2,
                      height: 1.2)),
              Row(
                children: [
                  _topAction(
                    _pipActive
                        ? Icons.picture_in_picture_alt_rounded
                        : Icons.picture_in_picture_alt_outlined,
                    tooltip: _pipActive ? '关闭悬浮翻译小窗' : '画中画悬浮翻译小窗',
                    active: _pipActive,
                    onTap: _togglePipWindow,
                  ),
                  _topAction(
                    _listening ? Icons.mic_rounded : Icons.mic_none_rounded,
                    tooltip: _listening ? '停止语音输入' : '语音输入',
                    active: _listening,
                    onTap: _toggleSpeechInput,
                  ),
                  _topAction(Icons.camera_alt_outlined,
                      tooltip: '拍照取词',
                      onTap: () => widget.onOpenCamera?.call()),
                  _topAction(Icons.more_horiz_rounded,
                      tooltip: '更多', onTap: _showMore),
                ],
              ),
            ],
          ),
          const SizedBox(height: 12),
          // 语言选择条 + 交换
          Row(
            children: [
              LanguageChip(label: _src.name, onTap: () => _pick(true)),
              const SizedBox(width: 8),
              InkWell(
                onTap: _swap,
                child: Container(
                  width: 42,
                  height: 42,
                  decoration: BoxDecoration(
                    color: isDark
                        ? const Color(0xFF0E2419)
                        : const Color(0xFFEAFBF0),
                    border: Border.all(
                      color: isDark
                          ? const Color(0x1AFFFFFF)
                          : const Color(0x14000000),
                    ),
                    shape: BoxShape.circle,
                  ),
                  child: const Icon(Icons.swap_vert_rounded,
                      color: Manggo.primary),
                ),
              ),
              const SizedBox(width: 8),
              LanguageChip(label: _dst.name, onTap: () => _pick(false)),
            ],
          ),
          if (_listening) ...[
            const SizedBox(height: 12),
            GestureDetector(
              onTap: _toggleSpeechInput,
              child: Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                decoration: BoxDecoration(
                  color: Manggo.accent.withValues(alpha: isDark ? 0.2 : 0.12),
                  border: Border.all(
                      color: Manggo.accent.withValues(alpha: 0.5)),
                  borderRadius: BorderRadius.circular(Manggo.radiusSm),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.graphic_eq_rounded,
                        size: 18, color: Manggo.accent),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        '正在聆听 · ${_src.name}… 点击停止并翻译',
                        style: const TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                          color: Manggo.accent,
                        ),
                      ),
                    ),
                    const Icon(Icons.stop_circle_outlined,
                        size: 18, color: Manggo.accent),
                  ],
                ),
              ),
            ),
          ],
          if (_showClipboardPrompt) ...[
            const SizedBox(height: 12),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
              decoration: BoxDecoration(
                color: isDark ? const Color(0xFF1C1E22) : Colors.white,
                border: Border.all(
                  color: Manggo.primary.withValues(alpha: 0.45),
                ),
                borderRadius: BorderRadius.circular(Manggo.radiusSm),
              ),
              child: Row(
                children: [
                  const Icon(Icons.content_paste_go_rounded,
                      size: 18, color: Manggo.primary),
                  const SizedBox(width: 8),
                  const Expanded(
                    child: Text(
                      '检测到剪贴板有新内容，是否翻译？',
                      style:
                          TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
                    ),
                  ),
                  TextButton(
                    onPressed: _dismissClipboardPrompt,
                    style: TextButton.styleFrom(
                      padding: const EdgeInsets.symmetric(horizontal: 8),
                      minimumSize: const Size(0, 30),
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    ),
                    child: const Text('忽略',
                        style:
                            TextStyle(fontSize: 13, color: Color(0xFF8A9099))),
                  ),
                  const SizedBox(width: 4),
                  FilledButton(
                    onPressed: _translateFromClipboard,
                    style: FilledButton.styleFrom(
                      backgroundColor: Manggo.primary,
                      padding: const EdgeInsets.symmetric(horizontal: 12),
                      minimumSize: const Size(0, 30),
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    ),
                    child: const Text('翻译', style: TextStyle(fontSize: 13)),
                  ),
                ],
              ),
            ),
          ],
          const SizedBox(height: 14),
          // 双卡片，翻译按钮骑在缝隙上
          Column(
            children: [
              TranslateCard(
                header: '源语言 · ${_src.name}',
                text: '',
                editable: true,
                controller: _srcController,
                onSpeak: () => _speak(_srcController.text, _src),
                onCopy: () => _copy(_srcController.text),
                onFavorite: () => _toggleFav(true),
                favorited: _favSrc,
              ),
              SizedBox(
                height: 36,
                child: Stack(
                  clipBehavior: Clip.none,
                  alignment: Alignment.center,
                  children: [
                    GestureDetector(
                      onTap: _translate,
                      child: Container(
                        width: 48,
                        height: 48,
                        alignment: Alignment.center,
                        decoration: BoxDecoration(
                          gradient: Manggo.fabGradient,
                          shape: BoxShape.circle,
                          boxShadow: [
                            BoxShadow(
                              color: Colors.black.withValues(alpha: 0.25),
                              blurRadius: 12,
                              offset: const Offset(0, 6),
                            ),
                          ],
                        ),
                        child: _translating
                            ? const SizedBox(
                                width: 22,
                                height: 22,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                  color: Colors.white,
                                ),
                              )
                            : const Icon(Icons.translate_rounded,
                                color: Colors.white, size: 24),
                      ),
                    ),
                  ],
                ),
              ),
              TranslateCard(
                header: '译文 · ${_dst.name}',
                text: _translating ? '翻译中…' : _dstText,
                error: _translating ? null : _dstErr,
                onSpeak: () => _speak(_dstText, _dst),
                onCopy: () => _copy(_dstText),
                onFavorite: () => _toggleFav(false),
                favorited: _favDst,
              ),
            ],
          ),
          const SizedBox(height: 16),
          // 快捷操作
          Row(
            children: [
              _quickBtn(
                  '复制', Icons.content_copy_outlined, () => _copy(_dstText)),
              _quickBtn(
                  '语音', Icons.volume_up_outlined, () => _speak(_dstText, _dst)),
              _quickBtn(
                  '收藏',
                  _favDst ? Icons.star_rounded : Icons.star_border_rounded,
                  () => _toggleFav(false)),
              _quickBtn('分享', Icons.share_outlined, _share),
            ],
          ),
        ],
      ),
    );
  }

  Widget _topAction(
    IconData icon, {
    String? tooltip,
    VoidCallback? onTap,
    bool active = false,
  }) =>
      Tooltip(
        message: tooltip ?? '',
        child: InkResponse(
          onTap: onTap,
          radius: 22,
          child: Container(
            width: 34,
            height: 34,
            margin: const EdgeInsets.only(left: 6),
            alignment: Alignment.center,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: active ? Manggo.accent.withValues(alpha: 0.16) : null,
            ),
            child: Icon(
              icon,
              size: 22,
              color: active ? Manggo.accent : Theme.of(context).iconTheme.color,
            ),
          ),
        ),
      );

  Widget _quickBtn(String label, IconData icon, VoidCallback onTap) => Expanded(
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(Manggo.radiusSm),
          child: Container(
            margin: const EdgeInsets.symmetric(horizontal: 5),
            padding: const EdgeInsets.symmetric(vertical: 12),
            decoration: BoxDecoration(
              color: Theme.of(context).cardColor,
              border: Border.all(
                color: Theme.of(context).dividerColor,
              ),
              borderRadius: BorderRadius.circular(Manggo.radiusSm),
            ),
            child: Column(
              children: [
                Icon(icon, size: 20, color: Theme.of(context).iconTheme.color),
                const SizedBox(height: 4),
                Text(label, style: const TextStyle(fontSize: 11.5)),
              ],
            ),
          ),
        ),
      );
}
