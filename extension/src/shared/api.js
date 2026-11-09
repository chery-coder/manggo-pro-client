/* WebExtensions API 兼容层：Firefox 用 browser 命名空间 + Promise，
 * Chromium 用 chrome 命名空间 + callback。
 * 不引入 webextension-polyfill，零第三方依赖，MV3 service worker 也能直接用。 */
(function (root) {
  'use strict';

  function getAPI() {
    return (typeof root.browser !== 'undefined' && root.browser && root.browser.runtime)
      ? root.browser
      : root.chrome;
  }

  function promiseStyle() {
    return typeof root.browser !== 'undefined' && !!root.browser && !!root.browser.runtime;
  }

  function resolve(obj, dotted) {
    return dotted.split('.').reduce(function (current, key) {
      return current ? current[key] : undefined;
    }, obj);
  }

  function call(namespace, method, args) {
    var api = getAPI();
    // 支持 'storage.local' 这类两级命名空间（WebExtensions 的真实结构）。
    var obj = namespace ? resolve(api, namespace) : api;
    if (!obj || typeof obj[method] !== 'function') {
      return Promise.reject(new Error('API 不可用: ' + namespace + '.' + method));
    }
    if (promiseStyle()) {
      try {
        return Promise.resolve(obj[method].apply(obj, args || []));
      } catch (e) {
        return Promise.reject(e);
      }
    }
    return new Promise(function (resolve, reject) {
      try {
        obj[method].apply(obj, (args || []).concat([function (result) {
          var lastError = api.runtime && api.runtime.lastError;
          if (lastError) reject(new Error(lastError.message || String(lastError)));
          else resolve(result);
        }]));
      } catch (e) {
        reject(e);
      }
    });
  }

  var M = {
    raw: getAPI,
    call: call,
    isFirefox: promiseStyle,

    storageGet: function (defaults) { return call('storage.local', 'get', [defaults || null]); },
    storageSet: function (patch) { return call('storage.local', 'set', [patch]); },

    send: function (message) { return call('runtime', 'sendMessage', [message]); },
    sendToTab: function (tabId, message) { return call('tabs', 'sendMessage', [tabId, message]); },
    queryActiveTab: function () {
      return call('tabs', 'query', [{ active: true, currentWindow: true }])
        .then(function (tabs) { return (tabs && tabs[0]) || null; });
    },

    getURL: function (path) { return getAPI().runtime.getURL(path); },
    openOptions: function () {
      var api = getAPI();
      if (api.runtime && typeof api.runtime.openOptionsPage === 'function') {
        return call('runtime', 'openOptionsPage', []);
      }
      // 极老内核兜底
      return Promise.resolve(root.open(api.runtime.getURL('options/options.html')));
    },

    permissionsContains: function (origins) {
      return call('permissions', 'contains', [{ origins: origins }]).catch(function () { return false; });
    },
    permissionsRequest: function (origins) {
      return call('permissions', 'request', [{ origins: origins }]).catch(function () { return false; });
    },

    onMessage: function (handler) { getAPI().runtime.onMessage.addListener(handler); },
    onCommand: function (handler) {
      var api = getAPI();
      if (api.commands && api.commands.onCommand) api.commands.onCommand.addListener(handler);
    },
    onInstalled: function (handler) {
      var api = getAPI();
      if (api.runtime.onInstalled) api.runtime.onInstalled.addListener(handler);
    },
    onContextMenuClicked: function (handler) {
      var api = getAPI();
      if (api.contextMenus && api.contextMenus.onClicked) api.contextMenus.onClicked.addListener(handler);
    },

    supports: function (path) {
      var api = getAPI();
      var parts = path.split('.');
      var cur = api;
      for (var i = 0; i < parts.length; i += 1) {
        if (!cur || typeof cur[parts[i]] === 'undefined') return false;
        cur = cur[parts[i]];
      }
      return !!cur;
    }
  };

  root.ManggoAPI = M;
})(typeof globalThis !== 'undefined' ? globalThis : self);
