import { http } from '@kit.NetworkKit';
import { Constants, Messages } from '../common/Constants';
import { LanguageCatalog } from '../common/Language';
import { TranslationResult, TranslationErrorCode } from '../common/Result';
import { OfflineDictionary } from './OfflineDictionary';

/**
 * 单次请求 / 单次解析的内部结果，不对外暴露。
 * 失败时 text 恒为空串。
 */
class ChunkOutcome {
  ok: boolean = false;
  text: string = '';
  code: TranslationErrorCode = TranslationErrorCode.NETWORK_UNAVAILABLE;
  error: string = '';

  constructor(ok: boolean = false, text: string = '',
              code: TranslationErrorCode = TranslationErrorCode.NETWORK_UNAVAILABLE,
              error: string = '') {
    this.ok = ok;
    this.text = ok ? text : '';
    this.code = code;
    this.error = error;
  }

  static succeed(text: string): ChunkOutcome {
    return new ChunkOutcome(true, text, TranslationErrorCode.NONE, '');
  }

  static fail(code: TranslationErrorCode, error: string): ChunkOutcome {
    return new ChunkOutcome(false, '', code, error);
  }
}

/**
 * 在线翻译服务（App 侧与输入法侧共用的唯一实现）。
 *
 * 端点：POST https://translate.googleapis.com/translate_a/single
 * 失败链路：先尝试 OfflineDictionary 兜底；命中返回 online = false，
 * 未命中返回带可读文案的 fail()，绝不返回原文 / 占位串。
 *
 * 说明：services/ 目录下只有本文件允许 import @kit.*（此处为 @kit.NetworkKit 的 http）。
 */
export class TranslationService {
  private static readonly HEADER_CONTENT_TYPE: string =
    'application/x-www-form-urlencoded; charset=utf-8';

  /**
   * 指定语言对翻译。from / to 既可以是应用内语言码（zh / en），
   * 也可以是接口码（zh-CN / en），内部统一经 LanguageCatalog.apiCode() 归一。
   */
  static async translate(text: string, from: string, to: string): Promise<TranslationResult> {
    const input: string = text.trim();
    if (input.length === 0) {
      return TranslationResult.fail(TranslationErrorCode.EMPTY_INPUT, Messages.EMPTY_INPUT);
    }

    const source: string = LanguageCatalog.apiCode(from);
    const target: string = LanguageCatalog.apiCode(to);
    if (source === target) {
      return TranslationResult.fail(TranslationErrorCode.SAME_LANGUAGE,
        Messages.SAME_LANGUAGE, source, target);
    }

    const chunks: string[] = TranslationService.split(input);
    if (chunks.length === 0) {
      return TranslationResult.fail(TranslationErrorCode.EMPTY_INPUT,
        Messages.EMPTY_INPUT, source, target);
    }

    let merged: string = '';
    for (let i = 0; i < chunks.length; i++) {
      const outcome: ChunkOutcome = await TranslationService.requestChunk(chunks[i], source, target);
      if (!outcome.ok) {
        return TranslationService.fallback(input, source, target, outcome.code, outcome.error);
      }
      // 段间补空格，避免分块译文粘连
      merged += merged.length > 0 ? ' ' + outcome.text : outcome.text;
    }

    const finalText: string = merged.trim();
    if (finalText.length === 0) {
      return TranslationService.fallback(input, source, target,
        TranslationErrorCode.EMPTY_RESULT, Messages.EMPTY_RESULT);
    }
    return TranslationResult.success(finalText, true, source, target);
  }

  /** 含 CJK → zh-CN 转 en；否则 en 转 zh-CN（与输入法侧原有行为一致）。 */
  static async translateAuto(text: string): Promise<TranslationResult> {
    const input: string = text.trim();
    if (input.length === 0) {
      return TranslationResult.fail(TranslationErrorCode.EMPTY_INPUT, Messages.EMPTY_INPUT);
    }
    const cjk: boolean = TranslationService.hasCjk(input);
    const source: string = cjk ? Constants.AUTO_SRC_CJK : Constants.AUTO_SRC_LATIN;
    const target: string = cjk ? Constants.AUTO_DST_CJK : Constants.AUTO_DST_LATIN;
    return TranslationService.translate(input, source, target);
  }

  /** CJK 判定（沿用输入法侧原有实现，供其它模块复用）。 */
  static hasCjk(text: string): boolean {
    for (let i = 0; i < text.length; i++) {
      const code: number = text.charCodeAt(i);
      if ((code >= 0x4E00 && code <= 0x9FFF) || (code >= 0x3400 && code <= 0x4DBF)) {
        return true;
      }
    }
    return false;
  }

  /** 在线失败后的唯一兜底入口：命中离线词表则返回 online = false。 */
  private static fallback(input: string, source: string, target: string,
                          code: TranslationErrorCode, error: string): TranslationResult {
    const offline: string | null = OfflineDictionary.lookup(input, source, target);
    if (offline !== null) {
      // UI 侧用 Messages.OFFLINE_HIT 作为「非在线翻译」标识
      return TranslationResult.success(offline, false, source, target);
    }
    return TranslationResult.fail(code, error, source, target);
  }

  /** 单段请求：超时判定用前后 Date.now() 差值；finally 里必须 destroy。 */
  private static async requestChunk(text: string, source: string, target: string): Promise<ChunkOutcome> {
    const request = http.createHttp();
    const started: number = Date.now();
    try {
      const body: string = 'client=gtx&sl=' + encodeURIComponent(source) +
        '&tl=' + encodeURIComponent(target) +
        '&dt=t&q=' + encodeURIComponent(text);
      const headers: Record<string, string> = {
        'Content-Type': TranslationService.HEADER_CONTENT_TYPE
      };
      const response = await request.request(Constants.ENDPOINT, {
        method: http.RequestMethod.POST,
        header: headers,
        extraData: body,
        connectTimeout: Constants.TIMEOUT_MS,
        readTimeout: Constants.TIMEOUT_MS,
        expectDataType: http.HttpDataType.STRING
      });
      if (response.responseCode !== 200) {
        return ChunkOutcome.fail(TranslationErrorCode.HTTP_ERROR,
          Messages.httpError(response.responseCode));
      }
      const raw: string = response.result as string;
      return TranslationService.parse(raw);
    } catch (err) {
      const elapsed: number = Date.now() - started;
      if (elapsed >= Constants.TIMEOUT_MS) {
        return ChunkOutcome.fail(TranslationErrorCode.TIMEOUT, Messages.TIMEOUT);
      }
      return ChunkOutcome.fail(TranslationErrorCode.NETWORK_UNAVAILABLE,
        Messages.NETWORK_UNAVAILABLE);
    } finally {
      request.destroy();
    }
  }

  /** 响应形如 [[["译文","原文",null,...]],null,"en",...]，长句分多段需拼接。 */
  private static parse(raw: string): ChunkOutcome {
    let out: string = '';
    try {
      const root: Object = JSON.parse(raw) as Object;
      const top: Object[] = root as Object[];
      const segments: Object[] = top[0] as Object[];
      if (segments.length === 0) {
        return ChunkOutcome.fail(TranslationErrorCode.EMPTY_RESULT, Messages.EMPTY_RESULT);
      }
      for (let i = 0; i < segments.length; i++) {
        const segment: Object[] = segments[i] as Object[];
        if (segment.length === 0) {
          continue;
        }
        const first: Object = segment[0];
        if (typeof first === 'string') {
          out += first as string;
        }
      }
    } catch (err) {
      return ChunkOutcome.fail(TranslationErrorCode.PARSE_ERROR, Messages.PARSE_ERROR);
    }
    const trimmed: string = out.trim();
    if (trimmed.length === 0) {
      return ChunkOutcome.fail(TranslationErrorCode.EMPTY_RESULT, Messages.EMPTY_RESULT);
    }
    return ChunkOutcome.succeed(trimmed);
  }

  /**
   * 超过 CHUNK_LIMIT 才分段：在 。！？.!?\n 处且缓冲 ≥ CHUNK_MIN 时切，
   * 缓冲达到 CHUNK_LIMIT 强制切；末尾余料单独成段。
   */
  private static split(text: string): string[] {
    const chunks: string[] = [];
    if (text.length <= Constants.CHUNK_LIMIT) {
      const single: string = text.trim();
      if (single.length > 0) {
        chunks.push(single);
      }
      return chunks;
    }

    let buffer: string = '';
    for (let i = 0; i < text.length; i++) {
      const ch: string = text.charAt(i);
      buffer += ch;
      const boundary: boolean = Constants.CHUNK_DELIMITERS.indexOf(ch) >= 0;
      if (buffer.length >= Constants.CHUNK_LIMIT ||
          (boundary && buffer.length >= Constants.CHUNK_MIN)) {
        const piece: string = buffer.trim();
        if (piece.length > 0) {
          chunks.push(piece);
        }
        buffer = '';
      }
    }
    const tail: string = buffer.trim();
    if (tail.length > 0) {
      chunks.push(tail);
    }
    return chunks;
  }
}
