import { inputMethodEngine } from '@kit.IMEKit';

export type ImeClient = inputMethodEngine.TextInputClient;
export type StatusListener = (text: string) => void;

/**
 * 输入法 Ability 与键盘面板（ArkUI 页面）之间的桥。
 *
 * 两者跑在同一个进程里，但没有直接的引用关系：Ability 在 inputStart 拿到
 * TextInputClient，面板页面通过这个单例取用（避免 pages/ 直接 import @kit.IMEKit）。
 */
export class ImeBridge {
  private static readonly INSTANCE: ImeBridge = new ImeBridge();

  private client: ImeClient | undefined = undefined;
  private listener: StatusListener | undefined = undefined;

  static getInstance(): ImeBridge {
    return ImeBridge.INSTANCE;
  }

  attach(client: ImeClient): void {
    this.client = client;
  }

  detach(): void {
    this.client = undefined;
  }

  getClient(): ImeClient | undefined {
    return this.client;
  }

  async sendEnter(): Promise<void> {
    const c: ImeClient | undefined = this.client;
    if (c === undefined) {
      return;
    }
    try {
      await c.sendKeyFunction(inputMethodEngine.EnterKeyType.NEWLINE);
    } catch (err) {
      try {
        await c.insertText('\n');
      } catch (innerErr) {
      }
    }
  }

  setListener(listener: StatusListener): void {
    this.listener = listener;
  }

  clearListener(): void {
    this.listener = undefined;
  }

  /** 只在面板已经挂载时生效，避免 Ability 先于页面回调时报错 */
  status(text: string): void {
    if (this.listener !== undefined) {
      this.listener(text);
    }
  }
}
