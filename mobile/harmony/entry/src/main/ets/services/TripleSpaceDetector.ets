import { Constants } from '../common/Constants';

/**
 * 三连空格触发器：SPACE_WINDOW_MS 窗口内的第 3 次空格返回 true，前两次返回 false。
 *
 * token 用于异步翻译回来时判断结果是否已过期（用户又敲了空格 / 重置过）。
 * 所有阈值统一取 Constants，不再写死在页面里。
 */
export class TripleSpaceDetector {
  private taps: number[] = [];
  private token: number = 0;

  /** 记录一次空格；仅当窗口内累计达到 TAP_TRIGGER 次返回 true 并清空计数。 */
  onSpace(): boolean {
    const now: number = Date.now();
    const fresh: number[] = [];
    for (let i = 0; i < this.taps.length; i++) {
      if (now - this.taps[i] <= Constants.SPACE_WINDOW_MS) {
        fresh.push(this.taps[i]);
      }
    }
    fresh.push(now);
    this.taps = fresh;
    this.token += 1;
    if (this.taps.length >= Constants.TAP_TRIGGER) {
      this.taps = [];
      return true;
    }
    return false;
  }

  currentToken(): number {
    return this.token;
  }

  /** 与发起翻译时的 token 不一致即为过期结果，UI 应丢弃。 */
  isStale(token: number): boolean {
    return token !== this.token;
  }

  /** 取光标所在这一行（最后一个换行之后的内容）。 */
  static currentLine(before: string): string {
    const index: number = before.lastIndexOf('\n');
    return index >= 0 ? before.substring(index + 1) : before;
  }

  /** 清空计数并使已有 token 全部失效。 */
  reset(): void {
    this.taps = [];
    this.token += 1;
  }
}
