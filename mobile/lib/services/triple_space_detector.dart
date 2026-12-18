import 'package:flutter/services.dart';

/// 三连空格命中结果：包含清理掉触发空格（及 iOS 句号快捷键自动插入句号）后的文本与光标位置。
class TripleSpaceMatch {
  final String cleanedText;
  final int cursorOffset;

  const TripleSpaceMatch({
    required this.cleanedText,
    required this.cursorOffset,
  });
}

/// 兼容 iOS「句号快捷键（双击空格插句号）」的三连空格触发检测器。
///
/// iOS 中文/英文系统键盘默认开启「句号快捷键」：
/// - 第 1 次空格：`"你好"` → `"你好 "`
/// - 第 2 次空格：系统自动把前一个空格替换成 `"。"` / `"。 "` / `". "`
///   （部分版本还会拆成两次回调：先删空格 `"你好 "` → `"你好"`，再插 `"。"`）
/// - 第 3 次空格：`"你好。"` → `"你好。 "`（或 `"你好。  "` / `"你好。。"`）
///
/// 本状态机跟踪时间窗口内的增量变更：
/// - 记录第 1 次空格前的基准文本 [_baseBefore] / [_baseAfter]，命中第 3 次时整段剥离
///   触发空格与系统代插的句号，还原干净原文，同时完整保留用户原本输入的句号；
/// - 拼音/假名组合态（`composing` 未收起）与手动输入句号后再按单个空格均不会误触发；
/// - 也兼容一次性写入 3 个连续空格的场景（桌面/外接键盘/自动化测试）。
class TripleSpaceDetector {
  TripleSpaceDetector({
    this.window = const Duration(milliseconds: 1500),
    this.splitReplaceWindow = const Duration(milliseconds: 350),
    DateTime Function()? clock,
  }) : _clock = clock ?? DateTime.now;

  /// 相邻两次空格允许的最大间隔（与 iOS 键盘扩展 `spaceWindow = 1.5s` 对齐）
  final Duration window;

  /// iOS 把「删空格 + 插句号」拆成两次 `TextEditingValue` 回调时的衔接窗口
  final Duration splitReplaceWindow;

  final DateTime Function() _clock;

  static final RegExp _trailingThreeSpaces = RegExp(r'[ \u3000\u00A0]{3,}$');
  static final RegExp _onlySpaceOrPeriod = RegExp(r'^[ \u3000\u00A0。.]+$');

  String _lastBefore = '';
  String _lastAfter = '';
  int _spaceCount = 0;
  String _baseBefore = '';
  String _baseAfter = '';
  DateTime? _lastTapAt;
  bool _pendingShortcutDelete = false;
  DateTime? _pendingDeleteAt;

  /// 程序主动改写输入框文本（如清空、历史回填、语音识别回填）后同步快照并清零计数。
  void reset([TextEditingValue value = TextEditingValue.empty]) {
    final (before, after) = _splitAtCursor(value);
    _lastBefore = before;
    _lastAfter = after;
    _resetTaps();
  }

  /// 喂入最新的 [TextEditingValue]；命中三连空格时返回清理结果，否则返回 null。
  TripleSpaceMatch? feed(TextEditingValue value) {
    final now = _clock();
    final isComposing =
        value.composing.isValid && !value.composing.isCollapsed;
    final (before, after) = _splitAtCursor(value);

    // 正在拼音/候选词组合态时，空格用于选词，绝不计入触发
    if (isComposing) {
      _resetTaps();
      _lastBefore = before;
      _lastAfter = after;
      return null;
    }

    // 文本与光标均未变化（如焦点切换、弹出菜单），保持现有计数不重置
    if (before == _lastBefore && after == _lastAfter) {
      return null;
    }

    // 仅光标移动、文本内容未变：终止本轮连续空格计数
    if (before + after == _lastBefore + _lastAfter) {
      _resetTaps();
      _lastBefore = before;
      _lastAfter = after;
      return null;
    }

    // 超时则清空旧计数
    if (_lastTapAt != null && now.difference(_lastTapAt!) > window) {
      _resetTaps();
    }
    if (_pendingShortcutDelete &&
        _pendingDeleteAt != null &&
        now.difference(_pendingDeleteAt!) > splitReplaceWindow) {
      _resetTaps();
    }

    // 场景 A：待衔接 iOS 两段式「先删空格、再插句号」的第二段
    if (_pendingShortcutDelete) {
      if (after == _baseAfter && before.startsWith(_baseBefore)) {
        final added = before.substring(_baseBefore.length);
        if (_isPeriodShortcutSuffix(added)) {
          _pendingShortcutDelete = false;
          _pendingDeleteAt = null;
          _spaceCount = 2;
          _lastTapAt = now;
          _lastBefore = before;
          _lastAfter = after;
          return null;
        }
      }
      _resetTaps();
    }

    // 场景 B：已在第 2 次空格态，等待第 3 次空格触发
    if (_spaceCount == 2) {
      if (after == _baseAfter && before.startsWith(_baseBefore)) {
        final prevSuffix = _lastBefore.substring(_baseBefore.length);
        final nextSuffix = before.substring(_baseBefore.length);
        final appendedSingleSpace = before.length == _lastBefore.length + 1 &&
            before.startsWith(_lastBefore) &&
            _isSingleSpace(before.substring(_lastBefore.length));
        final shortcutThirdStep = nextSuffix.isNotEmpty &&
            nextSuffix != prevSuffix &&
            nextSuffix.length >= prevSuffix.length &&
            _onlySpaceOrPeriod.hasMatch(nextSuffix);

        if (appendedSingleSpace || shortcutThirdStep) {
          final cleanedBefore = _baseBefore;
          final cleanedAfter = _baseAfter;
          _resetTaps();
          _lastBefore = cleanedBefore;
          _lastAfter = cleanedAfter;
          return TripleSpaceMatch(
            cleanedText: cleanedBefore + cleanedAfter,
            cursorOffset: cleanedBefore.length,
          );
        }
      }
      _resetTaps();
    }

    // 场景 C：已在第 1 次空格态，等待第 2 次空格或 iOS 自动句号替换
    if (_spaceCount == 1) {
      if (after == _baseAfter && before.startsWith(_baseBefore)) {
        // C1：标准第 2 次空格（无句号快捷键）
        if (before.length == _lastBefore.length + 1 &&
            before.startsWith(_lastBefore) &&
            _isSingleSpace(before.substring(_lastBefore.length))) {
          _spaceCount = 2;
          _lastTapAt = now;
          _lastBefore = before;
          _lastAfter = after;
          return null;
        }
        // C2：iOS 单次回调把末尾空格替换成「。」/「。 」/「. 」
        final suffix = before.substring(_baseBefore.length);
        if (_isPeriodShortcutSuffix(suffix)) {
          _spaceCount = 2;
          _lastTapAt = now;
          _lastBefore = before;
          _lastAfter = after;
          return null;
        }
        // C3：iOS 两段式替换的第一步（先删掉刚输入的空格）
        if (before == _baseBefore) {
          _pendingShortcutDelete = true;
          _pendingDeleteAt = now;
          _lastBefore = before;
          _lastAfter = after;
          return null;
        }
      }
      _resetTaps();
    }

    // 场景 D：一次性批量写入末尾 3 个连续空格（如测试 enterText / 极速连打合并回调）
    if (before.length > _lastBefore.length &&
        _trailingThreeSpaces.hasMatch(before)) {
      final cleanedBefore = before.replaceFirst(_trailingThreeSpaces, '');
      if ((cleanedBefore + after).trim().isNotEmpty) {
        _resetTaps();
        _lastBefore = cleanedBefore;
        _lastAfter = after;
        return TripleSpaceMatch(
          cleanedText: cleanedBefore + after,
          cursorOffset: cleanedBefore.length,
        );
      }
    }

    // 场景 E：第 1 次空格（必须在已有非空正文后再按空格，避免空白页误计数）
    if (after == _lastAfter &&
        before.length == _lastBefore.length + 1 &&
        before.startsWith(_lastBefore) &&
        _isSingleSpace(before.substring(_lastBefore.length)) &&
        (_lastBefore + _lastAfter).trim().isNotEmpty) {
      _baseBefore = _lastBefore;
      _baseAfter = _lastAfter;
      _spaceCount = 1;
      _lastTapAt = now;
      _lastBefore = before;
      _lastAfter = after;
      return null;
    }

    _lastBefore = before;
    _lastAfter = after;
    return null;
  }

  void _resetTaps() {
    _spaceCount = 0;
    _baseBefore = '';
    _baseAfter = '';
    _lastTapAt = null;
    _pendingShortcutDelete = false;
    _pendingDeleteAt = null;
  }

  static (String, String) _splitAtCursor(TextEditingValue value) {
    final text = value.text;
    final sel = value.selection;
    final offset = sel.isCollapsed && sel.baseOffset >= 0 && sel.baseOffset <= text.length
        ? sel.baseOffset
        : text.length;
    return (text.substring(0, offset), text.substring(offset));
  }

  static bool _isSingleSpace(String s) =>
      s == ' ' || s == '\u3000' || s == '\u00A0';

  static bool _isPeriodShortcutSuffix(String s) =>
      s == '。' ||
      s == '。 ' ||
      s == '。\u3000' ||
      s == '。\u00A0' ||
      s == '.' ||
      s == '. ' ||
      s == '.\u3000' ||
      s == '.\u00A0';
}
