/**
 * 插件纯逻辑单测：node --test extension/tests/logic.test.mjs
 * 零 npm 依赖，用 vm.runInThisContext 直接加载经典脚本（与浏览器加载方式一致）。
 */
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const SRC = path.join(ROOT, 'src');

// ---- 最小浏览器环境 mock（Chromium callback 风格） ------------------------
const store = {};
delete globalThis.browser; // 强制走 Chromium callback 分支
globalThis.chrome = {
  runtime: {
    lastError: null,
    getURL: (p) => 'chrome-extension://fake/' + p,
    getManifest: () => ({ version: '1.0.0' }),
    onMessage: { addListener() {} },
    onInstalled: { addListener() {} },
    sendMessage: (msg, cb) => cb && cb({ ok: true, echo: msg })
  },
  storage: {
    local: {
      get: (defaults, cb) => {
        const out = {};
        Object.keys(defaults || {}).forEach((key) => {
          out[key] = key in store ? store[key] : defaults[key];
        });
        cb(out);
      },
      set: (patch, cb) => { Object.assign(store, patch); cb && cb(); }
    },
    onChanged: { addListener() {} }
  },
  tabs: {
    query: (info, cb) => cb([{ id: 7, url: 'https://example.com' }])
  },
  permissions: {
    contains: (query, cb) => cb(false),
    request: (query, cb) => cb(true)
  },
  contextMenus: { create: (info, cb) => cb && cb(), removeAll: (cb) => cb && cb() },
  commands: { onCommand: { addListener() {} } },
  action: {
    setBadgeText: (info, cb) => cb && cb(),
    setBadgeBackgroundColor: (info, cb) => cb && cb()
  }
};
globalThis.document = { addEventListener() {} };
globalThis.matchMedia = () => ({ matches: false });

function load(rel) {
  vm.runInThisContext(fs.readFileSync(path.join(SRC, rel), 'utf8'), { filename: rel });
}
['shared/constants.js', 'shared/api.js', 'shared/settings.js',
  'shared/translate.js', 'content/triple-space.js'].forEach(load);

const C = globalThis.ManggoConstants;
const API = globalThis.ManggoAPI;
const Settings = globalThis.ManggoSettings;
const Translate = globalThis.ManggoTranslate;
const TripleSpace = globalThis.ManggoTripleSpace;

function response(data, ok = true, status = 200) {
  return { ok, status, json: async () => data };
}
function mockFetch(handler) {
  globalThis.fetch = (url, options) => {
    try { return Promise.resolve(handler(String(url), options || {})); }
    catch (error) { return Promise.reject(error); }
  };
}
function settings(patch = {}) {
  return Object.assign({}, C.DEFAULTS, patch);
}

beforeEach(() => {
  Translate.clearBridgeCache();
  Translate.clearResultCache();
  Object.keys(store).forEach((key) => delete store[key]);
  globalThis.fetch = async () => { throw new Error('fetch 未 mock'); };
});

// ---- 常量 / 兼容层 ---------------------------------------------------------
test('常量与默认值完整', () => {
  assert.equal(C.PROTOCOL, 1);
  assert.equal(C.DEFAULT_PORT, 17839);
  assert.equal(C.DEFAULTS.engine, 'auto');
  assert.equal(C.DEFAULTS.triggerMode, 'icon');
  assert.ok(C.LANGUAGES.some((item) => item.code === 'zh-CN'));
});

test('API 走 callback 风格且能解析两级命名空间 storage.local', async () => {
  assert.equal(API.isFirefox(), false);
  await API.storageSet({ probe: 'ok' });
  assert.equal(store.probe, 'ok');
  const loaded = await API.storageGet({ probe: 'fallback', other: 1 });
  assert.equal(loaded.probe, 'ok');
  assert.equal(loaded.other, 1);
  const tabs = await API.call('tabs', 'query', [{ active: true }]);
  assert.equal(tabs[0].id, 7);
});

// ---- 设置归一化 -------------------------------------------------------------
test('设置归一化：未知键丢弃、枚举收敛、范围裁剪', () => {
  const out = Settings.normalize({
    evil: 'x', engine: 'NOT-A-ENGINE', theme: 'dark',
    bridgePort: 99999, tripleSpaceInterval: 10, enabled: 1,
    llmApiKey: 'k'.repeat(800)
  }, C.DEFAULTS);
  assert.equal('evil' in out, false);
  assert.equal(out.engine, C.DEFAULTS.engine);
  assert.equal(out.theme, 'dark');
  assert.equal(out.bridgePort, 65535);
  assert.equal(out.tripleSpaceInterval, 200);
  assert.equal(out.enabled, true);
  assert.equal(out.llmApiKey.length, 512);
});

test('站点黑名单：子域命中、相似域名不误伤', () => {
  assert.equal(Settings.siteMatches('example.com', 'https://a.example.com/page'), true);
  assert.equal(Settings.siteMatches('example.com', 'https://www.example.com'), true);
  assert.equal(Settings.siteMatches('*.example.com', 'https://deep.a.example.com'), true);
  assert.equal(Settings.siteMatches('example.com', 'https://notexample.com'), false);
  assert.equal(Settings.siteMatches('example.com', 'https://example.com.evil.cn'), false);
  assert.equal(Settings.isSiteDisabled('https://mail.example.com',
    { disabledSites: ['example.com'] }), true);
});

test('设置 save 会把补丁合并回完整配置', async () => {
  const next = await Settings.save({ targetLang: 'ja' });
  assert.equal(next.targetLang, 'ja');
  assert.equal(next.enabled, C.DEFAULTS.enabled);
  assert.equal(store.targetLang, 'ja');
});

// ---- 语言 / 提示词 ----------------------------------------------------------
test('语言判定与自动目标语言', () => {
  assert.equal(Translate.detectSourceLang('这是一段中文'), 'zh-CN');
  assert.equal(Translate.detectSourceLang('こんにちは'), 'ja');
  assert.equal(Translate.detectSourceLang('안녕하세요'), 'ko');
  assert.equal(Translate.detectSourceLang('Привет'), 'ru');
  assert.equal(Translate.detectSourceLang('hello'), 'en');
  assert.equal(Translate.detectTargetLang('中文', 'auto'), 'en');
  assert.equal(Translate.detectTargetLang('english', 'auto'), 'zh-CN');
  assert.equal(Translate.detectTargetLang('中文', 'ja'), 'ja');
});

test('LLM 提示词与端点拼接', () => {
  const messages = Translate.buildLLMMessages('你好', 'zh-CN', 'business', 'translate');
  assert.equal(messages.length, 2);
  assert.match(messages[0].content, /Simplified Chinese/);
  assert.match(messages[0].content, /professional, concise business wording/);
  assert.equal(messages[1].content, '你好');
  assert.match(Translate.buildLLMMessages('hi', 'en', '', 'polish')[0].content, /Polish/);
  assert.equal(Translate.joinApiUrl('https://api.deepseek.com/v1'),
    'https://api.deepseek.com/v1/chat/completions');
  assert.equal(Translate.joinApiUrl('https://host/v1/chat/completions'),
    'https://host/v1/chat/completions');
  assert.equal(Translate.originOf('https://api.deepseek.com/v1'), 'https://api.deepseek.com/*');
});

// ---- 翻译路由 ---------------------------------------------------------------
test('免费通道：有道失败后自动回退 Google', async () => {
  const seen = [];
  mockFetch((url) => {
    seen.push(url);
    if (url.includes('aidemo.youdao.com')) throw new Error('有道不可达');
    if (url.includes('translate.googleapis.com')) {
      return response([[['Hello', '你好', null, null, 10]], null, 'en']);
    }
    throw new Error('unexpected');
  });
  const result = await Translate.translate({ text: '你好', action: 'translate' },
    settings({ engine: 'free', targetLang: 'en' }));
  assert.equal(result.ok, true);
  assert.equal(result.text, 'Hello');
  assert.equal(result.channel, 'free');
  assert.equal(seen.length, 2);
});

test('免费通道全失败时显式报错，绝不拿原文冒充译文', async () => {
  mockFetch(() => { throw new Error('offline'); });
  const result = await Translate.translate({ text: '你好' }, settings({ engine: 'free' }));
  assert.equal(result.ok, false);
  assert.equal(result.text, '');
  assert.match(result.error, /免费通道全部失败/);
});

test('仅桌面端模式：未检测到桌面端时给出明确提示且不偷偷走公共接口', async () => {
  mockFetch((url) => {
    assert.ok(url.startsWith('http://127.0.0.1:'));
    throw new Error('no desktop');
  });
  const result = await Translate.translate({ text: '你好' }, settings({ engine: 'bridge' }));
  assert.equal(result.ok, false);
  assert.match(result.error, /桌面端未运行/);
});

test('桌面端在线时复用桥接结果（含缓存与通道标记）', async () => {
  mockFetch((url, options) => {
    if (url.endsWith('/health')) {
      return response({ ok: true, bridge: true, app: 'manggo-pro-client', version: '1.0.50', engine: 'llm' });
    }
    if (url.endsWith('/translate')) {
      assert.equal(options.method, 'POST');
      return response({ ok: true, text: 'Hello', channel: 'llm', fromCache: true,
        sourceLang: 'zh-CN', targetLang: 'en' });
    }
    throw new Error('unexpected ' + url);
  });
  const result = await Translate.translate({ text: '你好' }, settings({ engine: 'bridge' }));
  assert.equal(result.ok, true);
  assert.equal(result.text, 'Hello');
  assert.equal(result.channel, 'bridge');
  assert.equal(result.fromCache, true);
});

test('结果缓存命中时标记 fromCache 且不重复发请求', async () => {
  let calls = 0;
  mockFetch((url) => {
    if (url.includes('translate.googleapis.com')) {
      calls += 1;
      return response([[['Hello']], null, 'en']);
    }
    throw new Error('skip');
  });
  const config = settings({ engine: 'free', targetLang: 'en' });
  const first = await Translate.translate({ text: '缓存测试' }, config);
  const second = await Translate.translate({ text: '缓存测试' }, config);
  assert.equal(first.ok, true);
  assert.equal(second.ok, true);
  assert.equal(second.fromCache, true);
  assert.equal(calls, 1);
});

test('有道返回 401 冷却后，第二次请求直接跳过有道命中 Google', async () => {
  const seen = [];
  mockFetch((url) => {
    seen.push(url);
    if (url.includes('aidemo.youdao.com')) {
      return response({ code: 401, msg: 'not login' });
    }
    if (url.includes('translate.googleapis.com')) {
      return response([[['Hello', '你好']], null, 'en']);
    }
    throw new Error('unexpected ' + url);
  });
  const config = settings({ engine: 'free', targetLang: 'en' });
  const r1 = await Translate.translate({ text: '第一句' }, config);
  assert.equal(r1.ok, true);
  assert.equal(seen.length, 2);

  seen.length = 0;
  const r2 = await Translate.translate({ text: '第二句' }, config);
  assert.equal(r2.ok, true);
  assert.equal(seen.length, 1);
  assert.ok(seen[0].includes('translate.googleapis.com'));
});

test('并发相同翻译请求去重，只发一次网络请求', async () => {
  let calls = 0;
  mockFetch((url) => {
    if (url.includes('aidemo.youdao.com')) {
      calls += 1;
      return new Promise((resolve) => setTimeout(() => resolve(response({ translation: ['Hello'] })), 30));
    }
    throw new Error('unexpected ' + url);
  });
  const config = settings({ engine: 'free', targetLang: 'en' });
  const [a, b, c] = await Promise.all([
    Translate.translate({ text: '并发去重' }, config),
    Translate.translate({ text: '并发去重' }, config),
    Translate.translate({ text: '并发去重' }, config)
  ]);
  assert.equal(a.text, 'Hello');
  assert.equal(b.text, 'Hello');
  assert.equal(c.text, 'Hello');
  assert.equal(calls, 1);
});

test('桌面端离线时历史记录落地到插件本地存储', async () => {
  mockFetch(() => { throw new Error('no desktop'); });
  const result = await Translate.saveRecord(
    { sourceText: '原文', targetText: '译文', sourceType: 'browser_selection' },
    true,
    settings({ engine: 'auto' })
  );
  assert.equal(result.ok, true);
  assert.equal(result.local, true);
  assert.equal(store.manggoLocalRecords.length, 1);
  assert.equal(store.manggoLocalRecords[0].starred, true);
});

// ---- 三连空格边界 -----------------------------------------------------------
test('三连空格：段落边界与空格键识别', () => {
  assert.equal(TripleSpace._isSpaceKey({ key: ' ' }), true);
  assert.equal(TripleSpace._isSpaceKey({ key: 'Spacebar' }), true);
  assert.equal(TripleSpace._isSpaceKey({ key: 'a' }), false);
  assert.equal(TripleSpace._boundaryIndex('第一行\n第二行'), 4);
  assert.equal(TripleSpace._boundaryIndex('没有分隔'), 0);
  assert.equal(TripleSpace._boundaryIndex('第一句。第二句'), 4);
});
