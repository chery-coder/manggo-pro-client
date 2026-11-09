/* 后台消息路由 / 右键菜单 / 快捷键。
 * MV3 service worker 会在空闲时被回收：所有监听器必须在顶层同步注册，
 * 不得放在 await 之后；状态只放 storage，不放模块变量。 */
(function (root) {
  'use strict';

  var C = root.ManggoConstants;
  var API = root.ManggoAPI;
  var Settings = root.ManggoSettings;
  var Translate = root.ManggoTranslate;
  var raw = API.raw();

  function manifestVersion() {
    try { return raw.runtime.getManifest().version; } catch (e) { return '0.0.0'; }
  }

  function badgeNamespace() {
    return API.supports('action.setBadgeText') ? 'action' : 'browserAction';
  }

  function refreshBadge(settings) {
    var ns = badgeNamespace();
    API.call(ns, 'setBadgeText', [{ text: settings.enabled ? '' : 'OFF' }]).catch(function () {});
    API.call(ns, 'setBadgeBackgroundColor', [{ color: '#8A857C' }]).catch(function () {});
  }

  function setupMenus() {
    if (!API.supports('contextMenus.create')) return;
    API.call('contextMenus', 'removeAll', []).catch(function () {}).then(function () {
      API.call('contextMenus', 'create', [{
        id: C.MENU.TRANSLATE,
        title: '用 Manggo 翻译「%s」',
        contexts: ['selection']
      }]).catch(function () {});
      // MV3 用 action，MV2 用 browser_action；写错的 context 值会让整次 create 失败。
      var actionContext = API.supports('action.setBadgeText') ? 'action' : 'browser_action';
      API.call('contextMenus', 'create', [{
        id: C.MENU.OPTIONS,
        title: 'Manggo Pro 设置',
        contexts: [actionContext, 'page']
      }]).catch(function () {});
    });
  }

  function notifyTab(message) {
    return API.queryActiveTab().then(function (tab) {
      if (!tab || typeof tab.id !== 'number') return { ok: false, error: '当前标签页不支持注入' };
      return API.sendToTab(tab.id, message).catch(function (error) {
        return { ok: false, error: '此页面无法注入（浏览器商店页 / 受限页面）：' + String(error) };
      });
    });
  }

  function testConnection(channel, settings) {
    if (channel === 'bridge') {
      Translate.clearBridgeCache();
      return Translate.probeBridge(settings, true).then(function (state) {
        if (!state.online) return { ok: false, message: '未检测到桌面端（127.0.0.1:' + settings.bridgePort + ' 起共 ' + C.PORT_ATTEMPTS + ' 个端口）' };
        return {
          ok: true,
          message: '已连接 Manggo Pro ' + (state.info && state.info.version ? 'v' + state.info.version : '')
            + ' · 端口 ' + state.port + ' · 通道 ' + (state.info && state.info.engine ? state.info.engine : 'unknown')
        };
      });
    }
    var forced = Object.assign({}, settings, { engine: channel === 'auto' ? settings.engine : channel });
    Translate.clearResultCache();
    return Translate.translate({ text: '你好，世界', targetLang: 'en', action: 'translate' }, forced)
      .then(function (result) {
        if (!result.ok) return { ok: false, message: result.error || '连接失败' };
        return { ok: true, message: '通道 ' + result.channel + ' 正常：' + String(result.text).slice(0, 80) };
      });
  }

  function handle(message, sender) {
    var msg = message || {};
    switch (msg.type) {
      case C.MSG.PING:
        return Promise.resolve({ ok: true, version: manifestVersion(), protocol: C.PROTOCOL,
          firefox: API.isFirefox() });

      case C.MSG.GET_SETTINGS:
        return Settings.load().then(function (settings) { return { ok: true, settings: settings }; });

      case C.MSG.SET_SETTINGS:
        return Settings.save(msg.patch || {}).then(function (settings) {
          Translate.clearResultCache();
          if (msg.patch && ('bridgePort' in msg.patch || 'bridgeToken' in msg.patch)) {
            Translate.clearBridgeCache();
          }
          refreshBadge(settings);
          return { ok: true, settings: settings };
        });

      case C.MSG.TRANSLATE:
        return Settings.load().then(function (settings) {
          return Translate.translate(msg.request || msg, settings);
        });

      case C.MSG.HISTORY:
      case C.MSG.WORD:
        return Settings.load().then(function (settings) {
          return Translate.saveRecord(msg.payload || {}, msg.type === C.MSG.WORD, settings);
        });

      case C.MSG.SPEAK:
        return Settings.load().then(function (settings) {
          return Translate.speak(msg.text || '', msg.lang || '', settings);
        });

      case C.MSG.BRIDGE_STATUS:
        return Settings.load().then(function (settings) {
          if (msg.force) Translate.clearBridgeCache();
          return Translate.probeBridge(settings, !!msg.force).then(function (state) {
            return { ok: true, online: state.online, port: state.port,
              info: state.info || null, version: manifestVersion() };
          });
        });

      case C.MSG.TEST_CONNECTION:
        return Settings.load().then(function (settings) {
          return testConnection(msg.channel || 'auto', settings);
        });

      case C.MSG.REQUEST_ORIGIN:
        return API.permissionsRequest([msg.origin]).then(function (granted) {
          return { ok: !!granted, granted: !!granted };
        });

      case C.MSG.TOGGLE_ENABLED:
        return Settings.load().then(function (settings) {
          return Settings.save({ enabled: !settings.enabled }).then(function (next) {
            refreshBadge(next);
            notifyTab({ type: C.MSG.SHOW_TOAST, text: next.enabled ? 'Manggo Pro 已启用' : 'Manggo Pro 已暂停' });
            return { ok: true, settings: next };
          });
        });

      default:
        return Promise.resolve({ ok: false, error: '未知消息类型: ' + String(msg.type) });
    }
  }

  // ---- 顶层同步注册（MV3 冷启动硬约束） ---------------------------------
  API.onMessage(function (message, sender, sendResponse) {
    handle(message, sender).then(function (result) {
      try { sendResponse(result); } catch (e) { /* 接收方已关闭 */ }
    }).catch(function (error) {
      try { sendResponse({ ok: false, error: String((error && error.message) || error) }); } catch (e) {}
    });
    return true; // 保持异步响应通道（Chromium 必须；Firefox 兼容）
  });

  API.onInstalled(function () {
    setupMenus();
    Settings.load().then(refreshBadge);
  });

  API.onContextMenuClicked(function (info) {
    if (!info || !info.menuItemId) return;
    if (info.menuItemId === C.MENU.OPTIONS) {
      API.openOptions().catch(function () {});
      return;
    }
    if (info.menuItemId === C.MENU.TRANSLATE) {
      notifyTab({ type: C.MSG.CONTEXT_TRANSLATE, text: info.selectionText || '' });
    }
  });

  API.onCommand(function (command) {
    if (command === C.COMMANDS.TRANSLATE) {
      notifyTab({ type: C.MSG.HOTKEY_TRANSLATE, text: '' });
    } else if (command === C.COMMANDS.TOGGLE) {
      handle({ type: C.MSG.TOGGLE_ENABLED }).catch(function () {});
    }
  });

  // Firefox 的 event page 重启时菜单可能已被清掉，这里兜一次。
  if (API.isFirefox()) setupMenus();

  root.ManggoBackground = { handle: handle, refreshBadge: refreshBadge };
})(typeof globalThis !== 'undefined' ? globalThis : self);
