/* 设置页：改动即存（change / blur），无需额外「保存」按钮。 */
(function (root) {
  'use strict';

  var C = root.ManggoConstants;
  var API = root.ManggoAPI;
  var Settings = root.ManggoSettings;
  var doc = root.document;
  var settings = Object.assign({}, C.DEFAULTS);

  var BOOL_FIELDS = ['enabled', 'tripleSpaceEnabled'];
  var NUMBER_FIELDS = ['tripleSpaceInterval', 'bridgePort'];
  var TEXT_FIELDS = ['triggerMode', 'theme', 'engine', 'targetLang', 'style',
    'llmApiUrl', 'llmApiKey', 'llmModel', 'bridgeToken'];

  function $(id) { return doc.getElementById(id); }

  function applyTheme() {
    var value = settings.theme;
    if (value === 'auto') {
      value = root.matchMedia && root.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    }
    doc.body.setAttribute('data-theme', value);
  }

  function saveStatus(text, kind) {
    var el = $('save-status');
    el.textContent = text || '';
    el.className = 'mp-status' + (kind ? ' ' + kind : '');
    if (text) {
      setTimeout(function () {
        if (el.textContent === text) el.textContent = '';
      }, 2600);
    }
  }

  function testStatus(text, kind) {
    var el = $('test-status');
    el.textContent = text || '';
    el.className = 'mp-status' + (kind ? ' ' + kind : '');
  }

  function bridgeStatus(text, kind, online) {
    var el = $('bridge-status');
    el.textContent = text || '';
    el.className = 'mp-status' + (kind ? ' ' + kind : '');
    var badge = $('bridge-badge');
    badge.className = 'mp-badge' + (online === true ? ' on' : online === false ? ' off' : '');
    badge.innerHTML = '<span class="mp-dot"></span>' + (online === true ? '已连接' : online === false ? '未连接' : '未检测');
  }

  function fillSelects() {
    var lang = $('targetLang');
    C.LANGUAGES.forEach(function (item) {
      var option = doc.createElement('option');
      option.value = item.code;
      option.textContent = item.label;
      lang.appendChild(option);
    });
    var style = $('style');
    C.STYLES.forEach(function (item) {
      var option = doc.createElement('option');
      option.value = item.code;
      option.textContent = item.label;
      style.appendChild(option);
    });
  }

  function render() {
    BOOL_FIELDS.forEach(function (key) { $(key).checked = !!settings[key]; });
    NUMBER_FIELDS.forEach(function (key) { $(key).value = settings[key]; });
    TEXT_FIELDS.forEach(function (key) { $(key).value = settings[key] == null ? '' : settings[key]; });
    $('disabledSites').value = (settings.disabledSites || []).join('\n');
    applyTheme();
  }

  function save(patch) {
    return API.send({ type: C.MSG.SET_SETTINGS, patch: patch })
      .then(function (response) {
        if (!response || !response.ok) throw new Error((response && response.error) || '保存失败');
        settings = response.settings;
        applyTheme();
        saveStatus('设置已保存', 'ok');
        return settings;
      }).catch(function (error) { saveStatus('保存失败：' + String(error), 'err'); });
  }

  function originOf(url) {
    try { return new URL(url).origin + '/*'; } catch (e) { return ''; }
  }

  function bind() {
    BOOL_FIELDS.forEach(function (key) {
      $(key).addEventListener('change', function () { var p = {}; p[key] = $(key).checked; save(p); });
    });
    NUMBER_FIELDS.forEach(function (key) {
      $(key).addEventListener('change', function () { var p = {}; p[key] = $(key).value; save(p); });
    });
    TEXT_FIELDS.forEach(function (key) {
      $(key).addEventListener('change', function () {
        var p = {}; p[key] = $(key).value; save(p);
      });
      if (key === 'llmApiUrl' || key === 'llmApiKey' || key === 'llmModel' || key === 'bridgeToken') {
        $(key).addEventListener('blur', function () { var p = {}; p[key] = $(key).value; save(p); });
      }
    });
    $('disabledSites').addEventListener('blur', function () {
      save({ disabledSites: $('disabledSites').value.split(/[\r\n,]+/) });
    });

    $('test').addEventListener('click', function () {
      testStatus('正在测试…');
      API.send({ type: C.MSG.TEST_CONNECTION, channel: $('test-channel').value })
        .then(function (response) {
          testStatus((response && response.message) || '无响应', response && response.ok ? 'ok' : 'err');
        }).catch(function (error) { testStatus('测试失败：' + String(error), 'err'); });
    });

    $('grant').addEventListener('click', function () {
      var origin = originOf($('llmApiUrl').value.trim());
      if (!origin) { $('grant-status').textContent = '请先填写合法的 API 地址'; return; }
      API.send({ type: C.MSG.REQUEST_ORIGIN, origin: origin }).then(function (response) {
        $('grant-status').textContent = response && response.ok ? '已授权 ' + origin : '授权未通过（可仍被浏览器拦截）';
      });
    });

    $('check-bridge').addEventListener('click', function () {
      bridgeStatus('正在检测…', '', null);
      API.send({ type: C.MSG.BRIDGE_STATUS, force: true }).then(function (response) {
        if (response && response.online) {
          var info = response.info || {};
          bridgeStatus('已连接 Manggo Pro v' + (info.version || '?') + ' · 端口 ' + response.port
            + ' · 通道 ' + (info.engine || '?'), 'ok', true);
        } else {
          bridgeStatus('未检测到桌面端；插件会自动改用直连通道。', 'err', false);
        }
        $('version').textContent = 'v' + ((response && response.version) || '');
      }).catch(function (error) { bridgeStatus('检测失败：' + String(error), 'err', false); });
    });
  }

  fillSelects();
  Settings.load().then(function (loaded) {
    settings = loaded;
    render();
    bind();
    API.send({ type: C.MSG.PING }).then(function (response) {
      $('version').textContent = 'v' + ((response && response.version) || '');
    });
    $('check-bridge').click();
  });
})(typeof globalThis !== 'undefined' ? globalThis : window);
