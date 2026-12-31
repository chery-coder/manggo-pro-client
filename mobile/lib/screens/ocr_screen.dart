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
import 'package:manggo_pro/services/vocab_store.dart';

/// 拍照取词 / 相册 OCR 翻译页面（Unslop 重构版）。
///
/// 纯中性黑光学取景画布 + 熟芒橙四角定位柄 + 简洁白环快门 + 底部双语对照结果抽屉。
/// 仅在 [active] 为 true 时启停相机，避免后台耗电。
class OcrScreen extends StatefulWidget {
  final bool active;
  final void Function(
    String src,
    String dst,
    String fromCode,
    String toCode,
  )? onOpenTranslate;

  const OcrScreen({
    super.key,
    this.active = false,
    this.onOpenTranslate,
  });

  @override
  State<OcrScreen> createState() => _OcrScreenState();
}

class _OcrScreenState extends State<OcrScreen> with WidgetsBindingObserver {
  late Language _src = AppSettings.defaultFromLang.value;
  late Language _dst = AppSettings.defaultToLang.value;

  final GlobalKey _previewKey = GlobalKey();
  final GlobalKey _scanBoxKey = GlobalKey();

  /// 'idle' | 'loading' | 'ready' | 'denied' | 'unavailable' | 'unsupported'
  String _cameraStatus = 'idle';
  bool _torchOn = false;
  bool _busy = false;
  String _busyText = '';

  String? _lastRecognized;
  String? _lastTranslated;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    AppSettings.defaultFromLang.addListener(_onDefaultLangChanged);
    AppSettings.defaultToLang.addListener(_onDefaultLangChanged);
    if (widget.active) {
      _startCamera();
    }
  }

  @override
  void didUpdateWidget(covariant OcrScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.active && !oldWidget.active) {
      _startCamera();
    } else if (!widget.active && oldWidget.active) {
      _stopCamera();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (!widget.active) return;
    if (state == AppLifecycleState.resumed) {
      _startCamera();
    } else if (state == AppLifecycleState.inactive ||
        state == AppLifecycleState.paused) {
      _stopCamera();
    }
  }

  @override
  void dispose() {
    AppSettings.defaultFromLang.removeListener(_onDefaultLangChanged);
    AppSettings.defaultToLang.removeListener(_onDefaultLangChanged);
    WidgetsBinding.instance.removeObserver(this);
    if (_cameraStatus == 'ready') {
      PlatformService.cameraStop();
    }
    super.dispose();
  }

  void _onDefaultLangChanged() {
    if (!mounted) return;
    setState(() {
      _src = AppSettings.defaultFromLang.value;
      _dst = AppSettings.defaultToLang.value;
    });
  }

  Future<void> _startCamera() async {
    if (!mounted) return;
    setState(() => _cameraStatus = 'loading');
    final status = await PlatformService.cameraStart();
    if (!mounted) return;
    if (!widget.active) {
      if (status == 'ready') {
        PlatformService.cameraStop();
      }
      return;
    }
    setState(() {
      _cameraStatus = status;
      if (status != 'ready') _torchOn = false;
    });
  }

  Future<void> _stopCamera() async {
    if (_cameraStatus == 'ready' || _cameraStatus == 'loading') {
      await PlatformService.cameraStop();
    }
    if (!mounted) return;
    setState(() {
      _cameraStatus = 'idle';
      _torchOn = false;
    });
  }

  Future<void> _toggleTorch() async {
    final enabled = await PlatformService.cameraToggleTorch();
    if (!mounted) return;
    setState(() => _torchOn = enabled);
  }

  Future<void> _pickLang(bool isSource) async {
    final chosen = await Navigator.of(context).push<Language>(
      MaterialPageRoute(
        builder: (_) =>
            LanguageSelectScreen(current: isSource ? _src.code : _dst.code),
      ),
    );
    if (chosen != null && mounted) {
      setState(() => isSource ? _src = chosen : _dst = chosen);
    }
  }

  void _swapLang() {
    setState(() {
      final tmp = _src;
      _src = _dst;
      _dst = tmp;
    });
  }

  Map<String, double>? _computeScanRoi() {
    final previewObj = _previewKey.currentContext?.findRenderObject();
    final scanObj = _scanBoxKey.currentContext?.findRenderObject();
    if (previewObj is! RenderBox || scanObj is! RenderBox) return null;
    if (!previewObj.hasSize || !scanObj.hasSize) return null;
    final previewSize = previewObj.size;
    final scanSize = scanObj.size;
    if (previewSize.width <= 0 ||
        previewSize.height <= 0 ||
        scanSize.width <= 0 ||
        scanSize.height <= 0) {
      return null;
    }
    final previewOrigin = previewObj.localToGlobal(Offset.zero);
    final scanOrigin = scanObj.localToGlobal(Offset.zero);
    final rx =
        ((scanOrigin.dx - previewOrigin.dx) / previewSize.width).clamp(0.0, 1.0);
    final ry = ((scanOrigin.dy - previewOrigin.dy) / previewSize.height)
        .clamp(0.0, 1.0);
    final rw = (scanSize.width / previewSize.width).clamp(0.05, 1.0 - rx);
    final rh = (scanSize.height / previewSize.height).clamp(0.05, 1.0 - ry);
    return {
      'x': rx,
      'y': ry,
      'w': rw,
      'h': rh,
      'previewW': previewSize.width,
      'previewH': previewSize.height,
    };
  }

  Future<void> _captureAndTranslate() async {
    if (_busy) return;
    if (_cameraStatus == 'denied') {
      await PlatformService.openAppSettings();
      return;
    }
    final roi = _computeScanRoi();
    setState(() {
      _busy = true;
      _busyText = '正在识别框内文字…';
    });
    final ocr = await PlatformService.cameraCaptureAndOcr(
      lang: _src.code,
      roi: roi,
    );
    await _handleOcrResult(ocr);
  }

  Future<void> _pickFromAlbum() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _busyText = '正在识别图片文字…';
    });
    final ocr = await PlatformService.pickImageAndOcr(lang: _src.code);
    await _handleOcrResult(ocr);
  }

  Future<void> _handleOcrResult(OcrCaptureResult ocr) async {
    if (!mounted) return;
    if (ocr.cancelled) {
      setState(() => _busy = false);
      return;
    }
    if (!ocr.ok || ocr.text == null || ocr.text!.trim().isEmpty) {
      setState(() => _busy = false);
      _toast(ocr.error ?? '未识别到有效文字，请重试');
      return;
    }

    final recognized = ocr.text!.trim();
    final dir = Language.resolveSmartDirection(recognized, _src, _dst);
    setState(() {
      if (dir.switched) {
        _src = dir.from;
        _dst = dir.to;
      }
      _busyText = '正在翻译识别内容…';
    });

    final fromCode = dir.from.code;
    final toCode = dir.to.code;
    final trans = await TranslationService.translate(
      text: recognized,
      from: fromCode,
      to: toCode,
    );
    if (!mounted) return;
    setState(() => _busy = false);

    final translated = trans.isOk ? trans.text! : null;
    if (translated != null) {
      _lastRecognized = recognized;
      _lastTranslated = translated;
      HistoryStore.add(
        src: recognized,
        dst: translated,
        fromCode: fromCode,
        toCode: toCode,
      );
    }

    await _showResultSheet(
      recognized: recognized,
      translated: translated,
      error: trans.isOk ? null : (trans.error ?? '翻译失败'),
      fromLang: dir.from,
      toLang: dir.to,
    );
  }

  Future<void> _showResultSheet({
    required String recognized,
    required String? translated,
    required String? error,
    required Language fromLang,
    required Language toLang,
  }) async {
    var bilingualMode = true;
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (sheetContext) {
        return StatefulBuilder(
          builder: (sheetContext, setSheetState) {
            final isDark = Theme.of(sheetContext).brightness == Brightness.dark;
            final fav = translated != null && VocabStore.contains(translated);
            final muted = Manggo.textMutedOf(isDark);
            final secondary = Manggo.textSecondaryOf(isDark);

            return SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
                child: SingleChildScrollView(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      // 顶部栏：双语对照 / 仅看译文 + 播报 / 收藏
                      Row(
                        children: [
                          Container(
                            padding: const EdgeInsets.all(3),
                            decoration: BoxDecoration(
                              color: Manggo.raisedBgOf(isDark),
                              border: Border.all(color: Manggo.lineOf(isDark)),
                              borderRadius: BorderRadius.circular(8),
                            ),
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                _segTab(
                                  label: '双语对照',
                                  active: bilingualMode,
                                  isDark: isDark,
                                  onTap: () => setSheetState(
                                      () => bilingualMode = true),
                                ),
                                _segTab(
                                  label: '仅看译文',
                                  active: !bilingualMode,
                                  isDark: isDark,
                                  onTap: () => setSheetState(
                                      () => bilingualMode = false),
                                ),
                              ],
                            ),
                          ),
                          const Spacer(),
                          if (translated != null) ...[
                            _sheetIconBtn(
                              icon: Icons.volume_up_outlined,
                              tooltip: '播报',
                              color: secondary,
                              isDark: isDark,
                              onTap: () async {
                                if (!AppSettings.speechEnabled.value) {
                                  _toast('语音播报已在设置中关闭');
                                  return;
                                }
                                final ok = await PlatformService.speak(
                                  translated,
                                  lang: toLang.code,
                                );
                                if (!ok && mounted) _toast('当前设备不支持语音播报');
                              },
                            ),
                            const SizedBox(width: 6),
                            _sheetIconBtn(
                              icon: fav
                                  ? Icons.star_rounded
                                  : Icons.star_border_rounded,
                              tooltip: fav ? '取消收藏' : '加入生词本',
                              color: fav ? Manggo.accentOf(isDark) : secondary,
                              isDark: isDark,
                              onTap: () {
                                final added = VocabStore.toggle(
                                  word: translated,
                                  meaning: recognized,
                                  lang: toLang.code,
                                );
                                setSheetState(() {});
                                _toast(added ? '已加入生词本' : '已从生词本移除');
                              },
                            ),
                          ],
                        ],
                      ),

                      const SizedBox(height: 12),

                      // 双语对照卡片
                      Container(
                        width: double.infinity,
                        padding: const EdgeInsets.all(14),
                        decoration: BoxDecoration(
                          color: Manggo.subtleBgOf(isDark),
                          border: Border.all(color: Manggo.lineOf(isDark)),
                          borderRadius:
                              BorderRadius.circular(Manggo.radiusCard),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            if (bilingualMode || translated == null) ...[
                              Text(
                                '识别原文 · ${fromLang.name}',
                                style: TextStyle(fontSize: 11.5, color: muted),
                              ),
                              const SizedBox(height: 4),
                              SelectableText(
                                recognized,
                                style: TextStyle(
                                  fontSize: 13.5,
                                  height: 1.55,
                                  color: secondary,
                                ),
                              ),
                              Padding(
                                padding:
                                    const EdgeInsets.symmetric(vertical: 10),
                                child: Divider(
                                    height: 1, color: Manggo.lineOf(isDark)),
                              ),
                            ],
                            Text(
                              '译文 · ${toLang.name}',
                              style: TextStyle(
                                fontSize: 11.5,
                                fontWeight: FontWeight.w500,
                                color: Manggo.accentInkOf(isDark),
                              ),
                            ),
                            const SizedBox(height: 4),
                            if (translated != null)
                              SelectableText(
                                translated,
                                style: TextStyle(
                                  fontSize: 15,
                                  height: 1.62,
                                  color: Manggo.textPrimaryOf(isDark),
                                ),
                              )
                            else
                              Text(
                                error ?? '翻译失败',
                                style: TextStyle(
                                  fontSize: 14,
                                  color: Manggo.dangerOf(isDark),
                                ),
                              ),
                          ],
                        ),
                      ),

                      const SizedBox(height: 14),

                      // 底部双主操作：填入翻译页 + 复制译文
                      Row(
                        children: [
                          Expanded(
                            child: SizedBox(
                              height: 42,
                              child: OutlinedButton.icon(
                                onPressed: () {
                                  Navigator.pop(sheetContext);
                                  widget.onOpenTranslate?.call(
                                    recognized,
                                    translated ?? '',
                                    fromLang.code,
                                    toLang.code,
                                  );
                                },
                                style: OutlinedButton.styleFrom(
                                  foregroundColor: Manggo.textPrimaryOf(isDark),
                                  side: BorderSide(
                                      color: Manggo.lineStrongOf(isDark)),
                                  shape: RoundedRectangleBorder(
                                    borderRadius: BorderRadius.circular(
                                        Manggo.radiusControl),
                                  ),
                                ),
                                icon: const Icon(Icons.translate_rounded,
                                    size: 16),
                                label: const Text('填入翻译页',
                                    style: TextStyle(
                                        fontSize: 13.5,
                                        fontWeight: FontWeight.w500)),
                              ),
                            ),
                          ),
                          if (translated != null) ...[
                            const SizedBox(width: 8),
                            Expanded(
                              child: SizedBox(
                                height: 42,
                                child: FilledButton.icon(
                                  onPressed: () async {
                                    await Clipboard.setData(
                                        ClipboardData(text: translated));
                                    final peek =
                                        await PlatformService.peekClipboard();
                                    if (peek != null) {
                                      AppSettings.setLastHandledClipboardCount(
                                          peek.changeCount);
                                    }
                                    _toast('已复制译文');
                                  },
                                  style: FilledButton.styleFrom(
                                    backgroundColor:
                                        Manggo.primaryBtnBgOf(isDark),
                                    foregroundColor:
                                        Manggo.primaryBtnFgOf(isDark),
                                    elevation: 0,
                                    shape: RoundedRectangleBorder(
                                      borderRadius: BorderRadius.circular(
                                          Manggo.radiusControl),
                                    ),
                                  ),
                                  icon: const Icon(Icons.content_copy_outlined,
                                      size: 16),
                                  label: const Text('复制译文',
                                      style: TextStyle(
                                          fontSize: 13.5,
                                          fontWeight: FontWeight.w500)),
                                ),
                              ),
                            ),
                          ],
                        ],
                      ),
                    ],
                  ),
                ),
              ),
            );
          },
        );
      },
    );
  }

  Widget _segTab({
    required String label,
    required bool active,
    required bool isDark,
    required VoidCallback onTap,
  }) {
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        decoration: BoxDecoration(
          color: active ? Manggo.cardBgOf(isDark) : Colors.transparent,
          borderRadius: BorderRadius.circular(6),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w500,
            color: active
                ? Manggo.textPrimaryOf(isDark)
                : Manggo.textSecondaryOf(isDark),
          ),
        ),
      ),
    );
  }

  Widget _sheetIconBtn({
    required IconData icon,
    required String tooltip,
    required Color color,
    required bool isDark,
    required VoidCallback onTap,
  }) {
    return Tooltip(
      message: tooltip,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(8),
        child: Container(
          width: 34,
          height: 34,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: Manggo.raisedBgOf(isDark),
            border: Border.all(color: Manggo.lineOf(isDark)),
            borderRadius: BorderRadius.circular(8),
          ),
          child: Icon(icon, size: 17, color: color),
        ),
      ),
    );
  }

  void _toast(String message) {
    final messenger = ScaffoldMessenger.maybeOf(context);
    if (messenger == null) return;
    messenger.hideCurrentSnackBar();
    messenger.showSnackBar(SnackBar(
      content: Text(message),
      duration: const Duration(milliseconds: 1800),
      behavior: SnackBarBehavior.floating,
    ));
  }

  Widget _hudIconBtn({
    required IconData icon,
    required String tooltip,
    VoidCallback? onTap,
    bool active = false,
  }) {
    return Tooltip(
      message: tooltip,
      child: GestureDetector(
        onTap: onTap,
        child: Container(
          width: 36,
          height: 36,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: const Color(0xC7141416),
            borderRadius: BorderRadius.circular(8),
            border: Border.all(
              color: active
                  ? const Color(0x80E86B25)
                  : const Color(0x24EDEDEC),
            ),
          ),
          child: Icon(
            icon,
            size: 18,
            color: active ? Manggo.accentDark : const Color(0xFFEDEDEC),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final topInset = MediaQuery.of(context).padding.top;
    final showLivePreview = defaultTargetPlatform == TargetPlatform.iOS &&
        widget.active &&
        _cameraStatus == 'ready';

    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.light,
      child: Stack(
        children: [
          // 底层：实时相机预览（iOS）或纯中性黑降级画布（去除旧版泛绿渐变）
          Positioned.fill(
            child: SizedBox.expand(
              key: _previewKey,
              child: showLivePreview
                  ? const UiKitView(viewType: 'manggo/camera_preview')
                  : const ColoredBox(color: Color(0xFF0B0B0D)),
            ),
          ),

          // 取景框外部中性遮罩
          if (_cameraStatus != 'denied')
            const Positioned.fill(
              child: IgnorePointer(
                child: CustomPaint(
                  painter: _ScanMaskPainter(
                    cutoutSize: Size(280, 224),
                    borderRadius: 10,
                  ),
                ),
              ),
            ),

          // 中央取景框（细白框 + 熟芒橙四角定位柄）
          Center(
            child: _cameraStatus == 'denied'
                ? Container(
                    margin: const EdgeInsets.symmetric(horizontal: 28),
                    padding: const EdgeInsets.all(20),
                    decoration: BoxDecoration(
                      color: const Color(0xEB1A1A1D),
                      borderRadius: BorderRadius.circular(Manggo.radiusCard),
                      border: Border.all(color: const Color(0x24EDEDEC)),
                    ),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.no_photography_outlined,
                            color: Color(0xFFA3A3A8), size: 32),
                        const SizedBox(height: 12),
                        const Text(
                          '需要相机权限才能实时取景',
                          style: TextStyle(
                            color: Color(0xFFEDEDEC),
                            fontSize: 15,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                        const SizedBox(height: 6),
                        const Text(
                          '请前往系统设置允许 Manggo Pro 访问相机，或点击左下角从相册选图识别。',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            color: Color(0xFFA3A3A8),
                            fontSize: 13,
                            height: 1.55,
                          ),
                        ),
                        const SizedBox(height: 16),
                        Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            FilledButton(
                              onPressed: PlatformService.openAppSettings,
                              style: FilledButton.styleFrom(
                                backgroundColor: const Color(0xFFEDEDEC),
                                foregroundColor: const Color(0xFF141416),
                                shape: RoundedRectangleBorder(
                                  borderRadius: BorderRadius.circular(8),
                                ),
                              ),
                              child: const Text('前往设置'),
                            ),
                            const SizedBox(width: 8),
                            OutlinedButton(
                              onPressed: _startCamera,
                              style: OutlinedButton.styleFrom(
                                foregroundColor: const Color(0xFFEDEDEC),
                                side:
                                    const BorderSide(color: Color(0x38EDEDEC)),
                                shape: RoundedRectangleBorder(
                                  borderRadius: BorderRadius.circular(8),
                                ),
                              ),
                              child: const Text('重新检测'),
                            ),
                          ],
                        ),
                      ],
                    ),
                  )
                : Stack(
                    alignment: Alignment.center,
                    clipBehavior: Clip.none,
                    children: [
                      SizedBox(
                        key: _scanBoxKey,
                        width: 280,
                        height: 224,
                        child: CustomPaint(
                          painter: const _ReticleCornersPainter(
                            cornerColor: Manggo.accentDark,
                            borderColor: Color(0x3DFFFFFF),
                            radius: 10,
                          ),
                          child: Center(
                            child: Padding(
                              padding:
                                  const EdgeInsets.symmetric(horizontal: 16),
                              child: _cameraStatus == 'loading'
                                  ? const Column(
                                      mainAxisSize: MainAxisSize.min,
                                      children: [
                                        SizedBox(
                                          width: 22,
                                          height: 22,
                                          child: CircularProgressIndicator(
                                            strokeWidth: 2,
                                            color: Color(0xFFEDEDEC),
                                          ),
                                        ),
                                        SizedBox(height: 10),
                                        Text('正在调起相机…',
                                            style: TextStyle(
                                                color: Color(0xFFA3A3A8),
                                                fontSize: 13)),
                                      ],
                                    )
                                  : (showLivePreview
                                      ? const SizedBox.shrink()
                                      : Text(
                                          _cameraStatus == 'unavailable' ||
                                                  _cameraStatus == 'unsupported'
                                              ? '未检测到可用相机\n点击左下角「相册」选图识别'
                                              : '将文字对准框内',
                                          textAlign: TextAlign.center,
                                          style: const TextStyle(
                                            color: Color(0xFFA3A3A8),
                                            fontSize: 13,
                                            height: 1.55,
                                          ),
                                        )),
                            ),
                          ),
                        ),
                      ),
                      Positioned(
                        top: 236,
                        child: Text(
                          showLivePreview
                              ? '将待识别段落对准框内，轻触快门识别'
                              : '支持从相册选图离线识别',
                          style: const TextStyle(
                            color: Color(0xB8EDEDEC),
                            fontSize: 12,
                          ),
                        ),
                      ),
                    ],
                  ),
          ),

          // 顶部 HUD：补光灯 | 语言对 | 上次结果
          Positioned(
            top: topInset + 10,
            left: 16,
            right: 16,
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                showLivePreview
                    ? _hudIconBtn(
                        icon: _torchOn
                            ? Icons.flash_on_rounded
                            : Icons.flash_off_rounded,
                        tooltip: _torchOn ? '关闭补光灯' : '打开补光灯',
                        active: _torchOn,
                        onTap: _toggleTorch,
                      )
                    : const SizedBox(width: 36),
                Container(
                  height: 36,
                  padding: const EdgeInsets.symmetric(horizontal: 6),
                  decoration: BoxDecoration(
                    color: const Color(0xC7141416),
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(color: const Color(0x24EDEDEC)),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      GestureDetector(
                        onTap: () => _pickLang(true),
                        child: Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 8),
                          child: Text(
                            _src.name,
                            style: const TextStyle(
                              color: Color(0xFFEDEDEC),
                              fontSize: 12.5,
                              fontWeight: FontWeight.w500,
                            ),
                          ),
                        ),
                      ),
                      GestureDetector(
                        onTap: _swapLang,
                        child: const Padding(
                          padding: EdgeInsets.symmetric(horizontal: 4),
                          child: Icon(
                            Icons.arrow_forward_rounded,
                            size: 14,
                            color: Color(0xFFA3A3A8),
                          ),
                        ),
                      ),
                      GestureDetector(
                        onTap: () => _pickLang(false),
                        child: Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 8),
                          child: Text(
                            _dst.name,
                            style: const TextStyle(
                              color: Color(0xFFEDEDEC),
                              fontSize: 12.5,
                              fontWeight: FontWeight.w500,
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                _lastRecognized != null && _lastTranslated != null
                    ? _hudIconBtn(
                        icon: Icons.article_outlined,
                        tooltip: '上次结果',
                        onTap: () => _showResultSheet(
                          recognized: _lastRecognized!,
                          translated: _lastTranslated,
                          error: null,
                          fromLang: _src,
                          toLang: _dst,
                        ),
                      )
                    : const SizedBox(width: 36),
              ],
            ),
          ),

          // 识别/翻译加载提示
          if (_busy)
            Positioned.fill(
              child: Container(
                color: Colors.black54,
                alignment: Alignment.center,
                child: Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
                  decoration: BoxDecoration(
                    color: const Color(0xF01A1A1D),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(color: const Color(0x24EDEDEC)),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: Manggo.accentDark,
                        ),
                      ),
                      const SizedBox(width: 12),
                      Text(
                        _busyText,
                        style: const TextStyle(
                            color: Color(0xFFEDEDEC), fontSize: 13.5),
                      ),
                    ],
                  ),
                ),
              ),
            ),

          // 底部控制条：相册 | 纯白快门环 | 补光/上次结果
          Positioned(
            bottom: 24,
            left: 32,
            right: 32,
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                _bottomIconBtn(
                  icon: Icons.photo_library_outlined,
                  label: '相册',
                  onTap: _busy ? null : _pickFromAlbum,
                ),
                GestureDetector(
                  onTap: _busy ? null : _captureAndTranslate,
                  child: Container(
                    width: 64,
                    height: 64,
                    padding: const EdgeInsets.all(4),
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      border: Border.all(
                        color: const Color(0xE0EDEDEC),
                        width: 2,
                      ),
                    ),
                    child: const DecoratedBox(
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: Colors.white,
                      ),
                    ),
                  ),
                ),
                showLivePreview
                    ? _bottomIconBtn(
                        icon: _torchOn
                            ? Icons.lightbulb_rounded
                            : Icons.lightbulb_outline_rounded,
                        label: '补光',
                        active: _torchOn,
                        onTap: _busy ? null : _toggleTorch,
                      )
                    : (_lastRecognized != null && _lastTranslated != null
                        ? _bottomIconBtn(
                            icon: Icons.article_outlined,
                            label: '结果',
                            onTap: () => _showResultSheet(
                              recognized: _lastRecognized!,
                              translated: _lastTranslated,
                              error: null,
                              fromLang: _src,
                              toLang: _dst,
                            ),
                          )
                        : const SizedBox(width: 48)),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _bottomIconBtn({
    required IconData icon,
    required String label,
    VoidCallback? onTap,
    bool active = false,
  }) {
    final fg = active ? Manggo.accentDark : const Color(0xD6EDEDEC);
    return GestureDetector(
      onTap: onTap,
      child: SizedBox(
        width: 48,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, color: fg, size: 22),
            const SizedBox(height: 4),
            Text(label, style: TextStyle(color: fg, fontSize: 11)),
          ],
        ),
      ),
    );
  }
}

/// 中心镂空半透明遮罩
class _ScanMaskPainter extends CustomPainter {
  final Size cutoutSize;
  final double borderRadius;

  const _ScanMaskPainter({
    required this.cutoutSize,
    required this.borderRadius,
  });

  @override
  void paint(Canvas canvas, Size size) {
    final fullRect = Offset.zero & size;
    final cutoutRect = Rect.fromCenter(
      center: Offset(size.width / 2, size.height / 2),
      width: cutoutSize.width,
      height: cutoutSize.height,
    );
    final path = Path()
      ..fillType = PathFillType.evenOdd
      ..addRect(fullRect)
      ..addRRect(
        RRect.fromRectAndRadius(cutoutRect, Radius.circular(borderRadius)),
      );
    final paint = Paint()..color = Colors.black.withValues(alpha: 0.52);
    canvas.drawPath(path, paint);
  }

  @override
  bool shouldRepaint(covariant _ScanMaskPainter oldDelegate) =>
      oldDelegate.cutoutSize != cutoutSize ||
      oldDelegate.borderRadius != borderRadius;
}

/// 细白取景框 + 熟芒橙四角定位柄（替代旧版 2px 荧光绿全框）
class _ReticleCornersPainter extends CustomPainter {
  final Color cornerColor;
  final Color borderColor;
  final double radius;

  const _ReticleCornersPainter({
    required this.cornerColor,
    required this.borderColor,
    required this.radius,
  });

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final borderPaint = Paint()
      ..color = borderColor
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.0;
    canvas.drawRRect(
      RRect.fromRectAndRadius(rect, Radius.circular(radius)),
      borderPaint,
    );

    const len = 18.0;
    final cornerPaint = Paint()
      ..color = cornerColor
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.2
      ..strokeCap = StrokeCap.round;

    final path = Path()
      // 左上
      ..moveTo(0, len)
      ..lineTo(0, radius)
      ..arcToPoint(Offset(radius, 0), radius: Radius.circular(radius))
      ..lineTo(len, 0)
      // 右上
      ..moveTo(size.width - len, 0)
      ..lineTo(size.width - radius, 0)
      ..arcToPoint(Offset(size.width, radius), radius: Radius.circular(radius))
      ..lineTo(size.width, len)
      // 左下
      ..moveTo(0, size.height - len)
      ..lineTo(0, size.height - radius)
      ..arcToPoint(Offset(radius, size.height),
          radius: Radius.circular(radius), clockwise: false)
      ..lineTo(len, size.height)
      // 右下
      ..moveTo(size.width - len, size.height)
      ..lineTo(size.width - radius, size.height)
      ..arcToPoint(Offset(size.width, size.height - radius),
          radius: Radius.circular(radius), clockwise: false)
      ..lineTo(size.width, size.height - len);

    canvas.drawPath(path, cornerPaint);
  }

  @override
  bool shouldRepaint(covariant _ReticleCornersPainter oldDelegate) =>
      oldDelegate.cornerColor != cornerColor ||
      oldDelegate.borderColor != borderColor ||
      oldDelegate.radius != radius;
}
