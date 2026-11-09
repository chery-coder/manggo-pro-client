/* 翻译路由：桌面桥接 → 自定义大模型 → 内置免费通道。
 * 只在扩展后台 / 扩展页面运行（content script 一律通过消息转发），
 * 这样跨域请求与 Chrome PNA 规则都由扩展 origin 承担，行为稳定。 */
(function (root) {
  'use strict';

  var C = root.ManggoConstants;
  var bridgeState = { port: 0, online: false, checkedAt: 0 };
  var resultCache = new Map();
  var BRIDGE_TTL = 10000; // 桌面端没开时最多每 10 秒重探一次端口

  function now() { return Date.now(); }

  function timeoutSignal(ms) {
    try {
      var controller = new AbortController();
      var timer = setTimeout(function () { controller.abort(); }, ms);
      // Node（单测）里定时器对象有 unref；浏览器返回数字，此分支不会进入。
      if (timer && typeof timer.unref === 'function') timer.unref();
      return controller.signal;
    } catch (e) {
      return undefined;
    }
  }

  function bridgeUrl(port, path) {
    return 'http://127.0.0.1:' + port + path;
  }

  function bridgeHeaders(settings, withBody) {
    var headers = { 'Accept': 'application/json' };
    if (settings && settings.bridgeToken) headers['X-Manggo-Token'] = settings.bridgeToken;
    if (withBody) headers['Content-Type'] = 'application/json';
    return headers;
  }

  function candidatePorts(settings) {
    var ports = [];
    var base = Number(settings && settings.bridgePort) || C.DEFAULT_PORT;
    if (bridgeState.port) ports.push(bridgeState.port);
    for (var i = 0; i < C.PORT_ATTEMPTS; i += 1) {
      var port = base + i;
      if (port > 0 && port < 65536 && ports.indexOf(port) < 0) ports.push(port);
    }
    return ports;
  }

  /** 探测桌面端桥接；返回 {online, port, info}。结果带 10 秒缓存。 */
  function probeBridge(settings, force) {
    if (!force && bridgeState.checkedAt && (now() - bridgeState.checkedAt) < BRIDGE_TTL) {
      return Promise.resolve({ online: bridgeState.online, port: bridgeState.port, info: bridgeState.info || null });
    }
    var ports = candidatePorts(settings);
    var index = 0;
    function attempt() {
      if (index >= ports.length) {
        bridgeState = { port: 0, online: false, checkedAt: now(), info: null };
        return Promise.resolve({ online: false, port: 0, info: null });
      }
      var port = ports[index++];
      return fetch(bridgeUrl(port, '/health'), {
        method: 'GET',
        headers: bridgeHeaders(settings, false),
        signal: timeoutSignal(220)
      }).then(function (resp) {
        if (!resp.ok) return attempt();
        return resp.json().then(function (data) {
          if (!data || !data.bridge || data.app !== 'manggo-pro-client') return attempt();
          bridgeState = { port: port, online: true, checkedAt: now(), info: data };
          return { online: true, port: port, info: data };
        });
      }).catch(function () { return attempt(); });
    }
    return attempt();
  }

  function bridgePost(settings, path, body) {
    return probeBridge(settings).then(function (state) {
      if (!state.online) return null;
      return fetch(bridgeUrl(state.port, path), {
        method: 'POST',
        headers: bridgeHeaders(settings, true),
        body: JSON.stringify(body || {}),
        signal: timeoutSignal(30000)
      }).then(function (resp) {
        return resp.json().catch(function () { return { ok: false }; }).then(function (data) {
          return { status: resp.status, data: data };
        });
      }).catch(function (error) {
        // 桌面端刚退出：立刻让缓存失效，下次自动回退到直连。
        bridgeState = { port: 0, online: false, checkedAt: 0, info: null };
        return { status: 0, data: { ok: false, error: { message: String(error) } } };
      });
    });
  }

  // ---- 语言判定（纯函数，Node 测试可直接覆盖） ---------------------------
  function detectSourceLang(text) {
    var value = String(text || '');
    if (/[\u3040-\u30ff]/.test(value)) return 'ja';
    if (/[\uac00-\ud7af]/.test(value)) return 'ko';
    if (/[\u4e00-\u9fff]/.test(value)) return 'zh-CN';
    if (/[\u0400-\u04ff]/.test(value)) return 'ru';
    return 'en';
  }

  function detectTargetLang(text, requested) {
    if (requested && requested !== 'auto') return requested;
    return detectSourceLang(text) === 'zh-CN' ? 'en' : 'zh-CN';
  }

  function languageName(code) {
    return C.LANGUAGE_NAMES[code] || code || 'English';
  }

  function buildLLMMessages(text, targetLang, style, action) {
    var target = languageName(targetLang);
    var hint = C.STYLE_HINTS[style] || '';
    var system;
    if (action === 'polish') {
      system = 'You are a professional writing assistant. Polish the following text into natural, '
        + 'idiomatic ' + target + ' while preserving its meaning. Output ONLY the polished text, '
        + 'without quotes, notes or explanations. ' + hint;
    } else {
      system = 'You are a professional translator. Translate the following text into ' + target
        + '. Output ONLY the translation, without quotes, notes or explanations. ' + hint;
    }
    return [
      { role: 'system', content: system.trim() },
      { role: 'user', content: String(text || '') }
    ];
  }

  function joinApiUrl(apiUrl) {
    var value = String(apiUrl || '').trim().replace(/\/+$/, '');
    if (!value) return '';
    if (/\/chat\/completions$/.test(value)) return value;
    if (/\/v\d+$/.test(value)) return value + '/chat/completions';
    return value + '/chat/completions';
  }

  function originOf(apiUrl) {
    try { return new URL(apiUrl).origin + '/*'; } catch (e) { return ''; }
  }

  // ---- 三条通道 -----------------------------------------------------------
  function translateViaBridge(request, settings) {
    var payload = {
      text: request.text,
      // 用户选「自动」时传空，让桌面端 core.actions.decide_action 复用
      // default_target_lang / english_action / other_lang_target 的完整策略；
      // 直连通道则仍用 normalized.targetLang 的具体语言码。
      targetLang: request.rawTargetLang === 'auto' ? '' : request.targetLang,
      sourceLang: 'auto',
      style: settings.style || '',
      action: request.action || 'translate'
    };
    return bridgePost(settings, '/translate', payload).then(function (res) {
      if (!res) return null;
      if (!res.data || !res.data.ok) {
        var message = (res.data && res.data.error && res.data.error.message) || '桌面端翻译失败';
        return { ok: false, text: '', channel: 'bridge', error: message };
      }
      return {
        ok: true,
        text: res.data.text || '',
        channel: 'bridge',
        fromCache: !!res.data.fromCache,
        skipped: !!res.data.skipped,
        message: res.data.message || '',
        sourceLang: res.data.sourceLang || '',
        targetLang: res.data.targetLang || request.targetLang
      };
    });
  }

  function translateViaLLM(request, settings) {
    var url = joinApiUrl(settings.llmApiUrl);
    if (!url) return Promise.resolve({ ok: false, text: '', channel: 'llm', error: '未配置大模型 API 地址' });
    var body = {
      model: settings.llmModel || 'deepseek-chat',
      messages: buildLLMMessages(request.text, request.targetLang, settings.style, request.action),
      temperature: 0.2,
      stream: false
    };
    var headers = { 'Content-Type': 'application/json' };
    if (settings.llmApiKey) headers['Authorization'] = 'Bearer ' + settings.llmApiKey;
    return fetch(url, {
      method: 'POST', headers: headers, body: JSON.stringify(body), signal: timeoutSignal(30000)
    }).then(function (resp) {
      return resp.json().catch(function () { return {}; }).then(function (data) {
        if (!resp.ok) {
          var detail = (data && data.error && data.error.message) || ('HTTP ' + resp.status);
          return { ok: false, text: '', channel: 'llm', error: '大模型通道：' + detail };
        }
        var text = data && data.choices && data.choices[0] && data.choices[0].message
          ? String(data.choices[0].message.content || '').trim() : '';
        if (!text) return { ok: false, text: '', channel: 'llm', error: '大模型通道返回空结果' };
        return { ok: true, text: text, channel: 'llm', fromCache: false };
      });
    }).catch(function (error) {
      return { ok: false, text: '', channel: 'llm', error: '大模型通道不可达：' + String(error) };
    });
  }

  function freeRequest(url, options, timeout) {
    return fetch(url, Object.assign({ signal: timeoutSignal(timeout || 6000) }, options || {}))
      .then(function (resp) {
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        return resp.json();
      });
  }

  function translateViaFree(request) {
    var text = request.text;
    var source = detectSourceLang(text);
    var target = request.targetLang;
    var encoded = encodeURIComponent(text);
    var directionsOk = (source === 'zh-CN' && target === 'en') || (source === 'en' && target === 'zh-CN');
    var steps = [];

    if (directionsOk) {
      steps.push(function () {
        return freeRequest('https://aidemo.youdao.com/trans', {
          method: 'POST',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
          body: 'q=' + encoded + '&from=Auto&to=Auto'
        }, 4000).then(function (data) {
          var value = data && data.translation && data.translation[0];
          if (!value) throw new Error('有道返回空');
          return String(value).trim();
        });
      });
    }
    steps.push(function () {
      var url = 'https://translate.googleapis.com/translate_a/single?client=gtx&sl='
        + encodeURIComponent(source) + '&tl=' + encodeURIComponent(target) + '&dt=t&q=' + encoded;
      return freeRequest(url, {}, 6000).then(function (data) {
        if (!Array.isArray(data) || !Array.isArray(data[0])) throw new Error('Google 返回异常');
        var value = data[0].map(function (seg) { return seg && seg[0] ? seg[0] : ''; }).join('');
        if (!value.trim()) throw new Error('Google 返回空');
        return value.trim();
      });
    });
    steps.push(function () {
      var url = 'https://api.mymemory.translated.net/get?q=' + encoded
        + '&langpair=' + encodeURIComponent(source) + '|' + encodeURIComponent(target);
      return freeRequest(url, {}, 6000).then(function (data) {
        var value = data && data.responseData && data.responseData.translatedText;
        if (!value || /^MYMEMORY/i.test(value) || /QUERY LENGTH LIMIT/i.test(value)) {
          throw new Error('MyMemory 返回异常');
        }
        return String(value).trim();
      });
    });

    var i = 0;
    function next(lastError) {
      if (i >= steps.length) {
        return { ok: false, text: '', channel: 'free',
          error: '免费通道全部失败（有道 / Google / MyMemory）：' + (lastError || '无响应') };
      }
      var step = steps[i++];
      return step().then(function (text) {
        return { ok: true, text: text, channel: 'free', fromCache: false };
      }).catch(function (error) {
        return next(error && error.message ? error.message : String(error));
      });
    }
    return next('');
  }

  function cacheKey(request, settings) {
    return [settings.engine || 'auto', request.text, request.targetLang,
      settings.style || '', request.action || 'translate'].join('\u0001');
  }

  function remember(key, result) {
    if (resultCache.size >= C.MAX_CACHE) resultCache.delete(resultCache.keys().next().value);
    resultCache.set(key, result);
  }

  /** 主入口：request = {text, targetLang?, action?, sourceType?} */
  function translate(request, settings) {
    var text = String((request && request.text) || '').trim();
    if (!text) return Promise.resolve({ ok: false, text: '', error: '待翻译文本为空' });
    var limit = Number(settings.maxTextChars) || C.MAX_TEXT_CHARS;
    if (text.length > limit) text = text.slice(0, limit);
    var rawTargetLang = (request && request.targetLang) || settings.targetLang || 'auto';
    var normalized = {
      text: text,
      targetLang: detectTargetLang(text, rawTargetLang),
      rawTargetLang: rawTargetLang,
      action: (request && request.action) || 'translate',
      sourceType: (request && request.sourceType) || 'browser_selection'
    };
    var key = cacheKey(normalized, settings);
    if (resultCache.has(key)) {
      var cached = resultCache.get(key);
      return Promise.resolve(Object.assign({}, cached, { fromCache: true }));
    }

    var engine = settings.engine || 'auto';
    var hasLLM = !!String(settings.llmApiUrl || '').trim();

    function finish(result) {
      if (result && result.ok && result.text) remember(key, Object.assign({}, result, { fromCache: false }));
      return result;
    }

    function direct() {
      if (engine === 'bridge') {
        return Promise.resolve({ ok: false, text: '', channel: 'bridge',
          error: '桌面端未运行：请启动 Manggo Pro 客户端，或在设置里改用其他通道' });
      }
      if (engine === 'llm' || (engine === 'auto' && hasLLM)) return translateViaLLM(normalized, settings);
      return translateViaFree(normalized);
    }

    if (engine === 'free' || engine === 'llm') return direct().then(finish);

    return probeBridge(settings).then(function (state) {
      if (!state.online) return direct();
      return translateViaBridge(normalized, settings).then(function (result) {
        if (result && result.ok) return result;
        // 桥接在线但翻译失败：不要静默回退到公共接口（会把正文发给第三方），
        // 与桌面端 allow_public_fallback=False 的隐私口径保持一致。
        return result || direct();
      });
    }).then(finish);
  }

  /** 写历史 / 生词本：优先写桌面端 SQLite，失败时留一份插件本地记录。 */
  function saveRecord(payload, starred, settings) {
    var body = {
      sourceText: payload.sourceText || '',
      targetText: payload.targetText || '',
      sourceLang: payload.sourceLang || 'auto',
      targetLang: payload.targetLang || '',
      sourceType: payload.sourceType || 'browser_selection'
    };
    var local = function () {
      if (!root.ManggoAPI) return Promise.resolve({ ok: true, id: -1, local: true });
      return root.ManggoAPI.storageGet({ manggoLocalRecords: [] }).then(function (stored) {
        var list = (stored && stored.manggoLocalRecords) || [];
        list.unshift(Object.assign({}, body, { starred: !!starred, createdAt: new Date().toISOString() }));
        return root.ManggoAPI.storageSet({ manggoLocalRecords: list.slice(0, 100) })
          .then(function () { return { ok: true, id: -1, local: true }; });
      }).catch(function () { return { ok: false, id: -1, local: true }; });
    };
    if (settings.saveHistoryWithBridge === false) return local();
    return bridgePost(settings, starred ? '/word' : '/history', body).then(function (res) {
      if (res && res.data && res.data.ok) {
        return { ok: true, id: res.data.id, starred: !!res.data.starred, local: false };
      }
      return local();
    });
  }

  /** 朗读：桥接在线且用户选了本机 TTS，否则交给页面 speechSynthesis。 */
  function speak(text, lang, settings) {
    if (settings.browserTts !== false) return Promise.resolve({ ok: true, useBrowser: true, lang: lang || '' });
    return bridgePost(settings, '/speak', { text: text, lang: lang || '' }).then(function (res) {
      if (res && res.data && res.data.ok) return { ok: true, useBrowser: false };
      return { ok: true, useBrowser: true, lang: lang || '' };
    });
  }

  function clearBridgeCache() {
    bridgeState = { port: 0, online: false, checkedAt: 0, info: null };
  }

  function clearResultCache() { resultCache.clear(); }

  root.ManggoTranslate = {
    probeBridge: probeBridge,
    bridgePost: bridgePost,
    translate: translate,
    saveRecord: saveRecord,
    speak: speak,
    detectSourceLang: detectSourceLang,
    detectTargetLang: detectTargetLang,
    languageName: languageName,
    buildLLMMessages: buildLLMMessages,
    joinApiUrl: joinApiUrl,
    originOf: originOf,
    clearBridgeCache: clearBridgeCache,
    clearResultCache: clearResultCache
  };
})(typeof globalThis !== 'undefined' ? globalThis : self);
