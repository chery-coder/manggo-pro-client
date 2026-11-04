/**
 * 离线词表兜底。
 *
 * 词条与 normalize() 从 inputmethod/KeyboardTranslator.ets 原样搬出（14 条双向词表），
 * 仅供「在线翻译失败」时使用；命中结果必须标注 online = false，不得冒充在线译文。
 * 仅 zh ↔ en 生效，其它语言对一律返回 null。
 */
export class OfflineDictionary {
  private static readonly ZH_TO_EN: Map<string, string> = new Map<string, string>([
    ['你好', 'Hello'],
    ['你好，世界', 'Hello, world'],
    ['你好世界', 'Hello world'],
    ['早上好', 'Good morning'],
    ['晚安', 'Good night'],
    ['谢谢', 'Thank you'],
    ['谢谢你的帮助', 'Thank you for your help'],
    ['今天天气真好', 'The weather is nice today'],
    ['请帮我翻译这段', 'Please translate this for me'],
    ['我们几点见面', 'What time shall we meet'],
    ['多少钱', 'How much is it?'],
    ['我不明白', 'I don\'t understand'],
    ['再见', 'Goodbye'],
    ['好久不见', 'Long time no see']
  ]);

  private static readonly EN_TO_ZH: Map<string, string> = new Map<string, string>();

  /** 去掉首尾空白并去掉结尾的英文标点，转小写。 */
  static normalize(input: string): string {
    let text: string = input.trim().toLowerCase();
    while (text.length > 0 && '.,!?'.indexOf(text.charAt(text.length - 1)) >= 0) {
      text = text.substring(0, text.length - 1);
    }
    return text;
  }

  private static reverseMap(): Map<string, string> {
    if (OfflineDictionary.EN_TO_ZH.size === 0) {
      OfflineDictionary.ZH_TO_EN.forEach((en: string, zh: string) => {
        OfflineDictionary.EN_TO_ZH.set(OfflineDictionary.normalize(en), zh);
      });
    }
    return OfflineDictionary.EN_TO_ZH;
  }

  /** 把 zh / zh-CN / en / en-US 等写法归一成 zh / en。 */
  private static lang(code: string): string {
    const normalized: string = code.trim().toLowerCase();
    if (normalized.indexOf('zh') === 0) {
      return 'zh';
    }
    if (normalized.indexOf('en') === 0) {
      return 'en';
    }
    return normalized;
  }

  /** 仅 zh↔en 生效；其它语言对返回 null。 */
  static lookup(text: string, from: string, to: string): string | null {
    const source: string = OfflineDictionary.lang(from);
    const target: string = OfflineDictionary.lang(to);
    let zhToEn: boolean;
    if (source === 'zh' && target === 'en') {
      zhToEn = true;
    } else if (source === 'en' && target === 'zh') {
      zhToEn = false;
    } else {
      return null;
    }

    const input: string = text.trim();
    if (input.length === 0) {
      return null;
    }

    if (zhToEn) {
      const hit: string | undefined = OfflineDictionary.ZH_TO_EN.get(input);
      if (hit !== undefined) {
        return hit;
      }
      const replaced: string | undefined = OfflineDictionary.ZH_TO_EN.get(input.replace('，', ','));
      return replaced !== undefined ? replaced : null;
    }

    const found: string | undefined =
      OfflineDictionary.reverseMap().get(OfflineDictionary.normalize(input));
    return found !== undefined ? found : null;
  }
}
