import { Constants, StoreKeys } from '../common/Constants';
import { VocabItem, JsonObject } from '../common/Models';
import { PreferencesService, StoreContext, PrefValue } from '../platform/PreferencesService';

/**
 * 生词本仓库（单例）。
 *
 * - 去重键：(word.trim().toLowerCase(), srcLang)；
 * - 持久化走 platform/PreferencesService，写后 put + flush；
 * - 发布到 AppStorage：manggo_vocab_json（JSON 字符串）+ manggo_vocab_rev（版本号）；
 * - init 失败退化为内存态，不抛异常。
 */
export class VocabStore {
  private static readonly INSTANCE: VocabStore = new VocabStore();
  private static readonly PREF_KEY: string = 'manggo_vocab_json';

  private items: VocabItem[] = [];
  private rev: number = 0;
  private persistent: boolean = false;

  static getInstance(): VocabStore {
    return VocabStore.INSTANCE;
  }

  async init(context: StoreContext): Promise<boolean> {
    const service: PreferencesService = PreferencesService.getInstance();
    this.persistent = await service.init(context);
    let parsed: VocabItem[] = [];
    try {
      const value: PrefValue = await service.get(VocabStore.PREF_KEY, '[]');
      const raw: string = PreferencesService.asString(value, '[]');
      parsed = VocabStore.decode(raw);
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

  getAll(): VocabItem[] {
    const out: VocabItem[] = [];
    for (let i = 0; i < this.items.length; i++) {
      out.push(this.items[i]);
    }
    return out;
  }

  has(word: string, srcLang: string): boolean {
    const key: string = VocabItem.key(word, srcLang);
    for (let i = 0; i < this.items.length; i++) {
      if (VocabItem.key(this.items[i].word, this.items[i].srcLang) === key) {
        return true;
      }
    }
    return false;
  }

  find(id: string): VocabItem | null {
    for (let i = 0; i < this.items.length; i++) {
      if (this.items[i].id === id) {
        return this.items[i];
      }
    }
    return null;
  }

  /** 重复词条视为幂等成功，不重复落盘。 */
  async add(item: VocabItem): Promise<boolean> {
    const word: string = item.word.trim();
    if (word.length === 0 || item.meaning.trim().length === 0) {
      return false;
    }
    if (this.has(item.word, item.srcLang)) {
      return true;
    }
    const next: VocabItem[] = [item];
    for (let i = 0; i < this.items.length && next.length < Constants.VOCAB_MAX; i++) {
      next.push(this.items[i]);
    }
    this.items = next;
    const saved: boolean = await this.persist();
    this.publish();
    return saved;
  }

  async remove(id: string): Promise<boolean> {
    const next: VocabItem[] = [];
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
      return await PreferencesService.getInstance().set(VocabStore.PREF_KEY, json);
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
    AppStorage.setOrCreate(StoreKeys.VOCAB_JSON, JSON.stringify(this.encode()));
    AppStorage.setOrCreate(StoreKeys.VOCAB_REV, this.rev);
  }

  private static decode(raw: string): VocabItem[] {
    const out: VocabItem[] = [];
    try {
      const parsed: Object = JSON.parse(raw) as Object;
      const list: Object[] = parsed as Object[];
      for (let i = 0; i < list.length && out.length < Constants.VOCAB_MAX; i++) {
        const item: VocabItem = VocabItem.fromJSON(list[i]);
        if (item.id.length > 0 && item.word.length > 0) {
          out.push(item);
        }
      }
    } catch (err) {
      return [];
    }
    return out;
  }
}
