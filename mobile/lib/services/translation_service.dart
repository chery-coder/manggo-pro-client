import 'dart:async';
import 'dart:collection';
import 'dart:convert';
import 'dart:io';

/// 翻译结果：成功时 [text] 有值，失败时 [error] 说明原因。
///
/// 刻意不用「返回带语言前缀的原文」之类的兜底——那会让界面看起来像翻译成功了，
/// 实际是把原文原样还回来（历史 bug：长句永远显示 `[EN] 原文`）。
class TranslationResult {
  final String? text;
  final String? error;

  const TranslationResult.ok(String this.text) : error = null;
  const TranslationResult.fail(String this.error) : text = null;

  bool get isOk => text != null;
}

/// 真实翻译服务（复用长连接 + LRU 缓存 + 并发分段 + 多通道自适应冷却）。
class TranslationService {
  TranslationService._();

  static const String _googleEndpoint =
      'https://translate.googleapis.com/translate_a/single';
  static const String _myMemoryEndpoint =
      'https://api.mymemory.translated.net/get';

  /// 单通道请求超时：缩短单次硬等上限，避免坏通道卡死界面 12 秒。
  static const Duration _connectTimeout = Duration(seconds: 4);
  static const Duration _googleTimeout = Duration(seconds: 5);
  static const Duration _fallbackTimeout = Duration(seconds: 4);
  static const Duration _cooldownDuration = Duration(seconds: 60);

  static const int _maxCacheEntries = 200;
  static const int _maxChunkConcurrency = 4;
  static const int _myMemoryMaxChars = 450;

  /// 复用单一 HttpClient（Keep-Alive TCP/TLS 连接池），避免每次请求重建 TLS 握手。
  static final HttpClient _client = HttpClient()
    ..connectionTimeout = _connectTimeout
    ..idleTimeout = const Duration(seconds: 45)
    ..maxConnectionsPerHost = 6;

  static final LinkedHashMap<String, String> _cache =
      LinkedHashMap<String, String>();
  static final Map<String, Future<TranslationResult>> _inFlight =
      <String, Future<TranslationResult>>{};
  static final Map<String, DateTime> _channelCooldown = <String, DateTime>{};

  /// BCP-47 短码 → 该接口认的地区码
  static const Map<String, String> _locale = {
    'zh': 'zh-CN',
    'en': 'en',
    'ja': 'ja',
    'ko': 'ko',
    'fr': 'fr',
    'de': 'de',
    'es': 'es',
    'ru': 'ru',
  };

  /// 超过这个长度就按句号切段，避免单次 URL/表单过长被拒
  static const int _chunkLimit = 1800;

  static Future<TranslationResult> translate({
    required String text,
    required String from,
    required String to,
  }) async {
    final input = text.trim();
    if (input.isEmpty) return const TranslationResult.fail('没有可翻译的内容');
    if (from == to) return TranslationResult.ok(input);

    final src = _locale[from] ?? from;
    final dst = _locale[to] ?? to;
    final key = '$src\u0001$dst\u0001$input';

    final cached = _cacheGet(key);
    if (cached != null) {
      return TranslationResult.ok(cached);
    }
    final pending = _inFlight[key];
    if (pending != null) {
      return pending;
    }

    final future = _translateUncached(input, src, dst, key);
    _inFlight[key] = future;
    try {
      return await future;
    } finally {
      _inFlight.remove(key);
    }
  }

  static Future<TranslationResult> _translateUncached(
      String input, String src, String dst, String key) async {
    final chunks = _split(input);
    final results = List<TranslationResult?>.filled(chunks.length, null);

    // 并发分段翻译（最多 4 并发），按原文顺序拼回
    for (var base = 0; base < chunks.length; base += _maxChunkConcurrency) {
      final end = base + _maxChunkConcurrency > chunks.length
          ? chunks.length
          : base + _maxChunkConcurrency;
      final batch = <Future<TranslationResult>>[
        for (var i = base; i < end; i++) _translateChunk(chunks[i], src, dst),
      ];
      final outcomes = await Future.wait(batch);
      for (var j = 0; j < outcomes.length; j++) {
        if (!outcomes[j].isOk) return outcomes[j];
        results[base + j] = outcomes[j];
      }
    }

    final buffer = StringBuffer();
    for (var i = 0; i < results.length; i++) {
      final part = results[i]!.text!;
      if (i > 0 && !buffer.toString().endsWith('\n')) buffer.write(' ');
      buffer.write(part);
    }
    final out = buffer.toString().trim();
    if (out.isEmpty) {
      return const TranslationResult.fail('翻译服务返回了空结果');
    }
    _cachePut(key, out);
    return TranslationResult.ok(out);
  }

  static String? _cacheGet(String key) {
    final hit = _cache.remove(key);
    if (hit != null) {
      _cache[key] = hit;
    }
    return hit;
  }

  static void _cachePut(String key, String value) {
    if (key.length > 2048) return;
    _cache.remove(key);
    if (_cache.length >= _maxCacheEntries) {
      _cache.remove(_cache.keys.first);
    }
    _cache[key] = value;
  }

  static bool _isCooled(String name) {
    final until = _channelCooldown[name];
    return until != null && DateTime.now().isBefore(until);
  }

  static void _markFail(String name) {
    _channelCooldown[name] = DateTime.now().add(_cooldownDuration);
  }

  static void _markOk(String name) {
    _channelCooldown.remove(name);
  }

  static Future<TranslationResult> _translateChunk(
      String text, String src, String dst) async {
    final channels = <String>['google'];
    if (text.length <= _myMemoryMaxChars) {
      channels.add('mymemory');
    }
    // 优先走未冷却通道，冷却通道垫底兜底
    channels.sort((a, b) => (_isCooled(a) ? 1 : 0).compareTo(_isCooled(b) ? 1 : 0));

    TranslationResult lastFail = const TranslationResult.fail('网络不可用，无法连接翻译服务');
    for (final ch in channels) {
      final res = ch == 'google'
          ? await _onceGoogle(text, src, dst)
          : await _onceMyMemory(text, src, dst);
      if (res.isOk) {
        _markOk(ch);
        return res;
      }
      _markFail(ch);
      lastFail = res;
    }
    return lastFail;
  }

  /// 按句末标点切段，只在超长时才切
  static List<String> _split(String text) {
    if (text.length <= _chunkLimit) return [text];
    final parts = <String>[];
    final buf = StringBuffer();
    for (final ch in text.split('')) {
      buf.write(ch);
      if ('。！？.!?\n'.contains(ch) && buf.length >= _chunkLimit ~/ 3) {
        parts.add(buf.toString());
        buf.clear();
      }
    }
    if (buf.isNotEmpty) parts.add(buf.toString());
    // 兜底：单段仍超限则硬切
    final out = <String>[];
    for (final p in parts) {
      if (p.length <= _chunkLimit) {
        out.add(p);
      } else {
        for (var i = 0; i < p.length; i += _chunkLimit) {
          out.add(p.substring(
              i, i + _chunkLimit > p.length ? p.length : i + _chunkLimit));
        }
      }
    }
    return out;
  }

  static Future<TranslationResult> _onceGoogle(
      String text, String src, String dst) async {
    try {
      final req = await _client
          .postUrl(Uri.parse(_googleEndpoint))
          .timeout(_googleTimeout);
      req.headers.contentType =
          ContentType('application', 'x-www-form-urlencoded', charset: 'utf-8');
      req.headers.set('User-Agent', 'ManggoPro/1.0 (Flutter)');
      req.headers.set('Connection', 'keep-alive');
      final body = <String, String>{
        'client': 'gtx',
        'sl': src,
        'tl': dst,
        'dt': 't',
        'q': text,
      };
      final encoded = body.entries
          .map((e) =>
              '${Uri.encodeQueryComponent(e.key)}=${Uri.encodeQueryComponent(e.value)}')
          .join('&');
      req.add(utf8.encode(encoded));

      final res = await req.close().timeout(_googleTimeout);
      final raw = await res.transform(utf8.decoder).join().timeout(_googleTimeout);

      if (res.statusCode != 200) {
        return TranslationResult.fail('翻译服务返回 ${res.statusCode}');
      }
      final parsed = _parseGoogle(raw);
      return parsed == null
          ? const TranslationResult.fail('翻译服务返回了无法解析的结果')
          : TranslationResult.ok(parsed);
    } on SocketException {
      return const TranslationResult.fail('网络不可用，无法连接翻译服务');
    } on TimeoutException {
      return const TranslationResult.fail('翻译超时，请检查网络后重试');
    } on HandshakeException {
      return const TranslationResult.fail('安全连接失败，请检查网络或代理');
    } catch (e) {
      return TranslationResult.fail('翻译失败：$e');
    }
  }

  static Future<TranslationResult> _onceMyMemory(
      String text, String src, String dst) async {
    try {
      final uri = Uri.parse(_myMemoryEndpoint).replace(queryParameters: {
        'q': text,
        'langpair': '$src|$dst',
      });
      final req = await _client.getUrl(uri).timeout(_fallbackTimeout);
      req.headers.set('User-Agent', 'ManggoPro/1.0 (Flutter)');
      req.headers.set('Connection', 'keep-alive');

      final res = await req.close().timeout(_fallbackTimeout);
      final raw =
          await res.transform(utf8.decoder).join().timeout(_fallbackTimeout);
      if (res.statusCode != 200) {
        return TranslationResult.fail('翻译服务返回 ${res.statusCode}');
      }
      final data = jsonDecode(raw);
      if (data is Map && data['responseData'] is Map) {
        final trans = (data['responseData']['translatedText'] ?? '').toString().trim();
        final upper = trans.toUpperCase();
        if (trans.isNotEmpty &&
            !upper.startsWith('MYMEMORY') &&
            !upper.contains('QUERY LENGTH LIMIT')) {
          return TranslationResult.ok(trans);
        }
      }
      return const TranslationResult.fail('翻译服务返回了无法解析的结果');
    } on SocketException {
      return const TranslationResult.fail('网络不可用，无法连接翻译服务');
    } on TimeoutException {
      return const TranslationResult.fail('翻译超时，请检查网络后重试');
    } on HandshakeException {
      return const TranslationResult.fail('安全连接失败，请检查网络或代理');
    } catch (e) {
      return TranslationResult.fail('翻译失败：$e');
    }
  }

  /// 响应形如 [[["译文","原文",null,null,10]],null,"en",...]
  /// 长句会被切成多段，需要按顺序拼回去。
  static String? _parseGoogle(String raw) {
    try {
      final data = jsonDecode(raw);
      if (data is! List || data.isEmpty) return null;
      final segs = data[0];
      if (segs is! List) return null;
      final sb = StringBuffer();
      for (final seg in segs) {
        if (seg is List && seg.isNotEmpty && seg[0] is String) {
          sb.write(seg[0] as String);
        }
      }
      final out = sb.toString().trim();
      return out.isEmpty ? null : out;
    } catch (_) {
      return null;
    }
  }
}
