import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';
import 'package:manggo_pro/models/language.dart';
import 'package:manggo_pro/screens/language_select_screen.dart';
import 'package:manggo_pro/services/app_settings.dart';
import 'package:manggo_pro/services/platform_service.dart';
import 'package:manggo_pro/services/update_service.dart';
import 'package:manggo_pro/widgets/ios_keyboard_guide_sheet.dart';
import 'package:manggo_pro/widgets/update_dialog.dart';

class SettingsScreen extends StatefulWidget {
  final ThemeMode themeMode;
  final ValueChanged<ThemeMode> onThemeModeChanged;

  const SettingsScreen({
    super.key,
    required this.themeMode,
    required this.onThemeModeChanged,
  });

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  /// 当前安装包版本（从原生侧读取，避免和 pubspec 写死的数字不一致）
  int _verCode = 0;
  String _verName = '';
  bool _checkingUpdate = false;
  bool _pipBusy = false;
  bool? _iosKeyboardEnabled;

  @override
  void initState() {
    super.initState();
    AppSettings.speechEnabled.addListener(_onSettingsChanged);
    AppSettings.clipboardTranslateEnabled.addListener(_onSettingsChanged);
    AppSettings.pipAutoTranslate.addListener(_onSettingsChanged);
    AppSettings.defaultFromLang.addListener(_onSettingsChanged);
    AppSettings.defaultToLang.addListener(_onSettingsChanged);
    PlatformService.pipActive.addListener(_onSettingsChanged);
    PlatformService.pipIsActive();

    PlatformService.appVersion().then((v) {
      if (v == null || !mounted) return;
      setState(() {
        _verCode = v.code;
        _verName = v.name;
      });
    });

    if (defaultTargetPlatform == TargetPlatform.iOS) {
      _refreshIosKeyboardStatus();
    }
  }

  @override
  void dispose() {
    AppSettings.speechEnabled.removeListener(_onSettingsChanged);
    AppSettings.clipboardTranslateEnabled.removeListener(_onSettingsChanged);
    AppSettings.pipAutoTranslate.removeListener(_onSettingsChanged);
    AppSettings.defaultFromLang.removeListener(_onSettingsChanged);
    AppSettings.defaultToLang.removeListener(_onSettingsChanged);
    PlatformService.pipActive.removeListener(_onSettingsChanged);
    super.dispose();
  }

  void _onSettingsChanged() {
    if (mounted) setState(() {});
  }

  Future<void> _refreshIosKeyboardStatus() async {
    final enabled = await PlatformService.isKeyboardEnabled();
    if (!mounted) return;
    setState(() => _iosKeyboardEnabled = enabled);
  }

  /// 检查在线更新。国内网络下会并发尝试多个加速镜像，具体逻辑在 UpdateService。
  Future<void> _checkUpdate() async {
    if (_checkingUpdate) return;
    setState(() => _checkingUpdate = true);
    final check = await UpdateService.check();
    if (!mounted) return;
    setState(() => _checkingUpdate = false);

    if (check.failed) {
      await showDialog<void>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          title: const Text('检查更新失败'),
          content: Text(check.error!),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext),
              child: const Text('知道了'),
            ),
          ],
        ),
      );
      return;
    }
    if (!check.hasUpdate) {
      _toast('已是最新版本 ${check.currentName} (${check.currentCode})');
      return;
    }
    final done = await showDialog<bool>(
      context: context,
      builder: (_) => UpdateDialog(check: check),
    );
    if (done == true && mounted) {
      setState(() {});
    }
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

  /// 跳到系统输入法管理页，或在 iOS 上展示启用引导与现场测试面板
  Future<void> _openImeSettings() async {
    if (defaultTargetPlatform == TargetPlatform.iOS) {
      await showIosKeyboardGuideSheet(context);
      await _refreshIosKeyboardStatus();
      return;
    }
    final ok = await PlatformService.openImeSettings();
    if (!ok) _toast('请前往系统设置手动开启 Manggo 键盘');
  }

  Future<void> _onToggleSpeech(bool enabled) async {
    AppSettings.setSpeechEnabled(enabled);
    if (enabled) {
      final ok = await PlatformService.speak('语音播报已开启', lang: 'zh');
      if (!ok && mounted) {
        _toast('当前设备暂不支持语音播报');
      }
    } else {
      await PlatformService.stopSpeak();
    }
  }

  Future<void> _setFloatingPipEnabled(bool enable) async {
    if (_pipBusy) return;
    setState(() => _pipBusy = true);
    try {
      if (!enable) {
        await PlatformService.pipStop();
        if (mounted) _toast('已关闭画中画悬浮翻译小窗');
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
      } else {
        _toast('悬浮翻译小窗已开启，可切到任意 App 复制后点 ▶ 翻译');
      }
    } finally {
      if (mounted) setState(() => _pipBusy = false);
    }
  }

  Future<void> _toggleFloatingPip() =>
      _setFloatingPipEnabled(!PlatformService.pipActive.value);

  /// 选择默认翻译语言：先选源语言再选目标语言
  Future<void> _pickDefaultLanguages() async {
    final from = await Navigator.of(context).push<Language>(
      MaterialPageRoute(
        builder: (_) =>
            LanguageSelectScreen(current: AppSettings.defaultFromLang.value.code),
      ),
    );
    if (from == null || !mounted) return;
    final to = await Navigator.of(context).push<Language>(
      MaterialPageRoute(
        builder: (_) =>
            LanguageSelectScreen(current: AppSettings.defaultToLang.value.code),
      ),
    );
    if (to == null || !mounted) return;
    AppSettings.setDefaultLanguages(from, to);
    _toast('默认语言已改为 ${from.name} → ${to.name}');
  }

  void _showAbout() {
    final version = _verName.isEmpty
        ? '版本未知'
        : '版本 $_verName${_verCode > 0 ? ' ($_verCode)' : ''}';
    showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('关于 Manggo Pro'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(version),
            const SizedBox(height: 8),
            const Text('文本翻译 · 拍照取词 · 语音输入 · 生词本 · 翻译输入法',
                style: TextStyle(fontSize: 13, color: Color(0xFF8A9099))),
            const SizedBox(height: 8),
            const Text('连按三次空格即可在任意 App 内翻译并替换当前行',
                style: TextStyle(fontSize: 13, color: Color(0xFF8A9099))),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('知道了'),
          ),
        ],
      ),
    );
  }

  String _themeLabel(ThemeMode mode) {
    switch (mode) {
      case ThemeMode.system:
        return '跟随系统';
      case ThemeMode.light:
        return '浅色';
      case ThemeMode.dark:
        return '深色';
    }
  }

  Widget _themeSelector(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    const modes = <ThemeMode>[ThemeMode.system, ThemeMode.light, ThemeMode.dark];

    return Container(
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        color: isDark ? const Color(0xFF262A2F) : const Color(0xFFF2F4F6),
        borderRadius: BorderRadius.circular(10),
      ),
      child: Row(
        children: modes.map((mode) {
          final selected = widget.themeMode == mode;
          return Expanded(
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => widget.onThemeModeChanged(mode),
              child: AnimatedContainer(
                duration: const Duration(milliseconds: 160),
                padding: const EdgeInsets.symmetric(vertical: 8),
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  color: selected
                      ? (isDark ? const Color(0xFF1C1E22) : Colors.white)
                      : Colors.transparent,
                  borderRadius: BorderRadius.circular(8),
                  boxShadow: selected
                      ? [
                          BoxShadow(
                            color: Colors.black
                                .withValues(alpha: isDark ? 0.28 : 0.08),
                            blurRadius: 4,
                            offset: const Offset(0, 1),
                          ),
                        ]
                      : null,
                ),
                child: Text(
                  _themeLabel(mode),
                  style: TextStyle(
                    fontSize: 13,
                    fontWeight: selected ? FontWeight.w600 : FontWeight.normal,
                    color: selected
                        ? Manggo.primary
                        : (isDark ? Colors.white70 : const Color(0xFF5B626B)),
                  ),
                ),
              ),
            ),
          );
        }).toList(growable: false),
      ),
    );
  }

  Widget _row({
    required String title,
    String? subtitle,
    Widget? trailing,
    VoidCallback? onTap,
    bool showDivider = true,
  }) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return InkWell(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
        decoration: BoxDecoration(
          border: showDivider
              ? Border(
                  bottom: BorderSide(
                    color: isDark
                        ? const Color(0x14FFFFFF)
                        : const Color(0x0A000000),
                  ),
                )
              : null,
        ),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title, style: const TextStyle(fontSize: 15.5)),
                  if (subtitle != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 3),
                      child: Text(subtitle,
                          style: const TextStyle(
                              fontSize: 12, color: Color(0xFF8A9099))),
                    ),
                ],
              ),
            ),
            if (trailing != null) trailing,
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final topInset = MediaQuery.of(context).padding.top;
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final speechOn = AppSettings.speechEnabled.value;
    final clipboardOn = AppSettings.clipboardTranslateEnabled.value;
    final pipAutoOn = AppSettings.pipAutoTranslate.value;
    final from = AppSettings.defaultFromLang.value;
    final to = AppSettings.defaultToLang.value;

    final isAndroid = defaultTargetPlatform == TargetPlatform.android;
    final pipOn = PlatformService.pipActive.value;
    final pipTitle = isAndroid ? '全局悬浮翻译小窗' : '画中画悬浮翻译小窗';
    final pipSubtitle = _pipBusy
        ? '正在唤起系统画中画悬浮窗…'
        : (pipOn
            ? '已开启 · 可切到任意 App 复制文本后点 ▶ 翻译'
            : (isAndroid
                ? '常驻任意 App 上方自由拖拽，支持滚动查看完整译文与剪贴板翻译'
                : '以系统直播小窗常驻任意 App 上方，复制后点小窗 ▶ 即可翻译'));
    final imeSubtitle = defaultTargetPlatform == TargetPlatform.iOS
        ? (_iosKeyboardEnabled == true
            ? '已开启 · 任意 App 切到 Manggo 键盘连按三次空格翻译'
            : '连按三次空格原地翻译 · 点击查看启用步骤并前往设置')
        : '支持中英拼音输入、剪贴板翻译与三连空格原地替换';

    return SingleChildScrollView(
      padding: EdgeInsets.fromLTRB(16, 16 + topInset, 16, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('设置',
              style: TextStyle(fontSize: 24, fontWeight: FontWeight.w700)),
          const SizedBox(height: 14),
          Container(
            decoration: BoxDecoration(
              color: Theme.of(context).cardColor,
              border: Border.all(color: Theme.of(context).dividerColor),
              borderRadius: BorderRadius.circular(Manggo.radiusMd),
            ),
            child: Column(
              children: [
                // 深色外观：跟随系统 / 浅色 / 深色 三选一
                Container(
                  padding: const EdgeInsets.fromLTRB(16, 14, 16, 14),
                  decoration: BoxDecoration(
                    border: Border(
                      bottom: BorderSide(
                        color: isDark
                            ? const Color(0x14FFFFFF)
                            : const Color(0x0A000000),
                      ),
                    ),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          const Text('深色外观', style: TextStyle(fontSize: 15.5)),
                          Text(
                            _themeLabel(widget.themeMode),
                            style: const TextStyle(
                                fontSize: 12.5, color: Color(0xFF8A9099)),
                          ),
                        ],
                      ),
                      const SizedBox(height: 10),
                      _themeSelector(context),
                    ],
                  ),
                ),
                _row(
                  title: '语音播报',
                  subtitle: speechOn ? '点击原文或译文旁的喇叭即可朗读' : '已关闭，播报按钮不可用',
                  trailing: Switch(
                    value: speechOn,
                    activeThumbColor: Manggo.primary,
                    onChanged: _onToggleSpeech,
                  ),
                ),
                _row(
                  title: '默认翻译语言',
                  subtitle: '${from.name} → ${to.name}',
                  trailing: const Icon(Icons.chevron_right_rounded),
                  onTap: _pickDefaultLanguages,
                ),
                _row(
                  title: 'Manggo 输入法',
                  subtitle: imeSubtitle,
                  trailing: const Icon(Icons.chevron_right_rounded),
                  onTap: _openImeSettings,
                ),
                _row(
                  title: pipTitle,
                  subtitle: pipSubtitle,
                  trailing: _pipBusy
                      ? const SizedBox(
                          width: 20,
                          height: 20,
                          child: CircularProgressIndicator(
                              strokeWidth: 2, color: Manggo.primary),
                        )
                      : Switch(
                          value: pipOn,
                          activeThumbColor: Manggo.primary,
                          onChanged: _setFloatingPipEnabled,
                        ),
                  onTap: _pipBusy ? null : _toggleFloatingPip,
                ),
                _row(
                  title: '剪贴板复制询问翻译',
                  subtitle: clipboardOn
                      ? '在任意 App 复制文本切回后，顶部询问是否立即翻译'
                      : '已关闭，切回前台不再检测剪贴板',
                  trailing: Switch(
                    value: clipboardOn,
                    activeThumbColor: Manggo.primary,
                    onChanged: AppSettings.setClipboardTranslateEnabled,
                  ),
                ),
                _row(
                  title: '悬浮小窗自动翻译',
                  subtitle: pipAutoOn
                      ? '画中画检测到新复制时直接自动翻译'
                      : '画中画检测到新复制时先提示，点 ▶ 才翻译',
                  trailing: Switch(
                    value: pipAutoOn,
                    activeThumbColor: Manggo.primary,
                    onChanged: (v) {
                      AppSettings.setPipAutoTranslate(v);
                      PlatformService.pipUpdateOptions(
                        isDark: isDark,
                        autoTranslate: v,
                      );
                    },
                  ),
                ),
                _row(
                  title: '检查更新',
                  subtitle: _checkingUpdate
                      ? '正在检查，国内网络会自动尝试加速镜像…'
                      : (_verCode > 0
                          ? '当前版本 $_verName ($_verCode)'
                          : '在线获取最新版本'),
                  trailing: _checkingUpdate
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(
                              strokeWidth: 2, color: Manggo.primary),
                        )
                      : const Icon(Icons.refresh_rounded),
                  onTap: _checkingUpdate ? null : _checkUpdate,
                ),
                _row(
                  title: '关于 Manggo Pro',
                  trailing: const Icon(Icons.chevron_right_rounded),
                  onTap: _showAbout,
                  showDivider: false,
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
