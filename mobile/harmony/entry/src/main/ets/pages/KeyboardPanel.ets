import { ImeBridge } from '../inputmethod/ImeBridge';
import { KeyboardTranslator, KeyboardTranslation } from '../inputmethod/KeyboardTranslator';
import { PinyinCandidate, PinyinEngine } from '../inputmethod/PinyinEngine';
import { TripleSpaceDetector } from '../services/TripleSpaceDetector';
import { PlatformService } from '../platform/PlatformService';

/**
 * 软键盘面板（HarmonyOS NEXT，与 iOS / Android 翻译键盘功能对齐）。
 *
 * 能力清单：
 * 1. 中英文双语输入（内置 446 音节 / 3,755 常用字 + 361 词组离线拼音引擎）+ 123 数字符号布局；
 * 2. 深/浅色主题自动跟随系统，所有键帽（含 ⇧ / ⌫ / 123 / 中/英 / ↵）统一中性底色（无绿底）；
 * 3. 非拼写状态下连按三次空格原地翻译并替换当前行（通过 TripleSpaceDetector 判定）；
 * 4. 任意 App 内检测外部剪贴板新内容，顶部栏提示「检测到剪贴板有新内容 · 翻译 / ×」，可原地译文并一键「填入 / 复制」。
 */
@Entry
@Component
struct KeyboardPanel {
  @StorageLink('manggo_theme_dark') dark: boolean = false;
  @StorageLink('manggo_ime_zh_mode') zhMode: boolean = true;

  @State status: string = '空格 ×3 翻译这一段';
  @State shiftOn: boolean = false;
  @State symbolMode: boolean = false;
  @State translating: boolean = false;

  @State composingPinyin: string = '';
  @State candidates: PinyinCandidate[] = [];

  @State clipboardPromptVisible: boolean = false;
  @State clipboardTranslating: boolean = false;
  @State clipboardTranslated: string = '';

  private detector: TripleSpaceDetector = new TripleSpaceDetector();

  private readonly idleStatus: string = '空格 ×3 翻译这一段';
  /** OHOS KeyCode.KEYCODE_ENTER */
  private readonly keyCodeEnter: number = 2054;

  private readonly row1: string[] = ['q', 'w', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p'];
  private readonly row2: string[] = ['a', 's', 'd', 'f', 'g', 'h', 'j', 'k', 'l'];
  private readonly row3: string[] = ['z', 'x', 'c', 'v', 'b', 'n', 'm'];

  private readonly symRow1: string[] = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0'];
  private readonly symRow2Zh: string[] = ['，', '。', '？', '！', '、', '；', '：', '“', '”'];
  private readonly symRow2En: string[] = [',', '.', '?', '!', ';', ':', '"', '\'', '/'];
  private readonly symRow3Zh: string[] = ['（', '）', '—', '…', '@', '#', '%'];
  private readonly symRow3En: string[] = ['(', ')', '-', '_', '@', '#', '%'];
  private readonly quickPunctZh: string[] = ['，', '。', '？', '！', '、'];
  private readonly quickPunctEn: string[] = [',', '.', '?', '!', '\''];

  aboutToAppear(): void {
    ImeBridge.getInstance().setListener((text: string) => {
      this.status = text;
      void this.checkClipboardChanged();
    });
    void this.checkClipboardChanged();
  }

  aboutToDisappear(): void {
    ImeBridge.getInstance().clearListener();
    this.detector.reset();
  }

  // ---------------- 主题色板（统一中性键帽，无功能键绿底） ----------------

  private bgColor(): string {
    return this.dark ? '#1B1C1E' : '#D8DBE1';
  }

  private barBgColor(): string {
    return this.dark ? '#232529' : '#E5E7EC';
  }

  private keyBgColor(): string {
    return this.dark ? '#3A3B3F' : '#FFFFFF';
  }

  private keyTextColor(): string {
    return this.dark ? '#F2F4F7' : '#1C1F24';
  }

  private subTextColor(): string {
    return this.dark ? '#9AA0AA' : '#5E6672';
  }

  private accentTextColor(): string {
    return this.dark ? '#2ECC71' : '#1E8449';
  }

  private shiftBgColor(): string {
    if (!this.zhMode && this.shiftOn) {
      return this.dark ? '#E5E7EB' : '#1C1F24';
    }
    return this.keyBgColor();
  }

  private shiftTextColor(): string {
    if (!this.zhMode && this.shiftOn) {
      return this.dark ? '#1B1C1E' : '#FFFFFF';
    }
    return this.keyTextColor();
  }

  build() {
    Column({ space: 5 }) {
      // 顶部 38vp 栏：拼音候选 / 剪贴板翻译询问 / 快捷标点
      this.topBar()

      if (this.symbolMode) {
        this.symbolRow(this.symRow1)
        this.symbolRow(this.zhMode ? this.symRow2Zh : this.symRow2En)
        Row({ space: 5 }) {
          this.keyView('返回', 14, 1.3, () => {
            this.toggleSymbolMode();
          })
          ForEach(this.zhMode ? this.symRow3Zh : this.symRow3En, (sym: string) => {
            this.keyView(sym, 17, 1, () => {
              void this.commitSymbol(sym);
            })
          }, (sym: string) => sym)
          this.keyView('⌫', 18, 1.3, () => {
            void this.onDelete();
          })
        }
        .width('100%')
        .padding({ left: 4, right: 4 })
      } else {
        this.letterRow(this.row1, 0)
        this.letterRow(this.row2, 0.45)

        // 第三行：⇧ + zxcvbnm + ⌫（统一中性键帽色）
        Row({ space: 5 }) {
          Text('⇧')
            .fontSize(18)
            .fontColor(this.shiftTextColor())
            .textAlign(TextAlign.Center)
            .height(44)
            .borderRadius(7)
            .backgroundColor(this.shiftBgColor())
            .layoutWeight(1.3)
            .onClick(() => {
              this.toggleShift();
            })
          ForEach(this.row3, (letter: string) => {
            this.keyView(this.display(letter), 19, 1, () => {
              void this.onLetter(letter);
            })
          }, (letter: string) => letter)
          this.keyView('⌫', 18, 1.3, () => {
            void this.onDelete();
          })
        }
        .width('100%')
        .padding({ left: 4, right: 4 })
      }

      // 第四行：123 / 中英 / 空格(状态) / ↵（统一中性键帽色）
      Row({ space: 5 }) {
        this.keyView(this.symbolMode ? '返回' : '123', 14, 1.15, () => {
          this.toggleSymbolMode();
        })
        this.keyView(this.zhMode ? '中' : '英', 15, 1.0, () => {
          this.toggleLanguageMode();
        })
        Text(this.status)
          .fontSize(12.5)
          .fontColor(this.keyTextColor())
          .textAlign(TextAlign.Center)
          .height(44)
          .borderRadius(7)
          .backgroundColor(this.keyBgColor())
          .layoutWeight(3.8)
          .onClick(() => {
            this.onSpace();
          })
        this.keyView('↵', 18, 1.35, () => {
          void this.onEnter();
        })
      }
      .width('100%')
      .padding({ left: 4, right: 4 })
    }
    .width('100%')
    .padding({ left: 3, right: 3, top: 5, bottom: 8 })
    .backgroundColor(this.bgColor())
  }

  // ---------------- UI 片段 ----------------

  @Builder
  topBar() {
    Row({ space: 6 }) {
      if (this.composingPinyin.length > 0) {
        Text(PinyinEngine.displayPinyin(this.composingPinyin))
          .fontSize(12.5)
          .fontWeight(FontWeight.Medium)
          .fontColor(this.accentTextColor())
          .padding({ left: 6, right: 6 })
          .onClick(() => {
            void this.commitComposingRaw();
          })
        Scroll() {
          Row({ space: 4 }) {
            ForEach(this.candidates, (cand: PinyinCandidate, idx: number) => {
              Text(cand.text)
                .fontSize(15.5)
                .fontWeight(idx === 0 ? FontWeight.Medium : FontWeight.Normal)
                .fontColor(idx === 0 ? this.accentTextColor() : this.keyTextColor())
                .padding({ left: 10, right: 10, top: 6, bottom: 6 })
                .onClick(() => {
                  void this.chooseCandidate(cand);
                })
            }, (cand: PinyinCandidate, idx: number) => cand.text + '_' + idx.toString())
          }
        }
        .scrollable(ScrollDirection.Horizontal)
        .scrollBar(BarState.Off)
        .layoutWeight(1)
      } else if (this.clipboardTranslated.length > 0) {
        Text(this.clipboardTranslated)
          .fontSize(13)
          .fontColor(this.keyTextColor())
          .maxLines(1)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .layoutWeight(1)
        this.barPill('填入', this.accentTextColor(), () => {
          const text: string = this.clipboardTranslated;
          this.dismissClipboardBar();
          void this.insertText(text);
        })
        this.barPill('复制', this.keyTextColor(), () => {
          const text: string = this.clipboardTranslated;
          this.dismissClipboardBar();
          void PlatformService.getInstance().copyToClipboard(text);
          this.setStatus('已复制译文 ✓');
        })
        Text('×')
          .fontSize(16)
          .fontColor(this.subTextColor())
          .padding({ left: 6, right: 6 })
          .onClick(() => {
            this.dismissClipboardBar();
          })
      } else if (this.clipboardPromptVisible) {
        Text(this.clipboardTranslating ? '正在翻译剪贴板…' : '📋 检测到剪贴板有新内容')
          .fontSize(13)
          .fontColor(this.keyTextColor())
          .maxLines(1)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .layoutWeight(1)
        if (!this.clipboardTranslating) {
          this.barPill('翻译', this.accentTextColor(), () => {
            void this.translateClipboardInBar();
          })
        }
        Text('×')
          .fontSize(16)
          .fontColor(this.subTextColor())
          .padding({ left: 6, right: 6 })
          .onClick(() => {
            this.dismissClipboardBar();
          })
      } else {
        Text(this.zhMode ? '拼音' : 'EN')
          .fontSize(12)
          .fontColor(this.subTextColor())
          .padding({ left: 6, right: 6 })
          .onClick(() => {
            this.toggleLanguageMode();
          })
        ForEach(this.zhMode ? this.quickPunctZh : this.quickPunctEn, (punct: string) => {
          Text(punct)
            .fontSize(15)
            .fontColor(this.keyTextColor())
            .textAlign(TextAlign.Center)
            .layoutWeight(1)
            .height(34)
            .onClick(() => {
              void this.commitSymbol(punct);
            })
        }, (punct: string) => punct)
      }
    }
    .width('98%')
    .height(38)
    .padding({ left: 6, right: 6 })
    .borderRadius(8)
    .backgroundColor(this.barBgColor())
    .alignItems(VerticalAlign.Center)
  }

  @Builder
  barPill(label: string, color: string, onTap: () => void) {
    Text(label)
      .fontSize(12.5)
      .fontWeight(FontWeight.Medium)
      .fontColor(color)
      .padding({ left: 9, right: 9, top: 4, bottom: 4 })
      .borderRadius(6)
      .backgroundColor(this.keyBgColor())
      .onClick(onTap)
  }

  @Builder
  keyView(label: string, fontSize: number, weight: number, onTap: () => void) {
    Text(label)
      .fontSize(fontSize)
      .fontColor(this.keyTextColor())
      .textAlign(TextAlign.Center)
      .height(44)
      .borderRadius(7)
      .backgroundColor(this.keyBgColor())
      .layoutWeight(weight)
      .onClick(onTap)
  }

  @Builder
  letterRow(keys: string[], indent: number) {
    Row({ space: 5 }) {
      if (indent > 0) {
        Text('').height(44).layoutWeight(indent)
      }
      ForEach(keys, (letter: string) => {
        this.keyView(this.display(letter), 19, 1, () => {
          void this.onLetter(letter);
        })
      }, (letter: string) => letter)
      if (indent > 0) {
        Text('').height(44).layoutWeight(indent)
      }
    }
    .width('100%')
    .padding({ left: 4, right: 4 })
  }

  @Builder
  symbolRow(keys: string[]) {
    Row({ space: 5 }) {
      ForEach(keys, (sym: string) => {
        this.keyView(sym, 17, 1, () => {
          void this.commitSymbol(sym);
        })
      }, (sym: string) => sym)
    }
    .width('100%')
    .padding({ left: 4, right: 4 })
  }

  // ---------------- 输入行为 ----------------

  private display(letter: string): string {
    return (!this.zhMode && this.shiftOn) ? letter.toUpperCase() : letter;
  }

  private async insertText(text: string): Promise<void> {
    const client = ImeBridge.getInstance().getClient();
    if (client === undefined) {
      return;
    }
    try {
      await client.insertText(text);
    } catch (err) {
    }
  }

  private async onLetter(letter: string): Promise<void> {
    this.detector.reset();
    this.resetStatusIfIdle();
    if (this.zhMode && !this.symbolMode) {
      this.composingPinyin = this.composingPinyin + letter.toLowerCase();
      this.candidates = PinyinEngine.candidates(this.composingPinyin);
      return;
    }
    await this.insertText(this.shiftOn ? letter.toUpperCase() : letter);
    if (this.shiftOn) {
      this.shiftOn = false;
    }
  }

  private async chooseCandidate(cand: PinyinCandidate): Promise<void> {
    await this.insertText(cand.text);
    const consumed: number = cand.consumedLength > this.composingPinyin.length
      ? this.composingPinyin.length
      : cand.consumedLength;
    this.composingPinyin = this.composingPinyin.substring(consumed);
    this.candidates = this.composingPinyin.length > 0
      ? PinyinEngine.candidates(this.composingPinyin)
      : [];
    this.detector.reset();
    this.resetStatusIfIdle();
  }

  private async commitComposingRaw(): Promise<void> {
    if (this.composingPinyin.length === 0) {
      return;
    }
    const raw: string = this.composingPinyin;
    this.composingPinyin = '';
    this.candidates = [];
    await this.insertText(raw);
  }

  private async commitSymbol(sym: string): Promise<void> {
    if (this.composingPinyin.length > 0) {
      if (this.candidates.length > 0) {
        await this.insertText(this.candidates[0].text);
      } else {
        await this.insertText(this.composingPinyin);
      }
      this.composingPinyin = '';
      this.candidates = [];
    }
    await this.insertText(sym);
    this.detector.reset();
    this.resetStatusIfIdle();
  }

  private toggleLanguageMode(): void {
    if (this.composingPinyin.length > 0) {
      void this.commitComposingRaw();
    }
    this.zhMode = !this.zhMode;
    this.shiftOn = false;
  }

  private toggleSymbolMode(): void {
    if (this.composingPinyin.length > 0) {
      void this.commitComposingRaw();
    }
    this.symbolMode = !this.symbolMode;
  }

  private toggleShift(): void {
    if (this.zhMode) {
      this.toggleLanguageMode();
      return;
    }
    this.shiftOn = !this.shiftOn;
  }

  private async onDelete(): Promise<void> {
    if (this.composingPinyin.length > 0) {
      this.composingPinyin = this.composingPinyin.substring(0, this.composingPinyin.length - 1);
      this.candidates = this.composingPinyin.length > 0
        ? PinyinEngine.candidates(this.composingPinyin)
        : [];
      return;
    }
    const client = ImeBridge.getInstance().getClient();
    if (client !== undefined) {
      try {
        await client.deleteForward(1);
      } catch (err) {
      }
    }
    this.detector.reset();
    this.resetStatusIfIdle();
  }

  private async onEnter(): Promise<void> {
    if (this.composingPinyin.length > 0) {
      await this.commitComposingRaw();
      return;
    }
    const client = ImeBridge.getInstance().getClient();
    if (client !== undefined) {
      try {
        await client.sendKeyFunction({ keyCode: this.keyCodeEnter });
      } catch (err) {
      }
    }
    this.detector.reset();
  }

  private resetStatusIfIdle(): void {
    if (!this.translating && this.status !== this.idleStatus) {
      this.setStatus(this.idleStatus);
    }
  }

  private setStatus(text: string): void {
    this.status = text;
  }

  // ---------------- 剪贴板翻译询问 ----------------

  private async checkClipboardChanged(): Promise<void> {
    const changed: boolean = await PlatformService.getInstance().peekClipboardChanged();
    if (changed) {
      this.clipboardTranslated = '';
      this.clipboardTranslating = false;
      this.clipboardPromptVisible = true;
    }
  }

  private async translateClipboardInBar(): Promise<void> {
    if (this.clipboardTranslating) {
      return;
    }
    const text: string = await PlatformService.getInstance().readClipboardText();
    if (text.length === 0) {
      this.dismissClipboardBar();
      this.setStatus('剪贴板为空');
      return;
    }
    this.clipboardTranslating = true;
    const clipped: string = text.length > 1200 ? text.substring(0, 1200) : text;
    const result: KeyboardTranslation | null = await KeyboardTranslator.translate(clipped);
    this.clipboardTranslating = false;
    if (result === null || result.text.length === 0) {
      this.dismissClipboardBar();
      this.setStatus('剪贴板翻译失败');
      return;
    }
    this.clipboardPromptVisible = false;
    this.clipboardTranslated = result.text;
  }

  private dismissClipboardBar(): void {
    this.clipboardPromptVisible = false;
    this.clipboardTranslating = false;
    this.clipboardTranslated = '';
  }

  // ---------------- 三连空格 ----------------

  private onSpace(): void {
    if (this.translating) {
      return;
    }
    if (this.composingPinyin.length > 0) {
      if (this.candidates.length > 0) {
        void this.chooseCandidate(this.candidates[0]);
      } else {
        void this.commitComposingRaw();
      }
      return;
    }
    if (this.detector.onSpace()) {
      void this.translateCurrentLine();
    } else {
      void this.insertText(' ');
    }
  }

  private stripTrailingSpaceAndPunct(line: string): string {
    let end: number = line.length;
    while (end > 0) {
      const ch: string = line.charAt(end - 1);
      if (ch === ' ' || ch === '\t' || ch === '。' || ch === '.') {
        end -= 1;
      } else {
        break;
      }
    }
    return line.substring(0, end).trim();
  }

  private async translateCurrentLine(): Promise<void> {
    if (this.translating) {
      return;
    }
    const client = ImeBridge.getInstance().getClient();
    if (client === undefined) {
      this.setStatus('输入框未就绪');
      return;
    }

    let before: string = '';
    try {
      before = await client.getForward(1000);
    } catch (err) {
      before = '';
    }
    if (before.length === 0) {
      this.setStatus('此输入框不支持读取');
      return;
    }

    const line: string = TripleSpaceDetector.currentLine(before);
    const content: string = this.stripTrailingSpaceAndPunct(line);
    if (content.length === 0) {
      this.setStatus('先输入内容');
      return;
    }

    this.translating = true;
    const currentToken: number = this.detector.currentToken();
    this.setStatus('翻译中…');

    const result: KeyboardTranslation | null = await KeyboardTranslator.translate(content);
    if (this.detector.isStale(currentToken)) {
      this.translating = false;
      return;
    }
    if (result === null) {
      this.translating = false;
      this.setStatus('翻译失败，请检查网络');
      return;
    }

    let now: string = '';
    try {
      now = await client.getForward(1000);
    } catch (err) {
      now = '';
    }
    if (!now.endsWith(line)) {
      this.translating = false;
      this.setStatus('内容已变化，已取消');
      return;
    }

    try {
      if (line.length > 0) {
        await client.deleteForward(line.length);
      }
      await client.insertText(result.text);
      this.setStatus(result.online ? '已翻译 ✓' : '已翻译 ✓（离线词表）');
    } catch (err) {
      this.setStatus('替换失败');
    } finally {
      this.translating = false;
    }
  }
}
