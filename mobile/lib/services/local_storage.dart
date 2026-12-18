import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:manggo_pro/services/platform_service.dart';

/// 轻量 JSON 本地持久化（零第三方插件）。
///
/// 通过原生 `getStorageDir` 获取应用私有持久化目录（iOS Application Support /
/// Android filesDir），采用「写临时文件再 rename」避免中途被杀导致文件截断。
/// 单测环境中若原生通道不可用，则自动退化为内存模式，不影响测试。
class LocalStorage {
  LocalStorage._();

  static String? _dir;
  static bool _hasTestOverride = false;
  static Future<String?>? _pendingResolve;
  static final Map<String, Future<void>> _writeChains =
      <String, Future<void>>{};

  /// 仅供测试注入临时目录；传 null 清除注入并恢复默认行为。
  static void setTestDirectory(String? path) {
    _pendingResolve = null;
    if (path == null) {
      _hasTestOverride = false;
      _dir = null;
    } else {
      _hasTestOverride = true;
      _dir = path;
    }
  }

  /// 供测试重置已缓存的目录解析结果（模拟冷启动并发 init）。
  static void clearResolvedCacheForTest() {
    if (!_hasTestOverride) {
      _dir = null;
      _pendingResolve = null;
    }
  }

  static Future<String?> _resolveDir() async {
    if (_hasTestOverride) return _dir;
    if (_dir != null) return _dir;
    final inflight = _pendingResolve;
    if (inflight != null) return inflight;

    final future = PlatformService.getStorageDir().then((resolved) {
      _pendingResolve = null;
      if (resolved != null && resolved.trim().isNotEmpty) {
        _dir = resolved;
        return resolved;
      }
      return null;
    });
    _pendingResolve = future;
    return future;
  }

  static Future<Object?> readJson(String fileName) async {
    final dir = await _resolveDir();
    if (dir == null) return null;
    try {
      final file = File('$dir${Platform.pathSeparator}$fileName');
      if (!await file.exists()) return null;
      final raw = await file.readAsString();
      if (raw.trim().isEmpty) return null;
      return jsonDecode(raw);
    } catch (_) {
      return null;
    }
  }

  /// 串行落盘同一个文件，防止连续点击触发并发写覆盖。
  static Future<void> writeJson(String fileName, Object data) {
    final prev = _writeChains[fileName] ?? Future<void>.value();
    final next =
        prev.catchError((_) {}).then((_) => _writeAtomically(fileName, data));
    _writeChains[fileName] = next;
    return next;
  }

  static Future<void> _writeAtomically(String fileName, Object data) async {
    final dir = await _resolveDir();
    if (dir == null) return;
    try {
      final directory = Directory(dir);
      if (!await directory.exists()) {
        await directory.create(recursive: true);
      }
      final path = '$dir${Platform.pathSeparator}$fileName';
      final tmp = File('$path.tmp');
      await tmp.writeAsString(jsonEncode(data), flush: true);
      await tmp.rename(path);
    } catch (_) {
      // 落盘失败不影响内存态继续可用
    }
  }

  /// 等待全部文件的异步落盘完成（主要用于测试验证）。
  static Future<void> flush() async {
    final pending = List<Future<void>>.of(_writeChains.values);
    for (final f in pending) {
      try {
        await f;
      } catch (_) {}
    }
  }
}
