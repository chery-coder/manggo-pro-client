import { Constants, StoreKeys } from '../common/Constants';
import { PreferencesService, StoreContext, PrefValue } from '../platform/PreferencesService';

/**
 * 应用设置（单例）。
 *
 * 统一管理深色外观模式（system / light / dark）、语音播报、剪贴板翻译询问、
 * 悬浮小窗自动翻译与默认语言对；每次变更同步写入 preferences 与 AppStorage。
 */
export class AppSettings {
  private static readonly INSTANCE: AppSettings = new AppSettings();

  private themeMode: string = 'system';
  private systemDark: boolean = false;
  private dark: boolean = false;
  private tts: boolean = false;
  private clipboardTranslate: boolean = true;
  private floatAutoTranslate: boolean = false;
  private src: string = Constants.DEFAULT_SRC_LANG;
  private dst: string = Constants.DEFAULT_DST_LANG;
  private defaultDst: string = Constants.DEFAULT_DST_LANG;
  private persistent: boolean = false;

  static getInstance(): AppSettings {
    return AppSettings.INSTANCE;
  }

  async init(context: StoreContext): Promise<boolean> {
    const service: PreferencesService = PreferencesService.getInstance();
    this.persistent = await service.init(context);
    try {
      const modeValue: PrefValue = await service.get(StoreKeys.THEME_MODE, '');
      const legacyDarkValue: PrefValue = await service.get(StoreKeys.THEME_DARK, false);
      const ttsValue: PrefValue = await service.get(StoreKeys.TTS_ENABLED, false);
      const clipValue: PrefValue = await service.get(StoreKeys.CLIPBOARD_TRANSLATE, true);
      const floatAutoValue: PrefValue = await service.get(StoreKeys.FLOAT_AUTO_TRANSLATE, false);
      const srcValue: PrefValue = await service.get(StoreKeys.SRC_LANG, Constants.DEFAULT_SRC_LANG);
      const dstValue: PrefValue = await service.get(StoreKeys.DST_LANG, Constants.DEFAULT_DST_LANG);
      const defValue: PrefValue = await service.get(StoreKeys.DEFAULT_DST_LANG,
        Constants.DEFAULT_DST_LANG);

      const savedMode: string = PreferencesService.asString(modeValue, '');
      if (savedMode === 'system' || savedMode === 'light' || savedMode === 'dark') {
        this.themeMode = savedMode;
      } else if (PreferencesService.asBoolean(legacyDarkValue, false)) {
        this.themeMode = 'dark';
      } else {
        this.themeMode = 'system';
      }
      this.dark = this.resolveDark();
      this.tts = PreferencesService.asBoolean(ttsValue, false);
      this.clipboardTranslate = PreferencesService.asBoolean(clipValue, true);
      this.floatAutoTranslate = PreferencesService.asBoolean(floatAutoValue, false);
      this.src = PreferencesService.asString(srcValue, Constants.DEFAULT_SRC_LANG);
      this.dst = PreferencesService.asString(dstValue, Constants.DEFAULT_DST_LANG);
      this.defaultDst = PreferencesService.asString(defValue, Constants.DEFAULT_DST_LANG);
    } catch (err) {
      // 读取异常时保留默认值，不抛到 UI
    }
    this.publishAll();
    return this.persistent;
  }

  isPersistent(): boolean {
    return this.persistent;
  }

  isDark(): boolean {
    return this.dark;
  }

  getThemeMode(): string {
    return this.themeMode;
  }

  isTtsEnabled(): boolean {
    return this.tts;
  }

  isClipboardTranslateEnabled(): boolean {
    return this.clipboardTranslate;
  }

  isFloatAutoTranslate(): boolean {
    return this.floatAutoTranslate;
  }

  srcLang(): string {
    return this.src;
  }

  dstLang(): string {
    return this.dst;
  }

  defaultDstLang(): string {
    return this.defaultDst;
  }

  setSystemDark(isDark: boolean): void {
    this.systemDark = isDark;
    const resolved: boolean = this.resolveDark();
    if (resolved !== this.dark) {
      this.dark = resolved;
      AppStorage.setOrCreate(StoreKeys.THEME_DARK, this.dark);
    }
  }

  async setThemeMode(mode: string): Promise<boolean> {
    const normalized: string = (mode === 'light' || mode === 'dark') ? mode : 'system';
    this.themeMode = normalized;
    this.dark = this.resolveDark();
    const savedMode: boolean = await this.write(StoreKeys.THEME_MODE, normalized);
    const savedDark: boolean = await this.write(StoreKeys.THEME_DARK, this.dark);
    AppStorage.setOrCreate(StoreKeys.THEME_MODE, normalized);
    AppStorage.setOrCreate(StoreKeys.THEME_DARK, this.dark);
    return savedMode && savedDark;
  }

  async setDark(value: boolean): Promise<boolean> {
    return this.setThemeMode(value ? 'dark' : 'light');
  }

  async setTtsEnabled(value: boolean): Promise<boolean> {
    this.tts = value;
    const saved: boolean = await this.write(StoreKeys.TTS_ENABLED, value);
    AppStorage.setOrCreate(StoreKeys.TTS_ENABLED, value);
    return saved;
  }

  async setClipboardTranslateEnabled(value: boolean): Promise<boolean> {
    this.clipboardTranslate = value;
    const saved: boolean = await this.write(StoreKeys.CLIPBOARD_TRANSLATE, value);
    AppStorage.setOrCreate(StoreKeys.CLIPBOARD_TRANSLATE, value);
    return saved;
  }

  async setFloatAutoTranslate(value: boolean): Promise<boolean> {
    this.floatAutoTranslate = value;
    const saved: boolean = await this.write(StoreKeys.FLOAT_AUTO_TRANSLATE, value);
    AppStorage.setOrCreate(StoreKeys.FLOAT_AUTO_TRANSLATE, value);
    return saved;
  }

  async setLangPair(src: string, dst: string): Promise<boolean> {
    const source: string = src.trim();
    const target: string = dst.trim();
    if (source.length === 0 || target.length === 0) {
      return false;
    }
    this.src = source;
    this.dst = target;
    const first: boolean = await this.write(StoreKeys.SRC_LANG, source);
    const second: boolean = await this.write(StoreKeys.DST_LANG, target);
    AppStorage.setOrCreate(StoreKeys.SRC_LANG, source);
    AppStorage.setOrCreate(StoreKeys.DST_LANG, target);
    return first && second;
  }

  async setDefaultDstLang(code: string): Promise<boolean> {
    const value: string = code.trim();
    if (value.length === 0) {
      return false;
    }
    this.defaultDst = value;
    this.dst = value;
    const savedDefault: boolean = await this.write(StoreKeys.DEFAULT_DST_LANG, value);
    const savedCurrent: boolean = await this.write(StoreKeys.DST_LANG, value);
    AppStorage.setOrCreate(StoreKeys.DEFAULT_DST_LANG, value);
    AppStorage.setOrCreate(StoreKeys.DST_LANG, value);
    return savedDefault && savedCurrent;
  }

  private resolveDark(): boolean {
    if (this.themeMode === 'dark') {
      return true;
    }
    if (this.themeMode === 'light') {
      return false;
    }
    return this.systemDark;
  }

  private async write(key: string, value: PrefValue): Promise<boolean> {
    try {
      return await PreferencesService.getInstance().set(key, value);
    } catch (err) {
      return false;
    }
  }

  private publishAll(): void {
    AppStorage.setOrCreate(StoreKeys.THEME_MODE, this.themeMode);
    AppStorage.setOrCreate(StoreKeys.THEME_DARK, this.dark);
    AppStorage.setOrCreate(StoreKeys.TTS_ENABLED, this.tts);
    AppStorage.setOrCreate(StoreKeys.CLIPBOARD_TRANSLATE, this.clipboardTranslate);
    AppStorage.setOrCreate(StoreKeys.FLOAT_AUTO_TRANSLATE, this.floatAutoTranslate);
    AppStorage.setOrCreate(StoreKeys.SRC_LANG, this.src);
    AppStorage.setOrCreate(StoreKeys.DST_LANG, this.dst);
    AppStorage.setOrCreate(StoreKeys.DEFAULT_DST_LANG, this.defaultDst);
  }
}
