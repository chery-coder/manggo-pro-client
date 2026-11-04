/**
 * 跨层结果契约。common/ 零 @kit.* import。
 *
 * 硬性约定：所有 fail() 构造的结果 text 必须是空串，
 * UI 层不得把 error / 原文 / 占位串回填成「译文」。
 */

/** 翻译失败原因码。 */
export enum TranslationErrorCode {
  NONE = 0,
  EMPTY_INPUT = 1,
  SAME_LANGUAGE = 2,
  NETWORK_UNAVAILABLE = 3,
  TIMEOUT = 4,
  HTTP_ERROR = 5,
  PARSE_ERROR = 6,
  EMPTY_RESULT = 7,
  UNSUPPORTED = 8
}

/** 翻译状态机取值，写入 AppStorage 的 manggo_status。 */
export enum TranslateStatus {
  IDLE = 'idle',
  LOADING = 'loading',
  SUCCESS = 'success',
  OFFLINE = 'offline',
  ERROR = 'error'
}

/** 一次翻译的完整结果。online === false 表示命中离线词表兜底。 */
export class TranslationResult {
  ok: boolean = false;
  text: string = '';
  error: string = '';
  code: TranslationErrorCode = TranslationErrorCode.NONE;
  online: boolean = false;
  from: string = '';
  to: string = '';

  constructor(ok: boolean = false, text: string = '', error: string = '',
              code: TranslationErrorCode = TranslationErrorCode.NONE,
              online: boolean = false, from: string = '', to: string = '') {
    this.ok = ok;
    // 失败时 text 必须为 ''，杜绝把原文或占位串冒充译文
    this.text = ok ? text : '';
    this.error = error;
    this.code = code;
    this.online = ok ? online : false;
    this.from = from;
    this.to = to;
  }

  static success(text: string, online: boolean, from: string, to: string): TranslationResult {
    return new TranslationResult(true, text, '', TranslationErrorCode.NONE, online, from, to);
  }

  static fail(code: TranslationErrorCode, error: string,
              from: string = '', to: string = ''): TranslationResult {
    return new TranslationResult(false, '', error, code, false, from, to);
  }
}

/** 设备能力快照，供设置页展示可用能力。 */
export class PlatformCapability {
  clipboard: boolean = false;
  tts: boolean = false;
  share: boolean = false;
  hint: string = '';

  constructor(clipboard: boolean = false, tts: boolean = false,
              share: boolean = false, hint: string = '') {
    this.clipboard = clipboard;
    this.tts = tts;
    this.share = share;
    this.hint = hint;
  }
}

/** 平台能力的通用结果（复制 / 播报 / 分享 / 提示）。 */
export class PlatformResult {
  ok: boolean = false;
  error: string = '';
  hint: string = '';

  constructor(ok: boolean = false, error: string = '', hint: string = '') {
    this.ok = ok;
    this.error = error;
    this.hint = hint;
  }

  static succeed(): PlatformResult {
    return new PlatformResult(true, '', '');
  }

  static failed(error: string, hint: string = ''): PlatformResult {
    return new PlatformResult(false, error, hint);
  }
}

/** OCR 识别结果。能力不支持或无文本时 text 恒为空串。 */
export class OcrResult {
  ok: boolean = false;
  text: string = '';
  error: string = '';
  unsupported: boolean = false;

  constructor(ok: boolean = false, text: string = '', error: string = '', unsupported: boolean = false) {
    this.ok = ok;
    this.text = ok ? text : '';
    this.error = error;
    this.unsupported = unsupported;
  }

  static success(text: string): OcrResult {
    return new OcrResult(true, text, '', false);
  }

  static fail(error: string, unsupported: boolean = false): OcrResult {
    return new OcrResult(false, '', error, unsupported);
  }
}

/** 选图结果。common/ 不得引入 Kit 类型，故只携带 uri，不持有 PixelMap。 */
export class OcrPickResult {
  ok: boolean = false;
  uri: string = '';
  error: string = '';
  unsupported: boolean = false;

  constructor(ok: boolean = false, uri: string = '', error: string = '', unsupported: boolean = false) {
    this.ok = ok;
    this.uri = ok ? uri : '';
    this.error = error;
    this.unsupported = unsupported;
  }

  static success(uri: string): OcrPickResult {
    return new OcrPickResult(true, uri, '', false);
  }

  static fail(error: string, unsupported: boolean = false): OcrPickResult {
    return new OcrPickResult(false, '', error, unsupported);
  }
}
