import { Constants, StoreKeys } from '../common/Constants';
import { HistoryItem, JsonObject } from '../common/Models';
import { PreferencesService, StoreContext, PrefValue } from '../platform/PreferencesService';

/**
 * 翻译历史仓库（单例）。
 *
 * - 持久化走 platform/PreferencesService，services/ 不 import @kit.*；
 * - 每次写 put + flush，flush 失败返回 false（UI 用 Messages.STORAGE_UNAVAILABLE 提示）；
 * - 发布到 AppStorage：manggo_history_json（JSON 字符串）+ manggo_history_rev（版本号）；
 * - 仅成功译文 / 离线命中译文写入，空译文一律拒绝。
 */
export class HistoryStore {
  private static readonly INSTANCE: HistoryStore = new HistoryStore();
  private static readonly PREF_KEY: string = 'manggo_history_json';

  private items: HistoryItem[] = [];
  private rev: number = 0;
  private persistent: boolean = false;

  static getInstance(): HistoryStore {
    return HistoryStore.INSTANCE;
  }

  /** 初始化失败退化为内存态，不抛异常；返回是否可用磁盘持久化。 */
  async init(context: StoreContext): Promise<boolean> {
    const service: PreferencesService = PreferencesService.getInstance();
    this.persistent = await service.init(context);
    let parsed: HistoryItem[] = [];
    try {
      const value: PrefValue = await service.get(HistoryStore.PREF_KEY, '[]');
      const raw: string = PreferencesService.asString(value, '[]');
      parsed = HistoryStore.decode(raw);
    } catch (err) {
      parsed = [];
    }
    this.items = parsed;
    this.publish();
    return this.persistent;
  }

  isPersistent(): boolean {
    return this.persistent;
  }

  /** 返回副本，避免调用方直接改内部数组。 */
  getAll(): HistoryItem[] {
    const out: HistoryItem[] = [];
    for (let i = 0; i < this.items.length; i++) {
      out.push(this.items[i]);
    }
    return out;
  }

  /** 仅成功 / 离线译文写入；最新记录排在前面。 */
  async add(item: HistoryItem): Promise<boolean> {
    if (item.srcText.trim().length === 0 || item.dstText.trim().length === 0) {
      return false;
    }
    const next: HistoryItem[] = [item];
    for (let i = 0; i < this.items.length && next.length < Constants.HISTORY_MAX; i++) {
      next.push(this.items[i]);
    }
    this.items = next;
    const saved: boolean = await this.persist();
    this.publish();
    return saved;
  }

  async remove(id: string): Promise<boolean> {
    const next: HistoryItem[] = [];
    for (let i = 0; i < this.items.length; i++) {
      if (this.items[i].id !== id) {
        next.push(this.items[i]);
      }
    }
    this.items = next;
    const saved: boolean = await this.persist();
    this.publish();
    return saved;
  }

  async clear(): Promise<boolean> {
    this.items = [];
    const saved: boolean = await this.persist();
    this.publish();
    return saved;
  }

  private async persist(): Promise<boolean> {
    try {
      const json: string = JSON.stringify(this.encode());
      return await PreferencesService.getInstance().set(HistoryStore.PREF_KEY, json);
    } catch (err) {
      return false;
    }
  }

  private encode(): JsonObject[] {
    const out: JsonObject[] = [];
    for (let i = 0; i < this.items.length; i++) {
      out.push(this.items[i].toJSON());
    }
    return out;
  }

  private publish(): void {
    this.rev += 1;
    AppStorage.setOrCreate(StoreKeys.HISTORY_JSON, JSON.stringify(this.encode()));
    AppStorage.setOrCreate(StoreKeys.HISTORY_REV, this.rev);
  }

  private static decode(raw: string): HistoryItem[] {
    const out: HistoryItem[] = [];
    try {
      const parsed: Object = JSON.parse(raw) as Object;
      const list: Object[] = parsed as Object[];
      for (let i = 0; i < list.length && out.length < Constants.HISTORY_MAX; i++) {
        const item: HistoryItem = HistoryItem.fromJSON(list[i]);
        if (item.id.length > 0 && item.dstText.length > 0) {
          out.push(item);
        }
      }
    } catch (err) {
      return [];
    }
    return out;
  }
}
