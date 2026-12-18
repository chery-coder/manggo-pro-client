/**
 * 全局常量单一来源：AppStorage 键名、交互阈值、网络阈值、所有用户可见文案。
 *
 * 约束：common/ 目录零 @kit.* import，本文件只使用语言本身能力。
 * 约定：AppStorage 只存 string / number / boolean 与 JSON 字符串；
 * 集合统一用 JSON.stringify + rev 版本号发布。
 */

/** AppStorage 键名表，统一 manggo_ 前缀、全小写下划线。 */
export class StoreKeys {
  static readonly THEME_DARK: string = 'manggo_theme_dark';
  static readonly THEME_MODE: string = 'manggo_theme_mode';
  static readonly TTS_ENABLED: string = 'manggo_tts_enabled';
  static readonly CLIPBOARD_TRANSLATE: string = 'manggo_clipboard_translate';
  static readonly FLOAT_AUTO_TRANSLATE: string = 'manggo_float_auto_translate';
  static readonly FLOAT_ACTIVE: string = 'manggo_float_active';
  static readonly FLOAT_TITLE: string = 'manggo_float_title';
  static readonly FLOAT_SOURCE: string = 'manggo_float_source';
  static readonly FLOAT_BODY: string = 'manggo_float_body';
  static readonly CLIPBOARD_PROMPT_VISIBLE: string = 'manggo_clipboard_prompt_visible';
  static readonly IME_ZH_MODE: string = 'manggo_ime_zh_mode';
  static readonly SRC_LANG: string = 'manggo_src_lang';
  static readonly DST_LANG: string = 'manggo_dst_lang';
  static readonly DEFAULT_DST_LANG: string = 'manggo_default_dst_lang';
  static readonly STATUS: string = 'manggo_status';
  static readonly INPUT: string = 'manggo_input';
  static readonly OUTPUT: string = 'manggo_output';
  static readonly ERROR: string = 'manggo_error';
  static readonly HISTORY_JSON: string = 'manggo_history_json';
  static readonly HISTORY_REV: string = 'manggo_history_rev';
  static readonly VOCAB_JSON: string = 'manggo_vocab_json';
  static readonly VOCAB_REV: string = 'manggo_vocab_rev';
  static readonly OCR_STATUS: string = 'manggo_ocr_status';
  static readonly ACTIVE_TAB: string = 'manggo_active_tab';
}

/** 内部唯一真值，避免同类名静态字段与顶层常量产生解析歧义。 */
const VALUE_SPACE_WINDOW_MS: number = 1500;
const VALUE_TAP_TRIGGER: number = 3;
const VALUE_TIMEOUT_MS: number = 5000;
const VALUE_FALLBACK_TIMEOUT_MS: number = 4000;
const VALUE_COOLDOWN_MS: number = 60000;
const VALUE_CACHE_MAX: number = 200;
const VALUE_CHUNK_CONCURRENCY: number = 4;
const VALUE_MYMEMORY_MAX_CHARS: number = 450;
const VALUE_CHUNK_LIMIT: number = 1800;
const VALUE_CHUNK_MIN: number = 600;
const VALUE_TRANSLATE_ENDPOINT: string = 'https://translate.googleapis.com/translate_a/single';
const VALUE_FALLBACK_ENDPOINT: string = 'https://api.mymemory.translated.net/get';
const VALUE_CHUNK_DELIMITERS: string = '。！？.!?\n';

/** 顶层别名，便于只引用单个阈值。 */
export const SPACE_WINDOW_MS: number = VALUE_SPACE_WINDOW_MS;
export const TAP_TRIGGER: number = VALUE_TAP_TRIGGER;
export const TIMEOUT_MS: number = VALUE_TIMEOUT_MS;
export const CHUNK_LIMIT: number = VALUE_CHUNK_LIMIT;
export const CHUNK_MIN: number = VALUE_CHUNK_MIN;
export const TRANSLATE_ENDPOINT: string = VALUE_TRANSLATE_ENDPOINT;
export const CHUNK_DELIMITERS: string = VALUE_CHUNK_DELIMITERS;

/** 运行期阈值与端点的聚合入口。 */
export class Constants {
  /** 必须与 pages/KeyboardPanel.ets 现有 spaceWindow = 1500 一致 */
  static readonly SPACE_WINDOW_MS: number = VALUE_SPACE_WINDOW_MS;
  static readonly TAP_TRIGGER: number = VALUE_TAP_TRIGGER;
  static readonly TIMEOUT_MS: number = VALUE_TIMEOUT_MS;
  static readonly FALLBACK_TIMEOUT_MS: number = VALUE_FALLBACK_TIMEOUT_MS;
  static readonly COOLDOWN_MS: number = VALUE_COOLDOWN_MS;
  static readonly CACHE_MAX: number = VALUE_CACHE_MAX;
  static readonly CHUNK_CONCURRENCY: number = VALUE_CHUNK_CONCURRENCY;
  static readonly MYMEMORY_MAX_CHARS: number = VALUE_MYMEMORY_MAX_CHARS;
  static readonly CHUNK_LIMIT: number = VALUE_CHUNK_LIMIT;
  static readonly CHUNK_MIN: number = VALUE_CHUNK_MIN;
  static readonly ENDPOINT: string = VALUE_TRANSLATE_ENDPOINT;
  static readonly FALLBACK_ENDPOINT: string = VALUE_FALLBACK_ENDPOINT;
  static readonly CHUNK_DELIMITERS: string = VALUE_CHUNK_DELIMITERS;

  /** translateAuto：含 CJK 走 zh-CN → en，否则 en → zh-CN */
  static readonly AUTO_SRC_CJK: string = 'zh-CN';
  static readonly AUTO_DST_CJK: string = 'en';
  static readonly AUTO_SRC_LATIN: string = 'en';
  static readonly AUTO_DST_LATIN: string = 'zh-CN';

  static readonly DEFAULT_SRC_LANG: string = 'zh';
  static readonly DEFAULT_DST_LANG: string = 'en';
  static readonly HISTORY_MAX: number = 200;
  static readonly VOCAB_MAX: number = 500;
}

/** 错误、空态与降级文案全集。失败时不得返回原文或占位串冒充译文。 */
export class Messages {
  static readonly EMPTY_INPUT: string = '没有可翻译的内容';
  static readonly SAME_LANGUAGE: string = '源语言与目标语言相同，请更换目标语言';
  static readonly NETWORK_UNAVAILABLE: string = '网络不可用，无法连接翻译服务';
  static readonly TIMEOUT: string = '翻译超时，请检查网络后重试';
  static readonly HTTP_ERROR_TEMPLATE: string = '翻译服务返回 {responseCode}';
  static readonly PARSE_ERROR: string = '翻译服务返回了无法解析的结果';
  static readonly EMPTY_RESULT: string = '翻译服务返回了空结果';
  static readonly UNSUPPORTED: string = '当前设备不支持该能力';
  /** 离线命中标识：UI 侧在 TranslationResult.online === false 时展示 */
  static readonly OFFLINE_HIT: string = '离线词表结果（仅收录词条），非在线翻译';

  static readonly TTS_UNAVAILABLE: string = '当前设备不支持语音播报';
  static readonly SHARE_FALLBACK: string = '分享不可用，译文已复制';
  static readonly COPY_FAILED: string = '复制失败，请长按文字手动复制';
  static readonly STORAGE_UNAVAILABLE: string = '本地存储不可用，本次数据不会保存';
  static readonly OCR_UNSUPPORTED: string = '当前设备不支持文字识别';
  static readonly OCR_EMPTY: string = '未识别到文字，请换一张更清晰的图片';
  static readonly OCR_PICK_CANCELLED: string = '未选择图片';
  static readonly OCR_PICK_FAILED: string = '无法打开所选图片，请换一张重试';

  static readonly HISTORY_EMPTY: string = '还没有翻译记录';
  static readonly VOCAB_EMPTY: string = '生词本还是空的';

  /** 把模板里的 {responseCode} 替换为真实响应码。 */
  static httpError(responseCode: number): string {
    return Messages.HTTP_ERROR_TEMPLATE.replace('{responseCode}', responseCode.toString());
  }
}
