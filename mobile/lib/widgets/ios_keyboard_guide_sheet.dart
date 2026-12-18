import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';
import 'package:manggo_pro/services/platform_service.dart';

/// 展示 iOS 端 Manggo 翻译键盘启用引导与现场测试面板。
///
/// iOS 沙盒禁止 App 直接启用第三方键盘或强制弹出键盘选择器，
/// 但允许一键跳转到系统设置，并由用户在输入框通过地球键切换测试。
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

  Widget _step(int number, String text) {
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
              color: Manggo.primary.withValues(alpha: 0.14),
              shape: BoxShape.circle,
            ),
            child: Text(
              '$number',
              style: const TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w700,
                color: Manggo.primaryDeep,
              ),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              text,
              style: const TextStyle(fontSize: 13.5, height: 1.5),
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
    final statusColor =
        _enabled == true ? Manggo.primary : const Color(0xFF8A9099);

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
                  const Expanded(
                    child: Text(
                      'Manggo 翻译输入法',
                      style:
                          TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
                    ),
                  ),
                  Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    decoration: BoxDecoration(
                      color: statusColor.withValues(alpha: 0.14),
                      borderRadius: BorderRadius.circular(999),
                    ),
                    child: Text(
                      statusText,
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                        color: statusColor,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 14),
              _step(1, '点击下方「前往系统设置」，在「键盘」里开启 Manggo（或在 设置 → 通用 → 键盘 → 键盘 → 添加新键盘 中选择 Manggo）。'),
              _step(2, '打开 Manggo 键盘的「允许完全访问」，以授权联网实时翻译。'),
              _step(3, '在任意输入框中点击键盘左下角 🌐 切换到 Manggo，输入内容后连按 3 次空格即可原地翻译替换。'),
              const SizedBox(height: 8),
              SizedBox(
                width: double.infinity,
                child: FilledButton.icon(
                  onPressed: _openSettings,
                  style: FilledButton.styleFrom(
                    backgroundColor: Manggo.primary,
                    foregroundColor: Colors.white,
                    padding: const EdgeInsets.symmetric(vertical: 13),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(Manggo.radiusSm),
                    ),
                  ),
                  icon: const Icon(Icons.settings_outlined, size: 18),
                  label: const Text('前往系统设置开启键盘',
                      style: TextStyle(fontWeight: FontWeight.w600)),
                ),
              ),
              const SizedBox(height: 16),
              const Text(
                '现场测试区',
                style: TextStyle(
                  fontSize: 12.5,
                  fontWeight: FontWeight.w600,
                  color: Color(0xFF8A9099),
                ),
              ),
              const SizedBox(height: 6),
              TextField(
                controller: _testController,
                maxLines: 2,
                keyboardAppearance:
                    isDark ? Brightness.dark : Brightness.light,
                decoration: InputDecoration(
                  hintText: '点此调出键盘，切到 Manggo 后输入并连按三次空格测试…',
                  hintStyle: const TextStyle(
                      fontSize: 13, color: Color(0xFF8A9099)),
                  filled: true,
                  fillColor: isDark
                      ? const Color(0xFF262A2F)
                      : const Color(0xFFF4F6F7),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(Manggo.radiusSm),
                    borderSide: BorderSide(color: Theme.of(context).dividerColor),
                  ),
                  enabledBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(Manggo.radiusSm),
                    borderSide: BorderSide(color: Theme.of(context).dividerColor),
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
