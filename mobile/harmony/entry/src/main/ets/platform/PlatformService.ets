/**
 * 设备能力适配层（单例）。
 *
 * 集中承载所有 @kit.* 平台能力：
 *   @kit.BasicServicesKit → pasteboard（剪贴板读写与变化轻探测）
 *   @kit.CoreSpeechKit    → textToSpeech（语音播报）
 *   @kit.ShareKit         → systemShare（系统分享）
 *   @kit.ArkData          → uniformTypeDescriptor（分享数据类型 UTD）
 *   @kit.ArkUI            → promptAction / window（轻提示与全局悬浮翻译小窗）
 *   @kit.IMEKit           → inputMethod（点击空白收起软键盘）
 */
import { pasteboard } from '@kit.BasicServicesKit';
import { textToSpeech } from '@kit.CoreSpeechKit';
import { systemShare } from '@kit.ShareKit';
import { uniformTypeDescriptor } from '@kit.ArkData';
import { promptAction, window } from '@kit.ArkUI';
import { inputMethod } from '@kit.IMEKit';
import { StoreContext, StoreUIContext } from './PreferencesService';
import { PlatformCapability } from '../common/Result';
import { StoreKeys } from '../common/Constants';

export class PlatformService {
  private static readonly INSTANCE: PlatformService = new PlatformService();

  private static readonly SYSCAP_PASTEBOARD: string = 'SystemCapability.MiscServices.Pasteboard';
  private static readonly SYSCAP_TTS: string = 'SystemCapability.AI.Component.TextToSpeech';
  private static readonly SYSCAP_SHARE: string = 'SystemCapability.Collaboration.SystemShare';

  private uiContext: StoreUIContext | undefined = undefined;
  private windowStage: window.WindowStage | undefined = undefined;
  private floatWindow: window.Window | undefined = undefined;
  private floatPosX: number = 48;
  private floatPosY: number = 180;
  private clipboardSeq: number = 0;
  private lastSeenClipboardSeq: number = 0;
  private suppressNextClipUpdate: boolean = false;
  private clipboardWatcherRegistered: boolean = false;

  static getInstance(): PlatformService {
    return PlatformService.INSTANCE;
  }

  /** 由 StoreBootstrap.load() 注入，用于分享与悬浮窗创建。 */
  setContext(context: StoreContext): void {
    try {
      this.uiContext = context as StoreUIContext;
    } catch (err) {
      this.uiContext = undefined;
    }
  }

  /** 由 EntryAbility.onWindowStageCreate() 注入，供应用内子窗悬浮兜底。 */
  setWindowStage(stage: window.WindowStage): void {
    this.windowStage = stage;
  }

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

  // ---------------- 剪贴板读写与变化轻探测 ----------------

  /** 复制译文并同步内部 changeCount，避免回到前台触发自复制询问。 */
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
      this.suppressNextClipUpdate = true;
      await board.setData(data);
      this.syncClipboardChangeCount();
      return true;
    } catch (err) {
      this.suppressNextClipUpdate = false;
      return false;
    }
  }

  /** 注册系统剪贴板变化监听（API 9+ 通用，仅递增序号不读取正文）。 */
  private ensureClipboardWatcher(): void {
    if (this.clipboardWatcherRegistered || !PlatformService.hasClipboardApi()) {
      return;
    }
    try {
      const board = pasteboard.getSystemPasteboard();
      board.on('update', () => {
        if (this.suppressNextClipUpdate) {
          this.suppressNextClipUpdate = false;
          return;
        }
        this.clipboardSeq += 1;
      });
      this.clipboardWatcherRegistered = true;
    } catch (err) {
      // 忽略低版本兼容异常
    }
  }

  /** 同步当前剪贴板序号基线，不读取正文内容。 */
  syncClipboardChangeCount(): void {
    this.ensureClipboardWatcher();
    this.lastSeenClipboardSeq = this.clipboardSeq;
  }

  /**
   * 仅检查剪贴板是否发生了外部更新且存在内容，不主动读取正文，避免骚扰权限弹窗。
   */
  async peekClipboardChanged(): Promise<boolean> {
    if (!PlatformService.hasClipboardApi() ||
        !PlatformService.declared(PlatformService.SYSCAP_PASTEBOARD)) {
      return false;
    }
    this.ensureClipboardWatcher();
    if (this.clipboardSeq === this.lastSeenClipboardSeq) {
      return false;
    }
    this.lastSeenClipboardSeq = this.clipboardSeq;
    try {
      const board = pasteboard.getSystemPasteboard();
      const hasData: boolean = await board.hasData();
      return hasData;
    } catch (err) {
      return false;
    }
  }

  /** 切回前台时检测外部剪贴板变化；开启询问开关时发布顶部横幅状态。 */
  async checkClipboardOnForeground(enabled: boolean): Promise<void> {
    if (!enabled) {
      return;
    }
    const changed: boolean = await this.peekClipboardChanged();
    if (changed) {
      AppStorage.setOrCreate(StoreKeys.CLIPBOARD_PROMPT_VISIBLE, true);
    }
  }

  /** 用户主动点击「翻译」后读取剪贴板纯文本。 */
  async readClipboardText(): Promise<string> {
    if (!PlatformService.hasClipboardApi() ||
        !PlatformService.declared(PlatformService.SYSCAP_PASTEBOARD)) {
      return '';
    }
    try {
      const board = pasteboard.getSystemPasteboard();
      const data = await board.getData();
      const text: string = data.getPrimaryText();
      this.syncClipboardChangeCount();
      return text.trim();
    } catch (err) {
      return '';
    }
  }

  // ---------------- 全局悬浮翻译小窗 ----------------

  isFloatingWindowActive(): boolean {
    return this.floatWindow !== undefined;
  }

  async startFloatingWindow(): Promise<boolean> {
    if (this.floatWindow !== undefined) {
      try {
        await this.floatWindow.showWindow();
      } catch (err) {
      }
      AppStorage.setOrCreate(StoreKeys.FLOAT_ACTIVE, true);
      return true;
    }

    let win: window.Window | undefined = undefined;
    // 优先尝试系统级悬浮窗 TYPE_FLOAT；若设备未授悬浮窗权限则平滑降级为应用悬浮子窗
    if (this.uiContext !== undefined) {
      try {
        const cfg: window.Configuration = {
          name: 'manggo_float_translator',
          windowType: window.WindowType.TYPE_FLOAT,
          ctx: this.uiContext
        };
        win = await window.createWindow(cfg);
      } catch (err) {
        win = undefined;
      }
    }
    if (win === undefined && this.windowStage !== undefined) {
      try {
        win = await this.windowStage.createSubWindow('manggo_float_translator');
      } catch (err) {
        win = undefined;
      }
    }
    if (win === undefined) {
      AppStorage.setOrCreate(StoreKeys.FLOAT_ACTIVE, false);
      return false;
    }

    try {
      this.floatWindow = win;
      await win.resize(840, 480);
      await win.moveWindowTo(this.floatPosX, this.floatPosY);
      await win.setUIContent('pages/FloatingTranslatorPage');
      win.setWindowBackgroundColor('#00000000');
      await win.showWindow();
      AppStorage.setOrCreate(StoreKeys.FLOAT_ACTIVE, true);
      return true;
    } catch (err) {
      await this.stopFloatingWindow();
      return false;
    }
  }

  async stopFloatingWindow(): Promise<void> {
    const win: window.Window | undefined = this.floatWindow;
    this.floatWindow = undefined;
    AppStorage.setOrCreate(StoreKeys.FLOAT_ACTIVE, false);
    if (win !== undefined) {
      try {
        await win.destroyWindow();
      } catch (err) {
      }
    }
  }

  async moveFloatingWindowBy(dxPx: number, dyPx: number): Promise<void> {
    const win: window.Window | undefined = this.floatWindow;
    if (win === undefined) {
      return;
    }
    this.floatPosX = Math.max(0, Math.round(this.floatPosX + dxPx));
    this.floatPosY = Math.max(40, Math.round(this.floatPosY + dyPx));
    try {
      await win.moveWindowTo(this.floatPosX, this.floatPosY);
    } catch (err) {
    }
  }

  async setFloatingCollapsed(collapsed: boolean): Promise<void> {
    const win: window.Window | undefined = this.floatWindow;
    if (win === undefined) {
      return;
    }
    try {
      if (collapsed) {
        await win.resize(156, 156);
      } else {
        await win.resize(840, 480);
      }
    } catch (err) {
    }
  }

  updateFloatingContent(title: string, source: string, body: string): void {
    AppStorage.setOrCreate(StoreKeys.FLOAT_TITLE, title);
    AppStorage.setOrCreate(StoreKeys.FLOAT_SOURCE, source);
    AppStorage.setOrCreate(StoreKeys.FLOAT_BODY, body);
  }

  /** 点击页面空白处时主动收起系统软键盘。 */
  dismissKeyboard(): void {
    try {
      const controller = inputMethod.getController();
      void controller.stopInputSession();
    } catch (err) {
    }
  }

  // ---------------- TTS / 分享 / 轻提示 ----------------

  async speak(text: string, lang: string): Promise<boolean> {
    const value: string = text.trim();
    if (value.length === 0) {
      return false;
    }
    if (!PlatformService.hasTtsApi() || !PlatformService.declared(PlatformService.SYSCAP_TTS)) {
      return false;
    }
    try {
      const initParams: textToSpeech.CreateEngineParams = {
        language: PlatformService.locale(lang),
        person: 0,
        online: 1
      };
      const engine: textToSpeech.TextToSpeechEngine = await textToSpeech.createEngine(initParams);
      const speakParams: textToSpeech.SpeakParams = {
        requestId: Date.now().toString()
      };
      engine.speak(value, speakParams);
      return true;
    } catch (err) {
      return false;
    }
  }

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

  showToast(msg: string): boolean {
    if (msg.length === 0 || !PlatformService.hasToastApi()) {
      return false;
    }
    try {
      promptAction.showToast({ message: msg, duration: 2000 });
      return true;
    } catch (err) {
      return false;
    }
  }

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
