import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';
import 'package:manggo_pro/models/language.dart';
import 'package:manggo_pro/screens/language_select_screen.dart';
import 'package:manggo_pro/services/app_settings.dart';
import 'package:manggo_pro/services/platform_service.dart';
import 'package:manggo_pro/services/update_service.dart';
import 'package:manggo_pro/widgets/app_brand_mark.dart';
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
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final version = _verName.isEmpty
        ? '版本未知'
        : 'v$_verName${_verCode > 0 ? ' ($_verCode)' : ''}';
    showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Row(
          children: [
            AppBrandMark(size: 24),
            SizedBox(width: 8),
            Text('关于 Manggo Pro'),
          ],
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              version,
              style: TextStyle(
                fontSize: 13,
                fontWeight: FontWeight.w500,
                color: Manggo.textPrimaryOf(isDark),
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
            const SizedBox(height: 8),
            Text(
              '文本翻译 · 拍照取词 · 语音输入 · 生词本 · 三连空格输入法',
              style: TextStyle(
                  fontSize: 13, color: Manggo.textSecondaryOf(isDark)),
            ),
            const SizedBox(height: 6),
            Text(
              '历史记录与生词本仅保存在本机，不上传云端。',
              style:
                  TextStyle(fontSize: 12.5, color: Manggo.textMutedOf(isDark)),
            ),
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
      case ThemeMode.light:
        return '浅色';
      case ThemeMode.dark:
        return '深色';
      case ThemeMode.system:
        return '跟随系统';
    }
  }

  Widget _themeSelector(BuildContext context, bool isDark) {
    const modes = <ThemeMode>[ThemeMode.light, ThemeMode.dark, ThemeMode.system];
    return Container(
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        color: Manggo.raisedBgOf(isDark),
        border: Border.all(color: Manggo.lineOf(isDark)),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: modes.map((mode) {
          final selected = widget.themeMode == mode;
          return GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () => widget.onThemeModeChanged(mode),
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 140),
              curve: const Cubic(0.22, 1, 0.36, 1),
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
              decoration: BoxDecoration(
                color: selected ? Manggo.cardBgOf(isDark) : Colors.transparent,
                borderRadius: BorderRadius.circular(6),
                boxShadow: selected && !isDark
                    ? [
                        BoxShadow(
                          color: Colors.black.withValues(alpha: 0.06),
                          blurRadius: 2,
                          offset: const Offset(0, 1),
                        ),
                      ]
                    : null,
              ),
              child: Text(
                _themeLabel(mode),
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
                  color: selected
                      ? Manggo.textPrimaryOf(isDark)
                      : Manggo.textSecondaryOf(isDark),
                ),
              ),
            ),
          );
        }).toList(growable: false),
      ),
    );
  }

  Widget _groupTitle(String title, bool isDark) => Padding(
        padding: const EdgeInsets.only(left: 4, bottom: 6),
        child: Text(
          title,
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w500,
            color: Manggo.textMutedOf(isDark),
          ),
        ),
      );

  Widget _groupCard(bool isDark, List<Widget> rows) => Container(
        decoration: BoxDecoration(
          color: Manggo.cardBgOf(isDark),
          border: Border.all(color: Manggo.lineOf(isDark)),
          borderRadius: BorderRadius.circular(Manggo.radiusCard),
        ),
        child: Column(children: rows),
      );

  Widget _row({
    required IconData icon,
    required String title,
    String? subtitle,
    Widget? trailing,
    VoidCallback? onTap,
    bool showDivider = true,
    required bool isDark,
  }) {
    return InkWell(
      onTap: onTap,
      child: Container(
        constraints: const BoxConstraints(minHeight: 50),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        decoration: BoxDecoration(
          border: showDivider
              ? Border(bottom: BorderSide(color: Manggo.lineOf(isDark)))
              : null,
        ),
        child: Row(
          children: [
            SizedBox(
              width: 24,
              child: Icon(
                icon,
                size: 18,
                color: Manggo.textSecondaryOf(isDark),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w500,
                      color: Manggo.textPrimaryOf(isDark),
                    ),
                  ),
                  if (subtitle != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 2),
                      child: Text(
                        subtitle,
                        style: TextStyle(
                          fontSize: 11.5,
                          color: Manggo.textMutedOf(isDark),
                        ),
                      ),
                    ),
                ],
              ),
            ),
            if (trailing != null) ...[
              const SizedBox(width: 8),
              trailing,
            ],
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
    final pipTitle = isAndroid ? '全局悬浮翻译小窗' : '画中画译窗';
    final pipSubtitle = _pipBusy
        ? '正在唤起系统悬浮窗…'
        : (pipOn
            ? '已开启 · 切出后保持前台悬浮'
            : (isAndroid ? '常驻任意 App 上方自由拖拽' : '切出应用后保持前台画中画悬浮'));
    final imeSubtitle = defaultTargetPlatform == TargetPlatform.iOS
        ? (_iosKeyboardEnabled == true
            ? '本地 57,000 词库 · 已启用'
            : '本地 57,000 词库 · 点击查看开启步骤')
        : '中英拼音与三连空格原地转译';
    final versionTag = _verName.isNotEmpty
        ? 'v$_verName${_verCode > 0 ? ' ($_verCode)' : ''}'
        : '';

    return SingleChildScrollView(
      padding: EdgeInsets.fromLTRB(16, 12 + topInset, 16, 24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // 顶部标题栏
          SizedBox(
            height: 40,
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  '设置',
                  style: TextStyle(
                    fontSize: 20,
                    fontWeight: FontWeight.w600,
                    color: Manggo.textPrimaryOf(isDark),
                  ),
                ),
                if (versionTag.isNotEmpty)
                  Text(
                    versionTag,
                    style: TextStyle(
                      fontSize: 12,
                      color: Manggo.textMutedOf(isDark),
                      fontFeatures: const [FontFeature.tabularFigures()],
                    ),
                  ),
              ],
            ),
          ),

          const SizedBox(height: 14),

          // 分组 1：外观与语言
          _groupTitle('外观与语言', isDark),
          _groupCard(isDark, [
            _row(
              icon: Icons.wb_sunny_outlined,
              title: '主题外观',
              trailing: _themeSelector(context, isDark),
              isDark: isDark,
            ),
            _row(
              icon: Icons.language_rounded,
              title: '默认翻译语言',
              trailing: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    '${from.name} → ${to.name}',
                    style: TextStyle(
                      fontSize: 12.5,
                      color: Manggo.textSecondaryOf(isDark),
                    ),
                  ),
                  const SizedBox(width: 4),
                  Icon(Icons.chevron_right_rounded,
                      size: 18, color: Manggo.textMutedOf(isDark)),
                ],
              ),
              onTap: _pickDefaultLanguages,
              isDark: isDark,
            ),
            _row(
              icon: Icons.content_paste_outlined,
              title: '剪贴板检测',
              subtitle: clipboardOn ? '外部复制后切回顶部轻提示' : '已关闭',
              trailing: Switch(
                value: clipboardOn,
                onChanged: AppSettings.setClipboardTranslateEnabled,
              ),
              showDivider: false,
              isDark: isDark,
            ),
          ]),

          const SizedBox(height: 16),

          // 分组 2：输入法与悬浮窗
          _groupTitle('输入法与悬浮窗', isDark),
          _groupCard(isDark, [
            _row(
              icon: Icons.keyboard_alt_outlined,
              title: 'Manggo 输入法',
              subtitle: imeSubtitle,
              trailing: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const KeycapBadge(label: 'Space ×3'),
                  const SizedBox(width: 4),
                  Icon(Icons.chevron_right_rounded,
                      size: 18, color: Manggo.textMutedOf(isDark)),
                ],
              ),
              onTap: _openImeSettings,
              isDark: isDark,
            ),
            _row(
              icon: Icons.picture_in_picture_alt_outlined,
              title: pipTitle,
              subtitle: pipSubtitle,
              trailing: _pipBusy
                  ? SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: Manggo.accentOf(isDark),
                      ),
                    )
                  : Switch(
                      value: pipOn,
                      onChanged: _setFloatingPipEnabled,
                    ),
              onTap: _pipBusy ? null : _toggleFloatingPip,
              isDark: isDark,
            ),
            _row(
              icon: Icons.bolt_outlined,
              title: '悬浮窗自动翻译',
              subtitle: pipAutoOn ? '检测到新复制时自动翻译' : '检测到新复制时先提示',
              trailing: Switch(
                value: pipAutoOn,
                onChanged: (v) {
                  AppSettings.setPipAutoTranslate(v);
                  PlatformService.pipUpdateOptions(
                    isDark: isDark,
                    autoTranslate: v,
                  );
                },
              ),
              isDark: isDark,
            ),
            _row(
              icon: Icons.volume_up_outlined,
              title: '语音播报',
              subtitle: speechOn ? '允许朗读原文与译文' : '已关闭',
              trailing: Switch(
                value: speechOn,
                onChanged: _onToggleSpeech,
              ),
              showDivider: false,
              isDark: isDark,
            ),
          ]),

          const SizedBox(height: 16),

          // 分组 3：关于与数据
          _groupTitle('关于与数据', isDark),
          _groupCard(isDark, [
            _row(
              icon: Icons.refresh_rounded,
              title: '检查更新',
              subtitle: _checkingUpdate ? '正在检查加速镜像…' : null,
              trailing: _checkingUpdate
                  ? SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: Manggo.accentOf(isDark),
                      ),
                    )
                  : Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        if (_verCode > 0)
                          Text(
                            '$_verName ($_verCode)',
                            style: TextStyle(
                              fontSize: 12.5,
                              color: Manggo.textSecondaryOf(isDark),
                              fontFeatures: const [
                                FontFeature.tabularFigures()
                              ],
                            ),
                          ),
                        const SizedBox(width: 4),
                        Icon(Icons.chevron_right_rounded,
                            size: 18, color: Manggo.textMutedOf(isDark)),
                      ],
                    ),
              onTap: _checkingUpdate ? null : _checkUpdate,
              isDark: isDark,
            ),
            _row(
              icon: Icons.shield_outlined,
              title: '关于 Manggo Pro',
              trailing: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    '仅存本机',
                    style: TextStyle(
                      fontSize: 12.5,
                      color: Manggo.textSecondaryOf(isDark),
                    ),
                  ),
                  const SizedBox(width: 4),
                  Icon(Icons.chevron_right_rounded,
                      size: 18, color: Manggo.textMutedOf(isDark)),
                ],
              ),
              onTap: _showAbout,
              showDivider: false,
              isDark: isDark,
            ),
          ]),
        ],
      ),
    );
  }
}
