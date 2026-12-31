import 'package:flutter/material.dart';
import 'package:manggo_pro/app_theme.dart';
import 'package:manggo_pro/services/platform_service.dart';
import 'package:manggo_pro/services/update_service.dart';
import 'package:manggo_pro/widgets/app_brand_mark.dart';

/// 发现新版本后的确认/下载弹窗（同步 Unslop 纯白/纯石墨 + 熟芒橙令牌）。
class UpdateDialog extends StatefulWidget {
  final UpdateCheck check;

  const UpdateDialog({super.key, required this.check});

  @override
  State<UpdateDialog> createState() => _UpdateDialogState();
}

class _UpdateDialogState extends State<UpdateDialog> {
  bool _downloading = false;
  double _progress = 0;
  String _mirror = '';
  String? _error;
  String? _localPath;

  UpdateInfo get _info => widget.check.info!;

  Future<void> _start() async {
    if (_localPath != null) {
      await _install(_localPath!);
      return;
    }

    setState(() {
      _downloading = true;
      _error = null;
      _progress = 0;
    });

    final r = await UpdateService.download(
      _info,
      onProgress: (received, total, mirror) {
        if (!mounted) return;
        setState(() {
          _mirror = mirror;
          _progress = total > 0 ? (received / total).clamp(0.0, 1.0) : 0;
        });
      },
    );

    if (!mounted) return;

    if (r.path == null) {
      setState(() {
        _downloading = false;
        _error = r.error ?? '下载失败';
      });
      return;
    }

    _localPath = r.path;
    setState(() => _downloading = false);
    await _install(r.path!);
  }

  Future<void> _install(String path) async {
    final res = await PlatformService.installApk(path);
    if (!mounted) return;

    if (res == 'need_permission') {
      setState(() {
        _downloading = false;
        _error = '需要允许「安装未知应用」才能完成升级（安装包已下载，授权后点重试即可）';
      });
      await PlatformService.openInstallPermission();
      return;
    }
    if (res != 'ok') {
      setState(() {
        _downloading = false;
        _error = res != null && res.startsWith('err:')
            ? '无法拉起安装器：${res.substring(4)}'
            : '已下载完成，但无法拉起系统安装器';
      });
      return;
    }
    if (mounted) Navigator.of(context).pop(true);
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final muted = Manggo.textMutedOf(isDark);

    return AlertDialog(
      title: Row(
        children: [
          const AppBrandMark(size: 22),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              '发现新版本 ${_info.versionName}',
              style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '当前 ${widget.check.currentName} (${widget.check.currentCode})'
              ' → 最新 ${_info.versionName} (${_info.versionCode})',
              style: TextStyle(
                fontSize: 12.5,
                color: muted,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
            if (_info.sizeText.isNotEmpty) ...[
              const SizedBox(height: 4),
              Text(
                '安装包 ${_info.sizeText}',
                style: TextStyle(
                  fontSize: 12.5,
                  color: muted,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ],
            if (_info.notes.isNotEmpty) ...[
              const SizedBox(height: 10),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: Manggo.raisedBgOf(isDark),
                  border: Border.all(color: Manggo.lineOf(isDark)),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  _info.notes,
                  style: TextStyle(
                    fontSize: 13,
                    height: 1.55,
                    color: Manggo.textSecondaryOf(isDark),
                  ),
                ),
              ),
            ],
            if (_downloading) ...[
              const SizedBox(height: 16),
              ClipRRect(
                borderRadius: BorderRadius.circular(4),
                child: LinearProgressIndicator(
                  value: _progress == 0 ? null : _progress,
                  minHeight: 6,
                  backgroundColor: Manggo.raisedBgOf(isDark),
                  valueColor:
                      AlwaysStoppedAnimation<Color>(Manggo.accentOf(isDark)),
                ),
              ),
              const SizedBox(height: 8),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text(
                    '${(_progress * 100).toStringAsFixed(0)}%',
                    style: const TextStyle(
                      fontSize: 12,
                      fontFeatures: [FontFeature.tabularFigures()],
                    ),
                  ),
                  Flexible(
                    child: Text(
                      _mirror.isEmpty ? '连接中…' : '加速源：$_mirror',
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 12, color: muted),
                    ),
                  ),
                ],
              ),
            ],
            if (_error != null) ...[
              const SizedBox(height: 12),
              Text(
                _error!,
                style: TextStyle(
                  fontSize: 13,
                  color: Manggo.dangerOf(isDark),
                ),
              ),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed:
              _downloading ? null : () => Navigator.of(context).pop(false),
          child: Text(_downloading ? '下载中…' : '稍后'),
        ),
        if (!_downloading)
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: Manggo.primaryBtnBgOf(isDark),
              foregroundColor: Manggo.primaryBtnFgOf(isDark),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(8),
              ),
            ),
            onPressed: _start,
            child: Text(_error == null ? '立即更新' : '重试'),
          ),
      ],
    );
  }
}
