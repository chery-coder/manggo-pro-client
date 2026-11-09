/* 内容脚本装配：划词 / 快捷键 / 右键 / 三连空格 → 后台翻译 → 卡片展示。
 * 所有网络请求都在后台完成，content script 只负责 DOM 与消息。 */
(function (root) {
  'use strict';

  var C = root.ManggoConstants;
  var API = root.ManggoAPI;
  var Settings = root.ManggoSettings;
  var Card = root.ManggoCard;
  var TripleSpace = root.ManggoTripleSpace;
  var HOST_ID = 'manggo-pro-extension-root';

  var settings = Object.assign({}, C.DEFAULTS);
  var lastSelection = { text: '', rect: null };
  var busy = false;

  function refreshSettings(next) {
    settings = next || settings;
    Card.setTheme(settings);
  }

  Settings.load().then(refreshSettings).catch(function () {});
  try {
    var store = API.raw().storage;
    if (store && store.onChanged) {
      store.onChanged.addListener(function (changes, area) {
        if (area !== 'local') return;
        Settings.load().then(refreshSettings).catch(function () {});
      });
    }
  } catch (e) {}

  function isDisabledHere() {
    return !settings.enabled || Settings.isSiteDisabled(root.location.href, settings);
  }

  function insideEditable(node) {
    var el = node && node.nodeType === 3 ? node.parentElement : node;
    while (el && el !== root.document.body) {
      if (!el.tagName) return false;
      var tag = el.tagName.toUpperCase();
      if (tag === 'INPUT' || tag === 'TEXTAREA' || el.isContentEditable) return true;
      el = el.parentElement;
    }
    return false;
  }

  function selectionData() {
    var text = '';
    var rect = null;
    try {
      var active = root.document.activeElement;
      if (active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA')
          && typeof active.selectionStart === 'number' && active.selectionEnd > active.selectionStart) {
        text = active.value.slice(active.selectionStart, active.selectionEnd);
        rect = active.getBoundingClientRect();
      } else {
        var selection = root.getSelection();
        if (selection && selection.rangeCount > 0) {
          text = selection.toString();
          if (selection.getRangeAt(0).getBoundingClientRect) {
            rect = selection.getRangeAt(0).getBoundingClientRect();
          }
        }
      }
    } catch (e) { return null; }
    text = String(text || '').trim();
    if (!text) return null;
    var limit = Number(settings.maxTextChars) || C.MAX_TEXT_CHARS;
    if (text.length > limit) text = text.slice(0, limit);
    var selection = root.getSelection && root.getSelection();
    var anchor = (selection && selection.anchorNode) || root.document.activeElement;
    return { text: text, rect: rect, editable: insideEditable(anchor) };
  }

  function translate(text, rect, sourceType, action) {
    if (isDisabledHere()) return;
    if (!text) { Card.toast('没有可翻译的文本', 'info'); return; }
    if (busy) return;
    busy = true;
    Card.show(rect, text, settings);
    API.send({
      type: C.MSG.TRANSLATE,
      request: {
        text: text,
        targetLang: settings.targetLang || 'auto',
        action: action || 'translate',
        sourceType: sourceType || 'browser_selection'
      }
    }).then(function (result) {
      Card.setResult(result);
      if (result && result.ok && result.text && settings.saveHistoryWithBridge !== false) {
        API.send({
          type: C.MSG.HISTORY,
          payload: {
            sourceText: text, targetText: result.text,
            sourceLang: result.sourceLang || 'auto', targetLang: result.targetLang || '',
            sourceType: sourceType || 'browser_selection'
          }
        }).catch(function () {});
      }
    }).catch(function (error) {
      Card.setError('无法连接插件后台：' + String(error));
    }).then(function () { busy = false; });
  }

  // ---- 划词触发 -----------------------------------------------------------
  root.document.addEventListener('mouseup', function (event) {
    if (isDisabledHere()) return;
    // 卡片自身的操作不触发新一轮划词
    if (event.composedPath && event.composedPath().indexOf(root.document.getElementById(HOST_ID)) >= 0) return;
    setTimeout(function () {
      var data = selectionData();
      if (!data) { Card.hideBubble(); return; }
      lastSelection = data;
      if (settings.triggerMode === 'auto') {
        translate(data.text, data.rect, 'browser_selection', 'translate');
      } else if (settings.triggerMode === 'icon' && !data.editable) {
        Card.setTheme(settings);
        Card.showBubble(data.rect);
      } else {
        Card.hideBubble();
      }
    }, 20);
  }, false);

  root.document.addEventListener('mousedown', function (event) {
    var host = root.document.getElementById(HOST_ID);
    var path = event.composedPath ? event.composedPath() : [];
    if (host && path.indexOf(host) >= 0) return;
    Card.hide();
    Card.hideBubble();
  }, true);

  root.document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') { Card.hide(); Card.hideBubble(); }
  }, true);

  // ---- 后台指令 -----------------------------------------------------------
  API.onMessage(function (message, sender, sendResponse) {
    if (message && message.type === C.MSG.SHOW_TOAST) {
      Card.toast(message.text || '', message.kind || 'info');
    } else if (message && (message.type === C.MSG.HOTKEY_TRANSLATE
      || message.type === C.MSG.CONTEXT_TRANSLATE)) {
      if (isDisabledHere()) {
        Card.toast('Manggo Pro 在当前站点已暂停', 'info');
      } else {
        var data = selectionData() || lastSelection;
        var sourceType = message.type === C.MSG.CONTEXT_TRANSLATE
          ? 'browser_context_menu' : 'browser_selection';
        var text = (message.text || '').trim() || (data && data.text) || '';
        translate(text, data && data.rect, sourceType, 'translate');
      }
    }
    // 后台 tabs.sendMessage 在等 Promise，必须显式回一次，否则 Chromium 会报
    // 「message port closed before a response was received」。
    if (typeof sendResponse === 'function') sendResponse({ ok: true });
    return false;
  });

  // ---- 卡片交互 -----------------------------------------------------------
  function copyText(text) {
    if (!text) return;
    if (root.navigator.clipboard && root.navigator.clipboard.writeText) {
      root.navigator.clipboard.writeText(text).then(function () {
        Card.toast('译文已复制', 'success');
      }).catch(function () { Card.toast('复制失败，请手动选中译文', 'error'); });
    } else {
      Card.toast('当前页面不允许复制，请手动选中译文', 'error');
    }
  }

  var SPEECH_LANGS = {
    'zh-CN': 'zh-CN', 'en': 'en-US', 'ja': 'ja-JP', 'ko': 'ko-KR',
    'fr': 'fr-FR', 'de': 'de-DE', 'es': 'es-ES', 'ru': 'ru-RU'
  };

  function speakText(result) {
    if (!result || !result.text) return;
    API.send({ type: C.MSG.SPEAK, text: result.text, lang: result.targetLang || '' })
      .then(function (response) {
        if (!response || !response.useBrowser) return;
        if (!root.speechSynthesis || !root.SpeechSynthesisUtterance) {
          Card.toast('当前浏览器不支持语音朗读', 'error');
          return;
        }
        root.speechSynthesis.cancel();
        var utterance = new root.SpeechSynthesisUtterance(result.text);
        utterance.lang = SPEECH_LANGS[response.lang || result.targetLang] || 'en-US';
        utterance.rate = 1;
        root.speechSynthesis.speak(utterance);
      }).catch(function () { Card.toast('朗读失败', 'error'); });
  }

  function saveWord(result) {
    if (!result || !result.text) return;
    API.send({
      type: C.MSG.WORD,
      payload: {
        sourceText: result.sourceText || '', targetText: result.text,
        sourceLang: result.sourceLang || 'auto', targetLang: result.targetLang || '',
        sourceType: 'browser_selection'
      }
    }).then(function (response) {
      Card.toast(response && response.ok ? '已加入生词本' : '收藏失败', response && response.ok ? 'success' : 'error');
    }).catch(function () { Card.toast('收藏失败', 'error'); });
  }

  Card.bind({
    onCopy: function (result) { copyText(result && result.text); },
    onSpeak: function (result) { speakText(result); },
    onSave: function (result) { saveWord(result); },
    onClose: function () { Card.hideBubble(); },
    onBubble: function (rect) {
      var data = selectionData() || lastSelection;
      translate((data && data.text) || '', rect || (data && data.rect), 'browser_selection', 'translate');
    }
  });

  // ---- 三连空格就地转译 ---------------------------------------------------
  TripleSpace.bind({
    enabled: function () {
      return settings.enabled && settings.tripleSpaceEnabled
        && !Settings.isSiteDisabled(root.location.href, settings);
    },
    interval: function () { return settings.tripleSpaceInterval || 750; },
    translate: function (text, action) {
      return API.send({
        type: C.MSG.TRANSLATE,
        request: { text: text, targetLang: settings.targetLang || 'auto',
          action: action || 'inplace', sourceType: 'browser_triple_space' }
      }).then(function (result) {
        if (result && result.ok && result.text) {
          API.send({
            type: C.MSG.HISTORY,
            payload: { sourceText: text, targetText: result.text,
              sourceLang: result.sourceLang || 'auto', targetLang: result.targetLang || '',
              sourceType: 'browser_triple_space' }
          }).catch(function () {});
        }
        return result;
      });
    },
    toast: function (text, kind, duration) { Card.toast(text, kind, duration); }
  });
  TripleSpace.start();

  root.ManggoContent = { translate: translate, settings: function () { return settings; } };
})(typeof globalThis !== 'undefined' ? globalThis : window);
