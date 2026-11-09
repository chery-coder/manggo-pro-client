/* Manggo Pro 浏览器插件 · 共享常量
 * 经典脚本（无 import/export）：Chromium MV3 的 module service worker 用静态
 * import 加载、Firefox MV2 / content script / 扩展页面用 <script> 顺序加载，
 * 同一份源码两边通用。所有导出都挂 globalThis，不污染局部作用域。 */
(function (root) {
  'use strict';

  var C = {
    PROTOCOL: 1,
    DEFAULT_PORT: 17839,
    PORT_ATTEMPTS: 12,
    NAME: 'Manggo Pro',
    MAX_TEXT_CHARS: 4000,
    MAX_CACHE: 200,

    MSG: {
      PING: 'manggo:ping',
      GET_SETTINGS: 'manggo:getSettings',
      SET_SETTINGS: 'manggo:setSettings',
      TRANSLATE: 'manggo:translate',
      HISTORY: 'manggo:history',
      WORD: 'manggo:word',
      SPEAK: 'manggo:speak',
      BRIDGE_STATUS: 'manggo:bridgeStatus',
      TEST_CONNECTION: 'manggo:testConnection',
      REQUEST_ORIGIN: 'manggo:requestOrigin',
      TOGGLE_ENABLED: 'manggo:toggleEnabled',
      // background -> content
      HOTKEY_TRANSLATE: 'manggo:hotkeyTranslate',
      CONTEXT_TRANSLATE: 'manggo:contextTranslate',
      SHOW_TOAST: 'manggo:showToast'
    },

    COMMANDS: {
      TRANSLATE: 'manggo-translate-selection',
      TOGGLE: 'manggo-toggle-enabled'
    },

    MENU: {
      TRANSLATE: 'manggo-translate-selection',
      OPTIONS: 'manggo-open-options'
    },

    LANGUAGES: [
      { code: 'auto', label: '自动判定' },
      { code: 'zh-CN', label: '简体中文' },
      { code: 'en', label: 'English' },
      { code: 'ja', label: '日本語' },
      { code: 'ko', label: '한국어' },
      { code: 'fr', label: 'Français' },
      { code: 'de', label: 'Deutsch' },
      { code: 'es', label: 'Español' },
      { code: 'ru', label: 'Русский' }
    ],

    LANGUAGE_NAMES: {
      'auto': '上下文最合适的语言',
      'zh-CN': 'Simplified Chinese（简体中文）',
      'en': 'English',
      'ja': 'Japanese（日本語）',
      'ko': 'Korean（한국어）',
      'fr': 'French（Français）',
      'de': 'German（Deutsch）',
      'es': 'Spanish（Español）',
      'ru': 'Russian（Русский）'
    },

    STYLES: [
      { code: '', label: '默认' },
      { code: 'business', label: '商务' },
      { code: 'academic', label: '学术' },
      { code: 'social', label: '社交口语' },
      { code: 'code', label: '技术 / 代码注释' }
    ],

    STYLE_HINTS: {
      '': '',
      'business': 'Use professional, concise business wording.',
      'academic': 'Use formal academic wording and precise terminology.',
      'social': 'Use casual, natural everyday phrasing.',
      'code': 'Keep identifiers and code tokens unchanged; translate only natural language.'
    },

    DEFAULTS: {
      enabled: true,
      triggerMode: 'icon',          // icon | auto | manual
      tripleSpaceEnabled: true,
      tripleSpaceInterval: 750,
      targetLang: 'auto',
      style: '',
      engine: 'auto',               // auto | bridge | llm | free
      llmApiUrl: '',
      llmApiKey: '',
      llmModel: 'deepseek-chat',
      bridgePort: 17839,
      bridgeToken: '',
      theme: 'auto',                // auto | light | dark
      disabledSites: [],
      maxTextChars: 4000,
      browserTts: true,
      saveHistoryWithBridge: true
    },

    // 需要跨域直连的免费通道（与桌面端 core/translator.FreeTranslator 同款）
    FREE_HOSTS: [
      'https://aidemo.youdao.com/*',
      'https://translate.googleapis.com/*',
      'https://api.mymemory.translated.net/*'
    ],
    BRIDGE_HOSTS: ['http://127.0.0.1/*', 'http://localhost/*'],

    TOKENS: {
      primary: '#2ECC71',
      primaryPress: '#27AE60',
      accent: '#EA580C',
      ink: '#232120',
      secondary: '#8A857C',
      border: '#ECECEE',
      surface: '#FFFFFF',
      surfaceMuted: '#F7F7F8'
    }
  };

  root.ManggoConstants = C;
})(typeof globalThis !== 'undefined' ? globalThis : self);
