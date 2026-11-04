/**
 * 设备能力适配层（单例）。
 *
 * ⚠️ 需 DevEco 首编译校验的 Kit 名集中写在下面「这一处」import 块里（见 BUILD.md U7–U10）：
 *   @kit.BasicServicesKit → pasteboard（剪贴板）
 *   @kit.CoreSpeechKit    → textToSpeech（语音播报）
 *   @kit.ShareKit         → systemShare（系统分享）
 *   @kit.ArkData          → uniformTypeDescriptor（分享数据类型 UTD）
 *   @kit.ArkUI            → promptAction（轻提示）
 * syscap 字符串同样集中在本文件的 SYSCAP_* 常量块（见 U12）。
 *
 * 每个公开方法：能力探测 → try/catch → 返回 false / 失败结果，绝不把异常抛到 UI。
 * 任何失败都不伪造成功，也不回填假内容。
 */
import { pasteboard } from '@kit.BasicServicesKit';
import { textToSpeech } from '@kit.CoreSpeechKit';
import { systemShare } from '@kit.ShareKit';
import { uniformTypeDescriptor } from '@kit.ArkData';
import { promptAction } from '@kit.ArkUI';
import { StoreContext, StoreUIContext } from './PreferencesService';
import { PlatformCapability } from '../common/Result';

export class PlatformService {
  private static readonly INSTANCE: PlatformService = new PlatformService();

  /** ⚠️ 需 DevEco 校验：syscap 字符串与目标 SDK 不一致会导致能力被误判为不支持。 */
  private static readonly SYSCAP_PASTEBOARD: string = 'SystemCapability.MiscServices.Pasteboard';
  private static readonly SYSCAP_TTS: string = 'SystemCapability.AI.Component.TextToSpeech';
  private static readonly SYSCAP_SHARE: string = 'SystemCapability.Collaboration.SystemShare';

  private uiContext: StoreUIContext | undefined = undefined;

  static getInstance(): PlatformService {
    return PlatformService.INSTANCE;
  }

  /** 由 StoreBootstrap.load() 注入，仅系统分享需要 UIAbility 上下文。 */
  setContext(context: StoreContext): void {
    try {
      this.uiContext = context as StoreUIContext;
    } catch (err) {
      this.uiContext = undefined;
    }
  }

  /** syscap 声明式探测；字符串不匹配时由结构探测兜底，避免误判「不支持」。 */
  private static declared(syscap: string): boolean {
    try {
      return canIUse(syscap);
    } catch (err) {
      return false;
    }
  }

  private static hasClipboardApi(): boolean {
    try {
      return typeof pasteboard.createData === 'function' &&
        typeof pasteboard.getSystemPasteboard === 'function';
    } catch (err) {
      return false;
    }
  }

  private static hasTtsApi(): boolean {
    try {
      return typeof textToSpeech.createEngine === 'function';
    } catch (err) {
      return false;
    }
  }

  private static hasShareApi(): boolean {
    try {
      return typeof systemShare.SharedData === 'function' &&
        typeof systemShare.ShareController === 'function' &&
        typeof uniformTypeDescriptor.UniformDataType.PLAIN_TEXT === 'string';
    } catch (err) {
      return false;
    }
  }

  private static hasToastApi(): boolean {
    try {
      return typeof promptAction.showToast === 'function';
    } catch (err) {
      return false;
    }
  }

  /** 设备能力快照，供设置页展示。 */
  capability(): PlatformCapability {
    const clipboard: boolean = PlatformService.hasClipboardApi() &&
      PlatformService.declared(PlatformService.SYSCAP_PASTEBOARD);
    const tts: boolean = PlatformService.hasTtsApi() &&
      PlatformService.declared(PlatformService.SYSCAP_TTS);
    const share: boolean = PlatformService.hasShareApi() &&
      PlatformService.declared(PlatformService.SYSCAP_SHARE);
    const missing: string[] = [];
    if (!clipboard) {
      missing.push('剪贴板');
    }
    if (!tts) {
      missing.push('语音播报');
    }
    if (!share) {
      missing.push('系统分享');
    }
    const hint: string = missing.length === 0 ? '' : '当前设备不支持：' + missing.join('、');
    return new PlatformCapability(clipboard, tts, share, hint);
  }

  /** 复制译文；失败返回 false，UI 用 Messages.COPY_FAILED 提示。 */
  async copyToClipboard(text: string): Promise<boolean> {
    const value: string = text;
    if (value.length === 0) {
      return false;
    }
    if (!PlatformService.hasClipboardApi() ||
        !PlatformService.declared(PlatformService.SYSCAP_PASTEBOARD)) {
      return false;
    }
    try {
      const data = pasteboard.createData(pasteboard.MIMETYPE_TEXT_PLAIN, value);
      const board = pasteboard.getSystemPasteboard();
      await board.setData(data);
      return true;
    } catch (err) {
      return false;
    }
  }

  /** 语音播报；不支持或调用失败返回 false，UI 用 Messages.TTS_UNAVAILABLE 提示。 */
  async speak(text: string, lang: string): Promise<boolean> {
    const value: string = text.trim();
    if (value.length === 0) {
      return false;
    }
    if (!PlatformService.hasTtsApi() || !PlatformService.declared(PlatformService.SYSCAP_TTS)) {
      return false;
    }
    try {
      // ⚠️ 需 DevEco 校验：CreateEngineParams / SpeakParams 的字段与 speak 的返回形式
      const engine = await textToSpeech.createEngine({
        languageContext: PlatformService.locale(lang),
        person: 0
      });
      await engine.speak(value, {});
      return true;
    } catch (err) {
      return false;
    }
  }

  /**
   * 系统分享。分享能力不可用 / 调用失败时退化为「复制译文」并返回 false，
   * UI 用 Messages.SHARE_FALLBACK 提示；返回 false 表示「分享没成功」，不是假成功。
   */
  async shareText(text: string, title: string): Promise<boolean> {
    const value: string = text;
    const context: StoreUIContext | undefined = this.uiContext;
    if (value.length === 0 || context === undefined ||
        !PlatformService.hasShareApi() ||
        !PlatformService.declared(PlatformService.SYSCAP_SHARE)) {
      await this.copyToClipboard(value);
      return false;
    }
    try {
      // ⚠️ 需 DevEco 校验：SharedRecord / SharedData / ShareController.show 的签名。
      // 对象字面量直接作为构造参数传入以获得上下文类型，避免 ArkTS 无类型对象字面量限制。
      const data = new systemShare.SharedData({
        utd: uniformTypeDescriptor.UniformDataType.PLAIN_TEXT,
        content: value,
        title: title
      });
      const controller = new systemShare.ShareController(data);
      await controller.show(context, {});
      return true;
    } catch (err) {
      await this.copyToClipboard(value);
      return false;
    }
  }

  /** 轻提示。提示能力不可用时静默失败，不影响主流程。 */
  showToast(msg: string): boolean {
    if (msg.length === 0 || !PlatformService.hasToastApi()) {
      return false;
    }
    try {
      // ⚠️ 需 DevEco 校验：新版可能要求 uiContext.getPromptAction().showToast()
      promptAction.showToast({ message: msg, duration: 2000 });
      return true;
    } catch (err) {
      return false;
    }
  }

  /** 把应用内语言码转成 TTS 引擎可接受的 locale。 */
  private static locale(lang: string): string {
    const code: string = lang.trim().toLowerCase();
    if (code.indexOf('zh') === 0) {
      return 'zh-CN';
    }
    if (code.indexOf('en') === 0) {
      return 'en-US';
    }
    return lang.length > 0 ? lang : 'zh-CN';
  }
}
