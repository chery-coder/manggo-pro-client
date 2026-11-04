/**
 * 语言目录。common/ 零 @kit.* import。
 *
 * Language 保留原有 code / name / badge 三个字段与 common()/others() 分组，
 * 新增 apiCode（翻译接口使用的语言码）。LanguageCatalog 提供统一查询入口。
 */

export class Language {
  code: string;
  name: string;
  badge: string;
  /** 翻译接口使用的语言码，如 zh → zh-CN、en → en */
  apiCode: string;

  constructor(code: string, name: string, badge: string, apiCode: string = '') {
    this.code = code;
    this.name = name;
    this.badge = badge;
    this.apiCode = apiCode;
  }

  static common(): Language[] {
    return LanguageCatalog.common();
  }

  static others(): Language[] {
    return LanguageCatalog.others();
  }
}

/** 8 种语言：code / 显示名 / 徽标 / 接口码。 */
export class LanguageCatalog {
  static common(): Language[] {
    return [
      new Language('zh', '中文（简体）', 'CN', 'zh-CN'),
      new Language('en', 'English', 'GB', 'en'),
      new Language('ja', '日本語', 'JP', 'ja'),
      new Language('ko', '한국어', 'KR', 'ko')
    ];
  }

  static others(): Language[] {
    return [
      new Language('fr', 'Français', 'FR', 'fr'),
      new Language('de', 'Deutsch', 'DE', 'de'),
      new Language('es', 'Español', 'ES', 'es'),
      new Language('ru', 'Русский', 'RU', 'ru')
    ];
  }

  static all(): Language[] {
    const list: Language[] = LanguageCatalog.common();
    const rest: Language[] = LanguageCatalog.others();
    for (let i = 0; i < rest.length; i++) {
      list.push(rest[i]);
    }
    return list;
  }

  static byCode(code: string): Language | null {
    const needle: string = code.trim().toLowerCase();
    const list: Language[] = LanguageCatalog.all();
    for (let i = 0; i < list.length; i++) {
      if (list[i].code.toLowerCase() === needle) {
        return list[i];
      }
    }
    return null;
  }

  /** 兼容旧数据：既接受语言码，也接受显示名。 */
  static byName(name: string): Language | null {
    const needle: string = name.trim().toLowerCase();
    const list: Language[] = LanguageCatalog.all();
    for (let i = 0; i < list.length; i++) {
      if (list[i].name.toLowerCase() === needle || list[i].code.toLowerCase() === needle) {
        return list[i];
      }
    }
    return null;
  }

  /** 按 code / 显示名 / 徽标模糊过滤，空关键字返回全部。 */
  static filter(keyword: string): Language[] {
    const needle: string = keyword.trim().toLowerCase();
    if (needle.length === 0) {
      return LanguageCatalog.all();
    }
    const out: Language[] = [];
    const list: Language[] = LanguageCatalog.all();
    for (let i = 0; i < list.length; i++) {
      const item: Language = list[i];
      if (item.code.toLowerCase().indexOf(needle) >= 0 ||
          item.name.toLowerCase().indexOf(needle) >= 0 ||
          item.badge.toLowerCase().indexOf(needle) >= 0) {
        out.push(item);
      }
    }
    return out;
  }

  /**
   * 应用内语言码 → 接口语言码。
   * 已经是接口码（如 zh-CN / en）时原样返回，保证 translateAuto 与手动选语言共用一套映射。
   */
  static apiCode(code: string): string {
    const found: Language | null = LanguageCatalog.byCode(code);
    if (found !== null && found.apiCode.length > 0) {
      return found.apiCode;
    }
    return code.trim();
  }
}
