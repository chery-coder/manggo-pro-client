/* 页面内悬浮结果卡片：Shadow DOM 完全隔离页面 CSS / JS。
 * 设计令牌与桌面端 ui/theme.py 一致：芒果绿 #2ECC71 / 芒果橙 #EA580C。 */
(function (root) {
  'use strict';

  var C = root.ManggoConstants;
  var HOST_ID = 'manggo-pro-extension-root';
  var host = null;
  var shadow = null;
  var els = {};
  var handlers = {};
  var current = null;
  var currentRect = null;
  var hideTimer = null;

  var CSS = [
    ':host { all: initial; }',
    '* { box-sizing: border-box; }',
    '.mp-root { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;',
    '  color: #232120; --mp-primary:#2ECC71; --mp-primary-press:#27AE60; --mp-accent:#EA580C;',
    '  --mp-ink:#232120; --mp-secondary:#8A857C; --mp-border:#ECECEE;',
    '  --mp-surface:#FFFFFF; --mp-muted:#F7F7F8; --mp-soft:#EAFBF0; }',
    '.mp-root[data-theme="dark"] { color:#F2F2F3; --mp-ink:#F2F2F3; --mp-secondary:#9B978F;',
    '  --mp-border:#3A3A3D; --mp-surface:#242427; --mp-muted:#2E2E32; --mp-soft:#1D3B2A; }',
    '.mp-card { width: 356px; max-width: calc(100vw - 16px); max-height: 320px;',
    '  display:flex; flex-direction:column; background:var(--mp-surface);',
    '  border:1px solid var(--mp-border); border-radius:16px;',
    '  box-shadow:0 12px 36px rgba(20,20,22,.18), 0 2px 8px rgba(20,20,22,.08);',
    '  overflow:hidden; pointer-events:auto; animation:mp-in .16s ease-out; }',
    '@keyframes mp-in { from { opacity:0; transform:translateY(6px); } to { opacity:1; transform:none; } }',
    '.mp-head { display:flex; align-items:center; gap:8px; padding:11px 14px 8px; }',
    '.mp-dot { width:8px; height:8px; border-radius:50%; background:var(--mp-primary); flex:none; }',
    '.mp-title { font-size:12px; font-weight:600; letter-spacing:.2px; color:var(--mp-ink); }',
    '.mp-badge { margin-left:auto; font-size:11px; padding:2px 8px; border-radius:999px;',
    '  background:var(--mp-soft); color:var(--mp-primary-press); white-space:nowrap; }',
    '.mp-badge[data-kind="llm"] { background:rgba(234,88,12,.10); color:var(--mp-accent); }',
    '.mp-badge[data-kind="free"] { background:var(--mp-muted); color:var(--mp-secondary); }',
    '.mp-body { padding:0 14px 10px; overflow:auto; }',
    '.mp-source { font-size:12px; line-height:1.55; color:var(--mp-secondary);',
    '  padding:8px 10px; background:var(--mp-muted); border-radius:8px; margin-bottom:10px;',
    '  display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden;',
    '  overflow-wrap:anywhere; white-space:pre-wrap; }',
    '.mp-result { font-size:14px; line-height:1.65; color:var(--mp-ink);',
    '  overflow-wrap:anywhere; white-space:pre-wrap; }',
    '.mp-result.mp-error { color:var(--mp-accent); font-size:13px; }',
    '.mp-result.mp-loading { color:var(--mp-secondary); }',
    '.mp-foot { display:flex; align-items:center; gap:6px; padding:9px 12px;',
    '  border-top:1px solid var(--mp-border); background:var(--mp-surface); }',
    '.mp-btn { appearance:none; border:1px solid var(--mp-border); background:var(--mp-surface);',
    '  color:var(--mp-ink); font-size:12px; padding:5px 10px; border-radius:8px;',
    '  cursor:pointer; font-family:inherit; line-height:1.4; white-space:nowrap; }',
    '.mp-btn:hover { border-color:var(--mp-primary); color:var(--mp-primary-press); }',
    '.mp-btn:active { background:var(--mp-soft); }',
    '.mp-btn:disabled { opacity:.45; cursor:default; }',
    '.mp-btn.mp-primary { background:var(--mp-primary); border-color:var(--mp-primary); color:#fff; }',
    '.mp-btn.mp-primary:hover { background:var(--mp-primary-press); color:#fff; }',
    '.mp-spacer { flex:1; }',
    '.mp-toast { position:fixed; left:50%; bottom:36px; transform:translateX(-50%);',
    '  background:#232120; color:#fff; font-size:12px; padding:9px 16px;',
    '  border-radius:999px; box-shadow:0 6px 20px rgba(0,0,0,.24);',
    '  pointer-events:none; max-width:min(420px, 90vw); text-align:center; z-index:2147483647; }',
    '.mp-toast[data-kind="error"] { background:var(--mp-accent); }',
    '.mp-toast[data-kind="success"] { background:var(--mp-primary-press); }',
    '.mp-bubble { position:fixed; width:30px; height:30px; border:none; border-radius:50%;',
    '  background:var(--mp-primary); color:#fff; font-size:14px; font-weight:700;',
    '  font-family:inherit; line-height:30px; text-align:center; cursor:pointer;',
    '  box-shadow:0 4px 14px rgba(46,204,113,.44); pointer-events:auto;',
    '  transition:transform .12s ease; z-index:2147483647; }',
    '.mp-bubble:hover { transform:scale(1.08); background:var(--mp-primary-press); }',
    '.mp-hidden { display:none !important; }'
  ].join('\n');

  function themeOf(settings) {
    if (settings && settings.theme === 'dark') return 'dark';
    if (settings && settings.theme === 'light') return 'light';
    try {
      return root.matchMedia && root.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    } catch (e) { return 'light'; }
  }

  function ensure() {
    if (host && host.isConnected) return;
    host = root.document.getElementById(HOST_ID);
    if (host) host.remove();
    host = root.document.createElement('div');
    host.id = HOST_ID;
    host.style.cssText = 'position:fixed;display:block;left:0;top:0;z-index:2147483647;pointer-events:none;';
    (root.document.documentElement || root.document.body).appendChild(host);
    shadow = host.attachShadow({ mode: 'closed' });
    var style = root.document.createElement('style');
    style.textContent = CSS;
    shadow.appendChild(style);

    var wrap = root.document.createElement('div');
    wrap.className = 'mp-root';
    wrap.innerHTML = [
      '<div class="mp-card mp-hidden" part="card">',
      '  <div class="mp-head">',
      '    <span class="mp-dot"></span><span class="mp-title">Manggo Pro 翻译</span>',
      '    <span class="mp-badge mp-hidden" data-kind="bridge"></span>',
      '  </div>',
      '  <div class="mp-body">',
      '    <div class="mp-source mp-hidden"></div>',
      '    <div class="mp-result"></div>',
      '  </div>',
      '  <div class="mp-foot">',
      '    <button class="mp-btn mp-primary" data-act="copy">复制译文</button>',
      '    <button class="mp-btn" data-act="speak">朗读</button>',
      '    <button class="mp-btn" data-act="save">收藏</button>',
      '    <span class="mp-spacer"></span>',
      '    <button class="mp-btn" data-act="close">关闭</button>',
      '  </div>',
      '</div>',
      '<button class="mp-bubble mp-hidden" data-act="bubble" title="翻译选中文本">M</button>',
      '<div class="mp-toast mp-hidden"></div>'
    ].join('');
    shadow.appendChild(wrap);
    els = {
      wrap: wrap,
      card: wrap.querySelector('.mp-card'),
      badge: wrap.querySelector('.mp-badge'),
      source: wrap.querySelector('.mp-source'),
      result: wrap.querySelector('.mp-result'),
      copy: wrap.querySelector('[data-act="copy"]'),
      speak: wrap.querySelector('[data-act="speak"]'),
      save: wrap.querySelector('[data-act="save"]'),
      close: wrap.querySelector('[data-act="close"]'),
      bubble: wrap.querySelector('.mp-bubble'),
      toast: wrap.querySelector('.mp-toast')
    };
    els.bubble.addEventListener('mousedown', function (event) {
      // 不阻止默认行为的话，页面会先清掉选区，后面就取不到文本了。
      event.preventDefault();
      event.stopPropagation();
    });
    els.bubble.addEventListener('click', function (event) {
      event.stopPropagation();
      var rect = currentRect;
      hideBubble();
      if (handlers.onBubble) handlers.onBubble(rect);
    });
    els.card.addEventListener('click', function (event) {
      var target = event.target && event.target.closest ? event.target.closest('[data-act]') : null;
      if (!target) return;
      var act = target.getAttribute('data-act');
      if (act === 'close') { hide(); if (handlers.onClose) handlers.onClose(); return; }
      if (handlers['on' + act.charAt(0).toUpperCase() + act.slice(1)]) {
        handlers['on' + act.charAt(0).toUpperCase() + act.slice(1)](current);
      }
    });
    // 阻止页面捕获卡片内的按键（避免页面快捷键把卡片关掉 / 输入到页面）
    ['mousedown', 'mouseup', 'keydown', 'keyup', 'dblclick', 'contextmenu'].forEach(function (type) {
      els.card.addEventListener(type, function (event) { event.stopPropagation(); });
    });
  }

  function setTheme(settings) {
    ensure();
    els.wrap.setAttribute('data-theme', themeOf(settings));
  }

  function place(rect) {
    ensure();
    var width = els.card.offsetWidth || 356;
    var height = els.card.offsetHeight || 220;
    var vw = root.innerWidth || 1280;
    var vh = root.innerHeight || 800;
    if (rect) currentRect = rect;
    var r = rect || currentRect || { left: vw / 2 - 100, right: vw / 2 + 100, top: vh / 2, bottom: vh / 2 + 20 };
    var left = (r.left + r.right) / 2 - width / 2;
    var top = r.bottom + 12;
    if (top + height > vh - 8) top = r.top - height - 12;
    left = Math.max(8, Math.min(left, vw - width - 8));
    top = Math.max(8, Math.min(top, vh - height - 8));
    host.style.left = Math.round(left) + 'px';
    host.style.top = Math.round(top) + 'px';
  }

  function setText(node, text) {
    node.textContent = String(text == null ? '' : text);
  }

  function hideBubble() {
    if (els.bubble) els.bubble.classList.add('mp-hidden');
  }

  function showBubble(rect) {
    ensure();
    if (!rect) return;
    var vw = root.innerWidth || 1280;
    var vh = root.innerHeight || 800;
    var left = Math.min(rect.right + 8, vw - 38);
    var top = Math.max(8, Math.min(rect.top - 4, vh - 38));
    els.bubble.style.left = Math.round(left) + 'px';
    els.bubble.style.top = Math.round(top) + 'px';
    els.bubble.classList.remove('mp-hidden');
  }

  function show(rect, sourceText, settings) {
    ensure();
    setTheme(settings);
    clearTimeout(hideTimer);
    hideBubble();
    els.card.classList.remove('mp-hidden');
    els.source.classList.toggle('mp-hidden', !sourceText);
    setText(els.source, sourceText || '');
    els.result.className = 'mp-result mp-loading';
    setText(els.result, '正在翻译…');
    els.badge.classList.add('mp-hidden');
    els.copy.disabled = true;
    els.speak.disabled = true;
    els.save.disabled = true;
    current = { sourceText: sourceText || '', text: '' };
    place(rect);
  }

  function setResult(result) {
    ensure();
    if (!result || !result.ok) {
      setError((result && result.error) || '翻译失败');
      return;
    }
    var text = result.text || '';
    els.result.className = 'mp-result';
    setText(els.result, text);
    var label = { bridge: '桌面端', llm: '大模型', free: '免费通道' }[result.channel] || result.channel || '翻译';
    if (result.fromCache) label += ' · 缓存';
    els.badge.setAttribute('data-kind', result.channel || 'bridge');
    setText(els.badge, label);
    els.badge.classList.remove('mp-hidden');
    els.copy.disabled = !text;
    els.speak.disabled = !text;
    els.save.disabled = !text;
    current = Object.assign({}, current, result);
    place();
  }

  function setError(message) {
    ensure();
    els.result.className = 'mp-result mp-error';
    setText(els.result, String(message || '翻译失败'));
    els.badge.classList.add('mp-hidden');
    els.copy.disabled = true;
    els.speak.disabled = true;
    els.save.disabled = true;
    current = Object.assign({}, current, { ok: false, text: '', error: String(message || '') });
    place();
  }

  function hide() {
    if (!els.card) return;
    els.card.classList.add('mp-hidden');
  }

  function toast(text, kind, duration) {
    ensure();
    clearTimeout(hideTimer);
    setText(els.toast, text);
    els.toast.setAttribute('data-kind', kind || 'info');
    els.toast.classList.remove('mp-hidden');
    hideTimer = setTimeout(function () {
      els.toast.classList.add('mp-hidden');
    }, duration || 2200);
  }

  function isVisible() {
    return !!(els.card && !els.card.classList.contains('mp-hidden'));
  }

  function bind(callbacks) { handlers = callbacks || {}; }

  function selectionRect() {
    try {
      var selection = root.getSelection();
      if (!selection || selection.rangeCount === 0) return null;
      var rect = selection.getRangeAt(0).getBoundingClientRect();
      if (!rect || (!rect.width && !rect.height)) return null;
      return rect;
    } catch (e) { return null; }
  }

  root.ManggoCard = {
    show: show, setResult: setResult, setError: setError, hide: hide,
    showBubble: showBubble, hideBubble: hideBubble,
    toast: toast, bind: bind, isVisible: isVisible, setTheme: setTheme,
    selectionRect: selectionRect, ensure: ensure
  };
})(typeof globalThis !== 'undefined' ? globalThis : window);
