import { Constants, StoreKeys } from '../common/Constants';
import { TranslateStatus } from '../common/Result';
import { PreferencesService, StoreContext } from '../platform/PreferencesService';
import { PlatformService } from '../platform/PlatformService';
import { AppSettings } from './AppSettings';
import { HistoryStore } from './HistoryStore';
import { VocabStore } from './VocabStore';

/**
 * 启动引导：同步播种默认值 + 异步加载本地数据。
 *
 * seedDefaults() 必须在 UI 首帧之前同步执行，保证 @StorageLink 拿得到初始值；
 * load() 全程 try/catch，失败保留默认值，绝不把异常抛到 UI。
 */
export class StoreBootstrap {
  static seedDefaults(): void {
    AppStorage.setOrCreate(StoreKeys.THEME_DARK, false);
    AppStorage.setOrCreate(StoreKeys.THEME_MODE, 'system');
    AppStorage.setOrCreate(StoreKeys.TTS_ENABLED, false);
    AppStorage.setOrCreate(StoreKeys.CLIPBOARD_TRANSLATE, true);
    AppStorage.setOrCreate(StoreKeys.FLOAT_AUTO_TRANSLATE, false);
    AppStorage.setOrCreate(StoreKeys.FLOAT_ACTIVE, false);
    AppStorage.setOrCreate(StoreKeys.FLOAT_TITLE, 'Manggo 悬浮翻译');
    AppStorage.setOrCreate(StoreKeys.FLOAT_SOURCE, '复制任意文本后，点下方「翻译剪贴板」');
    AppStorage.setOrCreate(StoreKeys.FLOAT_BODY, '已开启悬浮翻译小窗，支持拖拽与完整多行显示');
    AppStorage.setOrCreate(StoreKeys.CLIPBOARD_PROMPT_VISIBLE, false);
    AppStorage.setOrCreate(StoreKeys.IME_ZH_MODE, true);
    AppStorage.setOrCreate(StoreKeys.SRC_LANG, Constants.DEFAULT_SRC_LANG);
    AppStorage.setOrCreate(StoreKeys.DST_LANG, Constants.DEFAULT_DST_LANG);
    AppStorage.setOrCreate(StoreKeys.DEFAULT_DST_LANG, Constants.DEFAULT_DST_LANG);
    AppStorage.setOrCreate(StoreKeys.STATUS, TranslateStatus.IDLE);
    AppStorage.setOrCreate(StoreKeys.INPUT, '');
    AppStorage.setOrCreate(StoreKeys.OUTPUT, '');
    AppStorage.setOrCreate(StoreKeys.ERROR, '');
    AppStorage.setOrCreate(StoreKeys.HISTORY_JSON, '[]');
    AppStorage.setOrCreate(StoreKeys.HISTORY_REV, 0);
    AppStorage.setOrCreate(StoreKeys.VOCAB_JSON, '[]');
    AppStorage.setOrCreate(StoreKeys.VOCAB_REV, 0);
    AppStorage.setOrCreate(StoreKeys.OCR_STATUS, TranslateStatus.IDLE);
    AppStorage.setOrCreate(StoreKeys.ACTIVE_TAB, 0);
  }

  /** 依次读取三个 preferences 数据集并覆盖发布；任何失败都保留 seedDefaults 的值。 */
  static async load(context: StoreContext): Promise<void> {
    try {
      PlatformService.getInstance().setContext(context);
      await PreferencesService.getInstance().init(context);
      await AppSettings.getInstance().init(context);
      await HistoryStore.getInstance().init(context);
      await VocabStore.getInstance().init(context);
    } catch (err) {
      // 本地数据不可用：保留 seedDefaults 播种的默认值，页面仍可正常使用在线翻译
    }
  }
}
