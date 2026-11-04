import { Constants, StoreKeys } from '../common/Constants';
import { PreferencesService, StoreContext, PrefValue } from '../platform/PreferencesService';

/**
 * 应用设置（单例）。
 *
 * 本类是 AppStorage 中 manggo_theme_dark / manggo_tts_enabled / manggo_src_lang /
 * manggo_dst_lang / manggo_default_dst_lang 五个键的唯一写入方。
 * 每次写：preferences 的 put + flush，再 AppStorage.setOrCreate 发布。
 * 语言相关字段一律存「语言码」，废弃旧 srcLang / dstLang（存显示名）的写法。
 */
export class AppSettings {
  private static readonly INSTANCE: AppSettings = new AppSettings();

  private dark: boolean = false;
  private tts: boolean = false;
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
      const darkValue: PrefValue = await service.get(StoreKeys.THEME_DARK, false);
      const ttsValue: PrefValue = await service.get(StoreKeys.TTS_ENABLED, false);
      const srcValue: PrefValue = await service.get(StoreKeys.SRC_LANG, Constants.DEFAULT_SRC_LANG);
      const dstValue: PrefValue = await service.get(StoreKeys.DST_LANG, Constants.DEFAULT_DST_LANG);
      const defValue: PrefValue = await service.get(StoreKeys.DEFAULT_DST_LANG,
        Constants.DEFAULT_DST_LANG);

      this.dark = PreferencesService.asBoolean(darkValue, false);
      this.tts = PreferencesService.asBoolean(ttsValue, false);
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

  isTtsEnabled(): boolean {
    return this.tts;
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

  async setDark(value: boolean): Promise<boolean> {
    this.dark = value;
    const saved: boolean = await this.write(StoreKeys.THEME_DARK, value);
    AppStorage.setOrCreate(StoreKeys.THEME_DARK, value);
    return saved;
  }

  async setTtsEnabled(value: boolean): Promise<boolean> {
    this.tts = value;
    const saved: boolean = await this.write(StoreKeys.TTS_ENABLED, value);
    AppStorage.setOrCreate(StoreKeys.TTS_ENABLED, value);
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

  /**
   * 设置默认目标语言：同时更新「当前目标语言」与「下次启动默认值」。
   *
   * 只写 DEFAULT_DST_LANG 会让设置页的这个开关变成空操作——init() 恢复的是
   * StoreKeys.DST_LANG，从不拿 defaultDst 覆盖 dst。同步写两个键后，当前会话
   * 立即生效，下次启动又由 preferences 里的 DST_LANG 恢复，语义才自洽。
   */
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

  private async write(key: string, value: PrefValue): Promise<boolean> {
    try {
      return await PreferencesService.getInstance().set(key, value);
    } catch (err) {
      return false;
    }
  }

  private publishAll(): void {
    AppStorage.setOrCreate(StoreKeys.THEME_DARK, this.dark);
    AppStorage.setOrCreate(StoreKeys.TTS_ENABLED, this.tts);
    AppStorage.setOrCreate(StoreKeys.SRC_LANG, this.src);
    AppStorage.setOrCreate(StoreKeys.DST_LANG, this.dst);
    AppStorage.setOrCreate(StoreKeys.DEFAULT_DST_LANG, this.defaultDst);
  }
}
