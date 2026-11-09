/* 输入框就地转译：连按三次空格 → 中文就地变英文（与桌面端招牌功能一致）。
 * 只处理 input / textarea / contenteditable；译前二次校验文本未变化，
 * 失败绝不改动原文，避免把用户的输入吞掉。 */
(function (root) {
  'use strict';

  var doc = root.document;
  var taps = [];
  var pending = false;
  var hooks = { enabled: function () { return false; }, interval: function () { return 750; },
    translate: function () { return Promise.resolve({ ok: false, error: '未接线' }); },
    toast: function () {} };

  function isSpaceKey(event) {
    return event.key === ' ' || event.key === 'Spacebar' || event.code === 'Space';
  }

  function isModifier(event) {
    return ['Shift', 'Control', 'Alt', 'Meta', 'CapsLock', 'Tab'].indexOf(event.key) >= 0;
  }

  function editableOf(target) {
    if (!target || !target.tagName) return null;
    var tag = target.tagName.toUpperCase();
    if (tag === 'TEXTAREA') return { type: 'field', el: target };
    if (tag === 'INPUT') {
      var kind = (target.type || 'text').toLowerCase();
      if (['text', 'search', 'email', 'url', 'tel', 'number'].indexOf(kind) < 0) return null;
      return { type: 'field', el: target };
    }
    if (target.isContentEditable) return { type: 'editable', el: target };
    var parent = target.parentElement;
    while (parent && parent !== doc.body) {
      if (parent.isContentEditable) return { type: 'editable', el: parent };
      parent = parent.parentElement;
    }
    return null;
  }

  function boundaryIndex(text) {
    var candidates = [
      text.lastIndexOf('\n'), text.lastIndexOf('\r'),
      text.lastIndexOf('。'), text.lastIndexOf('！'), text.lastIndexOf('？'),
      text.lastIndexOf(';'), text.lastIndexOf('；'),
      text.lastIndexOf('. '), text.lastIndexOf('! '), text.lastIndexOf('? ')
    ];
    var best = -1;
    candidates.forEach(function (value) { if (value > best) best = value; });
    // '. ' 之类的分隔符本身要保留在已输入部分里
    return best < 0 ? 0 : best + (best >= 0 && (text.charAt(best) === '.' || text.charAt(best) === '!' || text.charAt(best) === '?') ? 2 : 1);
  }

  function fieldSegment(el) {
    var end = typeof el.selectionStart === 'number' ? el.selectionStart : el.value.length;
    var before = el.value.slice(0, end);
    var start = boundaryIndex(before);
    return { start: start, end: end, text: before.slice(start), snapshot: el.value, cursor: end };
  }

  function editableSegment(el) {
    var selection = root.getSelection();
    if (!selection || selection.rangeCount === 0) return null;
    var range = selection.getRangeAt(0);
    var node = range.startContainer;
    if (!node || node.nodeType !== 3 || !el.contains(node)) return null;
    var before = node.textContent.slice(0, range.startOffset);
    var start = boundaryIndex(before);
    var probe = doc.createRange();
    probe.setStart(node, start);
    probe.setEnd(node, range.startOffset);
    return {
      node: node, start: start, end: range.startOffset, text: probe.toString(),
      snapshot: node.textContent, el: el, probe: probe
    };
  }

  function segmentOf(target) {
    var info = editableOf(target);
    if (!info) return null;
    var segment = info.type === 'field' ? fieldSegment(info.el) : editableSegment(info.el);
    if (!segment) return null;
    segment.type = info.type;
    return segment;
  }

  function dispatchInput(el, data) {
    try {
      el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: data || '' }));
    } catch (e) {
      el.dispatchEvent(new Event('input', { bubbles: true }));
    }
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function replaceField(segment, translated) {
    var el = segment.el;
    if (el.value !== segment.snapshot) return false; // 译前二次校验
    var value = el.value;
    var next = value.slice(0, segment.start) + translated + value.slice(segment.end);
    try {
      // 用原型上的原生 setter，绕开 React/Vue 对 value 的覆写，让框架能收到 input 事件。
      var proto = Object.getPrototypeOf(el);
      var descriptor = Object.getOwnPropertyDescriptor(proto, 'value');
      if (descriptor && descriptor.set) descriptor.set.call(el, next);
      else el.value = next;
    } catch (e) {
      el.value = next;
    }
    var cursor = segment.start + translated.length;
    try { el.setSelectionRange(cursor, cursor); } catch (e) {}
    dispatchInput(el, translated);
    return true;
  }

  function replaceEditable(segment, translated) {
    var node = segment.node;
    if (node.textContent !== segment.snapshot) return false;
    var range = doc.createRange();
    range.setStart(node, segment.start);
    range.setEnd(node, segment.end);
    if (range.toString() !== segment.text) return false;
    range.deleteContents();
    var inserted = doc.createTextNode(translated);
    range.insertNode(inserted);
    var selection = root.getSelection();
    var after = doc.createRange();
    after.setStart(inserted, inserted.length);
    after.collapse(true);
    try { selection.removeAllRanges(); selection.addRange(after); } catch (e) {}
    dispatchInput(segment.el, translated);
    return true;
  }

  function onKeyDown(event) {
    if (!hooks.enabled() || pending) return;
    if (isModifier(event)) return;
    if (!isSpaceKey(event)) { taps.length = 0; return; }
    var target = editableOf(event.target);
    if (!target) { taps.length = 0; return; }
    var stamp = Date.now();
    var interval = Number(hooks.interval()) || 750;
    taps = taps.filter(function (value) { return stamp - value < interval; });
    taps.push(stamp);
    if (taps.length < 3) return;
    taps.length = 0;
    // keyup / input 后 DOM 才有第三个空格，等一个宏任务再取值。
    var targetEl = event.target;
    setTimeout(function () { run(targetEl); }, 0);
  }

  function run(target) {
    if (pending || !hooks.enabled()) return;
    var segment = segmentOf(target);
    if (!segment) return;
    var raw = segment.text;
    if (!/ {3}$/.test(raw)) {
      hooks.toast('三连空格未生效：光标前不是三个连续空格', 'info');
      return;
    }
    var original = raw.replace(/ {3}$/, '').trim();
    if (!original) { return; }
    pending = true;
    hooks.toast('正在就地转译…', 'info', 1200);
    hooks.translate(original, 'inplace').then(function (result) {
      if (!result || !result.ok || !result.text) {
        hooks.toast((result && result.error) || '就地转译失败，原文未改动', 'error');
        return;
      }
      var replaced = segment.type === 'field'
        ? replaceField(segment, result.text)
        : replaceEditable(segment, result.text);
      if (!replaced) {
        hooks.toast('文本已变化，已取消就地替换', 'info');
        return;
      }
      hooks.toast('已就地转译', 'success', 1400);
    }).catch(function (error) {
      hooks.toast('就地转译失败：' + String(error), 'error');
    }).then(function () { pending = false; });
  }

  function bind(callbacks) {
    hooks = Object.assign(hooks, callbacks || {});
  }

  function start() {
    doc.addEventListener('keydown', onKeyDown, true);
  }

  root.ManggoTripleSpace = {
    bind: bind, start: start,
    // 以下纯函数供 Node 单测使用
    _boundaryIndex: boundaryIndex,
    _isSpaceKey: isSpaceKey
  };
})(typeof globalThis !== 'undefined' ? globalThis : window);
