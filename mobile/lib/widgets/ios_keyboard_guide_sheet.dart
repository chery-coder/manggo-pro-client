import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';
import 'package:manggo_pro/services/platform_service.dart';
import 'package:manggo_pro/widgets/app_brand_mark.dart';

/// 展示 iOS 端 Manggo 翻译键盘启用引导与现场测试面板。
Future<void> showIosKeyboardGuideSheet(BuildContext context) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (_) => const _IosKeyboardGuideSheet(),
  );
}

class _IosKeyboardGuideSheet extends StatefulWidget {
  const _IosKeyboardGuideSheet();

  @override
  State<_IosKeyboardGuideSheet> createState() => _IosKeyboardGuideSheetState();
}

class _IosKeyboardGuideSheetState extends State<_IosKeyboardGuideSheet>
    with WidgetsBindingObserver {
  bool? _enabled;
  final TextEditingController _testController = TextEditingController();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _refreshStatus();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _testController.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _refreshStatus();
    }
  }

  Future<void> _refreshStatus() async {
    final enabled = await PlatformService.isKeyboardEnabled();
    if (!mounted) return;
    setState(() => _enabled = enabled);
  }

  Future<void> _openSettings() async {
    final ok = await PlatformService.openImeSettings();
    if (!ok && mounted) {
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(
        const SnackBar(
          content: Text('请前往「系统设置 → 通用 → 键盘 → 键盘」添加 Manggo'),
          behavior: SnackBarBehavior.floating,
        ),
      );
    }
  }

  Widget _step(int number, String text, bool isDark) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 22,
            height: 22,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: Manggo.accentSoftOf(isDark),
              border: Border.all(color: Manggo.accentBorderOf(isDark)),
              borderRadius: BorderRadius.circular(6),
            ),
            child: Text(
              '$number',
              style: TextStyle(
                fontSize: 11.5,
                fontWeight: FontWeight.w600,
                color: Manggo.accentInkOf(isDark),
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              text,
              style: TextStyle(
                fontSize: 13.5,
                height: 1.55,
                color: Manggo.textSecondaryOf(isDark),
              ),
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final bottomInset = MediaQuery.of(context).viewInsets.bottom;
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final statusText = _enabled == true
        ? '已添加到系统键盘'
        : (_enabled == false ? '尚未添加到系统键盘' : '开启后即可在任意 App 使用');
    final statusColor = _enabled == true
        ? Manggo.positiveOf(isDark)
        : Manggo.textMutedOf(isDark);

    return SafeArea(
      child: Padding(
        padding: EdgeInsets.fromLTRB(20, 4, 20, 20 + bottomInset),
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const AppBrandMark(size: 22),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'Manggo 翻译输入法',
                      style: TextStyle(
                        fontSize: 17,
                        fontWeight: FontWeight.w600,
                        color: Manggo.textPrimaryOf(isDark),
                      ),
                    ),
                  ),
                  Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                    decoration: BoxDecoration(
                      color: statusColor.withValues(alpha: 0.12),
                      borderRadius: BorderRadius.circular(6),
                    ),
                    child: Text(
                      statusText,
                      style: TextStyle(
                        fontSize: 11.5,
                        fontWeight: FontWeight.w500,
                        color: statusColor,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 14),
              _step(
                1,
                '点击下方「前往系统设置」，在「键盘」里开启 Manggo（或在 设置 → 通用 → 键盘 → 键盘 → 添加新键盘 中选择 Manggo）。',
                isDark,
              ),
              _step(2, '打开 Manggo 键盘的「允许完全访问」，以授权联网实时翻译。', isDark),
              _step(
                3,
                '在任意输入框点击键盘左下角地球键切换到 Manggo，输入内容后连按 3 次空格即可原地翻译替换。',
                isDark,
              ),
              const SizedBox(height: 8),
              SizedBox(
                width: double.infinity,
                height: 44,
                child: FilledButton.icon(
                  onPressed: _openSettings,
                  style: FilledButton.styleFrom(
                    backgroundColor: Manggo.primaryBtnBgOf(isDark),
                    foregroundColor: Manggo.primaryBtnFgOf(isDark),
                    elevation: 0,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(Manggo.radiusControl),
                    ),
                  ),
                  icon: const Icon(Icons.settings_outlined, size: 17),
                  label: const Text(
                    '前往系统设置开启键盘',
                    style: TextStyle(fontSize: 14, fontWeight: FontWeight.w500),
                  ),
                ),
              ),
              const SizedBox(height: 16),
              Text(
                '现场测试区',
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w500,
                  color: Manggo.textMutedOf(isDark),
                ),
              ),
              const SizedBox(height: 6),
              TextField(
                controller: _testController,
                maxLines: 2,
                keyboardAppearance:
                    isDark ? Brightness.dark : Brightness.light,
                style: TextStyle(
                  fontSize: 14,
                  color: Manggo.textPrimaryOf(isDark),
                ),
                decoration: InputDecoration(
                  hintText: '点此调出键盘，切到 Manggo 后输入并连按三次空格测试',
                  hintStyle: TextStyle(
                    fontSize: 13,
                    color: Manggo.textMutedOf(isDark),
                  ),
                  filled: true,
                  fillColor: Manggo.raisedBgOf(isDark),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(Manggo.radiusControl),
                    borderSide: BorderSide(color: Manggo.lineOf(isDark)),
                  ),
                  enabledBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(Manggo.radiusControl),
                    borderSide: BorderSide(color: Manggo.lineOf(isDark)),
                  ),
                  focusedBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(Manggo.radiusControl),
                    borderSide:
                        BorderSide(color: Manggo.accentBorderOf(isDark)),
                  ),
                  contentPadding: const EdgeInsets.all(12),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
