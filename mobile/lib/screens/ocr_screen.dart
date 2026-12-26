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

/// 拍照取词 / 相册 OCR 翻译页面。
///
/// iOS 侧通过原生 `manggo/camera_preview` PlatformView 展示实时相机取景，
/// 拍照与相册选图均调用 Apple Vision `VNRecognizeTextRequest` 本地识别文字，
/// 再自动翻译并写入历史记录。仅在 [active] 为 true 时启停相机，避免后台耗电。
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
    var showOriginal = translated == null;
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (sheetContext) {
        return StatefulBuilder(
          builder: (sheetContext, setSheetState) {
            final fav = translated != null && VocabStore.contains(translated);
            return SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(20, 4, 20, 20),
                child: SingleChildScrollView(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '${fromLang.name} → ${toLang.name}',
                        style: const TextStyle(
                            fontSize: 16, fontWeight: FontWeight.w700),
                      ),
                      const SizedBox(height: 12),
                      if (translated != null)
                        SelectableText(
                          translated,
                          style: const TextStyle(
                            fontSize: 17,
                            fontWeight: FontWeight.w600,
                            height: 1.55,
                          ),
                        )
                      else
                        Text(
                          error ?? '翻译失败',
                          style: TextStyle(
                            fontSize: 14,
                            color: Theme.of(sheetContext).colorScheme.error,
                          ),
                        ),
                      const SizedBox(height: 12),
                      GestureDetector(
                        behavior: HitTestBehavior.opaque,
                        onTap: () =>
                            setSheetState(() => showOriginal = !showOriginal),
                        child: Padding(
                          padding: const EdgeInsets.symmetric(vertical: 4),
                          child: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Text(
                                showOriginal ? '收起识别原文' : '查看识别原文',
                                style: const TextStyle(
                                  fontSize: 12.5,
                                  fontWeight: FontWeight.w500,
                                  color: Color(0xFF8A9099),
                                ),
                              ),
                              const SizedBox(width: 2),
                              Icon(
                                showOriginal
                                    ? Icons.keyboard_arrow_up_rounded
                                    : Icons.keyboard_arrow_down_rounded,
                                size: 16,
                                color: const Color(0xFF8A9099),
                              ),
                            ],
                          ),
                        ),
                      ),
                      if (showOriginal) ...[
                        const SizedBox(height: 6),
                        SelectableText(
                          recognized,
                          style: const TextStyle(
                            fontSize: 14,
                            height: 1.5,
                            color: Color(0xFF8A9099),
                          ),
                        ),
                      ],
                      const SizedBox(height: 16),
                      Row(
                        children: [
                          if (translated != null) ...[
                            _sheetAction(
                              icon: Icons.volume_up_outlined,
                              label: '播报',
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
                            _sheetAction(
                              icon: Icons.content_copy_outlined,
                              label: '复制',
                              onTap: () async {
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
                            ),
                            _sheetAction(
                              icon: fav
                                  ? Icons.star_rounded
                                  : Icons.star_border_rounded,
                              label: fav ? '已收藏' : '生词本',
                              color: fav ? Manggo.accent : null,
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
                            _sheetAction(
                              icon: Icons.open_in_new_rounded,
                              label: '去翻译页',
                              onTap: () {
                                Navigator.pop(sheetContext);
                                widget.onOpenTranslate?.call(
                                  recognized,
                                  translated,
                                  fromLang.code,
                                  toLang.code,
                                );
                              },
                            ),
                          ] else
                            Expanded(
                              child: FilledButton(
                                onPressed: () {
                                  Navigator.pop(sheetContext);
                                  widget.onOpenTranslate?.call(
                                    recognized,
                                    '',
                                    fromLang.code,
                                    toLang.code,
                                  );
                                },
                                child: const Text('带入翻译页重试'),
                              ),
                            ),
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

  Widget _sheetAction({
    required IconData icon,
    required String label,
    required VoidCallback onTap,
    Color? color,
  }) {
    return Expanded(
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(10),
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, size: 22, color: color),
              const SizedBox(height: 4),
              Text(label, style: TextStyle(fontSize: 12, color: color)),
            ],
          ),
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

  Widget _langPill(String label, VoidCallback onTap) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
        decoration: BoxDecoration(
          color: Colors.black.withValues(alpha: 0.45),
          borderRadius: BorderRadius.circular(999),
          border: Border.all(color: Colors.white24),
        ),
        child: Text(
          label,
          style: const TextStyle(
            color: Colors.white,
            fontSize: 13,
            fontWeight: FontWeight.w600,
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
          // 底层：实时相机预览（iOS）或深色降级底
          Positioned.fill(
            child: SizedBox.expand(
              key: _previewKey,
              child: showLivePreview
                  ? const UiKitView(viewType: 'manggo/camera_preview')
                  : Container(
                      decoration: const BoxDecoration(
                        gradient: LinearGradient(
                          begin: Alignment.topCenter,
                          end: Alignment.bottomCenter,
                          colors: [Color(0xFF0E140D), Color(0xFF0A0D09)],
                        ),
                      ),
                    ),
            ),
          ),

          // 取景框外部半透明遮罩，聚焦用户视线到框内识别区
          if (_cameraStatus != 'denied')
            const Positioned.fill(
              child: IgnorePointer(
                child: CustomPaint(
                  painter: _ScanMaskPainter(
                    cutoutSize: Size(270, 240),
                    borderRadius: 16,
                  ),
                ),
              ),
            ),

          // 中央取景框 / 状态提示
          Center(
            child: _cameraStatus == 'denied'
                ? Container(
                    margin: const EdgeInsets.symmetric(horizontal: 28),
                    padding: const EdgeInsets.all(20),
                    decoration: BoxDecoration(
                      color: Colors.black.withValues(alpha: 0.72),
                      borderRadius: BorderRadius.circular(18),
                      border: Border.all(color: Colors.white24),
                    ),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.no_photography_outlined,
                            color: Colors.white70, size: 36),
                        const SizedBox(height: 10),
                        const Text(
                          '需要相机权限才能实时取景',
                          style: TextStyle(
                              color: Colors.white,
                              fontSize: 15,
                              fontWeight: FontWeight.w600),
                        ),
                        const SizedBox(height: 6),
                        const Text(
                          '请前往系统设置允许 Manggo Pro 访问相机，或点击左下角从相册选图识别。',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                              color: Colors.white70,
                              fontSize: 13,
                              height: 1.5),
                        ),
                        const SizedBox(height: 14),
                        Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            FilledButton(
                              onPressed: PlatformService.openAppSettings,
                              style: FilledButton.styleFrom(
                                backgroundColor: Manggo.primary,
                              ),
                              child: const Text('前往设置'),
                            ),
                            const SizedBox(width: 10),
                            OutlinedButton(
                              onPressed: _startCamera,
                              style: OutlinedButton.styleFrom(
                                foregroundColor: Colors.white,
                                side: const BorderSide(color: Colors.white38),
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
                      Container(
                        key: _scanBoxKey,
                        width: 270,
                        height: 240,
                        decoration: BoxDecoration(
                          border: Border.all(
                            color: showLivePreview
                                ? Manggo.primary.withValues(alpha: 0.92)
                                : Colors.white54,
                            width: 2,
                          ),
                          borderRadius: BorderRadius.circular(16),
                        ),
                        child: Center(
                          child: Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 16),
                            child: _cameraStatus == 'loading'
                                ? const Column(
                                    mainAxisSize: MainAxisSize.min,
                                    children: [
                                      SizedBox(
                                        width: 24,
                                        height: 24,
                                        child: CircularProgressIndicator(
                                          strokeWidth: 2,
                                          color: Colors.white,
                                        ),
                                      ),
                                      SizedBox(height: 10),
                                      Text('正在调起相机…',
                                          style: TextStyle(
                                              color: Colors.white70,
                                              fontSize: 13)),
                                    ],
                                  )
                                : (showLivePreview
                                    ? const SizedBox.shrink()
                                    : Text(
                                        _cameraStatus == 'unavailable' ||
                                                _cameraStatus == 'unsupported'
                                            ? '未检测到可用相机\n点击左下角「相册」选图识别'
                                            : '将文本放入框内',
                                        textAlign: TextAlign.center,
                                        style: const TextStyle(
                                          color: Colors.white70,
                                          fontSize: 13.5,
                                          height: 1.5,
                                        ),
                                      )),
                          ),
                        ),
                      ),
                      Positioned(
                        top: 252,
                        child: Text(
                          showLivePreview ? '仅识别绿框内文字 · 点击下方快门翻译' : '支持从相册选图识别',
                          style: const TextStyle(
                            color: Colors.white70,
                            fontSize: 12.5,
                          ),
                        ),
                      ),
                    ],
                  ),
          ),

          // 顶部语言切换 + 闪光灯
          Positioned(
            top: topInset + 10,
            left: 16,
            right: 16,
            child: Row(
              children: [
                const SizedBox(width: 38),
                Expanded(
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      _langPill(_src.name, () => _pickLang(true)),
                      IconButton(
                        onPressed: _swapLang,
                        icon: const Icon(Icons.swap_horiz_rounded,
                            color: Colors.white, size: 20),
                        tooltip: '交换语言',
                      ),
                      _langPill(_dst.name, () => _pickLang(false)),
                    ],
                  ),
                ),
                SizedBox(
                  width: 38,
                  child: showLivePreview
                      ? IconButton(
                          onPressed: _toggleTorch,
                          tooltip: _torchOn ? '关闭补光灯' : '打开补光灯',
                          icon: Icon(
                            _torchOn
                                ? Icons.flash_on_rounded
                                : Icons.flash_off_rounded,
                            color: _torchOn ? Manggo.primary : Colors.white,
                          ),
                        )
                      : null,
                ),
              ],
            ),
          ),

          // 识别/翻译加载提示
          if (_busy)
            Positioned.fill(
              child: Container(
                color: Colors.black45,
                alignment: Alignment.center,
                child: Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
                  decoration: BoxDecoration(
                    color: const Color(0xE61C1E22),
                    borderRadius: BorderRadius.circular(14),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: Manggo.primary,
                        ),
                      ),
                      const SizedBox(width: 12),
                      Text(
                        _busyText,
                        style:
                            const TextStyle(color: Colors.white, fontSize: 14),
                      ),
                    ],
                  ),
                ),
              ),
            ),

          // 底部控制条：相册选图 | 快门 | 最近识别结果
          Positioned(
            bottom: 32,
            left: 24,
            right: 24,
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
                    width: 68,
                    height: 68,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: Colors.white,
                      border: Border.all(color: Manggo.primary, width: 4),
                    ),
                    child: const Icon(Icons.camera_alt_rounded,
                        size: 30, color: Colors.black87),
                  ),
                ),
                _lastRecognized != null && _lastTranslated != null
                    ? _bottomIconBtn(
                        icon: Icons.article_outlined,
                        label: '上次结果',
                        onTap: () => _showResultSheet(
                          recognized: _lastRecognized!,
                          translated: _lastTranslated,
                          error: null,
                          fromLang: _src,
                          toLang: _dst,
                        ),
                      )
                    : const SizedBox(width: 56),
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
  }) {
    return GestureDetector(
      onTap: onTap,
      child: SizedBox(
        width: 56,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 44,
              height: 44,
              decoration: BoxDecoration(
                color: Colors.black.withValues(alpha: 0.48),
                shape: BoxShape.circle,
                border: Border.all(color: Colors.white24),
              ),
              child: Icon(icon, color: Colors.white, size: 22),
            ),
            const SizedBox(height: 5),
            Text(label,
                style: const TextStyle(color: Colors.white70, fontSize: 11)),
          ],
        ),
      ),
    );
  }
}

/// 在全屏相机预览上绘制中心镂空半透明遮罩，明确标出 OCR 裁剪识别区域。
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
    final paint = Paint()..color = Colors.black.withValues(alpha: 0.54);
    canvas.drawPath(path, paint);
  }

  @override
  bool shouldRepaint(covariant _ScanMaskPainter oldDelegate) =>
      oldDelegate.cutoutSize != cutoutSize ||
      oldDelegate.borderRadius != borderRadius;
}
