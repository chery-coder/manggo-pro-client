import { Constants } from '../common/Constants';
import { TranslationResult } from '../common/Result';
import { OfflineDictionary } from '../services/OfflineDictionary';
import { TranslationService } from '../services/TranslationService';

/**
 * 一次翻译的结果。online === false 表示命中本地词表兜底。
 * 保持原有公开结构与字段名，供 pages/KeyboardPanel.ets 直接使用。
 */
export class KeyboardTranslation {
  text: string;
  online: boolean;

  constructor(text: string, online: boolean) {
    this.text = text;
    this.online = online;
  }
}

/**
 * 输入法侧的薄适配层。
 *
 * 公开签名 translate(text): Promise<KeyboardTranslation | null> 保持不变，
 * 内部改为委托 App 侧共用的 TranslationService.translateAuto() + OfflineDictionary：
 * CJK 自动判向、>1800 字分块、分块响应拼接、14 条双向离线词表全部由服务层提供，
 * 本文件不再重复实现 http 调用，也不再引入任何 Kit 依赖。
 */
export class KeyboardTranslator {
  static async translate(text: string): Promise<KeyboardTranslation | null> {
    const input: string = text.trim();
    if (input.length === 0) {
      return null;
    }

    const result: TranslationResult = await TranslationService.translateAuto(input);
    if (result.ok && result.text.length > 0) {
      return new KeyboardTranslation(result.text, result.online);
    }

    // 服务层已尝试过词表；这里再按方向兜底一次，保持旧版「最后查词表」的行为，
    // 仍然只返回真实命中的词条，绝不返回原文或占位串。
    const offline: string | null = KeyboardTranslator.fallbackLookup(input);
    if (offline !== null) {
      return new KeyboardTranslation(offline, false);
    }
    return null;
  }

  private static fallbackLookup(text: string): string | null {
    const cjk: boolean = TranslationService.hasCjk(text);
    const source: string = cjk ? Constants.AUTO_SRC_CJK : Constants.AUTO_SRC_LATIN;
    const target: string = cjk ? Constants.AUTO_DST_CJK : Constants.AUTO_DST_LATIN;
    return OfflineDictionary.lookup(text, source, target);
  }
}
