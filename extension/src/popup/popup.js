/* 工具栏弹窗：总开关、桌面端连接状态、快速翻译。 */
(function (root) {
  'use strict';

  var C = root.ManggoConstants;
  var API = root.ManggoAPI;
  var Settings = root.ManggoSettings;
  var doc = root.document;
  var settings = Object.assign({}, C.DEFAULTS);
  var translated = '';

  function $(id) { return doc.getElementById(id); }

  function theme() {
    var value = settings.theme;
    if (value === 'auto') {
      value = root.matchMedia && root.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    }
    doc.body.setAttribute('data-theme', value);
  }

  function status(text, kind) {
    var el = $('status');
    el.textContent = text || '';
    el.className = 'mp-status' + (kind ? ' ' + kind : '');
  }

  function fillLanguages() {
    var select = $('target');
    select.innerHTML = '';
    C.LANGUAGES.forEach(function (item) {
      var option = doc.createElement('option');
      option.value = item.code;
      option.textContent = item.label;
      select.appendChild(option);
    });
    select.value = settings.targetLang || 'auto';
  }

  function renderBridge(state) {
    var badge = $('bridge-badge');
    if (state.online) {
      var info = state.info || {};
      badge.className = 'mp-badge on';
      badge.innerHTML = '<span class="mp-dot"></span>桌面端已连接 · ' + (info.engine || 'free');
    } else {
      badge.className = 'mp-badge off';
      badge.innerHTML = '<span class="mp-dot"></span>桌面端未运行 · 直连通道';
    }
  }

  function checkBridge(force) {
    renderBridge({ online: false });
    $('bridge-badge').innerHTML = '<span class="mp-dot"></span>正在检测…';
    return API.send({ type: C.MSG.BRIDGE_STATUS, force: !!force })
      .then(function (response) {
        renderBridge(response || { online: false });
        $('version').textContent = 'v' + ((response && response.version) || '');
        return response;
      }).catch(function (error) {
        renderBridge({ online: false });
        status('状态检测失败：' + String(error), 'err');
      });
  }

  function doTranslate() {
    var text = $('source').value.trim();
    if (!text) { status('请先输入要翻译的文字', 'err'); return; }
    $('translate').disabled = true;
    $('result').className = 'mp-grow pp-result';
    $('result').textContent = '正在翻译…';
    status('');
    API.send({
      type: C.MSG.TRANSLATE,
      request: { text: text, targetLang: $('target').value, action: 'translate', sourceType: 'browser_popup' }
    }).then(function (response) {
      if (!response || !response.ok) {
        $('result').className = 'mp-grow pp-result is-error';
        $('result').textContent = (response && response.error) || '翻译失败';
        status('', 'err');
        return;
      }
      translated = response.text;
      $('result').className = 'mp-grow pp-result has-text';
      $('result').textContent = response.text;
      $('copy').disabled = false;
      var label = { bridge: '桌面端', llm: '大模型', free: '免费通道' }[response.channel] || response.channel;
      status('通道：' + label + (response.fromCache ? ' · 来自缓存' : ''), 'ok');
    }).catch(function (error) {
      $('result').className = 'mp-grow pp-result is-error';
      $('result').textContent = String(error);
    }).then(function () { $('translate').disabled = false; });
  }

  function bind() {
    $('enabled').addEventListener('change', function () {
      API.send({ type: C.MSG.SET_SETTINGS, patch: { enabled: $('enabled').checked } })
        .then(function (response) {
          settings = response.settings;
          status(settings.enabled ? '插件已启用' : '插件已暂停（划词与三连空格都不生效）', 'ok');
        });
    });
    $('translate').addEventListener('click', doTranslate);
    $('source').addEventListener('keydown', function (event) {
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') doTranslate();
    });
    $('target').addEventListener('change', function () {
      API.send({ type: C.MSG.SET_SETTINGS, patch: { targetLang: $('target').value } });
    });
    $('copy').addEventListener('click', function () {
      if (!translated) return;
      if (root.navigator.clipboard) {
        root.navigator.clipboard.writeText(translated).then(function () { status('译文已复制', 'ok'); });
      }
    });
    $('recheck').addEventListener('click', function () {
      checkBridge(true).then(function (response) {
        status(response && response.online ? '桌面端已连通' : '未检测到桌面端，将使用插件直连通道',
          response && response.online ? 'ok' : '');
      });
    });
    $('options').addEventListener('click', function () { API.openOptions(); });
  }

  Settings.load().then(function (loaded) {
    settings = loaded;
    theme();
    fillLanguages();
    $('enabled').checked = settings.enabled;
    bind();
    checkBridge(false);
  });
})(typeof globalThis !== 'undefined' ? globalThis : window);
