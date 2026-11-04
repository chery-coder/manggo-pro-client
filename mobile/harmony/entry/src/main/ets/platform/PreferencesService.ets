/**
 * 本地持久化适配层。
 *
 * ⚠️ 需 DevEco 首编译校验（见 BUILD.md U6）：
 *   import { preferences } from '@kit.ArkData'
 *   preferences.getPreferences(context, 'manggo_store') 重载若已废弃，
 *   改为 preferences.getPreferences(context, { name: 'manggo_store' } as preferences.Options)。
 *
 * 该 Kit 名与上下文类型集中在本文件，services/ 不直接 import @kit.ArkData。
 * 能力探测即 init() 本身：getPreferences 失败时退化为内存态，绝不把异常抛到 UI。
 */
import { preferences } from '@kit.ArkData';
import { common } from '@kit.AbilityKit';

/** 供 services/ 使用的上下文类型（避免在 services/ 出现任何 @kit.* import）。 */
export type StoreContext = common.Context;
/** 系统分享需要的 UIAbility 上下文类型。 */
export type StoreUIContext = common.UIAbilityContext;
/** 允许写入 preferences 的基础值类型。 */
export type PrefValue = string | number | boolean;

export class PreferencesService {
  private static readonly INSTANCE: PreferencesService = new PreferencesService();
  private static readonly STORE_NAME: string = 'manggo_store';

  private store: preferences.Preferences | undefined = undefined;
  private memory: Map<string, PrefValue> = new Map<string, PrefValue>();
  private persistent: boolean = false;

  static getInstance(): PreferencesService {
    return PreferencesService.INSTANCE;
  }

  /** 返回是否可用磁盘持久化；失败时保留内存态。 */
  async init(context: StoreContext): Promise<boolean> {
    if (this.store !== undefined) {
      return this.persistent;
    }
    try {
      const opened: preferences.Preferences =
        await preferences.getPreferences(context, PreferencesService.STORE_NAME);
      this.store = opened;
      this.persistent = true;
      return true;
    } catch (err) {
      this.store = undefined;
      this.persistent = false;
      return false;
    }
  }

  isPersistent(): boolean {
    return this.persistent && this.store !== undefined;
  }

  /** 读值；持久化不可用时读内存态，再不行返回 fallback。 */
  async get(key: string, fallback: PrefValue): Promise<PrefValue> {
    const store: preferences.Preferences | undefined = this.store;
    if (store === undefined) {
      const cached: PrefValue | undefined = this.memory.get(key);
      return cached !== undefined ? cached : fallback;
    }
    try {
      const raw: Object = await store.get(key, fallback);
      if (typeof raw === 'string') {
        return raw as string;
      }
      if (typeof raw === 'number') {
        return raw as number;
      }
      if (typeof raw === 'boolean') {
        return raw as boolean;
      }
      return fallback;
    } catch (err) {
      const cached: PrefValue | undefined = this.memory.get(key);
      return cached !== undefined ? cached : fallback;
    }
  }

  /** 写值：put + flush；任何一步失败都返回 false，由调用方提示「本地存储不可用」。 */
  async set(key: string, value: PrefValue): Promise<boolean> {
    // 无论磁盘是否可用都更新内存态，保证本次会话内读写一致
    this.memory.set(key, value);
    const store: preferences.Preferences | undefined = this.store;
    if (store === undefined) {
      return false;
    }
    try {
      await store.put(key, value);
      await store.flush();
      return true;
    } catch (err) {
      return false;
    }
  }

  /** 从 PrefValue 安全取字符串。 */
  static asString(value: PrefValue, fallback: string): string {
    return typeof value === 'string' ? value as string : fallback;
  }

  /** 从 PrefValue 安全取布尔值。 */
  static asBoolean(value: PrefValue, fallback: boolean): boolean {
    return typeof value === 'boolean' ? value as boolean : fallback;
  }

  /** 从 PrefValue 安全取数值。 */
  static asNumber(value: PrefValue, fallback: number): number {
    return typeof value === 'number' ? value as number : fallback;
  }
}
