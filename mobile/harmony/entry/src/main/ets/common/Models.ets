/**
 * 可持久化的数据模型。common/ 零 @kit.* import，不引第三方库。
 *
 * createdAt 统一用 ISO 8601 UTC 字符串；ID 由时间戳 36 进制 + 随机串生成。
 */

/** 只允许三种基础类型的 JSON 对象，全程使用显式静态类型。 */
export type JsonObject = Record<string, string | number | boolean>;

/** 模型通用工具：ID、时间、JSON 字段读取。 */
export class ModelUtils {
  static newId(): string {
    return Date.now().toString(36) + '-' + Math.random().toString(36).substring(2, 8);
  }

  static nowIso(): string {
    return new Date().toISOString();
  }

  static readString(obj: JsonObject, key: string): string {
    const value: string | number | boolean | undefined = obj[key];
    if (value !== undefined && typeof value === 'string') {
      return value as string;
    }
    return '';
  }

  static readBoolean(obj: JsonObject, key: string, fallback: boolean): boolean {
    const value: string | number | boolean | undefined = obj[key];
    if (value !== undefined && typeof value === 'boolean') {
      return value as boolean;
    }
    return fallback;
  }

  static readNumber(obj: JsonObject, key: string, fallback: number): number {
    const value: string | number | boolean | undefined = obj[key];
    if (value !== undefined && typeof value === 'number') {
      return value as number;
    }
    return fallback;
  }
}

/** 一条翻译历史，语言字段存语言码（如 zh / en），不存显示名。 */
export class HistoryItem {
  id: string = '';
  srcText: string = '';
  dstText: string = '';
  srcLang: string = '';
  dstLang: string = '';
  createdAt: string = '';
  online: boolean = true;

  constructor(id: string = '', srcText: string = '', dstText: string = '',
              srcLang: string = '', dstLang: string = '',
              createdAt: string = '', online: boolean = true) {
    this.id = id;
    this.srcText = srcText;
    this.dstText = dstText;
    this.srcLang = srcLang;
    this.dstLang = dstLang;
    this.createdAt = createdAt;
    this.online = online;
  }

  /** 只在拿到真实译文（在线或离线命中）后调用。 */
  static create(srcText: string, dstText: string, srcLang: string,
                dstLang: string, online: boolean): HistoryItem {
    return new HistoryItem(ModelUtils.newId(), srcText, dstText, srcLang, dstLang,
      ModelUtils.nowIso(), online);
  }

  toJSON(): JsonObject {
    const out: JsonObject = {
      'id': this.id,
      'srcText': this.srcText,
      'dstText': this.dstText,
      'srcLang': this.srcLang,
      'dstLang': this.dstLang,
      'createdAt': this.createdAt,
      'online': this.online
    };
    return out;
  }

  static fromJSON(raw: Object): HistoryItem {
    const obj: JsonObject = raw as JsonObject;
    return new HistoryItem(
      ModelUtils.readString(obj, 'id'),
      ModelUtils.readString(obj, 'srcText'),
      ModelUtils.readString(obj, 'dstText'),
      ModelUtils.readString(obj, 'srcLang'),
      ModelUtils.readString(obj, 'dstLang'),
      ModelUtils.readString(obj, 'createdAt'),
      ModelUtils.readBoolean(obj, 'online', true));
  }
}

/** 一条生词本记录。 */
export class VocabItem {
  id: string = '';
  word: string = '';
  meaning: string = '';
  srcLang: string = '';
  dstLang: string = '';
  createdAt: string = '';

  constructor(id: string = '', word: string = '', meaning: string = '',
              srcLang: string = '', dstLang: string = '', createdAt: string = '') {
    this.id = id;
    this.word = word;
    this.meaning = meaning;
    this.srcLang = srcLang;
    this.dstLang = dstLang;
    this.createdAt = createdAt;
  }

  static create(word: string, meaning: string, srcLang: string, dstLang: string): VocabItem {
    return new VocabItem(ModelUtils.newId(), word, meaning, srcLang, dstLang, ModelUtils.nowIso());
  }

  /** 去重键：(word.trim().toLowerCase(), srcLang)。 */
  static key(word: string, srcLang: string): string {
    return word.trim().toLowerCase() + '|' + srcLang.trim().toLowerCase();
  }

  toJSON(): JsonObject {
    const out: JsonObject = {
      'id': this.id,
      'word': this.word,
      'meaning': this.meaning,
      'srcLang': this.srcLang,
      'dstLang': this.dstLang,
      'createdAt': this.createdAt
    };
    return out;
  }

  static fromJSON(raw: Object): VocabItem {
    const obj: JsonObject = raw as JsonObject;
    return new VocabItem(
      ModelUtils.readString(obj, 'id'),
      ModelUtils.readString(obj, 'word'),
      ModelUtils.readString(obj, 'meaning'),
      ModelUtils.readString(obj, 'srcLang'),
      ModelUtils.readString(obj, 'dstLang'),
      ModelUtils.readString(obj, 'createdAt'));
  }
}
