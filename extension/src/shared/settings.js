/* 插件设置：唯一默认值源在 ManggoConstants.DEFAULTS。
 * 所有写盘都经归一化，避免页面/第三方脚本塞进任意键或超长字符串。 */
(function (root) {
  'use strict';

  var C = root.ManggoConstants;
  var API = root.ManggoAPI;

  var STRING_KEYS = ['triggerMode', 'targetLang', 'style', 'engine', 'llmApiUrl',
    'llmApiKey', 'llmModel', 'bridgeToken', 'theme'];
  var BOOL_KEYS = ['enabled', 'tripleSpaceEnabled', 'browserTts', 'saveHistoryWithBridge'];
  var NUMBER_KEYS = ['tripleSpaceInterval', 'bridgePort', 'maxTextChars'];
  var ENUMS = {
    triggerMode: ['icon', 'auto', 'manual'],
    engine: ['auto', 'bridge', 'llm', 'free'],
    theme: ['auto', 'light', 'dark']
  };
  var LIMITS = {
    llmApiUrl: 512, llmApiKey: 512, llmModel: 128, bridgeToken: 256,
    tripleSpaceInterval: [200, 3000], bridgePort: [1, 65535], maxTextChars: [200, 8000]
  };

  function clamp(value, low, high) {
    var n = Number(value);
    if (!isFinite(n)) return low;
    return Math.min(high, Math.max(low, Math.round(n)));
  }

  /** 把任意输入收敛为合法 patch；未知键一律丢弃。 */
  function normalize(patch, base) {
    var out = {};
    var src = patch || {};
    Object.keys(C.DEFAULTS).forEach(function (key) {
      if (!(key in src)) return;
      var value = src[key];
      if (BOOL_KEYS.indexOf(key) >= 0) {
        out[key] = !!value;
      } else if (NUMBER_KEYS.indexOf(key) >= 0) {
        var range = LIMITS[key];
        out[key] = clamp(value, range[0], range[1]);
      } else if (STRING_KEYS.indexOf(key) >= 0) {
        var text = String(value == null ? '' : value).trim();
        if (LIMITS[key]) text = text.slice(0, LIMITS[key]);
        if (ENUMS[key] && ENUMS[key].indexOf(text) < 0) text = (base && base[key]) || C.DEFAULTS[key];
        out[key] = text;
      } else if (key === 'disabledSites') {
        out[key] = (Array.isArray(value) ? value : [])
          .map(function (item) { return String(item || '').trim().toLowerCase().slice(0, 200); })
          .filter(function (item, index, arr) { return item && arr.indexOf(item) === index; })
          .slice(0, 100);
      }
    });
    return out;
  }

  function merge(raw) {
    var result = {};
    Object.keys(C.DEFAULTS).forEach(function (key) {
      result[key] = (raw && typeof raw[key] !== 'undefined') ? raw[key] : C.DEFAULTS[key];
    });
    return normalize(result, C.DEFAULTS);
  }

  function load() {
    if (!API) return Promise.resolve(merge(null));
    return API.storageGet(C.DEFAULTS).then(merge).catch(function () { return merge(null); });
  }

  function save(patch) {
    return load().then(function (current) {
      var next = normalize(patch, current);
      return API.storageSet(next).then(function () {
        var merged = {};
        Object.keys(current).forEach(function (k) { merged[k] = current[k]; });
        Object.keys(next).forEach(function (k) { merged[k] = next[k]; });
        return merged;
      });
    });
  }

  /** 站点黑名单：支持 `example.com` / `*.example.com` / 完整 URL，含子域匹配。 */
  function siteMatches(pattern, url) {
    var p = String(pattern || '').trim().toLowerCase();
    if (!p) return false;
    var host = String(url || '').toLowerCase();
    try { host = new URL(host).hostname; } catch (e) { /* 传入本就是 host */ }
    if (p.indexOf('://') >= 0) {
      try { p = new URL(p).hostname; } catch (e) { return false; }
    }
    p = p.replace(/^https?:\/\//, '').replace(/^\*\./, '').replace(/\/.*$/, '').replace(/^www\./, '');
    host = host.replace(/^www\./, '');
    if (!p || !host) return false;
    return host === p || host.slice(-(p.length + 1)) === '.' + p;
  }

  function isSiteDisabled(url, settings) {
    var list = (settings && settings.disabledSites) || [];
    for (var i = 0; i < list.length; i += 1) {
      if (siteMatches(list[i], url)) return true;
    }
    return false;
  }

  root.ManggoSettings = {
    normalize: normalize,
    merge: merge,
    load: load,
    save: save,
    siteMatches: siteMatches,
    isSiteDisabled: isSiteDisabled
  };
})(typeof globalThis !== 'undefined' ? globalThis : self);
